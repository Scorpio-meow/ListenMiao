import argparse
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from app.update import (  # noqa: E402
    MANIFEST,
    SKILL,
    UpdateError,
    build_manifest,
    current_version,
    digest,
    repository,
    version_key,
)

FILES = REPO / "release-files.txt"
PINNED = (
    "README.md",
    "docs/cli.md",
    f"skills/{SKILL}/references/api.md",
    f"skills/{SKILL}/references/setup.md",
    "site/index.html",
)
UV_PINS = {
    "Dockerfile": r"ghcr\.io/astral-sh/uv:([^@\s]+)",
    "scripts/install.sh": r"astral\.sh/uv/([^/\s]+)/install\.sh",
    "scripts/install.ps1": r"astral\.sh/uv/([^/\s]+)/install\.ps1",
}
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=False)


def _paths(tag: str) -> list[str]:
    wanted = [line.strip() for line in FILES.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [path for path in wanted if _git("cat-file", "-e", f"{tag}:{path}").returncode == 0]


def _zip(tree: Path, manifest_name: str, name: str, tag: str, out: Path) -> None:
    (tree / manifest_name).write_text(
        json.dumps(build_manifest(tree, tag), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    target = out / f"{name}.zip"
    with zipfile.ZipFile(target, "w") as zipped:
        for path in sorted(tree.rglob("*")):
            if path.is_file():
                info = zipfile.ZipInfo(f"{name}/{path.relative_to(tree).as_posix()}", _ZIP_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zipped.writestr(info, path.read_bytes())
    shutil.copyfile(tree / manifest_name, out / manifest_name)
    (out / f"{target.name}.sha256").write_text(f"{digest(target)}  {target.name}\n", encoding="utf-8")


def package(tree: Path, tag: str, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    _zip(tree, MANIFEST, f"{SKILL}-{tag.removeprefix('v')}", tag, out)


def build(tag: str, out: Path) -> None:
    version_key(tag.removeprefix("v"))
    archived = _git("archive", "--format=tar", tag, "--", *_paths(tag))
    if archived.returncode != 0:
        sys.exit(f"git archive {tag} 失敗：{archived.stderr.decode(errors='replace')}")
    with tempfile.TemporaryDirectory() as temp:
        with tarfile.open(fileobj=io.BytesIO(archived.stdout)) as bundle:
            bundle.extractall(temp, filter="data")
        package(Path(temp), tag, out)


def notes(tag: str) -> str:
    version = re.escape(tag.removeprefix("v"))
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(rf"^## \[{version}\][^\n]*\n(.*?)(?=^## \[|^\[)", text, re.MULTILINE | re.DOTALL)
    if found is None:
        sys.exit(f"CHANGELOG.md 沒有 {tag} 的段落")
    return found[1].strip() + "\n"


def pins(text: str, repo: str) -> list[str]:
    pattern = rf"{re.escape(repo)}(?:@|/tree/|/blob/|/)(v\d+(?:\.\d+)+)|--(?:pin|branch) (v\d+(?:\.\d+)+)"
    return [link or flag for link, flag in re.findall(pattern, text)]


def stale_pins(root: Path) -> list[str]:
    repo, expected = repository(root), f"v{current_version(root)}"
    problems = []
    for relative in PINNED:
        found = pins((root / relative).read_text(encoding="utf-8"), repo)
        if not found:
            problems.append(f"{relative} 沒有指向版本標籤的網址或指令")
        problems.extend(f"{relative} 指向 {pin}" for pin in found if pin != expected)
    return problems


def uv_mismatches(root: Path) -> list[str]:
    found = {
        relative: re.findall(pattern, (root / relative).read_text(encoding="utf-8-sig"))
        for relative, pattern in UV_PINS.items()
    }
    problems = [f"{relative} 沒有指定 uv 的版本" for relative, versions in found.items() if not versions]
    if len({version for versions in found.values() for version in versions}) > 1:
        problems.extend(f"{relative} 用 uv {'、'.join(versions)}" for relative, versions in found.items() if versions)
    return problems


def check(tag: str) -> None:
    version = current_version(REPO)
    if tag.removeprefix("v") != version:
        sys.exit(f"tag {tag} 和 pyproject.toml 的版本 {version} 不一致")
    problems = stale_pins(REPO)
    if problems:
        sys.exit(f"這些安裝指令或網址的版本標籤和 pyproject.toml 的版本 v{version} 不一致：{'；'.join(problems)}")
    problems = uv_mismatches(REPO)
    if problems:
        sys.exit(f"Dockerfile 與安裝腳本要用同一版 uv：{'；'.join(problems)}")


def _remote_tags() -> list[str]:
    listed = _git("ls-remote", "--tags", "--refs", "origin")
    if listed.returncode != 0:
        sys.exit(f"git ls-remote 失敗：{listed.stderr.decode(errors='replace')}")
    return [line.split("refs/tags/", 1)[1] for line in listed.stdout.decode().splitlines()]


def is_newest(tag: str, tags: list[str]) -> bool:
    versions = []
    for name in tags:
        with contextlib.suppress(UpdateError):
            versions.append(version_key(name))
    return version_key(tag) >= max(versions)


def main() -> None:
    parser = argparse.ArgumentParser(description="打包 GitHub Release 的附件")
    commands = parser.add_subparsers(dest="command", required=True)
    building = commands.add_parser("build", help="把 tag 的發布檔案打包成 zip，附上檔案清單與 SHA-256")
    building.add_argument("tag")
    building.add_argument("out", type=Path)
    commands.add_parser("notes", help="印出 CHANGELOG 裡這個版本的段落").add_argument("tag")
    commands.add_parser(
        "check",
        help="確認 tag、文件裡安裝指令與網址的版本標籤都和 pyproject.toml 的版本一致，且 Dockerfile 與安裝腳本用同一版 uv",
    ).add_argument("tag")
    commands.add_parser("newest", help="和遠端的標籤比對，tag 是最高的版本時印出 true，否則印出 false").add_argument(
        "tag"
    )
    args = parser.parse_args()
    if args.command == "build":
        build(args.tag, args.out)
    elif args.command == "notes":
        sys.stdout.write(notes(args.tag))
    elif args.command == "newest":
        print("true" if is_newest(args.tag, _remote_tags()) else "false")
    else:
        check(args.tag)


if __name__ == "__main__":
    main()
