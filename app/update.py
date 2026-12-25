from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import stat
import sys
import tomllib
import urllib.error
import urllib.request
import zipfile
from http.client import HTTPException
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "listenmiao-manifest.json"
WORK = ".update"
REQUEST = "request.json"
PENDING = "packages-pending"
UNDONE = "rollback-pending"
SKILL = "listenmiao"
_API = "https://api.github.com"
_USER_AGENT = "listenmiao-updater"
_TIMEOUT_SECONDS = 30
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_HOMEPAGE = re.compile(r"https://github\.com/([^/]+/[^/]+?)/?")
_ENV_LINE = re.compile(r"^\s*(ASR_HOST|ASR_PORT)\s*=\s*\"?([^\"#\s]*)\"?")
_ANY_ADDRESS = {"0.0.0.0": "127.0.0.1", "::": "::1"}
_MAC_TORCH_INDEX = "cpu"
_SKILL_FOLDERS = (".claude/skills", ".agents/skills")
_ALWAYS_NEW = ("pyproject.toml", "uv.lock")
_USER_SETTINGS = ("models.json",)
_UNKNOWN_MANIFEST = {"tag": "", "version": "", "files": {}}
_BYTECODE_FOLDER = "__pycache__"
_BYTECODE_SUFFIX = ".pyc"
_WITHOUT_BYTECODE = shutil.ignore_patterns(_BYTECODE_FOLDER, f"*{_BYTECODE_SUFFIX}")
_UPDATER = "update.py"
_ISSUER = "https://token.actions.githubusercontent.com"
_WORKFLOW = ".github/workflows/release.yml"
_STATEMENT = "application/vnd.in-toto+json"
_BUNDLE_LIMIT = 16 * 1024 * 1024
_MANIFEST_LIMIT = 4 * 1024 * 1024
_RELEASE_FILE_LIMIT = 2000
_RELEASE_SIZE_LIMIT = 256 * 1024 * 1024
_SIZE_SHIFT_LIMIT = 28
_GITHUB_HOST = re.compile(r"(?:[a-z0-9-]+\.)*(?:github|githubusercontent)\.com|tmaproduction\.blob\.core\.windows\.net")
_SIGSTORE = re.compile(r"sigstore(?![\w.-])")


class UpdateError(RuntimeError):
    pass


class _Unproven(UpdateError):
    pass


class _NotFound(UpdateError):
    pass


def project(root: Path) -> dict:
    return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))


def current_version(root: Path) -> str:
    return project(root)["project"]["version"]


def version_key(text: str) -> tuple[int, ...]:
    found = _VERSION.fullmatch(text)
    if found is None:
        raise UpdateError(f"看不懂的版本號：{text}")
    return tuple(int(part) for part in found.groups())


def repository(root: Path) -> str:
    urls = project(root)["project"].get("urls")
    if not urls or "Homepage" not in urls:
        raise UpdateError(
            "這個版本的 pyproject.toml 沒有記錄下載位置（0.3.0 以前的版本），請到 GitHub 的 Releases 頁面手動下載新版"
        )
    homepage = urls["Homepage"]
    found = _HOMEPAGE.fullmatch(homepage)
    if found is None:
        raise UpdateError(f"pyproject.toml 的 Homepage 不是 GitHub repo：{homepage}")
    return found[1]


def released(root: Path, version: str) -> str | None:
    changelog = root / "CHANGELOG.md"
    if not changelog.is_file():
        return None
    pattern = rf"^## \[{re.escape(version)}\] - (\d{{4}}-\d{{2}}-\d{{2}})$"
    found = re.search(pattern, changelog.read_text(encoding="utf-8"), re.MULTILINE)
    return found[1] if found else None


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _files(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): digest(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path.name != MANIFEST
    }


def build_manifest(directory: Path, tag: str) -> dict:
    return {"tag": tag, "version": current_version(directory), "files": _files(directory)}


