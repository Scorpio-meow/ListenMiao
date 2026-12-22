import subprocess
import sys
import threading
import time
import wave

import imageio_ffmpeg
import numpy as np
import pytest

from app import audio
from app.audio import (
    PROBE_TIMEOUT_SECONDS,
    SAMPLE_RATE,
    AudioDecodeError,
    count_frames,
    decode_to_file,
    probe_media,
    video_size,
    waveform,
)

FRAME_PIXELS = 25_000_000
PORTRAIT = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'phone.mp4':
  Duration: 00:00:58.00, start: 0.000000, bitrate: 1499 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709, progressive), 720x1280, 1437 kb/s, 30 fps, 30 tbr, 15360 tbn (default)
  Stream #0:1[0x2](und): Audio: aac (HE-AAC) (mp4a / 0x6134706D), 44100 Hz, stereo, fltp, 58 kb/s (default)
"""

ROTATED = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'rotated.mp4':
  Duration: 00:00:02.00, start: 0.000000, bitrate: 120 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(progressive), 1920x1080 [SAR 1:1 DAR 16:9], 44 kb/s, 30 fps, 30 tbr, 15360 tbn (default)
    Metadata:
      handler_name    : VideoHandler
    Side data:
      {rotation}
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz, mono, fltp, 69 kb/s (default)
"""

COVER_ART = """Input #0, mp3, from 'song.mp3':
  Duration: 00:00:02.04, start: 0.025057, bitrate: 72 kb/s
  Stream #0:0: Audio: mp3 (mp3float), 44100 Hz, mono, fltp, 64 kb/s, start 0.025057
  Stream #0:1: Video: mjpeg (Baseline), yuvj420p(pc, bt470bg/unknown/unknown), 300x300 [SAR 1:1 DAR 1:1], 90k tbr, 90k tbn, start 0.025056 (attached pic)
"""


def _python_instead_of_ffmpeg(script):
    popen = subprocess.Popen
    return lambda _command, **options: popen([sys.executable, "-c", script], **options)


def test_waveform_peaks_are_normalized_per_bucket(tmp_path):
    path = tmp_path / "audio.f32"
    np.array([0.1, -0.2, 0.0, 0.0, -0.5, 0.25], dtype=np.float32).tofile(path)

    assert waveform(path, 3) == [0.4, 0.0, 1.0]


def test_waveform_of_short_audio_leaves_empty_buckets(tmp_path):
    path = tmp_path / "audio.f32"
    np.array([0.5], dtype=np.float32).tofile(path)

    assert waveform(path, 2) == [0.0, 1.0]


def test_video_size_reads_the_frame_size_not_the_codec_tag():
    assert video_size(PORTRAIT) == (720, 1280)


@pytest.mark.parametrize(
    ("rotation", "expected"),
    [
        ("Display Matrix: rotation of 90.00 degrees", (1080, 1920)),
        ("displaymatrix: rotation of -90.00 degrees", (1080, 1920)),
        ("Display Matrix: rotation of 270.00 degrees", (1080, 1920)),
        ("Display Matrix: rotation of -180.00 degrees", (1920, 1080)),
    ],
)
def test_video_size_follows_the_display_rotation(rotation, expected):
    assert video_size(ROTATED.format(rotation=rotation)) == expected


def test_cover_art_is_not_a_video():
    assert video_size(COVER_ART) is None
    assert video_size(COVER_ART + PORTRAIT.split("\n", 2)[2]) == (720, 1280)


