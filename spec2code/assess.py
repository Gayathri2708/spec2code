"""Judge a requirement with self-consistency, then let a verifier try to prove the verdict wrong.

1. The compliance agent judges the requirement N times (default 3) at a higher temperature (default 0.7).
   The majority status wins; confidence = share of runs that agree with it. A run whose output never validates
   counts as a disagreeing vote. Below the minimum confidence (default 0.67), or with no majority, the requirement
   goes to a human ("needs_review") instead of being guessed.
2. A separate verifier agent sees the same excerpts and the majority verdict and looks only for reasons it is wrong.
   A counter-argument backed by lines in the excerpts downgrades the requirement to "needs_review"; both arguments are
   kept so a person can decide quickly.
"""

from __future__ import annotations

from collections import Counter

from .agents import check_compliance, verify_compliance
from .llm import LLM, LLMError, ProviderError
from .models import Assessment, CodeChunk, ComplianceResult, Requirement

DEFAULT_SAMPLES = 3
DEFAULT_TEMPERATURE = 0.7
DEFAULT_MIN_CONFIDENCE = 0.67


def judge(llm: LLM, req: Requirement, chunks: list[CodeChunk], samples: int = DEFAULT_SAMPLES,
          temperature: float = DEFAULT_TEMPERATURE, min_confidence: float = DEFAULT_MIN_CONFIDENCE,
          warning: str = "") -> Assessment:
    """Run the compliance agent `samples` times and take the majority, or hand it to a human."""
    samples = max(1, samples)
    runs: list[ComplianceResult] = []
    errors: list[str] = []
    provider_errors = 0
    for _ in range(samples):
        try:
            # a single run keeps the client's low default temperature; several runs need variety to measure agreement
            runs.append(check_compliance(llm, req, chunks, temperature=temperature if samples > 1 else None, warning=warning))
        except LLMError as e:
            errors.append(str(e))
            provider_errors += isinstance(e, ProviderError)

    votes = Counter(r.status for r in runs)
    ranked = votes.most_common()
    if errors:
        votes["invalid"] = len(errors)
    base = {"requirement_id": req.id, "samples": samples, "votes": dict(votes), "provider_errors": provider_errors}
    if not ranked:
        return Assessment(**base, status="needs_review", confidence=0.0,
                          review_reasons=[f"No valid answer in {samples} attempt(s): {errors[-1]}"])

    top_status, top_count = ranked[0]
    tie = len(ranked) > 1 and ranked[1][1] == top_count
    # rounded so that "2 of 3 agree" (0.666...) meets the documented 0.67 threshold
    confidence = round(top_count / samples, 2)
    a = Assessment(**base, status=top_status, judged_status=None if tie else top_status, confidence=confidence,
                   result=next(r for r in runs if r.status == top_status))
    if tie:
        a.status = "needs_review"
        a.review_reasons.append(f"No majority: the judge runs split {_votes(votes)}.")
    elif confidence < min_confidence:
        a.status = "needs_review"
        a.review_reasons.append(f"Low confidence: only {top_count} of {samples} judge runs agreed ({_votes(votes)}).")
    return a


def verify(llm: LLM, req: Requirement, chunks: list[CodeChunk], a: Assessment, warning: str = "") -> Assessment:
    """Let the critic try to prove a confident verdict wrong. Low-confidence verdicts are already with a human."""
    if a.status == "needs_review" or a.result is None:
        return a
    a = a.model_copy(deep=True)
    try:
        a.verifier = verify_compliance(llm, req, chunks, a.result, warning=warning)
    except LLMError as e:
        a.verifier_error = str(e)
        a.provider_errors += isinstance(e, ProviderError)
    if a.verifier and not a.verifier.verdict_holds:
        a.status = "needs_review"
        a.review_reasons.append("The verifier found evidence that the verdict may be wrong; both arguments are shown.")
    return a


def assess(llm: LLM, req: Requirement, chunks: list[CodeChunk], samples: int = DEFAULT_SAMPLES,
           temperature: float = DEFAULT_TEMPERATURE, min_confidence: float = DEFAULT_MIN_CONFIDENCE,
           verify_verdict: bool = True) -> Assessment:
    a = judge(llm, req, chunks, samples, temperature, min_confidence)
    return verify(llm, req, chunks, a) if verify_verdict else a


def _votes(votes: Counter) -> str:
    return ", ".join(f"{k} {v}" for k, v in votes.most_common())