def _check_url(url: str) -> None:
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise UpdateError("GitHub 給的下載網址格式不對") from exc
    if parts.scheme != "https" or not _GITHUB_HOST.fullmatch(parts.hostname or ""):
        raise UpdateError(f"下載網址不是 GitHub 的 https 網址：{url}")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, accept: str):
    _check_url(url)
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": _USER_AGENT})
    try:
        return urllib.request.build_opener(_Redirects).open(request, timeout=_TIMEOUT_SECONDS)
    except urllib.error.HTTPError as exc:
        error = _NotFound if exc.code == 404 else UpdateError
        raise error(f"GitHub 回應 HTTP {exc.code}：{url}") from exc
    except (OSError, ValueError, HTTPException) as exc:
        raise UpdateError(f"連不上 GitHub：{exc}") from exc


def _read_json(url: str, accept: str):
    with _open(url, accept) as response:
        try:
            return json.load(response)
        except (ValueError, OSError, HTTPException) as exc:
            raise UpdateError("GitHub 的回應不完整或格式不對，請稍後再試") from exc


def _api(path: str):
    return _read_json(f"{_API}{path}", "application/vnd.github+json")


def _fetch_manifest(url: str) -> tuple[dict, str]:
    with _open(url, "application/octet-stream") as response:
        try:
            raw = response.read(_MANIFEST_LIMIT)
            manifest = json.loads(raw)
            if not isinstance(manifest["version"], str) or not isinstance(manifest["files"], dict):
                raise ValueError
        except (ValueError, KeyError, TypeError, OSError, HTTPException) as exc:
            raise UpdateError("GitHub 的回應不完整或格式不對，請稍後再試") from exc
    return manifest, hashlib.sha256(raw).hexdigest()


def _download(url: str, target: Path) -> None:
    partial = target.with_name(f"{target.name}.part")
    try:
        with _open(url, "application/octet-stream") as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        partial.replace(target)
    except (OSError, HTTPException) as exc:
        raise UpdateError(f"下載 {url} 失敗：{exc}") from exc
    finally:
        partial.unlink(missing_ok=True)


def _unsnappy(data: bytes) -> bytes:
    try:
        size, shift, at = 0, 0, 0
        while data[at] & 0x80:
            size |= (data[at] & 0x7F) << shift
            shift, at = shift + 7, at + 1
            if shift > _SIZE_SHIFT_LIMIT:
                raise ValueError(shift)
        size |= data[at] << shift
        at += 1
        if size > _BUNDLE_LIMIT:
            raise ValueError(size)
        out = bytearray()
        while at < len(data):
            tag, kind = data[at], data[at] & 3
            at += 1
            if kind == 0:
                length = tag >> 2
                if length >= 60:
                    width = length - 59
                    length = int.from_bytes(data[at : at + width], "little")
                    at += width
                out += data[at : at + length + 1]
                at += length + 1
                continue
            if kind == 1:
                length, offset = 4 + ((tag >> 2) & 7), (tag >> 5) << 8 | data[at]
                at += 1
            else:
                width = 2 if kind == 2 else 4
                length, offset = (tag >> 2) + 1, int.from_bytes(data[at : at + width], "little")
                at += width
            if not 0 < offset <= len(out) or len(out) + length > size:
                raise ValueError(offset)
            for _ in range(length):
                out.append(out[-offset])
        if len(out) != size:
            raise ValueError(len(out))
    except (IndexError, ValueError) as exc:
        raise UpdateError("GitHub 給的來源證明格式不對") from exc
    return bytes(out)


def _bundles(repo: str, sha256: str) -> list[bytes]:
    try:
        found = _api(f"/repos/{repo}/attestations/sha256:{sha256}").get("attestations", [])
    except _NotFound:
        return []
    bundles = []
    for item in found:
        if item.get("bundle"):
            bundles.append(json.dumps(item["bundle"]).encode())
        elif item.get("bundle_url"):
            try:
                with _open(item["bundle_url"], "application/octet-stream") as response:
                    stored = response.read(_BUNDLE_LIMIT)
            except (OSError, HTTPException) as exc:
                raise UpdateError(f"下載來源證明失敗：{exc}") from exc
            bundles.append(_unsnappy(stored))
    return bundles


