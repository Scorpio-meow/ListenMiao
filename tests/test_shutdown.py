from fastapi.testclient import TestClient

from app import main as main_module
from tests.test_access_token import _app


def test_closing_the_service_stops_both_queues_before_the_inference_process(tmp_path, monkeypatch):
    calls = []

    def recorder(name: str):
        class Recorder:
            def __init__(self, *_args) -> None:
                pass

            def __getattr__(self, method: str):
                return lambda *_args: calls.append(f"{name}.{method}")

        return Recorder

    for name in ("InferenceClient", "JobQueue", "RenderQueue", "SpeakerService", "PunctuationService"):
        monkeypatch.setattr(main_module, name, recorder(name))
    with TestClient(_app(tmp_path, None)):
        calls.clear()
    assert calls == [
        "JobQueue.log_unfinished",
        "RenderQueue.log_unfinished",
        "JobQueue.stop",
        "RenderQueue.stop",
        "InferenceClient.stop",
    ]
