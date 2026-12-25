import errno
import io
import logging
import os
import subprocess
import sys
import wave
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.catalog import load_catalog
from app.config import Settings, WatchSettings
from app.jobs import JobQueue, QueueFull
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
MODEL = load_catalog(ROOT / "models.json").models[0].id
SAMPLE_RATE = 16_000
IN_USE = "程序無法存取檔案，因為檔案正由另一個程序使用。"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=7860,
        allowed_hosts=frozenset({"testserver"}),
        access_token=None,
        agent_token=None,
        models_file=ROOT / "models.json",
        data_dir=tmp_path,
        hardware_profile=tmp_path / "hardware-profile.json",
        max_upload_mb=1,
        max_audio_seconds=60,
        max_queue=1,
        job_ttl_seconds=60,
        max_render_pixels=600_000_000,
        render_timeout_ratio=10.0,
        subtitle_font="Font",
        subtitle_fonts_dir=tmp_path,
        log_level="INFO",
        log_file_mb=1,
        log_file_count=1,
        model_idle_seconds=None,
        watch=None,
    )


def _tone() -> bytes:
    t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    samples = (np.sin(2 * np.pi * 440 * t) * 0.5 * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(samples.tobytes())
    return buffer.getvalue()


@pytest.fixture
def jobs_dir(tmp_path) -> Path:
    path = _settings(tmp_path).jobs_dir
    path.mkdir(parents=True)
    return path


@pytest.fixture
def service(tmp_path, jobs_dir) -> TestClient:
    return TestClient(create_app(_settings(tmp_path)))


def _post(service: TestClient, data: bytes):
    return service.post(
        "/api/jobs",
        data={"model": MODEL, "speakers": "off", "punctuation": "off"},
        files={"file": ("週會錄音.wav", data, "audio/wav")},
    )


class RefusedDeletes:
    def __init__(self, monkeypatch) -> None:
        self.paths: set[str] = set()
        monkeypatch.setattr(os, "unlink", self._guard(os.unlink))
        monkeypatch.setattr(os, "rmdir", self._guard(os.rmdir))

    def _guard(self, real):
        def call(path, *args, **kwargs):
            if kwargs.get("dir_fd") is None and os.fspath(path) in self.paths:
                raise PermissionError(errno.EACCES, IN_USE, os.fspath(path))
            return real(path, *args, **kwargs)

        return call

    def grab(self, path: str) -> None:
        self.paths.add(path)

    def release(self) -> None:
        self.paths.clear()


class WindowsHandles:
    def __init__(self, _monkeypatch) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateFileW.restype = wintypes.HANDLE
        self._kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._invalid = wintypes.HANDLE(-1).value
        self._handles: list[int] = []
        self.paths: set[str] = set()

    def grab(self, path: str) -> None:
        generic_read, share_read_write, open_existing, backup_semantics = 0x80000000, 0x3, 3, 0x02000000
        handle = self._kernel32.CreateFileW(
            path, generic_read, share_read_write, None, open_existing, backup_semantics, None
        )
        if handle == self._invalid:
            raise self._ctypes.WinError(self._ctypes.get_last_error())
        self._handles.append(handle)
        self.paths.add(path)

    def release(self) -> None:
        for handle in self._handles:
            self._kernel32.CloseHandle(handle)
        self._handles.clear()


@pytest.fixture(
    params=[
        pytest.param(RefusedDeletes, id="refused-deletes"),
        pytest.param(
            WindowsHandles,
            id="windows-handles",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 會因為開著的 handle 擋住刪除"),
        ),
    ]
)
def holder(request, monkeypatch) -> Iterator[RefusedDeletes | WindowsHandles]:
    holder = request.param(monkeypatch)
    real_submit = JobQueue.submit

    def submit(self, *args, **kwargs):
        job = real_submit(self, *args, **kwargs)
        for path in job.audio_path.parent.iterdir():
            if path != job.audio_path:
                holder.grab(str(path))
        return job

    monkeypatch.setattr(JobQueue, "submit", submit)
    try:
        yield holder
    finally:
        holder.release()


def test_upload_leaves_only_the_queued_audio(service, jobs_dir):
    response = _post(service, _tone())

    assert response.status_code == 202
    assert [p.name for p in jobs_dir.iterdir()] == [f"{response.json()['id']}.f32"]


def test_job_is_accepted_when_scratch_files_are_still_in_use(service, jobs_dir, holder, caplog):
    with caplog.at_level(logging.WARNING, logger="app.main"):
        response = _post(service, _tone())

    assert response.status_code == 202
    job_id = response.json()["id"]
    assert holder.paths
    assert [job["id"] for job in service.get("/api/jobs").json()["jobs"]] == [job_id]
    assert (jobs_dir / f"{job_id}.f32").exists()
    assert not [p for p in jobs_dir.iterdir() if p.is_dir()]
    assert any("刪不掉" in r.getMessage() for r in caplog.records)


def test_rejected_upload_leaves_no_scratch_files(service, jobs_dir):
    response = _post(service, b"not audio at all")

    assert response.status_code == 422
    assert list(jobs_dir.iterdir()) == []


@pytest.mark.parametrize(("upload", "expected"), [("video", (72, 128)), ("audio", None)])
def test_upload_records_the_video_size_for_subtitle_exports(service, tmp_path, monkeypatch, upload, expected):
    recorded = []
    submit = JobQueue.submit

    def recording(self, *args):
        job = submit(self, *args)
        recorded.append(job.video_size)
        return job

    monkeypatch.setattr(JobQueue, "submit", recording)
    if upload == "video":
        source = tmp_path / "portrait.mp4"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:size=72x128:rate=10:duration=1",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                "-shortest",
                str(source),
            ],
            check=True,
        )
        data = source.read_bytes()
    else:
        data = _tone()

    assert _post(service, data).status_code == 202
    assert recorded == [expected]


