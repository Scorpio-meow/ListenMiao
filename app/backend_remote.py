from __future__ import annotations

import contextlib
import io
import json
import logging
import math
import socket
import threading
import time
import wave
from collections.abc import Callable
from urllib.parse import quote

import httpx
import numpy as np

from .audio import SAMPLE_RATE
from .catalog import RemoteBackend
from .logsetup import one_line
from .segmentation import chunk_segments
from .transcript import Segment

log = logging.getLogger(__name__)

_DONE = "done"
_FAILED = frozenset({"error", "failed", "cancelled", "canceled"})
_LOGGED_REPLY_CHARACTERS = 300
_MAX_REPLY_MB = 64
_MAX_REPLY_BYTES = _MAX_REPLY_MB * 1024 * 1024


class RemoteError(RuntimeError):
    pass


class _UploadOverdue(httpx.WriteTimeout):
    pass


class _RequestTimer:
    def __init__(self, seconds: float, deadline: float | None) -> None:
        self.expired = False
        self.uploading = False
        self._seconds = seconds
        self._deadline = deadline
        self._socket: socket.socket | None = None
        self._timer: threading.Timer | None = None

    def _cut(self) -> None:
        self.expired = True
        with contextlib.suppress(OSError):
            socket.socket.shutdown(self._socket, socket.SHUT_RDWR)

    def _start(self, seconds: float) -> None:
        self.stop()
        self._timer = threading.Timer(seconds, self._cut)
        self._timer.daemon = True
        self._timer.start()

    def _upload_seconds(self) -> float:
        return self._seconds if self._deadline is None else max(self._deadline - time.monotonic(), 0.0)

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()

    def trace(self, event: str, info: dict) -> None:
        if event == "connection.connect_tcp.complete" or event.endswith(".start_tls.complete"):
            self._socket = info["return_value"].get_extra_info("socket")
        if event == "connection.connect_tcp.complete":
            self._start(self._seconds)
        elif event == "http11.send_request_headers.started":
            self.uploading = True
            self._start(self._upload_seconds())
        elif event == "http11.send_request_body.failed" and self.expired:
            raise _UploadOverdue("時限內沒有送完請求")
        elif event == "http11.send_request_body.complete" and not self.expired:
            self.uploading = False
            self._start(self._seconds)


def _wav_file(audio: np.ndarray) -> io.BytesIO:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(pcm.tobytes())
    buffer.seek(0)
    return buffer


def _client(remote: RemoteBackend) -> httpx.Client:
    return httpx.Client(
        base_url=remote.url,
        headers={"Authorization": f"Bearer {remote.api_key}", "Accept-Encoding": "identity"},
        timeout=remote.timeout_seconds,
        limits=httpx.Limits(max_keepalive_connections=0),
    )


def _shown(text: str) -> str:
    return one_line(text[:_LOGGED_REPLY_CHARACTERS])


def _request(
    client: httpx.Client,
    seconds: float,
    action: str,
    method: str,
    path: str,
    deadline: float | None = None,
    **content,
) -> object:
    timer = _RequestTimer(seconds, deadline)
    write_seconds = seconds if deadline is None else min(seconds, max(deadline - time.monotonic(), 0.001))
    timeout = httpx.Timeout(seconds, write=write_seconds)
    body = bytearray()
    try:
        with client.stream(method, path, timeout=timeout, extensions={"trace": timer.trace}, **content) as response:
            if response.headers.get("content-encoding", "identity") != "identity":
                log.warning("遠端服務%s的回應用了沒有要求的壓縮格式", action)
                raise RemoteError(f"遠端服務{action}的回應用了沒有要求的壓縮格式")
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > _MAX_REPLY_BYTES:
                    log.warning("遠端服務%s的回應超過 %d MB，已停止讀取", action, _MAX_REPLY_MB)
                    raise RemoteError(f"遠端服務{action}的回應超過 {_MAX_REPLY_MB} MB")
        if timer.expired:
            raise httpx.ReadTimeout(f"超過 {seconds:g} 秒還沒收完回應")
    except httpx.TransportError as exc:
        stalled = isinstance(exc, httpx.WriteTimeout) and write_seconds < seconds
        if timer.uploading and (timer.expired or stalled):
            raise _UploadOverdue("時限內沒有送完請求") from exc
        if timer.expired:
            raise httpx.ReadTimeout(f"超過 {seconds:g} 秒還沒收完回應") from exc
        raise
    finally:
        timer.stop()
    status = response.status_code
    if status >= 400:
        log.warning("遠端服務%s失敗（HTTP %d）：%s", action, status, _shown(body.decode("utf-8", errors="replace")))
        raise RemoteError(f"遠端服務{action}失敗（HTTP {status}），原因記在服務日誌")
    try:
        return json.loads(body)
    except (ValueError, RecursionError) as exc:
        log.warning("遠端服務%s的回應不是 JSON（HTTP %d，%d 位元組）", action, status, len(body))
        raise RemoteError(f"遠端服務{action}的回應不是 JSON（HTTP {status}）") from exc


