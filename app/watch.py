from __future__ import annotations

import errno
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .audio import AudioDecodeError
from .config import WatchSettings
from .exports import ExportBusy, ExportContext, render_in_turn
from .files import write_atomic
from .glossary import GlossaryError
from .hotwords import HotwordsError
from .identity import ADMIN_ID
from .jobs import Job, JobQueue, JobStatus, QueueFull
from .logsetup import one_line
from .transcript import plain_line

log = logging.getLogger(__name__)

MEDIA_EXTENSIONS = frozenset(
    {".m4a", ".mp3", ".wav", ".flac", ".ogg", ".opus", ".webm", ".mp4", ".mov", ".aac", ".wma", ".amr", ".mkv", ".avi"}
)
ERROR_SUFFIX = ".error.txt"
_PARTIAL_SUFFIX = ".partial"
_MAX_NAME_UNITS = 255
_NAME_TOO_LONG = "檔名太長，請改短"
_UNEXPECTED = "處理這個檔案時發生未預期的錯誤，原因記在服務日誌"


class SourceMoved(Exception):
    pass


def output_path(source: Path, fmt: str) -> Path:
    return source.with_name(f"{source.name}.{fmt}")


def error_path(source: Path) -> Path:
    return source.with_name(source.name + ERROR_SUFFIX)


def _reason(exc: OSError) -> str:
    if exc.errno == errno.ENAMETOOLONG:
        return _NAME_TOO_LONG
    return exc.strerror or type(exc).__name__


