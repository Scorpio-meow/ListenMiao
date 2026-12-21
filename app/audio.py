from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
import numpy as np

SAMPLE_RATE = 16_000
PROBE_TIMEOUT_SECONDS = 60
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


_STREAM_START = re.compile(r"\n(?=\s*Stream #)")
_VIDEO_STREAM = re.compile(r"\s*Stream #\S+.*: Video:")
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

    @property
    def has_video(self) -> bool:
        return self.video_size is not None


def _video_blocks(probe_output: str) -> list[str]:
    return [
        block
        for block in _STREAM_START.split(probe_output)
        if _VIDEO_STREAM.match(block.split("\n", 1)[0]) and _ATTACHED_PICTURE not in block.split("\n", 1)[0]
    ]


def frame_rate(probe_output: str) -> float | None:
    for block in _video_blocks(probe_output)[:1]:
        found = _FRAME_RATE.search(block.split("\n", 1)[0])
        rate = float(found[1]) * (1000 if found[2] else 1) if found else 0.0
        return rate if rate > 0 else None
    return None


def video_size(probe_output: str) -> tuple[int, int] | None:
    for block in _video_blocks(probe_output):
        head = block.split("\n", 1)[0]
        size = _FRAME_SIZE.search(head)
        if size is None:
            return None
        width, height = int(size[1]), int(size[2])
        rotation = _ROTATION.search(block)
        if rotation and round(float(rotation[1])) % (2 * _QUARTER_TURN) == _QUARTER_TURN:
            width, height = height, width
        return width, height
    return None


def probe_media(path: Path) -> MediaInfo:
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-hide_banner",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        DEMUXERS,
        "-i",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=False, timeout=PROBE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        raise AudioDecodeError(f"讀取檔案資訊超過 {PROBE_TIMEOUT_SECONDS} 秒，檔案可能損壞") from exc
    output = proc.stderr.decode("utf-8", errors="replace")
    found = re.search(r"Duration: (\d+):(\d{2}):(\d{2}(?:\.\d+)?)", output)
    seconds = int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else None
    return MediaInfo(seconds=seconds, video_size=video_size(output), frame_rate=frame_rate(output))


def decode_to_file(path: Path, max_seconds: int, target: Path) -> tuple[float, list[str]]:
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-hide_banner",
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
        proc = subprocess.run(cmd, capture_output=True, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        target.unlink(missing_ok=True)
        raise AudioDecodeError(f"解碼超過 {timeout} 秒還沒完成，檔案可能損壞") from exc
    samples = target.stat().st_size // _SAMPLE_BYTES if target.exists() else 0
    if proc.returncode != 0 or samples == 0 or samples > max_seconds * SAMPLE_RATE:
        target.unlink(missing_ok=True)
    problems = [line for line in proc.stderr.decode("utf-8", errors="replace").splitlines() if line.strip()]
    if proc.returncode != 0:
        reason = (
            problems[-1].strip().replace(str(path), path.name).replace(str(target), target.name) if problems else ""
        )
        raise AudioDecodeError("無法解析這個檔案的音訊" + (f"：{reason}" if reason else ""))
    if samples == 0:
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
