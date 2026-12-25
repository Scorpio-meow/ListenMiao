from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .files import write_atomic
from .identity import ADMIN_ID, SALT_BYTES, derive_key

log = logging.getLogger(__name__)

LIFETIME_SECONDS = 30 * 24 * 60 * 60
MAX_SESSIONS = 1000
_ID_BYTES = 32
_KEY_CHECK = "listenmiao-session-key"
_SERVICE_SECRET = "listenmiao-service"


@dataclass(frozen=True)
class Session:
    user: str
    expires: float


def _parse(saved: object) -> Session:
    if isinstance(saved, int | float) and not isinstance(saved, bool):
        return Session(ADMIN_ID, float(saved))
    if (
        not isinstance(saved, dict)
        or not isinstance(saved.get("user"), str)
        or not isinstance(saved.get("expires"), int | float)
    ):
        raise ValueError("每筆登入必須有 user 與 expires")
    return Session(saved["user"], float(saved["expires"]))


def _make_room(live: dict[str, Session]) -> int:
    evicted = 0
    while len(live) >= MAX_SESSIONS:
        busiest, _ = Counter(session.user for session in live.values()).most_common(1)[0]
        oldest = min((key for key, session in live.items() if session.user == busiest), key=lambda k: live[k].expires)
        del live[oldest]
        evicted += 1
    return evicted


class SessionStore:
    def __init__(self, path: Path, token: str, clock: Callable[[], float]) -> None:
        self._path = path
        self._clock = clock
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._outdated = False
        self._salt, key_check, sessions = self._load()
        self._key = derive_key(token.encode(), self._salt)
        self._key_check = self._digest(_KEY_CHECK)
        self._sessions = sessions if key_check in (None, self._key_check) else {}

    @property
    def service_secret(self) -> str:
        return self._digest(_SERVICE_SECRET)

    def _digest(self, session_id: str) -> str:
        return hmac.new(self._key, session_id.encode("utf-8", "replace"), hashlib.sha256).hexdigest()

    def _load(self) -> tuple[bytes, str | None, dict[str, Session]]:
        if not self._path.exists():
            return secrets.token_bytes(SALT_BYTES), None, {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            saved = data.get("sessions") if isinstance(data, dict) else None
            salt = bytes.fromhex(data["salt"]) if isinstance(data, dict) and isinstance(data.get("salt"), str) else b""
            if len(salt) != SALT_BYTES or not isinstance(saved, dict):
                raise ValueError("登入紀錄必須有 salt 與 sessions")
            sessions = {key: _parse(value) for key, value in saved.items()}
        except (OSError, ValueError):
            log.exception("無法讀取登入紀錄 %s，這次所有瀏覽器都要重新登入", self._path.name)
            return secrets.token_bytes(SALT_BYTES), None, {}
        now = self._clock()
        return salt, data.get("key_check"), {key: session for key, session in sessions.items() if session.expires > now}

    def _save(self, sessions: dict[str, Session], revoking: bool) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        saved = {key: asdict(session) for key, session in sessions.items()}
        content = json.dumps({"salt": self._salt.hex(), "key_check": self._key_check, "sessions": saved})
        self._outdated = self._outdated or revoking
        try:
            write_atomic(self._path, content)
        except OSError as exc:
            if self._outdated:
                self._path.unlink(missing_ok=True)
            log.error("登入紀錄存不進 %s，下次啟動時可能要重新登入：%s", self._path.name, exc)
        self._outdated = False

    def create(self, user_id: str) -> str:
        session_id = secrets.token_urlsafe(_ID_BYTES)
        with self._write_lock:
            now = self._clock()
            with self._lock:
                live = {key: session for key, session in self._sessions.items() if session.expires > now}
                evicted = _make_room(live)
                live[self._digest(session_id)] = Session(user_id, now + LIFETIME_SECONDS)
                self._sessions = live
                snapshot = dict(live)
            self._save(snapshot, revoking=False)
        if evicted:
            log.info("登入中的瀏覽器超過 %d 個，登入最多的使用者最早到期的 %d 個要重新登入", MAX_SESSIONS, evicted)
        return session_id

    def user(self, session_id: str) -> str | None:
        if not session_id:
            return None
        key = self._digest(session_id)
        with self._lock:
            session = self._sessions.get(key)
        return session.user if session is not None and session.expires > self._clock() else None

    def count(self, user_id: str) -> int:
        now = self._clock()
        with self._lock:
            return sum(1 for session in self._sessions.values() if session.user == user_id and session.expires > now)

    def _discard(self, unwanted: Callable[[str, Session], bool]) -> int:
        with self._write_lock:
            with self._lock:
                kept = {key: session for key, session in self._sessions.items() if not unwanted(key, session)}
                removed = len(self._sessions) - len(kept)
                self._sessions = kept
            if removed or self._outdated:
                self._save(kept, revoking=True)
        return removed

    def remove(self, *session_ids: str) -> bool:
        ended = {self._digest(session_id) for session_id in session_ids if session_id}
        return bool(ended) and self._discard(lambda key, _: key in ended) > 0

    def keep_only(self, user_id: str, session_ids: list[str]) -> int:
        kept = {self._digest(session_id) for session_id in session_ids if session_id}
        return self._discard(lambda key, session: session.user == user_id and key not in kept)
