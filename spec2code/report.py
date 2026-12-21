"""Render the requirement-compliance report as Markdown (readable on GitHub and in a pull request)."""

from __future__ import annotations

from datetime import date

from .llm import Usage
from .models import Assessment, Requirement, RequirementReview, TraceRow

ICON = {"done": "✅ Done", "partial": "⚠️ Partial", "missing": "❌ Missing", "needs_review": "🔍 Needs human review"}


def confidence_text(a: Assessment) -> str:
    agree = round(a.confidence * a.samples)
    return f"{a.confidence:.2f} ({agree}/{a.samples})"


def verifier_text(a: Assessment) -> str:
    if a.verifier:
        return "✅ holds" if a.verifier.verdict_holds else "⚠️ challenged"
    if a.verifier_error:
        return "⚠️ unavailable"
    if a.status == "needs_review" and not a.verifier:
        return "– skipped"
    return "– off"


def render_report(prd_name: str, repo_name: str, reqs: list[Requirement], assessments: dict[str, Assessment],
                  usage: list[str], trace: list[TraceRow] | None = None,
                  prd_reviews: dict[str, RequirementReview] | None = None) -> str:
    counts = {s: sum(1 for a in assessments.values() if a.status == s) for s in ICON}
    lines = [
        f"# Requirement compliance report: {prd_name}",
        "",
        f"Repository: `{repo_name}` · Generated {date.today().isoformat()} by Spec2Code",
        "",
        "## Summary",
        "",
        f"{len(reqs)} requirements checked: **{counts['done']} done, {counts['partial']} partial, {counts['missing']} missing**"
        + (f", **{counts['needs_review']} need{'s' if counts['needs_review'] == 1 else ''} human review**."
           if counts["needs_review"] else "."),
        "",
        "Confidence is the share of independent judge runs that agree. The verifier is a second agent that tries to prove "
        "the verdict wrong from the same code. Low confidence or a well-evidenced challenge sends the requirement to a person.",
        "",
        "| ID | Requirement | Status | Confidence | Verifier | Summary |",
        "|---|---|---|---|---|---|",
    ]
    for req in reqs:
        a = assessments[req.id]
        summary = a.result.summary if a.result else (a.review_reasons[0] if a.review_reasons else "")
        lines.append(f"| {req.id} | {req.title} | {ICON[a.status]} | {confidence_text(a)} | {verifier_text(a)} | {_cell(summary)} |")

    if prd_reviews is not None:
        weak = [(rid, r.verdict) for rid, r in prd_reviews.items() if r.verdict != "ready"]
        lines += ["", "## PRD quality", ""]
        lines.append("All requirements are clear and testable." if not weak else
                     "Requirements with wording problems (their verdicts are less reliable until the PRD is fixed): "
                     + ", ".join(f"**{rid}** ({v})" for rid, v in weak) + ". See `PRD_REVIEW.md`.")

    lines += ["", "## Details", ""]
    for req in reqs:
        lines += requirement_details(req, assessments[req.id])

    if trace is not None:
        lines += traceability_section(trace)
    gaps = [rid for rid, a in assessments.items() if a.status in ("partial", "missing")]
    review = [rid for rid, a in assessments.items() if a.status == "needs_review"]
    lines += [
        "## Next steps",
        "",
        "- Open gaps for the engineering team: " + (", ".join(gaps) if gaps else "none") + ".",
        "- For a person to decide: " + (", ".join(review) if review else "none") + ".",
        "- Spec2Code does not write code. Engineers close the gaps; `spec2code review-pr` then checks their pull request.",
        "",
        "---",
        "",
        *usage,
        "",
        "_Every finding cites code that the checker was shown; evidence outside it is rejected and retried._",
    ]
    return "\n".join(lines) + "\n"


