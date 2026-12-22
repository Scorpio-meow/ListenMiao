import pytest

from app import sessions


@pytest.fixture(autouse=True)
def cheap_session_key(monkeypatch):
    monkeypatch.setattr(sessions, "_SCRYPT_COST", 2)
