import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import imageio_ffmpeg
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app import renders as renders_module
from app.audio import MediaInfo
from app.exports import ExportContext, render
from app.identity import ADMIN_ID
from app.jobs import JobStatus
from app.renders import _SUBTITLES_NAME, SOURCE_NAME, RenderQueue
from app.transcript import Segment, Transcript
from tests.test_access_token import _app
from tests.test_jobs import _wait

LONG_LINE = "這支影片的每一句字幕都很長而且中間完全沒有任何標點符號"
EDGE_PIXELS = 8
FRAME_PIXELS = 25_000_000
QUIET = ["-nostdin", "-hide_banner", "-loglevel", "error"]
PORTRAIT_CANVAS = "PlayResX: 1080\nPlayResY: 1920\n"
AUDIO_CANVAS = "PlayResX: 1920\nPlayResY: 1080\n"


def _clip(path: Path, width: int, height: int) -> None:
    source = f"color=black:size={width}x{height}:rate=10:duration=1"
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            *QUIET,
            "-f",
            "lavfi",
            "-i",
            source,
            "-c:v",
            "libx264",
            "-f",
            "mp4",
            str(path),
        ],
        check=True,
    )


def _service_with_job(tmp_path: Path, monkeypatch, video_size: tuple[int, int] | None) -> TestClient:
    transcript = Transcript(LONG_LINE, [Segment(0.0, 1.0, LONG_LINE, None)], 1.0, 0.1, None, None)
    job = SimpleNamespace(
        id="abc",
        filename="影片.mp4",
        status=JobStatus.SUCCEEDED,
        transcript=transcript,
        audio_seconds=1.0,
        video_size=video_size,
        owner=ADMIN_ID,
        readable_by=lambda _viewer: True,
    )

    class FakeQueue:
        def __init__(self, *_args) -> None:
            pass

        def get(self, job_id):
            return job if job_id == job.id else None

        def reserve(self) -> None:
            pass

        def release(self) -> None:
            pass

    monkeypatch.setattr(main_module, "JobQueue", FakeQueue)
    return TestClient(_app(tmp_path, None))


def _ffmpeg_names(exe: str, listing: str) -> set[str]:
    output = subprocess.run([exe, "-hide_banner", f"-{listing}"], capture_output=True, text=True, check=True).stdout
    return {fields[1] for fields in map(str.split, output.splitlines()) if len(fields) > 1}


def test_bundled_ffmpeg_has_the_filter_and_encoders_burning_uses(tmp_path):
    command = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)._command()
    filters = _ffmpeg_names(command[0], "filters")
    encoders = _ffmpeg_names(command[0], "encoders")
    assert command[command.index("-vf") + 1].split("=")[0] in filters
    assert command[command.index("-c:v") + 1] in encoders
    assert command[command.index("-c:a") + 1] in encoders


