import json
import os
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from app import jobs as jobs_module
from app.glossary import Glossaries
from app.identity import ADMIN, Principal
from app.inference import InferenceError
from app.jobs import JobQueue, JobStatus, QueueFull, SegmentNotFound, SpeakerNotFound, TranscriptInvalid
from app.speakers import DiarizationError
from app.transcript import Segment, Speaker, Transcript
from app.voices import VoiceLibrary, Voiceprint


class FakeInference:
    def __init__(self, finish: bool) -> None:
        self.release = threading.Event()
        if finish:
            self.release.set()
        self.cancelled: list[str] = []

    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled) -> Transcript:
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

    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled) -> Transcript:
        self.started.append(job_id)
        return super().transcribe(job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled)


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


def test_a_job_cancelled_just_before_it_is_sent_is_known_to_be_cancelled(tmp_path):
    seen = []

    class LateInference(FakeInference):
        def transcribe(self, job_id, *_args) -> Transcript:
            seen.append(_args[-1]())
            queue.cancel(job_id)
            seen.append(_args[-1]())
            raise InferenceError("工作已取消")

        def cancel(self, job_id: str) -> None:
            pass

    queue = _queue(tmp_path, LateInference(finish=True))
    job = _submit(queue, tmp_path)
    _wait(lambda: job.done)
    assert seen == [False, True]
    assert job.status is JobStatus.CANCELLED


class ProgressInference(FakeInference):
    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled) -> Transcript:
        on_stage("transcribing")
        for step in range(1, 21):
            on_progress(step / 20)
        return super().transcribe(job_id, model_id, audio_path, hotwords, lambda _stage: None, on_progress, cancelled)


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
    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled) -> Transcript:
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


def _finished_job(queue: JobQueue, tmp_path: Path, owner: str = "admin"):
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    before = sum(queue.stats().finished.values())
    job = queue.submit("org/model", "a.wav", decoded, 1.0, None, "off", False, "", owner)
    _wait(lambda: sum(queue.stats().finished.values()) > before)
    return job


def _saved_ids(tmp_path: Path) -> set[str]:
    return {path.stem for path in (tmp_path / "results").glob("*.json")}


def _set_limits(monkeypatch, count: int, size: int) -> None:
    monkeypatch.setattr(jobs_module, "_MAX_OWNER_RESULTS", count, raising=False)
    monkeypatch.setattr(jobs_module, "_MAX_OWNER_RESULT_BYTES", size, raising=False)


def test_too_many_results_remove_only_the_oldest_of_the_same_person(tmp_path, monkeypatch, caplog):
    _set_limits(monkeypatch, 2, 10**9)
    queue = _queue(tmp_path, FakeInference(finish=True))
    others = _finished_job(queue, tmp_path, "bob")
    mine = [_finished_job(queue, tmp_path, "alice") for _ in range(4)]
    _wait(lambda: len(_saved_ids(tmp_path)) == 3)
    assert _saved_ids(tmp_path) == {others.id, mine[2].id, mine[3].id}
    assert [queue.get(job.id) is not None for job in mine] == [False, False, True, True]
    assert queue.get(others.id) is others
    assert "使用者 alice 保留的工作超過 2 筆" in caplog.text


def test_results_already_written_to_files_are_removed_first_and_corrected_ones_last(tmp_path, monkeypatch):
    first = _queue(tmp_path, FakeInference(finish=True))
    corrected, plain, *watched = [_finished_job(first, tmp_path, "admin") for _ in range(4)]
    first.edit_segment(corrected.id, 0, "手動校對過")
    for job in watched:
        first.mark_written_out(job.id)
    first.stop()
    queue = _queue(tmp_path, FakeInference(finish=True))
    everything = [corrected.id, plain.id, *(job.id for job in watched)]
    assert _saved_ids(tmp_path) == set(everything)
    left = []
    for limit in (4, 3, 2):
        _set_limits(monkeypatch, limit, 10**9)
        _finished_job(queue, tmp_path, "admin")
        _wait(lambda limit=limit: len(_saved_ids(tmp_path)) == limit)
        left.append([job_id for job_id in everything if job_id in _saved_ids(tmp_path)])
    assert left == [[corrected.id, plain.id, watched[1].id], [corrected.id], [corrected.id]]


