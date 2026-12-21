from pathlib import Path

from app import engine as engine_module
from app.catalog import Catalog, LocalBackend, ModelSpec, RemoteBackend
from app.engine import ModelManager, ModelState
from app.hardware import EngineConfig


class _FakeEngine:
    def __init__(self) -> None:
        self.loaded: list[str] = []
        self.unloaded: list[str] = []

    def prepare(self, spec, on_state):
        return Path(spec.slug)

    def load(self, spec, path):
        self.loaded.append(spec.id)
        return spec.id

    def unload(self, handle):
        self.unloaded.append(handle)


def _local(model_id: str) -> ModelSpec:
    return ModelSpec(
        id=model_id,
        name=model_id,
        tagline="",
        description="",
        local=LocalBackend(revision="r", language="zh", task="transcribe", sentence_segments=None),
        remote=None,
    )


def _remote(model_id: str) -> ModelSpec:
    backend = RemoteBackend(
        url="http://remote.test",
        api_key_env="REMOTE_KEY",
        fields={},
        poll_seconds=1.0,
        timeout_seconds=1.0,
        job_timeout_seconds=1.0,
    )
    return ModelSpec(id=model_id, name=model_id, tagline="", description="", local=None, remote=backend)


def _manager(monkeypatch, default: str, *specs: ModelSpec) -> tuple[ModelManager, _FakeEngine]:
    fake = _FakeEngine()
    monkeypatch.setattr(engine_module, "_local_engine", lambda settings, config: fake)
    monkeypatch.setattr(engine_module.backend_remote, "check_health", lambda remote: None)
    catalog = Catalog(default_model=default, models=specs, speakers=None, punctuation=None)
    config = EngineConfig("openvino", "GPU", "int8", None, None, 2)
    manager = ModelManager(catalog, None, config, lambda snapshot: None, None, {})
    return manager, fake


def _states(manager: ModelManager) -> dict[str, str]:
    return {m["id"]: m["state"] for m in manager.snapshot()}


def test_only_the_default_model_is_loaded_at_startup_even_when_more_fit(monkeypatch):
    manager, fake = _manager(monkeypatch, "org/b", _local("org/a"), _local("org/b"))
    manager._prepare_all(True)
    assert fake.loaded == ["org/b"]
    assert _states(manager) == {"org/a": ModelState.PREPARED, "org/b": ModelState.READY}


def test_another_model_loads_on_first_use_and_the_default_stays_loaded(monkeypatch):
    manager, fake = _manager(monkeypatch, "org/b", _local("org/a"), _local("org/b"))
    manager._prepare_all(True)
    with manager.use("org/a"):
        pass
    assert fake.loaded == ["org/b", "org/a"]
    assert fake.unloaded == []
    assert _states(manager) == {"org/a": ModelState.READY, "org/b": ModelState.READY}


def test_no_local_model_is_loaded_at_startup_when_the_default_is_remote(monkeypatch):
    manager, fake = _manager(monkeypatch, "org/remote", _local("org/local"), _remote("org/remote"))
    manager._prepare_all(True)
    assert fake.loaded == []
    assert _states(manager) == {"org/local": ModelState.PREPARED, "org/remote": ModelState.READY}


def test_a_woken_process_loads_only_the_model_the_job_asks_for(monkeypatch):
    manager, fake = _manager(monkeypatch, "org/b", _local("org/a"), _local("org/b"))
    manager._prepare_all(False)
    assert fake.loaded == []
    with manager.use("org/a"):
        pass
    assert fake.loaded == ["org/a"]
    assert _states(manager) == {"org/a": ModelState.READY, "org/b": ModelState.PREPARED}


def test_failures_to_prepare_or_load_show_no_paths_or_tool_output(monkeypatch):
    import pytest

    from app.engine import ModelUnavailable

    class _BrokenEngine(_FakeEngine):
        def prepare(self, spec, on_state):
            if spec.id == "org/a":
                raise RuntimeError("/srv/secret/models/a: optimum-cli exited 1")
            return Path(spec.slug)

        def load(self, spec, path):
            raise RuntimeError("/srv/secret/models/b/openvino_model.xml: GPU out of memory")

    manager, _ = _manager(monkeypatch, "org/b", _local("org/a"), _local("org/b"))
    monkeypatch.setattr(manager, "_engine", _BrokenEngine())
    manager._prepare_all(False)
    with pytest.raises(ModelUnavailable) as raised:
        with manager.use("org/b"):
            pass
    errors = [m["error"] for m in manager.snapshot()] + [str(raised.value)]
    assert all(error and "secret" not in error and "原因記在服務日誌" in error for error in errors)
