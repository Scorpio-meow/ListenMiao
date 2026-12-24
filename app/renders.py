from __future__ import annotations

import logging
import re
import secrets
import subprocess
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path

import imageio_ffmpeg

from .audio import DEMUXERS, ERROR_OUTPUT_BYTES, PROBE_TIMEOUT_SECONDS, read_tail
from .config import environment_without_secrets
from .logsetup import log_stderr, remove_tree

log = logging.getLogger(__name__)

SOURCE_NAME = "source"
FINISHED_STATUSES = ("succeeded", "failed", "cancelled")
_SUBTITLES_NAME = "subtitles.ass"
_OUTPUT_NAME = "output.mp4"
_VIDEO_PRESET = "veryfast"
_VIDEO_CRF = "20"
_AUDIO_BITRATE = "192k"
_MISSING_GLYPH = re.compile(r"(glyph )0x[0-9a-f]+", re.IGNORECASE)


class RenderQueueFull(RuntimeError):
    pass


@dataclass
class Render:
    id: str
    job_id: str
    download_name: str
    directory: Path
    seconds: float
    owner: str
    created_at: float = field(default_factory=time.time)
    status: str = "queued"
    progress: float = 0.0
    error: str | None = None
    finished_at: float | None = None
    process: subprocess.Popen | None = None

    @property
    def done(self) -> bool:
        return self.status in FINISHED_STATUSES

    @property
    def output(self) -> Path:
        return self.directory / _OUTPUT_NAME


@dataclass(frozen=True)
class RenderStats:
    queued: int
    running: int
    finished: dict[str, int]


def _filter_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")


