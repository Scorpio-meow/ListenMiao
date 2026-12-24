from pathlib import Path

import pytest

from app import identity


@pytest.fixture(autouse=True)
def cheap_session_key(monkeypatch):
    monkeypatch.setattr(identity, "_SCRYPT_COST", 2)


@pytest.fixture
def watch_paths(monkeypatch, tmp_path_factory):
    left_by_other_tests = tmp_path_factory.getbasetemp()
    touched = []

    def watch(*names, result=None):
        for name in names:
            real = getattr(Path, name)

            def watched(self, *args, real=real, **options):
                if self.is_relative_to(left_by_other_tests):
                    return real(self, *args, **options)
                touched.append(self)
                return result

            monkeypatch.setattr(Path, name, watched)
        return touched

    return watch
