from fastapi.testclient import TestClient

from app import jobs as jobs_module
from app.catalog import load_catalog
from app.inference import InferenceError
from app.jobs import JOB_STAGES, JobStats, RunningJob
from app.logsetup import project
from app.metrics import Family, exposition, service_families
from app.renders import RenderQueue, RenderStats
from tests.test_access_token import ROOT, TOKEN, _app
from tests.test_jobs import FakeInference, _queue, _submit, _wait


class _FailingInference(FakeInference):
    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled):
        raise InferenceError("模型壞了")


def test_metrics_need_no_token_and_list_every_model(tmp_path):
    response = TestClient(_app(tmp_path, TOKEN)).get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    lines = response.text.splitlines()
    assert f'listenmiao_info{{version="{project()["version"]}"}} 1' in lines
    assert 'listenmiao_jobs{status="queued"} 0' in lines
    assert "listenmiao_inference_running 0" in lines
    assert not any(line.startswith("listenmiao_inference_memory_bytes") for line in lines)
    for spec in load_catalog(ROOT / "models.json").models:
        assert f'listenmiao_model_state{{model="{spec.id}",state="waiting"}} 1' in lines
        assert f'listenmiao_jobs_finished_total{{model="{spec.id}",status="failed"}} 0' in lines
        assert f'listenmiao_audio_seconds_total{{model="{spec.id}"}} 0' in lines
    assert 'listenmiao_renders_finished_total{status="succeeded"} 0' in lines
    assert "listenmiao_jobs_started_total 0" in lines
    assert "listenmiao_job_wait_seconds_total 0" in lines
    for stage in JOB_STAGES:
        assert f'listenmiao_job_stages_total{{stage="{stage}"}} 0' in lines
        assert f'listenmiao_job_stage_seconds_total{{stage="{stage}"}} 0' in lines
    assert not any(line.startswith("listenmiao_running_job_") for line in lines)


class _Clock:
    def __init__(self, monkeypatch) -> None:
        self.now = 1000.0
        monkeypatch.setattr(jobs_module.time, "time", lambda: self.now)


class _StagedInference(FakeInference):
    def __init__(self, clock: _Clock) -> None:
        super().__init__(finish=False)
        self._clock = clock

    def transcribe(self, job_id, model_id, audio_path, hotwords, on_stage, on_progress, cancelled):
        self._clock.now += 3
        on_stage("loading")
        self._clock.now += 7
        on_stage("transcribing")
        on_progress(0.25)
        self._clock.now += 20
        return super().transcribe(job_id, model_id, audio_path, hotwords, lambda _stage: None, on_progress, cancelled)


def test_running_job_reports_its_stage_progress_and_time(tmp_path, monkeypatch):
    clock = _Clock(monkeypatch)
    inference = _StagedInference(clock)
    queue = _queue(tmp_path, inference)
    _submit(queue, tmp_path)
    _wait(lambda: clock.now == 1030)

    assert queue.stats().current == RunningJob("transcribing", 30.0, 20.0, 1.0, 0.25, None)

    inference.release.set()
    _wait(lambda: queue.stats().finished)
    assert queue.stats().current is None


def test_finished_job_adds_its_wait_total_and_stage_seconds(tmp_path, monkeypatch):
    clock = _Clock(monkeypatch)
    first = _StagedInference(clock)
    queue = _queue(tmp_path, first)
    _submit(queue, tmp_path)
    _wait(lambda: clock.now == 1030)
    waiting = _submit(queue, tmp_path)
    waiting.created_at = clock.now
    clock.now += 5
    first.release.set()
    _wait(lambda: queue.stats().finished.get(("org/model", "succeeded")) == 2)

    stats = queue.stats()
    assert (stats.started, stats.wait_seconds) == (2, 5.0)
    assert stats.stage_counts == {"starting": 2, "loading": 2, "transcribing": 2}
    assert stats.stage_seconds == {"starting": 6.0, "loading": 14.0, "transcribing": 45.0}
    assert stats.total_seconds == {"org/model": 65.0}


def test_clock_set_back_never_lowers_the_counters(tmp_path, monkeypatch):
    clock = _Clock(monkeypatch)
    inference = _StagedInference(clock)
    queue = _queue(tmp_path, inference)
    _submit(queue, tmp_path)
    _wait(lambda: clock.now == 1030)
    clock.now = 500.0
    assert queue.stats().current.seconds == 0.0
    inference.release.set()
    _wait(lambda: queue.stats().finished)

    stats = queue.stats()
    assert stats.total_seconds == {"org/model": 0.0}
    assert min(stats.stage_seconds.values()) == 0.0


