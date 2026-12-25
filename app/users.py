from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .config import ConfigError, weak_token
from .files import write_atomic
from .identity import ADMIN, ADMIN_ID, ADMIN_NAME, SALT_BYTES, Principal, derive_key
from .logsetup import audit_for
from .transcript import plain_line

MAX_USERS = 200
MAX_USER_NAME_LENGTH = 32
_MAX_TYPED_NAME_LENGTH = 1000
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
_MIN_CHECKED_NAME_LENGTH = 3
_ID_BYTES = 8
_TOKEN_BYTES = 32
_PASSWORD_CHECKS = 2
_PASSWORD_WAITERS = 4
_PASSWORD_WAIT_SECONDS = 10
_RESERVED_NAMES = frozenset({ADMIN_ID, ADMIN_NAME})
_REMOVED_USER = "已刪除的使用者"
_BUSY = "同時登入的人太多，請稍後再試"


class UserError(ValueError):
    pass


class UserNotFound(LookupError):
    pass


class PasswordChecksBusy(RuntimeError):
    pass


class CredentialsChanged(RuntimeError):
    pass


@dataclass(frozen=True)
class Password:
    salt: str
    key: str


@dataclass(frozen=True)
class User:
    id: str
    name: str
    created_at: float
    token_hash: str
    agent_token_hash: str | None
    password: Password | None


def token_hash(token: bytes) -> str:
    return hashlib.sha256(token).hexdigest()


def _new_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    return token, token_hash(token.encode())


def _password_bytes(password: str) -> bytes:
    return unicodedata.normalize("NFKC", password).encode("utf-8", "replace")


def _clean_name(raw: str) -> str:
    return plain_line(unicodedata.normalize("NFKC", raw))


def name_key(name: str) -> str:
    return _clean_name(name).casefold()


def check_password(password: str, name: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"密碼至少要 {MIN_PASSWORD_LENGTH} 個字元")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise UserError(f"密碼最多 {MAX_PASSWORD_LENGTH} 個字元")
    account = name_key(name)
    if len(account) >= _MIN_CHECKED_NAME_LENGTH and account in unicodedata.normalize("NFKC", password).casefold():
        raise UserError("密碼不能包含自己的帳號")
    reason = weak_token(password)
    if reason is not None:
        raise UserError(f"這個密碼{reason}，很容易被猜到，請換一個")


def _parse(record: dict) -> User:
    password = record["password"]
    user = User(
        id=record["id"],
        name=record["name"],
        created_at=float(record["created_at"]),
        token_hash=record["token_hash"],
        agent_token_hash=record["agent_token_hash"],
        password=Password(salt=password["salt"], key=password["key"]) if password is not None else None,
    )
    texts = [user.id, user.name, user.token_hash]
    if user.agent_token_hash is not None:
        texts.append(user.agent_token_hash)
    if not all(isinstance(text, str) and text for text in texts) or not user.id.isalnum() or user.id == ADMIN_ID:
        raise ValueError("使用者的 id、name 與權杖雜湊必須是文字")
    if user.password is not None and len(bytes.fromhex(user.password.salt)) != SALT_BYTES:
        raise ValueError("密碼的 salt 長度不對")
    return user