class RenderQueue:
    def __init__(
        self,
        work_dir: Path,
        fonts_dir: Path,
        max_queue: int,
        ttl_seconds: int,
        timeout_ratio: float,
        max_frame_pixels: int,
    ) -> None:
        self._work_dir = work_dir
        self._fonts_dir = fonts_dir
        self._max_queue = max_queue
        self._ttl_seconds = ttl_seconds
        self._timeout_ratio = timeout_ratio
        self._max_frame_pixels = max_frame_pixels
        self._renders: dict[str, Render] = {}
        self._pending: deque[str] = deque()
        self._reserved = 0
        self._stopping = False
        self._cond = threading.Condition()
        self._finished: Counter[str] = Counter()
        self._undeleted: list[Path] = []

    def start(self) -> None:
        leftover = sum(1 for _ in self._work_dir.iterdir()) if self._work_dir.is_dir() else 0
        if leftover:
            log.info("清除上次服務留下的 %d 個燒錄暫存資料夾", leftover)
        remove_tree(self._work_dir, log)
        self._work_dir.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._run, name="render-worker", daemon=True).start()

    def stop(self) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
            active = [r for r in self._renders.values() if r.status in ("running", "cancelling")]
            for render in active:
                render.status = "cancelling"
            processes = [r.process for r in active if r.process is not None]
        for process in processes:
            if process.poll() is None:
                process.kill()

    def reserve(self) -> None:
        with self._cond:
            self._purge_expired()
            if len(self._pending) + self._reserved >= self._max_queue:
                raise RenderQueueFull(f"排隊中與上傳中的燒錄工作已達上限 {self._max_queue} 筆，請稍後再試")
            self._reserved += 1

    def release(self) -> None:
        with self._cond:
            self._reserved -= 1

    def new_directory(self) -> tuple[str, Path]:
        render_id = secrets.token_urlsafe(16)
        directory = self._work_dir / render_id
        directory.mkdir(parents=True)
        return render_id, directory

    def submit(
        self,
        render_id: str,
        directory: Path,
        job_id: str,
        subtitles: str,
        download_name: str,
        seconds: float,
        owner: str,
    ) -> Render:
        (directory / _SUBTITLES_NAME).write_text(subtitles, encoding="utf-8")
        with self._cond:
            self._purge_expired()
            if len(self._pending) >= self._max_queue:
                remove_tree(directory, log)
                raise RenderQueueFull(f"排隊中的燒錄工作已達上限 {self._max_queue} 筆，請稍後再試")
            render = Render(render_id, job_id, download_name, directory, seconds, owner)
            self._renders[render_id] = render
            self._pending.append(render_id)
            self._cond.notify()
        log.info("燒錄字幕 %s 由使用者 %s 排入佇列（工作 %s，%.1f 秒）", render_id, owner, job_id, seconds)
        return render

    def busy(self) -> bool:
        with self._cond:
            return self._reserved > 0 or any(not r.done for r in self._renders.values())

    def stats(self) -> RenderStats:
        with self._cond:
            return RenderStats(
                queued=len(self._pending),
                running=sum(1 for r in self._renders.values() if r.status in ("running", "cancelling")),
                finished=dict(self._finished),
            )

    def log_unfinished(self) -> None:
        with self._cond:
            unfinished = [(r.id, r.job_id, r.status) for r in self._renders.values() if not r.done]
        for render_id, job_id, status in unfinished:
            log.warning("服務關閉時燒錄字幕 %s（工作 %s）還沒完成：%s，不會保存影片", render_id, job_id, status)

    def get(self, render_id: str) -> Render | None:
        with self._cond:
            return self._renders.get(render_id)

    def describe(self, render: Render) -> dict:
        with self._cond:
            return {
                "id": render.id,
                "job_id": render.job_id,
                "status": render.status,
                "progress": round(render.progress, 3),
                "error": render.error,
                "filename": render.download_name,
                "created_at": render.created_at,
                "finished_at": render.finished_at,
            }

    def cancel(self, render_id: str) -> bool:
        with self._cond:
            render = self._renders.get(render_id)
            if render is None or render.done:
                return False
            if render.status == "queued":
                self._pending.remove(render_id)
                self._finish(render, "cancelled", None)
                self._discard(render.directory)
                log.info("燒錄字幕 %s 已取消（還在排隊）", render_id)
                return True
            render.status = "cancelling"
            process = render.process
        log.info("燒錄字幕 %s 取消中", render_id)
        if process is not None and process.poll() is None:
            process.kill()
        return True

    def remove_owner(self, owner: str) -> None:
        with self._cond:
            owned = [render for render in self._renders.values() if render.owner == owner]
        for render in owned:
            self.cancel(render.id)
        with self._cond:
            for render in owned:
                self._renders.pop(render.id, None)
                if render.done:
                    self._discard(render.directory)
        if owned:
            log.info("刪除使用者 %s 的 %d 筆燒錄字幕", owner, len(owned))

    def _finish(self, render: Render, status: str, error: str | None) -> None:
        render.status = status
        render.error = error
        render.finished_at = time.time()
        render.process = None
        self._finished[status] += 1
        kept = [r for r in self._renders.values() if r.status == "succeeded"]
        while len(kept) > self._max_queue:
            busiest, _ = Counter(r.owner for r in kept).most_common(1)[0]
            oldest = min((r for r in kept if r.owner == busiest), key=lambda r: r.finished_at or 0)
            kept.remove(oldest)
            del self._renders[oldest.id]
            self._discard(oldest.directory)
            log.info(
                "燒好的影片超過 %d 支，刪除影片最多的使用者 %s 最舊的燒錄字幕 %s", self._max_queue, busiest, oldest.id
            )

    def _discard(self, directory: Path) -> None:
        remove_tree(directory, log)
        if directory.exists():
            self._undeleted.append(directory)

    def _purge_expired(self) -> None:
        undeleted, self._undeleted = self._undeleted, []
        for directory in undeleted:
            self._discard(directory)
        cutoff = time.time() - self._ttl_seconds
        expired = [r for r in self._renders.values() if r.done and (r.finished_at or 0) < cutoff]
        for render in expired:
            del self._renders[render.id]
            self._discard(render.directory)
        if expired:
            log.info("已清除 %d 筆過期的燒錄字幕", len(expired))

    def _command(self) -> list[str]:
        return [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            DEMUXERS,
            "-max_pixels",
            str(self._max_frame_pixels),
            "-i",
            SOURCE_NAME,
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            "-vf",
            f"subtitles={_SUBTITLES_NAME}:fontsdir='{_filter_path(self._fonts_dir)}'",
            "-c:v",
            "libx264",
            "-preset",
            _VIDEO_PRESET,
            "-crf",
            _VIDEO_CRF,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            _AUDIO_BITRATE,
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-nostats",
            "-y",
            _OUTPUT_NAME,
        ]

    def _render(self, render: Render) -> None:
        log.info("燒錄字幕 %s 開始，已排隊 %.1f 秒", render.id, time.time() - render.created_at)
        started = time.perf_counter()
        process = subprocess.Popen(
            self._command(),
            cwd=render.directory,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment_without_secrets(),
        )
        with self._cond:
            render.process = process
            cancelled = render.status == "cancelling"
            render.status = "cancelling" if cancelled else "running"
        if cancelled:
            process.kill()
        limit = PROBE_TIMEOUT_SECONDS + render.seconds * self._timeout_ratio
        timed_out = threading.Event()

        def stop_overdue() -> None:
            timed_out.set()
            process.kill()

        timer = threading.Timer(limit, stop_overdue)
        timer.daemon = True
        timer.start()
        errors: list[bytes] = []
        reader = threading.Thread(
            target=lambda: errors.append(read_tail(process.stderr, ERROR_OUTPUT_BYTES)),
            name="render-stderr",
            daemon=True,
        )
        reader.start()
        for line in process.stdout:
            key, _, value = line.strip().partition(b"=")
            if key == b"out_time_us" and value.isdigit() and render.seconds > 0:
                with self._cond:
                    render.progress = min(int(value) / 1_000_000 / render.seconds, 1.0)
        code = process.wait()
        timer.cancel()
        reader.join()
        stderr = _MISSING_GLYPH.sub(r"\1（字元不記錄）", b"".join(errors).decode("utf-8", errors="replace"))
        (render.directory / SOURCE_NAME).unlink(missing_ok=True)
        with self._cond:
            if render.status == "cancelling":
                self._finish(render, "cancelled", None)
                render.output.unlink(missing_ok=True)
                log.info("燒錄字幕 %s 已取消", render.id)
            elif timed_out.is_set():
                self._finish(
                    render,
                    "failed",
                    f"燒錄超過 {limit:.0f} 秒還沒完成，已中止（上限是影片長度的 {self._timeout_ratio:g} 倍，"
                    "見 ASR_RENDER_TIMEOUT_RATIO）",
                )
                render.output.unlink(missing_ok=True)
                log.error("燒錄字幕 %s 超過 %.0f 秒還沒完成，已中止", render.id, limit)
            elif code != 0:
                self._finish(render, "failed", f"燒錄字幕失敗（結束碼 {code}），原因記在服務日誌")
                log.error("燒錄字幕 %s 失敗（結束代碼 %d），錯誤輸出：\n%s", render.id, code, stderr.strip())
            else:
                render.progress = 1.0
                self._finish(render, "succeeded", None)
                log.info("燒錄字幕 %s 完成，耗時 %.1f 秒", render.id, time.perf_counter() - started)
                log_stderr(log, f"燒錄字幕 {render.id} 的 ffmpeg", stderr)

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._pending and not self._stopping:
                    self._cond.wait(timeout=60)
                    self._purge_expired()
                if self._stopping:
                    return
                render = self._renders[self._pending.popleft()]
                render.status = "running"
            try:
                self._render(render)
            except Exception:
                log.exception("燒錄字幕 %s 無法執行", render.id)
                with self._cond:
                    self._finish(render, "failed", "燒錄字幕無法執行，原因記在服務日誌")
            with self._cond:
                if render.id not in self._renders:
                    self._discard(render.directory)
