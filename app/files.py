import os
from pathlib import Path


def write_atomic(path: Path, content: str | bytes) -> None:
    partial = path.with_name(path.name + ".partial")
    if isinstance(content, bytes):
        partial.write_bytes(content)
    else:
        partial.write_text(content, encoding="utf-8")
    os.replace(partial, path)
