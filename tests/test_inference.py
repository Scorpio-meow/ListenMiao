import gc
import queue
import threading
import time
import weakref
from types import SimpleNamespace

import numpy as np
import pytest

from app import audio as audio_module
from app import inference as inference_module
from app.inference import InferenceClient, _Pending
from app.transcript import Segment, Transcript


def test_failed_profile_change_still_restarts_the_inference_process(caplog):
    client = InferenceClient(SimpleNamespace(), SimpleNamespace(models=[]), lambda _record: None)
    calls = []
    client._shutdown_process = lambda: calls.append("stop")
    client._spawn = lambda preload: calls.append("spawn" if preload else "spawn without preload")

    def change():
        raise OSError("磁碟已滿")

    with pytest.raises(OSError, match="磁碟已滿"):
        client._restart(change, {"state": "starting"})
    assert calls == ["stop", "spawn"]
    assert not client._restarting.is_set()
    assert any("變更硬體設定失敗" in r.getMessage() for r in caplog.records)


def test_hardware_failure_says_tuning_only_when_tuning_ran(monkeypatch, tmp_path):
    import queue

    from app import tune

    def broken(*_args):
        raise RuntimeError("顯示卡驅動錯誤")

    monkeypatch.setattr(tune, "run_tuning", broken)
    path = tmp_path / "hardware.json"
    settings = SimpleNamespace(hardware_profile=path)
    catalog = SimpleNamespace(models=[SimpleNamespace(local=object())])
    events = queue.Queue()
    assert inference_module._hardware_config(settings, catalog, events) == (None, "自動調校失敗：原因記在服務日誌")
    path.write_text('{"settings": {}, "tuning": null}', encoding="utf-16")
    _, message = inference_module._hardware_config(settings, catalog, events)
    assert message.startswith("硬體設定失敗：")

    def denied():
        raise PermissionError(13, "存取被拒")

    locked = SimpleNamespace(hardware_profile=SimpleNamespace(exists=denied))
    _, message = inference_module._hardware_config(locked, catalog, events)
    assert message.startswith("硬體設定失敗：")


class _FakeProcess:
    pid = None
    exitcode = None

    def __init__(self, alive: bool) -> None:
        self.alive = alive

    def is_alive(self) -> bool:
        return self.alive

    def kill(self) -> None:
        self.alive = False

    def join(self, timeout: float | None = None) -> None:
        pass


def test_cancel_during_a_crash_restart_leaves_one_inference_process(monkeypatch, tmp_path):
    client = InferenceClient(SimpleNamespace(logs_dir=tmp_path), SimpleNamespace(models=[]), lambda _record: None)
    spawned = []

    def spawn(preload):
        spawned.append(_FakeProcess(alive=True))
        client._process = spawned[-1]

    client._spawn = spawn
    client._process = _FakeProcess(alive=False)
    client._pending["job"] = _Pending(lambda _stage: None, lambda _progress: None)
    monkeypatch.setattr(inference_module, "_children", lambda _process: [])
    sleeping, release = threading.Event(), threading.Event()
    real_sleep = time.sleep

    def sleep(seconds):
        if threading.current_thread().name != "crash-restart":
            return real_sleep(seconds)
        sleeping.set()
        release.wait()

    monkeypatch.setattr(inference_module.time, "sleep", sleep)
    crash = threading.Thread(target=client._restart_after_crash, name="crash-restart")
    crash.start()
    assert sleeping.wait(5)
    cancel = threading.Thread(target=client.cancel, args=("job",))
    cancel.start()
    cancel.join(0.5)
    release.set()
    crash.join(5)
    cancel.join(5)
    assert sum(process.is_alive() for process in spawned) == 1
    assert client._pending["job"].error == "工作已取消"


def test_performance_record_is_passed_on_even_when_the_job_is_no_longer_pending():
    seen = []
    client = InferenceClient(SimpleNamespace(), SimpleNamespace(models=[]), seen.append)
    client._handle(("performance", {"model": "org/model"}))
    assert seen == [{"model": "org/model"}]


