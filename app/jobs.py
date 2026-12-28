from __future__ import annotations

import functools
import json
import logging
import math
import os
import re
import secrets
import threading
import time
from collections import Counter, deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from pathlib import Path

from .files import write_atomic
from .glossary import Glossaries, GlossaryError
from .identity import ADMIN_ID, Principal
from .inference import InferenceClient, InferenceError
from .logsetup import remove_tree
from .punctuation import PunctuationError, PunctuationService
from .speakers import NO_SPEECH, DiarizationError, DiarizationRun, SpeakerService
from .transcript import Segment, Speaker, Transcript
from .voices import Match, Voiceprint

log = logging.getLogger(__name__)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


FINISHED_STATUSES = (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED)


class QueueFull(RuntimeError):
    pass


class SpeakerNotFound(LookupError):
    pass


class SegmentNotFound(LookupError):
    pass


class RevisionConflict(RuntimeError):
    pass


class TranscriptInvalid(ValueError):
    pass


SPEAKERS_OFF = "off"
SPEAKERS_AUTO = "auto"
STAGE_STARTING = "starting"
JOB_STAGES = (STAGE_STARTING, "preparing", "loading", "transcribing", "punctuating", "diarizing")
_SPEAKER_ID = re.compile(r"S[1-9][0-9]{0,3}")
_TIME_SLACK_SECONDS = 0.01
_PROGRESS_LOG_STEPS = 10
_HEARTBEAT_SECONDS = 300
_MAX_SPEAKERS = 200
_MAX_OWNER_RESULTS = 1000
_MAX_OWNER_RESULT_BYTES = 512 * 1024**2
_RESULT_GONE = "找不到這個工作的辨識結果，可能已過期"
_JOB_UNEXPECTED = "辨識時發生未預期的錯誤，原因記在服務日誌"
_SPEAKERS_UNEXPECTED = "沒辦法開始分辨說話者，原因記在服務日誌"


@dataclass
class Job:
    id: str
    model_id: str
    filename: str
    audio_path: Path
    audio_seconds: float
    video_size: tuple[int, int] | None
    speakers_mode: str
    punctuation: bool
    hotwords: str
    owner: str
    public: bool = False
    shared_with: frozenset[str] = frozenset()
    discard: bool = False
    created_at: float = field(default_factory=time.time)
    status: JobStatus = JobStatus.QUEUED
    stage: str | None = None
    started_at: float | None = None
    stage_started_at: float | None = None
    stage_seconds: Counter[str] = field(default_factory=Counter)
    progress: float | None = None
    progress_step: int = 0
    speakers_progress: float | None = None
    speakers_progress_step: int = 0
    finished_at: float | None = None
    edited_at: float | None = None
    written_out: bool = False
    transcript: Transcript | None = None
    speaker_voiceprints: dict[str, Voiceprint] = field(default_factory=dict)
    voiceprint_model: str | None = None
    error: str | None = None
    punctuation_error: str | None = None
    revision: int = 0
    cancel_requested: bool = False
    stored_bytes: int = 0
    removed: bool = False
    lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    @property
    def done(self) -> bool:
        return self.status in FINISHED_STATUSES

    @property
    def last_change(self) -> float | None:
        return self.edited_at or self.finished_at

    @property
    def keep_order(self) -> tuple[int, float]:
        if self.revision:
            return 2, self.last_change
        return 0 if self.written_out else 1, self.finished_at

    @property
    def shared(self) -> bool:
        return self.public or bool(self.shared_with)

    def expired(self, cutoff: float) -> bool:
        return self.done and self.last_change is not None and self.last_change < cutoff

    def readable_by(self, viewer: Principal) -> bool:
        return viewer.admin or viewer.id == self.owner or self.public or viewer.id in self.shared_with


@dataclass(frozen=True)
class RunningJob:
    stage: str
    seconds: float
    stage_seconds: float
    audio_seconds: float
    progress: float | None
    speakers_progress: float | None


@dataclass(frozen=True)
class JobStats:
    queued: int
    running: int
    queue_limit: int
    started: int
    wait_seconds: float
    finished: dict[tuple[str, str], int]
    audio_seconds: dict[str, float]
    processing_seconds: dict[str, float]
    total_seconds: dict[str, float]
    stage_counts: dict[str, int]
    stage_seconds: dict[str, float]
    current: RunningJob | None


