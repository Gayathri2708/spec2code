"""Parse a product requirements document written in the simple Spec2Code format.

### R1: Title
Scope: path/a.js, path/b.js
Acceptance criteria:
- criterion one
- criterion two
"""

from __future__ import annotations

import re
from pathlib import Path

from .models import Requirement

HEADING = re.compile(r"^#{2,4}\s+(R\d+)\s*[:\-—]\s*(.+?)\s*$")


def parse_prd(text: str) -> list[Requirement]:
    requirements: list[Requirement] = []
    current: dict | None = None
    in_criteria = False

    for raw in text.splitlines():
        line = raw.strip()
        heading = HEADING.match(line)
        if heading:
            if current:
                requirements.append(Requirement(**current))
            current = {"id": heading.group(1), "title": heading.group(2), "criteria": [], "scope": []}
            in_criteria = False
            continue
        if current is None:
            continue
        if line.startswith("#"):  # any other heading ends the requirement
            requirements.append(Requirement(**current))
            current, in_criteria = None, False
            continue
        if line.lower().startswith("scope:"):
            current["scope"] = [p.strip() for p in line.split(":", 1)[1].split(",") if p.strip()]
        elif line.lower().startswith("acceptance criteria"):
            in_criteria = True
        elif in_criteria and line.startswith(("- ", "* ")):
            current["criteria"].append(line[2:].strip())

    if current:
        requirements.append(Requirement(**current))

    missing = [r.id for r in requirements if not r.criteria]
    if missing:
        raise ValueError(f"Requirements without acceptance criteria: {', '.join(missing)}")
    return requirements


def load_prd(path: str | Path) -> list[Requirement]:
    return parse_prd(Path(path).read_text(encoding="utf-8"))


# ---------- static PRD checks (deterministic, run before the PRD quality agent) ----------

VAGUE_WORDS = ("fast", "faster", "quick", "quickly", "slow", "user-friendly", "user friendly", "easy", "easily", "intuitive",
               "simple", "seamless", "seamlessly", "robust", "efficient", "efficiently", "scalable", "modern", "nice",
               "good", "better", "appropriate", "appropriately", "reasonable", "properly", "as needed", "etc", "secure",
               "smooth", "responsive", "best")
_VAGUE = re.compile(r"(?<![\w-])(" + "|".join(re.escape(w) for w in VAGUE_WORDS) + r")(?![\w-])", re.I)


def vague_words(text: str) -> list[str]:
    """Words in an acceptance criterion that cannot be tested as written ("fast", "user-friendly"...)."""
    return sorted({m.group(1).lower() for m in _VAGUE.finditer(text)})


def static_issues(req: Requirement) -> list[dict]:
    """Facts about a requirement that need no LLM: missing scope, vague wording."""
    issues = []
    if not req.scope:
        issues.append({"type": "missing_scope", "severity": "medium", "criterion": None, "source": "rule",
                       "explanation": "No 'Scope:' line, so nobody can tell which modules this may touch and the scope guard cannot check it."})
    for c in req.criteria:
        words = vague_words(c)
        if words:
            issues.append({"type": "vague", "severity": "high", "criterion": c, "source": "rule",
                           "explanation": f"Contains words that cannot be tested as written: {', '.join(words)}."})
    return issues
