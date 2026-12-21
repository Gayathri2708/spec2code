"""Traceability matrix: acceptance criterion -> code evidence (file:line) -> tests that exercise it.

Candidate tests are found in code (the same TF-IDF search as product code, over test files only). The traceability
agent decides which candidates really exercise each criterion and must cite a line it was shown. Criteria without a
test are marked "untested" and get Given/When/Then suggestions as text. No test files are ever written.
"""

from __future__ import annotations

from .agents import trace_tests
from .llm import LLM, LLMError
from .models import ComplianceResult, Requirement, TraceRow
from .repo import CodeIndex


def test_candidates(tests: CodeIndex, req: Requirement, result: ComplianceResult | None, code: CodeIndex,
                    k: int = 4) -> list:
    """Tests that mention the requirement or call the functions cited as its evidence."""
    cited = set()
    if result:
        for f in result.findings:
            for e in f.evidence:
                chunk = code.chunk_at(e.path, e.line)
                if chunk and not chunk.name.startswith("("):
                    cited.add(chunk.name)
    query = " ".join([req.title, *req.criteria, *sorted(cited)])
    return tests.search(query, k=k)


def trace_requirement(llm: LLM, req: Requirement, result: ComplianceResult | None, code: CodeIndex,
                      tests: CodeIndex) -> tuple[list[TraceRow], str | None]:
    evidence = [[f"{e.path}:{e.line}" for e in f.evidence] for f in result.findings] if result else [[] for _ in req.criteria]
    met = [f.met for f in result.findings] if result else [None for _ in req.criteria]
    candidates = test_candidates(tests, req, result, code)
    try:
        trace = trace_tests(llm, req, candidates, evidence)
    except LLMError as e:
        return [TraceRow(requirement_id=req.id, criterion=c, met=m, code_evidence=ev, status="not checked")
                for c, m, ev in zip(req.criteria, met, evidence, strict=True)], str(e)
    rows = []
    for c, m, ev, t in zip(req.criteria, met, evidence, trace.criteria, strict=True):
        names = {(x.path, x.line): (tests.chunk_at(x.path, x.line).name if tests.chunk_at(x.path, x.line) else "") for x in t.tests}
        rows.append(TraceRow(
            requirement_id=req.id, criterion=c, met=m, code_evidence=ev,
            tests=[f"{p}:{line}" + (f" ({names[(p, line)]})" if names[(p, line)] else "") for p, line in names],
            status="tested" if t.tests else "untested", suggested_tests=t.suggested_tests,
        ))
    return rows, None