def _reply(client: httpx.Client, seconds: float, action: str, method: str, path: str, **content) -> dict:
    data = _request(client, seconds, action, method, path, **content)
    if not isinstance(data, dict):
        log.warning("遠端服務%s的回應不是 JSON 物件，而是 %s", action, type(data).__name__)
        raise RemoteError(f"遠端服務{action}的回應不是 JSON 物件")
    return data


def _chunk(item: dict) -> tuple[float, float | None, str]:
    start = float(item["start_time"])
    end = float(item["end_time"]) if item.get("end_time") is not None else None
    if not math.isfinite(start) or (end is not None and not math.isfinite(end)):
        raise ValueError(f"時間不是有限的數字：{start!r}、{end!r}")
    text = item.get("text")
    if text is not None and not isinstance(text, str):
        raise TypeError("text 不是文字")
    return start, end, text or ""


def check_health(remote: RemoteBackend) -> None:
    try:
        with _client(remote) as client:
            _request(client, remote.timeout_seconds, "健康檢查", "GET", "/health")
    except httpx.HTTPError as exc:
        log.warning("連不上遠端服務 %s：%s", remote.url, exc)
        raise RemoteError("連不上遠端服務，原因記在服務日誌") from exc


def transcribe(
    remote: RemoteBackend,
    audio: np.ndarray,
    audio_seconds: float,
    on_progress: Callable[[float], None],
) -> tuple[list[Segment], str]:
    fields = {
        key: str(value).lower() if isinstance(value, bool) else str(value) for key, value in remote.fields.items()
    }
    deadline = time.monotonic() + remote.job_timeout_seconds
    try:
        with _client(remote) as client:
            try:
                created = _reply(
                    client,
                    remote.timeout_seconds,
                    "建立工作",
                    "POST",
                    "/v1/transcribe/jobs",
                    deadline=deadline,
                    data=fields,
                    files={"file": ("audio.wav", _wav_file(audio), "audio/wav")},
                )
            except _UploadOverdue as exc:
                log.warning("上傳錄音到遠端服務 %s 超過 %g 秒，已中止", remote.url, remote.job_timeout_seconds)
                raise RemoteError(f"上傳錄音到遠端服務超過 {remote.job_timeout_seconds:g} 秒仍未完成") from exc
            job_id = created.get("job_id")
            if not str(job_id if job_id is not None else "").strip("."):
                log.warning("遠端服務建立工作的回應沒有可用的 job_id")
                raise RemoteError("遠端服務建立工作的回應沒有可用的 job_id")
            log.info("遠端服務 %s 建立工作 %s", remote.url, _shown(str(job_id)))
            job_path = f"/v1/transcribe/jobs/{quote(str(job_id), safe='')}"
            failing_since = None
            while True:
                try:
                    job = _reply(
                        client,
                        remote.timeout_seconds,
                        "查詢工作",
                        "GET",
                        job_path,
                        params={"include_segments": "true"},
                    )
                except httpx.TransportError as exc:
                    now = time.monotonic()
                    if failing_since is None:
                        failing_since = now
                        log.warning(
                            "遠端服務 %s 查不到工作 %s 的進度，持續 %g 秒連不上就放棄：%s",
                            remote.url,
                            _shown(str(job_id)),
                            remote.timeout_seconds,
                            exc,
                        )
                    if now - failing_since > remote.timeout_seconds or now > deadline:
                        raise
                    time.sleep(remote.poll_seconds)
                    continue
                failing_since = None
                status = str(job.get("status", ""))
                if job.get("error") or status in _FAILED:
                    log.warning("遠端服務辨識失敗（%s）：%s", _shown(status), _shown(str(job.get("error") or "")))
                    raise RemoteError("遠端服務辨識失敗，原因記在服務日誌")
                progress = job.get("progress")
                if isinstance(progress, int | float) and progress >= 0:
                    on_progress(float(min(progress, 1)))
                if status == _DONE:
                    break
                if time.monotonic() > deadline:
                    raise RemoteError(f"遠端服務超過 {remote.job_timeout_seconds:g} 秒仍未完成辨識")
                time.sleep(remote.poll_seconds)
    except httpx.HTTPError as exc:
        log.warning("與遠端服務 %s 連線失敗：%s", remote.url, exc)
        raise RemoteError("與遠端服務連線失敗，原因記在服務日誌") from exc
    try:
        chunks = [_chunk(item) for item in job.get("segments") or []]
    except (KeyError, OverflowError, TypeError, ValueError) as exc:
        log.warning("遠端服務回傳的段落格式不符（%s）", type(exc).__name__)
        raise RemoteError("遠端服務回傳的段落格式不符，原因記在服務日誌") from exc
    segments = chunk_segments(sorted(chunks, key=lambda chunk: chunk[0]), audio_seconds)
    return segments, "\n".join(s.text for s in segments)
