"""The scheduled job's own script, run with a stand-in for curl (0120)."""

import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "retention-cleanup.yml"
TEXT = WORKFLOW.read_text(encoding="utf8")
HEAD, _, BODY = TEXT.partition("        run: |\n")
SCRIPT = textwrap.dedent(BODY)
KEY = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456"  # Synthetic.
ORIGIN = "https://flowpilot-test.up.railway.app"
STUBS = """
sleep() { :; }
curl() {
  printf '%s\\n' "$*" >> calls.txt
  cat >> stdin.txt
  local n; n=$(wc -l < calls.txt)
  local answer; answer=$(cut -d' ' -f"$((n))" <<< "$ANSWERS")
  [[ "$answer" == lost ]] && return 28
  printf '%s' "$answer"
}
"""


def test_the_workflow_can_do_nothing_else():
    triggers = HEAD.partition("\non:\n")[2].partition("\npermissions:")[0]
    assert re.findall(r"^  (\w+):", triggers, re.M) == ["schedule", "workflow_dispatch"]
    assert "\npermissions: {}\n" in HEAD
    assert "github.ref == 'refs/heads/main'" in HEAD
    assert "uses:" not in TEXT and "${{" not in BODY
    assert "--location" not in BODY and " -L" not in BODY and "--max-redirs 0" in BODY


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="Needs a Linux shell")
@pytest.mark.parametrize(
    ("answers", "code", "calls", "words"),
    [
        ("200", 0, 1, "Finished."),
        ("502 lost 200", 0, 3, "Finished."),
        ("424 424 200", 0, 3, "Finished."),
        ("409 429 200", 0, 3, "Finished."),
        ("401 200", 1, 1, "The key was refused."),
        ("424 424 424 424", 1, 4, "did not finish"),
        ("302 302 302 302", 1, 4, "did not finish"),
    ],
)
def test_the_script_retries_and_fails_visibly(tmp_path, answers, code, calls, words):
    done = _run(tmp_path, ORIGIN, KEY, answers)
    assert done.returncode == code and words in done.stdout
    made = (tmp_path / "calls.txt").read_text().splitlines()
    assert len(made) == calls
    assert all(call.endswith(ORIGIN + "/api/v2/maintenance/cleanup") for call in made)
    assert KEY not in done.stdout + done.stderr + "".join(made)
    sent = (tmp_path / "stdin.txt").read_text().splitlines()
    assert sent == [f"Authorization: Bearer {KEY}"] * calls


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="Needs a Linux shell")
@pytest.mark.parametrize(
    ("origin", "key"),
    [
        ("", KEY),
        (ORIGIN, ""),
        (ORIGIN, KEY + "\nX-Other: 1"),
        ("http://flowpilot-test.up.railway.app", KEY),
        (ORIGIN + ".evil.example", KEY),
        (ORIGIN + "/", KEY),
    ],
)
def test_a_malformed_secret_is_never_sent(tmp_path, origin, key):
    done = _run(tmp_path, origin, key, "200")
    assert done.returncode == 1 and "missing or malformed" in done.stdout
    assert not (tmp_path / "calls.txt").exists()


def _run(folder, origin, key, answers):
    # The options GitHub uses for ``shell: bash``.
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", STUBS + SCRIPT],
        cwd=folder,
        env={"PATH": os.environ["PATH"], "ORIGIN": origin, "KEY": key, "ANSWERS": answers},
        capture_output=True,
        text=True,
        timeout=60,
    )
