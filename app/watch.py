from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .audio import AudioDecodeError
from .config import WatchSettings
from .exports import ExportContext, render
from .files import write_atomic
from .glossary import GlossaryError
from .hotwords import HotwordsError
from .jobs import Job, JobQueue, JobStatus, QueueFull
from .logsetup import one_line

log = logging.getLogger(__name__)

MEDIA_EXTENSIONS = frozenset(
    {".m4a", ".mp3", ".wav", ".flac", ".ogg", ".opus", ".webm", ".mp4", ".mov", ".aac", ".wma", ".amr", ".mkv", ".avi"}
)
ERROR_SUFFIX = ".error.txt"


def output_path(source: Path, fmt: str) -> Path:
    return source.with_name(f"{source.name}.{fmt}")


def error_path(source: Path) -> Path:
    return source.with_name(source.name + ERROR_SUFFIX)


def _reason(exc: OSError) -> str:
    return exc.strerror or type(exc).__name__


class FolderWatcher:
    def __init__(
        self,
        settings: WatchSettings,
        queue: JobQueue,
        enqueue: Callable[[Path], Job],
        font: str,
    ) -> None:
        self._settings = settings
        self._queue = queue
        self._enqueue = enqueue
        self._font = font
        self._lock = threading.Lock()
        self._seen: dict[Path, tuple[int, float]] = {}
        self._active: dict[Path, str] = {}
        self._deferred: set[Path] = set()
        self._rejected: set[Path] = set()
        self._error: str | None = None
        self._processed = 0

    def start(self) -> None:
        log.info(
            "監看資料夾 %s，每 %d 秒檢查一次：模型 %s，說話者 %s，標點 %s，輸出 %s",
            self._settings.directory,
            self._settings.poll_seconds,
            self._settings.model,
            self._settings.speakers,
            "開" if self._settings.punctuation else "關",
            "、".join(self._settings.formats),
        )
        threading.Thread(target=self._run, name="folder-watch", daemon=True).start()

    def status(self) -> dict:
        with self._lock:
            return {
                "directory": self._settings.directory.name,
                "model": self._settings.model,
                "speakers": self._settings.speakers,
                "punctuation": self._settings.punctuation,
                "formats": list(self._settings.formats),
                "active": len(self._active),
                "processed": self._processed,
                "error": self._error,
            }

    def _done(self, source: Path) -> bool:
        if error_path(source).exists():
            return True
        return all(output_path(source, fmt).exists() for fmt in self._settings.formats)

    def _candidates(self) -> list[Path]:
        return sorted(
            p
            for p in self._settings.directory.iterdir()
            if p.is_file() and p.suffix.lower() in MEDIA_EXTENSIONS and not p.name.startswith((".", "~$"))
        )

    def _finish(self, source: Path, job: Job) -> None:
        if job.status is JobStatus.SUCCEEDED and job.transcript is not None:
            context = ExportContext(title=job.filename, font=self._font, video_size=job.video_size)
            for fmt in self._settings.formats:
                target = output_path(source, fmt)
                if not target.exists():
                    write_atomic(target, render(job.transcript, fmt, context))
            log.info("監看資料夾：%s 完成，已寫出 %s", one_line(source.name), "、".join(self._settings.formats))
        else:
            message = job.error or ("已取消" if job.status is JobStatus.CANCELLED else "辨識失敗")
            write_atomic(error_path(source), f"{message}\n刪除這個檔案即可重新辨識。\n")
            log.warning("監看資料夾：%s 沒有完成（%s）", one_line(source.name), message)
        with self._lock:
            self._processed += 1

    def _check_active(self) -> list[str]:
        unwritten = []
        for source, job_id in list(self._active.items()):
            job = self._queue.get(job_id)
            if job is None:
                log.warning("監看資料夾：%s 的工作 %s 已不在佇列裡，不會寫出結果", one_line(source.name), job_id)
                with self._lock:
                    del self._active[source]
                continue
            if not job.done:
                continue
            try:
                self._finish(source, job)
            except OSError as exc:
                unwritten.append(f"{one_line(source.name)}（{_reason(exc)}）")
                continue
            with self._lock:
                del self._active[source]
        return unwritten

    def _set_error(self, message: str | None) -> None:
        with self._lock:
            previous, self._error = self._error, message
        if message is not None and message != previous:
            log.warning("監看資料夾：%s", one_line(message))
        elif message is None and previous is not None:
            log.info("監看資料夾恢復正常")

    def _submit(self, source: Path) -> str | None:
        if source in self._rejected:
            probe = source.with_name(source.name + ".probe.txt")
            try:
                write_atomic(probe, source.name)
                probe.unlink()
            except OSError as failed:
                return f"{one_line(source.name)}（無法辨識；{_reason(failed)}）"
            self._rejected.discard(source)
        try:
            job = self._enqueue(source)
        except QueueFull:
            if source not in self._deferred:
                self._deferred.add(source)
                log.info("監看資料夾：排隊已滿，%s 稍後再送", one_line(source.name))
            return None
        except GlossaryError:
            raise
        except OSError as exc:
            return f"{one_line(source.name)}（{_reason(exc)}）"
        except Exception as exc:
            expected = isinstance(exc, AudioDecodeError | HotwordsError)
            reason = str(exc) if expected else "處理這個檔案時發生未預期的錯誤，原因記在服務日誌"
            if not expected:
                log.exception("監看資料夾：處理 %s 時發生未預期的錯誤", one_line(source.name))
            try:
                write_atomic(error_path(source), f"{reason}\n刪除這個檔案即可重新辨識。\n")
            except OSError as failed:
                if not isinstance(exc, HotwordsError):
                    self._rejected.add(source)
                return f"{one_line(source.name)}（{reason}；{_reason(failed)}）"
            log.warning("監看資料夾：%s 無法辨識（%s）", one_line(source.name), reason)
            return None
        self._deferred.discard(source)
        with self._lock:
            self._active[source] = job.id
        log.info("監看資料夾：%s 送出辨識，工作 %s", one_line(source.name), job.id)
        return None

    def scan(self) -> None:
        try:
            candidates = self._candidates()
        except OSError as exc:
            self._check_active()
            self._set_error(f"無法讀取監看資料夾：{_reason(exc)}")
            return
        unwritten = self._check_active()
        current = {}
        for source in candidates:
            if source in self._active or self._done(source):
                continue
            try:
                stat = source.stat()
            except OSError:
                continue
            signature = (stat.st_size, stat.st_mtime)
            current[source] = signature
            if self._seen.get(source) != signature:
                self._rejected.discard(source)
            elif stat.st_size > 0:
                try:
                    problem = self._submit(source)
                except GlossaryError as exc:
                    self._set_error(str(exc))
                    return
                if problem is not None:
                    unwritten.append(problem)
        self._seen = current
        self._set_error(f"無法寫出結果，下次檢查會再試：{'、'.join(unwritten)}" if unwritten else None)

    def _run(self) -> None:
        while True:
            try:
                self.scan()
            except Exception:
                log.exception("監看資料夾檢查失敗")
                self._set_error("檢查失敗，原因記在服務日誌")
            time.sleep(self._settings.poll_seconds)
