import errno
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from app import watch as watch_module
from app.audio import AudioDecodeError
from app.config import WatchSettings
from app.glossary import GlossaryError
from app.hotwords import HotwordsError
from app.jobs import JobStatus
from app.transcript import Segment, Transcript
from app.watch import FolderWatcher, error_path, output_path


@dataclass
class FakeJob:
    id: str
    filename: str = "a.wav"
    status: JobStatus = JobStatus.QUEUED
    video_size: tuple[int, int] | None = None
    transcript: Transcript | None = None
    error: str | None = None

    @property
    def done(self) -> bool:
        return self.status in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED)


@dataclass
class FakeQueue:
    jobs: dict = field(default_factory=dict)

    def get(self, job_id):
        return self.jobs.get(job_id)


def _watcher(tmp_path: Path, queue: FakeQueue, submitted: list[Path]):
    def enqueue(source: Path):
        job = FakeJob(id=f"job{len(submitted)}")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    settings = WatchSettings(tmp_path, "org/model", "auto", True, ("srt", "md"), 1)
    return FolderWatcher(settings, queue, enqueue, "Font")


def test_files_are_submitted_once_their_size_settles_and_results_are_written(tmp_path):
    queue, submitted = FakeQueue(), []
    watcher = _watcher(tmp_path, queue, submitted)
    source = tmp_path / "會議.m4a"
    source.write_bytes(b"abc")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    watcher.scan()
    assert submitted == []
    watcher.scan()
    assert submitted == [source]
    watcher.scan()
    assert submitted == [source]
    job = queue.jobs["job0"]
    job.status = JobStatus.SUCCEEDED
    job.transcript = Transcript("你好", [Segment(0.0, 1.0, "你好", None)], 1.0, 0.1, None, None)
    watcher.scan()
    assert output_path(source, "srt").read_text(encoding="utf-8").endswith("你好\n")
    assert output_path(source, "md").exists()
    watcher.scan()
    watcher.scan()
    assert submitted == [source]
    assert watcher.status()["processed"] == 1


def test_failed_job_leaves_an_error_file_and_is_not_retried(tmp_path):
    queue, submitted = FakeQueue(), []
    watcher = _watcher(tmp_path, queue, submitted)
    source = tmp_path / "a.wav"
    source.write_bytes(b"abc")
    watcher.scan()
    watcher.scan()
    queue.jobs["job0"].status = JobStatus.FAILED
    queue.jobs["job0"].error = "無法解析"
    watcher.scan()
    assert "無法解析" in error_path(source).read_text(encoding="utf-8")
    watcher.scan()
    watcher.scan()
    assert submitted == [source]


def test_full_queue_is_logged_once_and_retried(tmp_path, caplog):
    from app.jobs import QueueFull

    queue, submitted = FakeQueue(), []
    full = [True]

    def enqueue(source: Path):
        if full[0]:
            raise QueueFull("full")
        job = FakeJob(id="job0")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    watcher = FolderWatcher(WatchSettings(tmp_path, "org/model", "auto", True, ("srt",), 1), queue, enqueue, "Font")
    (tmp_path / "a.wav").write_bytes(b"abc")
    with caplog.at_level("INFO", logger="app.watch"):
        for _ in range(4):
            watcher.scan()
    assert sum("排隊已滿" in r.getMessage() for r in caplog.records) == 1
    full[0] = False
    watcher.scan()
    assert submitted == [tmp_path / "a.wav"]


def test_results_that_cannot_be_written_are_retried_without_transcribing_again(tmp_path, monkeypatch, caplog):
    queue, submitted = FakeQueue(), []
    watcher = _watcher(tmp_path, queue, submitted)
    source = tmp_path / "a.wav"
    source.write_bytes(b"abc")
    watcher.scan()
    watcher.scan()
    job = queue.jobs["job0"]
    job.status = JobStatus.SUCCEEDED
    job.transcript = Transcript("你好", [Segment(0.0, 1.0, "你好", None)], 1.0, 0.1, None, None)

    def refuse(path, content):
        raise OSError(errno.EROFS, "資料夾唯讀", "/srv/secret/a.wav.txt")

    with monkeypatch.context() as patched, caplog.at_level("WARNING", logger="app.watch"):
        patched.setattr(watch_module, "write_atomic", refuse)
        for _ in range(6):
            watcher.scan()
    assert submitted == [source]
    assert "資料夾唯讀" in watcher.status()["error"]
    assert "secret" not in watcher.status()["error"]
    assert sum("資料夾唯讀" in record.getMessage() for record in caplog.records) == 1
    watcher.scan()
    assert output_path(source, "srt").exists()
    assert watcher.status()["error"] is None
    assert watcher.status()["processed"] == 1
    assert submitted == [source]


