from __future__ import annotations

from dataclasses import dataclass

from .jobs import FINISHED_STATUSES as FINISHED_JOBS
from .jobs import JobStats
from .renders import FINISHED_STATUSES as FINISHED_RENDERS
from .renders import RenderStats

MEDIA_TYPE = "text/plain; version=0.0.4"


@dataclass(frozen=True)
class Family:
    name: str
    kind: str
    help: str
    samples: list[tuple[dict[str, str], float]]


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    return "{" + ",".join(f'{name}="{_escape(value)}"' for name, value in labels.items()) + "}"


def _number(value: float) -> str:
    value = float(value)
    return str(int(value)) if value.is_integer() else repr(value)


def exposition(families: list[Family]) -> str:
    lines = []
    for family in families:
        if not family.samples:
            continue
        lines.append(f"# HELP {family.name} {family.help}")
        lines.append(f"# TYPE {family.name} {family.kind}")
        lines.extend(f"{family.name}{_labels(labels)} {_number(value)}" for labels, value in family.samples)
    return "\n".join(lines) + "\n"


def service_families(
    version: str, models: list[dict], inference_memory: int | None, jobs: JobStats, renders: RenderStats
) -> list[Family]:
    ids = [m["id"] for m in models]
    return [
        Family("listenmiao_info", "gauge", "Version of the running service.", [({"version": version}, 1)]),
        Family(
            "listenmiao_jobs",
            "gauge",
            "Transcription jobs waiting in the queue or being processed.",
            [({"status": "queued"}, jobs.queued), ({"status": "running"}, jobs.running)],
        ),
        Family(
            "listenmiao_job_queue_limit",
            "gauge",
            "Most transcription jobs that can wait in the queue.",
            [({}, jobs.queue_limit)],
        ),
        Family(
            "listenmiao_jobs_finished_total",
            "counter",
            "Transcription jobs finished since the service started, by final status.",
            [({"model": m, "status": s.value}, jobs.finished.get((m, s.value), 0)) for m in ids for s in FINISHED_JOBS],
        ),
        Family(
            "listenmiao_audio_seconds_total",
            "counter",
            "Seconds of audio in succeeded transcription jobs.",
            [({"model": m}, jobs.audio_seconds.get(m, 0)) for m in ids],
        ),
        Family(
            "listenmiao_processing_seconds_total",
            "counter",
            "Seconds the model spent recognising speech in succeeded transcription jobs.",
            [({"model": m}, jobs.processing_seconds.get(m, 0)) for m in ids],
        ),
        Family(
            "listenmiao_model_state",
            "gauge",
            "Current state of each model, as the state label of a series that is always 1.",
            [({"model": m["id"], "state": m["state"]}, 1) for m in models],
        ),
        Family(
            "listenmiao_inference_running",
            "gauge",
            "1 while the inference process is running, 0 before it starts or after it exits when idle.",
            [({}, 0 if inference_memory is None else 1)],
        ),
        Family(
            "listenmiao_inference_memory_bytes",
            "gauge",
            "Resident memory of the inference process, absent while it is not running.",
            [] if inference_memory is None else [({}, inference_memory)],
        ),
        Family(
            "listenmiao_renders",
            "gauge",
            "Subtitle burning jobs waiting in the queue or being processed.",
            [({"status": "queued"}, renders.queued), ({"status": "running"}, renders.running)],
        ),
        Family(
            "listenmiao_renders_finished_total",
            "counter",
            "Subtitle burning jobs finished since the service started, by final status.",
            [({"status": s}, renders.finished.get(s, 0)) for s in FINISHED_RENDERS],
        ),
    ]
