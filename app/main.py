from __future__ import annotations

import asyncio
import hmac
import ipaddress
import logging
import mimetypes
import os
import re
import secrets
import shutil
import threading
import time
from collections import Counter, deque
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit

import anyio.to_thread
from fastapi import BackgroundTasks, Body, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, FailFast, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import update
from .audio import AudioDecodeError, count_frames, decode_to_file, probe_media, waveform
from .catalog import load_catalog
from .config import (
    MIN_COUNTED_FRAME_RATE,
    SWITCH,
    ConfigError,
    Settings,
    host_name,
    is_loopback,
    names_this_computer,
    weak_token,
)
from .exports import FORMATS, ExportBusy, ExportContext, render_in_turn
from .files import remove_partials
from .glossary import MAX_HOTWORDS_LENGTH, MAX_REPLACEMENTS, MAX_TERM_LENGTH, Glossaries, GlossaryError, parse
from .hardware import HardwareProfile, SelectionError, load_profile, select
from .hotwords import HotwordsCounter, HotwordsError
from .identity import ADMIN, ADMIN_AGENT, ADMIN_ID, Principal
from .inference import InferenceClient
from .jobs import (
    SPEAKERS_AUTO,
    SPEAKERS_OFF,
    Job,
    JobQueue,
    JobStatus,
    QueueFull,
    RevisionConflict,
    SegmentNotFound,
    SpeakerNotFound,
    TranscriptInvalid,
)
from .logsetup import audit_for, project, remove_tree
from .logsetup import one_line as _one_line
from .metrics import MEDIA_TYPE, exposition, service_families
from .performance import PerformanceLog, memory_now
from .proof import answer, key_id, prove
from .punctuation import PunctuationService
from .renders import DISK_LOW_REFUSAL, SOURCE_NAME, DiskLow, Render, RenderQueue, RenderQueueFull
from .sessions import LIFETIME_SECONDS, SessionStore
from .speakers import SpeakerService, default_speaker_name
from .transcript import Segment, Speaker, plain_line
from .users import (
    MAX_USERS,
    CredentialsChanged,
    PasswordChecksBusy,
    User,
    UserError,
    UserNotFound,
    UserStore,
    name_key,
    token_hash,
)
from .voices import VoiceLibraryFull, VoiceprintMismatch, VoiceUnlike
from .watch import FolderWatcher

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_MULTIPART_OVERHEAD = 64 * 1024
_FORM_LIMITS = {"max_files": 1, "max_fields": 4, "max_part_size": 64 * 1024}
_MAX_NAME_LENGTH = 40
_MAX_TEXT_LENGTH = 500
_MAX_SEGMENTS = 20000
_MAX_TRANSCRIPT_BODY_BYTES = _MAX_SEGMENTS * 1024
_WAVEFORM_BUCKETS = 4000
_DURATION_TOLERANCE_SECONDS = 2.0
_DECODE_PROBLEM_LINES = 10
_CLIENT_ERRORS_PER_MINUTE = 30
_UPLOAD_PATHS = re.compile(r"/api/jobs(/[^/]+/renders)?")
_JOB_UPLOAD_PATH = re.compile(r"/api/jobs")
_RENDER_UPLOAD_PATH = re.compile(r"/api/jobs/([^/]+)/renders")
_SESSION_PATH = re.compile(r"/api/(session|service-proof)")
_TRANSCRIPT_PATH = re.compile(r"/api/jobs/([^/]+)/transcript")
_WHOLE_JOB_PATH = re.compile(r"/api/(voices|jobs/[^/]+(/(?!renders$).+)?)")
_ANY_PATH = re.compile(r".*", re.DOTALL)
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MAX_SESSION_BODY_BYTES = 4096
_JSON_BYTES_PER_CHARACTER = 12
_JSON_ITEM_OVERHEAD_BYTES = 256
_MAX_JSON_BODY_BYTES = (
    MAX_REPLACEMENTS * (2 * MAX_TERM_LENGTH * _JSON_BYTES_PER_CHARACTER + _JSON_ITEM_OVERHEAD_BYTES)
    + MAX_HOTWORDS_LENGTH * _JSON_BYTES_PER_CHARACTER
    + _JSON_ITEM_OVERHEAD_BYTES
)
_UNLOGGED_REJECTIONS = frozenset({"/api/hotwords/count"})
_UNLOGGED_DETAIL_PREFIX = "/api/voices"
_SESSION_COOKIE = "breeze_asr_session"
_SECURE_SESSION_COOKIE = "__Host-breeze_asr_session"
_COOKIE_BLANKS = b" \t"
_LOGIN_FAILURES_PER_MINUTE = 10
_PASSWORD_FAILURES_PER_HOUR = 50
_MAX_LOGIN_SOURCES = 4096
_IPV6_SOURCE_PREFIX = 64
_AGENT_WRITES = tuple(
    (method, re.compile(path))
    for method, path in (
        ("POST", r"/api/jobs"),
        ("POST", r"/api/hotwords/count"),
        ("PATCH", r"/api/jobs/[^/]+/speakers/[^/]+"),
        ("POST", r"/api/jobs/[^/]+/renders"),
    )
)
_AGENT_HIDDEN = frozenset({"/api/update", "/api/users", "/api/account"})
_AGENT_FORBIDDEN = "代理專用權杖不能做這件事，請在網頁操作"
_ADMIN_ONLY = "只有管理員能做這件事"
_OWNER_ONLY = "只有送出這個工作的人能修改它"
_ADMIN_CREDENTIALS = "管理員的權杖設定在服務的 .env（ASR_ACCESS_TOKEN 與 ASR_AGENT_TOKEN），不能在這裡改"
_ACCOUNT_REMOVED = "這個帳號已經刪除"
_LOGIN_ENDED = "登入或權杖已經失效，請重新登入"
_NO_SUCH_USER = "找不到這位使用者"
_ACCOUNT_SWITCHED = "這個瀏覽器已經改用別的帳號登入，請重新登入"
_USER_HEADER = b"x-listenmiao-user"
_TOO_MANY_ATTEMPTS = "嘗試太多次，請一分鐘後再試"
_TOO_MANY_PASSWORDS = "這個帳號的密碼錯太多次，請一小時後再試，或改用權杖"
_STOPPING = "服務正在關閉，請稍後再試"
_NEEDS_LENGTH = "請求要帶 Content-Length，不能分段傳送"
_BODY_IDLE_SECONDS = 60
_BODY_MIN_BYTES_PER_SECOND = 1024
_UPLOAD_MAX_SECONDS = 6 * 60 * 60
_UPLOAD_MIN_BYTES_PER_SECOND = 32 * 1024
_BODY_MAX_SECONDS = 10 * 60
_UPLOADS_PER_USER = 4
_WHOLE_JOBS_PER_USER = 4
_WAITING_PER_USER = 8
_DECODES = 4
_DECODES_PER_USER = 2
_DECODE_WAIT_SECONDS = 900
_DECODES_BUSY = "正在解碼的檔案太多，請稍後再試"
_REQUEST_THREADS = 40
_RESPONSE_CHUNK_BYTES = 256 * 1024
_RESPONSE_STALLED_SECONDS = 60
_BODY_STALLED = f"超過 {_BODY_IDLE_SECONDS} 秒沒有收到資料，已停止接收，請重新送出"
_BODY_TOO_SLOW = "資料傳得太慢（平均每秒不到 1 KB），已停止接收，請換網路後重新送出"
_BODY_TOO_LONG = "資料傳送超過時限，已停止接收，請換網路後重新送出"
_TOO_MANY_WAITING = "這個帳號同時送出的請求太多，請等前面的處理完再試"
_PAGE_KEY = "page:"
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
_UNKNOWN_SOURCE = "未知來源"
_THIS_COMPUTER = "127.0.0.1"
_CREDENTIALS_NOT_SAVED = "存不進磁碟，密碼與權杖都沒有變，但其他瀏覽器已經登出；請先清出磁碟空間再試一次"
_ONE_AUTHORIZATION = "請求只能帶一個 Authorization 標頭"
_CONFIG_PATH = "/api/config"
_PUBLIC_API_PATHS = frozenset({"/api/health", "/api/service-proof", "/api/session", "/metrics"})
_CROSS_SITE = frozenset({b"cross-site", b"same-site"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_UNEXPECTED_ERROR = "服務發生未預期的錯誤，原因記在服務日誌"
_UPDATE_CHECK_SECONDS = 600
_UPDATE_RETRY_SECONDS = 60
_STATIC_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/vnd.microsoft.icon",
    ".webmanifest": "application/manifest+json",
}
_SECURITY_HEADERS = (
    ("permissions-policy", "microphone=(self), camera=(), geolocation=()"),
    ("x-content-type-options", "nosniff"),
    ("referrer-policy", "no-referrer"),
    ("cross-origin-opener-policy", "same-origin"),
    ("cross-origin-resource-policy", "same-origin"),
)
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)


@dataclass(frozen=True)
class BodyLimit:
    methods: frozenset[str]
    paths: re.Pattern[str]
    max_bytes: int
    detail: str
    require_length: bool
    max_seconds: float


