"""CI splits the browser suite by file name, so no test file may fall between parts (0131)."""

import re
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_every_test_file_belongs_to_exactly_one_browser_part():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "pytest -q -m browser tests/test_[${{ matrix.part }}]*.py" in workflow
    (matrix,) = re.findall(r"^ +part: \[(.+)\]$", workflow, re.MULTILINE)
    parts = re.findall(r"'([^']+)'", matrix)
    assert len(parts) > 1
    # Pytest collects both of its default names, at any depth.
    files = {*(ROOT / "tests").rglob("test_*.py"), *(ROOT / "tests").rglob("*_test.py")}
    assert files
    for path in files:
        name = path.relative_to(ROOT / "tests").as_posix()
        # The shell's * stops at a folder, unlike fnmatch's.
        owners = [
            part for part in parts if "/" not in name and fnmatchcase(name, f"test_[{part}]*.py")
        ]
        assert len(owners) == 1, f"{name} runs in browser parts {owners}"
