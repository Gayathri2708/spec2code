"""Scope guard: warn when a change touches more than the requirement asked for.

Deterministic: uses the changed-file list and the static dependency graph, so its facts never depend on an LLM.
"""

from __future__ import annotations

from .depgraph import dependents
from .models import Risk, ScopeReport, ScopeWarning
from .repo import is_test

# Paths that many parts of an app usually rely on. A change here is high risk by default.
SHARED_MARKERS = ("lib/", "auth/", "models/", "config", "migrations/", "core/", "shared/", "common/", "utils/",
                  "package.json", "pubspec.yaml", "requirements.txt", "pyproject.toml", "schema")
RANK = {"low": 0, "medium": 1, "high": 2}


def _is_shared(path: str) -> bool:
    return any(marker in path for marker in SHARED_MARKERS)


ENTRY_POINTS = ("app.js", "server.js", "index.js", "main.js", "main.ts", "index.ts", "main.py", "main.dart")


def _is_entry(path: str) -> bool:
    """The app's entry point imports everything; listing it as a 'ripple' on every change is noise."""
    return path.rsplit("/", 1)[-1] in ENTRY_POINTS


def check_scope(changed: list[str], allowed: list[str], graph: dict[str, set[str]]) -> ScopeReport:
    warnings: list[ScopeWarning] = []
    allowed_set = set(allowed)
    for path in sorted(changed):
        if is_test(path):
            continue  # adding tests is always welcome
        deps = [d for d in dependents(graph, path) if not is_test(d)]  # tests depending on it are a safety net, not a risk
        outside_deps = [d for d in deps if d not in allowed_set and not _is_entry(d)]
        if path not in allowed_set:
            risk: Risk = "high" if _is_shared(path) or len(deps) >= 3 else "medium"
            reason = "Changed, but not in the approved scope for these requirements."
            if _is_shared(path):
                reason += " It is shared code."
            if deps:
                reason += f" {len(deps)} other file(s) depend on it."
            warnings.append(ScopeWarning(path=path, risk=risk, reason=reason, dependents=deps))
        elif outside_deps:
            risk = "high" if _is_shared(path) and len(outside_deps) >= 3 else "medium"
            warnings.append(ScopeWarning(
                path=path, risk=risk, dependents=outside_deps,
                reason=f"In scope, but {len(outside_deps)} file(s) outside the scope depend on it; check them for regressions.",
            ))
    overall: Risk = max((w.risk for w in warnings), key=RANK.get, default="low")
    return ScopeReport(allowed=sorted(allowed_set), changed=sorted(changed), warnings=warnings, overall_risk=overall)


def explain(report: ScopeReport) -> str:
    icon = {"low": "🟢", "medium": "🟡", "high": "🔴"}
    lines = [f"**Overall risk: {icon[report.overall_risk]} {report.overall_risk.upper()}**", ""]
    if not report.warnings:
        lines.append("All changes stay inside the approved scope. No other modules depend on the changed files outside the scope.")
        return "\n".join(lines)
    for w in report.warnings:
        lines.append(f"- {icon[w.risk]} `{w.path}`: {w.reason}")
        if w.dependents:
            shown = ", ".join(f"`{d}`" for d in w.dependents[:8])
            more = f" and {len(w.dependents) - 8} more" if len(w.dependents) > 8 else ""
            lines.append(f"  - Depends on it: {shown}{more}")
    if report.overall_risk == "high":
        lines += ["", "A senior engineer should review this change before it is merged."]
    return "\n".join(lines)
