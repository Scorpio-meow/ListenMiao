import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_shell_variables_right_before_non_ascii_text_are_braced():
    unbraced = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*(?=[^\x00-\x7f])")
    found = [
        f"{path.name}:{number}"
        for path in sorted((ROOT / "scripts").glob("*.sh"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if unbraced.search(line)
    ]
    assert found == []
