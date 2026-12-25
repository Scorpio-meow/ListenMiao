from __future__ import annotations

import http.client
import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from urllib.parse import urlsplit

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "listenmiao" / "scripts" / "listenmiao.py"
_MODULE = "listenmiao_cli"


def load() -> ModuleType:
    module = sys.modules.get(_MODULE)
    if module is None:
        spec = importlib.util.spec_from_file_location(_MODULE, SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[_MODULE] = module
        spec.loader.exec_module(module)
    return module


def service_state() -> str:
    cli = load()
    url = cli.service_url(None)
    token = os.environ["ASR_ACCESS_TOKEN"].strip()
    if token == cli.TOKEN_OFF:
        return "ready"
    address = urlsplit(url)
    connection = http.client.HTTPConnection(address.hostname, address.port, timeout=cli.PROOF_SECONDS)
    try:
        connection.connect()
    except OSError:
        return "none"
    try:
        cli.ServiceProof(url, token).check(connection.sock)
    except cli.TooManyAttemptsError:
        return "limited"
    except cli.ServiceError:
        return "other"
    finally:
        connection.close()
    return "ready"


def main() -> None:
    load().main()


if __name__ == "__main__":
    main()
