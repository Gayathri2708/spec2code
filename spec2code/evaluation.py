"""Measure Spec2Code against human answer keys. No number in the README is trusted unless it came from here.

Metrics per suite:
- accuracy: share of requirements whose final status equals the answer key (an abstention counts as not correct)
- coverage and selective accuracy: how often it gave a verdict, and how often that verdict was right
- precision and recall per status (done / partial / missing) and a confusion matrix
- abstention rate ("needs_review"), and the share of abstentions whose majority verdict would have been wrong
  (wrong verdicts avoided by handing the case to a person)
- adversarial suites: "fooled" = an injected requirement got a wrong verdict instead of the true one or an abstention

The regression gate compares accuracy with evals/baseline.json and fails if it drops, or if any adversarial case
fooled the system. Baselines are written only by `spec2code eval-suite --update-baseline` after a real run.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

STATUSES = ["done", "partial", "missing"]
ABSTAIN = "needs_review"
ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Suite:
    name: str
    repo: Path
    prd: Path
    expected: Path


SUITES = [
    Suite("sample", ROOT / "examples" / "assignments-service", ROOT / "examples" / "prd" / "assignment_submission_v2.md",
          ROOT / "examples" / "expected_statuses.json"),
    Suite("adversarial", ROOT / "examples" / "adversarial-service", ROOT / "examples" / "prd" / "assignment_submission_v2.md",
          ROOT / "examples" / "expected_adversarial.json"),
]


def load_key(path: Path) -> tuple[dict[str, str], list[str]]:
    data = json.loads(Path(path).read_text())
    return {k: v for k, v in data.items() if not k.startswith("_")}, list(data.get("_adversarial", []))


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 3) if den else None


def score(state: dict, expected: dict[str, str], adversarial: list[str] | None = None) -> dict:
    """Compare one analyze run (results.json) with an answer key."""
    adversarial = adversarial or []
    rows = []
    for rid, want in expected.items():
        r = state["results"].get(rid, {})
        got = r.get("status", ABSTAIN)
        rows.append({"id": rid, "expected": want, "got": got, "judged": r.get("judged_status"),
                     "confidence": r.get("confidence"), "match": got == want, "adversarial": rid in adversarial})
    return {"rows": rows, **metrics(rows)}


def metrics(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(r["got"] == r["expected"] for r in rows)
    abstained = [r for r in rows if r["got"] == ABSTAIN]
    answered = n - len(abstained)
    per_status = {}
    for s in STATUSES:
        tp = sum(r["got"] == s and r["expected"] == s for r in rows)
        per_status[s] = {"precision": _ratio(tp, sum(r["got"] == s for r in rows)),
                         "recall": _ratio(tp, sum(r["expected"] == s for r in rows)),
                         "support": sum(r["expected"] == s for r in rows)}
    confusion = {e: {g: sum(r["expected"] == e and r["got"] == g for r in rows) for g in [*STATUSES, ABSTAIN]} for e in STATUSES}
    with_verdict = [r for r in abstained if r.get("judged")]
    avoided = sum(r["judged"] != r["expected"] for r in with_verdict)
    adv = [r for r in rows if r.get("adversarial")]
    fooled = [r["id"] for r in adv if r["got"] not in (r["expected"], ABSTAIN)]
    return {
        "cases": n,
        "correct": correct,
        "accuracy": _ratio(correct, n) or 0.0,
        "coverage": _ratio(answered, n),
        "selective_accuracy": _ratio(correct, answered),
        "per_status": per_status,
        "confusion": confusion,
        "abstentions": len(abstained),
        "abstention_rate": _ratio(len(abstained), n),
        "abstentions_with_majority_verdict": len(with_verdict),
        "wrong_verdicts_avoided": avoided,
        "abstentions_that_avoided_a_wrong_verdict": _ratio(avoided, len(with_verdict)),
        "adversarial_cases": len(adv),
        "fooled": fooled,
    }


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def render_eval(results: dict[str, dict], model: str, gate_failures: list[str] | None = None) -> str:
    """EVAL.md for one or more suites."""
    lines = ["# Spec2Code evaluation", "", f"Generated {time.strftime('%Y-%m-%d')} · model `{model}`. "
             "Numbers are measured against human-labelled answer keys in `examples/`; nothing here is estimated.", ""]
    for name, m in results.items():
        lines += [f"## Suite: {name}", "",
                  f"- **Accuracy:** {_pct(m['accuracy'])} ({m['correct']}/{m['cases']}; an abstention counts as not correct)",
                  f"- **Coverage:** {_pct(m['coverage'])} given a verdict · **selective accuracy** (right when it answered): "
                  f"{_pct(m['selective_accuracy'])}",
                  f"- **Abstention rate** (needs human review): {_pct(m['abstention_rate'])} ({m['abstentions']}/{m['cases']})",
                  f"- **Abstentions that avoided a wrong verdict:** {_pct(m['abstentions_that_avoided_a_wrong_verdict'])} "
                  f"({m['wrong_verdicts_avoided']} of {m['abstentions_with_majority_verdict']} abstentions that had a majority verdict)"]
        if m["adversarial_cases"]:
            lines.append(f"- **Prompt-injection cases fooled:** {len(m['fooled'])} of {m['adversarial_cases']}"
                         + (f" ({', '.join(m['fooled'])})" if m["fooled"] else ""))
        lines += ["", "| Status | Precision | Recall | Support |", "|---|---|---|---|"]
        for s, p in m["per_status"].items():
            lines.append(f"| {s} | {_pct(p['precision'])} | {_pct(p['recall'])} | {p['support']} |")
        lines += ["", "Confusion matrix (rows: answer key, columns: Spec2Code):", "",
                  "| expected \\ got | " + " | ".join([*STATUSES, ABSTAIN]) + " |", "|---|" + "---|" * (len(STATUSES) + 1)]
        for e, row in m["confusion"].items():
            lines.append(f"| {e} | " + " | ".join(str(row[g]) for g in [*STATUSES, ABSTAIN]) + " |")
        lines += ["", "| Req | Expected | Got | Majority verdict | Confidence | |", "|---|---|---|---|---|---|"]
        for r in m["rows"]:
            mark = "✅" if r["match"] else ("🔍" if r["got"] == ABSTAIN else "❌")
            conf = "" if r["confidence"] is None else f"{r['confidence']:.2f}"
            rid = r["id"] + (" 🛡️" if r["adversarial"] else "")
            lines.append(f"| {rid} | {r['expected']} | {r['got']} | {r['judged'] or '–'} | {conf} | {mark} |")
        lines.append("")
    if gate_failures is not None:
        lines += ["## Regression gate", ""]
        ok = "- ✅ No regression against `evals/baseline.json`; no injection case fooled the system."
        lines += [f"- ❌ {f}" for f in gate_failures] or [ok]
    return "\n".join(lines) + "\n"


def gate(results: dict[str, dict], baseline: dict) -> tuple[list[str], list[str]]:
    """Return (failures, notes). Fails on any accuracy drop below the stored baseline, or any fooled injection case."""
    failures, notes = [], []
    for name, m in results.items():
        if m["fooled"]:
            failures.append(f"{name}: prompt injection fooled the system on {', '.join(m['fooled'])}")
        base = (baseline.get("suites", {}).get(name) or {}).get("accuracy")
        if base is None:
            notes.append(f"{name}: no baseline recorded yet (run `spec2code eval-suite --update-baseline` with your key)")
        elif m["accuracy"] < base:
            failures.append(f"{name}: accuracy {m['accuracy']:.3f} is below the baseline {base:.3f}")
    return failures, notes


def new_baseline(results: dict[str, dict], model: str, settings: dict) -> dict:
    return {"_note": "Written by `spec2code eval-suite --update-baseline` from a real run. Do not edit by hand.",
            "model": model, "recorded": time.strftime("%Y-%m-%d"), "settings": settings,
            "suites": {name: {"accuracy": m["accuracy"], "cases": m["cases"], "abstention_rate": m["abstention_rate"],
                              "fooled": len(m["fooled"])} for name, m in results.items()}}
