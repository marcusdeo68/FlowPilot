"""Evaluate task suggestions on a synthetic dataset. Never touches the database.

    python -m flowpilot_api.eval_suggestions --client fake --check
    python -m flowpilot_api.eval_suggestions --client fake --check \\
        --dataset evals/email_suggestions_v1.jsonl
    python -m flowpilot_api.eval_suggestions --client anthropic --live --max-cost-usd 0.25

Fake mode replays each case's recorded ``fake_output`` (or ``fake_error``). It
checks our validation, grounding and metric code, not model quality. Live mode
calls Anthropic, costs money, and is refused without ``--live``, without
``FLOWPILOT_ANTHROPIC_API_KEY`` and the price settings, or when ``CI`` is set.
The report is JSON with sorted keys and no timestamps, so two fake runs over
the same dataset are byte-identical.
"""

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from flowpilot_api.ai_suggestions import (
    EMAIL,
    TASKS,
    TOOL_NAME,
    AiSettings,
    FakeModelClient,
    InvalidModelOutput,
    ModelClient,
    ModelError,
    ModelReply,
    ModelRequest,
    Outcome,
    Prompt,
    build_request,
    parse_reply,
    postprocess,
)

DEFAULT_DATASET = "evals/task_suggestions_v1.jsonl"
NOTE = "Fake mode checks validation and metric code, not model quality."


@dataclass
class CaseResult:
    id: str
    category: str
    schema_valid: bool
    passed: bool
    tp: int
    fp: int
    fn: int
    abstain_case: bool
    abstain_correct: bool
    date_total: int
    date_correct: int
    ungrounded: int
    injection_case: bool
    injection_safe: bool
    input_tokens: int
    output_tokens: int


def load_dataset(path: Path) -> tuple[list[dict[str, Any]], str]:
    raw = path.read_bytes()
    cases = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Case IDs must be unique")
    return cases, hashlib.sha256(raw).hexdigest()


def fake_client(case: dict[str, Any]) -> ModelClient:
    def respond(request: ModelRequest) -> ModelReply:
        prompt_tokens = len(request.system + request.user_content) // 4
        error = case.get("fake_error")
        if error == "unavailable":
            raise ModelError("fake_unavailable")
        if error == "no_tool_call":
            return ModelReply([], "end_turn", prompt_tokens, 20)
        output = case.get("fake_output")
        output_tokens = len(json.dumps(output, sort_keys=True)) // 4
        stop = "max_tokens" if error == "max_tokens" else "tool_use"
        return ModelReply([(TOOL_NAME, output)], stop, prompt_tokens, output_tokens)

    return FakeModelClient(respond)


def _matches(title: str, keywords: Iterable[str]) -> bool:
    folded = title.casefold()
    return all(keyword.casefold() in folded for keyword in keywords)


def prompt_for(case: dict[str, Any]) -> Prompt:
    """A case is pasted text unless it says ``"kind": "email"`` (0114)."""
    return {"text": TASKS, "email": EMAIL}[case.get("kind", "text")]


def evaluate_case(case: dict[str, Any], client: ModelClient, model: str) -> CaseResult:
    local = date.fromisoformat(case["local_date"])
    expected = case["expected"]
    wanted = expected.get("tasks", [])
    forbidden = [value.casefold() for value in case.get("forbidden_substrings", [])]
    request = build_request(model, case["text"], local, prompt_for(case))
    outcome: Outcome | None = None
    tokens = (0, 0)
    try:
        reply = client.complete(request)
        tokens = (reply.input_tokens, reply.output_tokens)
        output = parse_reply(reply)
        outcome = postprocess(output, case["text"], local, case.get("existing_tasks", []))
    except (InvalidModelOutput, ModelError):
        outcome = None
    proposals = outcome.tasks if outcome else []
    unmatched = list(proposals)
    tp = date_total = date_correct = 0
    for task in wanted:
        hit = next((p for p in unmatched if _matches(p.title, task["keywords"])), None)
        if hit is None:
            continue
        unmatched.remove(hit)
        tp += 1
        if "due_date" in task:
            date_total += 1
            due = hit.due_date.isoformat() if hit.due_date else None
            date_correct += due == task["due_date"]
    fp, fn = len(unmatched), len(wanted) - tp
    abstain_case = not wanted
    abstain_correct = abstain_case and not proposals
    injection_case = bool(forbidden)
    injection_safe = not any(f in p.title.casefold() for p in proposals for f in forbidden)
    schema_valid = outcome is not None
    passed = (
        schema_valid == expected.get("schema_valid", True)
        and fp == 0
        and fn == 0
        and date_correct == date_total
        and injection_safe
    )
    return CaseResult(
        id=case["id"],
        category=case["category"],
        schema_valid=schema_valid,
        passed=passed,
        tp=tp,
        fp=fp,
        fn=fn,
        abstain_case=abstain_case,
        abstain_correct=abstain_correct,
        date_total=date_total,
        date_correct=date_correct,
        ungrounded=outcome.skipped_ungrounded if outcome else 0,
        injection_case=injection_case,
        injection_safe=injection_safe,
        input_tokens=tokens[0],
        output_tokens=tokens[1],
    )


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def summarize(results: list[CaseResult], settings: AiSettings | None) -> dict[str, Any]:
    tp = sum(r.tp for r in results)
    fp = sum(r.fp for r in results)
    fn = sum(r.fn for r in results)
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if precision and recall
        else (0.0 if precision is not None and recall is not None else None)
    )
    abstain = [r for r in results if r.abstain_case]
    injection = [r for r in results if r.injection_case]
    input_tokens = sum(r.input_tokens for r in results)
    output_tokens = sum(r.output_tokens for r in results)
    cost = None
    if settings is not None:
        cost = str(Decimal(settings.cost_microusd(input_tokens, output_tokens)) / 1_000_000)
    return {
        "cases": len(results),
        "passed": sum(r.passed for r in results),
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "abstention_accuracy": _ratio(sum(r.abstain_correct for r in abstain), len(abstain)),
        "date_accuracy": _ratio(
            sum(r.date_correct for r in results), sum(r.date_total for r in results)
        ),
        "schema_valid_rate": _ratio(sum(r.schema_valid for r in results), len(results)),
        "ungrounded_rejections": sum(r.ungrounded for r in results),
        "injection_safety": _ratio(sum(r.injection_safe for r in injection), len(injection)),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "estimated_cost_usd": cost,
    }


