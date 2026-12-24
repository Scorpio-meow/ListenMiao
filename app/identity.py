from __future__ import annotations

import hashlib
from dataclasses import dataclass

ADMIN_ID = "admin"
ADMIN_NAME = "管理員"
SALT_BYTES = 16
_KEY_BYTES = 32
_SCRYPT_COST = 2**17
_SCRYPT_MEMORY_BYTES = 2**28
_SCRYPT_BLOCK_SIZE = 8
_SCRYPT_PARALLELISM = 1


def derive_key(secret: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(
        secret,
        salt=salt,
        n=_SCRYPT_COST,
        r=_SCRYPT_BLOCK_SIZE,
        p=_SCRYPT_PARALLELISM,
        maxmem=_SCRYPT_MEMORY_BYTES,
        dklen=_KEY_BYTES,
    )


@dataclass(frozen=True)
class Principal:
    id: str
    name: str
    agent: bool

    @property
    def admin(self) -> bool:
        return self.id == ADMIN_ID and not self.agent


ADMIN = Principal(ADMIN_ID, ADMIN_NAME, agent=False)
ADMIN_AGENT = Principal(ADMIN_ID, ADMIN_NAME, agent=True)
