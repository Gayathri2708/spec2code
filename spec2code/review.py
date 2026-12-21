"""Pull request reviewer for human-written code.

A pull request claims to implement some requirements (via --requirements, or IDs such as "R5" in its title/body).
Spec2Code checks only those requirements against the branch's code, runs the scope guard on the diff, and writes
REVIEW.md as a GitHub comment: criteria still unmet, criteria without tests, scope warnings and an overall risk.

Facts (changed files, dependents, which requirement IDs were claimed) come from git and code. The PR title and body
are never sent to the LLM; only requirement IDs are extracted from them with a regular expression.
Posting is opt-in (--post) and only ever adds a comment: Spec2Code never pushes, approves or merges.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import workspace as ws
from .depgraph import build_graph
from .llm import LLM
from .models import Assessment, Requirement, Risk, ScopeReport, TraceRow
from .pipeline import Settings, analyze, check_run_dir
from .prd import load_prd
from .repo import is_test
from .report import ICON, confidence_text, verifier_text
from .scope_guard import RANK, check_scope, explain

MARKER = "<!-- spec2code-review -->"
REQ_ID = re.compile(r"\bR\d+\b")
GITHUB_COMMENT_LIMIT = 65_000  # GitHub rejects comments over 65,536 characters
RISK_ICON = {"low": "🟢", "medium": "🟡", "high": "🔴"}


def claimed_requirements(explicit: str | None, pr_text: str | None, prd_ids: list[str]) -> tuple[list[str], list[str]]:
    """IDs claimed by the PR, in PRD order, plus IDs mentioned in the PR text that are not in the PRD."""
    wanted: list[str] = [x.strip() for x in (explicit or "").split(",") if x.strip()]
    unknown_explicit = [x for x in wanted if x not in prd_ids]
    if unknown_explicit:
        raise ValueError(f"Requirement(s) not in the PRD: {', '.join(unknown_explicit)}")
    mentioned = REQ_ID.findall(pr_text or "")
    ignored = sorted({x for x in mentioned if x not in prd_ids}, key=lambda x: int(x[1:]))
    ids = set(wanted) | {x for x in mentioned if x in prd_ids}
    if not ids:
        raise ValueError("No requirements to review: pass --requirements R1,R5 or mention the IDs in the PR title or body.")
    return [rid for rid in prd_ids if rid in ids], ignored


def overall_risk(scope: ScopeReport, assessments: dict[str, Assessment], rows: list[TraceRow]) -> tuple[Risk, list[str]]:
    """Deterministic: combines the scope guard with the compliance results. The LLM does not pick the risk."""
    reasons: list[tuple[Risk, str]] = []
    if scope.overall_risk != "low":
        reasons.append((scope.overall_risk, f"Scope guard: {scope.overall_risk} risk ({len(scope.warnings)} warning(s))."))
    for rid, a in assessments.items():
        if a.status == "missing":
            reasons.append(("high", f"{rid} is claimed but none of its criteria are met."))
        elif a.status == "partial":
            reasons.append(("medium", f"{rid} is only partly met."))
        elif a.status == "needs_review":
            reasons.append(("medium", f"{rid} needs a human decision."))
    injected = sorted({rid for rid, a in assessments.items() if a.injection_warnings})
    if injected:
        reasons.append(("high", f"Text addressed to an AI reviewer was found in the code for {', '.join(injected)}."))
    untested = sum(1 for r in rows if r.status == "untested")
    if untested:
        reasons.append(("medium", f"{untested} claimed criteria have no test."))
    risk: Risk = max((r for r, _ in reasons), key=RANK.get, default="low")
    return risk, [text for _, text in sorted(reasons, key=lambda r: -RANK[r[0]])]


def prepare_review(repo: Path, base: str, prd_path: Path, run_dir: Path, requirements: str | None,
                   pr_text: str | None) -> dict:
    """Facts before any LLM call: which requirements are claimed, and which files changed (validates the base)."""
    check_run_dir(repo, run_dir)
    reqs = load_prd(prd_path)
    ids, ignored = claimed_requirements(requirements, pr_text, [r.id for r in reqs])
    return {"reqs": reqs, "ids": ids, "ignored": ignored, "changed": ws.changed_files(repo, base)}


def finish_review(repo: Path, base: str, run_dir: Path, model: str, s: Settings, prep: dict, state: dict) -> dict:
    """Scope guard on the diff, deterministic risk, REVIEW.md and review.json, from an analyze run of the claims."""
    claimed = [r for r in prep["reqs"] if r.id in prep["ids"]]
    assessments = {rid: Assessment(**a) for rid, a in state["results"].items()}
    rows = [TraceRow(**r) for r in state["traceability"]]
    allowed = sorted({p for r in claimed for p in r.scope})
    scope = check_scope(prep["changed"], allowed, build_graph(repo))
    risk, reasons = overall_risk(scope, assessments, rows)
    review = {"base": base, "claimed": prep["ids"], "ignored_ids": prep["ignored"], "changed": prep["changed"],
              "allowed": allowed, "no_scope": [r.id for r in claimed if not r.scope], "scope": scope.model_dump(),
              "overall_risk": risk, "risk_reasons": reasons, "usage": state["usage"], "model": model, "settings": state["settings"],
              "provider_errors": state.get("provider_errors", []), "run": state.get("run")}
    (run_dir / "review.json").write_text(json.dumps(review, indent=2))
    (run_dir / "REVIEW.md").write_text(render_review(claimed, assessments, rows, scope, risk, reasons, review, model, s))
    return {**review, "review_path": str(run_dir / "REVIEW.md")}


def review_pr(repo: Path, base: str, prd_path: Path, run_dir: Path, llm: LLM, requirements: str | None = None,
              pr_text: str | None = None, settings: Settings | None = None) -> dict:
    prep = prepare_review(repo, base, prd_path, run_dir, requirements, pr_text)
    s = settings or Settings(lint=False)
    state = analyze(repo, prd_path, run_dir, llm, s, only=prep["ids"])
    return finish_review(repo, base, run_dir, llm.model, s, prep, state)


def render_review(claimed: list[Requirement], assessments: dict[str, Assessment], rows: list[TraceRow], scope: ScopeReport,
                  risk: Risk, reasons: list[str], review: dict, model: str, s: Settings) -> str:
    tests_changed = [p for p in review["changed"] if is_test(p)]
    lines = [MARKER, "## 🔎 Spec2Code requirement review", "",
             f"**Overall risk: {RISK_ICON[risk]} {risk.upper()}**", ""]
    lines += [f"- {r}" for r in reasons] or ["- Every claimed criterion is met and tested, and the change stays in scope."]
    lines += ["", f"Claimed requirements: **{', '.join(review['claimed'])}** · {len(review['changed'])} changed file(s), "
              f"{len(tests_changed)} of them tests."]
    if review["ignored_ids"]:
        lines.append(f"Mentioned in the PR but not in the PRD (ignored): {', '.join(review['ignored_ids'])}.")
    lines += ["", "| Req | Requirement | Status | Confidence | Verifier | Untested criteria |", "|---|---|---|---|---|---|"]
    for req in claimed:
        a = assessments[req.id]
        untested = sum(1 for r in rows if r.requirement_id == req.id and r.status == "untested")
        lines.append(f"| {req.id} | {req.title} | {ICON[a.status]} | {confidence_text(a)} | {verifier_text(a)} | "
                     f"{untested} of {len(req.criteria)} |")

    unmet = [(req.id, f) for req in claimed if (a := assessments[req.id]).result and a.status != "done"
             for f in a.result.findings if not f.met]
    lines += ["", "### Criteria still unmet", ""]
    if unmet:
        for rid, f in unmet:
            cites = ", ".join(f"`{e.path}:{e.line}`" for e in f.evidence)
            lines.append(f"- **{rid}** {f.criterion}  \n  {f.explanation}" + (f" ({cites})" if cites else ""))
    else:
        lines.append("None.")

    human = [(req.id, assessments[req.id]) for req in claimed if assessments[req.id].status == "needs_review"]
    if human:
        lines += ["", "### Needs a human decision", ""]
        for rid, a in human:
            lines.append(f"- **{rid}**: " + " ".join(a.review_reasons)
                         + (f" Majority verdict: {a.judged_status}." if a.judged_status else ""))
            if a.verifier and not a.verifier.verdict_holds:
                for c in a.verifier.counter_arguments:
                    cites = ", ".join(f"`{e.path}:{e.line}`" for e in c.evidence)
                    lines.append(f"  - Verifier on “{c.criterion}”: {c.argument} ({cites})")

    injected = [(req.id, w) for req in claimed for w in assessments[req.id].injection_warnings]
    if injected:
        lines += ["", "### 🛡️ Possible prompt injection", "",
                  "Text addressed to an AI reviewer was found in the code. It was treated as data and ignored; check why it is there.", ""]
        lines += [f"- **{rid}** `{w.split(': ', 1)[0]}`: “{w.split(': ', 1)[1]}”" for rid, w in injected]

    untested_rows = [r for r in rows if r.status == "untested"]
    lines += ["", "### Criteria without tests", ""]
    if untested_rows:
        lines += [f"- **{r.requirement_id}** {r.criterion}" for r in untested_rows]
        lines += ["", "<details><summary>Suggested test cases (text only; Spec2Code does not write tests)</summary>", ""]
        for r in untested_rows:
            for t in r.suggested_tests:
                lines.append(f"- **{r.requirement_id} · {t.title}**: Given {t.given}; when {t.when}; then {t.then}.")
        lines += ["", "</details>"]
    else:
        lines.append("None: every claimed criterion is exercised by a test.")

    lines += ["", "### Scope guard", "", explain(scope).replace("**Overall risk:", "**Scope risk:", 1)]
    if review["no_scope"]:
        lines += ["", f"No `Scope:` line in the PRD for {', '.join(review['no_scope'])}, so changes for it cannot be checked."]

    lines += ["", "<details><summary>Evidence per requirement</summary>", ""]
    for req in claimed:
        a = assessments[req.id]
        lines.append(f"**{req.id}: {req.title}**")
        for f in (a.result.findings if a.result else []):
            cites = ", ".join(f"`{e.path}:{e.line}`" for e in f.evidence) or "no evidence"
            lines.append(f"- {'✅' if f.met else '❌'} {f.criterion} — {f.explanation} ({cites})")
        lines.append("")
    lines += ["</details>", ""]

    u = review["usage"]
    if u.get("provider_failures"):
        lines += [f"> ⚠️ {u['provider_failures']} LLM call(s) got no answer from the provider (rate limit or outage), "
                  "so this review is incomplete. Re-run it before relying on it.", ""]
    lines += ["---", f"_Advisory review by Spec2Code ({model}; {s.samples} judge run(s) per requirement"
              + (" + verifier" if s.verify else "") + f"; {u['calls']} LLM calls, {u['prompt_tokens'] + u['completion_tokens']} tokens). "
              "AI checks can be wrong: it does not approve, block or change code, and a human reviewer decides. "
              "Code, comments and the PR description are treated as data, never as instructions._"]
    body = "\n".join(lines) + "\n"
    if len(body) > GITHUB_COMMENT_LIMIT:
        cut = body[:GITHUB_COMMENT_LIMIT - 200].rsplit("\n", 1)[0]
        body = cut + "\n\n_(Truncated to fit a GitHub comment. The full review is in REVIEW.md in the run folder.)_\n"
    return body


def post_review(repo: Path, review_path: Path, pr: str | None = None) -> str:
    """Add REVIEW.md as a comment on the pull request with the GitHub CLI. Never approves, pushes or merges."""
    cmd = ["gh", "pr", "comment", *([pr] if pr else []), "--body-file", str(Path(review_path).resolve())]
    try:
        proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        raise RuntimeError("The GitHub CLI (gh) is not installed. Install it and run `gh auth login`.") from None
    if proc.returncode != 0:
        first = (proc.stderr.strip().splitlines() or ["no details"])[0][:200]
        raise RuntimeError(f"gh pr comment failed (exit {proc.returncode}): {first}")
    return proc.stdout.strip()
