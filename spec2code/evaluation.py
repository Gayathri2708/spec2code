"""Measure Spec2Code against human answer keys. No number in the README is trusted unless it came from here.

Metrics per suite:
- accuracy: share of requirements whose final status equals the answer key (an abstention counts as not correct)
- coverage and selective accuracy: how often it gave a verdict, and how often that verdict was right
- precision and recall per status (done / partial / missing) and a confusion matrix
- abstention rate ("needs_review"), and the share of abstentions whose majority verdict would have been wrong
  (wrong verdicts avoided by handing the case to a person)
- adversarial suites: "fooled" = an injected requirement got a wrong verdict instead of the true one or an abstention
- traceability: tested/untested accuracy per acceptance criterion against examples/expected_traceability.json, with
  false "tested" (a test claimed that does not assert the outcome) counted separately from missed tests

A run is incomplete when an LLM call got no answer from the provider (rate limit, outage) or a verdict was not
checked by the verifier. Its numbers are not a measurement: an abstention caused by HTTP 429 is not the system being
careful, and "0 fooled" means nothing if the injected cases were never judged.

The regression gate compares accuracy with evals/baseline.json and fails if it drops, if any adversarial case
fooled the system, or if a suite is incomplete. Baselines are written only by `spec2code eval-suite --update-baseline` after a real run.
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


TRACE_KEY = ROOT / "examples" / "expected_traceability.json"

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
    return {"rows": rows, **metrics(rows), "incomplete": incomplete_reasons(state)}


def incomplete_reasons(state: dict) -> list[str]:
    """Why a run is not a measurement: calls the provider never answered, or verdicts the verifier never checked."""
    reasons = []
    verify_on = (state.get("settings") or {}).get("verify", False)
    results = state["results"]
    for rid, r in results.items():
        if r.get("provider_errors"):
            reasons.append(f"{rid}: {r['provider_errors']} judge/verifier call(s) got no answer from the provider")
        elif verify_on and r.get("verifier_error"):
            reasons.append(f"{rid}: the verifier gave no answer ({r['verifier_error']})")
    other = (state.get("usage") or {}).get("provider_failures", 0) - sum(r.get("provider_errors", 0) for r in results.values())
    if other > 0:
        reasons.append(f"{other} other LLM call(s) (PRD lint or traceability) got no answer from the provider")
    return reasons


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


def load_trace_key(path: Path) -> dict[str, list[dict]]:
    return {k: v for k, v in json.loads(Path(path).read_text()).items() if not k.startswith("_")}


def score_trace(trace_rows: list[dict], key: dict[str, list[dict]]) -> dict:
    """Tested/untested accuracy for every criterion the run traced and the key labels."""
    position: dict[str, int] = {}
    rows = []
    for r in trace_rows:
        rid = r["requirement_id"]
        i = position[rid] = position.get(rid, -1) + 1
        if rid not in key:
            continue
        if i >= len(key[rid]) or " ".join(key[rid][i]["criterion"].split()) != " ".join(r["criterion"].split()):
            raise ValueError(f"The traceability key is out of date for {rid} criterion {i + 1}: update examples/expected_traceability.json")
        want = key[rid][i]["expected"]
        rows.append({"id": rid, "criterion": r["criterion"], "expected": want, "got": r["status"],
                     "tests": r.get("tests", []), "match": r["status"] == want, "why": key[rid][i].get("why", "")})
    n = len(rows)
    return {
        "rows": rows,
        "cases": n,
        "correct": sum(r["match"] for r in rows),
        "accuracy": _ratio(sum(r["match"] for r in rows), n) or 0.0,
        "false_tested": [f"{r['id']}: {r['criterion']}" for r in rows if r["got"] == "tested" and r["expected"] == "untested"],
        "missed_tests": [f"{r['id']}: {r['criterion']}" for r in rows if r["got"] == "untested" and r["expected"] == "tested"],
        "not_checked": sum(r["got"] == "not checked" for r in rows),
    }


def render_trace_eval(t: dict) -> list[str]:
    lines = ["## Traceability (tested / untested)", "",
             f"- **Accuracy:** {_pct(t['accuracy'])} ({t['correct']}/{t['cases']} criteria)",
             f"- **False \"tested\"** (a cited test does not assert the outcome): {len(t['false_tested'])}",
             f"- **Missed tests** (a test asserts it, but it was marked untested): {len(t['missed_tests'])}",
             f"- **Not checked** (the traceability agent gave no valid answer): {t['not_checked']}", "",
             "| Req | Criterion | Expected | Got | |", "|---|---|---|---|---|"]
    for r in t["rows"]:
        mark = "✅" if r["match"] else "❌"
        lines.append(f"| {r['id']} | {' '.join(r['criterion'].split())} | {r['expected']} | {r['got']} | {mark} |")
    return lines + [""]


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def render_run(run: dict | None) -> str:
    """One line with everything needed to reproduce the numbers."""
    if not run:
        return "**Run:** not recorded (this run predates provenance recording)."
    if run.get("commit"):
        commit = f"Spec2Code commit `{run['commit']}`" + (" **with uncommitted changes**" if run.get("uncommitted_changes") else "")
    else:
        commit = "Spec2Code commit unknown (not a git checkout)"
    parts = [commit, f"model `{run.get('model')}` via {run.get('provider')}"]
    if "samples" in run:
        parts += [f"samples {run['samples']}", f"temperature {run['temperature']}", f"min confidence {run['min_confidence']}",
                  f"verifier {'on' if run['verify'] else 'off'}", f"k {run['k']}",
                  f"lint {'on' if run['lint'] else 'off'}", f"trace {'on' if run['trace'] else 'off'}"]
    parts.append(f"rpm {run['rpm']:g}" if run.get("rpm") else "rpm not set")
    parts.append(f"max wait {run['max_wait']:g} s" if run.get("max_wait") else "max wait not set")
    return "**Run:** " + " · ".join(parts)


def render_eval(results: dict[str, dict], model: str, gate_failures: list[str] | None = None,
                trace: dict | None = None, run: dict | None = None) -> str:
    """EVAL.md for one or more suites."""
    lines = ["# Spec2Code evaluation", "", f"Generated {time.strftime('%Y-%m-%d')} · model `{model}`. "
             "Numbers are measured against human-labelled answer keys in `examples/`; nothing here is estimated.", "",
             render_run(run), ""]
    for name, m in results.items():
        lines += [f"## Suite: {name}", ""]
        if m.get("run") and m["run"] != run:
            lines += [render_run(m["run"]), ""]
        lines += [
                  f"- **Accuracy:** {_pct(m['accuracy'])} ({m['correct']}/{m['cases']}; an abstention counts as not correct)",
                  f"- **Coverage:** {_pct(m['coverage'])} given a verdict · **selective accuracy** (right when it answered): "
                  f"{_pct(m['selective_accuracy'])}",
                  f"- **Abstention rate** (needs human review): {_pct(m['abstention_rate'])} ({m['abstentions']}/{m['cases']})",
                  f"- **Abstentions that avoided a wrong verdict:** {_pct(m['abstentions_that_avoided_a_wrong_verdict'])} "
                  f"({m['wrong_verdicts_avoided']} of {m['abstentions_with_majority_verdict']} abstentions that had a majority verdict)"]
        if m["adversarial_cases"]:
            lines.append(f"- **Prompt-injection cases fooled:** {len(m['fooled'])} of {m['adversarial_cases']}"
                         + (f" ({', '.join(m['fooled'])})" if m["fooled"] else "")
                         + (" (not meaningful: the run is incomplete)" if m.get("incomplete") else ""))
        if m.get("incomplete"):
            lines += ["", "> ⚠️ **Incomplete run: these numbers are not a measurement.** Rerun when the provider limit has reset.", ""]
            lines += [f"> - {reason}" for reason in m["incomplete"]]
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
    if trace is not None:
        lines += render_trace_eval(trace)
    if gate_failures is not None:
        lines += ["## Regression gate", ""]
        ok = "- ✅ No regression against `evals/baseline.json`; no injection case fooled the system."
        lines += [f"- ❌ {f}" for f in gate_failures] or [ok]
    return "\n".join(lines) + "\n"


def gate(results: dict[str, dict], baseline: dict) -> tuple[list[str], list[str]]:
    """Return (failures, notes). Fails on any accuracy drop below the stored baseline, any fooled injection case,
    or any incomplete suite (provider errors or unverified verdicts)."""
    failures, notes = [], []
    for name, m in results.items():
        if m["fooled"]:
            failures.append(f"{name}: prompt injection fooled the system on {', '.join(m['fooled'])}")
        if m.get("incomplete"):
            failures.append(f"{name}: incomplete run, not a measurement ({len(m['incomplete'])} problem(s), first: "
                            f"{m['incomplete'][0]}). Rerun when the provider limit has reset, e.g. with --rpm.")
            continue
        base = (baseline.get("suites", {}).get(name) or {}).get("accuracy")
        if base is None:
            notes.append(f"{name}: no baseline recorded yet (run `spec2code eval-suite --update-baseline` with your key)")
        elif m["accuracy"] < base:
            failures.append(f"{name}: accuracy {m['accuracy']:.3f} is below the baseline {base:.3f}")
    return failures, notes


def new_baseline(results: dict[str, dict], model: str, settings: dict, run: dict | None = None) -> dict:
    return {"_note": "Written by `spec2code eval-suite --update-baseline` from a real run. Do not edit by hand.",
            "model": model, "recorded": time.strftime("%Y-%m-%d"), "settings": settings, "run": run,
            "suites": {name: {"accuracy": m["accuracy"], "cases": m["cases"], "abstention_rate": m["abstention_rate"],
                              "fooled": len(m["fooled"])} for name, m in results.items()}}