def _provenance(repo: str, sha256: str, identity: str) -> None:
    from sigstore.errors import Error
    from sigstore.models import Bundle
    from sigstore.verify import Verifier
    from sigstore.verify.policy import Identity

    bundles = _bundles(repo, sha256)
    if not bundles:
        raise _Unproven("GitHub 上找不到它的來源證明")
    try:
        verifier = Verifier.production()
    except (Error, OSError) as exc:
        raise UpdateError(f"無法更新 Sigstore 的信任資料（{exc}）") from exc
    policy = Identity(identity=identity, issuer=_ISSUER)
    reasons = []
    for raw in bundles:
        try:
            kind, payload = verifier.verify_dsse(Bundle.from_json(raw), policy)
            subjects = json.loads(payload)["subject"] if kind == _STATEMENT else []
            matched = any(subject["digest"].get("sha256") == sha256 for subject in subjects)
        except Exception as exc:
            reasons.append(str(exc).partition("\n")[0])
            continue
        if matched:
            return
        reasons.append("證明的對象不是這個檔案")
    raise _Unproven(f"來源證明不是 {identity} 替這個檔案簽發的：{'；'.join(dict.fromkeys(reasons))}")


def _built_by(repo: str, tag: str) -> str:
    return f"https://github.com/{repo}/{_WORKFLOW}@refs/tags/{tag}"


def _attested(root: Path, path: Path, name: str, repo: str, tag: str) -> None:
    installed = importlib.util.find_spec("sigstore") is not None
    if not installed and not any(_SIGSTORE.match(item) for item in project(root)["project"]["dependencies"]):
        print(
            f"警告：目前裝的版本還沒有 sigstore，這次沒辦法驗證 {name} 的來源證明；更新完成後，之後的每次更新都會驗證",
            file=sys.stderr,
        )
        return
    try:
        if not installed:
            raise UpdateError("找不到 sigstore，請重跑安裝腳本")
        _provenance(repo, digest(path), _built_by(repo, tag))
    except (UpdateError, ImportError) as exc:
        path.unlink()
        raise UpdateError(f"沒辦法確認 {name} 是 {repo} 的發布流程建置的，沒有更動任何檔案：{exc}") from exc


def _release(data: dict) -> dict:
    tag = data["tag_name"]
    return {
        "tag": tag,
        "version": tag.removeprefix("v"),
        "published": data["published_at"][:10],
        "url": data["html_url"],
        "assets": {asset["name"]: asset["browser_download_url"] for asset in data["assets"]},
    }


def latest_release(repo: str) -> dict:
    try:
        return _release(_api(f"/repos/{repo}/releases/latest"))
    except _NotFound as exc:
        raise UpdateError(f"GitHub 上的 {repo} 還沒有發布任何正式版") from exc


def all_releases(repo: str) -> list[dict]:
    found, page = [], 1
    while batch := _api(f"/repos/{repo}/releases?per_page=100&page={page}"):
        found.extend(_release(item) for item in batch if not item["draft"])
        page += 1
    return found


def check(root: Path) -> dict:
    current = current_version(root)
    newest = latest_release(repository(root))
    return {
        "current": current,
        "latest": newest["version"],
        "newer": version_key(newest["version"]) > version_key(current),
        "published": newest["published"],
        "url": newest["url"],
    }


def how_to_update(root: Path, updatable: bool) -> str | None:
    if (root / ".git").exists():
        return "這份 ListenMiao 是用 git 取得的：關閉服務後在專案資料夾執行 git pull，再照 docs/deployment.md 的「更新版本」重裝套件"
    if Path("/.dockerenv").exists():
        return "Docker 版：執行 docker compose pull，再 docker compose up -d --no-build；自己建置的改成 git pull 後 docker compose up -d --build"
    if not updatable:
        return "要從桌面捷徑或 scripts/start 啟動，才能在這裡更新；也可以關閉服務後執行 scripts/update.ps1（Linux、macOS 是 scripts/update.sh）"
    return None


def request_update(root: Path) -> None:
    work = root / WORK
    work.mkdir(exist_ok=True)
    (work / REQUEST).write_text("{}", encoding="utf-8")


def _inside(base: Path, relative: str) -> Path:
    parts = PurePosixPath(relative)
    path = base.joinpath(*parts.parts)
    if (
        "\\" in relative
        or PureWindowsPath(relative).anchor
        or parts.is_absolute()
        or ".." in parts.parts
        or not parts.parts
        or not path.resolve().is_relative_to(base.resolve())
    ):
        raise UpdateError(f"檔案清單裡有不合法的路徑：{relative}")
    return path


