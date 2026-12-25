import io
import json
import re
import shutil
import sys
import urllib.request
import zipfile
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path

import pytest
from cryptography import x509
from fastapi.testclient import TestClient
from sigstore.errors import TUFError
from sigstore.models import Bundle, InvalidBundle
from sigstore.verify import Verifier

from app import update
from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
REPO = "Scorpio-meow/ListenMiao"
GITHUB_ACTIONS = "https://token.actions.githubusercontent.com"
OIDC_ISSUER = x509.ObjectIdentifier("1.3.6.1.4.1.57264.1.1")
OPEN = update._open
SIGNED: dict[str, list[dict]] = {}
NEW_ZIP = "dist/v0.6.0/listenmiao-0.6.0.zip"

OLD = {
    "app/a.py": "a1",
    "app/gone.py": "gone",
    "app/same.py": "same",
    "models.json": "m1",
    "skills/listenmiao/SKILL.md": "skill 1",
}
NEW = {
    "app/a.py": "a2",
    "app/new.py": "new",
    "app/same.py": "same",
    "models.json": "m2",
    "skills/listenmiao/SKILL.md": "skill 2",
}


def _workflow(tag: str, repo: str = REPO, workflow: str = ".github/workflows/release.yml") -> str:
    return f"https://github.com/{repo}/{workflow}@refs/tags/{tag}"


def _sign(path: Path, tag: str) -> None:
    SIGNED[update.digest(path)] = [
        {
            "identity": _workflow(tag),
            "issuer": GITHUB_ACTIONS,
            "type": "application/vnd.in-toto+json",
            "statement": {
                "_type": "https://in-toto.io/Statement/v1",
                "subject": [{"name": path.name, "digest": {"sha256": update.digest(path)}}],
                "predicateType": "https://slsa.dev/provenance/v1",
            },
        }
    ]


class _Certificate:
    def __init__(self, identity: str, issuer: str) -> None:
        self.extensions = x509.Extensions(
            [
                x509.Extension(
                    x509.SubjectAlternativeName.oid,
                    False,
                    x509.SubjectAlternativeName([x509.UniformResourceIdentifier(identity)]),
                ),
                x509.Extension(OIDC_ISSUER, False, x509.UnrecognizedExtension(OIDC_ISSUER, issuer.encode())),
            ]
        )


class _Verifier:
    def verify_dsse(self, bundle: dict, policy) -> tuple[str, bytes]:
        policy.verify(_Certificate(bundle["identity"], bundle["issuer"]))
        return bundle["type"], json.dumps(bundle["statement"]).encode()


def _bundle(raw: bytes) -> dict:
    found = json.loads(raw)
    if "identity" not in found:
        raise InvalidBundle("not a bundle this verifier understands")
    return found


@pytest.fixture(autouse=True)
def attestations(monkeypatch):
    SIGNED.clear()
    api = update._api
    check_url = update._check_url
    prefix = f"/repos/{REPO}/attestations/sha256:"

    def offline(url: str, accept: str):
        assert url.startswith("file:"), f"測試不能連網：{url}"
        return OPEN(url, accept)

    def github(path: str):
        if not path.startswith(prefix):
            return api(path)
        if path.removeprefix(prefix) not in SIGNED:
            raise update._NotFound(f"GitHub 回應 HTTP 404：{path}")
        return {"attestations": [{"bundle": bundle} for bundle in SIGNED[path.removeprefix(prefix)]]}

    monkeypatch.setattr(update, "_open", offline)
    monkeypatch.setattr(update, "_check_url", lambda url: None if url.startswith("file:") else check_url(url))
    monkeypatch.setattr(update, "_api", github)
    monkeypatch.setattr(Verifier, "production", classmethod(lambda cls, offline=False: _Verifier()))
    monkeypatch.setattr(Bundle, "from_json", classmethod(lambda cls, raw: _bundle(raw)))


def _tree(base: Path, files: dict[str, str], version: str) -> None:
    base.mkdir(parents=True, exist_ok=True)
    (base / "pyproject.toml").write_text(
        re.sub(r'^version = ".*"$', f'version = "{version}"', PYPROJECT, count=1, flags=re.MULTILINE),
        encoding="utf-8",
    )
    for relative, text in files.items():
        path = base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())