def test_a_fonts_folder_with_an_apostrophe_reaches_ffmpeg_intact(tmp_path):
    fonts = tmp_path / "O'Brien fonts"
    fonts.mkdir()
    transcript = Transcript("字幕", [Segment(0.0, 0.1, "字幕", None)], 0.2, 0.1, None, None)
    subtitles = render(transcript, "ass", ExportContext("影片.mp4", "Microsoft JhengHei", (320, 240)))
    (tmp_path / _SUBTITLES_NAME).write_text(subtitles, encoding="utf-8")
    command = RenderQueue(tmp_path / "renders", fonts, 1, 60, 10.0, FRAME_PIXELS)._command()
    burned = subprocess.run(
        [
            command[0],
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "debug",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=320x240:duration=0.2",
            "-vf",
            command[command.index("-vf") + 1],
            "-f",
            "null",
            "-",
        ],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert f"Setting 'fontsdir' to value '{fonts.as_posix()}'" in burned.stderr


def test_cancel_right_after_the_worker_takes_the_render(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    taken, release = threading.Event(), threading.Event()

    def render(_item):
        taken.set()
        release.wait(5)

    monkeypatch.setattr(queue, "_render", render)
    queue.start()
    render_id, directory = queue.new_directory()
    queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    assert taken.wait(5)
    try:
        assert queue.cancel(render_id)
        assert queue.describe(queue.get(render_id))["status"] == "cancelling"
    finally:
        release.set()


@pytest.mark.parametrize("size", [(720, 1280), (1280, 720)])
def test_burned_subtitles_stay_inside_the_frame(tmp_path, size):
    width, height = size
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    queue.start()
    render_id, directory = queue.new_directory()
    _clip(directory / SOURCE_NAME, width, height)
    transcript = Transcript(LONG_LINE * 2, [Segment(0.0, 1.0, LONG_LINE * 2, None)], 1.0, 0.1, None, None)
    subtitles = render(transcript, "ass", ExportContext("影片.mp4", "Microsoft JhengHei", size))
    item = queue.submit(render_id, directory, "job", subtitles, "video.mp4", 1.0, "admin")
    deadline = time.monotonic() + 60
    while not item.done:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert item.status == "succeeded", item.error
    frame = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            *QUIET,
            "-i",
            str(item.output),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    lit = np.frombuffer(frame, dtype=np.uint8).reshape(height, width) > 128
    if not lit.any():
        pytest.skip("這台電腦的 libass 找不到能畫中文的字型")
    assert not lit[:, :EDGE_PIXELS].any()
    assert not lit[:, -EDGE_PIXELS:].any()


@pytest.mark.parametrize(("stored", "canvas"), [(None, AUDIO_CANVAS), ((72, 128), PORTRAIT_CANVAS)])
def test_ass_export_uses_the_size_recorded_with_the_job(tmp_path, monkeypatch, stored, canvas):
    response = _service_with_job(tmp_path, monkeypatch, stored).get("/api/jobs/abc/export/ass")

    assert response.status_code == 200
    assert canvas in response.text


def test_burning_uses_the_uploaded_video_even_when_the_job_has_no_size(tmp_path, monkeypatch):
    clip = tmp_path / "clip.mp4"
    _clip(clip, 72, 128)
    service = _service_with_job(tmp_path, monkeypatch, None)

    response = service.post("/api/jobs/abc/renders", files={"file": ("影片.mp4", clip.read_bytes(), "video/mp4")})

    assert response.status_code == 202
    subtitles = (tmp_path / "renders" / response.json()["id"] / _SUBTITLES_NAME).read_text(encoding="utf-8")
    assert PORTRAIT_CANVAS in subtitles


def test_stopping_ends_ffmpeg_and_takes_no_more_renders(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 2, 60, 10.0, FRAME_PIXELS)
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    queue.start()
    render_id, directory = queue.new_directory()
    burning = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: burning.process is not None)
    process = burning.process

    queue.stop()
    assert process.wait(5) != 0
    _wait(lambda: burning.status == "cancelled")

    later_id, later_directory = queue.new_directory()
    later = queue.submit(later_id, later_directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    time.sleep(0.2)
    assert later.status == "queued"


@pytest.mark.parametrize(
    ("probed", "reason"),
    [
        (MediaInfo(seconds=1.0, video_size=None), "沒有影像"),
        (MediaInfo(seconds=1.0, video_size=None, frame_refused=True), "超過 25,000,000 個像素"),
        (MediaInfo(seconds=None, video_size=(72, 128)), "無法讀取這個影片的長度"),
        (MediaInfo(seconds=9.0, video_size=(72, 128)), "和這份字幕的 1.0 秒不符"),
    ],
)
def test_an_upload_that_cannot_be_burned_is_refused_and_leaves_no_files(tmp_path, monkeypatch, probed, reason):
    monkeypatch.setattr(main_module, "probe_media", lambda _path, _pixels: probed)
    service = _service_with_job(tmp_path, monkeypatch, None)

    response = service.post("/api/jobs/abc/renders", files={"file": ("影片.mp4", b"upload", "video/mp4")})

    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert list((tmp_path / "renders").iterdir()) == []


def test_a_render_running_past_its_limit_is_stopped(tmp_path, monkeypatch):
    from app import renders as renders_module

    monkeypatch.setattr(renders_module, "PROBE_TIMEOUT_SECONDS", 0)
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 0.1, FRAME_PIXELS)
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    queue.start()
    render_id, directory = queue.new_directory()
    render = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: render.done)
    assert render.status == "failed"
    assert "已中止" in render.error


