import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

_PARTIAL_SUFFIX = ".partial"


def write_atomic(path: Path, content: str | bytes) -> None:
    partial = path.with_name(path.name + _PARTIAL_SUFFIX)
    partial.unlink(missing_ok=True)
    try:
        if isinstance(content, bytes):
            with partial.open("xb") as file:
                file.write(content)
        else:
            with partial.open("x", encoding="utf-8") as file:
                file.write(content)
        os.replace(partial, path)
    except BaseException:
        _remove_partial(partial)
        raise


def _remove_partial(partial: Path) -> bool:
    try:
        partial.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("沒寫完的暫存檔 %s 刪不掉，下次啟動服務時會再試：%s", partial.name, exc.strerror)
        return False
    return True


def remove_partials(*directories: Path) -> None:
    partials = [
        path for directory in directories for path in directory.glob(f"*{_PARTIAL_SUFFIX}") if not path.is_dir()
    ]
    removed = sum(_remove_partial(partial) for partial in partials)
    if removed:
        log.info("清除上次存檔中斷留下的 %d 個暫存檔", removed)