def _until_stalled(receive: Receive, max_seconds: float) -> Receive:
    complete = False
    received = 0
    started = time.monotonic()

    async def receive_in_time() -> Message:
        nonlocal complete, received
        if complete:
            return await receive()
        left = max_seconds - (time.monotonic() - started)
        try:
            async with asyncio.timeout(min(_BODY_IDLE_SECONDS, left)):
                message = await receive()
        except TimeoutError:
            detail = _BODY_STALLED if left > _BODY_IDLE_SECONDS else _BODY_TOO_LONG
            raise HTTPException(status_code=408, detail=detail, headers={"Connection": "close"}) from None
        complete = not message.get("more_body", False)
        received += len(message.get("body", b""))
        elapsed = time.monotonic() - started
        if not complete and elapsed > _BODY_IDLE_SECONDS and received < elapsed * _BODY_MIN_BYTES_PER_SECOND:
            raise HTTPException(status_code=408, detail=_BODY_TOO_SLOW, headers={"Connection": "close"})
        return message

    return receive_in_time


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, limits: tuple[BodyLimit, ...]) -> None:
        self.app = app
        self.limits = limits

    def _limit(self, scope: Scope) -> BodyLimit | None:
        for limit in self.limits:
            if scope["method"] in limit.methods and limit.paths.fullmatch(scope["path"]):
                return limit
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = self._limit(scope) if scope["type"] == "http" else None
        if limit is not None:
            headers = dict(scope["headers"])
            length = headers.get(b"content-length")
            if b"transfer-encoding" in headers or (length is None and limit.require_length):
                log.warning(
                    "%s %s 被拒絕（411）：請求用了分段傳送或缺少 Content-Length（%s）",
                    scope["method"],
                    _one_line(scope["path"]),
                    _client_host(scope),
                )
                await JSONResponse({"detail": _NEEDS_LENGTH}, status_code=411)(scope, receive, send)
                return
            if length is not None and (not length.isdigit() or int(length) > limit.max_bytes):
                log.warning(
                    "%s %s 被拒絕（413）：Content-Length %s 超過上限 %d 位元組（%s）",
                    scope["method"],
                    _one_line(scope["path"]),
                    _one_line(length.decode("latin-1")),
                    limit.max_bytes,
                    _client_host(scope),
                )
                await JSONResponse({"detail": limit.detail}, status_code=413)(scope, receive, send)
                return
            pace = int(length) / _UPLOAD_MIN_BYTES_PER_SECOND if length is not None else 0
            receive = _until_stalled(receive, min(limit.max_seconds, max(_BODY_MAX_SECONDS, pace)))
        await self.app(scope, receive, send)


@dataclass(frozen=True)
class UploadSlot:
    path: re.Pattern[str]
    reserve: Callable[[], None]
    release: Callable[[], None]
    busy: str