def test_performance_report_names_the_settings_only_for_local_models(monkeypatch):
    monkeypatch.setattr(inference_module, "performance_record", lambda model_id, used, transcript: (model_id, used))
    specs = {"local": SimpleNamespace(remote=None), "remote": SimpleNamespace(remote=SimpleNamespace())}
    catalog = SimpleNamespace(get=specs.get)
    profile = SimpleNamespace(settings=SimpleNamespace(describe=lambda: "OpenVINO・GPU・int8"))
    events = queue.Queue()
    inference_module._report_performance(events, catalog, profile, "local", None)
    inference_module._report_performance(events, catalog, None, "remote", None)
    assert [events.get_nowait(), events.get_nowait()] == [
        ("performance", ("local", "OpenVINO・GPU・int8")),
        ("performance", ("remote", None)),
    ]


def test_memory_is_unknown_unless_the_inference_process_is_running(monkeypatch):
    client = InferenceClient(SimpleNamespace(), SimpleNamespace(models=[]), lambda _record: None)
    assert client.memory_bytes() is None
    client._process = SimpleNamespace(pid=4242)
    monkeypatch.setattr(
        inference_module.psutil, "Process", lambda pid: SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=pid))
    )
    assert client.memory_bytes() == 4242

    def gone(pid):
        raise inference_module.psutil.NoSuchProcess(pid)

    monkeypatch.setattr(inference_module.psutil, "Process", gone)
    assert client.memory_bytes() is None


def test_inference_process_runs_above_normal_priority_only_on_windows(monkeypatch, caplog):
    calls = []
    monkeypatch.setattr(inference_module.psutil, "ABOVE_NORMAL_PRIORITY_CLASS", 32768, raising=False)
    monkeypatch.setattr(inference_module.psutil, "Process", lambda: SimpleNamespace(nice=calls.append))
    monkeypatch.setattr(inference_module.os, "name", "posix")
    inference_module._raise_priority()
    assert calls == []
    monkeypatch.setattr(inference_module.os, "name", "nt")
    inference_module._raise_priority()
    assert calls == [32768]

    def denied(priority):
        raise inference_module.psutil.AccessDenied()

    monkeypatch.setattr(inference_module.psutil, "Process", lambda: SimpleNamespace(nice=denied))
    inference_module._raise_priority()
    assert any("優先權調不上去" in r.getMessage() for r in caplog.records)


def test_cpu_meter_restarts_when_transcription_begins():
    import queue

    restarts = []
    meter = SimpleNamespace(restart=lambda: restarts.append("restart"))
    events = queue.Queue()
    inference_module._enter_stage(events, meter, "abc", "loading")
    assert restarts == []
    inference_module._enter_stage(events, meter, "abc", "transcribing")
    assert restarts == ["restart"]
    assert [events.get_nowait(), events.get_nowait()] == [("stage", "abc", "loading"), ("stage", "abc", "transcribing")]


def test_the_recording_is_released_once_a_request_is_answered(monkeypatch):
    recordings = [np.zeros(16, dtype=np.float32)]
    recording = weakref.ref(recordings[0])
    monkeypatch.setattr(audio_module, "load_audio", lambda _path: recordings.pop())
    transcript = Transcript("你好", [Segment(0.0, 1.0, "你好", None)], 1.0, 0.5, None, None)
    manager = SimpleNamespace(transcribe=lambda *_args: transcript)
    catalog = SimpleNamespace(get=lambda _model_id: SimpleNamespace(remote=SimpleNamespace()))
    events = queue.Queue()

    inference_module._answer(("job", "org/model", "a.f32", ""), events, manager, catalog, None)
    gc.collect()
    assert recording() is None
    kinds = []
    while not events.empty():
        kinds.append(events.get_nowait()[0])
    assert kinds[-1] == "done"


