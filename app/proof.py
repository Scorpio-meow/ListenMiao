from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable

_KEY_LABEL = "listenmiao-proof-key"
_ANSWER_LABEL = "listenmiao-proof-answer:"


def _mac(secret: str, text: str) -> str:
    return hmac.new(secret.encode(), text.encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def key_id(secret: str) -> str:
    return _mac(secret, _KEY_LABEL)


def answer(secret: str, nonce: str) -> str:
    return _mac(secret, _ANSWER_LABEL + nonce)


def prove(secrets: Iterable[str], key: str, nonce: str) -> str | None:
    wanted = key.encode("utf-8", "replace")
    found = next((secret for secret in secrets if hmac.compare_digest(key_id(secret).encode(), wanted)), None)
    return answer(found, nonce) if found is not None else None
