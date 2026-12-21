import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "assignments-service"
PRD = ROOT / "examples" / "prd" / "assignment_submission_v2.md"

for key, value in {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.com",
                   "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
    os.environ.setdefault(key, value)


@pytest.fixture
def repo(tmp_path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(SAMPLE, target)
    for args in (["init", "-b", "main"], ["add", "-A"], ["commit", "-m", "init"]):
        subprocess.run(["git", "-C", str(target), *args], check=True, capture_output=True)
    return target


# Statuses a careful reviewer gives the sample service, and a line to cite for each requirement.
STATUS = {"R1": "missing", "R2": "missing", "R3": "missing", "R4": "done", "R5": "missing", "R6": "done"}
CITE = {"R1": "saveFile", "R2": "submit", "R3": "convertAndScan", "R4": "notifyLearner(", "R5": "findByAssignment", "R6": "audit.log("}


def shown_line(prompt: str, needle: str) -> tuple[str, int]:
    """Find a real `path:line` for `needle` inside the numbered excerpts in the prompt."""
    path = None
    for line in prompt.splitlines():
        header = re.match(r"--- (\S+) \(lines", line)
        if header:
            path = header.group(1)
            continue
        numbered = re.match(r"\s*(\d+) \| (.*)", line)
        if numbered and path and needle in numbered.group(2):
            return path, int(numbered.group(1))
    raise AssertionError(f"{needle} not shown in prompt")


def compliance_answer(prompt: str, status: str | None = None) -> str:
    rid = re.search(r"Requirement (R\d+)", prompt).group(1)
    criteria = re.findall(r"^- (.+)$", prompt.split("Code excerpts")[0], flags=re.M)
    status = status or STATUS[rid]
    path, line = shown_line(prompt, CITE[rid])
    findings = []
    for i, c in enumerate(criteria):
        # with status "partial" (used by some tests), the first criterion is met and the rest are not
        met = status == "done" or (status == "partial" and i == 0)
        findings.append({"criterion": c, "met": met, "explanation": "checked against the excerpt",
                         "evidence": [{"path": path, "line": line, "note": "relevant code"}]})
    return json.dumps({"requirement_id": rid, "status": status, "summary": f"{rid} is {status}",
                       "findings": findings, "improvements": ["Add a test for this requirement."]})


WEAK_PRD = ROOT / "examples" / "prd" / "weak_prd.md"


def requirement_block(prompt: str) -> tuple[str, list[str]]:
    """The requirement ID and criteria from a PRD-lint prompt."""
    block = prompt.split("<requirement>")[1].split("</requirement>")[0]
    rid = re.search(r"(R\d+):", block).group(1)
    return rid, re.findall(r"^- (.+)$", block, flags=re.M)


def lint_answer(prompt: str) -> str:
    """What a careful PM reviewer says about each requirement of the sample PRDs."""
    rid, criteria = requirement_block(prompt)
    issues, rewrites = [], []
    if rid == "R7":
        issues.append({"type": "missing_edge_case", "severity": "medium", "criterion": None,
                       "explanation": "No behaviour is defined for a failed or interrupted upload."})
        rewrites = [{"original": criteria[0],
                     "suggested": "The submit request responds within 2 seconds at the 95th percentile for files up to 20 MB."},
                    {"original": criteria[1],
                     "suggested": "The upload page passes WCAG 2.1 AA checks in the latest Chrome and Safari and in the Android app."}]
    if rid == "R8":
        issues.append({"type": "conflict", "severity": "high", "criterion": criteria[0], "conflicts_with": ["R2"],
                       "explanation": "R2 rejects submissions after the deadline with HTTP 409; this criterion accepts them."})
        issues.append({"type": "untestable", "severity": "medium", "criterion": criteria[1],
                       "explanation": "'Informed' does not say how, when or through which channel."})
        rewrites = [{"original": criteria[1],
                     "suggested": "When a late submission is accepted, each evaluator gets an in-app notification within 1 minute."}]
    return json.dumps({"requirement_id": rid, "issues": issues, "rewrites": rewrites})


# Which assertion tests a criterion in the sample service (see examples/expected_traceability.json): only R4.
# R6's test asserts only the submission ID, not the other fields the criterion requires, so it does not count.
TESTED = {"R4": "sent.some"}


def trace_answer(prompt: str) -> str:
    rid = re.search(r"Requirement (R\d+)", prompt).group(1)
    criteria = re.findall(r"^- (.+)$", prompt.split("TEST EXCERPTS")[0], flags=re.M)
    entries = []
    for c in criteria:
        if rid in TESTED and TESTED[rid] in prompt:
            path, line = shown_line(prompt, TESTED[rid])
            entries.append({"criterion": c, "tests": [{"path": path, "line": line, "reason": "asserts it"}], "suggested_tests": []})
        else:
            entries.append({"criterion": c, "tests": [], "suggested_tests": [
                {"title": f"{rid} happy path", "given": "a learner with an open assignment", "when": "they submit",
                 "then": "the criterion holds"}]})
    return json.dumps({"requirement_id": rid, "criteria": entries})


def answer(system: str, user: str) -> str:
    """One fake model for every agent, routed by the agent's system prompt."""
    from spec2code import agents

    if system == agents.PRD_LINT_SYSTEM:
        return lint_answer(user)
    if system == agents.TRACE_SYSTEM:
        return trace_answer(user)
    if system == agents.VERIFIER_SYSTEM:
        return verifier_holds(user)
    return compliance_answer(user)


def verifier_holds(prompt: str) -> str:
    rid = re.search(r"Requirement (R\d+)", prompt).group(1)
    return json.dumps({"requirement_id": rid, "verdict_holds": True, "counter_arguments": [],
                       "summary": "No counter-evidence in the excerpts."})
