import codecs
import os
import sys
from pathlib import Path

import pytest

from app import envfile
from app.envfile import add_missing, create, lines_for, main, tighten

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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 的檔案權限不是用 chmod 管理")
def test_new_env_file_is_readable_only_by_its_owner(tmp_path):
    target = tmp_path / ".env"
    create(EXAMPLE, target, "linux")
    assert target.stat().st_mode & 0o777 == 0o600


def test_new_env_file_is_never_open_to_others_even_for_a_moment(tmp_path, monkeypatch):
    created = []
    real_open = os.open

    def spy(path, flags, mode=0o777, **options):
        if flags & os.O_CREAT:
            created.append((Path(path).name, bool(flags & os.O_EXCL), mode))
        return real_open(path, flags, mode, **options)

    monkeypatch.setattr(envfile.os, "open", spy)
    create(EXAMPLE, tmp_path / ".env", "linux")

    assert created == [(".env", True, 0o600)]


def test_an_existing_env_file_is_not_replaced(tmp_path):
    target = tmp_path / ".env"
    target.write_text("ASR_HOST=0.0.0.0\n", encoding="utf-8")

    with pytest.raises(FileExistsError):
        create(EXAMPLE, target, "linux")
    assert target.read_text(encoding="utf-8") == "ASR_HOST=0.0.0.0\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 的檔案權限不是用 chmod 管理")
def test_tighten_does_not_claim_a_change_the_disk_ignored(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    target.touch()
    target.chmod(0o644)
    monkeypatch.setattr(Path, "chmod", lambda *_: None)
    assert not tighten(target)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 的檔案權限不是用 chmod 管理")
def test_main_tightens_an_existing_env_that_others_can_read(tmp_path, monkeypatch, capsys):
    target = tmp_path / ".env"
    target.write_text("\n".join(lines_for(EXAMPLE, "linux")) + "\n", encoding="utf-8")
    target.chmod(0o644)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", ["envfile", str(EXAMPLE), str(target)])

    main()
    assert target.stat().st_mode & 0o777 == 0o600
    assert "只有你的帳號能讀寫" in capsys.readouterr().out

    main()
    assert capsys.readouterr().out == ""
