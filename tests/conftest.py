import pytest

from app import identity


@pytest.fixture(autouse=True)
def cheap_session_key(monkeypatch):
    monkeypatch.setattr(identity, "_SCRYPT_COST", 2)
