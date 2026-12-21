from conftest import PRD, SAMPLE

from spec2code.depgraph import build_graph, dependents
from spec2code.prd import parse_prd
from spec2code.repo import CodeIndex
from spec2code.scope_guard import check_scope, explain


def test_prd_parses_all_requirements_with_scope():
    reqs = parse_prd(PRD.read_text())
    assert [r.id for r in reqs] == ["R1", "R2", "R3", "R4", "R5", "R6"]
    assert len(reqs[0].criteria) == 2
    assert "src/services/storage.js" in reqs[0].scope


def test_prd_without_criteria_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="R9"):
        parse_prd("### R9: Something\nScope: a.js\n")


def test_search_finds_the_relevant_code():
    index = CodeIndex(SAMPLE)
    reqs = {r.id: r for r in parse_prd(PRD.read_text())}
    paths = {c.path for c in index.evidence_for(reqs["R6"], k=4)}
    assert "src/lib/audit.js" in paths or "src/services/submissionService.js" in paths
    names = {c.name for c in index.evidence_for(reqs["R5"], k=4)}
    assert names & {"listForAssignment", "findByAssignment", "handle"}


def test_dependency_graph_finds_everything_that_uses_the_shared_client():
    graph = build_graph(SAMPLE)
    users = dependents(graph, "src/lib/apiClient.js")
    for expected in ("src/auth/session.js", "src/notifications/notify.js", "src/routes/assignments.js", "src/app.js"):
        assert expected in users


def test_scope_guard_low_risk_when_change_stays_in_scope():
    graph = build_graph(SAMPLE)
    report = check_scope(["src/models/submission.js", "test/pagination.test.js"],
                         ["src/models/submission.js", "src/services/submissionService.js", "src/routes/assignments.js"], graph)
    # submission.js is used by submissionService (in scope) and, transitively, by app.js and tests (outside)
    assert report.overall_risk in {"low", "medium"}
    assert all(w.path != "test/pagination.test.js" for w in report.warnings)


def test_scope_guard_flags_shared_code_outside_scope_as_high():
    graph = build_graph(SAMPLE)
    report = check_scope(["src/services/submissionService.js", "src/lib/apiClient.js"],
                         ["src/services/submissionService.js"], graph)
    assert report.overall_risk == "high"
    warning = next(w for w in report.warnings if w.path == "src/lib/apiClient.js")
    assert "src/auth/session.js" in warning.dependents
    assert "senior engineer" in explain(report)
