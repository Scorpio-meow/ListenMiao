from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
from collections.abc import Callable
from pathlib import Path

from .files import write_atomic

log = logging.getLogger(__name__)

LIFETIME_SECONDS = 30 * 24 * 60 * 60
MAX_SESSIONS = 1000
_ID_BYTES = 32
_SALT_BYTES = 16
_KEY_BYTES = 32
_KEY_CHECK = "listenmiao-session-key"
_SCRYPT_COST = 2**17
_SCRYPT_MEMORY_BYTES = 2**28
_SCRYPT_BLOCK_SIZE = 8
_SCRYPT_PARALLELISM = 1


class SessionStore:
    def __init__(self, path: Path, token: str, clock: Callable[[], float]) -> None:
        self._path = path
        self._clock = clock
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._salt, key_check, expiry = self._load()
        self._key = hashlib.scrypt(
            token.encode(),
            salt=self._salt,
            n=_SCRYPT_COST,
            r=_SCRYPT_BLOCK_SIZE,
            p=_SCRYPT_PARALLELISM,
            maxmem=_SCRYPT_MEMORY_BYTES,
            dklen=_KEY_BYTES,
        )
        self._key_check = self._digest(_KEY_CHECK)
        self._expiry = expiry if key_check in (None, self._key_check) else {}

    def _digest(self, session_id: str) -> str:
        return hmac.new(self._key, session_id.encode("utf-8", "replace"), hashlib.sha256).hexdigest()

    def _load(self) -> tuple[bytes, str | None, dict[str, float]]:
        if not self._path.exists():
            return secrets.token_bytes(_SALT_BYTES), None, {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            sessions = data.get("sessions") if isinstance(data, dict) else None
            salt = bytes.fromhex(data["salt"]) if isinstance(data, dict) and isinstance(data.get("salt"), str) else b""
            if (
                len(salt) != _SALT_BYTES
                or not isinstance(sessions, dict)
                or not all(isinstance(key, str) and isinstance(value, int | float) for key, value in sessions.items())
            ):
                raise ValueError("登入紀錄必須有 salt 與「雜湊：到期時間」的 sessions")
        except (OSError, ValueError):
            log.exception("無法讀取登入紀錄 %s，這次所有瀏覽器都要重新登入", self._path.name)
            return secrets.token_bytes(_SALT_BYTES), None, {}
        now = self._clock()
        return salt, data.get("key_check"), {key: float(value) for key, value in sessions.items() if value > now}

    def _save(self, snapshot: dict[str, float]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(
            self._path,
            json.dumps({"salt": self._salt.hex(), "key_check": self._key_check, "sessions": snapshot}),
        )

    def create(self) -> str:
        session_id = secrets.token_urlsafe(_ID_BYTES)
        with self._write_lock:
            now = self._clock()
            with self._lock:
                live = {key: expires for key, expires in self._expiry.items() if expires > now}
                evicted = sorted(live, key=live.__getitem__)[: max(0, len(live) - MAX_SESSIONS + 1)]
                for key in evicted:
                    del live[key]
                live[self._digest(session_id)] = now + LIFETIME_SECONDS
                self._expiry = live
                snapshot = dict(live)
            self._save(snapshot)
        if evicted:
            log.info("登入中的瀏覽器超過 %d 個，最早到期的 %d 個要重新登入", MAX_SESSIONS, len(evicted))
        return session_id

    def valid(self, session_id: str) -> bool:
        if not session_id:
            return False
        key = self._digest(session_id)
        with self._lock:
            expires = self._expiry.get(key)
        return expires is not None and expires > self._clock()

    def count(self) -> int:
        now = self._clock()
        with self._lock:
            return sum(1 for expires in self._expiry.values() if expires > now)

    def _discard(self, unwanted: Callable[[str], bool]) -> int:
        with self._write_lock:
            with self._lock:
                kept = {key: expires for key, expires in self._expiry.items() if not unwanted(key)}
                removed = len(self._expiry) - len(kept)
            if removed:
                self._save(kept)
                with self._lock:
                    self._expiry = kept
        return removed

    def remove(self, session_id: str) -> bool:
        return bool(session_id) and self._discard(self._digest(session_id).__eq__) > 0

    def keep_only(self, session_ids: list[str]) -> int:
        kept = {self._digest(session_id) for session_id in session_ids if session_id}
        return self._discard(lambda key: key not in kept)
