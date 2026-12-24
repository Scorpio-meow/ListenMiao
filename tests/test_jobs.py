import json
import os
import threading
import time
from pathlib import Path

import pytest

from app.glossary import Glossaries
from app.inference import InferenceError
from app.jobs import JobQueue, JobStatus, QueueFull, SegmentNotFound
from app.speakers import DiarizationError
from app.transcript import Segment, Transcript


class FakeInference:
    def __init__(self, finish: bool) -> None:
        self.release = threading.Event()
        if finish:
            self.release.set()
        self.cancelled: list[str] = []

    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress) -> Transcript:
        on_stage("transcribing")
        self.release.wait(5)
        if job_id in self.cancelled:
            raise InferenceError("工作已取消")
        return Transcript("你好", [Segment(0.0, 1.0, "你好", None)], 1.0, 0.5, None, None)

    def cancel(self, job_id: str) -> None:
        self.cancelled.append(job_id)
        self.release.set()


def _queue(tmp_path: Path, inference: FakeInference, ttl_seconds: int = 3600) -> JobQueue:
    queue = JobQueue(
        inference,
        None,
        None,
        Glossaries(tmp_path / "glossary.json", tmp_path / "glossaries"),
        tmp_path / "jobs",
        tmp_path / "results",
        5,
        ttl_seconds,
    )
    queue.start()
    return queue


def _submit(queue: JobQueue, tmp_path: Path):
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    return queue.submit("org/model", "a.wav", decoded, 1.0, None, "off", False, "", "admin")


def _wait(condition) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_results_survive_restart_until_they_expire(tmp_path):
    inference = FakeInference(finish=True)
    job = _submit(_queue(tmp_path, inference), tmp_path)
    saved = tmp_path / "results" / f"{job.id}.json"
    _wait(saved.exists)

    assert _queue(tmp_path, inference).get(job.id).transcript.text == "你好"
    assert _queue(tmp_path, inference, ttl_seconds=0).get(job.id) is None
    assert not saved.exists()


def test_video_size_survives_restart_and_older_results_have_none(tmp_path):
    inference = FakeInference(finish=True)
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    job = _queue(tmp_path, inference).submit("org/model", "a.mp4", decoded, 1.0, (720, 1280), "off", False, "", "admin")
    saved = tmp_path / "results" / f"{job.id}.json"
    _wait(saved.exists)
    assert _queue(tmp_path, inference).get(job.id).video_size == (720, 1280)

    record = json.loads(saved.read_text(encoding="utf-8"))
    del record["video_size"]
    saved.write_text(json.dumps(record), encoding="utf-8")
    assert _queue(tmp_path, inference).get(job.id).video_size is None


def test_locked_result_file_does_not_stop_the_queue(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _submit(queue, tmp_path)
    _wait((tmp_path / "results" / f"{job.id}.json").exists)
    job.finished_at = 0

    def locked(self, missing_ok=False):
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "unlink", locked)
    with queue._cond:
        queue._purge_expired()
    assert queue.get(job.id) is None


def test_running_job_can_be_cancelled(tmp_path):
    inference = FakeInference(finish=False)
    queue = _queue(tmp_path, inference)
    job = _submit(queue, tmp_path)
    _wait(lambda: job.stage == "transcribing")

    assert queue.cancel(job.id)
    _wait(lambda: job.done)
    assert job.status is JobStatus.CANCELLED
    assert job.error is None
    assert inference.cancelled == [job.id]
    assert not queue.cancel(job.id)


class _SlowSpeakers:
    def __init__(self) -> None:
        self.waiting = threading.Event()
        self.release = threading.Event()
        self.killed = False

    def run(self, audio_path, num_speakers, on_progress):
        self.waiting.set()
        self.release.wait(5)
        return self

    def kill(self) -> None:
        self.killed = True


class _CountingInference(FakeInference):
    def __init__(self) -> None:
        super().__init__(finish=True)
        self.started: list[str] = []

    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress) -> Transcript:
        self.started.append(job_id)
        return super().transcribe(job_id, model_id, audio_path, hotwords, on_stage, on_progress)


