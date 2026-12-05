from __future__ import annotations

import io
import logging
import time
import wave
from collections.abc import Callable

import httpx
import numpy as np

from .audio import SAMPLE_RATE
from .catalog import RemoteBackend
from .segmentation import chunk_segments
from .transcript import Segment

log = logging.getLogger(__name__)

_DONE = "done"
_FAILED = frozenset({"error", "failed", "cancelled", "canceled"})


class RemoteError(RuntimeError):
    pass


def _wav_bytes(audio: np.ndarray) -> bytes:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _client(remote: RemoteBackend) -> httpx.Client:
    return httpx.Client(
        base_url=remote.url,
        headers={"Authorization": f"Bearer {remote.api_key}"},
        timeout=remote.timeout_seconds,
    )


def _check(response: httpx.Response, action: str) -> dict:
    if response.status_code >= 400:
        raise RemoteError(f"遠端服務{action}失敗（HTTP {response.status_code}）：{response.text[:300]}")
    try:
        return response.json()
    except ValueError as exc:
        raise RemoteError(
            f"遠端服務{action}的回應不是 JSON（HTTP {response.status_code}）：{response.text[:300]}"
        ) from exc


def _reply(response: httpx.Response, action: str) -> dict:
    data = _check(response, action)
    if not isinstance(data, dict):
        raise RemoteError(f"遠端服務{action}的回應不是 JSON 物件：{response.text[:300]}")
    return data


def check_health(remote: RemoteBackend) -> None:
    try:
        with _client(remote) as client:
            _check(client.get("/health"), "健康檢查")
    except httpx.HTTPError as exc:
        raise RemoteError(f"連不上遠端服務 {remote.url}：{exc}") from exc


def transcribe(
    remote: RemoteBackend,
    audio: np.ndarray,
    audio_seconds: float,
    on_progress: Callable[[float], None],
) -> tuple[list[Segment], str]:
    fields = {
        key: str(value).lower() if isinstance(value, bool) else str(value) for key, value in remote.fields.items()
    }
    try:
        with _client(remote) as client:
            created = _reply(
                client.post(
                    "/v1/transcribe/jobs",
                    data=fields,
                    files={"file": ("audio.wav", _wav_bytes(audio), "audio/wav")},
                ),
                "建立工作",
            )
            job_id = created.get("job_id")
            if job_id in (None, ""):
                raise RemoteError(f"遠端服務建立工作的回應沒有 job_id：{str(created)[:300]}")
            log.info("遠端服務 %s 建立工作 %s", remote.url, job_id)
            deadline = time.monotonic() + remote.job_timeout_seconds
            failing_since = None
            while True:
                try:
                    job = _reply(
                        client.get(f"/v1/transcribe/jobs/{job_id}", params={"include_segments": "true"}),
                        "查詢工作",
                    )
                except httpx.TransportError as exc:
                    now = time.monotonic()
                    if failing_since is None:
                        failing_since = now
                        log.warning(
                            "遠端服務 %s 查不到工作 %s 的進度，持續 %g 秒連不上就放棄：%s",
                            remote.url,
                            job_id,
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
                    raise RemoteError(f"遠端服務辨識失敗：{job.get('error') or status}")
                if isinstance(job.get("progress"), int | float):
                    on_progress(min(max(float(job["progress"]), 0.0), 1.0))
                if status == _DONE:
                    break
                if time.monotonic() > deadline:
                    raise RemoteError(f"遠端服務超過 {remote.job_timeout_seconds:g} 秒仍未完成辨識")
                time.sleep(remote.poll_seconds)
    except httpx.HTTPError as exc:
        raise RemoteError(f"與遠端服務 {remote.url} 連線失敗：{exc}") from exc
    try:
        chunks = [
            (
                float(item["start_time"]),
                float(item["end_time"]) if item.get("end_time") is not None else None,
                str(item.get("text", "")),
            )
            for item in job.get("segments") or []
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise RemoteError(f"遠端服務回傳的段落格式不符：{exc!r}") from exc
    segments = chunk_segments(sorted(chunks, key=lambda chunk: chunk[0]), audio_seconds)
    return segments, "\n".join(s.text for s in segments)