class _Digests:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._known: dict[str, str | None] = {}

    def __call__(self, relative: str) -> str | None:
        if relative not in self._known:
            path = _inside(self._root, relative)
            self._known[relative] = digest(path) if path.is_file() else None
        return self._known[relative]


def _proven(repo: str, tag: str, sha256: str) -> bool:
    try:
        _provenance(repo, sha256, _built_by(repo, tag))
    except (_Unproven, ImportError):
        return False
    return True


def _identify(root: Path, repo: str) -> tuple[dict, bool]:
    version = current_version(root)
    local = _Digests(root)
    found = []
    for release in all_releases(repo):
        if MANIFEST not in release["assets"]:
            continue
        manifest, sha256 = _fetch_manifest(release["assets"][MANIFEST])
        if manifest["version"] != version:
            continue
        score = sum(local(relative) == expected for relative, expected in manifest["files"].items())
        found.append((_proven(repo, release["tag"], sha256), score, manifest))
    if not found:
        raise UpdateError(
            f"GitHub 上找不到 {version} 的檔案清單，沒辦法判斷哪些檔案改過；請到 Releases 頁面手動下載新版"
        )
    verified, _, manifest = max(found, key=lambda candidate: candidate[:2])
    return manifest, verified


def installed_manifest(root: Path, repo: str) -> tuple[dict, bool]:
    local = root / MANIFEST
    if local.is_file():
        manifest = json.loads(local.read_text(encoding="utf-8"))
        if manifest["version"] == current_version(root):
            return manifest, True
    return _identify(root, repo)


def _no_steps() -> dict[str, list[str]]:
    return {"add": [], "replace": [], "keep": [], "supersede": [], "delete": [], "changed": []}


def plan(root: Path, old: dict, new: dict) -> dict[str, list[str]]:
    local = _Digests(root)
    steps = _no_steps()
    for relative, expected in new["files"].items():
        found = local(relative)
        if found is None:
            steps["add"].append(relative)
        elif found == expected:
            continue
        elif found == old["files"].get(relative):
            steps["replace"].append(relative)
        elif old["files"].get(relative) != expected:
            steps["supersede" if relative in _ALWAYS_NEW else "keep"].append(relative)
        else:
            steps["changed"].append(relative)
    for relative, expected in old["files"].items():
        found = local(relative)
        if relative not in new["files"] and found is not None:
            steps["delete" if found == expected else "changed"].append(relative)
    return steps


def plan_unverified(root: Path, old: dict, new: dict) -> dict[str, list[str]]:
    local = _Digests(root)
    steps = _no_steps()
    for relative, expected in new["files"].items():
        found = local(relative)
        if found is None:
            steps["add"].append(relative)
        elif found != expected:
            edited = relative in _USER_SETTINGS and found != old["files"].get(relative)
            steps["keep" if edited else "replace"].append(relative)
    return steps


def _place(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f"{target.name}.updating")
    try:
        shutil.copyfile(source, staged)
        if target.exists():
            shutil.copymode(target, staged)
        os.replace(staged, target)
    except OSError:
        with contextlib.suppress(OSError):
            staged.chmod(stat.S_IREAD | stat.S_IWRITE)
            staged.unlink()
        raise


def _remove(root: Path, relative: str) -> None:
    path = _inside(root, relative)
    path.unlink(missing_ok=True)
    parent = path.parent
    while parent != root and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent


def _extract(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if len(entries) > _RELEASE_FILE_LIMIT or sum(entry.file_size for entry in entries) > _RELEASE_SIZE_LIMIT:
            raise UpdateError("下載的壓縮檔裡的檔案太多或太大，沒有解壓縮")
        names = [entry.filename for entry in entries if not entry.is_dir()]
        tops = {name.split("/", 1)[0] for name in names}
        if len(tops) != 1 or any("/" not in name for name in names):
            raise UpdateError("下載的壓縮檔格式不對")
        for name in names:
            destination = _inside(target, name.split("/", 1)[1])
            destination.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(name) as source, destination.open("wb") as out:
                shutil.copyfileobj(source, out)


def _verify(staging: Path, manifest: dict) -> None:
    if _files(staging) != manifest["files"]:
        raise UpdateError("壓縮檔的內容和它的檔案清單不一致")


def service_running(root: Path) -> bool:
    env = root / ".env"
    if not env.is_file():
        return False
    values = dict(
        found.groups() for line in env.read_text(encoding="utf-8-sig").splitlines() if (found := _ENV_LINE.match(line))
    )
    if "ASR_HOST" not in values or not values.get("ASR_PORT", "").isdigit():
        return False
    host = _ANY_ADDRESS.get(values["ASR_HOST"], values["ASR_HOST"])
    try:
        with socket.create_connection((host, int(values["ASR_PORT"])), timeout=1):
            return True
    except OSError:
        return False


def _bytecode(relative: Path) -> bool:
    return _BYTECODE_FOLDER in relative.parts or relative.suffix == _BYTECODE_SUFFIX


def _skill_files(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): digest(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file() and not _bytecode(path.relative_to(directory))
    }


def _shipped_skill(manifest: dict) -> dict[str, str]:
    prefix = f"skills/{SKILL}/"
    return {
        relative.removeprefix(prefix): value
        for relative, value in manifest["files"].items()
        if relative.startswith(prefix)
    }


def _linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _refresh_skills(shipped: dict[str, str], version: str, staging: Path, home: Path) -> list[str]:
    notes = []
    for folder in _SKILL_FOLDERS:
        target = home / folder / SKILL
        if _linked(target) or not (target / "SKILL.md").is_file():
            continue
        if _skill_files(target) != shipped:
            notes.append(f"注意：沒有更新 Skill：{target} 和 {version} 附的版本不同")
            continue
        try:
            shutil.rmtree(target)
            shutil.copytree(staging / "skills" / SKILL, target, ignore=_WITHOUT_BYTECODE)
        except OSError as exc:
            notes.append(f"注意：沒有更新 Skill：{target}（{exc}）")
            continue
        notes.append(f"已更新 Skill：{target}")
    return notes


def apply(root: Path, home: Path, ask) -> dict:
    (root / WORK / REQUEST).unlink(missing_ok=True)
    how = how_to_update(root, True)
    if how is not None:
        raise UpdateError(how)
    if service_running(root):
        raise UpdateError("ListenMiao 還在執行，請先關閉服務再更新")
    if (root / WORK / UNDONE).exists():
        rollback(root)
    repo = repository(root)
    newest = latest_release(repo)
    current = current_version(root)
    if version_key(newest["version"]) <= version_key(current):
        return {"updated": False, "current": current}
    if not ask(current, newest):
        return {"updated": False, "current": current}
    old, verified = installed_manifest(root, repo)
    work = root / WORK
    work.mkdir(exist_ok=True)
    name = f"listenmiao-{newest['version']}.zip"
    if name not in newest["assets"] or f"{name}.sha256" not in newest["assets"]:
        raise UpdateError(f"{newest['tag']} 的發布頁面缺少 {name} 或它的檢查碼")
    archive = work / name
    checksum = work / f"{name}.sha256"
    _download(newest["assets"][name], archive)
    _download(newest["assets"][f"{name}.sha256"], checksum)
    expected = checksum.read_text(encoding="utf-8").split()[0]
    checksum.unlink()
    if digest(archive) != expected:
        archive.unlink()
        raise UpdateError("下載的檔案和檢查碼不符，沒有更動任何檔案；請稍後再試")
    _attested(root, archive, name, repo, newest["tag"])
    staging = work / "new"
    shutil.rmtree(staging, ignore_errors=True)
    _extract(archive, staging)
    archive.unlink()
    new = json.loads((staging / MANIFEST).read_text(encoding="utf-8"))
    _verify(staging, new)
    steps = (plan if verified else plan_unverified)(root, old, new)
    shipped = _shipped_skill(old) if verified else _skill_files(root / "skills" / SKILL)
    backup = work / "backup"
    shutil.rmtree(backup, ignore_errors=True)
    backup.mkdir(parents=True, exist_ok=True)
    for relative in steps["replace"] + steps["supersede"] + steps["delete"]:
        _place(_inside(root, relative), _inside(backup / "files", relative))
    originals = None if verified else work / f"replaced-{current}"
    if originals is not None:
        for relative in steps["replace"]:
            _place(_inside(root, relative), _inside(originals, relative))
    record = {
        "add": steps["add"] + [f"{relative}.old" for relative in steps["supersede"]],
        "replace": steps["replace"] + steps["supersede"],
        "keep": steps["keep"],
        "delete": steps["delete"],
        "manifest": old if verified else _UNKNOWN_MANIFEST,
    }
    (backup / "plan.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    (work / UNDONE).write_text(new["version"], encoding="utf-8")
    try:
        for relative in steps["add"] + steps["replace"]:
            _place(_inside(staging, relative), _inside(root, relative))
        for relative in steps["supersede"]:
            _place(_inside(root, relative), _inside(root, f"{relative}.old"))
            _place(_inside(staging, relative), _inside(root, relative))
        for relative in steps["keep"]:
            _place(_inside(staging, relative), _inside(root, f"{relative}.new"))
        for relative in steps["delete"]:
            _remove(root, relative)
        _place(staging / MANIFEST, root / MANIFEST)
    except OSError as exc:
        rollback(root)
        raise UpdateError(f"換上新版的檔案時出錯，已還原成更新前的檔案：{exc}") from exc
    (work / PENDING).write_text(new["version"], encoding="utf-8")
    (work / UNDONE).unlink()
    skills = _refresh_skills(shipped, current, staging, home)
    shutil.rmtree(staging)
    return {
        "updated": True,
        "current": current,
        "version": new["version"],
        "kept": steps["keep"],
        "superseded": steps["supersede"],
        "changed": steps["changed"],
        "replaced": len(steps["replace"]),
        "originals": originals,
        "skills": skills,
    }


def fetch_updater(root: Path) -> None:
    repo = repository(root)
    newest = latest_release(repo)
    current = current_version(root)
    if version_key(newest["version"]) < version_key(current):
        raise UpdateError(f"GitHub 上最新的正式版 {newest['version']} 比已安裝的 {current} 舊，沒有下載更新程式")
    if _UPDATER not in newest["assets"]:
        raise UpdateError(f"{newest['tag']} 的發布頁面缺少 {_UPDATER}")
    work = root / WORK
    work.mkdir(exist_ok=True)
    target = work / _UPDATER
    target.unlink(missing_ok=True)
    unverified = work / f"{_UPDATER}.unverified"
    _download(newest["assets"][_UPDATER], unverified)
    _attested(root, unverified, _UPDATER, repo, newest["tag"])
    unverified.replace(target)


def rollback(root: Path) -> None:
    backup = root / WORK / "backup"
    if not (backup / "plan.json").is_file():
        raise UpdateError("找不到更新前的備份，沒辦法還原")
    steps = json.loads((backup / "plan.json").read_text(encoding="utf-8"))
    undone = root / WORK / UNDONE
    undone.touch()
    extra = [*steps["add"], *(f"{name}.new" for name in steps["keep"])]
    undo = [(relative, functools.partial(_remove, root, relative)) for relative in extra]
    for relative in steps["replace"] + steps["delete"]:
        undo.append((relative, functools.partial(_place, _inside(backup / "files", relative), _inside(root, relative))))
    manifest = json.dumps(steps["manifest"], ensure_ascii=False)
    undo.append((MANIFEST, functools.partial((root / MANIFEST).write_text, manifest, encoding="utf-8")))
    failed = []
    for relative, restore in undo:
        try:
            restore()
        except OSError as exc:
            failed.append(f"{relative}（{exc}）")
    if failed:
        raise UpdateError(
            f"有 {len(failed)} 個檔案沒辦法還原，請關閉正在使用它們的程式後再還原一次：{'、'.join(failed)}"
        )
    undone.unlink()


def torch_group(root: Path) -> str:
    venv = root / ".venv"
    found = sorted(
        [*venv.glob("Lib/site-packages/torch-*.dist-info"), *venv.glob("lib/python*/site-packages/torch-*.dist-info")]
    )
    if not found:
        raise UpdateError("找不到已安裝的 PyTorch，請重跑安裝腳本")
    installed = found[0].name.removeprefix("torch-").removesuffix(".dist-info")
    label = installed.partition("+")[2] or _MAC_TORCH_INDEX
    config = project(root)["tool"]["uv"]
    indexes = {index["name"]: index["url"].rstrip("/").rsplit("/", 1)[1] for index in config["index"]}
    for source in config["sources"]["torch"]:
        if indexes[source["index"]] == label:
            return source["group"]
    raise UpdateError(f"已安裝的 PyTorch {installed} 不在新版支援的組別裡，請重跑安裝腳本")


def _occupied(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def skill_targets(home: Path) -> list[Path]:
    return [home / folder / SKILL for folder in _SKILL_FOLDERS if not _occupied(home / folder / SKILL)]


def install_skills(root: Path, targets: list[Path]) -> None:
    for target in targets:
        shutil.copytree(root / "skills" / SKILL, target, ignore=_WITHOUT_BYTECODE)


def _confirm(question: str, default: bool) -> bool:
    try:
        answer = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except EOFError:
        return False
    return default if not answer else answer in ("y", "yes")


def _ask_update(current: str, newest: dict) -> bool:
    return _confirm(
        f"要從 {current} 更新到 {newest['version']}（{newest['published']}）嗎？更新內容：{newest['url']}", False
    )


def _run(args: argparse.Namespace) -> None:
    root = args.root.resolve()
    if args.command == "apply":
        result = apply(root, Path.home(), (lambda current, newest: True) if args.yes else _ask_update)
        if not result["updated"]:
            print(f"沒有更新，目前是 {result['current']}")
            return
        print(f"已從 {result['current']} 更新到 {result['version']}")
        if result["originals"] is not None:
            print(
                f"注意：沒辦法驗證 {result['current']} 的檔案清單，分不出哪些檔案是你改過的，"
                f"所以把和新版不同的 {result['replaced']} 個檔案都換成新版，原本的內容另存在 {result['originals']}；"
                "新版不再需要的舊檔案沒有刪除"
            )
        for relative in result["superseded"]:
            print(f"注意：{relative} 改過，但更新一定要用新版的內容，已換成新版；你的版本另存成 {relative}.old")
        for relative in result["kept"]:
            print(f"注意：{relative} 改過，保留你的版本；新版放在 {relative}.new")
        for relative in result["changed"]:
            print(
                f"注意：{relative} 和 {result['current']} 附的內容不同，更新沒有動它；"
                "如果不是你改的，請從新版的 zip 取回這個檔案，zip 裡沒有的話可以刪除"
            )
        for note in result["skills"]:
            print(note)
    elif args.command == "fetch":
        fetch_updater(root)
    elif args.command == "rollback":
        rollback(root)
        print("已還原成更新前的檔案")
    elif args.command == "group":
        print(torch_group(root))
    elif args.command == "skills":
        targets = skill_targets(Path.home())
        if not targets:
            return
        folders = "、".join(str(target) for target in targets)
        if _confirm(f"要安裝 Agent Skill 嗎？會放到 {folders}，讓 Claude Code、Codex 等 AI 工具操作 ListenMiao", True):
            install_skills(root, targets)
            for target in targets:
                print(f"已安裝 Agent Skill：{target}")


def main() -> None:
    parser = argparse.ArgumentParser(description="檢查與套用 ListenMiao 的更新")
    parser.add_argument("--root", type=Path, required=True, help="ListenMiao 的資料夾")
    commands = parser.add_subparsers(dest="command", required=True)
    applying = commands.add_parser("apply", help="下載並套用最新版")
    applying.add_argument("--yes", action="store_true", help="不詢問，直接更新")
    commands.add_parser("fetch", help="下載最新版的更新程式，驗證來源證明後放到 .update/update.py")
    commands.add_parser("rollback", help="還原成上一次更新前的檔案")
    commands.add_parser("group", help="印出已安裝的 PyTorch 對應的套件組別")
    commands.add_parser("skills", help="詢問後把 Agent Skill 裝到 Claude Code 與共用的 Skill 資料夾")
    try:
        _run(parser.parse_args())
    except UpdateError as exc:
        sys.exit(f"更新失敗：{exc}")


if __name__ == "__main__":
    main()