def test_cancel_while_the_speaker_model_is_not_ready_skips_transcription(tmp_path):
    inference = _CountingInference()
    speakers = _SlowSpeakers()
    queue = JobQueue(
        inference,
        speakers,
        None,
        Glossaries(tmp_path / "glossary.json", tmp_path / "glossaries"),
        tmp_path / "jobs",
        tmp_path / "results",
        5,
        3600,
    )
    queue.start()
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    job = queue.submit("org/model", "a.wav", decoded, 1.0, None, "auto", False, "", "admin")
    assert speakers.waiting.wait(5)

    assert queue.cancel(job.id)
    speakers.release.set()
    _wait(lambda: job.finished_at is not None)
    assert job.status is JobStatus.CANCELLED
    assert inference.started == []
    assert speakers.killed


def test_edited_segment_text_is_saved_and_exported(tmp_path):
    inference = FakeInference(finish=True)
    queue = _queue(tmp_path, inference)
    job = _submit(queue, tmp_path)
    _wait(lambda: (tmp_path / "results" / f"{job.id}.json").exists())

    queue.edit_segment(job.id, 0, "您好")

    restored = _queue(tmp_path, inference).get(job.id).transcript
    assert restored.segments[0].text == "您好"
    assert restored.text == "您好"
    with pytest.raises(SegmentNotFound):
        queue.edit_segment(job.id, 1, "多一段")


class ProgressInference(FakeInference):
    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress) -> Transcript:
        on_stage("transcribing")
        for step in range(1, 21):
            on_progress(step / 20)
        return super().transcribe(job_id, model_id, audio_path, hotwords, lambda _stage: None, on_progress)


def test_progress_is_logged_every_ten_percent(tmp_path, caplog):
    with caplog.at_level("INFO", logger="app.jobs"):
        job = _submit(_queue(tmp_path, ProgressInference(finish=True)), tmp_path)
        _wait(lambda: job.status is JobStatus.SUCCEEDED)
    progress = [r.getMessage() for r in caplog.records if "進度" in r.getMessage()]
    assert [m.split("進度 ")[1].split("%")[0] for m in progress] == [str(p) for p in range(10, 100, 10)]


@pytest.mark.parametrize("content", ["{", '{"hotwords": "", "replacements": [{"find": "", "replace": "x"}]}'])
def test_a_broken_glossary_fails_the_job_before_transcribing(tmp_path, content):
    (tmp_path / "glossary.json").write_text(content, encoding="utf-8")
    inference = FakeInference(finish=True)
    calls = []
    transcribe = inference.transcribe

    def record(*args):
        calls.append(args)
        return transcribe(*args)

    inference.transcribe = record
    job = _submit(_queue(tmp_path, inference), tmp_path)
    _wait(lambda: job.done)
    assert job.status is JobStatus.FAILED
    assert "詞彙表" in job.error
    assert calls == []


def test_rules_that_delete_every_segment_leave_no_text_behind(tmp_path):
    rules = {"hotwords": "", "replacements": [{"find": "你好", "replace": ""}]}
    (tmp_path / "glossary.json").write_text(json.dumps(rules), encoding="utf-8")
    job = _submit(_queue(tmp_path, FakeInference(finish=True)), tmp_path)
    _wait(lambda: job.done)
    assert job.status is JobStatus.SUCCEEDED
    assert job.transcript.segments == []
    assert job.transcript.text == ""


def test_a_full_queue_discards_the_audio_it_was_handed(tmp_path):
    work_dir = tmp_path / "jobs"
    work_dir.mkdir()
    queue = JobQueue(
        FakeInference(finish=False),
        None,
        None,
        Glossaries(tmp_path / "glossary.json", tmp_path / "glossaries"),
        work_dir,
        tmp_path / "results",
        1,
        3600,
    )
    _submit(queue, tmp_path)
    with pytest.raises(QueueFull):
        _submit(queue, tmp_path)
    assert len(list(work_dir.iterdir())) == 1
    assert not (tmp_path / "decoded.f32").exists()


class _EndlessRun:
    def __init__(self) -> None:
        self.killed = threading.Event()

    def wait(self):
        self.killed.wait(5)
        raise DiarizationError("分辨說話者失敗：結束碼 1")

    def kill(self) -> None:
        self.killed.set()


class _EndlessSpeakers:
    def __init__(self) -> None:
        self.active = _EndlessRun()

    def run(self, audio_path, num_speakers, on_progress):
        return self.active


class _IdlePunctuation:
    def __init__(self) -> None:
        self.killed = False

    def kill(self) -> None:
        self.killed = True