def test_only_the_newest_finished_videos_are_kept(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", "open('output.mp4', 'wb').close()"])
    queue.start()
    first_id, first_directory = queue.new_directory()
    first = queue.submit(first_id, first_directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: first.done)
    second_id, second_directory = queue.new_directory()
    second = queue.submit(second_id, second_directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: second.done)
    assert second.status == "succeeded"
    assert queue.get(first_id) is None
    assert not first_directory.exists()
    assert second.output.exists()


def test_a_video_that_cannot_be_deleted_yet_is_deleted_later(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", "open('output.mp4', 'wb').close()"])
    queue.start()
    render_id, directory = queue.new_directory()
    burned = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "alice")
    _wait(lambda: burned.done)
    with monkeypatch.context() as downloading:
        downloading.setattr(renders_module, "remove_tree", lambda *_: None)
        queue.remove_owner("alice")
        queue.reserve()
        queue.release()
    assert queue.get(render_id) is None
    assert burned.output.exists()
    queue.reserve()
    queue.release()
    assert not directory.exists()


def test_too_many_finished_videos_remove_those_of_whoever_has_the_most(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 3, 60, 10.0, FRAME_PIXELS)
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", "open('output.mp4', 'wb').close()"])
    queue.start()
    burned = []
    for owner in ("alice", "bob", "bob", "bob", "bob"):
        render_id, directory = queue.new_directory()
        burned.append(queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, owner))
        _wait(lambda: burned[-1].done)
    assert [queue.get(render.id) is not None for render in burned] == [True, False, False, True, True]
    assert [render.output.exists() for render in burned] == [True, False, False, True, True]


@pytest.mark.parametrize(
    ("counted", "status", "reason"),
    [
        ((7680, 4320, 60), 422, "以平均每秒 60 格計算"),
        ((8192, 8192, 1), 422, "以平均每秒 24 格計算"),
        ((1920, 1080, 60), 202, None),
    ],
)
def test_the_pixel_limit_uses_the_counted_frames(tmp_path, monkeypatch, counted, status, reason):
    monkeypatch.setattr(main_module, "probe_media", lambda *_: MediaInfo(seconds=1.0, video_size=(16, 16)))
    monkeypatch.setattr(main_module, "count_frames", lambda *_: counted)
    service = _service_with_job(tmp_path, monkeypatch, None)
    response = service.post("/api/jobs/abc/renders", files={"file": ("影片.mp4", b"upload", "video/mp4")})
    assert response.status_code == status
    if reason is not None:
        assert reason in response.json()["detail"]
        assert "超過燒錄上限" in response.json()["detail"]


def test_characters_missing_from_the_font_are_not_logged(tmp_path, monkeypatch, caplog):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    script = "import sys; open('output.mp4', 'wb').close(); sys.stderr.write('Glyph 0x5408 not found, more text')"
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", script])
    queue.start()
    render_id, directory = queue.new_directory()
    with caplog.at_level("INFO", logger="app.renders"):
        burned = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
        _wait(lambda: "not found" in caplog.text)
    assert burned.status == "succeeded"
    assert "5408" not in caplog.text


def test_frames_larger_than_the_limit_are_not_burned(tmp_path):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, 64 * 64)
    queue.start()
    render_id, directory = queue.new_directory()
    _clip(directory / SOURCE_NAME, 128, 72)
    burning = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: burning.done)
    assert burning.status == "failed"


def test_an_upload_in_progress_keeps_the_service_busy(tmp_path):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    assert not queue.busy()
    queue.reserve()
    assert queue.busy()
    queue.release()
    assert not queue.busy()


def test_a_failed_render_reports_no_tool_output(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)
    script = "import sys; sys.stderr.write('/srv/secret/fonts/x.ttf: no such file'); sys.exit(1)"
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", script])
    queue.start()
    render_id, directory = queue.new_directory()
    render = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: render.done)
    assert render.status == "failed"
    assert "secret" not in render.error
    assert "原因記在服務日誌" in render.error


def _burning(tmp_path, monkeypatch, script: str, seconds: float = 1.0, **options):
    monkeypatch.setattr(renders_module, "_CHECK_SECONDS", 0.05, raising=False)
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS, **options)
    monkeypatch.setattr(queue, "_command", lambda: [sys.executable, "-c", script])
    queue.start()
    render_id, directory = queue.new_directory()
    (directory / SOURCE_NAME).write_bytes(b"video")
    return queue, queue.submit(render_id, directory, "job", "subtitles", "video.mp4", seconds, "admin")


def _free_disk(monkeypatch, *free: int) -> None:
    readings = list(free)

    def usage(_path):
        return SimpleNamespace(free=readings.pop(0) if len(readings) > 1 else readings[0])

    monkeypatch.setattr("shutil.disk_usage", usage)


@pytest.mark.parametrize(
    "script",
    [
        "import sys; open('output.mp4', 'wb').write(b'half'); sys.exit(1)",
        "import time; open('output.mp4', 'wb').write(b'half'); print('ready', flush=True); time.sleep(60)",
    ],
)
def test_an_unfinished_video_is_deleted_when_burning_fails(tmp_path, monkeypatch, script):
    monkeypatch.setattr(renders_module, "PROBE_TIMEOUT_SECONDS", 0)
    _, burned = _burning(tmp_path, monkeypatch, script, seconds=0.2)
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert not burned.output.exists()
    assert not (burned.directory / SOURCE_NAME).exists()