def test_probe_reports_the_size_the_subtitle_filter_sees(tmp_path):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    stored = tmp_path / "stored.mp4"
    rotated = tmp_path / "rotated.mp4"
    quiet = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"]
    subprocess.run(
        [*quiet, "-f", "lavfi", "-i", "testsrc=size=640x360:rate=10:duration=1", "-c:v", "libx264", str(stored)],
        check=True,
    )
    subprocess.run([*quiet, "-display_rotation", "90", "-i", str(stored), "-c", "copy", str(rotated)], check=True)
    shown = subprocess.run(
        [*quiet, "-i", str(rotated), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True,
        check=True,
    ).stdout

    assert probe_media(stored, FRAME_PIXELS).video_size == (640, 360)
    width, height = probe_media(rotated, FRAME_PIXELS).video_size
    assert (width, height) == (360, 640)
    assert len(shown) == width * height


def test_audio_longer_than_the_limit_is_refused_and_leaves_no_file(tmp_path):
    source, target = tmp_path / "three-seconds.wav", tmp_path / "decoded.f32"
    with wave.open(str(source), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(bytes(2 * 3 * SAMPLE_RATE))

    with pytest.raises(AudioDecodeError, match="音訊長度超過上限 2 秒"):
        decode_to_file(source, 2, FRAME_PIXELS, target)
    assert not target.exists()

    seconds, _problems = decode_to_file(source, 3, FRAME_PIXELS, target)
    assert seconds == 3.0
    assert target.stat().st_size == 4 * 3 * SAMPLE_RATE


def test_a_file_that_is_not_audio_is_refused_without_the_tool_output(tmp_path, caplog):
    source = tmp_path / "secret-folder" / "meeting.m4a"
    source.parent.mkdir()
    source.write_bytes(b"not audio")
    with pytest.raises(AudioDecodeError) as raised:
        decode_to_file(source, 60, FRAME_PIXELS, tmp_path / "decoded.f32")
    assert str(raised.value) == "無法解析這個檔案的音訊，檔案可能損壞或不是支援的格式"
    assert "Invalid data" in caplog.text


def test_decoding_that_never_ends_is_stopped(tmp_path, monkeypatch):
    target = tmp_path / "decoded.f32"
    seen = []

    def hang(arguments, timeout, *_):
        seen.append(timeout)
        target.write_bytes(b"partial")
        raise subprocess.TimeoutExpired(arguments, timeout)

    monkeypatch.setattr(audio, "_run_ffmpeg", hang)
    with pytest.raises(AudioDecodeError, match=f"解碼超過 {PROBE_TIMEOUT_SECONDS + 60} 秒"):
        decode_to_file(tmp_path / "a.wav", 60, FRAME_PIXELS, target)
    assert seen == [PROBE_TIMEOUT_SECONDS + 60]
    assert not target.exists()
    with pytest.raises(AudioDecodeError, match="讀取檔案資訊超過"):
        probe_media(tmp_path / "a.wav", FRAME_PIXELS)


def test_ffmpeg_that_never_ends_is_killed(monkeypatch):
    monkeypatch.setattr(audio.subprocess, "Popen", _python_instead_of_ffmpeg("import time; time.sleep(60)"))
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        audio._run_ffmpeg([], 0.5, audio.read_tail, 10)
    assert time.monotonic() - started < 30


def test_only_the_end_of_a_long_error_output_is_kept(monkeypatch):
    script = "import sys; sys.stderr.write('x' * 5_000_000 + 'the end')"
    monkeypatch.setattr(audio.subprocess, "Popen", _python_instead_of_ffmpeg(script))
    code, tail = audio._run_ffmpeg([], 60, audio.read_tail, 1000)
    assert (code, len(tail)) == (0, 1000)
    assert tail.endswith("xthe end")
    _, head = audio._run_ffmpeg([], 60, audio._read_head, 1000)
    assert head == "x" * 1000


def test_ffmpeg_does_not_receive_the_tokens(monkeypatch):
    monkeypatch.setenv("ASR_ACCESS_TOKEN", "secret-token")
    monkeypatch.setenv("BREEZE_API_KEY", "secret-key")
    script = "import os, sys; sys.stderr.write(' '.join(f'{k}={v}' for k, v in os.environ.items()))"
    monkeypatch.setattr(audio.subprocess, "Popen", _python_instead_of_ffmpeg(script))
    _, seen = audio._run_ffmpeg([], 60, audio.read_tail, 100_000)
    assert "PATH=" in seen.upper()
    assert "secret" not in seen


def test_thousands_of_blank_comment_lines_are_read_quickly():
    output = "Input #0, flac, from 'a.flac':\n  Metadata:\n" + "\n" * 200_000 + PORTRAIT.split("\n", 1)[1]
    started = time.perf_counter()
    assert video_size(output) == (720, 1280)
    assert time.perf_counter() - started < 2


def test_a_forged_language_tag_on_one_line_does_not_change_the_size():
    forged = PORTRAIT.replace("(und): Video:", "(x): Video: a, 16x16, 1 fps, (): Video:")
    assert video_size(forged) == (720, 1280)


def test_a_comment_that_looks_like_a_duration_is_ignored(tmp_path):
    source = tmp_path / "comment.flac"
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            *("-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=1"),
            *("-metadata", "comment=Duration: 00:10:00.00", str(source)),
        ],
        check=True,
    )
    assert probe_media(source, FRAME_PIXELS).seconds == 1.0


