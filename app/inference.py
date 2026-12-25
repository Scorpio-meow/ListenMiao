from __future__ import annotations

import contextlib
import functools
import logging
import multiprocessing as mp
import os
import queue
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from multiprocessing.process import BaseProcess
from multiprocessing.queues import Queue
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from .catalog import Catalog, model_status
from .config import ConfigError, Settings
from .hardware import (
    CpuMeter,
    HardwareProfile,
    configure_torch_allocator,
    memory_usage,
    power_source,
    save_profile,
    system_memory,
)
from .logsetup import capture_native_stderr, log_crashes_to, log_to_file, set_level, setup_logging, versions
from .performance import record as performance_record
from .telemetry import disable_openvino_telemetry
from .transcript import Transcript

if TYPE_CHECKING:
    from .engine import ModelManager

log = logging.getLogger(__name__)

_RESTART_DELAY_SECONDS = 5
_PARENT_CHECK_SECONDS = 2
_STOP_TIMEOUT_SECONDS = 10
_CRASH_LOG = "inference-crash.log"
_NATIVE_LOG = "inference-native.log"
_PACKAGES = ("openvino", "openvino-genai", "optimum-intel", "transformers", "torch")
_IDLE_HARDWARE_STATES = frozenset({"ready", "not_needed"})
_SETTLED_MODEL_STATES = frozenset({"prepared", "ready", "failed"})
_TRANSCRIBE_UNEXPECTED = "辨識時發生未預期的錯誤，原因記在服務日誌"


class InferenceError(RuntimeError):
    pass


def _parked_status(model: dict) -> dict:
    if model["backend"] == "local" and model["state"] == "ready":
        return {**model, "state": "prepared"}
    return model


def _watch_parent() -> None:
    parent = mp.parent_process()
    if parent is None:
        return
    while parent.is_alive():
        time.sleep(_PARENT_CHECK_SECONDS)
    os._exit(0)


def _raise_priority() -> None:
    if os.name != "nt":
        return
    try:
        psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
    except psutil.Error as exc:
        log.warning("推論行程的優先權調不上去，其他程式占用 CPU 時辨識會比較慢：%s", exc)
        return
    log.info("推論行程的優先權已調為「高於一般」")


def _children(process: BaseProcess) -> list[psutil.Process]:
    try:
        return psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        return []


def _kill(processes: list[psutil.Process]) -> None:
    for process in processes:
        with contextlib.suppress(psutil.NoSuchProcess):
            process.kill()


def _put_event(events: Queue, kind: str, job_id: str, value: object) -> None:
    events.put((kind, job_id, value))


def _enter_stage(events: Queue, meter: CpuMeter, job_id: str, stage: str) -> None:
    if stage == "transcribing":
        meter.restart()
    _put_event(events, "stage", job_id, stage)


def _report_performance(
    events: Queue, catalog: Catalog, profile: HardwareProfile | None, model_id: str, transcript: Transcript
) -> None:
    used = profile.settings.describe() if catalog.get(model_id).remote is None else None
    events.put(("performance", performance_record(model_id, used, transcript)))


def _hardware_config(settings: Settings, catalog: Catalog, events: Queue):
    from dataclasses import asdict

    from .hardware import load_profile, save_profile
    from .tune import run_tuning

    if not any(m.local is not None for m in catalog.models):
        events.put(("hardware", {"state": "not_needed"}))
        return None, None
    path = settings.hardware_profile
    tuning = False
    try:
        if path.exists():
            profile = load_profile(path)
        else:
            tuning = True
            log.info("找不到硬體設定檔 %s，開始自動調校", path)
            events.put(("hardware", {"state": "tuning", "step": "準備自動調校"}))
            profile = run_tuning(
                settings, catalog, lambda progress: events.put(("hardware", {"state": "tuning", **progress}))
            )
            save_profile(path, profile)
            log.info("自動調校完成，已寫入 %s", path)
    except Exception as exc:
        log.exception("硬體設定失敗")
        reason = str(exc) if isinstance(exc, ConfigError) else "原因記在服務日誌"
        message = f"自動調校失敗：{reason}" if tuning else f"硬體設定失敗：{reason}"
        events.put(("hardware", {"state": "failed", "error": message, "path": str(path)}))
        return None, message
    log.info(
        "推論設定：%s，同時常駐 %d 個模型（%s）", profile.settings.describe(), profile.settings.max_loaded_models, path
    )
    events.put(
        (
            "hardware",
            {
                "state": "ready",
                "settings": asdict(profile.settings),
                "summary": profile.settings.describe(),
                "tuning": profile.tuning,
                "path": str(path),
            },
        )
    )
    return profile, None


