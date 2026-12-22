from __future__ import annotations

import logging
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import imageio_ffmpeg
import numpy as np

from .config import environment_without_secrets
from .logsetup import one_line

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
PROBE_TIMEOUT_SECONDS = 60
ERROR_OUTPUT_BYTES = 64 * 1024
_PROBE_OUTPUT_BYTES = 1024 * 1024
_NO_AUDIO_STREAM = "matches no streams"
_FRAME_REFUSED = "exceeds specified max pixel count"
_SAMPLE_BYTES = np.dtype(np.float32).itemsize

DEMUXERS = ",".join(
    (
        "wav",
        "w64",
        "mp3",
        "flac",
        "ogg",
        "matroska",
        "mov",
        "aac",
        "amr",
        "asf",
        "aiff",
        "caf",
        "avi",
        "flv",
        "mpeg",
        "mpegts",
        "ac3",
        "eac3",
        "wv",
        "ape",
    )
)


class AudioDecodeError(ValueError):
    pass


_DURATION = re.compile(r"^  Duration: (\d+):(\d{2}):(\d{2}(?:\.\d+)?)", re.MULTILINE)
_STREAM_START = re.compile(r"\n(?=[ \t]*Stream #)")
_VIDEO_LABEL = ": Video: "
_FRAME_SIZE = re.compile(r", ([1-9]\d*)x([1-9]\d*)(?=[ ,]|$)")
_ROTATION = re.compile(r"display ?matrix: rotation of (-?\d+(?:\.\d+)?) degrees", re.IGNORECASE)
_FRAME_RATE = re.compile(r", (\d+(?:\.\d+)?)(k?) fps(?=[ ,]|$)")
_ATTACHED_PICTURE = "(attached pic)"
_QUARTER_TURN = 90


@dataclass(frozen=True)
class MediaInfo:
    seconds: float | None
    video_size: tuple[int, int] | None
    frame_rate: float | None
    frame_refused: bool = False

    @property
    def has_video(self) -> bool:
        return self.video_size is not None


def _video_streams(probe_output: str) -> list[tuple[str, str]]:
    streams = []
    for block in _STREAM_START.split(probe_output):
        head, _, details = block.partition("\n")
        _, label, description = head.rpartition(_VIDEO_LABEL)
        if label and head.lstrip(" \t").startswith("Stream #") and _ATTACHED_PICTURE not in head:
            streams.append((description, details))
    return streams


def frame_rate(probe_output: str) -> float | None:
    for description, _ in _video_streams(probe_output)[:1]:
        found = _FRAME_RATE.search(description)
        rate = float(found[1]) * (1000 if found[2] else 1) if found else 0.0
        return rate if rate > 0 else None
    return None


def video_size(probe_output: str) -> tuple[int, int] | None:
    for description, details in _video_streams(probe_output):
        size = _FRAME_SIZE.search(description)
        if size is None:
            return None
        width, height = int(size[1]), int(size[2])
        rotation = _ROTATION.search(details)
        if rotation and round(float(rotation[1])) % (2 * _QUARTER_TURN) == _QUARTER_TURN:
            width, height = height, width
        return width, height
    return None


def read_tail(stream: BinaryIO, limit: int) -> bytes:
    kept = b""
    while chunk := stream.read(limit):
        kept = (kept + chunk)[-limit:]
    return kept


def _read_head(stream: BinaryIO, limit: int) -> bytes:
    head = stream.read(limit)
    while stream.read(limit):
        pass
    return head


def _run_ffmpeg(
    arguments: list[str], timeout: float, keep: Callable[[BinaryIO, int], bytes], limit: int
) -> tuple[int, str]:
    kept: list[bytes] = []
    with subprocess.Popen(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=environment_without_secrets(),
    ) as process:
        reader = threading.Thread(
            target=lambda: kept.append(keep(process.stderr, limit)), name="ffmpeg-stderr", daemon=True
        )
        reader.start()
        try:
            process.wait(timeout)
        except BaseException:
            process.kill()
            raise
        finally:
            reader.join()
    return process.returncode, b"".join(kept).decode("utf-8", errors="replace")


def probe_media(path: Path, max_frame_pixels: int) -> MediaInfo:
    arguments = [
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        DEMUXERS,
        "-max_pixels",
        str(max_frame_pixels),
        "-i",
        str(path),
    ]
    try:
        _, output = _run_ffmpeg(arguments, PROBE_TIMEOUT_SECONDS, _read_head, _PROBE_OUTPUT_BYTES)
    except subprocess.TimeoutExpired as exc:
        raise AudioDecodeError(f"讀取檔案資訊超過 {PROBE_TIMEOUT_SECONDS} 秒，檔案可能損壞") from exc
    found = _DURATION.search(output)
    seconds = int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else None
    size = video_size(output)
    return MediaInfo(
        seconds=seconds,
        video_size=size,
        frame_rate=frame_rate(output),
        frame_refused=size is None and _FRAME_REFUSED in output and bool(_video_streams(output)),
    )


def decode_to_file(path: Path, max_seconds: int, target: Path) -> tuple[float, list[str]]:
    arguments = [
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        DEMUXERS,
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-t",
        str(max_seconds + 1),
        "-f",
        "f32le",
        "-y",
        str(target),
    ]
    timeout = PROBE_TIMEOUT_SECONDS + max_seconds
    try:
        code, errors = _run_ffmpeg(arguments, timeout, read_tail, ERROR_OUTPUT_BYTES)
    except subprocess.TimeoutExpired as exc:
        target.unlink(missing_ok=True)
        raise AudioDecodeError(f"解碼超過 {timeout} 秒還沒完成，檔案可能損壞") from exc
    samples = target.stat().st_size // _SAMPLE_BYTES if target.exists() else 0
    if code != 0 or samples == 0 or samples > max_seconds * SAMPLE_RATE:
        target.unlink(missing_ok=True)
    problems = [line for line in errors.splitlines() if line.strip()]
    if code != 0 and _NO_AUDIO_STREAM not in errors:
        log.warning("ffmpeg 解碼 %s 失敗（結束代碼 %d）：%s", path.name, code, one_line(" ".join(problems[-3:])))
        raise AudioDecodeError("無法解析這個檔案的音訊，檔案可能損壞或不是支援的格式")
    if code != 0 or samples == 0:
        raise AudioDecodeError("檔案裡沒有可辨識的音訊")
    if samples > max_seconds * SAMPLE_RATE:
        raise AudioDecodeError(f"音訊長度超過上限 {max_seconds} 秒")
    return samples / SAMPLE_RATE, problems


def waveform(path: Path, buckets: int) -> list[float]:
    total = path.stat().st_size // _SAMPLE_BYTES
    edges = np.linspace(0, total, buckets + 1).astype(np.int64)
    peaks = np.zeros(buckets, dtype=np.float32)
    with path.open("rb") as f:
        for i in range(buckets):
            chunk = np.fromfile(f, dtype=np.float32, count=int(edges[i + 1] - edges[i]))
            if chunk.size:
                peaks[i] = np.abs(chunk).max()
    top = peaks.max()
    if top > 0:
        peaks /= top
    return [round(float(p), 3) for p in peaks]


def load_audio(path: Path) -> np.ndarray:
    return np.fromfile(path, dtype=np.float32)


def decode_audio(path: Path, max_seconds: int) -> np.ndarray:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "audio.f32"
        decode_to_file(path, max_seconds, target)
        return load_audio(target)