class JobQueue:
    def __init__(
        self,
        inference: InferenceClient,
        speakers: SpeakerService | None,
        punctuation: PunctuationService | None,
        glossaries: Glossaries,
        work_dir: Path,
        results_dir: Path,
        max_queue: int,
        ttl_seconds: int,
    ) -> None:
        self._inference = inference
        self._speakers = speakers
        self._punctuation = punctuation
        self._glossaries = glossaries
        self._work_dir = work_dir
        self._results_dir = results_dir
        self._max_queue = max_queue
        self._ttl_seconds = ttl_seconds
        self._jobs: dict[str, Job] = {}
        self._pending: deque[str] = deque()
        self._reserved = 0
        self._active_run: DiarizationRun | None = None
        self._stopping = False
        self._cond = threading.Condition()
        self._started_count = 0
        self._wait_seconds = 0.0
        self._finished_counts: Counter[tuple[str, str]] = Counter()
        self._audio_seconds: Counter[str] = Counter()
        self._processing_seconds: Counter[str] = Counter()
        self._total_seconds: Counter[str] = Counter()
        self._stage_counts: Counter[str] = Counter()
        self._stage_seconds: Counter[str] = Counter()

    def start(self) -> None:
        leftover = sum(1 for _ in self._work_dir.iterdir()) if self._work_dir.is_dir() else 0
        if leftover:
            log.info("清除上次服務留下的 %d 個工作暫存檔", leftover)
        remove_tree(self._work_dir, log)
        self._work_dir.mkdir(parents=True, exist_ok=True)
        self._results_dir.mkdir(parents=True, exist_ok=True)
        self._restore_results()
        threading.Thread(target=self._run, name="transcription-worker", daemon=True).start()

    def stop(self) -> None:
        with self._cond:
            self._stopping = True
            run = self._active_run
            self._cond.notify_all()
        if run is not None:
            run.kill()
        if self._punctuation is not None:
            self._punctuation.kill()

    def _result_path(self, job_id: str) -> Path:
        return self._results_dir / f"{job_id}.json"

    def _persist(self, job: Job) -> int:
        record = {
            "id": job.id,
            "model_id": job.model_id,
            "filename": job.filename,
            "audio_seconds": job.audio_seconds,
            "video_size": job.video_size,
            "speakers_mode": job.speakers_mode,
            "punctuation": job.punctuation,
            "hotwords": job.hotwords,
            "owner": job.owner,
            "public": job.public,
            "shared_with": sorted(job.shared_with),
            "created_at": job.created_at,
            "finished_at": job.finished_at,
            "edited_at": job.edited_at,
            "written_out": job.written_out,
            "punctuation_error": job.punctuation_error,
            "revision": job.revision,
            "transcript": job.transcript.to_dict(),
            "speaker_voiceprints": {sid: v.to_json() for sid, v in job.speaker_voiceprints.items()},
            "voiceprint_model": job.voiceprint_model,
        }
        content = json.dumps(record, ensure_ascii=False).encode("utf-8")
        write_atomic(self._result_path(job.id), content)
        return len(content)

    def _save(self, job: Job, **changes: object) -> bool:
        if not self._write(job, **changes):
            return False
        with self._cond:
            self._trim(job)
        return True

    def _write(self, job: Job, **changes: object) -> bool:
        size = self._persist(replace(job, **changes))
        with self._cond:
            if job.removed:
                self._delete_result(job)
                return False
            for name, value in changes.items():
                setattr(job, name, value)
            job.stored_bytes = size
            return True

    def _trim(self, latest: Job) -> None:
        saved = latest.status is JobStatus.SUCCEEDED
        same = [
            j
            for j in self._jobs.values()
            if j.owner == latest.owner and j.done and (j.status is JobStatus.SUCCEEDED) == saved
        ]
        count, size = len(same), sum(j.stored_bytes for j in same)
        if count <= _MAX_OWNER_RESULTS and size <= _MAX_OWNER_RESULT_BYTES:
            return
        dropped = 0
        for job in sorted(
            (j for j in same if j is not latest and j.finished_at is not None), key=lambda j: j.keep_order
        ):
            if count <= _MAX_OWNER_RESULTS and size <= _MAX_OWNER_RESULT_BYTES:
                break
            self._drop(job)
            count, size, dropped = count - 1, size - job.stored_bytes, dropped + 1
        if dropped:
            log.warning(
                "使用者 %s 保留的工作超過 %d 筆或 %d MB，已刪除他較舊的 %d 筆%s",
                latest.owner,
                _MAX_OWNER_RESULTS,
                _MAX_OWNER_RESULT_BYTES // 1024**2,
                dropped,
                "辨識結果" if saved else "失敗或取消的工作",
            )

    def _restore_results(self) -> None:
        cutoff = time.time() - self._ttl_seconds
        restored = 0
        expired = 0
        for path in self._results_dir.glob("*.json"):
            try:
                content = path.read_bytes()
                record = json.loads(content.decode("utf-8"))
                if (record.get("edited_at") or record["finished_at"]) < cutoff:
                    path.unlink(missing_ok=True)
                    expired += 1
                    continue
                job = Job(
                    id=record["id"],
                    model_id=record["model_id"],
                    filename=record["filename"],
                    audio_path=self._work_dir / f"{record['id']}.f32",
                    audio_seconds=record["audio_seconds"],
                    video_size=_video_size(record.get("video_size")),
                    speakers_mode=record.get("speakers_mode", SPEAKERS_OFF),
                    punctuation=record.get("punctuation", False),
                    hotwords=record.get("hotwords", ""),
                    owner=record.get("owner", ADMIN_ID),
                    public=record.get("public", False),
                    shared_with=frozenset(record.get("shared_with", [])),
                    created_at=record["created_at"],
                    status=JobStatus.SUCCEEDED,
                    finished_at=record["finished_at"],
                    edited_at=record.get("edited_at"),
                    written_out=record.get("written_out", False),
                    punctuation_error=record.get("punctuation_error"),
                    revision=record.get("revision", 0),
                    transcript=_without_empty_speakers(Transcript.from_dict(record["transcript"])),
                    speaker_voiceprints={
                        sid: Voiceprint.from_json(data) for sid, data in record.get("speaker_voiceprints", {}).items()
                    },
                    voiceprint_model=record.get("voiceprint_model"),
                    stored_bytes=len(content),
                )
                self._jobs[job.id] = job
                restored += 1
            except (OSError, ValueError, KeyError, TypeError):
                bad = path.with_suffix(".bad")
                try:
                    path.replace(bad)
                except OSError as exc:
                    log.exception("無法讀取保存的結果 %s，也無法改名（%s），下次啟動會再試一次", path.name, exc)
                else:
                    log.exception("無法讀取保存的結果 %s，已改名為 %s", path.name, bad.name)
        if expired:
            log.info("刪除 %d 筆過期的辨識結果", expired)
        if restored:
            log.info("已載入 %d 筆保存的辨識結果", restored)
        if self._speakers is not None:
            self._settle_voiceprint_models(self._speakers)

    def _settle_voiceprint_models(self, speakers: SpeakerService) -> None:
        lengths = {
            job.id: next(iter(job.speaker_voiceprints.values())).length
            for job in sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            if job.speaker_voiceprints
        }
        if not lengths:
            return
        model, voices = speakers.voiceprint_model, speakers.voices
        known = next((length for jid, length in lengths.items() if self._jobs[jid].voiceprint_model == model), None)
        if known is not None:
            voices.expect_length(known)
        settled = []
        for job_id, length in lengths.items():
            job = self._jobs[job_id]
            if job.voiceprint_model is not None or voices.vector_length not in (None, length):
                continue
            if voices.vector_length is None:
                voices.expect_length(length)
            job.voiceprint_model = model
            settled.append(job)
        if settled:
            log.info("%d 筆舊版留下的辨識結果補上目前的聲紋模型 %s", len(settled), model)
            threading.Thread(target=self._write_all, args=(settled,), name="voiceprint-models", daemon=True).start()

    def _write_all(self, jobs: list[Job]) -> None:
        for job in jobs:
            if self._stopping:
                return
            try:
                with job.lock:
                    if not job.removed:
                        self._write(job)
            except OSError as exc:
                log.warning("無法更新工作 %s 保存的結果，下次啟動會再試：%s", job.id, exc)

    def _usable_voiceprints(self, job: Job) -> dict[str, Voiceprint]:
        if self._speakers is None or not job.speaker_voiceprints:
            return job.speaker_voiceprints
        if job.voiceprint_model not in (None, self._speakers.voiceprint_model):
            return {}
        length = self._speakers.voices.vector_length
        return {sid: v for sid, v in job.speaker_voiceprints.items() if length in (None, v.length)}

    def reserve(self) -> None:
        with self._cond:
            self._purge_expired()
            if len(self._pending) + self._reserved >= self._max_queue:
                raise QueueFull(f"目前排隊中與上傳中的工作已達上限 {self._max_queue} 筆，請稍後再試")
            self._reserved += 1

    def release(self) -> None:
        with self._cond:
            self._reserved -= 1

    def require_room(self) -> None:
        with self._cond:
            self._purge_expired()
            if len(self._pending) >= self._max_queue:
                raise QueueFull(f"目前排隊中的工作已達上限 {self._max_queue} 筆，請稍後再試")

    def submit(
        self,
        model_id: str,
        filename: str,
        decoded: Path,
        audio_seconds: float,
        video_size: tuple[int, int] | None,
        speakers_mode: str,
        punctuation: bool,
        hotwords: str,
        owner: str,
    ) -> Job:
        job_id = secrets.token_hex(16)
        audio_path = self._work_dir / f"{job_id}.f32"
        os.replace(decoded, audio_path)
        with self._cond:
            try:
                self.require_room()
            except QueueFull:
                audio_path.unlink(missing_ok=True)
                raise
            job = Job(
                id=job_id,
                model_id=model_id,
                filename=filename,
                audio_path=audio_path,
                audio_seconds=audio_seconds,
                video_size=video_size,
                speakers_mode=speakers_mode,
                punctuation=punctuation,
                hotwords=hotwords,
                owner=owner,
            )
            self._jobs[job_id] = job
            self._pending.append(job_id)
            self._cond.notify()
        log.info(
            "工作 %s 由使用者 %s 排入佇列：%s（%.1f 秒）→ %s，說話者 %s，標點 %s，熱詞 %d 字",
            job_id,
            owner,
            filename,
            audio_seconds,
            model_id,
            speakers_mode,
            "開" if punctuation else "關",
            len(hotwords),
        )
        return job

    def log_unfinished(self) -> None:
        with self._cond:
            unfinished = [
                (j.id, j.filename, f"{j.status.value}・{j.stage}" if j.stage else j.status.value)
                for j in self._jobs.values()
                if not j.done
            ]
        for job_id, filename, state in unfinished:
            log.warning("服務關閉時工作 %s（%s）還沒完成：%s，不會保存結果", job_id, filename, state)

    def busy(self) -> bool:
        with self._cond:
            return (
                bool(self._pending)
                or self._reserved > 0
                or any(j.status is JobStatus.RUNNING for j in self._jobs.values())
            )

    def get(self, job_id: str) -> Job | None:
        with self._cond:
            return self._jobs.get(job_id)

    def summaries(self, viewer: Principal) -> list[dict]:
        with self._cond:
            readable = [j for j in self._jobs.values() if j.readable_by(viewer)]
            jobs = sorted(readable, key=lambda j: j.created_at, reverse=True)
            return [
                {
                    "id": j.id,
                    "model": j.model_id,
                    "filename": j.filename,
                    "audio_seconds": round(j.audio_seconds, 2),
                    "status": j.status.value,
                    "stage": j.stage,
                    "created_at": j.created_at,
                    "finished_at": j.finished_at,
                    "segments": len(j.transcript.segments) if j.transcript is not None else None,
                    "owner": j.owner,
                    "mine": j.owner == viewer.id,
                    "shared": j.shared and (viewer.admin or j.owner == viewer.id),
                }
                for j in jobs
            ]

    def shared_count(self, owner: str) -> int:
        with self._cond:
            return sum(1 for j in self._jobs.values() if j.owner == owner and j.shared)

    def stats(self) -> JobStats:
        with self._cond:
            running = [j for j in self._jobs.values() if j.status is JobStatus.RUNNING]
            return JobStats(
                queued=len(self._pending),
                running=len(running),
                queue_limit=self._max_queue,
                started=self._started_count,
                wait_seconds=self._wait_seconds,
                finished=dict(self._finished_counts),
                audio_seconds=dict(self._audio_seconds),
                processing_seconds=dict(self._processing_seconds),
                total_seconds=dict(self._total_seconds),
                stage_counts=dict(self._stage_counts),
                stage_seconds=dict(self._stage_seconds),
                current=_running_job(running[0]) if running else None,
            )

    def _record_finished(self, job: Job) -> None:
        self._finished_counts[(job.model_id, job.status.value)] += 1
        if job.status is JobStatus.SUCCEEDED:
            self._audio_seconds[job.model_id] += job.transcript.audio_seconds
            self._processing_seconds[job.model_id] += job.transcript.processing_seconds
            self._total_seconds[job.model_id] += _elapsed(job.started_at, job.finished_at)
            self._stage_counts.update(job.stage_seconds.keys())
            self._stage_seconds.update(job.stage_seconds)

    def cancel(self, job_id: str) -> bool:
        with self._cond:
            job = self._jobs.get(job_id)
            if job is None or job.done:
                return False
            if job.status is JobStatus.QUEUED:
                self._pending.remove(job_id)
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
                self._record_finished(job)
                try:
                    job.audio_path.unlink(missing_ok=True)
                except OSError as exc:
                    log.warning("無法刪除工作 %s 的錄音：%s", job_id, exc)
                self._trim(job)
                log.info("工作 %s 已取消", job_id)
                return True
            if job.cancel_requested:
                return True
            job.cancel_requested = True
            run = self._active_run
            punctuating = job.stage == "punctuating"
        log.info("工作 %s 取消中", job_id)
        if run is not None:
            run.kill()
        if punctuating:
            self._punctuation.kill()
        self._inference.cancel(job_id)
        return True

    def share(self, job_id: str, public: bool, shared_with: frozenset[str]) -> Job | None:
        job = self.get(job_id)
        if job is None:
            return None
        with job.lock:
            with self._cond:
                if job.removed:
                    return None
                saved = job.transcript is not None and job.status is JobStatus.SUCCEEDED
                unwritten = saved and not job.stored_bytes
                if (job.public, job.shared_with) == (public, shared_with) and not unwritten:
                    return job
                if not saved:
                    job.public, job.shared_with = public, shared_with
            if saved and not self._save(job, public=public, shared_with=shared_with):
                return None
        log.info("工作 %s 的分享設定改成：%s，指定 %d 人", job_id, "公開" if public else "不公開", len(shared_with))
        return job

    def _forget(self, job: Job) -> None:
        job.removed = True
        self._jobs.pop(job.id, None)

    def _delete_result(self, job: Job) -> None:
        try:
            self._result_path(job.id).unlink(missing_ok=True)
        except OSError:
            log.exception("無法刪除工作 %s 的結果", job.id)

    def _drop(self, job: Job) -> None:
        self._forget(job)
        self._delete_result(job)

    def remove_owner(self, owner: str) -> None:
        with self._cond:
            owned = [job for job in self._jobs.values() if job.owner == owner]
            for job in owned:
                job.discard = True
        for job in owned:
            self.cancel(job.id)
        with self._cond:
            for job in owned:
                if job.finished_at is not None:
                    job.audio_path.unlink(missing_ok=True)
                    self._result_path(job.id).unlink(missing_ok=True)
                    self._forget(job)
        if owned:
            log.info("刪除使用者 %s 的 %d 筆工作", owner, len(owned))

    def _finished(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None or job.transcript is None:
            raise SpeakerNotFound(_RESULT_GONE)
        return job

    @contextmanager
    def _editing(self, job_id: str) -> Iterator[Job]:
        with self._cond:
            job = self._finished(job_id)
        with job.lock:
            with self._cond:
                self._finished(job_id)
            yield job

    def _update_speaker(self, job: Job, speaker_id: str, **changes: object) -> None:
        speakers = job.transcript.speakers or []
        if not any(s.id == speaker_id for s in speakers):
            raise SpeakerNotFound(f"這個工作沒有說話者 {speaker_id}")
        updated = [replace(s, **changes) if s.id == speaker_id else s for s in speakers]
        if updated != speakers:
            self._change(job, replace(job.transcript, speakers=updated), job.edited_at)

    def _change(self, job: Job, transcript: Transcript, edited_at: float | None) -> None:
        if not self._save(job, transcript=transcript, revision=job.revision + 1, edited_at=edited_at):
            raise SpeakerNotFound(_RESULT_GONE)

    def rename_speaker(self, job_id: str, speaker_id: str, name: str) -> Job:
        with self._editing(job_id) as job:
            if job.transcript.speaker_name(speaker_id) != name:
                self._update_speaker(job, speaker_id, name=name, voice_id=None, similarity=None)
                log.info("工作 %s 替說話者 %s 改名（第 %d 版）", job.id, speaker_id, job.revision)
            return job

    def edit_segment(self, job_id: str, index: int, text: str) -> Job:
        with self._editing(job_id) as job:
            segments = job.transcript.segments
            if not 0 <= index < len(segments):
                raise SegmentNotFound(f"這個工作沒有第 {index + 1} 段字幕")
            if segments[index].text != text:
                updated = [replace(s, text=text) if i == index else s for i, s in enumerate(segments)]
                changed = replace(job.transcript, segments=updated, text="\n".join(s.text for s in updated))
                self._change(job, changed, time.time())
                log.info("工作 %s 修改第 %d 段文字（第 %d 版）", job.id, index + 1, job.revision)
            return job

    def replace_transcript(
        self, job_id: str, revision: int, segments: list[Segment], speakers: list[Speaker] | None
    ) -> Job:
        with self._editing(job_id) as job:
            if revision != job.revision:
                log.info("工作 %s 的修改未儲存：送來的是第 %d 版，目前是第 %d 版", job.id, revision, job.revision)
                raise RevisionConflict("這份字幕已經在別的地方改過，請重新載入後再編輯")
            current = job.transcript
            _check_transcript(segments, speakers, current.audio_seconds)
            if speakers is not None:
                speaking = {s.id: 0.0 for s in speakers}
                for segment in segments:
                    speaking[segment.speaker] += segment.end - segment.start
                used = {segment.speaker for segment in segments}
                speakers = [replace(s, seconds=round(speaking[s.id], 1)) for s in speakers if s.id in used] or None
            self._change(
                job,
                replace(current, segments=segments, speakers=speakers, text="\n".join(s.text for s in segments)),
                time.time(),
            )
            log.info(
                "工作 %s 的字幕已更新（第 %d 版）：%d 段，說話者 %s",
                job.id,
                job.revision,
                len(segments),
                f"{len(speakers)} 位" if speakers is not None else "未分辨",
            )
            return job

    def speaker_voice(self, job_id: str, speaker_id: str) -> tuple[str, Voiceprint]:
        with self._cond:
            job = self._finished(job_id)
            name = job.transcript.speaker_name(speaker_id)
            voiceprint = self._usable_voiceprints(job).get(speaker_id)
            if name is None:
                raise SpeakerNotFound(f"這個工作沒有說話者 {speaker_id}")
            if voiceprint is None and speaker_id in job.speaker_voiceprints:
                raise SpeakerNotFound("這份結果的聲紋是別的聲紋模型產生的，無法記住聲音；請重新辨識這段錄音")
            if voiceprint is None:
                raise SpeakerNotFound("這位說話者沒有聲紋（手動新增的說話者，或改版前產生的結果），無法記住聲音")
            return name, voiceprint

    def recording_voiceprints(self, job_id: str) -> list[Voiceprint]:
        with self._cond:
            return list(self._finished(job_id).speaker_voiceprints.values())

    def link_voice(self, job_id: str, speaker_id: str, voice_id: str) -> Job:
        with self._editing(job_id) as job:
            self._update_speaker(job, speaker_id, voice_id=voice_id, similarity=None)
            log.info("工作 %s 的說話者 %s 對應到語者庫的 %s", job.id, speaker_id, voice_id)
            return job

    def mark_written_out(self, job_id: str) -> None:
        try:
            with self._editing(job_id) as job:
                if not job.written_out:
                    self._save(job, written_out=True)
        except SpeakerNotFound:
            return
        except OSError as exc:
            log.warning("無法記下工作 %s 已經寫出檔案：%s", job_id, exc)

    def forget_voice(self, voice_id: str) -> None:
        with self._cond:
            linked = [job for job in self._jobs.values() if _speakers_of(job, voice_id)]
        affected = 0
        for job in linked:
            with job.lock:
                count = _speakers_of(job, voice_id)
                updated = [
                    replace(s, voice_id=None, similarity=None) if s.voice_id == voice_id else s
                    for s in job.transcript.speakers or []
                ]
                if count and self._save(job, transcript=replace(job.transcript, speakers=updated)):
                    affected += count
        if affected:
            log.info("語者庫刪除 %s 後，%d 位說話者不再對應到它", voice_id, affected)

    def describe(self, job: Job) -> dict:
        with self._cond:
            ahead = list(self._pending).index(job.id) if job.status is JobStatus.QUEUED else 0
            running = [j for j in self._jobs.values() if j.status is JobStatus.RUNNING]
            data: dict = {
                "id": job.id,
                "model": job.model_id,
                "filename": job.filename,
                "audio_seconds": round(job.audio_seconds, 2),
                "status": job.status.value,
                "stage": job.stage,
                "speakers_mode": job.speakers_mode,
                "created_at": job.created_at,
                "finished_at": job.finished_at,
                "error": job.error,
                "owner": job.owner,
                "public": job.public,
                "shared_with": sorted(job.shared_with),
            }
            if job.status is JobStatus.QUEUED:
                data["queue_position"] = ahead + 1
                data["jobs_ahead"] = ahead + len(running)
            if job.status is JobStatus.RUNNING and job.stage in ("transcribing", "diarizing"):
                data["stage_elapsed_seconds"] = round(time.time() - (job.stage_started_at or time.time()), 1)
            if job.status is JobStatus.RUNNING and job.stage == "transcribing":
                speed = self._inference.speed(job.model_id)
                data["progress"] = round(job.progress, 3) if job.progress is not None else None
                data["estimated_seconds"] = round(speed * job.audio_seconds, 1) if speed is not None else None
            if job.status is JobStatus.RUNNING and job.speakers_progress is not None:
                data["speakers_progress"] = round(job.speakers_progress, 3)
            data["punctuation"] = job.punctuation
            data["hotwords"] = job.hotwords
            if job.transcript is not None:
                t = job.transcript
                data["result"] = {
                    "revision": job.revision,
                    "punctuation_error": job.punctuation_error,
                    "text": t.text,
                    "segments": [
                        {"start": s.start, "end": s.end, "text": s.text, "speaker": s.speaker} for s in t.segments
                    ],
                    "speakers": [asdict(s) for s in t.speakers] if t.speakers is not None else None,
                    "voiceprint_speakers": sorted(self._usable_voiceprints(job)),
                    "speakers_error": t.speakers_error,
                    "audio_seconds": t.audio_seconds,
                    "processing_seconds": t.processing_seconds,
                }
            return data

    def _purge_expired(self) -> None:
        cutoff = time.time() - self._ttl_seconds
        expired = [jid for jid, j in self._jobs.items() if j.expired(cutoff)]
        for jid in expired:
            self._forget(self._jobs[jid])
            try:
                self._result_path(jid).unlink(missing_ok=True)
            except OSError:
                log.exception("無法刪除過期的結果 %s", jid)
        if expired:
            log.info("已清除 %d 筆過期的工作", len(expired))
        for unreadable in self._results_dir.glob("*.bad"):
            try:
                if unreadable.stat().st_mtime < cutoff:
                    unreadable.unlink()
                    log.info("已刪除過期又讀不出來的結果 %s", unreadable.name)
            except OSError as exc:
                log.warning("無法刪除過期又讀不出來的結果 %s：%s", unreadable.name, exc)

    def _set_stage(self, job: Job, stage: str) -> None:
        with self._cond:
            if job.stage != stage:
                log.info("工作 %s 進入 %s 階段", job.id, stage)
            now = time.time()
            _close_stage(job, now)
            job.stage = stage
            job.stage_started_at = now
            job.progress = None
            job.progress_step = 0

    def _set_progress(self, job: Job, progress: float) -> None:
        with self._cond:
            job.progress = progress
            step = int(progress * _PROGRESS_LOG_STEPS)
            if job.progress_step < step < _PROGRESS_LOG_STEPS:
                job.progress_step = step
                log.info(
                    "工作 %s %s 進度 %d%%，這個階段已 %.0f 秒",
                    job.id,
                    job.stage,
                    round(progress * 100),
                    time.time() - job.stage_started_at,
                )

    def _set_speakers_progress(self, job: Job, progress: float) -> None:
        with self._cond:
            job.speakers_progress = progress
            step = int(progress * _PROGRESS_LOG_STEPS)
            if job.speakers_progress_step < step < _PROGRESS_LOG_STEPS:
                job.speakers_progress_step = step
                log.info(
                    "工作 %s 分辨說話者進度 %d%%，已 %.0f 秒",
                    job.id,
                    round(progress * 100),
                    time.time() - job.started_at,
                )

    def _start_diarization(self, job: Job) -> tuple[DiarizationRun | None, str | None]:
        if job.speakers_mode == SPEAKERS_OFF:
            return None, None
        num_speakers = None if job.speakers_mode == SPEAKERS_AUTO else int(job.speakers_mode)
        with self._cond:
            job.speakers_progress = 0.0
        try:
            run = self._speakers.run(job.audio_path, num_speakers, functools.partial(self._set_speakers_progress, job))
        except Exception as exc:
            log.exception("工作 %s 無法開始分辨說話者", job.id)
            with self._cond:
                job.speakers_progress = None
            return None, str(exc) if isinstance(exc, DiarizationError) else _SPEAKERS_UNEXPECTED
        log.info(
            "工作 %s 開始分辨說話者（%s）", job.id, "自動判斷人數" if num_speakers is None else f"{num_speakers} 人"
        )
        return run, None

    def _finish_diarization(self, job: Job, run: DiarizationRun, transcript: Transcript) -> Transcript:
        self._set_stage(job, "diarizing")
        try:
            raw = run.wait()
        except DiarizationError as exc:
            log.error("工作 %s %s", job.id, exc)
            return replace(transcript, speakers_error=str(exc))
        stats = run.stats
        log.info(
            "工作 %s 分辨說話者完成：%d 群（合併前 %d 群，講話共 %.1f 秒，少於 %.1f 秒的併入別人），耗時 %.1f 秒",
            job.id,
            len(raw),
            stats["raw_clusters"],
            stats["speech_seconds"],
            stats["min_speaker_seconds"],
            run.seconds,
        )
        if stats["skipped_clusters"]:
            log.warning(
                "工作 %s 有 %d 群算不出聲紋而略過，共 %.1f 秒的講話沒有歸給任何人",
                job.id,
                stats["skipped_clusters"],
                stats["skipped_seconds"],
            )
        try:
            labelled, voiceprints, ranking = self._speakers.label(transcript, raw)
        except Exception:
            log.exception("工作 %s 標示說話者失敗", job.id)
            return replace(transcript, speakers_error="標示說話者失敗，原因記在服務日誌")
        for speaker in labelled.speakers or []:
            if ranking[speaker.id]:
                log.info(
                    "工作 %s 的說話者 %s（說話 %.1f 秒，聲紋 %d 段）比對語者庫 %d 人：%s",
                    job.id,
                    speaker.id,
                    speaker.seconds,
                    len(voiceprints[speaker.id].weights),
                    len(ranking[speaker.id]),
                    _describe_ranking(ranking[speaker.id]),
                )
            if speaker.voice_id is not None:
                log.info(
                    "工作 %s 的說話者 %s 認出是語者庫的 %s（相似度 %.3f）",
                    job.id,
                    speaker.id,
                    speaker.voice_id,
                    speaker.similarity,
                )
        with self._cond:
            job.speaker_voiceprints = voiceprints
            job.voiceprint_model = self._speakers.voiceprint_model
        return labelled

    def _apply_glossary(self, job: Job, transcript: Transcript) -> Transcript:
        glossary = self._glossaries.of(job.owner).get()
        if not glossary.replacements or not transcript.segments:
            return transcript
        segments = [replace(s, text=glossary.apply(s.text)) for s in transcript.segments]
        changed = sum(1 for old, new in zip(transcript.segments, segments, strict=True) if old.text != new.text)
        if changed:
            log.info("工作 %s 套用詞彙表的取代規則：改了 %d 段", job.id, changed)
        kept = [s for s in segments if s.text.strip()]
        if len(kept) < len(segments):
            log.info("工作 %s 套用取代規則後有 %d 段變成空白，已刪除", job.id, len(segments) - len(kept))
        return replace(transcript, segments=kept, text="\n".join(s.text for s in kept))

    def _punctuate(self, job: Job, transcript: Transcript) -> Transcript:
        if self._punctuation is None:
            with self._cond:
                job.punctuation_error = "這個服務沒有提供自動標點"
            return transcript
        if not transcript.segments:
            return transcript
        self._set_stage(job, "punctuating")
        try:
            return self._punctuation.apply(transcript)
        except PunctuationError as exc:
            if job.cancel_requested:
                raise
            log.error("工作 %s %s", job.id, exc)
            with self._cond:
                job.punctuation_error = str(exc)
            return transcript

    def _heartbeat(self, job: Job, stop: threading.Event) -> None:
        while not stop.wait(_HEARTBEAT_SECONDS):
            with self._cond:
                now = time.time()
                parts = [f"已 {now - job.started_at:.0f} 秒"]
                if job.stage is not None:
                    parts.append(f"{job.stage} 階段已 {now - job.stage_started_at:.0f} 秒")
                if job.progress is not None:
                    parts.append(f"進度 {round(job.progress * 100)}%")
                if job.speakers_progress is not None:
                    parts.append(f"分辨說話者 {round(job.speakers_progress * 100)}%")
            log.info("工作 %s 仍在處理：%s", job.id, "，".join(parts))

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._pending and not self._stopping:
                    self._cond.wait(timeout=60)
                    self._purge_expired()
                if self._stopping:
                    return
                job = self._jobs[self._pending.popleft()]
                job.status = JobStatus.RUNNING
                job.started_at = time.time()
                self._started_count += 1
                self._wait_seconds += _elapsed(job.created_at, job.started_at)
            stop = threading.Event()
            threading.Thread(target=self._heartbeat, args=(job, stop), name="job-heartbeat", daemon=True).start()
            try:
                self._process(job)
            except Exception:
                log.exception("工作 %s 的處理流程發生未預期的錯誤", job.id)
                with self._cond:
                    self._active_run = None
                    if not job.done:
                        job.status = JobStatus.FAILED
                        job.error = "處理流程發生未預期的錯誤，原因記在服務日誌"
                    if job.finished_at is None:
                        job.finished_at = time.time()
                    job.stage = None
                    job.speakers_progress = None
            finally:
                stop.set()
            with self._cond:
                if job.done:
                    self._record_finished(job)
                    if job.discard:
                        self._drop(job)
                    else:
                        self._trim(job)

    def _process(self, job: Job) -> None:
        started = time.perf_counter()
        log.info("工作 %s 開始處理，已排隊 %.1f 秒", job.id, time.time() - job.created_at)
        run, speakers_error = self._start_diarization(job)
        with self._cond:
            self._active_run = run
        try:
            if job.cancel_requested or self._stopping:
                raise InferenceError("工作已取消")
            self._glossaries.of(job.owner).get()
            transcript = self._inference.transcribe(
                job.id,
                job.model_id,
                job.audio_path,
                job.hotwords,
                functools.partial(self._set_stage, job),
                functools.partial(self._set_progress, job),
                lambda: job.cancel_requested,
            )
            transcript = self._apply_glossary(job, transcript)
            if job.punctuation and not self._stopping:
                transcript = self._punctuate(job, transcript)
            if run is not None:
                transcript = self._finish_diarization(job, run, transcript)
                run = None
            elif speakers_error is not None:
                transcript = replace(transcript, speakers_error=speakers_error)
            with self._cond:
                if self._stopping:
                    return
                if job.cancel_requested:
                    job.status = JobStatus.CANCELLED
                else:
                    job.transcript = transcript
                    job.finished_at = time.time()
                    _close_stage(job, job.finished_at)
                    job.status = JobStatus.SUCCEEDED
            if job.status is JobStatus.SUCCEEDED:
                log.info(
                    "工作 %s 完成：%d 段，說話者 %s，音訊 %.1f 秒，辨識 %.1f 秒，整體 %.1f 秒",
                    job.id,
                    len(transcript.segments),
                    f"{len(transcript.speakers)} 位" if transcript.speakers is not None else "未分辨",
                    transcript.audio_seconds,
                    transcript.processing_seconds,
                    time.perf_counter() - started,
                )
        except Exception as exc:
            if self._stopping:
                return
            if job.cancel_requested:
                with self._cond:
                    job.status = JobStatus.CANCELLED
            else:
                log.error("工作 %s 失敗：%s", job.id, exc, exc_info=not isinstance(exc, InferenceError))
                with self._cond:
                    job.status = JobStatus.FAILED
                    job.error = str(exc) if isinstance(exc, InferenceError | GlossaryError) else _JOB_UNEXPECTED
        finally:
            if run is not None:
                run.kill()
            try:
                job.audio_path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("工作 %s 的暫存音訊 %s 刪不掉：%s", job.id, job.audio_path.name, exc)
            with self._cond:
                self._active_run = None
                if job.finished_at is None:
                    job.finished_at = time.time()
                job.stage = None
                job.speakers_progress = None
        if job.status is JobStatus.CANCELLED:
            log.info("工作 %s 已取消", job.id)
        if job.status is JobStatus.SUCCEEDED:
            try:
                with job.lock:
                    if not job.discard:
                        self._save(job)
            except Exception:
                log.exception("工作 %s 的結果無法寫入磁碟，服務重新啟動後會遺失", job.id)


def _elapsed(start: float, end: float) -> float:
    return max(0.0, end - start)


def _close_stage(job: Job, now: float) -> None:
    job.stage_seconds[job.stage or STAGE_STARTING] += _elapsed(job.stage_started_at or job.started_at, now)


def _running_job(job: Job) -> RunningJob:
    now = time.time()
    return RunningJob(
        stage=job.stage or STAGE_STARTING,
        seconds=_elapsed(job.started_at, now),
        stage_seconds=_elapsed(job.stage_started_at or job.started_at, now),
        audio_seconds=job.audio_seconds,
        progress=job.progress,
        speakers_progress=job.speakers_progress,
    )


def _speakers_of(job: Job, voice_id: str) -> int:
    speakers = (job.transcript.speakers if job.transcript is not None else None) or []
    return sum(1 for speaker in speakers if speaker.voice_id == voice_id)


def _without_empty_speakers(transcript: Transcript) -> Transcript:
    if transcript.speakers == []:
        return replace(transcript, speakers=None, speakers_error=NO_SPEECH)
    return transcript


def _video_size(saved: list[int] | None) -> tuple[int, int] | None:
    if saved is None:
        return None
    width, height = saved
    if not isinstance(width, int) or not isinstance(height, int) or width < 1 or height < 1:
        raise ValueError(f"影片尺寸格式不正確：{saved!r}")
    return width, height


def _describe_ranking(ranked: list[Match]) -> str:
    first = f"第一名 {ranked[0].voice_id} {ranked[0].similarity:.3f}"
    if len(ranked) == 1:
        return first
    gap = ranked[0].similarity - ranked[1].similarity
    return f"{first}，第二名 {ranked[1].voice_id} {ranked[1].similarity:.3f}，差距 {gap:.3f}"


def _check_transcript(segments: list[Segment], speakers: list[Speaker] | None, audio_seconds: float) -> None:
    ids = {s.id for s in speakers or []}
    if speakers is not None:
        if len(speakers) > _MAX_SPEAKERS:
            raise TranscriptInvalid(f"說話者最多 {_MAX_SPEAKERS} 位")
        if len(ids) != len(speakers):
            raise TranscriptInvalid("說話者編號重複")
        bad = next((s.id for s in speakers if not _SPEAKER_ID.fullmatch(s.id)), None)
        if bad is not None:
            raise TranscriptInvalid(f"說話者編號必須是 S 加數字，例如 S1，不能是 {bad!r}")
    previous_start = 0.0
    for i, segment in enumerate(segments, start=1):
        if not (math.isfinite(segment.start) and math.isfinite(segment.end)):
            raise TranscriptInvalid(f"第 {i} 段的時間不是數字")
        if segment.start < 0 or segment.end > audio_seconds + _TIME_SLACK_SECONDS:
            raise TranscriptInvalid(f"第 {i} 段的時間超出音訊範圍（0–{audio_seconds} 秒）")
        if segment.end < segment.start:
            raise TranscriptInvalid(f"第 {i} 段的結束時間不可早於開始時間")
        if segment.start < previous_start:
            raise TranscriptInvalid(f"第 {i} 段的開始時間早於上一段，字幕必須依開始時間排序")
        previous_start = segment.start
        if speakers is None and segment.speaker is not None:
            raise TranscriptInvalid(f"第 {i} 段指定了說話者，但 speakers 是 null")
        if speakers is not None and segment.speaker not in ids:
            raise TranscriptInvalid(f"第 {i} 段的說話者 {segment.speaker!r} 不在說話者清單裡")