def test_a_written_result_with_named_speakers_counts_as_corrected(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    named, plain = [_finished_job(queue, tmp_path, "admin") for _ in range(2)]
    queue.mark_written_out(named.id)
    named.transcript = replace(named.transcript, speakers=[Speaker("S1", "說話者 1", 1.0, None, None)])
    queue.rename_speaker(named.id, "S1", "王小明")
    _set_limits(monkeypatch, 2, 10**9)
    latest = _finished_job(queue, tmp_path, "admin")
    _wait(lambda: len(_saved_ids(tmp_path)) == 2)
    assert _saved_ids(tmp_path) == {named.id, latest.id}
    assert plain.id not in _saved_ids(tmp_path)


def test_a_mark_that_cannot_be_saved_does_not_stop_the_watched_folder(tmp_path, monkeypatch, caplog):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)

    def refuse(*_args):
        raise OSError("磁碟已滿")

    with monkeypatch.context() as patched:
        patched.setattr(jobs_module, "write_atomic", refuse)
        queue.mark_written_out(job.id)
    assert "已經寫出檔案" in caplog.text
    assert not job.written_out
    queue.mark_written_out("0" * 32)
    queue.mark_written_out(job.id)
    assert job.written_out
    assert (job.revision, job.edited_at) == (0, None)


