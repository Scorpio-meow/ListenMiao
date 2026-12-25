from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_ASSIGNMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
_ONLY_ON = re.compile(r"^#\[(windows|macos|linux)\] (.*)$")
_PLATFORMS = {"win32": "windows", "darwin": "macos", "linux": "linux"}
_OWNER_ONLY = 0o600


def _name(line: str) -> str | None:
    found = _ASSIGNMENT.match(line)
    return found[1] if found else None


def lines_for(example: Path, platform: str) -> list[str]:
    lines: list[str] = []
    for line in example.read_text(encoding="utf-8-sig").splitlines():
        only = _ONLY_ON.match(line)
        if only and only[1] != platform:
            continue
        line = only[2] if only else line
        if line or (lines and lines[-1]):
            lines.append(line)
    return lines


def _owner_only(path: str, flags: int) -> int:
    return os.open(path, flags, _OWNER_ONLY)


def create(example: Path, target: Path, platform: str) -> None:
    with open(target, "x", encoding="utf-8", newline="", opener=_owner_only) as out:
        out.write("".join(f"{line}\n" for line in lines_for(example, platform)))


def add_missing(example: Path, target: Path, platform: str) -> list[str]:
    with target.open(encoding="utf-8-sig", newline="") as existing:
        current = existing.read()
    present = {name for line in current.splitlines() if (name := _name(line)) is not None}
    missing = [
        line for line in lines_for(example, platform) if (name := _name(line)) is not None and name not in present
    ]
    if missing:
        newline = "\r\n" if "\r\n" in current else "\n"
        lead = newline if current and not current.endswith(("\n", "\r")) else ""
        with target.open("a", encoding="utf-8", newline="") as out:
            out.write(lead + newline.join(missing) + newline)
    return [_name(line) for line in missing]


def tighten(target: Path) -> bool:
    if os.name != "posix" or not target.stat().st_mode & 0o077:
        return False
    target.chmod(_OWNER_ONLY)
    return not target.stat().st_mode & 0o077


def main() -> None:
    example, target = Path(sys.argv[1]), Path(sys.argv[2])
    if sys.platform not in _PLATFORMS:
        sys.exit(f"不支援的系統：{sys.platform}")
    platform = _PLATFORMS[sys.platform]
    if not target.exists():
        create(example, target, platform)
        print(f"已依 {example} 建立 {target}，可依需要修改")
        return
    for name in add_missing(example, target, platform):
        print(f"{target} 缺少 {name}，已依 {example} 的預設值補上")
    if tighten(target):
        print(f"已把 {target} 改成只有你的帳號能讀寫")


if __name__ == "__main__":
    main()
