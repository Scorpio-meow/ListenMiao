import importlib.util
import json
import re
import sys
import tomllib
import zipfile
from datetime import date
from pathlib import Path

import yaml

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


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _step(workflow: str, job: str, action: str) -> dict:
    steps = _workflow(workflow)["jobs"][job]["steps"]
    return next(step["with"] for step in steps if step.get("uses", "").startswith(f"{action}@"))


def _dockerfile_steps() -> list[str]:
    joined = re.sub(r"\s*\\\n\s*", " ", (ROOT / "Dockerfile").read_text(encoding="utf-8"))
    return [line for line in joined.splitlines() if line]


def test_the_image_gets_debian_updates_and_the_library_torch_needs():
    apt = next(step for step in _dockerfile_steps() if "apt-get" in step)
    order = [apt.index(part) for part in ("apt-get update", "apt-get upgrade -y", "apt-get install -y")]
    assert order == sorted(order)
    assert "libatomic1" in apt.split()
    build = _step("release.yml", "docker", "docker/build-push-action")
    assert build["no-cache"] is True


def test_the_image_leaves_out_uv_and_pip():
    steps = _dockerfile_steps()
    assert not [step for step in steps if step.startswith("COPY --from=uv")]
    assert any(step.startswith("RUN --mount=from=uv,") and " uv sync " in step for step in steps)
    assert any("pip uninstall -y" in step for step in steps)


def test_the_image_build_fails_when_its_packages_cannot_be_loaded():
    steps = _dockerfile_steps()
    after = steps[steps.index("USER asr") :]
    check = next(step for step in after if step.startswith("RUN "))
    assert "import torch" in check
    assert "from optimum.intel import OVModelForSpeechSeq2Seq" in check


def test_only_the_cpu_image_is_published_as_latest_and_every_image_has_an_sbom():
    flavor = _step("release.yml", "docker", "docker/metadata-action")["flavor"]
    newest = "steps.newest.outputs.newest"
    assert flavor == f"latest=${{{{ matrix.variant == 'cpu' && {newest} == 'true' && 'auto' || 'false' }}}}"
    assert _step("release.yml", "docker", "docker/build-push-action")["sbom"] is True


def test_nothing_is_published_until_ci_passed_on_main_and_the_release_archive_loads():
    jobs = _workflow("release.yml")["jobs"]
    assert jobs["publish"]["needs"] == jobs["docker"]["needs"] == "smoke"
    runs = [step["run"] for step in jobs["smoke"]["steps"] if "run" in step]
    assert '--workflow ci.yml --branch main --event push --commit "$(git rev-parse HEAD)"' in runs[0]
    assert 'if [ "$result" != success ]; then' in runs[0] and "exit 1" in runs[0]
    assert any("import app.main" in run for run in runs)


def test_the_site_is_tested_before_it_goes_live_because_ci_skips_it():
    assert _workflow("ci.yml")[True]["push"]["paths"] == ["**", "!site/**", "site/tools/**"]
    runs = [step["run"] for step in _workflow("pages.yml")["jobs"]["build"]["steps"] if "run" in step]
    assert "pytest tests/test_site_tools.py" in runs[0]


def test_a_failed_release_does_not_deploy_the_site_again():
    jobs = _workflow("pages.yml")["jobs"]
    succeeded = "github.event.workflow_run.conclusion == 'success'"
    assert jobs["build"]["if"] == f"github.event_name != 'workflow_run' || {succeeded}"
    assert jobs["deploy"]["needs"] == "build"


def test_script_syntax_is_checked_on_every_system_that_runs_the_tests():
    steps = {step["if"]: step["run"] for step in _workflow("ci.yml")["jobs"]["test"]["steps"] if "if" in step}
    assert "scripts/*.sh" in steps["runner.os != 'Windows'"]
    assert "*.ps1" in steps["runner.os == 'Windows'"]


def test_the_newest_release_is_picked_by_number_and_other_tags_are_ignored():
    is_newest = _release_tool().is_newest
    tags = ["v0.7.9", "v0.7.30", "v0.7.29", "v0.10.0-rc1", "nightly"]
    assert is_newest("v0.7.30", tags)
    assert not is_newest("v0.7.29", tags)
    assert not is_newest("v0.7.9", tags)
    assert is_newest("v0.10.0", [*tags, "v0.10.0", "v0.9.12"])


def test_rerunning_an_older_release_only_updates_its_own_image_tags_and_release():
    jobs = _workflow("release.yml")["jobs"]
    for job in ("publish", "docker"):
        step = next(step for step in jobs[job]["steps"] if step.get("id") == "newest")
        assert 'newest="$(python3 tools/release.py newest "$GITHUB_REF_NAME")"' in step["run"]
    create = next(step for step in jobs["publish"]["steps"] if "gh release create" in step.get("run", ""))
    assert create["run"].endswith('--latest="$NEWEST"')
    assert create["env"]["NEWEST"] == "${{ steps.newest.outputs.newest }}"
    tags = _step("release.yml", "docker", "docker/metadata-action")["tags"].splitlines()
    assert tags == [
        "type=semver,pattern={{version}},suffix=-${{ matrix.variant }}",
        "type=raw,value=${{ matrix.variant }},enable=${{ steps.newest.outputs.newest }}",
    ]


def test_the_audit_runs_every_day():
    schedule = _workflow("audit.yml")[True]["schedule"]
    assert [entry["cron"].split()[2:] for entry in schedule] == [["*", "*", "*"]]


def test_every_ignored_advisory_has_an_id_a_reason_and_an_expiry():
    ignored = tomllib.loads((ROOT / "osv-scanner.toml").read_text(encoding="utf-8"))
    assert list(ignored) == ["IgnoredVulns"]
    assert ignored["IgnoredVulns"]
    for entry in ignored["IgnoredVulns"]:
        assert set(entry) == {"id", "reason", "effectiveUntil"}
        assert entry["id"].strip()
        assert entry["reason"].strip()
        assert isinstance(entry["effectiveUntil"], date)


def test_the_image_scan_ignores_only_what_the_lockfile_scan_explains():
    scan = _step("audit.yml", "image-scan", "aquasecurity/trivy-action")
    ignored = yaml.safe_load((ROOT / scan["trivyignores"]).read_text(encoding="utf-8"))
    explained = tomllib.loads((ROOT / "osv-scanner.toml").read_text(encoding="utf-8"))["IgnoredVulns"]
    expiry = {entry["id"]: entry["effectiveUntil"] for entry in explained}
    assert list(ignored) == ["vulnerabilities"]
    for entry in ignored["vulnerabilities"]:
        assert set(entry) == {"id", "purls", "expired_at", "statement"}
        advisory = re.search(r"GHSA(?:-[a-z0-9]{4}){3}", entry["statement"])[0]
        assert entry["expired_at"] == expiry[advisory]


def test_the_ignored_advisories_stay_out_of_the_release():
    listed = (ROOT / "release-files.txt").read_text(encoding="utf-8").split()
    assert not {"osv-scanner.toml", ".trivyignore.yaml"} & set(listed)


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
        "gh skill install Scorpio-meow/ListenMiao listenmiao --pin v0.8.0\n"
        "git clone --branch v0.7.8 https://github.com/Scorpio-meow/ListenMiao.git",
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
        "docs/cli.md 指向 v0.7.8",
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