def test_results_that_take_too_much_space_remove_the_oldest(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    first = _finished_job(queue, tmp_path, "alice")
    others = _finished_job(queue, tmp_path, "bob")
    second = _finished_job(queue, tmp_path, "alice")
    size = (tmp_path / "results" / f"{second.id}.json").stat().st_size
    _set_limits(monkeypatch, 1000, size * 2 + 500)
    queue.edit_segment(second.id, 0, "很長的字幕" * 200)
    assert queue.get(first.id) is None
    assert queue.get(second.id).transcript.segments[0].text.startswith("很長的字幕")
    assert _saved_ids(tmp_path) == {second.id, others.id}


def test_saved_results_count_toward_the_limit_after_a_restart(tmp_path, monkeypatch):
    first_run = _queue(tmp_path, FakeInference(finish=True))
    old = [_finished_job(first_run, tmp_path, "alice") for _ in range(2)]
    old[0].finished_at -= 10
    first_run.share(old[0].id, True, frozenset())
    size = (tmp_path / "results" / f"{old[0].id}.json").stat().st_size
    _set_limits(monkeypatch, 1000, int(size * 2.5))
    queue = _queue(tmp_path, FakeInference(finish=True))
    newest = _finished_job(queue, tmp_path, "alice")
    assert _saved_ids(tmp_path) == {old[1].id, newest.id}


def test_an_edited_result_counts_as_new_when_results_are_removed(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    first, second = (_finished_job(queue, tmp_path, "alice") for _ in range(2))
    first.finished_at -= 20
    second.finished_at -= 10
    queue.edit_segment(first.id, 0, "改過")
    _set_limits(monkeypatch, 2, 10**9)
    _finished_job(queue, tmp_path, "alice")
    assert queue.get(first.id) is first
    assert queue.get(second.id) is None


def test_cancelled_jobs_are_limited_without_removing_results(tmp_path, monkeypatch):
    _set_limits(monkeypatch, 2, 10**9)
    inference = FakeInference(finish=True)
    queue = _queue(tmp_path, inference)
    kept = _finished_job(queue, tmp_path, "alice")
    inference.release.clear()
    running = _submit(queue, tmp_path)
    _wait(lambda: running.stage == "transcribing")
    cancelled = []
    for _ in range(4):
        decoded = tmp_path / "decoded.f32"
        decoded.write_bytes(bytes(64))
        cancelled.append(queue.submit("org/model", "a.wav", decoded, 1.0, None, "off", False, "", "alice"))
        assert queue.cancel(cancelled[-1].id)
    inference.release.set()
    assert [queue.get(job.id) is not None for job in cancelled] == [False, False, True, True]
    assert queue.get(kept.id) is kept


def test_settings_that_did_not_change_are_not_written_again(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    queue.share(job.id, True, frozenset({"bob"}))
    writes = []
    monkeypatch.setattr(jobs_module, "write_atomic", lambda path, _content: writes.append(path))
    assert queue.share(job.id, True, frozenset({"bob"})) is job
    assert writes == []
    queue.share(job.id, False, frozenset())
    assert len(writes) == 1
    queue.replace_transcript(job.id, 0, [Segment(0.0, 1.0, "你好", "S1")], [Speaker("S1", "小明", 0.0, None, None)])
    queue.link_voice(job.id, "S1", "voice")
    assert len(writes) == 3
    queue.link_voice(job.id, "S1", "voice")
    queue.rename_speaker(job.id, "S1", "小明")
    queue.edit_segment(job.id, 0, "你好")
    queue.forget_voice("other")
    assert len(writes) == 3


class _SlowWrites:
    def __init__(self, monkeypatch) -> None:
        self.writing, self.release = threading.Event(), threading.Event()
        self.slow = True
        real = jobs_module.write_atomic

        def write(path, content):
            if self.slow:
                self.slow = False
                self.writing.set()
                self.release.wait(5)
            real(path, content)

        monkeypatch.setattr(jobs_module, "write_atomic", write)


def test_saving_one_result_does_not_hold_up_other_requests(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    disk = _SlowWrites(monkeypatch)
    sharing = threading.Thread(target=queue.share, args=(job.id, True, frozenset()), daemon=True)
    sharing.start()
    assert disk.writing.wait(5)
    listed = []
    listing = threading.Thread(target=lambda: listed.append(queue.summaries(ADMIN)), daemon=True)
    listing.start()
    listing.join(2)
    waited = listing.is_alive()
    disk.release.set()
    sharing.join(5)
    assert not waited
    assert listed[0][0]["id"] == job.id
    assert job.public


def test_changes_made_at_the_same_time_are_all_saved(tmp_path, monkeypatch):
    inference = FakeInference(finish=True)
    queue = _queue(tmp_path, inference)
    job = _finished_job(queue, tmp_path)
    disk = _SlowWrites(monkeypatch)
    changes = [
        threading.Thread(target=queue.share, args=(job.id, True, frozenset({"bob"})), daemon=True),
        threading.Thread(target=queue.edit_segment, args=(job.id, 0, "改過"), daemon=True),
    ]
    changes[0].start()
    assert disk.writing.wait(5)
    changes[1].start()
    time.sleep(0.1)
    disk.release.set()
    for change in changes:
        change.join(5)
    restored = _queue(tmp_path, inference).get(job.id)
    for current in (job, restored):
        assert (current.public, current.shared_with) == (True, frozenset({"bob"}))
        assert (current.transcript.text, current.revision) == ("改過", 1)


def test_a_result_removed_while_it_is_being_saved_does_not_come_back(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path, "alice")
    disk = _SlowWrites(monkeypatch)
    outcome = []

    def rename():
        try:
            queue.edit_segment(job.id, 0, "改過")
        except SpeakerNotFound as exc:
            outcome.append(str(exc))

    editing = threading.Thread(target=rename, daemon=True)
    editing.start()
    assert disk.writing.wait(5)
    queue.remove_owner("alice")
    disk.release.set()
    editing.join(5)
    assert outcome == ["找不到這個工作的辨識結果，可能已過期"]
    assert _saved_ids(tmp_path) == set()
    assert queue.share(job.id, True, frozenset()) is None


def test_sharing_that_cannot_be_saved_leaves_the_job_unchanged(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    saved = (tmp_path / "results" / f"{job.id}.json").read_bytes()

    def disk_full(*_args):
        raise OSError("No space left on device")

    monkeypatch.setattr(jobs_module, "write_atomic", disk_full)
    with pytest.raises(OSError):
        queue.share(job.id, True, frozenset({"bob"}))
    assert (job.public, job.shared_with) == (False, frozenset())
    assert (tmp_path / "results" / f"{job.id}.json").read_bytes() == saved


def test_summaries_and_counts_tell_which_jobs_are_shared(tmp_path):
    queue = _queue(tmp_path, FakeInference(finish=True))
    private, public, chosen = (_finished_job(queue, tmp_path, "alice") for _ in range(3))
    queue.share(public.id, True, frozenset())
    queue.share(chosen.id, False, frozenset({"bob"}))
    alice, bob = Principal("alice", "Alice", agent=False), Principal("bob", "Bob", agent=False)

    def shared(viewer):
        return {job["id"]: job["shared"] for job in queue.summaries(viewer)}

    expected = {private.id: False, public.id: True, chosen.id: True}
    assert shared(alice) == expected
    assert shared(ADMIN) == expected
    assert shared(bob) == {public.id: False, chosen.id: False}
    assert (queue.shared_count("alice"), queue.shared_count("bob")) == (2, 0)
    queue.share(public.id, False, frozenset())
    assert queue.shared_count("alice") == 1


def test_a_transcript_with_too_many_speakers_is_refused(tmp_path):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    speakers = [Speaker(f"S{i}", f"說話者 {i}", 0.0, None, None) for i in range(1, 202)]
    segments = [Segment(0.0, 1.0, "你好", "S1")]
    with pytest.raises(TranscriptInvalid, match="說話者最多 200 位"):
        queue.replace_transcript(job.id, 0, segments, speakers)
    assert queue.replace_transcript(job.id, 0, segments, speakers[:200]).revision == 1


def _voiceprint(length: int) -> Voiceprint:
    return Voiceprint(np.ones((1, length), dtype=np.float32), np.ones(1, dtype=np.float32))


class _Speakers:
    def __init__(self, tmp_path: Path, model: str) -> None:
        self.voiceprint_model = model
        self.voices = VoiceLibrary(tmp_path / f"{model}.json")


def _speakers_queue(tmp_path: Path, speakers: _Speakers) -> JobQueue:
    queue = JobQueue(
        FakeInference(finish=True),
        speakers,
        None,
        Glossaries(tmp_path / "glossary.json", tmp_path / "glossaries"),
        tmp_path / "jobs",
        tmp_path / "results",
        5,
        3600,
    )
    queue.start()
    return queue


def _job_with_voice(tmp_path: Path, model: str | None, length: int) -> str:
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    job.speaker_voiceprints = {"S1": _voiceprint(length)}
    job.voiceprint_model = model
    queue.replace_transcript(job.id, 0, [Segment(0.0, 1.0, "你好", "S1")], [Speaker("S1", "小明", 0.0, None, None)])
    if model is None:
        saved = tmp_path / "results" / f"{job.id}.json"
        record = json.loads(saved.read_text(encoding="utf-8"))
        record.pop("voiceprint_model", None)
        saved.write_text(json.dumps(record), encoding="utf-8")
    return job.id


def test_a_voice_from_another_voiceprint_model_cannot_be_stored(tmp_path):
    job_id = _job_with_voice(tmp_path, "old-model", 3)
    queue = _speakers_queue(tmp_path, _Speakers(tmp_path, "new-model"))
    with pytest.raises(SpeakerNotFound, match="別的聲紋模型"):
        queue.speaker_voice(job_id, "S1")
    assert queue.describe(queue.get(job_id))["result"]["voiceprint_speakers"] == []
    same = _speakers_queue(tmp_path, _Speakers(tmp_path, "old-model"))
    assert same.speaker_voice(job_id, "S1")[0] == "小明"
    assert same.describe(same.get(job_id))["result"]["voiceprint_speakers"] == ["S1"]


def test_an_older_result_without_a_model_is_judged_by_the_length_of_its_voiceprint(tmp_path):
    job_id = _job_with_voice(tmp_path, None, 3)
    speakers = _Speakers(tmp_path, "new-model")
    queue = _speakers_queue(tmp_path, speakers)
    assert queue.speaker_voice(job_id, "S1")[0] == "小明"
    speakers.voices.expect_length(5)
    with pytest.raises(SpeakerNotFound, match="別的聲紋模型"):
        queue.speaker_voice(job_id, "S1")
    speakers.voices.expect_length(3)
    assert queue.speaker_voice(job_id, "S1")[0] == "小明"


def _saved_model(tmp_path: Path, job_id: str) -> str | None:
    return json.loads((tmp_path / "results" / f"{job_id}.json").read_text(encoding="utf-8")).get("voiceprint_model")


def test_an_older_result_belongs_to_the_model_in_use_when_it_is_first_loaded(tmp_path):
    job_id = _job_with_voice(tmp_path, None, 3)
    first = _speakers_queue(tmp_path, _Speakers(tmp_path, "model-a"))
    assert first.speaker_voice(job_id, "S1")[0] == "小明"
    _wait(lambda: _saved_model(tmp_path, job_id) == "model-a")
    first.stop()
    changed = _speakers_queue(tmp_path, _Speakers(tmp_path, "model-b"))
    with pytest.raises(SpeakerNotFound, match="別的聲紋模型"):
        changed.speaker_voice(job_id, "S1")
    changed.stop()
    assert _speakers_queue(tmp_path, _Speakers(tmp_path, "model-a")).speaker_voice(job_id, "S1")[0] == "小明"


def test_an_older_result_that_does_not_fit_the_library_gets_no_model(tmp_path):
    job_id = _job_with_voice(tmp_path, None, 3)
    speakers = _Speakers(tmp_path, "model-b")
    speakers.voices.remember("小華", _voiceprint(5), "admin")
    queue = _speakers_queue(tmp_path, speakers)
    assert queue.get(job_id).voiceprint_model is None
    with pytest.raises(SpeakerNotFound, match="別的聲紋模型"):
        queue.speaker_voice(job_id, "S1")


def test_a_model_that_cannot_be_saved_does_not_lose_the_result(tmp_path, monkeypatch, caplog):
    job_id = _job_with_voice(tmp_path, None, 3)

    def refuse(*_args):
        raise OSError("磁碟已滿")

    with monkeypatch.context() as patched:
        patched.setattr(jobs_module, "write_atomic", refuse)
        queue = _speakers_queue(tmp_path, _Speakers(tmp_path, "model-a"))
        _wait(lambda: "下次啟動會再試" in caplog.text)
    assert queue.speaker_voice(job_id, "S1")[0] == "小明"
    assert _saved_ids(tmp_path) == {job_id}
    assert _saved_model(tmp_path, job_id) is None


def test_results_of_the_current_model_tell_the_library_which_voiceprints_fit(tmp_path):
    current = _job_with_voice(tmp_path, "new-model", 5)
    older = _job_with_voice(tmp_path, None, 3)
    queue = _speakers_queue(tmp_path, _Speakers(tmp_path, "new-model"))
    assert queue.speaker_voice(current, "S1")[0] == "小明"
    with pytest.raises(SpeakerNotFound, match="別的聲紋模型"):
        queue.speaker_voice(older, "S1")


def test_a_new_result_records_which_model_made_its_voiceprints(tmp_path):
    class _Run:
        seconds = 0.1
        stats = {
            "raw_clusters": 1,
            "speech_seconds": 1.0,
            "min_speaker_seconds": 0.1,
            "skipped_clusters": 0,
            "skipped_seconds": 0.0,
        }

        def wait(self):
            return [None]

        def kill(self) -> None:
            pass

    speakers = _Speakers(tmp_path, "new-model")
    speakers.run = lambda *_args: _Run()
    speakers.label = lambda transcript, _raw: (transcript, {"S1": _voiceprint(3)}, {})
    queue = _speakers_queue(tmp_path, speakers)
    decoded = tmp_path / "decoded.f32"
    decoded.write_bytes(bytes(64))
    job = queue.submit("org/model", "a.wav", decoded, 1.0, None, "auto", False, "", "admin")
    saved = tmp_path / "results" / f"{job.id}.json"
    _wait(saved.exists)
    assert json.loads(saved.read_text(encoding="utf-8"))["voiceprint_model"] == "new-model"


def test_an_edit_made_while_the_result_is_first_saved_is_not_overwritten(tmp_path, monkeypatch):
    inference = FakeInference(finish=True)
    queue = _queue(tmp_path, inference)
    disk = _SlowWrites(monkeypatch)
    job = _submit(queue, tmp_path)
    assert disk.writing.wait(5)
    editing = threading.Thread(target=queue.edit_segment, args=(job.id, 0, "改過"), daemon=True)
    editing.start()
    editing.join(0.2)
    disk.release.set()
    editing.join(5)
    _wait(lambda: queue.stats().finished)
    assert _queue(tmp_path, inference).get(job.id).transcript.text == "改過"


def test_a_result_that_expires_while_it_is_being_saved_does_not_come_back(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    job.finished_at -= 7200
    disk = _SlowWrites(monkeypatch)
    sharing = threading.Thread(target=queue.share, args=(job.id, True, frozenset()), daemon=True)
    sharing.start()
    assert disk.writing.wait(5)
    queue.reserve()
    queue.release()
    assert queue.get(job.id) is None
    disk.release.set()
    sharing.join(5)
    assert _saved_ids(tmp_path) == set()


def test_a_result_that_could_not_be_written_is_written_by_the_next_save(tmp_path, monkeypatch):
    real, broken = jobs_module.write_atomic, [True]

    def write(path, content):
        if broken[0]:
            raise OSError("No space left on device")
        real(path, content)

    monkeypatch.setattr(jobs_module, "write_atomic", write)
    queue = _queue(tmp_path, FakeInference(finish=True))
    job = _finished_job(queue, tmp_path)
    assert _saved_ids(tmp_path) == set()
    broken[0] = False
    queue.share(job.id, False, frozenset())
    assert _saved_ids(tmp_path) == {job.id}


def test_a_result_shared_the_moment_it_finishes_is_saved_with_its_finish_time(tmp_path, monkeypatch):
    queue = _queue(tmp_path, FakeInference(finish=True))
    records = []
    monkeypatch.setattr(jobs_module, "write_atomic", lambda _path, content: records.append(json.loads(content)))
    real = jobs_module.log.info

    def info(message, *args):
        if message.startswith("工作 %s 完成"):
            queue.share(args[0], True, frozenset())
        real(message, *args)

    monkeypatch.setattr(jobs_module.log, "info", info)
    job = _finished_job(queue, tmp_path)
    assert len(records) == 2
    assert [record["finished_at"] for record in records] == [job.finished_at] * 2