class UserStore:
    def __init__(self, path: Path, clock: Callable[[], float]) -> None:
        self._path = path
        self._clock = clock
        self._lock = threading.Lock()
        self._checks = threading.BoundedSemaphore(_PASSWORD_CHECKS)
        self._admitted = threading.BoundedSemaphore(_PASSWORD_CHECKS + _PASSWORD_WAITERS)
        self._nobody = Password(salt=secrets.token_hex(SALT_BYTES), key="")
        self._set(self._load())

    def _load(self) -> dict[str, User]:
        if not self._path.exists():
            return {}
        try:
            users = [_parse(record) for record in json.loads(self._path.read_text(encoding="utf-8"))["users"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ConfigError(
                f"無法讀取使用者清單 {self._path.name}：{type(exc).__name__}: {exc}；"
                "請還原這個檔案，或確定不要這些使用者後把它移走再啟動"
            ) from exc
        found = {user.id: user for user in users}
        if len(found) != len(users) or len({name_key(user.name) for user in users}) != len(users):
            raise ConfigError(f"使用者清單 {self._path.name} 有重複的使用者，請修正後再啟動")
        return found

    def _set(self, users: dict[str, User]) -> None:
        tokens = {user.token_hash: Principal(user.id, user.name, agent=False) for user in users.values()}
        tokens.update(
            {
                user.agent_token_hash: Principal(user.id, user.name, agent=True)
                for user in users.values()
                if user.agent_token_hash is not None
            }
        )
        self._users, self._tokens = users, tokens

    def _save(self, users: dict[str, User]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        records = [asdict(user) for user in users.values()]
        write_atomic(self._path, json.dumps({"users": records}, ensure_ascii=False, indent=2))
        self._set(users)

    def _apply(self, user_id: str, **changes) -> User:
        user = self._users.get(user_id)
        if user is None:
            raise UserNotFound("找不到這位使用者")
        changed = replace(user, **changes)
        self._save({**self._users, user_id: changed})
        return changed

    def _change(self, user_id: str, **changes) -> User:
        with self._lock:
            return self._apply(user_id, **changes)

    def _change_confirmed(self, confirmed: User, before_saving: Callable[[], None] | None = None, **changes) -> User:
        with self._lock:
            user = self._users.get(confirmed.id)
            if user is not None and (user.token_hash, user.password) != (confirmed.token_hash, confirmed.password):
                raise CredentialsChanged("這個帳號的密碼或權杖剛才改掉了，請用目前的密碼或權杖再試一次")
            if user is not None and before_saving is not None:
                before_saving()
            return self._apply(confirmed.id, **changes)

    def all(self) -> list[User]:
        with self._lock:
            return sorted(self._users.values(), key=lambda user: user.created_at)

    def get(self, user_id: str) -> User | None:
        with self._lock:
            return self._users.get(user_id)

    def name_of(self, user_id: str) -> str:
        if user_id == ADMIN_ID:
            return ADMIN_NAME
        user = self.get(user_id)
        return user.name if user is not None else _REMOVED_USER

    def principal(self, user_id: str) -> Principal | None:
        if user_id == ADMIN_ID:
            return ADMIN
        user = self.get(user_id)
        return Principal(user.id, user.name, agent=False) if user is not None else None

    def by_token(self, token: bytes) -> Principal | None:
        with self._lock:
            return self._tokens.get(token_hash(token))

    def token_hashes(self) -> list[str]:
        with self._lock:
            return list(self._tokens)

    def known(self, account: str) -> bool:
        return any(name_key(user.name) == account for user in self.all())

    def add(self, raw_name: str) -> tuple[User, str]:
        if len(raw_name) > _MAX_TYPED_NAME_LENGTH:
            raise UserError(f"帳號最多 {MAX_USER_NAME_LENGTH} 個字")
        name = _clean_name(raw_name)
        if not name:
            raise UserError("帳號不可空白")
        if len(name) > MAX_USER_NAME_LENGTH:
            raise UserError(f"帳號最多 {MAX_USER_NAME_LENGTH} 個字")
        token, hashed = _new_token()
        user = User(
            id=secrets.token_hex(_ID_BYTES),
            name=name,
            created_at=self._clock(),
            token_hash=hashed,
            agent_token_hash=None,
            password=None,
        )
        with self._lock:
            if name_key(name) in {*_RESERVED_NAMES, *(name_key(other.name) for other in self._users.values())}:
                raise UserError("已經有人用這個帳號，請換一個")
            if len(self._users) >= MAX_USERS:
                raise UserError(f"最多 {MAX_USERS} 位使用者")
            self._save({**self._users, user.id: user})
        audit_for(user.id, "新增使用者 %s", user.id)
        return user, token

    def reset(self, user_id: str) -> tuple[User, str]:
        token, hashed = _new_token()
        user = self._change(user_id, token_hash=hashed, agent_token_hash=None, password=None)
        audit_for(user_id, "重設使用者 %s：原本的權杖、代理專用權杖與密碼都失效", user_id)
        return user, token

    def renew_token(self, confirmed: User, keep_password: bool, before_saving: Callable[[], None] | None = None) -> str:
        token, hashed = _new_token()
        password = confirmed.password if keep_password else None
        self._change_confirmed(confirmed, before_saving, token_hash=hashed, agent_token_hash=None, password=password)
        audit_for(
            confirmed.id,
            "使用者 %s 換了新的權杖，代理專用權杖%s失效",
            confirmed.id,
            "" if keep_password else "與原本的密碼",
        )
        return token

    def renew_agent_token(self, confirmed: User) -> str:
        token, hashed = _new_token()
        self._change_confirmed(confirmed, agent_token_hash=hashed)
        audit_for(confirmed.id, "使用者 %s 產生了新的代理專用權杖", confirmed.id)
        return token

    def revoke_agent_token(self, user_id: str) -> None:
        self._change(user_id, agent_token_hash=None)
        audit_for(user_id, "使用者 %s 停用了代理專用權杖", user_id)

    def set_password(
        self,
        confirmed: User,
        password: str,
        keep_token: bool,
        before_saving: Callable[[], None] | None = None,
    ) -> str | None:
        check_password(password, confirmed.name)
        salt = secrets.token_bytes(SALT_BYTES)
        changes = {"password": Password(salt=salt.hex(), key=self._derive(password, salt).hex())}
        token = None
        if confirmed.password is not None:
            changes["agent_token_hash"] = None
            if not keep_token:
                token, changes["token_hash"] = _new_token()
        self._change_confirmed(confirmed, before_saving, **changes)
        audit_for(
            confirmed.id, "使用者 %s 設定了新密碼%s", confirmed.id, "，原本的權杖失效" if token is not None else ""
        )
        return token

    def delete(self, user_id: str) -> None:
        with self._lock:
            if user_id not in self._users:
                raise UserNotFound("找不到這位使用者")
            self._save({key: user for key, user in self._users.items() if key != user_id})
        audit_for(user_id, "刪除使用者 %s", user_id)

    def _derive(self, password: str, salt: bytes) -> bytes:
        if not self._admitted.acquire(blocking=False):
            raise PasswordChecksBusy(_BUSY)
        try:
            if not self._checks.acquire(timeout=_PASSWORD_WAIT_SECONDS):
                raise PasswordChecksBusy(_BUSY)
            try:
                return derive_key(_password_bytes(password), salt)
            finally:
                self._checks.release()
        finally:
            self._admitted.release()

    def _matches(self, stored: Password | None, password: str) -> bool:
        if len(password) > MAX_PASSWORD_LENGTH:
            return False
        checked = stored if stored is not None else self._nobody
        key = self._derive(password, bytes.fromhex(checked.salt)).hex()
        return hmac.compare_digest(key, checked.key)

    def by_password(self, name: str, password: str) -> User | None:
        wanted = name_key(name)
        user = next((user for user in self.all() if name_key(user.name) == wanted), None)
        return user if self._matches(user.password if user is not None else None, password) else None

    def has_token(self, user: User, secret: str) -> bool:
        return hmac.compare_digest(token_hash(secret.strip().encode("utf-8", "replace")), user.token_hash)

    def has_password(self, user: User, secret: str) -> bool:
        return self._matches(user.password, secret)
