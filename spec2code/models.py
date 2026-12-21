"""Typed contracts passed between agents. Every LLM output is validated against one of these."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["done", "partial", "missing"]
Risk = Literal["low", "medium", "high"]


class Requirement(BaseModel):
    id: str
    title: str
    criteria: list[str]
    scope: list[str] = Field(default_factory=list, description="Files the PM/lead expects this requirement to touch")


class CodeChunk(BaseModel):
    path: str
    start_line: int
    end_line: int
    name: str
    text: str

    @property
    def ref(self) -> str:
        return f"{self.path}:{self.start_line}-{self.end_line}"


# ---------- compliance agent output ----------

class Evidence(BaseModel):
    path: str
    line: int = Field(description="A line number inside one of the code excerpts shown")
    note: str


class CriterionFinding(BaseModel):
    criterion: str
    met: bool
    explanation: str
    evidence: list[Evidence] = Field(default_factory=list)


class ComplianceResult(BaseModel):
    requirement_id: str
    status: Status
    summary: str
    findings: list[CriterionFinding]
    improvements: list[str] = Field(default_factory=list, description="Edge cases, tests, performance or security suggestions")


# ---------- verifier (critic) output ----------

class CounterArgument(BaseModel):
    criterion: str = Field(description="The acceptance criterion, quoted exactly")
    judged_met: bool = Field(description="What the first reviewer decided for this criterion")
    argument: str = Field(min_length=1, description="Why that decision is wrong")
    evidence: list[Evidence] = Field(description="Lines inside the excerpts that support the argument")


class VerifierResult(BaseModel):
    requirement_id: str
    verdict_holds: bool = Field(description="false only if at least one counter-argument is backed by evidence in the excerpts")
    counter_arguments: list[CounterArgument] = Field(default_factory=list)
    summary: str


# ---------- prompt-injection findings (deterministic) ----------

class InjectionFinding(BaseModel):
    path: str
    line: int
    text: str
    targets: list[str] = Field(default_factory=list, description="Requirement IDs it names; empty = any requirement")


# ---------- final, per-requirement assessment (assembled in code) ----------

FinalStatus = Literal["done", "partial", "missing", "needs_review"]


class Assessment(BaseModel):
    """The judged status after self-consistency voting and the verifier. Built in code from validated LLM outputs."""

    requirement_id: str
    status: FinalStatus
    judged_status: Status | None = Field(default=None, description="The majority verdict, even if it was then sent to a human")
    confidence: float = Field(description="Share of the judge runs that agree with the majority")
    samples: int
    votes: dict[str, int] = Field(default_factory=dict)
    result: ComplianceResult | None = None
    verifier: VerifierResult | None = None
    verifier_error: str | None = None
    provider_errors: int = Field(default=0, description="Judge or verifier calls the provider never answered (run incomplete)")
    review_reasons: list[str] = Field(default_factory=list)
    injection_warnings: list[str] = Field(default_factory=list)


# ---------- traceability agent output ----------

class TestLink(BaseModel):
    __test__ = False  # not a pytest class

    path: str
    line: int = Field(description="The assertion line inside the TEST excerpts that checks this criterion's expected outcome")
    reason: str


class TestCaseSuggestion(BaseModel):
    """A test case described in words. Spec2Code never writes test code."""

    __test__ = False  # not a pytest class

    title: str = Field(min_length=1)
    given: str = Field(min_length=1)
    when: str = Field(min_length=1)
    then: str = Field(min_length=1)


class CriterionTrace(BaseModel):
    criterion: str
    tests: list[TestLink] = Field(default_factory=list, description="Tests that assert this criterion's expected outcome")
    suggested_tests: list[TestCaseSuggestion] = Field(default_factory=list, description="Only when no test exercises it: 1-3 cases")


class TraceResult(BaseModel):
    requirement_id: str
    criteria: list[CriterionTrace]


class TraceRow(BaseModel):
    """One row of the traceability matrix: criterion -> code evidence -> tests. Assembled in code, not by the LLM."""

    requirement_id: str
    criterion: str
    met: bool | None = None
    code_evidence: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    status: Literal["tested", "untested", "not checked"]
    suggested_tests: list[TestCaseSuggestion] = Field(default_factory=list)


# ---------- PRD quality agent output ----------

IssueType = Literal["vague", "untestable", "missing_edge_case", "conflict", "missing_scope"]
Severity = Literal["low", "medium", "high"]


class PRDIssue(BaseModel):
    type: IssueType
    severity: Severity
    criterion: str | None = Field(default=None, description="Exact acceptance criterion text, or null for the whole requirement")
    explanation: str = Field(min_length=1)
    conflicts_with: list[str] = Field(default_factory=list, description="For type 'conflict': IDs of the other requirements involved")
    source: Literal["llm", "rule"] = Field(default="llm", description="Set by Spec2Code; leave as 'llm'")


class CriterionRewrite(BaseModel):
    original: str = Field(description="The exact acceptance criterion text being rewritten")
    suggested: str = Field(min_length=1, description="A specific, measurable, testable version of the criterion")


class RequirementReview(BaseModel):
    requirement_id: str
    issues: list[PRDIssue] = Field(default_factory=list)
    rewrites: list[CriterionRewrite] = Field(default_factory=list)

    @property
    def verdict(self) -> Literal["ready", "needs work", "not testable"]:
        sev = {i.severity for i in self.issues}
        return "not testable" if "high" in sev else "needs work" if "medium" in sev else "ready"


# ---------- scope guard output ----------

class ScopeWarning(BaseModel):
    path: str
    risk: Risk
    reason: str
    dependents: list[str] = Field(default_factory=list)


class ScopeReport(BaseModel):
    allowed: list[str]
    changed: list[str]
    warnings: list[ScopeWarning]
    overall_risk: Risk
