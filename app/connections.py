from __future__ import annotations

import asyncio
import functools
import logging
import math
import time
from typing import ClassVar

import h11
from uvicorn.middleware.proxy_headers import _TrustedHosts
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.protocols.utils import get_local_addr, get_remote_addr

from .config import names_this_computer
from .main import request_source

log = logging.getLogger(__name__)

HEADER_SECONDS = 20
DRAIN_SECONDS = 60
STALL_SECONDS = 60
MAX_CONNECTIONS = 200
MAX_CONNECTIONS_PER_SOURCE = 64
_WARNING_SECONDS = 60
_READ_BYTES_PER_SECOND = 1024
_DRAIN_BYTES_PER_SECOND = 32 * 1024

_trusted_proxies = functools.lru_cache(maxsize=1)(_TrustedHosts)


class LimitedProtocol(H11Protocol):
    warned_at: ClassVar[float] = -math.inf

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.source: str | None = None
        self._refused = False
        self._draining = False
        self._drained = 0
        self._deadline_task: asyncio.TimerHandle | None = None
        self._unsent = 0
        self._stall_task: asyncio.TimerHandle | None = None

    def connection_made(self, transport: asyncio.Transport) -> None:
        reason = self._full(get_remote_addr(transport), get_local_addr(transport))
        if reason is not None:
            self._refused = True
            self._warn(reason)
            transport.close()
            return
        super().connection_made(transport)
        transport.set_write_buffer_limits(0)
        self._watch()

    def data_received(self, data: bytes) -> None:
        self._drained += len(data)
        super().data_received(data)
        self._watch()

    def connection_lost(self, exc: Exception | None) -> None:
        self._stop_watching()
        self._stop_waiting_for_reader()
        if not self._refused:
            super().connection_lost(exc)

    def pause_writing(self) -> None:
        super().pause_writing()
        self._wait_for_reader()

    def resume_writing(self) -> None:
        self._stop_waiting_for_reader()
        super().resume_writing()

    def _wait_for_reader(self) -> None:
        self._unsent = self.transport.get_write_buffer_size()
        self._stall_task = self.loop.call_later(STALL_SECONDS, self._check_reader)

    def _check_reader(self) -> None:
        read = self._unsent - self.transport.get_write_buffer_size()
        if read < STALL_SECONDS * _READ_BYTES_PER_SECOND:
            self.transport.abort()
        else:
            self._wait_for_reader()

    def _stop_waiting_for_reader(self) -> None:
        if self._stall_task is not None:
            self._stall_task.cancel()
            self._stall_task = None

    def _full(self, client: tuple[str, int] | None, own: tuple[str, int | None] | None) -> str | None:
        if len(self.connections) >= MAX_CONNECTIONS:
            return f"同時連線的總數已經到上限 {MAX_CONNECTIONS}"
        if client is None or self._shared(client[0], own):
            return None
        self.source = request_source({"client": client})
        if sum(other.source == self.source for other in self.connections) < MAX_CONNECTIONS_PER_SOURCE:
            return None
        return f"{self.source} 同時連線的數量已經到上限 {MAX_CONNECTIONS_PER_SOURCE}"

    def _shared(self, host: str, own: tuple[str, int | None] | None) -> bool:
        this_computer = names_this_computer(host) or (own is not None and host == own[0])
        return this_computer or host in _trusted_proxies(self.config.forwarded_allow_ips)

    def _warn(self, reason: str) -> None:
        now = time.monotonic()
        if now - LimitedProtocol.warned_at >= _WARNING_SECONDS:
            LimitedProtocol.warned_at = now
            log.warning("拒絕新的連線：%s（一分鐘內只記一次）", reason)

    def _watch(self) -> None:
        if self.cycle is not None and not self.cycle.response_complete:
            self._stop_watching()
            return
        draining = self.conn.their_state is h11.SEND_BODY
        if self._deadline_task is not None and draining == self._draining:
            return
        self._stop_watching()
        self._draining = draining
        if draining:
            self._wait_for_the_rest()
        else:
            self._deadline_task = self.loop.call_later(HEADER_SECONDS, self.transport.close)

    def _wait_for_the_rest(self) -> None:
        self._drained = 0
        self._deadline_task = self.loop.call_later(DRAIN_SECONDS, self._check_the_rest)

    def _check_the_rest(self) -> None:
        if self._drained < DRAIN_SECONDS * _DRAIN_BYTES_PER_SECOND:
            self.transport.close()
        else:
            self._wait_for_the_rest()

    def _stop_watching(self) -> None:
        if self._deadline_task is not None:
            self._deadline_task.cancel()
            self._deadline_task = None
