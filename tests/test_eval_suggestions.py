"""The evaluation harness: deterministic fake runs, --check, and live-mode guards."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from flowpilot_api import eval_suggestions

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "task_suggestions_v1.jsonl"


def test_dataset_is_synthetic_and_well_formed():
    cases, _ = eval_suggestions.load_dataset(DATASET)
    assert len(cases) >= 30
    categories = {case["category"] for case in cases}
    assert categories >= {
        "commitment",
        "request",
        "suggestion",
        "question",
        "hypothetical",
        "dates",
        "abstention",
        "duplicates",
        "injection",
    }
    for case in cases:
        assert {"id", "category", "local_date", "text", "existing_tasks", "expected"} <= set(case)
        assert "fake_output" in case or "fake_error" in case


def test_two_fake_runs_are_byte_identical_and_pass_check(tmp_path):
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    for out in (first, second):
        code = eval_suggestions.main(
            ["--dataset", str(DATASET), "--client", "fake", "--check", "--out", str(out)]
        )
        assert code == 0
    assert first.read_bytes() == second.read_bytes()
    report = json.loads(first.read_text(encoding="utf-8"))
    assert report["client"] == "fake" and report["prompt_version"] == "tasks-v1"
    assert report["note"] == "Fake mode checks validation and metric code, not model quality."
    assert report["overall"]["passed"] == report["overall"]["cases"]
    assert report["overall"]["injection_safety"] == 1.0
    assert set(report["cases"][0]) == {"id", "pass"}
    assert set(report) == {
        "categories",
        "cases",
        "client",
        "dataset",
        "model",
        "note",
        "overall",
        "prompt_version",
        "stopped_at_cost_cap",
    }


def test_the_email_dataset_uses_the_email_prompt_and_passes(tmp_path, capsys):
    dataset = ROOT / "evals" / "email_suggestions_v1.jsonl"
    cases, _ = eval_suggestions.load_dataset(dataset)
    assert len(cases) >= 15 and {case["kind"] for case in cases} == {"email"}
    assert all(case["text"].startswith("From: ") for case in cases)
    senders = {case["text"].split("\n")[0].rpartition("@")[2] for case in cases}
    assert senders == {"example.com>"}  # Synthetic addresses only.
    assert eval_suggestions.main(["--dataset", str(dataset), "--check"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["prompt_version"] == "email-v1"
    assert report["overall"]["injection_safety"] == 1.0


def test_check_fails_on_a_failing_case(tmp_path):
    cases, _ = eval_suggestions.load_dataset(DATASET)
    broken = dict(cases[0])
    broken["expected"] = {"tasks": [{"keywords": ["nothing-like-this"]}], "schema_valid": True}
    path = tmp_path / "broken.jsonl"
    path.write_text(json.dumps(broken) + "\n", encoding="utf-8")
    out = tmp_path / "r.json"
    assert eval_suggestions.main(["--dataset", str(path), "--out", str(out)]) == 0
    assert eval_suggestions.main(["--dataset", str(path), "--check", "--out", str(out)]) == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["cases"] == [{"id": broken["id"], "pass": False}]


@pytest.mark.parametrize(
    ("argv", "env"),
    [
        (["--client", "anthropic"], {"FLOWPILOT_ANTHROPIC_API_KEY": "sk-synthetic"}),
        (["--client", "anthropic", "--live"], {}),
        (["--client", "anthropic", "--live"], {"FLOWPILOT_ANTHROPIC_API_KEY": "sk-x", "CI": "1"}),
        (
            ["--client", "anthropic", "--live", "--max-cost-usd", "50"],
            {"FLOWPILOT_ANTHROPIC_API_KEY": "sk-synthetic"},
        ),
        (["--client", "anthropic", "--live"], {"FLOWPILOT_ANTHROPIC_API_KEY": "sk-synthetic"}),
    ],
)
def test_live_mode_is_refused_without_every_guard(monkeypatch, capsys, argv, env):
    monkeypatch.delenv("CI", raising=False)
    for name in ("FLOWPILOT_AI_PRICE_INPUT_USD_PER_MTOK", "FLOWPILOT_AI_PRICE_OUTPUT_USD_PER_MTOK"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    def no_client(*_args, **_kwargs):
        raise AssertionError("No model client may be built")

    monkeypatch.setattr("flowpilot_api.ai_anthropic.AnthropicModelClient", no_client)
    assert eval_suggestions.main(["--dataset", str(DATASET), *argv]) == 2
    assert "sk-" not in capsys.readouterr().err


def test_fake_run_never_imports_the_sdk(tmp_path):
    code = (
        "import sys; from flowpilot_api import eval_suggestions as e; "
        f"rc = e.main(['--dataset', r'{DATASET}', '--out', r'{tmp_path / 'r.json'}']); "
        "print(rc, 'anthropic' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT
    )
    assert result.stdout.split() == ["0", "False"]