def test_jobs_count_waiting_running_and_finished_work(tmp_path):
    inference = FakeInference(finish=False)
    queue = _queue(tmp_path, inference)
    running = _submit(queue, tmp_path)
    _wait(lambda: queue.stats().running == 1)
    waiting = _submit(queue, tmp_path)

    stats = queue.stats()
    assert (stats.queued, stats.running, stats.queue_limit) == (1, 1, 5)

    queue.cancel(waiting.id)
    inference.release.set()
    _wait(lambda: queue.stats().finished.get(("org/model", "succeeded")) == 1)

    stats = queue.stats()
    assert (stats.queued, stats.running) == (0, 0)
    assert stats.finished == {("org/model", "cancelled"): 1, ("org/model", "succeeded"): 1}
    assert stats.audio_seconds == {"org/model": 1.0}
    assert stats.processing_seconds == {"org/model": 0.5}
    assert running.status.value == "succeeded"


def test_failed_jobs_add_no_audio_or_processing_time(tmp_path):
    queue = _queue(tmp_path, _FailingInference(finish=True))
    _submit(queue, tmp_path)
    _wait(lambda: queue.stats().finished.get(("org/model", "failed")) == 1)

    stats = queue.stats()
    assert stats.audio_seconds == {}
    assert stats.processing_seconds == {}
    assert stats.total_seconds == {}
    assert stats.stage_seconds == {}
    assert stats.started == 1


def test_renders_count_waiting_and_finished_work(tmp_path):
    renders = RenderQueue(tmp_path / "renders", tmp_path, 5, 60, 10.0, 25_000_000)
    render_id, directory = renders.new_directory()
    renders.submit(render_id, directory, "job", "subtitles", "a.mp4", 1.0, "admin")
    assert renders.stats() == RenderStats(queued=1, running=0, finished={})

    renders.cancel(render_id)
    assert renders.stats() == RenderStats(queued=0, running=0, finished={"cancelled": 1})


def test_counts_and_memory_reach_the_exposition():
    jobs = JobStats(
        queued=2,
        running=1,
        queue_limit=20,
        started=5,
        wait_seconds=61.5,
        finished={("m/a", "succeeded"): 3, ("m/a", "failed"): 1},
        audio_seconds={"m/a": 90.5},
        processing_seconds={"m/a": 12.25},
        total_seconds={"m/a": 20.75},
        stage_counts={"loading": 1},
        stage_seconds={"loading": 4.5},
        current=RunningJob("diarizing", 40.0, 8.0, 60.0, None, 0.5),
    )
    renders = RenderStats(queued=0, running=1, finished={"succeeded": 4})
    models = [{"id": "m/a", "state": "ready"}, {"id": "m/b", "state": "prepared"}]

    lines = exposition(service_families("1.2.3", models, 2048, jobs, renders)).splitlines()

    assert 'listenmiao_jobs{status="queued"} 2' in lines
    assert "listenmiao_job_queue_limit 20" in lines
    assert 'listenmiao_jobs_finished_total{model="m/a",status="succeeded"} 3' in lines
    assert 'listenmiao_jobs_finished_total{model="m/b",status="succeeded"} 0' in lines
    assert 'listenmiao_audio_seconds_total{model="m/a"} 90.5' in lines
    assert 'listenmiao_processing_seconds_total{model="m/a"} 12.25' in lines
    assert 'listenmiao_model_state{model="m/a",state="ready"} 1' in lines
    assert 'listenmiao_model_state{model="m/b",state="prepared"} 1' in lines
    assert "listenmiao_inference_running 1" in lines
    assert "listenmiao_inference_memory_bytes 2048" in lines
    assert 'listenmiao_renders{status="running"} 1' in lines
    assert 'listenmiao_renders_finished_total{status="succeeded"} 4' in lines
    assert 'listenmiao_renders_finished_total{status="failed"} 0' in lines
    assert "listenmiao_jobs_started_total 5" in lines
    assert "listenmiao_job_wait_seconds_total 61.5" in lines
    assert 'listenmiao_job_seconds_total{model="m/a"} 20.75' in lines
    assert 'listenmiao_job_seconds_total{model="m/b"} 0' in lines
    assert 'listenmiao_job_stages_total{stage="loading"} 1' in lines
    assert 'listenmiao_job_stage_seconds_total{stage="loading"} 4.5' in lines
    assert 'listenmiao_job_stage_seconds_total{stage="diarizing"} 0' in lines
    assert 'listenmiao_running_job_stage{stage="diarizing"} 1' in lines
    assert "listenmiao_running_job_seconds 40" in lines
    assert "listenmiao_running_job_stage_seconds 8" in lines
    assert "listenmiao_running_job_audio_seconds 60" in lines
    assert [line for line in lines if line.startswith("listenmiao_running_job_progress_ratio{")] == [
        'listenmiao_running_job_progress_ratio{part="speakers"} 0.5'
    ]


def test_exposition_escapes_labels_and_skips_families_without_samples():
    text = exposition(
        [
            Family("a_total", "counter", "Help.", [({"name": 'x"y\\z\nw'}, 2.0), ({}, 0.5)]),
            Family("b", "gauge", "Unused.", []),
        ]
    )

    assert text == '# HELP a_total Help.\n# TYPE a_total counter\na_total{name="x\\"y\\\\z\\nw"} 2\na_total 0.5\n'
