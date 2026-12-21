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


def test_install_commands_and_doc_links_point_at_the_current_release():
    assert _release_tool().stale_pins(ROOT) == []


def test_pins_that_lag_behind_or_are_missing_are_reported(tmp_path):
    release = _release_tool()
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nversion = "0.8.0"\n[project.urls]\nHomepage = "https://github.com/Scorpio-meow/ListenMiao"\n',
        encoding="utf-8",
    )
    pages = {
        "README.md": "bunx skills add Scorpio-meow/ListenMiao@v0.8.0 --skill listenmiao -g",
        "docs/cli.md": "bunx skills add Scorpio-meow/ListenMiao@v0.7.9 --skill listenmiao -g\n"
        "gh skill install Scorpio-meow/ListenMiao listenmiao --pin v0.8.0",
        "skills/listenmiao/references/api.md": "<https://raw.githubusercontent.com/Scorpio-meow/ListenMiao/main/docs/openapi.yaml>",
        "skills/listenmiao/references/setup.md": "<https://github.com/Scorpio-meow/ListenMiao/tree/v0.8.0/docs>",
        "site/index.html": "<code>bunx skills add Scorpio-meow/ListenMiao@v0.8.0</code>，"
        '<a href="https://github.com/Scorpio-meow/ListenMiao/tree/v0.8.0">說明</a>見 Scorpio-meow/ListenMiao@v0.8.0。',
    }
    for relative, text in pages.items():
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_text(text, encoding="utf-8")

    assert release.stale_pins(tmp_path) == [
        "docs/cli.md 指向 v0.7.9",
        "skills/listenmiao/references/api.md 沒有指向版本標籤的網址或指令",
    ]


def test_install_scripts_and_the_dockerfile_use_the_same_uv():
    assert _release_tool().uv_mismatches(ROOT) == []


def test_a_uv_version_that_drifts_or_is_missing_is_reported(tmp_path):
    files = {
        "Dockerfile": "FROM ghcr.io/astral-sh/uv:0.13.7@sha256:abc AS uv\n",
        "scripts/install.sh": "curl -LsSf https://astral.sh/uv/0.13.6/install.sh | sh\n",
        "scripts/install.ps1": "\ufeffInvoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression\n",
    }
    for relative, text in files.items():
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_text(text, encoding="utf-8")

    assert _release_tool().uv_mismatches(tmp_path) == [
        "scripts/install.ps1 沒有指定 uv 的版本",
        "Dockerfile 用 uv 0.13.7",
        "scripts/install.sh 用 uv 0.13.6",
    ]
