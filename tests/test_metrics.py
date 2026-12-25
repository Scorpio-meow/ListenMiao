from fastapi.testclient import TestClient

from app.catalog import load_catalog
from app.inference import InferenceError
from app.jobs import JobStats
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

    assert queue.stats().audio_seconds == {}
    assert queue.stats().processing_seconds == {}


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
        finished={("m/a", "succeeded"): 3, ("m/a", "failed"): 1},
        audio_seconds={"m/a": 90.5},
        processing_seconds={"m/a": 12.25},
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


def test_exposition_escapes_labels_and_skips_families_without_samples():
    text = exposition(
        [
            Family("a_total", "counter", "Help.", [({"name": 'x"y\\z\nw'}, 2.0), ({}, 0.5)]),
            Family("b", "gauge", "Unused.", []),
        ]
    )

    assert text == '# HELP a_total Help.\n# TYPE a_total counter\na_total{name="x\\"y\\\\z\\nw"} 2\na_total 0.5\n'