def test_stopping_ends_the_helper_processes_and_saves_nothing(tmp_path):
    inference = _CountingInference()
    speakers = _EndlessSpeakers()
    punctuation = _IdlePunctuation()
    queue = JobQueue(
        inference,
        speakers,
        punctuation,
        Glossaries(tmp_path / "glossary.json", tmp_path / "glossaries"),
        tmp_path / "jobs",
        tmp_path / "results",
        5,
        3600,
    )
    queue.start()
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    job = queue.submit("org/model", "a.wav", decoded, 1.0, None, "auto", False, "", "admin")
    _wait(lambda: job.stage == "diarizing")

    queue.stop()
    assert speakers.active.killed.wait(5)
    assert punctuation.killed
    _wait(lambda: job.finished_at is not None)
    assert not job.done
    assert list((tmp_path / "results").iterdir()) == []

    decoded.write_bytes(bytes(64))
    later = queue.submit("org/model", "b.wav", decoded, 1.0, None, "off", False, "", "admin")
    time.sleep(0.2)
    assert later.status is JobStatus.QUEUED
    assert inference.started == [job.id]


class _RecordingPunctuation(_IdlePunctuation):
    def __init__(self) -> None:
        super().__init__()
        self.applied = 0

    def apply(self, transcript):
        self.applied += 1
        return transcript


@pytest.mark.parametrize("inference_was_stopped_too", [False, True])
def test_a_job_cut_off_by_shutdown_while_transcribing_ends_without_a_result(tmp_path, inference_was_stopped_too):
    inference = FakeInference(finish=False)
    punctuation = _RecordingPunctuation()
    queue = JobQueue(
        inference,
        None,
        punctuation,
        Glossaries(tmp_path / "glossary.json", tmp_path / "glossaries"),
        tmp_path / "jobs",
        tmp_path / "results",
        5,
        3600,
    )
    queue.start()
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    job = queue.submit("org/model", "a.wav", decoded, 1.0, None, "off", True, "", "admin")
    _wait(lambda: job.stage == "transcribing")

    queue.stop()
    if inference_was_stopped_too:
        inference.cancelled.append(job.id)
    inference.release.set()
    _wait(lambda: job.finished_at is not None)
    assert not job.done
    assert job.error is None
    assert punctuation.applied == 0
    assert list((tmp_path / "results").iterdir()) == []


def test_unreadable_results_are_deleted_once_they_expire(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    for name in ("new.json", "old.json"):
        (results / name).write_text("{", encoding="utf-8")
    long_ago = time.time() - 7200
    os.utime(results / "old.json", (long_ago, long_ago))
    queue = _queue(tmp_path, FakeInference(finish=True))
    assert sorted(p.name for p in results.iterdir()) == ["new.bad", "old.bad"]

    with queue._cond:
        queue._purge_expired()
    assert [p.name for p in results.iterdir()] == ["new.bad"]


class _BrokenInference(FakeInference):
    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress) -> Transcript:
        raise RuntimeError(r"C:\secret\models\weights.bin 讀不到")


def test_unexpected_errors_reach_the_job_without_their_details(tmp_path):
    queue = _queue(tmp_path, _BrokenInference(finish=True))
    job = _submit(queue, tmp_path)
    _wait(lambda: job.done)
    assert job.status is JobStatus.FAILED
    assert "secret" not in job.error
    assert "原因記在服務日誌" in job.error


def test_an_edit_that_cannot_be_saved_leaves_the_job_unchanged(tmp_path, monkeypatch):
    from app import jobs as jobs_module

    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _submit(queue, tmp_path)
    _wait(lambda: (tmp_path / "results" / f"{job.id}.json").exists())
    revision = job.revision

    def disk_full(target, text):
        raise OSError("No space left on device")

    monkeypatch.setattr(jobs_module, "write_atomic", disk_full)
    with pytest.raises(OSError):
        queue.edit_segment(job.id, 0, "您好")
    assert job.revision == revision
    assert job.transcript.segments[0].text == "你好"
    monkeypatch.undo()
    queue.replace_transcript(job.id, revision, [Segment(0.0, 1.0, "再試一次", None)], None)
    assert job.revision == revision + 1


def test_uploads_in_progress_count_toward_the_queue_limit(tmp_path):
    queue = _queue(tmp_path, FakeInference(finish=False))
    for _ in range(5):
        queue.reserve()
    with pytest.raises(QueueFull):
        queue.reserve()
    queue.release()
    queue.reserve()


def test_an_upload_in_progress_keeps_the_service_busy(tmp_path):
    queue = _queue(tmp_path, FakeInference(finish=True))
    assert not queue.busy()
    queue.reserve()
    assert queue.busy()
    queue.release()
    assert not queue.busy()