def _shown(source: Path) -> str:
    return one_line(plain_line(source.name)) or "檔名無法顯示的檔案"


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _name_units(name: str) -> int:
    if os.name == "nt":
        return len(name.encode("utf-16-le", "surrogatepass")) // 2
    return len(os.fsencode(name))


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
        self._outside: set[Path] = set()
        self._crashed: set[Path] = set()
        self._error: str | None = None
        self._processed = 0

    def start(self) -> None:
        log.info(
            "監看資料夾 %s，每 %d 秒檢查一次：模型 %s，說話者 %s，標點 %s，輸出 %s",
            plain_line(str(self._settings.directory)),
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
                "directory": plain_line(self._settings.directory.name),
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
            if p.suffix.lower() in MEDIA_EXTENSIONS and not p.name.startswith((".", "~$"))
        )

    def _inside(self, source: Path) -> bool:
        if not _is_link(source) and source.resolve().parent == self._settings.directory.resolve():
            self._outside.discard(source)
            return True
        if source not in self._outside:
            self._outside.add(source)
            log.warning("監看資料夾：略過 %s，它是連結，或指到監看資料夾外面", _shown(source))
        return False

    def require_inside(self, source: Path) -> None:
        if not self._inside(source):
            raise SourceMoved(source.name)

    def _name_fits(self, source: Path) -> bool:
        written = [error_path(source), *(output_path(source, fmt) for fmt in self._settings.formats)]
        return all(_name_units(path.name + _PARTIAL_SUFFIX) <= _MAX_NAME_UNITS for path in written)

    def _failure(self, source: Path, exc: Exception) -> str:
        if isinstance(exc, OSError):
            return f"{_shown(source)}（{_reason(exc)}）"
        if source not in self._crashed:
            self._crashed.add(source)
            log.error("監看資料夾：處理 %s 時發生未預期的錯誤", _shown(source), exc_info=exc)
        return f"{_shown(source)}（{_UNEXPECTED}）"

    def _finish(self, source: Path, job: Job) -> None:
        if job.status is JobStatus.SUCCEEDED and job.transcript is not None:
            context = ExportContext(title=job.filename, font=self._font, video_size=job.video_size)
            for fmt in self._settings.formats:
                target = output_path(source, fmt)
                if not target.exists():
                    write_atomic(target, render_in_turn(ADMIN_ID, job.transcript, fmt, context))
            self._queue.mark_written_out(job.id)
            log.info("監看資料夾：%s 完成，已寫出 %s", _shown(source), "、".join(self._settings.formats))
        else:
            message = job.error or ("已取消" if job.status is JobStatus.CANCELLED else "辨識失敗")
            write_atomic(error_path(source), f"{plain_line(message)}\n刪除這個檔案即可重新辨識。\n")
            log.warning("監看資料夾：%s 沒有完成（%s）", _shown(source), message)
        with self._lock:
            self._processed += 1

    def _check_active(self) -> list[str]:
        unwritten = []
        for source, job_id in list(self._active.items()):
            job = self._queue.get(job_id)
            if job is None:
                log.warning("監看資料夾：%s 的工作 %s 已不在佇列裡，不會寫出結果", _shown(source), job_id)
                with self._lock:
                    del self._active[source]
                continue
            if not job.done:
                continue
            try:
                self._finish(source, job)
            except ExportBusy:
                continue
            except Exception as exc:
                unwritten.append(self._failure(source, exc))
                continue
            self._crashed.discard(source)
            with self._lock:
                del self._active[source]
        return unwritten

    def _set_error(self, message: str | None) -> None:
        message = plain_line(message) if message is not None else None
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
                write_atomic(probe, _shown(source))
                probe.unlink()
            except OSError as failed:
                return f"{_shown(source)}（無法辨識；{_reason(failed)}）"
            self._rejected.discard(source)
        if not self._inside(source):
            return None
        try:
            job = self._enqueue(source)
        except QueueFull:
            if source not in self._deferred:
                self._deferred.add(source)
                log.info("監看資料夾：排隊已滿，%s 稍後再送", _shown(source))
            return None
        except SourceMoved:
            return None
        except GlossaryError:
            raise
        except OSError as exc:
            return f"{_shown(source)}（{_reason(exc)}）"
        except Exception as exc:
            expected = isinstance(exc, AudioDecodeError | HotwordsError)
            reason = str(exc) if expected else _UNEXPECTED
            if not expected:
                log.exception("監看資料夾：處理 %s 時發生未預期的錯誤", _shown(source))
            try:
                write_atomic(error_path(source), f"{plain_line(reason)}\n刪除這個檔案即可重新辨識。\n")
            except OSError as failed:
                if not isinstance(exc, HotwordsError):
                    self._rejected.add(source)
                return f"{_shown(source)}（{reason}；{_reason(failed)}）"
            log.warning("監看資料夾：%s 無法辨識（%s）", _shown(source), reason)
            return None
        self._deferred.discard(source)
        with self._lock:
            self._active[source] = job.id
        log.info("監看資料夾：%s 送出辨識，工作 %s", _shown(source), job.id)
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
            if source in self._active:
                continue
            try:
                problem = self._consider(source, current)
            except GlossaryError as exc:
                self._set_error(str(exc))
                return
            except Exception as exc:
                problem = self._failure(source, exc)
            if problem is not None:
                unwritten.append(problem)
        self._seen = current
        self._outside.intersection_update(candidates)
        self._crashed.intersection_update([*candidates, *self._active])
        self._set_error(f"無法寫出結果，下次檢查會再試：{'、'.join(unwritten)}" if unwritten else None)

    def _consider(self, source: Path, current: dict[Path, tuple[int, float]]) -> str | None:
        if not _is_link(source):
            if not source.is_file():
                return None
            if not self._name_fits(source):
                return f"{_shown(source)}（{_NAME_TOO_LONG}）"
            if self._done(source):
                return None
        if not self._inside(source):
            return None
        try:
            stat = source.stat()
        except FileNotFoundError:
            return None
        signature = (stat.st_size, stat.st_mtime)
        current[source] = signature
        if self._seen.get(source) != signature:
            self._rejected.discard(source)
            return None
        return self._submit(source) if stat.st_size > 0 else None

    def _run(self) -> None:
        while True:
            try:
                self.scan()
            except Exception:
                log.exception("監看資料夾檢查失敗")
                self._set_error("檢查失敗，原因記在服務日誌")
            time.sleep(self._settings.poll_seconds)
