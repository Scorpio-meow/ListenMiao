import importlib.util
import json
import sys
import zipfile
from pathlib import Path

from app import update

ROOT = Path(__file__).resolve().parent.parent


def test_the_example_fonts_dir_exists_and_ships_with_releases():
    example = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    fonts = next(line.split("=", 1)[1] for line in example if line.startswith("ASR_SUBTITLE_FONTS_DIR="))
    shipped = (ROOT / "release-files.txt").read_text(encoding="utf-8").split()

    assert (ROOT / fonts).is_dir()
    assert fonts in shipped


def _release_tool():
    spec = importlib.util.spec_from_file_location("release_tool", ROOT / "tools" / "release.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _zip_files(archive: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(archive) as bundle:
        return {name.split("/", 1)[1]: bundle.read(name) for name in bundle.namelist() if not name.endswith("/")}


def test_a_release_is_one_zip_with_its_file_list_and_checksum(tmp_path):
    tree = tmp_path / "tree"
    (tree / "app").mkdir(parents=True)
    (tree / "app" / "a.py").write_bytes(b"print('a')\n")
    (tree / "skills" / "listenmiao").mkdir(parents=True)
    (tree / "skills" / "listenmiao" / "SKILL.md").write_bytes(b"---\nname: listenmiao\n---\n")
    (tree / "pyproject.toml").write_bytes(b'[project]\nname = "listenmiao"\nversion = "0.7.0"\n')
    out = tmp_path / "dist"

    _release_tool().package(tree, "v0.7.0", out)

    archive = out / "listenmiao-0.7.0.zip"
    assert sorted(path.name for path in out.iterdir()) == [
        "listenmiao-0.7.0.zip",
        "listenmiao-0.7.0.zip.sha256",
        "listenmiao-manifest.json",
    ]
    assert (out / "listenmiao-0.7.0.zip.sha256").read_text(encoding="utf-8").split()[0] == update.digest(archive)
    current = _zip_files(archive)
    assert json.loads(current.pop(update.MANIFEST))["files"].keys() == current.keys()
    assert current["skills/listenmiao/SKILL.md"] == b"---\nname: listenmiao\n---\n"


def test_every_path_in_the_release_list_exists():
    listed = (ROOT / "release-files.txt").read_text(encoding="utf-8").split()
    assert [path for path in listed if not (ROOT / path).exists()] == []