def requirement_details(req: Requirement, a: Assessment) -> list[str]:
    lines = [f"### {req.id}: {req.title}", "",
             f"**Status:** {ICON[a.status]} · **Confidence:** {confidence_text(a)}, votes: "
             + ", ".join(f"{k} {v}" for k, v in sorted(a.votes.items(), key=lambda kv: -kv[1])) + f" · **Verifier:** {verifier_text(a)}", ""]
    if a.status == "needs_review":
        lines += ["**Why a person should look:**"] + [f"- {r}" for r in a.review_reasons]
        if a.judged_status:
            lines.append(f"- The judges' majority verdict was **{ICON[a.judged_status]}**.")
        lines.append("")
    if a.injection_warnings:
        lines += ["**🛡️ Possible prompt injection in the code under review** (treated as data and ignored by the agents):"]
        lines += [f"- `{w.split(': ', 1)[0]}`: “{w.split(': ', 1)[1]}”" for w in a.injection_warnings] + [""]
    r = a.result
    if r is None:
        return lines + ["The AI check could not produce a grounded answer. Please review manually.", ""]
    lines.append("**Judge:**" if a.verifier and not a.verifier.verdict_holds else "**Findings:**")
    for f in r.findings:
        lines.append(f"- {'✅' if f.met else '❌'} **{f.criterion}**")
        lines.append(f"  - {f.explanation}")
        lines += [f"  - Evidence: `{e.path}:{e.line}`: {e.note}" for e in f.evidence]
    if a.verifier and not a.verifier.verdict_holds:
        lines += ["", f"**Verifier (challenge):** {a.verifier.summary}"]
        for c in a.verifier.counter_arguments:
            lines.append(f"- On **{c.criterion}** (judge said {'met' if c.judged_met else 'not met'}): {c.argument}")
            lines += [f"  - Evidence: `{e.path}:{e.line}`: {e.note}" for e in c.evidence]
    elif a.verifier:
        lines += ["", f"**Verifier:** {a.verifier.summary}"]
    elif a.verifier_error:
        lines += ["", f"**Verifier:** could not produce a valid answer ({a.verifier_error}). The verdict is unverified."]
    if r.improvements:
        lines += ["", "**Suggested improvements:**"] + [f"- {i}" for i in r.improvements]
    return lines + [""]


def usage_lines(usage: Usage, model: str, provider_errors: list[dict] | None = None) -> list[str]:
    """Cost of the run per agent: calls, rejected answers retried, tokens and time in the model."""
    total_tokens = usage.prompt_tokens + usage.completion_tokens
    lines = [f"**LLM usage** ({model}): {usage.calls} calls, {usage.retries} invalid answers retried, "
             f"{usage.http_retries} rate-limit retries, {usage.provider_failures} calls with no answer from the provider, "
             f"{total_tokens} tokens, {usage.seconds:.1f}s in the model"
             + (f", {usage.throttled_seconds:.1f}s waiting to stay under --rpm." if usage.throttled_seconds else "."), ""]
    if usage.by_agent:
        lines += ["| Agent | Calls | Retries | No answer | Tokens | Seconds |", "|---|---|---|---|---|---|"]
        for agent, u in usage.by_agent.items():
            lines.append(f"| {agent} | {u['calls']} | {u['retries']} | {u.get('provider_failures', 0)} | "
                         f"{u['prompt_tokens'] + u['completion_tokens']} | {u['seconds']:.1f} |")
    return lines + provider_error_lines(provider_errors or [])


def provider_error_lines(errors: list[dict]) -> list[str]:
    """Rejected requests: HTTP status and rate-limit headers, to tell a per-minute limit from a daily cap."""
    if not errors:
        return []
    windows: dict[str, int] = {}
    for e in errors:
        key = e.get("window") or "not given"
        windows[key] = windows.get(key, 0) + 1
    final = [e for e in errors if e.get("final")]
    lines = ["", f"**Provider rejections:** {len(errors)} request(s), {len(final)} with no answer after every retry. "
             "Retry-after window: " + ", ".join(f"{k} {v}" for k, v in windows.items()) + ".", ""]
    shown = final[-10:] or errors[-10:]
    lines += [f"Last {len(shown)} {'unanswered' if final else 'rejected'} request(s) (headers as sent by the provider; "
              "no response body is stored):", "",
              "| Agent | HTTP | Retry-after | Remaining requests | Reset requests | Remaining tokens | Reset tokens |",
              "|---|---|---|---|---|---|---|"]
    for e in shown:
        h = e.get("headers", {})
        lines.append(f"| {e.get('agent', '')} | {e.get('status') or e.get('error', '')} | {h.get('retry-after', '–')} | "
                     f"{h.get('x-ratelimit-remaining-requests', '–')} | {h.get('x-ratelimit-reset-requests', '–')} | "
                     f"{h.get('x-ratelimit-remaining-tokens', '–')} | {h.get('x-ratelimit-reset-tokens', '–')} |")
    return lines


# ---------- PRD_REVIEW.md ----------

VERDICT = {"ready": "✅ Ready", "needs work": "⚠️ Needs work", "not testable": "❌ Not testable as written"}
SEV = {"high": "🔴 high", "medium": "🟡 medium", "low": "⚪ low"}