def test_a_file_whose_error_cannot_be_written_does_not_block_the_files_after_it(tmp_path, monkeypatch, caplog):
    queue, submitted, attempts, refused = FakeQueue(), [], [], []

    def enqueue(source: Path):
        attempts.append(source.name)
        if source.name == "a.wav":
            raise AudioDecodeError("無法解析這個檔案的音訊")
        job = FakeJob(id=f"job{len(submitted)}")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    def refuse(path, content):
        refused.append(path.name)
        raise OSError(errno.EROFS, "資料夾唯讀", "/srv/secret/a.wav.txt")

    watcher = FolderWatcher(WatchSettings(tmp_path, "org/model", "auto", True, ("srt",), 1), queue, enqueue, "Font")
    broken = tmp_path / "a.wav"
    broken.write_bytes(b"abc")
    (tmp_path / "b.wav").write_bytes(b"abc")
    with monkeypatch.context() as patched:
        patched.setattr(watch_module, "write_atomic", refuse)
        with caplog.at_level("WARNING", logger="app.watch"):
            for _ in range(4):
                watcher.scan()
        assert submitted == [tmp_path / "b.wav"]
        assert "a.wav（無法辨識" in watcher.status()["error"]
        assert sum("無法解析這個檔案的音訊" in record.getMessage() for record in caplog.records) == 1
        assert attempts.count("a.wav") == 1
        probes = [name for name in refused if "probe" in name]
        assert probes
        assert min(len(name) for name in probes) >= len(error_path(broken).name)
        broken.write_bytes(b"abcdef")
        watcher.scan()
        watcher.scan()
        assert attempts.count("a.wav") == 2
    watcher.scan()
    assert "無法解析這個檔案的音訊" in error_path(broken).read_text(encoding="utf-8")
    assert attempts.count("a.wav") == 3
    assert watcher.status()["error"] is None
    assert not list(tmp_path.glob("*.probe*"))


def test_a_hotword_rejection_whose_error_file_cannot_be_written_is_retried(tmp_path, monkeypatch, caplog):
    queue, submitted = FakeQueue(), []
    too_long = [True]

    def enqueue(source: Path):
        if too_long[0]:
            raise HotwordsError("熱詞太長")
        job = FakeJob(id=f"job{len(submitted)}")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    def refuse(path, content):
        raise OSError(errno.EROFS, "資料夾唯讀", "/srv/secret/a.wav.txt")

    watcher = FolderWatcher(WatchSettings(tmp_path, "org/model", "auto", True, ("srt",), 1), queue, enqueue, "Font")
    source = tmp_path / "a.wav"
    source.write_bytes(b"abc")
    monkeypatch.setattr(watch_module, "write_atomic", refuse)
    with caplog.at_level("WARNING", logger="app.watch"):
        for _ in range(3):
            watcher.scan()
    assert submitted == []
    assert "熱詞太長" in watcher.status()["error"]
    assert sum("熱詞太長" in record.getMessage() for record in caplog.records) == 1
    too_long[0] = False
    watcher.scan()
    assert submitted == [source]
    assert not error_path(source).exists()


def test_a_remembered_rejection_is_judged_again_once_the_folder_is_writable(tmp_path, monkeypatch):
    queue, submitted = FakeQueue(), []
    disk_full = [True]

    def enqueue(source: Path):
        if disk_full[0]:
            raise AudioDecodeError("無法解析這個檔案的音訊：No space left on device")
        job = FakeJob(id=f"job{len(submitted)}")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    def refuse(path, content):
        raise OSError(errno.ENOSPC, "磁碟已滿")

    watcher = FolderWatcher(WatchSettings(tmp_path, "org/model", "auto", True, ("srt",), 1), queue, enqueue, "Font")
    source = tmp_path / "a.wav"
    source.write_bytes(b"abc")
    with monkeypatch.context() as patched:
        patched.setattr(watch_module, "write_atomic", refuse)
        for _ in range(3):
            watcher.scan()
    disk_full[0] = False
    watcher.scan()
    assert submitted == [source]
    assert not error_path(source).exists()
    assert not list(tmp_path.glob("*.probe*"))


def test_a_broken_glossary_is_reported_instead_of_stopping_the_watcher(tmp_path, caplog):
    queue, submitted = FakeQueue(), []
    broken = [True]

    def enqueue(source: Path):
        if broken[0]:
            raise GlossaryError("詞彙表 glossary.json 不是有效的 JSON")
        job = FakeJob(id=f"job{len(submitted)}")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    watcher = FolderWatcher(WatchSettings(tmp_path, "org/model", "auto", True, ("srt",), 1), queue, enqueue, "Font")
    (tmp_path / "a.wav").write_bytes(b"abc")
    with caplog.at_level("WARNING", logger="app.watch"):
        for _ in range(4):
            watcher.scan()
    assert "詞彙表" in watcher.status()["error"]
    assert sum("詞彙表" in record.getMessage() for record in caplog.records) == 1
    assert submitted == []
    broken[0] = False
    watcher.scan()
    assert submitted == [tmp_path / "a.wav"]
    assert watcher.status()["error"] is None


@pytest.mark.parametrize("failure", [ValueError("secret detail"), OSError(errno.EACCES, "存取被拒", "/srv/secret")])
def test_a_file_that_fails_unexpectedly_does_not_block_the_files_after_it(tmp_path, caplog, failure):
    queue, submitted = FakeQueue(), []

    def enqueue(source: Path):
        if source.name == "a.wav":
            raise failure
        job = FakeJob(id=f"job{len(submitted)}")
        queue.jobs[job.id] = job
        submitted.append(source)
        return job

    watcher = FolderWatcher(WatchSettings(tmp_path, "org/model", "auto", True, ("srt",), 1), queue, enqueue, "Font")
    broken = tmp_path / "a.wav"
    broken.write_bytes(b"abc")
    (tmp_path / "b.wav").write_bytes(b"abc")
    for _ in range(3):
        watcher.scan()
    assert submitted == [tmp_path / "b.wav"]
    if isinstance(failure, OSError):
        assert watcher.status()["error"].endswith("a.wav（存取被拒）")
        assert not error_path(broken).exists()
    else:
        text = error_path(broken).read_text(encoding="utf-8")
        assert "未預期的錯誤" in text
        assert "secret" not in text
        assert watcher.status()["error"] is None
        assert caplog.text.count("Traceback") == 1
