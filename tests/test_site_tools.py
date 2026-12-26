import json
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
HOME = "index.html"
WATCH = "film/index.html"
CHAPTER_TITLE = re.compile(r'<span class="chap__title">([^<]+)</span>')
FILM_SOURCE = re.compile(r'(<video src=")[^"]+("[^>]*\bdata-film-video\b)')
FILM_LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def _copied_pages(folder: Path) -> list[Path]:
    return [Path(shutil.copyfile(ROOT / "site" / name, folder / name)) for name in PAGES]


def _run_tool(tool: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "site" / "tools" / tool), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        cwd=ROOT,
    )


def _stamp(pages: list[Path]) -> subprocess.CompletedProcess[str]:
    return _run_tool(
        "stamp_release.py",
        "--pyproject",
        str(ROOT / "pyproject.toml"),
        "--changelog",
        str(ROOT / "CHANGELOG.md"),
        "--base-url",
        BASE_URL,
        *map(str, pages),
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


def _copied_site(folder: Path) -> Path:
    return Path(shutil.copytree(ROOT / "site", folder / "site", ignore=shutil.ignore_patterns("tools")))


def _stamp_film(site: Path) -> subprocess.CompletedProcess[str]:
    return _run_tool(
        "stamp_film.py",
        "--root",
        str(site),
        "--source",
        str(ROOT / "site"),
        "--base-url",
        BASE_URL,
        "--home",
        HOME,
        "--watch",
        WATCH,
    )


def test_the_film_page_gets_a_video_object_whose_chapters_link_back_to_the_page(tmp_path):
    site = _copied_site(tmp_path)
    titles = CHAPTER_TITLE.findall((site / WATCH).read_text(encoding="utf-8"))

    result = _stamp_film(site)

    assert result.returncode == 0, result.stderr
    watch_url = f"{BASE_URL}/film/"
    assert f"url={watch_url}" in result.stdout.splitlines()
    watch, home = ((site / page).read_text(encoding="utf-8") for page in (WATCH, HOME))
    spoken = r"ListenMiao 介紹影片，(?:\d+ 分 ?)?(?:\d+ 秒)?"
    video = json.loads(FILM_LD.search(watch).group(1))
    assert video["@type"] == "VideoObject"
    assert re.fullmatch(r"PT\d+M\d+S", video["duration"])
    assert [clip["name"] for clip in video["hasPart"]] == titles
    assert all(clip["url"] == f"{watch_url}?t={clip['startOffset']}" for clip in video["hasPart"])
    assert f'<link rel="canonical" href="{watch_url}" data-absolute>' in watch
    assert re.search(r'<span data-film-length="clock">\d+:\d{2}</span>', watch)
    assert all(re.search(rf'<video\b[^>]*\baria-label="{spoken}"', page) for page in (watch, home))


def test_two_pages_that_show_different_films_stop_the_deploy(tmp_path):
    site = _copied_site(tmp_path)
    other = site / "media" / "burned.mp4"
    assert other.is_file()
    home = site / HOME
    swapped, count = FILM_SOURCE.subn(rf"\g<1>media/{other.name}\g<2>", home.read_text(encoding="utf-8"))
    assert count == 1
    home.write_text(swapped, encoding="utf-8")

    result = _stamp_film(site)

    assert result.returncode != 0
    assert "影片檔不同" in result.stderr