def _worker_main(settings: Settings, requests: Queue, events: Queue, preload: bool) -> None:
    configure_torch_allocator()
    setup_logging("推論")
    set_level(settings.log_level)
    log_to_file(settings.logs_dir / "inference.log", "推論", settings.log_file_bytes, settings.log_file_count)
    log_crashes_to(settings.logs_dir / _CRASH_LOG, "推論行程", settings.log_file_bytes)
    capture_native_stderr(settings.logs_dir / _NATIVE_LOG, "推論行程", settings.log_file_bytes)
    disable_openvino_telemetry()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, signal.SIG_IGN)
    _raise_priority()
    log.info("%s", versions(_PACKAGES))
    threading.Thread(target=_watch_parent, name="parent-watch", daemon=True).start()
    try:
        _serve(settings, requests, events, preload)
    except Exception:
        log.exception("推論行程因未處理的例外而結束")
        raise


def _serve(settings: Settings, requests: Queue, events: Queue, preload: bool) -> None:
    from .catalog import load_catalog
    from .engine import ModelManager
    from .hardware import tuned_speed
    from .preparation import prune_cache

    catalog = load_catalog(settings.models_file)
    profile, unavailable = _hardware_config(settings, catalog, events)
    prune_cache(settings)
    manager = ModelManager(
        catalog,
        settings,
        profile.settings if profile is not None else None,
        on_change=lambda snapshot: events.put(("models", snapshot)),
        local_unavailable=unavailable,
        measured=tuned_speed(profile) if profile is not None else {},
    )
    events.put(("models", manager.snapshot()))
    manager.start(preload)
    while (request := requests.get()) is not None:
        _answer(request, events, manager, catalog, profile)


def _answer(
    request: tuple, events: Queue, manager: ModelManager, catalog: Catalog, profile: HardwareProfile | None
) -> None:
    from .audio import SAMPLE_RATE, load_audio
    from .backend_remote import RemoteError
    from .engine import ModelUnavailable

    job_id, model_id, audio_path, hotwords = request
    try:
        audio = load_audio(Path(audio_path))
        log.info(
            "工作 %s 開始辨識：%s，音訊 %.1f 秒，熱詞 %d 字；%s",
            job_id,
            model_id,
            audio.size / SAMPLE_RATE,
            len(hotwords),
            memory_usage(),
        )
        meter = CpuMeter()
        on_stage = functools.partial(_enter_stage, events, meter, job_id)
        on_progress = functools.partial(_put_event, events, "progress", job_id)
        transcript = manager.transcribe(model_id, audio, hotwords, on_stage, on_progress)
        log.info(
            "工作 %s 辨識完成：%d 段，耗時 %.1f 秒；%s；%s；%s",
            job_id,
            len(transcript.segments),
            transcript.processing_seconds,
            memory_usage(),
            meter.report(),
            power_source(),
        )
        _report_performance(events, catalog, profile, model_id, transcript)
        events.put(("done", job_id, transcript.to_dict()))
    except Exception as exc:
        log.exception("工作 %s 辨識失敗；%s", job_id, memory_usage())
        safe = isinstance(exc, ModelUnavailable | RemoteError)
        events.put(("failed", job_id, str(exc) if safe else _TRANSCRIBE_UNEXPECTED))


@dataclass
class _Pending:
    on_stage: Callable[[str], None]
    on_progress: Callable[[float], None]
    done: threading.Event = field(default_factory=threading.Event)
    sent: bool = False
    started: bool = False
    resend: bool = False
    crashed: bool = False
    transcript: Transcript | None = None
    error: str | None = None