def render_prd_review(prd_name: str, reqs: list[Requirement], reviews: dict[str, RequirementReview],
                      failures: dict[str, str], usage_line: str) -> str:
    ready = sum(1 for r in reviews.values() if r.verdict == "ready")
    lines = [f"# PRD review: {prd_name}", "", f"Generated {date.today().isoformat()} by Spec2Code, before any code was checked.", "",
             "## Summary", "", f"{len(reqs)} requirements reviewed: **{ready} ready**, {len(reviews) - ready} need work"
             + (f", {len(failures)} could not be reviewed automatically." if failures else "."), "",
             "| ID | Requirement | Verdict | High | Medium | Low |", "|---|---|---|---|---|---|"]
    for req in reqs:
        r = reviews.get(req.id)
        if not r:
            lines.append(f"| {req.id} | {req.title} | 🔍 Needs human review | | | |")
            continue
        n = {s: sum(1 for i in r.issues if i.severity == s) for s in SEV}
        lines.append(f"| {req.id} | {req.title} | {VERDICT[r.verdict]} | {n['high']} | {n['medium']} | {n['low']} |")
    lines += ["", "## Details", ""]
    for req in reqs:
        r = reviews.get(req.id)
        lines += [f"### {req.id}: {req.title}", ""]
        if not r:
            lines += [f"The PRD check could not produce a valid answer: {failures.get(req.id, '')}. Please review manually.", ""]
            continue
        if not r.issues:
            lines += ["No issues found.", ""]
            continue
        for i in sorted(r.issues, key=lambda i: ("high", "medium", "low").index(i.severity)):
            about = f" on “{i.criterion}”" if i.criterion else ""
            conflict = f" (conflicts with {', '.join(i.conflicts_with)})" if i.conflicts_with else ""
            origin = " _(automatic check)_" if i.source == "rule" else ""
            lines.append(f"- {SEV[i.severity]} **{i.type.replace('_', ' ')}**{about}{conflict}: {i.explanation}{origin}")
        if r.rewrites:
            lines += ["", "**Suggested rewrites:**", "", "| As written | Suggested |", "|---|---|"]
            lines += [f"| {_cell(w.original)} | {_cell(w.suggested)} |" for w in r.rewrites]
        lines.append("")
    lines += ["---", f"_{usage_line}. Suggestions are for the product manager to accept or reject; Spec2Code does not change the PRD._"]
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


# ---------- traceability ----------

TRACE_ICON = {"tested": "🧪 tested", "untested": "⚠️ untested", "not checked": "🔍 not checked"}


def _met(m: bool | None) -> str:
    return "✅" if m else "❌" if m is False else "–"


def traceability_section(rows: list[TraceRow]) -> list[str]:
    untested = [r for r in rows if r.status == "untested"]
    unchecked = [r for r in rows if r.status == "not checked"]
    out = ["## Traceability", "",
           f"{len(rows)} acceptance criteria: **{len(rows) - len(untested) - len(unchecked)} tested, {len(untested)} untested**"
           + (f", {len(unchecked)} not checked." if unchecked else ".") + " Full matrix and suggested test cases: `TRACEABILITY.md`.", ""]
    if untested:
        out += ["Criteria with no test that exercises them:", ""]
        out += [f"- **{r.requirement_id}** {_met(r.met)} {r.criterion}" for r in untested]
        out.append("")
    return out


def render_traceability(prd_name: str, repo_name: str, rows: list[TraceRow], failures: dict[str, str]) -> str:
    lines = [f"# Traceability matrix: {prd_name}", "", f"Repository: `{repo_name}` · Generated {date.today().isoformat()} by Spec2Code", "",
             "Each acceptance criterion, the code the compliance check cited for it, and the tests that exercise it. "
             "\"Met\" is the compliance verdict for the criterion; \"tested\" means a test runs and asserts it.", "",
             "| Req | Criterion | Met | Code evidence | Tests | Status |", "|---|---|---|---|---|---|"]
    for r in rows:
        code = "<br>".join(f"`{e}`" for e in r.code_evidence) or "–"
        tests = "<br>".join(f"`{t}`" for t in r.tests) or "–"
        lines.append(f"| {r.requirement_id} | {_cell(r.criterion)} | {_met(r.met)} | {code} | {_cell(tests)} | {TRACE_ICON[r.status]} |")
    suggested = [r for r in rows if r.suggested_tests]
    if suggested:
        lines += ["", "## Suggested test cases for untested criteria", "",
                  "Written as text for an engineer to implement. Spec2Code does not write test code.", ""]
        for r in suggested:
            lines += [f"### {r.requirement_id}: {r.criterion}", ""]
            for t in r.suggested_tests:
                lines += [f"- **{t.title}**", f"  - Given {t.given}", f"  - When {t.when}", f"  - Then {t.then}"]
            lines.append("")
    if failures:
        lines += ["", "## Not checked", ""] + [f"- {rid}: {msg}" for rid, msg in failures.items()]
    return "\n".join(lines).rstrip() + "\n"