def _parkable(idle_seconds: int | None) -> tuple[InferenceClient, list[str]]:
    client = InferenceClient(
        SimpleNamespace(model_idle_seconds=idle_seconds), SimpleNamespace(models=[]), lambda _record: None
    )
    calls = []
    client._process = _FakeProcess(alive=True)
    client._process.pid = 4242
    client._hardware = {"state": "ready"}
    client._models = [
        {"id": "org/local", "backend": "local", "state": "ready"},
        {"id": "org/remote", "backend": "remote", "state": "ready"},
    ]
    client._active_at = time.monotonic() - 61
    client._requests = queue.Queue()
    client._shutdown_process = lambda: calls.append("stop")

    def spawn(preload):
        calls.append("spawn" if preload else "spawn without preload")
        client._process = _FakeProcess(alive=True)
        client._parked = False

    client._spawn = spawn
    return client, calls


def test_an_idle_inference_process_is_stopped_once_and_its_local_models_wait_to_load():
    client, calls = _parkable(60)
    client._park_if_idle()
    client._park_if_idle()
    assert calls == ["stop"]
    assert [m["state"] for m in client.snapshot()] == ["prepared", "ready"]
    assert client.hardware() == {"state": "ready"}
    assert client.memory_bytes() is None


@pytest.mark.parametrize(
    "busy",
    [
        lambda client: setattr(client, "_active_at", time.monotonic()),
        lambda client: client._pending.update(job=_Pending(lambda _stage: None, lambda _progress: None)),
        lambda client: client._hardware.update(state="tuning"),
        lambda client: client._hardware.update(state="failed"),
        lambda client: client._models[0].update(state="converting"),
        lambda client: client._models[0].update(state="loading"),
        lambda client: setattr(client._settings, "model_idle_seconds", None),
    ],
)
def test_the_inference_process_stays_while_anything_is_in_progress(busy):
    client, calls = _parkable(60)
    busy(client)
    client._park_if_idle()
    assert calls == []
    assert not client._parked


def test_a_parked_inference_process_is_not_restarted_as_a_crash():
    client, calls = _parkable(60)
    client._park_if_idle()
    client._process.alive = False
    client._restart_after_crash()
    assert calls == ["stop"]


def test_a_job_restarts_a_parked_inference_process_before_sending_its_request():
    client, calls = _parkable(60)
    client._park_if_idle()
    transcript = Transcript("你好", [Segment(0.0, 1.0, "你好", None)], 1.0, 0.5, None, None)
    result = {}

    def run():
        result["transcript"] = client.transcribe("job", "org/local", "a.f32", "", lambda _s: None, lambda _p: None)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert client._requests.get(timeout=5) == ("job", "org/local", "a.f32", "")
    client._handle(("done", "job", transcript.to_dict()))
    worker.join(5)
    assert calls == ["stop", "spawn without preload"]
    assert result["transcript"].text == "你好"


def test_cancelling_a_job_while_the_inference_process_is_parked_does_not_start_it():
    client, calls = _parkable(60)
    client._park_if_idle()
    pending = _Pending(lambda _stage: None, lambda _progress: None)
    client._pending["job"] = pending
    client.cancel("job")
    assert pending.error == "工作已取消"
    assert client._wake(pending) is None
    assert calls == ["stop"]


def test_a_job_that_cannot_restart_the_parked_process_does_not_keep_it_from_parking_again():
    client, calls = _parkable(60)
    client._park_if_idle()

    def broken(preload):
        raise OSError("無法建立行程")

    client._spawn = broken
    with pytest.raises(OSError, match="無法建立行程"):
        client.transcribe("job", "org/local", "a.f32", "", lambda _s: None, lambda _p: None)
    assert client._pending == {}


@pytest.mark.parametrize(
    ("alive", "parked", "states"), [(True, False, ["ready", "ready"]), (False, True, ["prepared", "ready"])]
)
def test_a_failed_idle_shutdown_parks_only_when_the_process_is_gone(caplog, alive, parked, states):
    client, calls = _parkable(60)

    def broken():
        calls.append("stop")
        client._process.alive = alive
        raise PermissionError("拒絕存取")

    client._shutdown_process = broken
    client._park_if_idle()
    client._park_if_idle()
    assert calls == ["stop"]
    assert client._parked is parked
    assert [m["state"] for m in client.snapshot()] == states
    assert any("閒置時結束推論行程失敗" in r.getMessage() for r in caplog.records)