class InferenceClient:
    def __init__(self, settings: Settings, catalog: Catalog, on_performance: Callable[[dict], None]) -> None:
        self._settings = settings
        self._catalog = catalog
        self._on_performance = on_performance
        self._ctx = mp.get_context("spawn")
        self._lock = threading.Lock()
        self._lifecycle = threading.Lock()
        self._models = self._initial_status()
        self._hardware: dict = {"state": "starting"}
        self._pending: dict[str, _Pending] = {}
        self._stopping = threading.Event()
        self._restarting = threading.Event()
        self._parked = False
        self._active_at = time.monotonic()
        self._process: BaseProcess | None = None
        self._requests: Queue | None = None
        self._events: Queue | None = None

    def _initial_status(self) -> list[dict]:
        return [model_status(spec, "waiting", None, None) for spec in self._catalog.models]

    def start(self) -> None:
        self._spawn(preload=True)
        threading.Thread(target=self._listen, name="inference-events", daemon=True).start()

    def stop(self) -> None:
        self._stopping.set()
        with self._lifecycle:
            self._shutdown_process()

    def _shutdown_process(self) -> None:
        if self._process is not None and self._process.is_alive():
            log.info("停止推論行程（pid %s）", self._process.pid)
            children = _children(self._process)
            self._requests.put(None)
            self._process.join(timeout=_STOP_TIMEOUT_SECONDS)
            if self._process.is_alive():
                log.warning("推論行程 %d 秒內沒有結束，強制終止", _STOP_TIMEOUT_SECONDS)
                self._process.terminate()
                self._process.join()
            _kill(children)
            log.info("推論行程已結束（exit code %s）", self._process.exitcode)

    def retune(self) -> None:
        log.info("重新調校：刪除 %s 並重新啟動推論行程", self._settings.hardware_profile)
        self._restart(
            lambda: self._settings.hardware_profile.unlink(missing_ok=True),
            {"state": "tuning", "step": "重新啟動推論行程"},
        )

    def use_profile(self, build: Callable[[], HardwareProfile]) -> None:
        def change() -> None:
            profile = build()
            log.info(
                "改用 %s，寫入 %s 並重新啟動推論行程", profile.settings.describe(), self._settings.hardware_profile
            )
            save_profile(self._settings.hardware_profile, profile)

        self._restart(change, {"state": "starting"})

    def _restart(self, change: Callable[[], None], hardware: dict) -> None:
        with self._lifecycle:
            self._restarting.set()
            try:
                self._shutdown_process()
                try:
                    change()
                except Exception:
                    log.exception("變更硬體設定失敗，改用原本的設定重新啟動推論行程")
                    raise
                finally:
                    with self._lock:
                        self._models = self._initial_status()
                        self._hardware = hardware
                    try:
                        self._spawn(preload=True)
                    finally:
                        self._resend_sent()
            finally:
                self._restarting.clear()

    def _resend_sent(self) -> None:
        with self._lock:
            for item in self._pending.values():
                if item.sent and not item.done.is_set():
                    item.resend = True
                    item.done.set()

    def cancel(self, job_id: str) -> None:
        with self._lifecycle:
            with self._lock:
                pending = self._pending.get(job_id)
                if pending is None or (pending.done.is_set() and not pending.resend):
                    return
                pending.resend = False
                pending.error = "工作已取消"
                if pending.done.is_set():
                    return
            if self._parked or not pending.sent:
                log.info("取消工作 %s；還沒送進推論行程，不用重新啟動它", job_id)
                pending.done.set()
                return
            log.info("中止推論行程以取消工作 %s", job_id)
            self._restarting.set()
            try:
                children = _children(self._process)
                self._process.kill()
                _kill(children)
                self._process.join()
                with self._lock:
                    self._models = self._initial_status()
                    self._hardware = {"state": "starting"}
                self._spawn(preload=True)
            finally:
                self._restarting.clear()
                pending.done.set()
                self._resend_sent()

    def _park_if_idle(self) -> None:
        idle_seconds = self._settings.model_idle_seconds
        if idle_seconds is None or not self._lifecycle.acquire(blocking=False):
            return
        try:
            with self._lock:
                if (
                    self._stopping.is_set()
                    or self._parked
                    or self._pending
                    or self._hardware.get("state") not in _IDLE_HARDWARE_STATES
                    or any(m["state"] not in _SETTLED_MODEL_STATES for m in self._models)
                    or time.monotonic() - self._active_at < idle_seconds
                ):
                    return
                self._parked = True
            log.info("推論行程閒置超過 %d 秒，結束它以釋出模型佔用的記憶體；下一個辨識工作送來時再啟動", idle_seconds)
            try:
                self._shutdown_process()
            except Exception:
                log.exception("閒置時結束推論行程失敗")
                if self._process.is_alive():
                    with self._lock:
                        self._parked = False
                        self._active_at = time.monotonic()
                    return
            with self._lock:
                self._models = [_parked_status(m) for m in self._models]
        finally:
            self._lifecycle.release()

    def _send(self, pending: _Pending, request: tuple) -> None:
        with self._lifecycle:
            if pending.done.is_set():
                return
            if self._stopping.is_set():
                pending.error = "服務正在關閉"
                pending.done.set()
                return
            if self._parked:
                log.info("有新的辨識工作，重新啟動閒置時結束的推論行程")
                self._spawn(preload=False)
            pending.sent = True
            with self._lock:
                requests = self._requests
            requests.put(request)

    def _spawn(self, preload: bool) -> None:
        requests, events = self._ctx.Queue(), self._ctx.Queue()
        process = self._ctx.Process(
            target=_worker_main,
            args=(self._settings, requests, events, preload),
            name="listenmiao-inference",
            daemon=True,
        )
        process.start()
        with self._lock:
            self._requests, self._events, self._process = requests, events, process
            self._parked = False
            self._active_at = time.monotonic()
        log.info("推論行程已啟動（pid %s）", process.pid)

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [dict(m) for m in self._models]

    def hardware(self) -> dict:
        with self._lock:
            return dict(self._hardware)

    def speed(self, model_id: str) -> float | None:
        with self._lock:
            return next((m["seconds_per_audio_second"] for m in self._models if m["id"] == model_id), None)

    def memory_bytes(self) -> int | None:
        with self._lock:
            process = None if self._parked else self._process
        if process is None or process.pid is None:
            return None
        try:
            return psutil.Process(process.pid).memory_info().rss
        except psutil.Error:
            return None

    def transcribe(
        self,
        job_id: str,
        model_id: str,
        audio_path: Path,
        hotwords: str,
        on_stage: Callable[[str], None],
        on_progress: Callable[[float], None],
        cancelled: Callable[[], bool],
    ) -> Transcript:
        crashes = 0
        pending = _Pending(on_stage, on_progress)
        with self._lock:
            self._pending[job_id] = pending
        try:
            while True:
                if cancelled():
                    raise InferenceError("工作已取消")
                self._send(pending, (job_id, model_id, str(audio_path), hotwords))
                pending.done.wait()
                with self._lock:
                    if not pending.resend:
                        break
                    crashed = pending.crashed
                    pending = _Pending(on_stage, on_progress)
                    self._pending[job_id] = pending
                crashes += crashed
                if crashes == 2:
                    raise InferenceError("推論行程連續兩次在開始處理前意外結束，請稍後再送出一次")
                log.warning(
                    "推論行程在工作 %s 完成之前%s，已重新啟動並重送", job_id, "意外結束" if crashed else "重新啟動"
                )
        finally:
            with self._lock:
                self._pending.pop(job_id, None)
        if pending.error is not None:
            raise InferenceError(pending.error)
        return pending.transcript

    def _listen(self) -> None:
        broken = False
        while not self._stopping.is_set():
            try:
                event = self._events.get(timeout=1)
            except queue.Empty:
                if self._parked or self._stopping.is_set() or self._restarting.is_set():
                    continue
                if self._process.is_alive():
                    self._park_if_idle()
                    continue
                try:
                    self._restart_after_crash()
                except Exception:
                    log.exception("重新啟動推論行程失敗，稍後再試")
                continue
            except (EOFError, OSError) as exc:
                if not broken:
                    log.warning("讀不到推論行程傳來的事件：%r", exc)
                    broken = True
                continue
            self._active_at = time.monotonic()
            if broken:
                log.info("推論行程的事件恢復正常")
                broken = False
            try:
                self._handle(event)
            except Exception:
                log.exception("處理推論行程傳來的 %s 事件失敗", event[0])
                self._fail(event)

    def _handle(self, event: tuple) -> None:
        kind = event[0]
        if kind == "models":
            with self._lock:
                self._models = event[1]
            return
        if kind == "hardware":
            with self._lock:
                self._hardware = event[1]
            return
        if kind == "performance":
            self._on_performance(event[1])
            return
        with self._lock:
            pending = self._pending.get(event[1])
        if pending is None:
            return
        if kind == "stage":
            pending.started = True
            pending.on_stage(event[2])
        elif kind == "progress":
            pending.on_progress(event[2])
        elif kind == "done":
            pending.transcript = Transcript.from_dict(event[2])
            pending.done.set()
        elif kind == "failed":
            pending.error = event[2]
            pending.done.set()

    def _fail(self, event: tuple) -> None:
        if event[0] not in ("done", "failed"):
            return
        with self._lock:
            pending = self._pending.get(event[1])
        if pending is not None:
            pending.error = "無法讀取推論行程傳回的結果，原因記在服務日誌"
            pending.done.set()

    def _restart_after_crash(self) -> None:
        with self._lifecycle:
            if self._stopping.is_set() or self._parked or self._process.is_alive():
                return
            log.error(
                "推論行程意外結束（exit code %s），%d 秒後重新啟動；%s；Python 例外的 traceback 在 inference.log，"
                "原生程式碼當掉的呼叫堆疊在 %s",
                self._process.exitcode,
                _RESTART_DELAY_SECONDS,
                system_memory(),
                self._settings.logs_dir / _CRASH_LOG,
            )
            with self._lock:
                pending = [item for item in self._pending.values() if item.sent and not item.done.is_set()]
                self._models = self._initial_status()
                self._hardware = {"state": "starting"}
            for item in pending:
                if item.started:
                    item.error = "推論行程意外結束（可能是驅動程式錯誤或記憶體不足），已自動重新啟動，請再送出一次"
                    item.done.set()
            time.sleep(_RESTART_DELAY_SECONDS)
            self._spawn(preload=True)
            with self._lock:
                for item in pending:
                    if not item.started:
                        item.crashed = True
                        item.resend = True
                        item.done.set()
