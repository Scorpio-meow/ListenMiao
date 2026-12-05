import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("index.html", "404.html")
BASE_URL = "https://example.test/listenmiao"
EMPTY_LIST = re.compile(r"(<ol\b[^>]*\bdata-changelog\b[^>]*>)(</ol>)")


def _copied_pages(folder: Path) -> list[Path]:
    return [Path(shutil.copyfile(ROOT / "site" / name, folder / name)) for name in PAGES]


def _stamp(pages: list[Path]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "site" / "tools" / "stamp_release.py"),
            "--pyproject",
            str(ROOT / "pyproject.toml"),
            "--changelog",
            str(ROOT / "CHANGELOG.md"),
            "--base-url",
            BASE_URL,
            *map(str, pages),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def test_the_site_pages_are_stamped_with_the_version_and_the_recent_releases(tmp_path):
    pages = _copied_pages(tmp_path)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

    result = _stamp(pages)

    assert result.returncode == 0, result.stderr
    index, missing = (page.read_text(encoding="utf-8") for page in pages)
    assert f'data-release="version">v{version}</span>' in index
    assert f'data-release="version">v{version}</span>' in missing
    assert re.search(rf"<ol\b[^>]*\bdata-changelog\b[^>]*><li><a [^>]*><b>v{re.escape(version)}</b>", index)
    assert f'<base href="{BASE_URL}/" data-absolute>' in missing


def test_a_recent_releases_list_that_cannot_be_filled_stops_the_deploy(tmp_path):
    pages = _copied_pages(tmp_path)
    reformatted, count = EMPTY_LIST.subn(r"\1\n\2", pages[0].read_text(encoding="utf-8"))
    assert count == 1
    pages[0].write_text(reformatted, encoding="utf-8")

    result = _stamp(pages)

    assert result.returncode != 0
    assert "data-changelog" in result.stderr
    assert "data-release" not in result.stderr