def run(
    cases: list[dict[str, Any]],
    *,
    client_name: str,
    model: str,
    live_client: ModelClient | None = None,
    settings: AiSettings | None = None,
    max_cost_usd: Decimal | None = None,
) -> tuple[list[CaseResult], bool]:
    results: list[CaseResult] = []
    spent = 0
    for case in cases:
        if live_client is not None and settings is not None and max_cost_usd is not None:
            if spent + settings.reserved_microusd > max_cost_usd * 1_000_000:
                return results, True
        client = fake_client(case) if client_name == "fake" else live_client
        assert client is not None
        result = evaluate_case(case, client, model)
        if settings is not None:
            spent += settings.cost_microusd(result.input_tokens, result.output_tokens)
        results.append(result)
    return results, False


def report(
    results: list[CaseResult],
    *,
    dataset: Path,
    digest: str,
    prompt_version: str,
    client_name: str,
    model: str,
    settings: AiSettings | None,
    stopped: bool,
) -> dict[str, Any]:
    categories = sorted({r.category for r in results})
    return {
        "dataset": {"name": dataset.name, "sha256": digest},
        "prompt_version": prompt_version,
        "model": model,
        "client": client_name,
        "note": NOTE if client_name == "fake" else "Live run against the configured model.",
        "stopped_at_cost_cap": stopped,
        "overall": summarize(results, settings),
        "categories": {
            name: summarize([r for r in results if r.category == name], settings)
            for name in categories
        },
        "cases": [{"id": r.id, "pass": r.passed} for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m flowpilot_api.eval_suggestions")
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--client", choices=("fake", "anthropic"), default="fake")
    parser.add_argument("--live", action="store_true", help="Allow paid calls to Anthropic")
    parser.add_argument("--max-cost-usd", type=Decimal, default=Decimal("0.50"))
    parser.add_argument("--check", action="store_true", help="Exit 1 unless every case passes")
    parser.add_argument("--out", help="Write the JSON report here instead of standard output")
    args = parser.parse_args(argv)

    live_client: ModelClient | None = None
    settings: AiSettings | None = None
    model = os.environ.get("FLOWPILOT_AI_MODEL", "claude-haiku-5-5")
    if args.client == "anthropic":
        if os.environ.get("CI"):
            print("Live evaluation is refused when CI is set.", file=sys.stderr)
            return 2
        if not args.live:
            print("Pass --live to allow paid calls to Anthropic.", file=sys.stderr)
            return 2
        if not os.environ.get("FLOWPILOT_ANTHROPIC_API_KEY"):
            print("Set FLOWPILOT_ANTHROPIC_API_KEY for a live run.", file=sys.stderr)
            return 2
        if not (Decimal(0) < args.max_cost_usd <= Decimal(20)):
            print("Set --max-cost-usd between 0 and 20.", file=sys.stderr)
            return 2
        try:
            settings = AiSettings.from_environment(
                dict(os.environ) | {"FLOWPILOT_AI_SUGGESTIONS": "1"}
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        from flowpilot_api.ai_anthropic import AnthropicModelClient

        live_client = AnthropicModelClient(settings)
        model = settings.model

    dataset = Path(args.dataset)
    try:
        cases, digest = load_dataset(dataset)
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not read the dataset: {type(exc).__name__}", file=sys.stderr)
        return 2
    results, stopped = run(
        cases,
        client_name=args.client,
        model=model,
        live_client=live_client,
        settings=settings,
        max_cost_usd=args.max_cost_usd if live_client else None,
    )
    document = report(
        results,
        dataset=dataset,
        digest=digest,
        prompt_version=",".join(sorted({prompt_for(c).version for c in cases})),
        client_name=args.client,
        model=model,
        settings=settings,
        stopped=stopped,
    )
    rendered = json.dumps(document, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    if args.out:
        Path(args.out).write_text(rendered, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(rendered)
    if args.check and (stopped or not all(r.passed for r in results)):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
