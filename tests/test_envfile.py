import codecs
import sys
from pathlib import Path

import pytest

from app.envfile import add_missing, lines_for, main

EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"


def test_missing_variables_are_appended_and_existing_values_kept(tmp_path):
    example = tmp_path / ".env.example"
    example.write_text(
        '# 說明\nASR_HOST=127.0.0.1\nASR_PORT=7860\nASR_SUBTITLE_FONT="Microsoft JhengHei"\nASR_LOG_LEVEL=INFO\n',
        encoding="utf-8",
    )
    target = tmp_path / ".env"
    target.write_text("ASR_HOST=0.0.0.0\n# ASR_PORT=1\nASR_PORT=9000", encoding="utf-8")

    assert add_missing(example, target, "windows") == ["ASR_SUBTITLE_FONT", "ASR_LOG_LEVEL"]
    assert target.read_text(encoding="utf-8") == (
        'ASR_HOST=0.0.0.0\n# ASR_PORT=1\nASR_PORT=9000\nASR_SUBTITLE_FONT="Microsoft JhengHei"\nASR_LOG_LEVEL=INFO\n'
    )
    assert add_missing(example, target, "windows") == []


def test_bom_and_crlf_from_notepad_are_respected(tmp_path):
    example = tmp_path / ".env.example"
    example.write_text("ASR_HOST=127.0.0.1\nASR_LOG_LEVEL=INFO\n", encoding="utf-8")
    target = tmp_path / ".env"
    target.write_bytes(codecs.BOM_UTF8 + b"ASR_HOST=0.0.0.0\r\n")

    assert add_missing(example, target, "windows") == ["ASR_LOG_LEVEL"]
    assert target.read_bytes() == codecs.BOM_UTF8 + b"ASR_HOST=0.0.0.0\r\nASR_LOG_LEVEL=INFO\r\n"


def test_allowed_hosts_is_added_to_an_env_from_an_older_version(tmp_path):
    lines = lines_for(EXAMPLE, "windows")
    target = tmp_path / ".env"
    target.write_text("\n".join(line for line in lines if not line.startswith("ASR_ALLOWED_HOSTS=")) + "\n", "utf-8")

    assert add_missing(EXAMPLE, target, "windows") == ["ASR_ALLOWED_HOSTS"]
    assert target.read_text(encoding="utf-8").endswith("\nASR_ALLOWED_HOSTS=127.0.0.1,localhost\n")


@pytest.mark.parametrize(
    ("platform", "font", "tray"),
    [
        ("windows", 'ASR_SUBTITLE_FONT="Microsoft JhengHei"', ["ASR_TRAY=on"]),
        ("macos", 'ASR_SUBTITLE_FONT="PingFang TC"', []),
        ("linux", 'ASR_SUBTITLE_FONT="Noto Sans CJK TC"', []),
    ],
)
def test_each_system_gets_only_its_own_settings(platform, font, tray):
    lines = lines_for(EXAMPLE, platform)

    assert [line for line in lines if line.startswith("ASR_SUBTITLE_FONT=")] == [font]
    assert [line for line in lines if line.startswith("ASR_TRAY=")] == tray
    assert not [line for line in lines if line.startswith("#[")]
    assert "\n\n\n" not in "\n".join(lines)


@pytest.mark.parametrize(("platform", "added"), [("windows", ["ASR_TRAY"]), ("macos", []), ("linux", [])])
def test_an_env_from_before_the_tray_setting_gets_it_only_on_windows(tmp_path, platform, added):
    target = tmp_path / ".env"
    target.write_text(
        "\n".join(line for line in lines_for(EXAMPLE, platform) if not line.startswith("ASR_TRAY=")) + "\n", "utf-8"
    )

    assert add_missing(EXAMPLE, target, platform) == added


def test_main_creates_the_env_for_the_system_it_runs_on(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "argv", ["envfile", str(EXAMPLE), str(target)])

    main()

    assert target.read_text(encoding="utf-8").splitlines() == lines_for(EXAMPLE, "macos")


def test_main_refuses_a_system_it_has_no_settings_for(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    monkeypatch.setattr(sys, "platform", "freebsd14")
    monkeypatch.setattr(sys, "argv", ["envfile", str(EXAMPLE), str(target)])

    with pytest.raises(SystemExit, match="freebsd14"):
        main()
    assert not target.exists()