def test_a_broken_glossary_file_is_reported_with_the_reason(service, tmp_path):
    (tmp_path / "glossary.json").write_text("{", encoding="utf-8")
    response = service.get("/api/glossary")
    assert response.status_code == 422
    assert "glossary.json" in response.json()["detail"]


def test_an_unreadable_glossary_file_is_reported_with_the_reason(service, tmp_path):
    (tmp_path / "glossary.json").mkdir()
    response = service.get("/api/glossary")
    assert response.status_code == 422
    assert "glossary.json" in response.json()["detail"]
    assert str(tmp_path) not in response.json()["detail"]


def test_a_full_queue_rejects_the_upload_before_saving_or_decoding_it(service, jobs_dir, monkeypatch):
    calls = []

    def count(name: str) -> None:
        original = getattr(main_module, name)

        def counting(*args):
            calls.append(name)
            return original(*args)

        monkeypatch.setattr(main_module, name, counting)

    count("_save_upload")
    count("decode_to_file")
    accepted = _post(service, _tone())
    assert accepted.status_code == 202
    assert _post(service, _tone()).status_code == 503
    assert calls == ["_save_upload", "decode_to_file"]
    assert [p.name for p in jobs_dir.iterdir()] == [f"{accepted.json()['id']}.f32"]


def test_a_full_queue_rejects_a_watched_file_before_decoding_it(tmp_path, jobs_dir, monkeypatch):
    enqueues = []
    decoded = []
    decode = main_module.decode_to_file

    class Watcher:
        def __init__(self, settings, queue, enqueue, font) -> None:
            enqueues.append(enqueue)

    def counting(*args):
        decoded.append(args)
        return decode(*args)

    monkeypatch.setattr(main_module, "FolderWatcher", Watcher)
    monkeypatch.setattr(main_module, "decode_to_file", counting)
    watch = WatchSettings(tmp_path, MODEL, "off", False, ("srt",), 1)
    service = TestClient(create_app(replace(_settings(tmp_path), watch=watch)))
    assert _post(service, _tone()).status_code == 202
    recording = tmp_path / "meeting.wav"
    recording.write_bytes(_tone())
    with pytest.raises(QueueFull):
        enqueues[0](recording)
    assert len(decoded) == 1


def test_a_speaker_count_with_thousands_of_digits_is_refused(service):
    response = service.post(
        "/api/jobs",
        data={"model": MODEL, "speakers": "9" * 5000, "punctuation": "off"},
        files={"file": ("a.wav", _tone(), "audio/wav")},
    )
    assert response.status_code == 400


def test_an_endless_page_address_is_not_found(service):
    assert service.get("/" + "a" * 5000).status_code == 404
    assert service.get("/icon.svg").headers["content-type"] == "image/svg+xml; charset=utf-8"


def test_the_sender_cannot_choose_how_the_upload_form_is_decoded(service):
    upload = service.build_request(
        "POST",
        "/api/jobs",
        data={"model": MODEL, "speakers": "off", "punctuation": "off"},
        files={"file": ("週會錄音.wav", _tone(), "audio/wav")},
    )
    upload.headers["content-type"] += "; charset=punycode"
    response = service.send(upload)
    assert response.status_code == 202
    assert response.json()["filename"] == "週會錄音.wav"


def test_line_separators_and_blank_letters_are_removed_from_names_and_hotwords(service):
    from app.main import _clean_filename, _hotwords

    assert _clean_filename("folder/週會\u2028\u3164紀錄\ue0100.m4a") == "週會 紀錄\ue0100.m4a"
    assert _hotwords("喵喵\u200b、\u202e聽寫\n喵") == "喵喵、聽寫 喵"


def test_a_watched_file_waits_while_an_upload_holds_the_last_place(tmp_path, jobs_dir, monkeypatch):
    import dataclasses

    from app import main as main_module
    from app.config import WatchSettings
    from app.jobs import QueueFull

    captured = {}

    class Watcher:
        def __init__(self, _settings, queue, enqueue, _font) -> None:
            captured.update(queue=queue, enqueue=enqueue)

        def require_inside(self, _source) -> None:
            pass

    monkeypatch.setattr(main_module, "FolderWatcher", Watcher)
    watch = WatchSettings(tmp_path, MODEL, "off", False, ("txt",), 5)
    create_app(dataclasses.replace(_settings(tmp_path), watch=watch))
    source = tmp_path / "a.wav"
    source.write_bytes(_tone())
    queue = captured["queue"]
    queue.reserve()
    with pytest.raises(QueueFull):
        captured["enqueue"](source)
    queue.release()
    assert captured["enqueue"](source).filename == "a.wav"
    assert queue.busy()