class UploadSlotsMiddleware:
    def __init__(self, app: ASGIApp, slots: tuple[UploadSlot, ...]) -> None:
        self.app = app
        self.slots = slots

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        slot = None
        if scope["type"] == "http" and scope["method"] == "POST":
            slot = next((s for s in self.slots if s.path.fullmatch(scope["path"])), None)
        if slot is None:
            await self.app(scope, receive, send)
            return
        try:
            slot.reserve()
        except (QueueFull, RenderQueueFull) as exc:
            log.warning(
                "%s %s 被拒絕（503）：%s（%s）", scope["method"], _one_line(scope["path"]), exc, _client_host(scope)
            )
            detail = DISK_LOW_REFUSAL if isinstance(exc, DiskLow) else slot.busy
            await JSONResponse({"detail": detail}, status_code=503)(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            slot.release()


class _TooManyWaiting(Exception):
    pass


class _Turns:
    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._users: dict[str, tuple[asyncio.Semaphore, int]] = {}

    @asynccontextmanager
    async def take(self, user_id: str) -> AsyncIterator[None]:
        turns, users = self._users.get(user_id, (None, 0))
        if users >= self._limit + _WAITING_PER_USER:
            raise _TooManyWaiting
        turns = turns or asyncio.Semaphore(self._limit)
        self._users[user_id] = (turns, users + 1)
        try:
            async with turns:
                yield
        finally:
            _, users = self._users[user_id]
            if users == 1:
                del self._users[user_id]
            else:
                self._users[user_id] = (turns, users - 1)


class _ResponseStalled(Exception):
    pass


def _in_pieces(send: Send) -> Send:
    async def send_in_pieces(message: Message) -> None:
        body = message.get("body", b"") if message["type"] == "http.response.body" else b""
        if len(body) <= _RESPONSE_CHUNK_BYTES:
            await send(message)
            return
        pieces = [body[at : at + _RESPONSE_CHUNK_BYTES] for at in range(0, len(body), _RESPONSE_CHUNK_BYTES)]
        for number, piece in enumerate(pieces, start=1):
            more = number < len(pieces) or message.get("more_body", False)
            try:
                async with asyncio.timeout(_RESPONSE_STALLED_SECONDS):
                    await send({"type": "http.response.body", "body": piece, "more_body": more})
            except TimeoutError:
                raise _ResponseStalled from None

    return send_in_pieces


class TurnsMiddleware:
    def __init__(self, app: ASGIApp, uploads_per_user: int) -> None:
        self.app = app
        self.uploads = _Turns(uploads_per_user)
        self.whole_jobs = _Turns(_WHOLE_JOBS_PER_USER)
        self.transcripts = _Turns(1)

    def _turns(self, scope: Scope) -> _Turns | None:
        if scope["type"] != "http" or "viewer" not in scope:
            return None
        if scope["method"] == "POST" and _UPLOAD_PATHS.fullmatch(scope["path"]):
            return self.uploads
        if scope["method"] == "PUT" and _TRANSCRIPT_PATH.fullmatch(scope["path"]):
            return self.transcripts
        return self.whole_jobs if _WHOLE_JOB_PATH.fullmatch(scope["path"]) else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        turns = self._turns(scope)
        if turns is None:
            await self.app(scope, receive, send)
            return
        try:
            async with turns.take(scope["viewer"].id):
                await self.app(scope, receive, _in_pieces(send))
        except _TooManyWaiting:
            log.warning(
                "%s %s 被拒絕（503）：使用者 %s 同時送出的請求太多（%s）",
                scope["method"],
                _one_line(scope["path"]),
                scope["viewer"].id,
                _client_host(scope),
            )
            await JSONResponse({"detail": _TOO_MANY_WAITING}, status_code=503)(scope, receive, send)
        except _ResponseStalled:
            log.warning(
                "%s %s 的回應超過 %d 秒沒有被收走，已中斷連線（%s）",
                scope["method"],
                _one_line(scope["path"]),
                _RESPONSE_STALLED_SECONDS,
                _client_host(scope),
            )


class JobAccessMiddleware:
    def __init__(self, app: ASGIApp, checks: tuple[tuple[str, re.Pattern[str], Callable], ...]) -> None:
        self.app = app
        self.checks = checks

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and "viewer" in scope:
            for method, path, check in self.checks:
                found = path.fullmatch(scope["path"]) if scope["method"] == method else None
                if found is None:
                    continue
                try:
                    check(found[1], scope["viewer"])
                except HTTPException as exc:
                    _log_rejection(Request(scope), exc.status_code, exc.detail)
                    await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        private = scope["path"].startswith("/api/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {name.lower() for name, _ in headers}
                headers.extend(
                    (name.encode(), value.encode())
                    for name, value in security_headers(private).items()
                    if name.encode() not in present
                )
            await send(message)

        if _CONTROL_CHARACTERS.search(scope["path"]):
            await JSONResponse({"detail": "網址不能有控制字元"}, status_code=400)(scope, receive, send_with_headers)
            return
        headers = dict(scope["headers"])
        site = headers.get(b"sec-fetch-site")
        origin = headers.get(b"origin")
        if scope["method"] not in ("GET", "HEAD") and _from_other_site(site, origin, headers.get(b"host")):
            log.warning(
                "%s %s 被拒絕（403）：來自其他網站的請求（Sec-Fetch-Site %s，Origin %s，%s）",
                scope["method"],
                _one_line(scope["path"]),
                _one_line(site.decode("latin-1")) if site is not None else "無",
                _one_line(origin.decode("latin-1")) if origin is not None else "無",
                _client_host(scope),
            )
            response = JSONResponse({"detail": "拒絕來自其他網站的請求"}, status_code=403)
            await response(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


def security_headers(private: bool) -> dict[str, str]:
    return {
        "content-security-policy": _CSP,
        **dict(_SECURITY_HEADERS),
        "cache-control": "no-store" if private else "no-cache",
    }


def _origin_port(scheme: str, netloc: str) -> tuple[str, int] | None:
    try:
        parts = urlsplit(f"//{netloc}")
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return parts.hostname, port if port is not None else _DEFAULT_PORTS[scheme]


def _from_other_site(site: bytes | None, origin: bytes | None, host: bytes | None) -> bool:
    if site is not None:
        return site in _CROSS_SITE
    if origin is None:
        return False
    try:
        parts = urlsplit(origin.decode("latin-1"))
    except ValueError:
        return True
    if parts.scheme not in _DEFAULT_PORTS or host is None:
        return True
    sender = _origin_port(parts.scheme, parts.netloc)
    target = _origin_port(parts.scheme, host.decode("latin-1"))
    return sender is None or sender != target


class AllowedHostsMiddleware:
    def __init__(self, app: ASGIApp, allowed: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = [value.decode("latin-1") for name, value in scope["headers"] if name == b"host"]
        name = host_name(headers[0]) if len(headers) == 1 else ""
        if name in self.allowed:
            await self.app(scope, receive, send)
            return
        log.warning(
            "%s %s 被拒絕（400）：%s（%s）",
            scope["method"],
            _one_line(scope["path"]),
            f"Host 標頭 {_one_line('、'.join(headers))} 不在 ASR_ALLOWED_HOSTS 裡" if headers else "請求沒有 Host 標頭",
            _client_host(scope),
        )
        detail = (
            f"服務不接受 {_one_line(name)} 這個名稱；要用這個網址連線，請把 {_one_line(name)} 加進服務 .env 的 ASR_ALLOWED_HOSTS 後重新啟動"
            if name
            else "請求的 Host 標頭缺少或格式不正確"
        )
        await JSONResponse({"detail": detail}, status_code=400)(scope, receive, send)


def agent_may(method: str, path: str) -> bool:
    if method in ("GET", "HEAD"):
        return path not in _AGENT_HIDDEN
    return any(m == method and p.fullmatch(path) for m, p in _AGENT_WRITES)


def request_source(scope: Scope) -> str:
    client = scope.get("client")
    host = client[0] if client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return _UNKNOWN_SOURCE
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_loopback:
        return _THIS_COMPUTER
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{address}/{_IPV6_SOURCE_PREFIX}", strict=False))
    return str(address)


def _client_host(scope: Scope) -> str:
    client = scope.get("client")
    return _one_line(client[0]) if client else _UNKNOWN_SOURCE


def _cookies(scope: Scope, name: str) -> set[str]:
    found = set()
    for header, value in scope["headers"]:
        if header == b"cookie":
            for part in value.split(b";"):
                key, _, content = part.strip(_COOKIE_BLANKS).partition(b"=")
                if key == name.encode():
                    found.add(content.decode("latin-1"))
    return found


def _over_https(scope: Scope) -> bool:
    return scope["scheme"] == "https" or dict(scope["headers"]).get(b"origin", b"").startswith(b"https://")


def _every_session_id(scope: Scope) -> list[str]:
    return [found for name in (_SECURE_SESSION_COOKIE, _SESSION_COOKIE) for found in _cookies(scope, name)]


def _session_ids(scope: Scope) -> list[str]:
    names = [_SECURE_SESSION_COOKIE] if _over_https(scope) else [_SECURE_SESSION_COOKIE, _SESSION_COOKIE]
    return [found.pop() for name in names if len(found := _cookies(scope, name)) == 1]


def _next_proof(store: SessionStore) -> dict:
    nonce = secrets.token_urlsafe(32)
    return {"nonce": nonce, "proof": answer(store.service_secret, nonce)}


def _service_identity(store: SessionStore) -> dict:
    return {"key": _PAGE_KEY + key_id(store.service_secret), **_next_proof(store)}


def public_paths(static_dir: Path) -> frozenset[str]:
    files = {f"/{path.name}" for path in static_dir.iterdir() if path.is_file()}
    return frozenset({"/", *_PUBLIC_API_PATHS, *files})


class TokenOwners:
    def __init__(self, access_token: str, agent_token: str | None, users: UserStore) -> None:
        self._access_token = access_token.encode()
        self._agent_token = agent_token.encode() if agent_token is not None else None
        self._users = users
        self._settings_hashes = [token_hash(token) for token in (self._access_token, self._agent_token) if token]

    def hashes(self) -> list[str]:
        return [*self._settings_hashes, *self._users.token_hashes()]

    def find(self, token: bytes) -> Principal | None:
        if hmac.compare_digest(token, self._access_token):
            return ADMIN
        if self._agent_token is not None and hmac.compare_digest(token, self._agent_token):
            return ADMIN_AGENT
        return self._users.by_token(token)


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            scope["viewer"] = ADMIN
            scope["still_allowed"] = lambda: True
        await self.app(scope, receive, send)


class AccessTokenMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        owners: TokenOwners,
        users: UserStore,
        sessions: SessionStore,
        public: frozenset[str],
        failures: _SourceLimit,
    ) -> None:
        self.app = app
        self.owners = owners
        self.users = users
        self.sessions = sessions
        self.public = public
        self.failures = failures

    def _logged_in(self, scope: Scope) -> Principal | None:
        for session_id in _session_ids(scope):
            user_id = self.sessions.user(session_id)
            viewer = self.users.principal(user_id) if user_id is not None else None
            if viewer is not None:
                return viewer
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.public:
            await self.app(scope, receive, send)
            return
        viewer = self._logged_in(scope)
        if viewer is not None:
            expected = [value for name, value in scope["headers"] if name == _USER_HEADER]
            if any(value != viewer.id.encode() for value in expected):
                if scope["method"] not in ("GET", "HEAD"):
                    log.warning(
                        "%s %s 被拒絕（401）：這個瀏覽器已經改用別的帳號登入（%s）",
                        scope["method"],
                        _one_line(scope["path"]),
                        _client_host(scope),
                    )
                await JSONResponse({"detail": _ACCOUNT_SWITCHED}, status_code=401)(scope, receive, send)
                return
            scope["viewer"] = viewer
            scope["still_allowed"] = lambda: self._logged_in(scope) == viewer
            await self.app(scope, receive, send)
            return
        authorization = [value for name, value in scope["headers"] if name == b"authorization"]
        if len(authorization) > 1:
            log.warning(
                "%s %s 被拒絕（400）：請求帶了 %d 個 Authorization 標頭（%s）",
                scope["method"],
                _one_line(scope["path"]),
                len(authorization),
                _client_host(scope),
            )
            await JSONResponse({"detail": _ONE_AUTHORIZATION}, status_code=400)(scope, receive, send)
            return
        scheme, _, credentials = authorization[0].partition(b" ") if authorization else (b"", b"", b"")
        token = credentials.strip() if scheme.lower() == b"bearer" else None
        source = request_source(scope)
        now = time.monotonic()
        if token is not None and self.failures.full(source, now):
            await JSONResponse({"detail": _TOO_MANY_ATTEMPTS}, status_code=429)(scope, receive, send)
            return
        viewer = self.owners.find(token) if token is not None else None
        if viewer is not None and (not viewer.agent or agent_may(scope["method"], scope["path"])):
            if viewer.agent and scope["method"] not in ("GET", "HEAD"):
                log.info(
                    "%s %s 由使用者 %s 的代理專用權杖送出（%s）",
                    scope["method"],
                    _one_line(scope["path"]),
                    viewer.id,
                    _client_host(scope),
                )
            scope["viewer"] = viewer
            scope["still_allowed"] = lambda: self.owners.find(token) == viewer
            await self.app(scope, receive, send)
            return
        if viewer is not None:
            log.warning(
                "%s %s 被拒絕（403）：使用者 %s 的代理專用權杖不能做這件事（%s）",
                scope["method"],
                _one_line(scope["path"]),
                viewer.id,
                _client_host(scope),
            )
            await JSONResponse({"detail": _AGENT_FORBIDDEN}, status_code=403)(scope, receive, send)
            return
        if token is not None:
            _count_failure(self.failures, source, now)
            log.warning(
                "%s %s 被拒絕（401）：Authorization 標頭的存取權杖不正確（%s）",
                scope["method"],
                _one_line(scope["path"]),
                _client_host(scope),
            )
        elif scope["method"] not in ("GET", "HEAD"):
            log.warning(
                "%s %s 被拒絕（401）：沒有帶正確的存取權杖（%s）",
                scope["method"],
                _one_line(scope["path"]),
                _client_host(scope),
            )
        content: dict = {"detail": "需要存取權杖"}
        if token is None and scope["path"] == _CONFIG_PATH:
            content["service"] = _service_identity(self.sessions)
        response = JSONResponse(content, status_code=401, headers={"WWW-Authenticate": "Bearer"})
        await response(scope, receive, send)


def _viewer(request: Request) -> Principal:
    if not request.scope["still_allowed"]():
        raise HTTPException(status_code=401, detail=_LOGIN_ENDED)
    return request.scope["viewer"]


Viewer = Annotated[Principal, Depends(_viewer)]


def _admin(viewer: Viewer) -> Principal:
    if not viewer.admin:
        raise HTTPException(status_code=403, detail=_ADMIN_ONLY)
    return viewer


def _admin_account(viewer: Viewer) -> None:
    if viewer.id != ADMIN_ID:
        raise HTTPException(status_code=403, detail=_ADMIN_ONLY)


AdminOnly = Depends(_admin)


class SessionLogin(BaseModel):
    token: str | None = None
    name: str | None = None
    password: str | None = None


class ProofQuestion(BaseModel):
    key: str
    nonce: str


class NewUser(BaseModel):
    name: str


class NewPassword(BaseModel):
    current: str
    password: str


class CurrentCredential(BaseModel):
    current: str


class JobSharing(BaseModel):
    public: bool
    users: Annotated[list[str], Field(max_length=MAX_USERS)]


class SpeakerName(BaseModel):
    name: str


class SegmentText(BaseModel):
    text: str


class SegmentIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    start: float
    end: float
    text: str
    speaker: str | None


class SpeakerIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    id: str
    name: str
    voice_id: str | None
    similarity: float | None


class TranscriptUpdate(BaseModel):
    revision: int
    segments: Annotated[list[SegmentIn], FailFast()]
    speakers: Annotated[list[SpeakerIn], FailFast()] | None


class HotwordsQuery(BaseModel):
    model: str
    text: str


class _Confirmable(HTTPException):
    pass


class _NotSaved(HTTPException):
    def __init__(self, cookies: list[str]) -> None:
        super().__init__(status_code=500, detail=_CREDENTIALS_NOT_SAVED)
        self.cookies = cookies


class RememberVoice(BaseModel):
    job_id: str
    speaker_id: str
    confirm: bool = False


class HardwareChoice(BaseModel):
    label: str


class ClientErrorReport(BaseModel):
    kind: str
    message: str
    source: str


def _clean_line(raw: str, what: str, limit: int) -> str:
    line = plain_line(raw)
    if not line:
        raise HTTPException(status_code=422, detail=f"{what}不可空白")
    if len(line) > limit:
        raise HTTPException(status_code=422, detail=f"{what}最多 {limit} 個字")
    return line


def _clean_filename(raw: str | None) -> str:
    name = plain_line(re.split(r"[\\/]", raw or "")[-1])
    return name[:200].strip() or "audio"


def _hotwords(raw: str) -> str:
    text = plain_line(raw)
    if len(text) > MAX_HOTWORDS_LENGTH:
        raise HTTPException(status_code=422, detail=f"熱詞最多 {MAX_HOTWORDS_LENGTH} 個字")
    return text


def _switch(raw: str, name: str) -> bool:
    if raw not in SWITCH:
        raise HTTPException(status_code=400, detail=f"{name} 只能是 on 或 off")
    return SWITCH[raw]


class _RateLimit:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self._window = window_seconds
        self._times: deque[float] = deque()
        self._dropped = 0
        self._lock = threading.Lock()

    def _expire(self, now: float) -> None:
        while self._times and now - self._times[0] >= self._window:
            self._times.popleft()

    def acquire(self, now: float) -> bool:
        with self._lock:
            self._expire(now)
            if len(self._times) >= self.limit:
                self._dropped += 1
                return False
            self._times.append(now)
            return True

    def full(self, now: float) -> bool:
        with self._lock:
            self._expire(now)
            return len(self._times) >= self.limit

    def empty(self, now: float) -> bool:
        with self._lock:
            self._expire(now)
            return not self._times

    def take_dropped(self) -> int:
        with self._lock:
            dropped, self._dropped = self._dropped, 0
            return dropped


class _Decodes:
    def __init__(self, limit: int, per_user: int, wait_seconds: float) -> None:
        self._wait_seconds = wait_seconds
        self._limit = limit
        self._per_user = per_user
        self._running: Counter[str] = Counter()
        self._cond = threading.Condition()

    @contextmanager
    def turn(self, user_id: str) -> Iterator[None]:
        with self._cond:
            if not self._cond.wait_for(
                lambda: self._running.total() < self._limit and self._running[user_id] < self._per_user,
                self._wait_seconds,
            ):
                raise QueueFull(_DECODES_BUSY)
            self._running[user_id] += 1
        try:
            yield
        finally:
            with self._cond:
                self._running[user_id] -= 1
                self._running += Counter()
                self._cond.notify_all()


class _SourceLimit:
    def __init__(self, limit: int, window_seconds: float, max_sources: int) -> None:
        self.limit = limit
        self._window = window_seconds
        self._max_sources = max_sources
        self._sources: dict[str, _RateLimit] = {}
        self._lock = threading.Lock()

    def full(self, source: str, now: float) -> bool:
        with self._lock:
            bucket = self._sources.get(source)
        return bucket is not None and bucket.full(now)

    def acquire(self, source: str, now: float) -> None:
        with self._lock:
            bucket = self._sources.get(source)
            if bucket is None:
                if len(self._sources) >= self._max_sources:
                    del self._sources[next(iter(self._sources))]
                bucket = self._sources[source] = _RateLimit(self.limit, self._window)
        bucket.acquire(now)


def _count_failure(failures: _SourceLimit, source: str, now: float) -> None:
    failures.acquire(source, now)
    if failures.full(source, now):
        audit_for(
            source,
            "%s 一分鐘內輸錯存取權杖 %d 次，接下來一分鐘不接受它送來的權杖",
            source,
            failures.limit,
            level=logging.WARNING,
        )


def _log_rejection(request: Request, status: int, detail: object) -> None:
    path = request.url.path
    if request.method in ("GET", "HEAD") or path in _UNLOGGED_REJECTIONS:
        return
    shown = "（內容含說話者名字，不記錄）" if path.startswith(_UNLOGGED_DETAIL_PREFIX) else _one_line(str(detail))
    log.warning(
        "%s %s 被拒絕（%d）：%s（%s）", request.method, _one_line(path), status, shown, _client_host(request.scope)
    )


def _warn_weak_settings(settings: Settings, remotes: list[tuple[str, str]]) -> None:
    for name, token in (("ASR_ACCESS_TOKEN", settings.access_token), ("ASR_AGENT_TOKEN", settings.agent_token)):
        reason = weak_token(token) if token is not None else None
        if reason is not None:
            log.warning("%s %s，很容易被猜到；請改成隨機產生的權杖，見設定文件的 ASR_ACCESS_TOKEN 說明", name, reason)
    if settings.access_token is None:
        outside = sorted(name for name in settings.allowed_hosts if not names_this_computer(name))
        if outside:
            log.warning(
                "ASR_ACCESS_TOKEN 是 off，但 ASR_ALLOWED_HOSTS 有本機以外的名稱 %s；"
                "經由這些名稱連進來的人不用權杖就能使用服務，請設定 ASR_ACCESS_TOKEN",
                "、".join(outside),
            )
    for model, url in remotes:
        parts = urlsplit(url)
        if parts.scheme == "http" and not is_loopback(parts.hostname or ""):
            log.warning(
                "模型 %s 用 http 連到 %s，音訊、逐字稿與 API 金鑰都以明文傳送；"
                "遠端服務不在這台電腦或同一個 Docker 網路裡時，請改用 https",
                model,
                parts.hostname,
            )
        elif parts.scheme == "http":
            log.warning(
                "模型 %s 用 http 連到這台電腦的 %s；這台電腦有其他帳號時，遠端服務沒開的時候別人能占用那個埠，"
                "收走 API 金鑰與錄音，請改用 https",
                model,
                parts.netloc,
            )


def _save_upload(file: UploadFile, target: Path, limit_bytes: int, limit_mb: int) -> None:
    with target.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    if target.stat().st_size > limit_bytes:
        raise HTTPException(status_code=413, detail=f"檔案超過上限 {limit_mb} MB")


class _UpdateChecks:
    def __init__(self, seconds: float, retry_seconds: float) -> None:
        self._seconds = seconds
        self._retry_seconds = retry_seconds
        self._found: dict | None = None
        self._error: str | None = None
        self._expires = 0.0
        self._checking = False
        self._lock = threading.Lock()

    def _answer(self) -> dict:
        if self._error is not None:
            raise update.UpdateError(self._error)
        return self._found

    def get(self, check: Callable[[], dict]) -> dict:
        with self._lock:
            if time.monotonic() < self._expires:
                return self._answer()
            if self._checking:
                raise update.UpdateError("正在檢查更新，請稍後再試")
            self._checking = True
        found, error = None, None
        try:
            found = check()
        except update.UpdateError as exc:
            error = str(exc)
        finally:
            with self._lock:
                self._checking = False
                if found is not None or error is not None:
                    self._found, self._error = found, error
                    self._expires = time.monotonic() + (self._seconds if error is None else self._retry_seconds)
        with self._lock:
            return self._answer()


class _StaticFiles(StaticFiles):
    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        try:
            return super().lookup_path(path)
        except OSError:
            return "", None


def _encodable(text: str) -> str:
    return text.encode("utf-8", "replace").decode("utf-8")


def _discard(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("暫存檔 %s 刪不掉，下次啟動服務時會清掉：%s", path.name, exc)


def create_app(settings: Settings) -> FastAPI:
    catalog = load_catalog(settings.models_file)
    performance = PerformanceLog(settings.performance_file)
    inference = InferenceClient(settings, catalog, performance.add)
    speaker_service = SpeakerService(catalog.speakers, settings.voices_dir) if catalog.speakers is not None else None
    punctuation_service = PunctuationService(catalog.punctuation) if catalog.punctuation is not None else None
    glossaries = Glossaries(settings.glossary_file, settings.glossaries_dir)
    users = UserStore(settings.users_file, time.time)
    if settings.access_token is None and users.all():
        raise ConfigError(
            f"已經有 {len(users.all())} 位使用者，ASR_ACCESS_TOKEN 不可以是 off，否則連得到服務的人都看得到所有人的逐字稿；"
            "請設回權杖；確定不要這些使用者時，先在網頁的「帳號」刪除他們（工作與逐字稿會一起刪除），再改成 off"
        )
    counter = HotwordsCounter()
    client_errors = _RateLimit(_CLIENT_ERRORS_PER_MINUTE, 60)
    login_failures = _SourceLimit(_LOGIN_FAILURES_PER_MINUTE, 60, _MAX_LOGIN_SOURCES)
    password_failures = _SourceLimit(_PASSWORD_FAILURES_PER_HOUR, 3600, _MAX_LOGIN_SOURCES)
    unknown_failures = _SourceLimit(_PASSWORD_FAILURES_PER_HOUR, 3600, _MAX_LOGIN_SOURCES)
    decodes = _Decodes(_DECODES, _DECODES_PER_USER, _DECODE_WAIT_SECONDS)
    sessions = (
        SessionStore(settings.sessions_file, settings.access_token, time.time)
        if settings.access_token is not None
        else None
    )
    token_owners = (
        TokenOwners(settings.access_token, settings.agent_token, users) if settings.access_token is not None else None
    )
    _warn_weak_settings(settings, [(m.id, m.remote.url) for m in catalog.models if m.remote is not None])
    queue = JobQueue(
        inference,
        speaker_service,
        punctuation_service,
        glossaries,
        settings.jobs_dir,
        settings.results_dir,
        settings.max_queue,
        settings.job_ttl_seconds,
    )
    renders = RenderQueue(
        settings.renders_dir,
        settings.subtitle_fonts_dir,
        settings.max_queue,
        settings.job_ttl_seconds,
        settings.render_timeout_ratio,
        settings.max_frame_pixels,
        settings.max_upload_bytes,
    )
    update_checks = _UpdateChecks(_UPDATE_CHECK_SECONDS, _UPDATE_RETRY_SECONDS)

    def _speakers_mode(raw: str) -> str:
        if raw == SPEAKERS_OFF:
            return raw
        if speaker_service is None:
            raise HTTPException(status_code=400, detail="這個服務沒有提供分辨說話者，speakers 只能是 off")
        if raw == SPEAKERS_AUTO:
            return raw
        limit = speaker_service.config.max_speakers
        if raw not in {str(count) for count in range(2, limit + 1)}:
            raise HTTPException(status_code=400, detail=f"speakers 只能是 off、auto 或 2–{limit} 的人數")
        return raw

    def _job_options(model: str, speakers: str, punctuation: bool, hotwords: str) -> tuple[str, bool, str]:
        spec = catalog.get(model)
        if spec is None:
            raise HTTPException(status_code=400, detail=f"不支援的模型：{model}")
        mode = _speakers_mode(speakers)
        if punctuation and punctuation_service is None:
            raise HTTPException(status_code=400, detail="這個服務沒有提供自動標點，punctuation 只能是 off")
        text = _hotwords(hotwords)
        try:
            counter.check(spec, text)
        except HotwordsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return mode, punctuation, text

    def _scratch(suffix: str) -> Path:
        return settings.jobs_dir / f"{secrets.token_urlsafe(12)}{suffix}"

    def _submit_file(
        source: Path,
        filename: str,
        options: tuple[str, str, bool, str],
        owner: str,
        with_peaks: bool,
        before_opening: Callable[[], None] | None = None,
    ) -> tuple[Job, list[float] | None]:
        model, mode, punctuation, hotwords = options
        queue.require_room()
        decoded = _scratch(".decoding")
        try:
            with decodes.turn(owner):
                if before_opening is not None:
                    before_opening()
                seconds, problems = decode_to_file(
                    source, settings.max_audio_seconds, settings.max_frame_pixels, decoded
                )
                peaks = waveform(decoded, _WAVEFORM_BUCKETS) if with_peaks else None
                video_size = probe_media(source, settings.max_frame_pixels).video_size
            job = queue.submit(model, filename, decoded, seconds, video_size, mode, punctuation, hotwords, owner)
        finally:
            _discard(decoded)
        if problems:
            log.warning(
                "工作 %s（%s）解碼時 ffmpeg 回報錯誤，音訊可能不完整，最後幾行：\n%s",
                job.id,
                filename,
                "\n".join(problems[-_DECODE_PROBLEM_LINES:]),
            )
        return job, peaks

    watcher = None
    if settings.watch is not None:
        watch = settings.watch
        if catalog.get(watch.model) is None:
            raise ConfigError(f"ASR_WATCH_MODEL 不是 {settings.models_file} 裡的模型：{watch.model}")
        unknown = [f for f in watch.formats if f not in FORMATS]
        if unknown:
            raise ConfigError(f"ASR_WATCH_FORMATS 有不支援的格式：{'、'.join(unknown)}（可用 {'、'.join(FORMATS)}）")
        try:
            _job_options(watch.model, watch.speakers, watch.punctuation, "")
        except HTTPException as exc:
            raise ConfigError(f"監看資料夾的設定有誤：{exc.detail}") from exc

        def enqueue(source: Path) -> Job:
            hotwords = glossaries.of(ADMIN_ID).get().hotwords
            spec = catalog.get(watch.model)
            if spec.local is None:
                hotwords = ""
            counter.check(spec, hotwords)
            options = (watch.model, watch.speakers, watch.punctuation, hotwords)
            queue.reserve()
            try:
                job, _ = _submit_file(
                    source,
                    _clean_filename(source.name),
                    options,
                    ADMIN_ID,
                    with_peaks=False,
                    before_opening=lambda: watcher.require_inside(source),
                )
            finally:
                queue.release()
            return job

        watcher = FolderWatcher(watch, queue, enqueue, settings.subtitle_font)

    def log_unfinished() -> None:
        queue.log_unfinished()
        renders.log_unfinished()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        anyio.to_thread.current_default_thread_limiter().total_tokens = _REQUEST_THREADS + 2 * settings.max_queue
        settings.compile_cache_dir.mkdir(parents=True, exist_ok=True)
        remove_partials(settings.data_dir, settings.results_dir, settings.voices_dir, settings.glossaries_dir)
        queue.start()
        renders.start()
        inference.start()
        if speaker_service is not None:
            speaker_service.start()
        if punctuation_service is not None:
            punctuation_service.start()
        if watcher is not None:
            watcher.start()
        log.info(
            "服務就緒：%d 個模型（預設 %s），管理員以外的使用者 %d 位，分辨說話者%s，自動標點%s，監看資料夾%s，資料目錄 %s",
            len(catalog.models),
            catalog.default_model,
            len(users.all()),
            "開啟" if speaker_service is not None else "關閉",
            "開啟" if punctuation_service is not None else "關閉",
            f" {settings.watch.directory}" if settings.watch is not None else "關閉",
            settings.data_dir.resolve(),
        )
        yield
        log_unfinished()
        queue.stop()
        renders.stop()
        inference.stop()

    version = project()["version"]
    released = update.released(update.ROOT, version)
    app = FastAPI(
        title="ListenMiao",
        version=version,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        form_limits=_FORM_LIMITS,
    )
    app.state.log_unfinished = log_unfinished
    app.state.exit_for_update = None
    app.state.stopping = lambda: False

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> Response:
        return JSONResponse(
            {"detail": _UNEXPECTED_ERROR},
            status_code=500,
            headers=security_headers(request.url.path.startswith("/api/")),
        )

    @app.exception_handler(StarletteHTTPException)
    async def log_http_rejection(request: Request, exc: StarletteHTTPException) -> Response:
        _log_rejection(request, exc.status_code, exc.detail)
        if isinstance(exc.detail, str):
            exc.detail = _encodable(exc.detail)
        if isinstance(exc, _Confirmable):
            return JSONResponse({"detail": exc.detail, "confirmable": True}, status_code=exc.status_code)
        reply = await http_exception_handler(request, exc)
        if isinstance(exc, _NotSaved):
            for cookie in exc.cookies:
                reply.headers.append("set-cookie", cookie)
        return reply

    @app.exception_handler(RequestValidationError)
    async def log_validation_rejection(request: Request, exc: RequestValidationError) -> Response:
        errors = exc.errors()
        fields = sorted({f"{'.'.join(str(part) for part in e['loc'])}（{e['type']}）" for e in errors})
        _log_rejection(request, 422, f"欄位不符合格式：{'、'.join(fields)}")
        return JSONResponse(
            {"detail": [{"type": e["type"], "loc": list(e["loc"]), "msg": e["msg"]} for e in errors]}, status_code=422
        )

    app.add_middleware(
        UploadSlotsMiddleware,
        slots=(
            UploadSlot(
                _JOB_UPLOAD_PATH,
                queue.reserve,
                queue.release,
                f"目前排隊中與上傳中的工作已達上限 {settings.max_queue} 筆，請稍後再試",
            ),
            UploadSlot(
                _RENDER_UPLOAD_PATH,
                renders.reserve,
                renders.release,
                f"排隊中與上傳中的燒錄工作已達上限 {settings.max_queue} 筆，請稍後再試",
            ),
        ),
    )
    app.add_middleware(
        JobAccessMiddleware,
        checks=(
            ("PUT", _TRANSCRIPT_PATH, lambda job_id, viewer: _own_job(job_id, viewer)),
            ("POST", _RENDER_UPLOAD_PATH, lambda job_id, viewer: _finished_or_409(_job_or_404(job_id, viewer))),
        ),
    )
    app.add_middleware(
        BodyLimitMiddleware,
        limits=(
            BodyLimit(
                frozenset({"POST"}),
                _UPLOAD_PATHS,
                settings.max_upload_bytes + _MULTIPART_OVERHEAD,
                f"檔案超過上限 {settings.max_upload_mb} MB",
                require_length=True,
                max_seconds=_UPLOAD_MAX_SECONDS,
            ),
            BodyLimit(
                frozenset({"POST"}),
                _SESSION_PATH,
                _MAX_SESSION_BODY_BYTES,
                "登入資料太大",
                require_length=True,
                max_seconds=_BODY_MAX_SECONDS,
            ),
            BodyLimit(
                frozenset({"PUT"}),
                _TRANSCRIPT_PATH,
                _MAX_TRANSCRIPT_BODY_BYTES,
                "逐字稿太大",
                require_length=False,
                max_seconds=_BODY_MAX_SECONDS,
            ),
            BodyLimit(
                _WRITE_METHODS,
                _ANY_PATH,
                _MAX_JSON_BODY_BYTES,
                "請求內容太大",
                require_length=False,
                max_seconds=_BODY_MAX_SECONDS,
            ),
        ),
    )
    app.add_middleware(TurnsMiddleware, uploads_per_user=min(_UPLOADS_PER_USER, max(1, settings.max_queue // 2)))
    if settings.access_token is not None:
        app.add_middleware(
            AccessTokenMiddleware,
            owners=token_owners,
            users=users,
            sessions=sessions,
            public=public_paths(STATIC_DIR),
            failures=login_failures,
        )
    else:
        app.add_middleware(LocalAccessMiddleware)
    app.add_middleware(AllowedHostsMiddleware, allowed=settings.allowed_hosts)
    app.add_middleware(SecurityHeadersMiddleware)

    def _job_or_404(job_id: str, viewer: Principal) -> Job:
        job = queue.get(job_id)
        if job is None or not job.readable_by(viewer):
            raise HTTPException(status_code=404, detail="找不到這個工作，可能已過期")
        return job

    def _own_job(job_id: str, viewer: Principal) -> Job:
        job = _job_or_404(job_id, viewer)
        if job.owner != viewer.id:
            raise HTTPException(status_code=403, detail=_OWNER_ONLY)
        return job

    def _named(user_id: str) -> dict:
        return {"id": user_id, "name": users.name_of(user_id)}

    def _described(job: Job, viewer: Principal) -> dict:
        data = queue.describe(job)
        public, shared_with = data.pop("public"), data.pop("shared_with")
        mine = job.owner == viewer.id
        known = [user_id for user_id in shared_with if users.get(user_id) is not None]
        full = mine or viewer.admin
        return {
            **data,
            "owner": _named(job.owner),
            "mine": mine,
            "hotwords": data["hotwords"] if full else None,
            "sharing": {"public": public, "users": [_named(user_id) for user_id in known]} if full else None,
        }

    def _voices(viewer: Principal) -> dict:
        return {
            "voices": [
                {**voice, "owner": _named(voice["owner"]), "removable": viewer.admin or voice["owner"] == viewer.id}
                for voice in _speakers_or_404().voices.entries()
            ]
        }

    def _erase(user_id: str) -> None:
        _sessions_or_404().keep_only(user_id, [])
        queue.remove_owner(user_id)
        renders.remove_owner(user_id)
        glossaries.of(user_id).delete()

    def _still_registered(viewer: Principal) -> None:
        if users.principal(viewer.id) is None:
            _erase(viewer.id)
            raise HTTPException(status_code=401, detail=_ACCOUNT_REMOVED)

    def _speakers_or_404() -> SpeakerService:
        if speaker_service is None:
            raise HTTPException(status_code=404, detail="這個服務沒有提供分辨說話者")
        return speaker_service

    def _finished_or_409(job: Job) -> None:
        if job.status is not JobStatus.SUCCEEDED or job.transcript is None:
            raise HTTPException(status_code=409, detail="這個工作還沒有辨識結果")

    def _render_or_404(render_id: str, viewer: Principal) -> Render:
        render = renders.get(render_id)
        if render is None or not (viewer.admin or render.owner == viewer.id):
            raise HTTPException(status_code=404, detail="找不到這個燒錄工作，可能已過期")
        return render

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/api/service-proof")
    def service_proof(body: ProofQuestion, request: Request) -> dict:
        store = _sessions_or_404()
        if request.app.state.stopping():
            raise HTTPException(status_code=503, detail=_STOPPING)
        if body.key.startswith(_PAGE_KEY):
            proof = prove([store.service_secret], body.key.removeprefix(_PAGE_KEY), body.nonce)
            if proof is not None:
                return {"proof": proof, "next": _next_proof(store)}
        else:
            source, now = request_source(request.scope), time.monotonic()
            if login_failures.full(source, now):
                raise HTTPException(status_code=429, detail=_TOO_MANY_ATTEMPTS)
            proof = prove(token_owners.hashes(), body.key, body.nonce)
            if proof is None:
                _count_failure(login_failures, source, now)
        if proof is None:
            raise HTTPException(status_code=404, detail="這個服務不認得這組權杖")
        return {"proof": proof}

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics() -> PlainTextResponse:
        families = service_families(
            version, inference.snapshot(), inference.memory_bytes(), queue.stats(), renders.stats()
        )
        return PlainTextResponse(exposition(families), media_type=MEDIA_TYPE)

    def _sessions_or_404() -> SessionStore:
        if sessions is None:
            raise HTTPException(status_code=404, detail="這個服務沒有設定存取權杖")
        return sessions

    def _by_token(raw: str, source: str, now: float) -> Principal:
        found = token_owners.find(_encodable(raw.strip()).encode())
        if found is None:
            _count_failure(login_failures, source, now)
            raise HTTPException(status_code=401, detail="存取權杖不正確")
        if found.agent:
            raise HTTPException(status_code=403, detail="代理專用權杖不能登入網頁，網頁由使用者自己登入")
        return found

    def _password_limit(account: str) -> _SourceLimit:
        return password_failures if users.known(account) else unknown_failures

    def _password_failed(account: str, source: str, now: float) -> None:
        _count_failure(login_failures, source, now)
        limit = _password_limit(account)
        limit.acquire(account, now)
        if limit.full(account, now):
            audit_for(
                account if limit is password_failures else "",
                "有帳號一小時內密碼錯 %d 次，接下來暫時只能用權杖登入",
                limit.limit,
                level=logging.WARNING,
            )

    @contextmanager
    def _account_errors() -> Iterator[None]:
        try:
            yield
        except UserNotFound as exc:
            raise HTTPException(status_code=401, detail=_ACCOUNT_REMOVED) from exc
        except CredentialsChanged as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except UserError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PasswordChecksBusy as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    def _by_password(name: str, password: str, source: str, now: float) -> User:
        account = name_key(name)
        if _password_limit(account).full(account, now):
            raise HTTPException(status_code=429, detail=_TOO_MANY_PASSWORDS)
        with _account_errors():
            user = users.by_password(name, password)
        if user is None:
            _password_failed(account, source, now)
            raise HTTPException(status_code=401, detail="帳號或密碼不正確")
        return user

    def _confirmed(viewer: Principal, current: str, request: Request) -> tuple[User, bool]:
        user = _own_account(viewer)
        source, now = request_source(request.scope), time.monotonic()
        account = name_key(user.name)
        if login_failures.full(source, now):
            raise HTTPException(status_code=429, detail=_TOO_MANY_ATTEMPTS)
        if users.has_token(user, current):
            return user, True
        if _password_limit(account).full(account, now):
            raise HTTPException(status_code=429, detail=_TOO_MANY_PASSWORDS)
        with _account_errors():
            confirmed = users.has_password(user, current)
        if not confirmed:
            _password_failed(account, source, now)
            raise HTTPException(status_code=403, detail="目前的密碼或權杖不正確")
        return user, False

    def _set_session_cookie(request: Request, response: Response, session_id: str) -> bool:
        secure = _over_https(request.scope)
        response.set_cookie(
            _SECURE_SESSION_COOKIE if secure else _SESSION_COOKIE,
            session_id,
            max_age=LIFETIME_SECONDS,
            path="/",
            secure=secure,
            httponly=True,
            samesite="strict",
        )
        if secure:
            response.delete_cookie(_SESSION_COOKIE, path="/", httponly=True, samesite="strict")
        return secure

    def _replace_session(viewer: Principal, request: Request, response: Response) -> tuple[list[str], int]:
        current = {found for found in _session_ids(request.scope) if sessions.user(found) == viewer.id}
        kept = []
        if current:
            kept.append(sessions.create(viewer.id))
            _set_session_cookie(request, response, kept[0])
        return kept, sessions.keep_only(viewer.id, kept) - len(current)

    @app.post("/api/session", status_code=204)
    def login(body: SessionLogin, request: Request) -> Response:
        store = _sessions_or_404()
        source = request_source(request.scope)
        now = time.monotonic()
        by_token = body.token is not None and body.name is None and body.password is None
        by_password = body.token is None and body.name is not None and body.password is not None
        if not by_token and not by_password:
            raise HTTPException(status_code=422, detail="請給帳號與密碼，或只給權杖")
        if login_failures.full(source, now):
            raise HTTPException(status_code=429, detail=_TOO_MANY_ATTEMPTS)
        if by_token:
            user_id = _by_token(body.token, source, now).id
            session_id = store.create(user_id)
            unchanged = token_owners.find(_encodable(body.token.strip()).encode()) is not None
        else:
            user = _by_password(body.name, body.password, source, now)
            user_id = user.id
            session_id = store.create(user_id)
            current = users.get(user_id)
            unchanged = current is not None and current.password == user.password
        if not unchanged:
            store.remove(session_id)
            raise HTTPException(status_code=401, detail="帳號、密碼或權杖剛才改掉了，請重新登入")
        store.remove(*_every_session_id(request.scope))
        response = Response(status_code=204)
        secure = _set_session_cookie(request, response, session_id)
        audit_for(
            user_id,
            "以%s登入：使用者 %s（%s，%s）",
            "存取權杖" if by_token else "密碼",
            user_id,
            _client_host(request.scope),
            "HTTPS" if secure else "HTTP",
        )
        return response

    @app.delete("/api/session", status_code=204)
    def logout(request: Request) -> Response:
        store = _sessions_or_404()
        ended = _every_session_id(request.scope)
        signed_out = {user_id for session_id in ended if (user_id := store.user(session_id)) is not None}
        store.remove(*ended)
        response = Response(status_code=204, headers={"Clear-Site-Data": '"cache"'})
        response.delete_cookie(_SESSION_COOKIE, path="/", httponly=True, samesite="strict")
        if _over_https(request.scope):
            response.delete_cookie(_SECURE_SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        for user_id in signed_out:
            audit_for(user_id, "使用者 %s 登出（%s）", user_id, _client_host(request.scope))
        return response

    @app.get("/api/sessions")
    def count_sessions(viewer: Viewer) -> dict:
        return {"count": _sessions_or_404().count(viewer.id)}

    @app.delete("/api/sessions")
    def logout_others(request: Request, response: Response, viewer: Viewer) -> dict:
        store = _sessions_or_404()
        _, removed = _replace_session(viewer, request, response)
        if removed:
            audit_for(
                viewer.id, "使用者 %s 登出其他 %d 個瀏覽器（%s）", viewer.id, removed, _client_host(request.scope)
            )
        return {"count": store.count(viewer.id)}

    def _own_account(viewer: Principal) -> User:
        _sessions_or_404()
        if viewer.id == ADMIN_ID:
            raise HTTPException(status_code=409, detail=_ADMIN_CREDENTIALS)
        user = users.get(viewer.id)
        if user is None:
            raise HTTPException(status_code=401, detail=_ACCOUNT_REMOVED)
        return user

    @app.get("/api/account")
    def account(viewer: Viewer) -> dict:
        _sessions_or_404()
        user = users.get(viewer.id)
        return {
            "id": viewer.id,
            "name": viewer.name,
            "admin": viewer.admin,
            "has_password": user is not None and user.password is not None,
            "has_agent_token": (
                user.agent_token_hash is not None if user is not None else settings.agent_token is not None
            ),
        }

    def _change_credentials(
        viewer: Principal,
        request: Request,
        response: Response,
        save: Callable[[Callable[[], None]], str | None],
    ) -> str | None:
        kept: list[str] = []

        def sign_out_the_others() -> None:
            kept.extend(_replace_session(viewer, request, response)[0])

        try:
            with _account_errors():
                token = save(sign_out_the_others)
        except OSError as exc:
            log.exception("無法儲存使用者 %s 的密碼或權杖", viewer.id)
            raise _NotSaved(response.headers.getlist("set-cookie")) from exc
        sessions.keep_only(viewer.id, kept)
        return token

    @app.put("/api/account/password")
    def change_password(body: NewPassword, request: Request, response: Response, viewer: Viewer) -> dict:
        user, by_token = _confirmed(viewer, body.current, request)
        token = _change_credentials(
            viewer,
            request,
            response,
            lambda before_saving: users.set_password(user, body.password, by_token, before_saving),
        )
        return {"token": token, "shared_jobs": queue.shared_count(viewer.id)}

    @app.post("/api/account/token")
    def renew_token(body: CurrentCredential, request: Request, response: Response, viewer: Viewer) -> dict:
        user, by_token = _confirmed(viewer, body.current, request)
        token = _change_credentials(
            viewer, request, response, lambda before_saving: users.renew_token(user, not by_token, before_saving)
        )
        return {
            "token": token,
            "password_removed": by_token and user.password is not None,
            "shared_jobs": queue.shared_count(viewer.id),
        }

    @app.post("/api/account/agent-token")
    def renew_agent_token(body: CurrentCredential, request: Request, viewer: Viewer) -> dict:
        user, _ = _confirmed(viewer, body.current, request)
        with _account_errors():
            return {"token": users.renew_agent_token(user)}

    @app.delete("/api/account/agent-token", status_code=204)
    def revoke_agent_token(viewer: Viewer) -> Response:
        _own_account(viewer)
        with _account_errors():
            users.revoke_agent_token(viewer.id)
        return Response(status_code=204)

    def _listed(user: User, viewer: Principal) -> dict:
        listed = {"id": user.id, "name": user.name}
        if viewer.admin:
            listed |= {
                "created_at": user.created_at,
                "has_password": user.password is not None,
                "has_agent_token": user.agent_token_hash is not None,
            }
        return listed

    @app.get("/api/users")
    def list_users(viewer: Viewer) -> dict:
        _sessions_or_404()
        return {"users": [_listed(user, viewer) for user in users.all()]}

    @app.post("/api/users", status_code=201, dependencies=[AdminOnly])
    def add_user(body: NewUser, viewer: Viewer) -> dict:
        _sessions_or_404()
        try:
            user, token = users.add(body.name)
        except UserError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"user": _listed(user, viewer), "token": token}

    @app.post("/api/users/{user_id}/reset", dependencies=[AdminOnly])
    def reset_user(user_id: str, viewer: Viewer) -> dict:
        store = _sessions_or_404()
        store.keep_only(user_id, [])
        try:
            user, token = users.reset(user_id)
        except UserNotFound as exc:
            raise HTTPException(status_code=404, detail=_NO_SUCH_USER) from exc
        store.keep_only(user_id, [])
        return {"user": _listed(user, viewer), "token": token, "shared_jobs": queue.shared_count(user_id)}

    @app.delete("/api/users/{user_id}", dependencies=[AdminOnly])
    def remove_user(user_id: str, viewer: Viewer) -> dict:
        _sessions_or_404()
        if users.get(user_id) is None:
            raise HTTPException(status_code=404, detail=_NO_SUCH_USER)
        _erase(user_id)
        try:
            users.delete(user_id)
        except UserNotFound as exc:
            raise HTTPException(status_code=404, detail=_NO_SUCH_USER) from exc
        _erase(user_id)
        return {"users": [_listed(user, viewer) for user in users.all()]}

    @app.post("/api/client-errors", status_code=204)
    def report_client_error(body: ClientErrorReport, request: Request) -> Response:
        if not client_errors.acquire(time.monotonic()):
            return Response(status_code=429)
        dropped = client_errors.take_dropped()
        if dropped:
            log.warning("有 %d 則瀏覽器回報超過每分鐘 %d 則的上限，沒有記錄", dropped, client_errors.limit)
        log.warning(
            "瀏覽器回報 %s：%s（%s；%s）",
            _one_line(body.kind),
            _one_line(body.message),
            _one_line(body.source),
            _one_line(request.headers.get("user-agent")),
        )
        return Response(status_code=204)

    @app.get(_CONFIG_PATH)
    def config(viewer: Viewer) -> dict:
        return {
            "default_model": catalog.default_model,
            "models": inference.snapshot(),
            "hardware": inference.hardware(),
            "speakers": (
                {
                    **speaker_service.status(),
                    "max_speakers": speaker_service.config.max_speakers,
                    "max_name_length": _MAX_NAME_LENGTH,
                }
                if speaker_service is not None
                else None
            ),
            "punctuation": punctuation_service.status() if punctuation_service is not None else None,
            "watch": watcher.status() if watcher is not None and viewer.id == ADMIN_ID else None,
            "formats": list(FORMATS),
            "login": settings.access_token is not None,
            "service": _service_identity(sessions) if sessions is not None and not viewer.agent else None,
            "user": {"id": viewer.id, "name": viewer.name, "admin": viewer.admin},
            "sharing": any(user.id != viewer.id for user in users.all()),
            "max_upload_mb": settings.max_upload_mb,
            "max_audio_seconds": settings.max_audio_seconds,
            "max_text_length": _MAX_TEXT_LENGTH,
            "max_hotwords_length": MAX_HOTWORDS_LENGTH,
            "version": {"current": version, "released": released},
        }

    @app.get("/api/update", dependencies=[AdminOnly])
    def check_update(request: Request) -> dict:
        try:
            found = update_checks.get(lambda: update.check(update.ROOT))
        except update.UpdateError as exc:
            log.warning("檢查更新失敗：%s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {**found, "how": update.how_to_update(update.ROOT, request.app.state.exit_for_update is not None)}

    @app.post("/api/update", status_code=202, dependencies=[AdminOnly])
    def start_update(request: Request, background: BackgroundTasks) -> dict:
        exit_for_update = request.app.state.exit_for_update
        how = update.how_to_update(update.ROOT, exit_for_update is not None)
        if how is not None:
            raise HTTPException(status_code=409, detail=how)
        if queue.busy() or renders.busy():
            raise HTTPException(status_code=409, detail="還有上傳、辨識或燒錄在進行，請等全部完成後再更新")
        update.request_update(update.ROOT)
        log.info("收到更新要求，服務即將關閉，由啟動腳本下載並套用新版後重新啟動")
        background.add_task(exit_for_update)
        return {"restarting": True}

    @app.get("/api/performance", dependencies=[Depends(_admin_account)])
    def performance_status() -> dict:
        return {
            "memory": {"inference_bytes": inference.memory_bytes(), **memory_now()},
            "runs": performance.recent(),
        }

    @app.post("/api/hardware/retune", status_code=202, dependencies=[AdminOnly])
    def retune() -> dict:
        if queue.busy():
            raise HTTPException(status_code=409, detail="還有工作在排隊或處理中，請等全部完成後再重新調校")
        if inference.hardware().get("state") == "tuning":
            raise HTTPException(status_code=409, detail="正在調校中")
        inference.retune()
        return inference.hardware()

    @app.post("/api/hardware/settings", status_code=202, dependencies=[AdminOnly])
    def choose_hardware(body: HardwareChoice) -> dict:
        if queue.busy():
            raise HTTPException(status_code=409, detail="還有工作在排隊或處理中，請等全部完成後再切換")
        if inference.hardware().get("state") != "ready":
            raise HTTPException(status_code=409, detail="推論設定還沒就緒，請稍後再試")
        local_models = sum(1 for m in catalog.models if m.local is not None)

        def chosen() -> HardwareProfile:
            return select(load_profile(settings.hardware_profile), body.label, local_models)

        try:
            chosen()
        except (ConfigError, SelectionError) as exc:
            profile = settings.hardware_profile
            raise HTTPException(status_code=422, detail=str(exc).replace(str(profile), profile.name)) from exc
        inference.use_profile(chosen)
        return inference.hardware()

    @app.post("/api/hotwords/count")
    def count_hotwords(body: HotwordsQuery) -> dict:
        spec = catalog.get(body.model)
        if spec is None:
            raise HTTPException(status_code=400, detail=f"不支援的模型：{body.model}")
        try:
            result = counter.count(spec, _hotwords(body.text))
        except HotwordsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"tokens": result.tokens, "limit": result.limit}

    @app.get("/api/glossary")
    def get_glossary(viewer: Viewer) -> dict:
        try:
            return glossaries.of(viewer.id).get().to_dict()
        except GlossaryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.put("/api/glossary")
    def save_glossary(body: Annotated[dict, Body()], viewer: Viewer) -> dict:
        try:
            saved = glossaries.of(viewer.id).save(parse(body))
        except GlossaryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _still_registered(viewer)
        return saved.to_dict()

    @app.get("/api/jobs")
    def list_jobs(viewer: Viewer) -> dict:
        return {"jobs": [{**job, "owner": _named(job["owner"])} for job in queue.summaries(viewer)]}

    @app.post("/api/jobs", status_code=202)
    def create_job(
        model: Annotated[str, Form()],
        speakers: Annotated[str, Form()],
        punctuation: Annotated[str, Form()],
        file: Annotated[UploadFile, File()],
        viewer: Viewer,
        hotwords: Annotated[str, Form()] = "",
    ) -> dict:
        mode, punctuate, text = _job_options(model, speakers, _switch(punctuation, "punctuation"), hotwords)
        filename = _clean_filename(file.filename)
        upload = _scratch(".upload")
        try:
            queue.require_room()
            _save_upload(file, upload, settings.max_upload_bytes, settings.max_upload_mb)
            job, peaks = _submit_file(upload, filename, (model, mode, punctuate, text), viewer.id, with_peaks=True)
        except AudioDecodeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except QueueFull as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        finally:
            _discard(upload)
        _still_registered(viewer)
        return {**_described(job, viewer), "waveform": peaks}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, viewer: Viewer) -> dict:
        return _described(_job_or_404(job_id, viewer), viewer)

    @app.delete("/api/jobs/{job_id}")
    def cancel_job(job_id: str, viewer: Viewer) -> dict:
        job = _job_or_404(job_id, viewer) if viewer.admin else _own_job(job_id, viewer)
        if not queue.cancel(job_id):
            raise HTTPException(status_code=409, detail="這個工作已經結束，無法取消")
        return _described(job, viewer)

    @app.put("/api/jobs/{job_id}/sharing")
    def share_job(job_id: str, body: JobSharing, viewer: Viewer) -> dict:
        _own_job(job_id, viewer)
        chosen = frozenset(body.users) - {viewer.id}
        if any(users.get(user_id) is None for user_id in chosen):
            raise HTTPException(status_code=422, detail="要分享的對象裡有不存在的使用者，請重新選擇")
        job = queue.share(job_id, body.public, chosen)
        if job is None:
            raise HTTPException(status_code=404, detail="找不到這個工作，可能已過期")
        return _described(job, viewer)

    @app.patch("/api/jobs/{job_id}/speakers/{speaker_id}")
    def rename_speaker(job_id: str, speaker_id: str, body: SpeakerName, viewer: Viewer) -> dict:
        _own_job(job_id, viewer)
        try:
            job = queue.rename_speaker(job_id, speaker_id, _clean_line(body.name, "名字", _MAX_NAME_LENGTH))
        except SpeakerNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _described(job, viewer)

    @app.patch("/api/jobs/{job_id}/segments/{index}")
    def edit_segment(job_id: str, index: int, body: SegmentText, viewer: Viewer) -> dict:
        _own_job(job_id, viewer)
        try:
            job = queue.edit_segment(job_id, index, _clean_line(body.text, "字幕文字", _MAX_TEXT_LENGTH))
        except (SpeakerNotFound, SegmentNotFound) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _described(job, viewer)

    @app.put("/api/jobs/{job_id}/transcript")
    def replace_transcript(job_id: str, body: TranscriptUpdate, viewer: Viewer) -> dict:
        _own_job(job_id, viewer)
        if len(body.segments) > _MAX_SEGMENTS:
            raise HTTPException(status_code=422, detail=f"字幕最多 {_MAX_SEGMENTS} 段")
        segments = [
            Segment(
                start=round(s.start, 2),
                end=round(s.end, 2),
                text=_clean_line(s.text, f"第 {i} 段文字", _MAX_TEXT_LENGTH),
                speaker=s.speaker,
            )
            for i, s in enumerate(body.segments, start=1)
        ]
        speakers = None
        if body.speakers is not None:
            known = (
                {v["id"]: v["name"] for v in speaker_service.voices.entries()} if speaker_service is not None else {}
            )
            for s in body.speakers:
                if s.similarity is not None and not 0 <= s.similarity <= 1:
                    raise HTTPException(status_code=422, detail="similarity 必須介於 0 到 1")
            speakers = []
            for s in body.speakers:
                name = _clean_line(s.name, "名字", _MAX_NAME_LENGTH)
                linked = s.voice_id is not None and known.get(s.voice_id) == name
                speakers.append(
                    Speaker(
                        id=s.id,
                        name=name,
                        seconds=0.0,
                        voice_id=s.voice_id if linked else None,
                        similarity=s.similarity if linked else None,
                    )
                )
        try:
            job = queue.replace_transcript(job_id, body.revision, segments, speakers)
        except SpeakerNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RevisionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except TranscriptInvalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _described(job, viewer)

    @app.get("/api/voices")
    def list_voices(viewer: Viewer) -> dict:
        return _voices(viewer)

    @app.post("/api/voices", status_code=201)
    def remember_voice(body: RememberVoice, viewer: Viewer) -> dict:
        service = _speakers_or_404()
        _own_job(body.job_id, viewer)
        try:
            name, voiceprint = queue.speaker_voice(body.job_id, body.speaker_id)
            if name == default_speaker_name(body.speaker_id):
                raise HTTPException(status_code=422, detail="請先替這位說話者取名，再記住聲音")
            closer = (
                None
                if body.confirm
                else service.voices.closer_voice(name, voiceprint, queue.recording_voiceprints(body.job_id))
            )
            if closer is not None:
                other, own = closer
                raise _Confirmable(
                    status_code=409,
                    detail=(
                        f"這段聲音比較像語者庫裡的「{other.name}」（相似度 {other.similarity:.3f}），"
                        f"和「{name}」原有的聲音只有 {own:.3f}，還沒有記住"
                    ),
                )
            threshold = None if body.confirm and viewer.admin else service.config.match_threshold
            before = service.voices.snapshot()
            try:
                voice = service.voices.remember(name, voiceprint, viewer.id, threshold)
            except VoiceUnlike as exc:
                refusal = _Confirmable if viewer.admin else HTTPException
                raise refusal(
                    status_code=409,
                    detail=(
                        f"語者庫的「{name}」是「{users.name_of(exc.owner)}」記住的，"
                        f"這段聲音和它不像（相似度 {exc.similarity:.3f}），還沒有記住；請替這位說話者換一個名字"
                    ),
                ) from exc
            except (VoiceLibraryFull, VoiceprintMismatch) as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            try:
                job = queue.link_voice(body.job_id, body.speaker_id, voice["id"])
            except BaseException:
                service.voices.restore(voice["id"], before)
                raise
        except SpeakerNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"voice": voice, "job": _described(job, viewer)}

    @app.delete("/api/voices/{voice_id}")
    def forget_voice(voice_id: str, viewer: Viewer) -> dict:
        service = _speakers_or_404()
        voice = next((voice for voice in _voices(viewer)["voices"] if voice["id"] == voice_id), None)
        if voice is None:
            raise HTTPException(status_code=404, detail="語者庫裡沒有這個人")
        if not voice["removable"]:
            raise HTTPException(status_code=403, detail="只有第一個記住這個聲音的人或管理員能刪除它")
        queue.forget_voice(voice_id)
        service.voices.delete(voice_id)
        return _voices(viewer)

    @app.get("/api/jobs/{job_id}/export/{fmt}")
    def export(job_id: str, fmt: str, viewer: Viewer) -> Response:
        job = _job_or_404(job_id, viewer)
        if fmt not in FORMATS:
            raise HTTPException(status_code=404, detail=f"不支援的格式：{fmt}")
        _finished_or_409(job)
        download_name = f"{Path(job.filename).stem or 'transcript'}.{fmt}"
        context = ExportContext(title=job.filename, font=settings.subtitle_font, video_size=job.video_size)
        try:
            content = render_in_turn(viewer.id, job.transcript, fmt, context)
        except ExportBusy as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(
            content=content,
            media_type=FORMATS[fmt],
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(download_name)}"},
        )

    @app.post("/api/jobs/{job_id}/renders", status_code=202)
    def create_render(job_id: str, file: Annotated[UploadFile, File()], viewer: Viewer) -> dict:
        job = _job_or_404(job_id, viewer)
        _finished_or_409(job)
        render_id, directory = renders.new_directory()
        source = directory / SOURCE_NAME
        try:
            _save_upload(file, source, settings.max_upload_bytes, settings.max_upload_mb)
            try:
                with decodes.turn(viewer.id):
                    info = probe_media(source, settings.max_frame_pixels)
            except AudioDecodeError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if info.frame_refused:
                raise HTTPException(
                    status_code=422,
                    detail=f"這個影片的畫面超過 {settings.max_frame_pixels:,} 個像素，超過燒錄上限（ASR_MAX_RENDER_PIXELS）",
                )
            if not info.has_video:
                raise HTTPException(status_code=422, detail="這個檔案沒有影像，請選擇影片檔")
            if info.seconds is None:
                raise HTTPException(status_code=422, detail="無法讀取這個影片的長度")
            if abs(info.seconds - job.audio_seconds) > _DURATION_TOLERANCE_SECONDS:
                raise HTTPException(
                    status_code=422,
                    detail=f"影片長度 {info.seconds:.1f} 秒和這份字幕的 {job.audio_seconds:.1f} 秒不符，請選擇原始影片",
                )
            seconds = max(info.seconds, job.audio_seconds)
            try:
                with decodes.turn(viewer.id):
                    width, height, frames = count_frames(source, settings.max_frame_pixels, seconds)
            except AudioDecodeError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            rate = max(frames / seconds, MIN_COUNTED_FRAME_RATE)
            pixels = width * height * rate
            if pixels > settings.max_render_pixels:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"這個影片 {width}×{height}，以平均每秒 {rate:.4g} 格計算是每秒 {pixels:,.0f} 個像素，"
                        f"超過燒錄上限 {settings.max_render_pixels:,}（ASR_MAX_RENDER_PIXELS）"
                    ),
                )
            job = _job_or_404(job_id, viewer)
            _finished_or_409(job)
            context = ExportContext(title=job.filename, font=settings.subtitle_font, video_size=info.video_size)
            subtitles = render_in_turn(viewer.id, job.transcript, "ass", context)
            stem = Path(job.filename).stem or "video"
            created = renders.submit(
                render_id, directory, job.id, subtitles, f"{stem}-字幕.mp4", info.seconds, viewer.id
            )
        except BaseException as exc:
            remove_tree(directory, log)
            if isinstance(exc, QueueFull | RenderQueueFull | ExportBusy):
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            raise
        _still_registered(viewer)
        return renders.describe(created)

    @app.get("/api/renders/{render_id}")
    def get_render(render_id: str, viewer: Viewer) -> dict:
        return renders.describe(_render_or_404(render_id, viewer))

    @app.delete("/api/renders/{render_id}")
    def cancel_render(render_id: str, viewer: Viewer) -> dict:
        render_item = _render_or_404(render_id, viewer)
        if not renders.cancel(render_id):
            raise HTTPException(status_code=409, detail="這個燒錄工作已經結束，無法取消")
        return renders.describe(render_item)

    @app.get("/api/renders/{render_id}/file")
    def render_file(render_id: str, viewer: Viewer) -> FileResponse:
        render_item = _render_or_404(render_id, viewer)
        if render_item.status != "succeeded" or not render_item.output.exists():
            raise HTTPException(status_code=409, detail="燒錄還沒有完成")
        return FileResponse(render_item.output, media_type="video/mp4", filename=render_item.download_name)

    for suffix, media_type in _STATIC_TYPES.items():
        mimetypes.add_type(media_type, suffix)
    app.mount("/", _StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