def _publish(tmp_path: Path, tag: str, files: dict[str, str], version: str | None = None) -> dict:
    version = version or tag.removeprefix("v")
    source = tmp_path / "src" / tag
    _tree(source, files, version)
    manifest = update.build_manifest(source, tag)
    (source / update.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    dist = tmp_path / "dist" / tag
    dist.mkdir(parents=True)
    archive = dist / f"listenmiao-{tag.removeprefix('v')}.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                bundle.write(path, f"listenmiao-{tag.removeprefix('v')}/{path.relative_to(source).as_posix()}")
    (dist / f"{archive.name}.sha256").write_text(f"{update.digest(archive)}  {archive.name}\n", encoding="utf-8")
    (dist / update.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    _sign(archive, tag)
    _sign(dist / update.MANIFEST, tag)
    return {
        "tag": tag,
        "version": tag.removeprefix("v"),
        "published": "2026-12-01",
        "url": f"https://github.com/{REPO}/releases/tag/{tag}",
        "assets": {path.name: path.as_uri() for path in dist.iterdir()},
    }


def _install(tmp_path: Path, tag: str) -> Path:
    target = tmp_path / "install"
    shutil.copytree(tmp_path / "src" / tag, target)
    return target


def _snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _offer(monkeypatch, newest: dict, every: list[dict]) -> None:
    monkeypatch.setattr(update, "latest_release", lambda repo: newest)
    monkeypatch.setattr(update, "all_releases", lambda repo: every)


def _yes(current, newest) -> bool:
    return True


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 沒有執行權限位元")
def test_replaced_files_keep_their_permissions(tmp_path):
    source = tmp_path / "new.sh"
    source.write_text("echo new", encoding="utf-8")
    source.chmod(0o644)
    target = tmp_path / "scripts" / "start.sh"
    target.parent.mkdir()
    target.write_text("echo old", encoding="utf-8")
    target.chmod(0o755)
    update._place(source, target)
    assert target.read_text(encoding="utf-8") == "echo new"
    assert target.stat().st_mode & 0o777 == 0o755


def test_update_replaces_untouched_files_keeps_edited_ones_and_rolls_back(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    (root / "models.json").write_bytes(b"mine")
    (root / "notes.txt").write_bytes(b"user file")
    before = _snapshot(root)

    result = update.apply(root, tmp_path / "home", _yes)

    assert result["updated"] and result["version"] == "0.6.0"
    assert result["kept"] == ["models.json"]
    assert (root / "app/a.py").read_bytes() == b"a2"
    assert (root / "app/new.py").read_bytes() == b"new"
    assert not (root / "app/gone.py").exists()
    assert (root / "models.json").read_bytes() == b"mine"
    assert (root / "models.json.new").read_bytes() == b"m2"
    assert (root / "notes.txt").read_bytes() == b"user file"
    assert json.loads((root / update.MANIFEST).read_text(encoding="utf-8"))["tag"] == "v0.6.0"

    update.rollback(root)
    after = _snapshot(root)
    after.pop(update.MANIFEST)
    before.pop(update.MANIFEST)
    assert {k: v for k, v in after.items() if not k.startswith(update.WORK)} == before
    assert json.loads((root / update.MANIFEST).read_text(encoding="utf-8"))["tag"] == "v0.5.0"


def test_a_file_only_the_user_changed_is_left_alone_without_a_new_copy(tmp_path):
    root = tmp_path / "install"
    _tree(root, {"same.txt": "edited"}, "0.5.0")
    upstream = {"files": {"same.txt": "a" * 64}}
    assert update.plan(root, upstream, upstream) == {
        "add": [],
        "replace": [],
        "keep": [],
        "supersede": [],
        "delete": [],
        "changed": ["same.txt"],
    }


def test_each_file_lands_in_the_right_step(tmp_path):
    root = tmp_path / "install"
    _tree(root, {"same": "s", "upstream": "u1", "mine": "edited", "gone": "g", "gone-mine": "edited"}, "0.5.0")
    digest = {name: update.digest(root / name) for name in ("same", "upstream", "gone")}
    old = {
        "files": {
            "same": digest["same"],
            "upstream": digest["upstream"],
            "mine": "1" * 64,
            "gone": digest["gone"],
            "gone-mine": "2" * 64,
        }
    }
    new = {"files": {"same": digest["same"], "upstream": "3" * 64, "mine": "4" * 64, "added": "5" * 64}}
    steps = update.plan(root, old, new)
    assert steps == {
        "add": ["added"],
        "replace": ["upstream"],
        "keep": ["mine"],
        "supersede": [],
        "delete": ["gone"],
        "changed": ["gone-mine"],
    }


def test_a_failure_halfway_through_restores_the_old_files(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)
    place = update._place
    failures = []

    def flaky(source, target):
        if target == root / "app" / "a.py" and not failures:
            failures.append(target)
            raise PermissionError("檔案被其他程式鎖住")
        place(source, target)

    monkeypatch.setattr(update, "_place", flaky)
    with pytest.raises(update.UpdateError, match="已還原"):
        update.apply(root, tmp_path / "home", _yes)
    assert failures
    assert {k: v for k, v in _snapshot(root).items() if not k.startswith(update.WORK)} == before
    assert not (root / update.WORK / update.PENDING).exists()


def test_only_an_update_that_replaced_files_leaves_packages_to_install(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    pending = root / update.WORK / update.PENDING

    assert update.apply(root, tmp_path / "home", _yes)["updated"]
    assert pending.is_file()
    assert not (root / update.WORK / update.UNDONE).exists()

    pending.unlink()
    assert not update.apply(root, tmp_path / "home", _yes)["updated"]
    assert not pending.exists()
    assert (root / update.WORK / "backup" / "plan.json").is_file()


def test_an_edited_pyproject_is_replaced_and_the_edited_copy_is_set_aside(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    edited = (root / "pyproject.toml").read_bytes() + b"\n# mine\n"
    (root / "pyproject.toml").write_bytes(edited)
    before = _snapshot(root)

    result = update.apply(root, tmp_path / "home", _yes)

    assert result["superseded"] == ["pyproject.toml"] and result["kept"] == []
    assert update.current_version(root) == "0.6.0"
    assert (root / "pyproject.toml.old").read_bytes() == edited
    assert not (root / "pyproject.toml.new").exists()

    update.rollback(root)
    after = _snapshot(root)
    after.pop(update.MANIFEST)
    before.pop(update.MANIFEST)
    assert {k: v for k, v in after.items() if not k.startswith(update.WORK)} == before


def test_an_install_an_older_updater_left_half_updated_can_finish(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.6.0")
    edited = (tmp_path / "src/v0.5.0/pyproject.toml").read_bytes() + b"\n# mine\n"
    (root / "pyproject.toml").write_bytes(edited)

    result = update.apply(root, tmp_path / "home", _yes)

    assert result["updated"] and update.current_version(root) == "0.6.0"
    assert (root / "pyproject.toml.old").read_bytes() == edited


def test_rollback_restores_what_it_can_and_names_what_it_could_not(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)
    update.apply(root, tmp_path / "home", _yes)
    place = update._place

    def locked(source, target):
        if target == root / "app" / "a.py":
            raise PermissionError("檔案被其他程式鎖住")
        place(source, target)

    monkeypatch.setattr(update, "_place", locked)
    with pytest.raises(update.UpdateError, match=r"app/a\.py（.*檔案被其他程式鎖住"):
        update.rollback(root)
    assert (root / "app/a.py").read_bytes() == b"a2"
    assert (root / "app/gone.py").read_bytes() == b"gone"
    assert (root / "models.json").read_bytes() == b"m1"
    assert not (root / "app/new.py").exists()
    assert (root / update.WORK / update.UNDONE).is_file()

    monkeypatch.setattr(update, "_place", place)
    update.rollback(root)
    assert {k: v for k, v in _snapshot(root).items() if not k.startswith(update.WORK)} == before
    assert not (root / update.WORK / update.UNDONE).exists()


def test_an_update_cut_off_while_replacing_files_is_undone_before_the_next_one(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)
    undone = root / update.WORK / update.UNDONE
    place = update._place

    def window_closed(source, target):
        if target == root / "app" / "a.py":
            raise KeyboardInterrupt
        place(source, target)

    monkeypatch.setattr(update, "_place", window_closed)
    with pytest.raises(KeyboardInterrupt):
        update.apply(root, tmp_path / "home", _yes)
    assert undone.is_file()
    assert not (root / update.WORK / update.PENDING).exists()
    assert (root / "app/new.py").exists()

    monkeypatch.setattr(update, "_place", place)
    assert update.apply(root, tmp_path / "home", _yes)["updated"]
    assert not undone.exists()
    assert update.current_version(root) == "0.6.0"

    update.rollback(root)
    assert {k: v for k, v in _snapshot(root).items() if not k.startswith(update.WORK)} == before


def test_a_replacement_that_fails_leaves_no_temporary_file(tmp_path, monkeypatch):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "old.txt").write_bytes(b"old")
    source = tmp_path / "new.txt"
    source.write_bytes(b"new")

    def locked(staged, target):
        raise PermissionError("檔案被其他程式鎖住")

    monkeypatch.setattr(update.os, "replace", locked)
    with pytest.raises(PermissionError):
        update._place(source, folder / "old.txt")
    assert [p.name for p in folder.iterdir()] == ["old.txt"]
    assert (folder / "old.txt").read_bytes() == b"old"


def test_a_bad_checksum_changes_nothing(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    checksum = tmp_path / "dist/v0.6.0/listenmiao-0.6.0.zip.sha256"
    checksum.write_text("0" * 64 + "  listenmiao-0.6.0.zip\n", encoding="utf-8")
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)

    with pytest.raises(update.UpdateError, match="檢查碼不符"):
        update.apply(root, tmp_path / "home", _yes)
    assert {k: v for k, v in _snapshot(root).items() if not k.startswith(update.WORK)} == before


def test_an_attestation_from_this_repos_release_workflow_lets_the_update_through(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    SIGNED[update.digest(tmp_path / NEW_ZIP)].insert(0, {"kind": "release"})
    assert update.apply(root, tmp_path / "home", _yes)["version"] == "0.6.0"


def _snappy(data: bytes) -> bytes:
    out, size = bytearray(), len(data)
    while size >= 0x80:
        out.append(size & 0x7F | 0x80)
        size >>= 7
    out.append(size)
    for start in range(0, len(data), 256):
        chunk = data[start : start + 256]
        out += bytes([60 << 2, len(chunk) - 1]) + chunk
    return bytes(out)


def test_attestations_github_stores_apart_are_downloaded_and_unpacked(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    stored = tmp_path / "bundle.json.sn"
    stored.write_bytes(_snappy(json.dumps(SIGNED[update.digest(tmp_path / NEW_ZIP)][0]).encode()))
    found = {"attestations": [{"bundle": None, "bundle_url": stored.as_uri()}]}
    monkeypatch.setattr(update, "_api", lambda path: found)
    assert update.apply(root, tmp_path / "home", _yes)["updated"]


def test_snappy_copies_are_unpacked_and_broken_data_is_refused():
    assert update._unsnappy(b"\x0f\x08abc\x15\x03\x0a\x0c\x00") == b"abcabcabcabcabc"
    for broken in (b"", b"\x80", b"\x05\x08abc", b"\x0c\x08abc\x15\x09", b"\x83\x80\x80\x80\x80\x00\x08abc"):
        with pytest.raises(update.UpdateError, match="格式不對"):
            update._unsnappy(broken)


def _altered(**changes):
    def alter(monkeypatch, sha256: str) -> None:
        SIGNED[sha256] = [SIGNED[sha256][0] | changes]

    return alter


def _unreachable(path: str):
    raise update.UpdateError("連不上 GitHub：timed out")


def _sigstore_down(cls, offline=False):
    raise TUFError("Failed to refresh TUF metadata")


REFUSED = {
    "older-tag": _altered(identity=_workflow("v0.5.0")),
    "other-workflow": _altered(identity=_workflow("v0.6.0", workflow=".github/workflows/ci.yml")),
    "fork": _altered(identity=_workflow("v0.6.0", repo="someone/ListenMiao")),
    "other-issuer": _altered(issuer="https://accounts.google.com"),
    "other-file": _altered(statement={"subject": [{"name": "listenmiao-0.6.0.zip", "digest": {"sha256": "0" * 64}}]}),
    "not-in-toto": _altered(type="application/json"),
    "missing": lambda monkeypatch, sha256: SIGNED.pop(sha256),
    "empty": lambda monkeypatch, sha256: SIGNED.update({sha256: []}),
    "github-unreachable": lambda monkeypatch, sha256: monkeypatch.setattr(update, "_api", _unreachable),
    "bundle-unreachable": lambda monkeypatch, sha256: monkeypatch.setattr(
        update,
        "_api",
        lambda path: {"attestations": [{"bundle": None, "bundle_url": "file:///missing/bundle.json.sn"}]},
    ),
    "sigstore-unreachable": lambda monkeypatch, sha256: monkeypatch.setattr(
        Verifier, "production", classmethod(_sigstore_down)
    ),
}


@pytest.mark.parametrize("sabotage", REFUSED.values(), ids=REFUSED.keys())
def test_an_update_without_a_matching_attestation_changes_nothing(tmp_path, monkeypatch, sabotage):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)
    sabotage(monkeypatch, update.digest(tmp_path / NEW_ZIP))
    with pytest.raises(update.UpdateError, match=r"沒辦法確認 listenmiao-0\.6\.0\.zip 是 .*，沒有更動任何檔案"):
        update.apply(root, tmp_path / "home", _yes)
    assert _snapshot(root) == before


def _without_sigstore(root: Path) -> None:
    pyproject = root / "pyproject.toml"
    text = re.sub(r'^    "sigstore==.*",\n', "", pyproject.read_text(encoding="utf-8"), flags=re.MULTILINE)
    assert "sigstore" not in text
    pyproject.write_text(text, encoding="utf-8")


def test_an_install_from_before_sigstore_warns_once_and_updates_unverified(tmp_path, monkeypatch, capsys):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    _without_sigstore(root)
    SIGNED.clear()
    monkeypatch.setitem(sys.modules, "sigstore", None)
    assert update.apply(root, tmp_path / "home", _yes)["updated"]
    assert capsys.readouterr().err.count("這次沒辦法驗證 listenmiao-0.6.0.zip 的來源證明") == 1


def test_an_install_that_lists_sigstore_but_cannot_load_it_does_not_update(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)
    monkeypatch.setitem(sys.modules, "sigstore", None)
    with pytest.raises(update.UpdateError, match="找不到 sigstore，請重跑安裝腳本"):
        update.apply(root, tmp_path / "home", _yes)
    assert _snapshot(root) == before


def _release_with_updater(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    release = _publish(tmp_path, "v0.6.0", NEW)
    updater = tmp_path / "dist/v0.6.0/update.py"
    updater.write_bytes(b"print('new updater')")
    release["assets"][updater.name] = updater.as_uri()
    _offer(monkeypatch, release, [release])
    return _install(tmp_path, "v0.6.0"), updater


def test_fetch_puts_the_attested_updater_where_the_update_script_runs_it(tmp_path, monkeypatch):
    root, updater = _release_with_updater(tmp_path, monkeypatch)
    _sign(updater, "v0.6.0")
    update.fetch_updater(root)
    assert _snapshot(root / update.WORK) == {"update.py": b"print('new updater')"}


def test_fetch_refuses_an_attested_updater_older_than_this_install(tmp_path, monkeypatch):
    root, updater = _release_with_updater(tmp_path, monkeypatch)
    _sign(updater, "v0.6.0")
    _tree(root, {}, "0.6.1")
    with pytest.raises(update.UpdateError, match=r"0\.6\.0 比已安裝的 0\.6\.1 舊"):
        update.fetch_updater(root)
    assert not (root / update.WORK).exists()


@pytest.mark.parametrize("tag", ["v0.5.0", None])
def test_fetch_leaves_no_updater_to_run_when_its_attestation_does_not_match(tmp_path, monkeypatch, tag):
    root, updater = _release_with_updater(tmp_path, monkeypatch)
    if tag:
        _sign(updater, tag)
    (root / update.WORK).mkdir()
    (root / update.WORK / "update.py").write_bytes(b"print('older download')")
    with pytest.raises(update.UpdateError, match="沒辦法確認 update.py 是"):
        update.fetch_updater(root)
    assert _snapshot(root / update.WORK) == {}


@pytest.mark.parametrize(
    "relative",
    [
        "..\\..\\x",
        "C:\\Windows\\x",
        "C:x",
        "C:/Windows/x",
        "//server/share/x",
        "/etc/passwd",
        "../x",
        "a/../../x",
        "a\\b",
        "",
    ],
)
def test_paths_that_could_leave_the_folder_are_refused(tmp_path, relative):
    with pytest.raises(update.UpdateError, match="不合法的路徑"):
        update._inside(tmp_path, relative)


def test_a_link_inside_the_folder_cannot_lead_out_of_it(tmp_path):
    base = tmp_path / "install"
    (tmp_path / "elsewhere").mkdir()
    _link(tmp_path / "elsewhere", base / "linked")
    assert update._inside(base, "app/a.py") == base / "app" / "a.py"
    with pytest.raises(update.UpdateError, match="不合法的路徑"):
        update._inside(base, "linked/x")


@pytest.mark.parametrize("limit", ["_RELEASE_FILE_LIMIT", "_RELEASE_SIZE_LIMIT"])
def test_an_archive_with_too_much_in_it_is_refused_before_anything_is_written(tmp_path, monkeypatch, limit):
    archive = tmp_path / "release.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name in ("a", "b", "c"):
            bundle.writestr(f"listenmiao-0.6.0/{name}", b"0" * 1000)
    monkeypatch.setattr(update, limit, {"_RELEASE_FILE_LIMIT": 3, "_RELEASE_SIZE_LIMIT": 3000}[limit])
    update._extract(archive, tmp_path / "fits")
    assert len(list((tmp_path / "fits").iterdir())) == 3
    monkeypatch.setattr(update, limit, getattr(update, limit) - 1)
    with pytest.raises(update.UpdateError, match="太多或太大"):
        update._extract(archive, tmp_path / "refused")
    assert not (tmp_path / "refused").exists()


class _Reply(io.BytesIO):
    msg = "reply"

    def __init__(self, code: int, body: bytes, location: str | None) -> None:
        super().__init__(body)
        self.code = code
        self.headers = Message()
        if location:
            self.headers["Location"] = location

    def info(self) -> Message:
        return self.headers


def _github_redirects_to(monkeypatch, location: str) -> list[str]:
    visited = []

    def https_open(handler, request):
        visited.append(request.full_url)
        return _Reply(302, b"", location) if len(visited) == 1 else _Reply(200, b"asset", None)

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", https_open)
    return visited


ASSET = f"https://github.com/{REPO}/releases/download/v0.6.0/update.py"
STORED = "https://release-assets.githubusercontent.com/github-production-release-asset/1?sig=x"


def test_an_asset_github_redirects_to_its_own_storage_is_downloaded(monkeypatch):
    visited = _github_redirects_to(monkeypatch, STORED)
    with OPEN(ASSET, "application/octet-stream") as response:
        assert response.read() == b"asset"
    assert visited == [ASSET, STORED]


ELSEWHERE = [
    "http://github.com/x",
    "https://example.com/x",
    "https://github.com.example.com/x",
    "https://notgithub.com/x",
    "https://github.com@example.com/x",
    "https://other.blob.core.windows.net/x",
]


@pytest.mark.parametrize("url", ELSEWHERE)
def test_addresses_outside_github_are_never_contacted(monkeypatch, url):
    visited = _github_redirects_to(monkeypatch, url)
    with pytest.raises(update.UpdateError, match="下載網址"):
        OPEN(url, "application/octet-stream")
    assert visited == []
    with pytest.raises(update.UpdateError, match="下載網址"):
        OPEN(ASSET, "application/octet-stream")
    assert visited == [ASSET]


def test_a_malformed_address_is_reported_as_an_update_error(monkeypatch):
    _github_redirects_to(monkeypatch, "https://[github.com/x")
    for url in ("https://[github.com/x", ASSET):
        with pytest.raises(update.UpdateError):
            OPEN(url, "application/octet-stream")


def test_the_place_github_keeps_attestations_is_accepted():
    update._check_url("https://tmaproduction.blob.core.windows.net/attestations/1/2026/12/21/1.json.sn?sig=x")


class _BrokenReply(io.BytesIO):
    def __init__(self, broken: bytes | Exception) -> None:
        super().__init__(broken if isinstance(broken, bytes) else b"")
        self._broken = broken

    def read(self, *size) -> bytes:
        if isinstance(self._broken, Exception):
            raise self._broken
        return super().read(*size)


@pytest.mark.parametrize(
    "broken",
    [b'{"tag_name": "v0', b"\xff\xfe", IncompleteRead(b"{"), TimeoutError("timed out")],
    ids=["cut-off", "not-text", "incomplete", "timeout"],
)
def test_a_broken_answer_from_github_is_reported_plainly(monkeypatch, broken):
    monkeypatch.setattr(update, "_open", lambda url, accept: _BrokenReply(broken))
    for ask in (lambda: update.latest_release(REPO), lambda: update._fetch_manifest("https://github.com/x")):
        with pytest.raises(update.UpdateError, match=r"^GitHub 的回應不完整或格式不對，請稍後再試$"):
            ask()


def test_declining_or_being_current_changes_nothing(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    root = _install(tmp_path, "v0.5.0")
    before = _snapshot(root)
    _offer(monkeypatch, new, [new, old])
    assert not update.apply(root, tmp_path / "home", lambda current, newest: False)["updated"]
    _offer(monkeypatch, old, [old])
    assert not update.apply(root, tmp_path / "home", _yes)["updated"]
    assert _snapshot(root) == before


def test_an_install_without_a_manifest_is_matched_to_the_closest_release(tmp_path, monkeypatch):
    first = _publish(tmp_path, "v0.1.0", {"app/a.py": "a0", "app/b.py": "b"}, version="0.1.0")
    second = _publish(tmp_path, "v0.1.1", {"app/a.py": "a1", "app/b.py": "b"}, version="0.1.0")
    later = _publish(tmp_path, "v0.2.0", {"app/a.py": "a2", "app/b.py": "b"})
    without_a_list = {**first, "tag": "v0.0.9", "assets": {}}
    _offer(monkeypatch, later, [later, second, first, without_a_list])
    root = _install(tmp_path, "v0.1.1")
    (root / update.MANIFEST).unlink()
    manifest, verified = update.installed_manifest(root, REPO)
    assert (manifest["tag"], verified) == ("v0.1.1", True)


def _forged(tmp_path: Path, tag: str, change) -> None:
    path = tmp_path / "dist" / tag / update.MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    change(manifest["files"])
    path.write_text(json.dumps(manifest), encoding="utf-8")


def _install_without_a_manifest(tmp_path: Path, monkeypatch) -> Path:
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    (root / update.MANIFEST).unlink()
    return root


def test_a_forged_list_of_the_old_files_neither_deletes_files_nor_hides_an_update(tmp_path, monkeypatch):
    root = _install_without_a_manifest(tmp_path, monkeypatch)
    (root / "notes.txt").write_bytes(b"user file")
    (root / "app/same.py").write_bytes(b"mine")
    before = _snapshot(root)

    def forge(files: dict[str, str]) -> None:
        files["notes.txt"] = update.digest(root / "notes.txt")
        files["app/a.py"] = "0" * 64
        files["app/same.py"] = update.digest(tmp_path / "src/v0.6.0/app/same.py")

    _forged(tmp_path, "v0.5.0", forge)
    result = update.apply(root, tmp_path / "home", _yes)

    assert (root / "notes.txt").read_bytes() == b"user file"
    assert (root / "app/gone.py").read_bytes() == b"gone"
    assert (root / "app/a.py").read_bytes() == b"a2"
    assert (root / "app/same.py").read_bytes() == b"same"
    assert (root / "models.json").read_bytes() == b"m2"
    assert result["kept"] == result["superseded"] == result["changed"] == []
    originals = _snapshot(root / update.WORK / "replaced-0.5.0")
    assert result["originals"] == root / update.WORK / "replaced-0.5.0"
    assert result["replaced"] == len(originals)
    assert originals["app/a.py"] == b"a1"
    assert originals["app/same.py"] == b"mine"

    update.rollback(root)
    after = _snapshot(root)
    after.pop(update.MANIFEST)
    assert {k: v for k, v in after.items() if not k.startswith(update.WORK)} == before
    assert update.installed_manifest(root, REPO)[1] is False


UNVERIFIABLE = {
    "from before attestations": lambda monkeypatch, sha256: SIGNED.pop(sha256),
    "signed for another tag": lambda monkeypatch, sha256: SIGNED.update(
        {sha256: [SIGNED[sha256][0] | {"identity": _workflow("v0.4.0")}]}
    ),
    "signed by another workflow": lambda monkeypatch, sha256: SIGNED.update(
        {sha256: [SIGNED[sha256][0] | {"identity": _workflow("v0.5.0", workflow=".github/workflows/ci.yml")}]}
    ),
}


@pytest.mark.parametrize("sabotage", UNVERIFIABLE.values(), ids=UNVERIFIABLE.keys())
def test_without_a_provable_list_everything_is_updated_and_the_users_models_stay(tmp_path, monkeypatch, sabotage):
    root = _install_without_a_manifest(tmp_path, monkeypatch)
    (root / "models.json").write_bytes(b"mine")
    sabotage(monkeypatch, update.digest(tmp_path / "dist/v0.5.0" / update.MANIFEST))

    result = update.apply(root, tmp_path / "home", _yes)

    assert result["originals"] is not None
    assert result["kept"] == ["models.json"]
    assert (root / "models.json").read_bytes() == b"mine"
    assert (root / "models.json.new").read_bytes() == b"m2"
    assert (root / "app/a.py").read_bytes() == b"a2"
    assert (root / "app/new.py").read_bytes() == b"new"
    assert (root / "app/gone.py").is_file()
    assert update.current_version(root) == "0.6.0"


def _github_is_down(monkeypatch) -> None:
    api = update._api

    def busy(path: str):
        if "/attestations/" in path:
            raise update.UpdateError(f"GitHub 回應 HTTP 503：{path}")
        return api(path)

    monkeypatch.setattr(update, "_api", busy)


def _sigstore_is_down(monkeypatch) -> None:
    def unreachable(cls, offline=False):
        raise OSError("connection reset")

    monkeypatch.setattr(Verifier, "production", classmethod(unreachable))


@pytest.mark.parametrize("trouble", [_github_is_down, _sigstore_is_down])
def test_a_list_that_cannot_be_checked_right_now_stops_the_update(tmp_path, monkeypatch, trouble):
    root = _install_without_a_manifest(tmp_path, monkeypatch)
    (root / "app/a.py").write_bytes(b"mine")
    before = _snapshot(root)
    with monkeypatch.context() as patch:
        trouble(patch)
        with pytest.raises(update.UpdateError, match="HTTP 503|Sigstore"):
            update.installed_manifest(root, REPO)
        with pytest.raises(update.UpdateError):
            update.apply(root, tmp_path / "home", _yes)
    assert {k: v for k, v in _snapshot(root).items() if not k.startswith(update.WORK)} == before
    assert update.apply(root, tmp_path / "home", _yes)["kept"] == ["app/a.py"]


def test_a_proven_list_is_used_as_before_when_the_install_has_none(tmp_path, monkeypatch):
    root = _install_without_a_manifest(tmp_path, monkeypatch)
    (root / "app/a.py").write_bytes(b"mine")
    result = update.apply(root, tmp_path / "home", _yes)
    assert result["originals"] is None
    assert result["kept"] == ["app/a.py"]
    assert not (root / "app/gone.py").exists()


def test_a_proven_list_wins_over_a_forged_one_that_matches_better(tmp_path, monkeypatch):
    real = _publish(tmp_path, "v0.5.0", OLD)
    fake = _publish(tmp_path, "v0.5.1", OLD | {"notes.txt": "user file"}, version="0.5.0")
    SIGNED.pop(update.digest(tmp_path / "dist/v0.5.1" / update.MANIFEST))
    root = _install(tmp_path, "v0.5.1")
    (root / update.MANIFEST).unlink()
    _offer(monkeypatch, fake, [fake, real])
    manifest, verified = update.installed_manifest(root, REPO)
    assert (manifest["tag"], verified) == ("v0.5.0", True)


def test_an_unprovable_list_never_removes_a_skill_copy_the_user_changed(tmp_path, monkeypatch):
    root = _install_without_a_manifest(tmp_path, monkeypatch)
    home = tmp_path / "home"
    shutil.copytree(root / "skills/listenmiao", home / ".claude/skills/listenmiao")
    edited = home / ".agents/skills/listenmiao/SKILL.md"
    edited.parent.mkdir(parents=True)
    edited.write_bytes(b"my notes")
    _forged(tmp_path, "v0.5.0", lambda files: files.update({"skills/listenmiao/SKILL.md": update.digest(edited)}))
    update.apply(root, home, _yes)
    assert edited.read_bytes() == b"my notes"
    assert (home / ".claude/skills/listenmiao/SKILL.md").read_bytes() == b"skill 2"


def _printed_by_an_update(root: Path, home: Path, monkeypatch, capsys) -> list[str]:
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(sys, "argv", ["update", "--root", str(root), "apply", "--yes"])
    update.main()
    return capsys.readouterr().out.splitlines()


def test_the_user_is_told_about_files_that_are_neither_the_old_nor_the_new_version(tmp_path, monkeypatch, capsys):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    for name in ("app/same.py", "app/gone.py", "models.json"):
        (root / name).write_bytes(b"changed")

    lines = _printed_by_an_update(root, tmp_path / "home", monkeypatch, capsys)

    assert lines[0] == "已從 0.5.0 更新到 0.6.0"
    assert all(line.startswith("注意：") for line in lines[1:])
    for name, told in (("app/same.py", "更新沒有動它"), ("app/gone.py", "更新沒有動它"), ("models.json", ".new")):
        assert [line for line in lines if line.startswith(f"注意：{name} ") and told in line]
        assert (root / name).read_bytes() == b"changed"
    assert len(lines) == 4


def test_the_user_is_told_when_the_old_list_could_not_be_proven(tmp_path, monkeypatch, capsys):
    root = _install_without_a_manifest(tmp_path, monkeypatch)
    SIGNED.pop(update.digest(tmp_path / "dist/v0.5.0" / update.MANIFEST))
    lines = _printed_by_an_update(root, tmp_path / "home", monkeypatch, capsys)
    assert len(lines) == 2
    assert lines[1].startswith("注意：沒辦法驗證 0.5.0 的檔案清單")
    assert str(root / update.WORK / "replaced-0.5.0") in lines[1]


def test_skill_copies_are_refreshed_only_when_untouched(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    home = tmp_path / "home"
    shutil.copytree(root / "skills/listenmiao", home / ".claude/skills/listenmiao")
    shutil.copytree(root / "skills/listenmiao", home / ".agents/skills/listenmiao")
    (home / ".agents/skills/listenmiao/SKILL.md").write_bytes(b"my notes")

    notes = update.apply(root, home, _yes)["skills"]

    assert (home / ".claude/skills/listenmiao/SKILL.md").read_bytes() == b"skill 2"
    assert (home / ".agents/skills/listenmiao/SKILL.md").read_bytes() == b"my notes"
    assert len(notes) == 2


def _bytecode_in(skill: Path) -> None:
    (skill / "scripts" / "__pycache__").mkdir(parents=True)
    (skill / "scripts" / "__pycache__" / "listenmiao.cpython-312.pyc").write_bytes(b"compiled")
    (skill / "stray.pyc").write_bytes(b"compiled")


def test_bytecode_left_by_running_the_script_does_not_block_skill_updates(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    skill = tmp_path / "home" / ".claude/skills/listenmiao"
    shutil.copytree(root / "skills/listenmiao", skill)
    _bytecode_in(skill)

    notes = update.apply(root, tmp_path / "home", _yes)["skills"]

    assert notes == [f"已更新 Skill：{skill}"]
    assert (skill / "SKILL.md").read_bytes() == b"skill 2"
    assert not (skill / "scripts" / "__pycache__").exists()


def _link(target: Path, link: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_linked_skill_folders_are_left_to_the_copy_they_point_to(tmp_path, monkeypatch):
    old = _publish(tmp_path, "v0.5.0", OLD)
    new = _publish(tmp_path, "v0.6.0", NEW)
    _offer(monkeypatch, new, [new, old])
    root = _install(tmp_path, "v0.5.0")
    home = tmp_path / "home"
    canonical = home / ".agents/skills/listenmiao"
    shutil.copytree(root / "skills/listenmiao", canonical)
    _link(canonical, home / ".claude/skills/listenmiao")

    result = update.apply(root, home, _yes)

    assert result["updated"]
    assert (home / ".claude/skills/listenmiao/SKILL.md").read_bytes() == b"skill 2"
    assert result["skills"] == [f"已更新 Skill：{canonical}"]


def test_new_skill_installs_go_to_the_folders_that_do_not_have_it_yet(tmp_path):
    home = tmp_path / "home"
    (home / ".agents/skills/listenmiao").mkdir(parents=True)
    targets = update.skill_targets(home)
    assert targets == [home / ".claude/skills/listenmiao"]
    update.install_skills(ROOT, targets)
    assert all((target / "SKILL.md").is_file() for target in targets)


def test_new_skill_installs_leave_bytecode_behind(tmp_path):
    root = tmp_path / "root"
    (root / "skills/listenmiao").mkdir(parents=True)
    (root / "skills/listenmiao/SKILL.md").write_bytes(b"skill")
    _bytecode_in(root / "skills/listenmiao")
    target = tmp_path / "home" / ".claude/skills/listenmiao"
    update.install_skills(root, [target])
    assert _snapshot(target) == {"SKILL.md": b"skill"}


def test_without_a_terminal_every_question_is_answered_no(monkeypatch):
    def closed(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert not update._confirm("要安裝 Agent Skill 嗎？", True)
    assert not update._confirm("要更新嗎？", False)


def test_pressing_enter_takes_the_default_answer(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert update._confirm("要安裝嗎？", True)
    assert not update._confirm("要更新嗎？", False)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert not update._confirm("要安裝嗎？", True)


@pytest.mark.parametrize(
    ("installed", "group"),
    [("2.14.1+cpu", "cpu"), ("2.14.1+cu130", "cu130"), ("2.14.1+rocm7.2", "rocm72"), ("2.14.1", "cpu")],
)
def test_torch_group_follows_the_installed_build(tmp_path, installed, group):
    _tree(tmp_path, {}, "0.6.0")
    (tmp_path / ".venv/lib/python3.12/site-packages" / f"torch-{installed}.dist-info").mkdir(parents=True)
    assert update.torch_group(tmp_path) == group


def test_an_unknown_torch_build_is_not_guessed(tmp_path):
    _tree(tmp_path, {}, "0.6.0")
    (tmp_path / ".venv/Lib/site-packages/torch-2.14.1+cu128.dist-info").mkdir(parents=True)
    with pytest.raises(update.UpdateError, match="cu128"):
        update.torch_group(tmp_path)


def test_git_checkouts_and_direct_starts_get_instructions_instead(tmp_path):
    assert update.how_to_update(tmp_path, True) is None
    assert "scripts/start" in update.how_to_update(tmp_path, False)
    (tmp_path / ".git").mkdir()
    assert "git pull" in update.how_to_update(tmp_path, True)


def test_a_repo_without_releases_is_reported_plainly(monkeypatch):
    def missing(url, accept):
        raise update._NotFound(f"GitHub 回應 HTTP 404：{url}")

    monkeypatch.setattr(update, "_open", missing)
    with pytest.raises(update.UpdateError, match="還沒有發布任何正式版"):
        update.latest_release(REPO)


def test_versions_compare_as_numbers_and_release_dates_come_from_the_changelog():
    assert update.version_key("v0.10.0") > update.version_key("0.9.9")
    assert update.released(ROOT, "0.4.0") == "2026-11-08"
    assert update.released(ROOT, "9.9.9") is None
    with pytest.raises(update.UpdateError):
        update.version_key("latest")


def _service(tmp_path: Path) -> TestClient:
    settings = Settings(
        host="127.0.0.1",
        port=7860,
        allowed_hosts=frozenset({"testserver"}),
        access_token=None,
        agent_token=None,
        models_file=ROOT / "models.json",
        data_dir=tmp_path / "data",
        hardware_profile=tmp_path / "data" / "hardware-profile.json",
        max_upload_mb=1,
        max_audio_seconds=60,
        max_queue=1,
        job_ttl_seconds=60,
        max_render_pixels=600_000_000,
        render_timeout_ratio=10.0,
        subtitle_font="Font",
        subtitle_fonts_dir=tmp_path,
        log_level="INFO",
        log_file_mb=1,
        log_file_count=1,
        model_idle_seconds=None,
        watch=None,
    )
    return TestClient(create_app(settings))


def test_update_check_reports_how_to_update_when_started_directly(tmp_path, monkeypatch):
    found = {"current": "0.6.0", "latest": "0.6.1", "newer": True, "published": "2026-12-01", "url": "u"}
    monkeypatch.setattr(update, "ROOT", tmp_path)
    monkeypatch.setattr(update, "check", lambda root: found)
    service = _service(tmp_path)
    body = service.get("/api/update").json()
    assert body == found | {"how": update.how_to_update(tmp_path, False)}
    assert service.post("/api/update").status_code == 409
    assert not (tmp_path / update.WORK / update.REQUEST).exists()


def test_update_request_is_left_for_the_start_script_and_stops_the_service(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "ROOT", tmp_path)
    service = _service(tmp_path)
    stopped = []
    service.app.state.exit_for_update = lambda: stopped.append(True)
    response = service.post("/api/update")
    assert response.status_code == 202
    assert (tmp_path / update.WORK / update.REQUEST).is_file()
    assert stopped == [True]