def test_an_unfinished_video_is_deleted_when_burning_cannot_run(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS)

    def broken(render, *_args):
        render.output.write_bytes(b"half")
        raise OSError("讀不到輸出")

    monkeypatch.setattr(queue, "_render", broken)
    queue.start()
    render_id, directory = queue.new_directory()
    burned = queue.submit(render_id, directory, "job", "subtitles", "video.mp4", 1.0, "admin")
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert not burned.output.exists()
    assert queue.stats().finished == {"failed": 1}


def test_a_tool_that_is_still_running_when_burning_breaks_is_stopped(tmp_path, monkeypatch):
    def broken(*_args):
        raise RuntimeError("無法建立執行緒")

    monkeypatch.setattr(RenderQueue, "_supervise", property(broken), raising=False)
    started = []
    real = subprocess.Popen

    def popen(*args, **options):
        started.append(real(*args, **options))
        return started[-1]

    monkeypatch.setattr(renders_module.subprocess, "Popen", popen)
    _, burned = _burning(tmp_path, monkeypatch, "import time; time.sleep(60)")
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert started[0].poll() is not None


def test_an_unfinished_video_is_deleted_when_burning_is_cancelled(tmp_path, monkeypatch):
    script = "import time; open('output.mp4', 'wb').write(b'half'); time.sleep(60)"
    queue, burned = _burning(tmp_path, monkeypatch, script)
    _wait(burned.output.exists)
    assert queue.cancel(burned.id)
    _wait(lambda: burned.done)
    assert burned.status == "cancelled"
    assert not burned.directory.exists()


def test_a_video_growing_past_the_limit_is_stopped_and_deleted(tmp_path, monkeypatch):
    script = "import time; open('output.mp4', 'wb').write(bytes(5000)); time.sleep(60)"
    _, burned = _burning(tmp_path, monkeypatch, script, max_upload_bytes=1000)
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert "超過上限" in burned.error
    assert not burned.output.exists()


def test_a_video_cut_short_by_the_size_limit_is_a_failure(tmp_path, monkeypatch):
    script = "open('output.mp4', 'wb').write(bytes(4000))"
    _, burned = _burning(tmp_path, monkeypatch, script, max_upload_bytes=1000)
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert "超過上限" in burned.error
    assert not burned.output.exists()


def test_ffmpeg_output_that_reaches_the_size_limit_is_not_offered(tmp_path):
    source = "testsrc2=size=640x480:rate=25:duration=4"
    queue = RenderQueue(tmp_path / "renders", tmp_path, 1, 60, 10.0, FRAME_PIXELS, max_upload_bytes=20_000)
    command = queue._command()
    assert int(command[command.index("-fs") + 1]) == 80_000
    queue.start()
    render_id, directory = queue.new_directory()
    made = [imageio_ffmpeg.get_ffmpeg_exe(), *QUIET, "-f", "lavfi", "-i", source, "-c:v", "libx264", "-f", "mp4"]
    subprocess.run([*made, str(directory / SOURCE_NAME)], check=True)
    transcript = Transcript("字幕", [Segment(0.0, 1.0, "字幕", None)], 4.0, 0.1, None, None)
    subtitles = render(transcript, "ass", ExportContext("影片.mp4", "Microsoft JhengHei", (640, 480)))
    burned = queue.submit(render_id, directory, "job", subtitles, "video.mp4", 4.0, "admin")
    deadline = time.monotonic() + 60
    while not burned.done:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert burned.status == "failed"
    assert "超過上限" in burned.error


def test_burning_does_not_start_when_the_disk_is_almost_full(tmp_path, monkeypatch):
    _free_disk(monkeypatch, 1000)
    queue, burned = _burning(tmp_path, monkeypatch, "open('started', 'wb').close()")
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert "磁碟剩餘空間" in burned.error
    assert not (burned.directory / "started").exists()
    with pytest.raises(renders_module.RenderQueueFull, match="磁碟剩餘空間"):
        queue.reserve()
    assert not queue.busy()


def test_burning_stops_when_the_disk_runs_low(tmp_path, monkeypatch):
    _free_disk(monkeypatch, 10**12, 10**12, 1000)
    script = "import time; open('output.mp4', 'wb').write(b'half'); time.sleep(60)"
    _, burned = _burning(tmp_path, monkeypatch, script)
    _wait(lambda: burned.done)
    assert burned.status == "failed"
    assert "磁碟剩餘空間" in burned.error
    assert not burned.output.exists()