def test_a_video_without_sound_says_so(tmp_path):
    source = tmp_path / "silent.mp4"
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            *(
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:size=64x64:duration=1",
            ),
            *("-c:v", "libx264", str(source)),
        ],
        check=True,
    )
    with pytest.raises(AudioDecodeError, match="檔案裡沒有可辨識的音訊"):
        decode_to_file(source, 60, FRAME_PIXELS, tmp_path / "decoded.f32")


def test_a_frame_the_decoder_refuses_is_told_apart_from_a_file_without_pictures(tmp_path):
    clip = tmp_path / "clip.mkv"
    color = ["-f", "lavfi", "-i", "color=size=64x64:rate=1:duration=1", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p"]
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", *color, str(clip)], check=True)
    assert not probe_media(clip, 64 * 64).frame_refused
    refused = probe_media(clip, 64 * 64 - 1)
    assert refused.frame_refused
    assert not refused.has_video


def _ffmpeg(*arguments: str) -> None:
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", *arguments], check=True)


def test_absurdly_long_numbers_in_the_file_info_are_ignored(monkeypatch, tmp_path):
    forged = f"  Duration: {'9' * 5000}:00:00.00, start: 0.000000\n"
    monkeypatch.setattr(audio, "_run_ffmpeg", lambda *_: (1, forged + PORTRAIT))
    assert probe_media(tmp_path / "a.mp4", FRAME_PIXELS).seconds == 58.0
    turned = ROTATED.format(rotation=f"displaymatrix: rotation of {'9' * 400} degrees")
    assert video_size(turned) == (1920, 1080)


def test_pictures_beside_the_audio_are_not_decoded(tmp_path, monkeypatch):
    source = tmp_path / "pictures.mkv"
    picture = ("-f", "lavfi", "-i", "color=black:size=512x512:rate=1:duration=1")
    _ffmpeg("-f", "lavfi", "-i", "sine=duration=1", *picture, "-c:v", "png", "-c:a", "flac", str(source))
    seen = []
    run = audio._run_ffmpeg

    def recorded(arguments, *rest):
        result = run(arguments, *rest)
        seen.append((arguments, result[1]))
        return result

    monkeypatch.setattr(audio, "_run_ffmpeg", recorded)
    seconds, problems = decode_to_file(source, 60, 512 * 512 - 1, tmp_path / "decoded.f32")
    arguments, errors = seen[0]
    assert seconds == 1.0
    assert "exceeds specified max pixel count" in errors
    assert problems == []
    assert arguments.index("-max_pixels") < arguments.index("-i")


def test_frames_are_counted_from_the_video_and_not_from_what_it_says(tmp_path):
    forged = "eng\n  Stream #0:7: Video: h264, yuv420p, 16x16, 1 fps\n"
    clip = ("-f", "lavfi", "-i", "color=black:size=320x240:rate=50:duration=1", "-c:v", "libx264")
    source = tmp_path / "forged.mkv"
    _ffmpeg(*clip, "-metadata:s:v:0", f"language={forged}", str(source))
    assert probe_media(source, FRAME_PIXELS).video_size == (16, 16)
    assert count_frames(source, FRAME_PIXELS, 1.0) == (320, 240, 50)


def test_a_file_without_a_video_has_no_frames_to_count(tmp_path):
    source = tmp_path / "sound.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=duration=1", str(source))
    with pytest.raises(AudioDecodeError, match="無法讀取這個影片的影格"):
        count_frames(source, FRAME_PIXELS, 1.0)


def test_closing_the_service_ends_ffmpeg_and_starts_no_more(monkeypatch):
    monkeypatch.setattr(audio, "_stopping", threading.Event())
    monkeypatch.setattr(audio.subprocess, "Popen", _python_instead_of_ffmpeg("import time; time.sleep(60)"))
    codes = []
    worker = threading.Thread(target=lambda: codes.append(audio._run_ffmpeg([], 60, audio.read_tail, 10)[0]))
    started = time.monotonic()
    worker.start()
    while not audio._running and time.monotonic() - started < 30:
        time.sleep(0.01)
    audio.stop_ffmpeg()
    worker.join(30)
    codes.append(audio._run_ffmpeg([], 60, audio.read_tail, 10)[0])
    assert time.monotonic() - started < 30
    assert len(codes) == 2
    assert 0 not in codes
