"""Command line: spec2code {demo-setup, lint-prd, analyze, review-pr, scope, eval, eval-suite}.

Spec2Code checks code written by people; it never writes product code.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import pipeline, review
from . import workspace as ws
from .llm import LLM

HERE = Path(__file__).resolve().parent.parent
DEMO_BRANCH = "feature/r5-pagination"


def _load_dotenv() -> None:
    import os

    env = Path(".env")
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


def cmd_demo_setup(args) -> None:
    target = Path(args.target)
    if target.exists():
        sys.exit(f"{target} already exists; remove it or choose another --target.")
    shutil.copytree(HERE / "examples" / "assignments-service", target)
    ws.git(target, "init", "-b", "main")
    ws.git(target, "add", "-A")
    ws.git(target, "-c", "user.name=Spec2Code", "-c", "user.email=spec2code@example.com", "commit", "-m", "Initial sample service")
    # a fixed, human-style pull request for the review-pr demo (see examples/demo/README.md)
    ws.git(target, "checkout", "-q", "-b", DEMO_BRANCH)
    shutil.copytree(HERE / "examples" / "demo" / "feature-r5-pagination", target, dirs_exist_ok=True)
    ws.git(target, "add", "-A")
    ws.git(target, "-c", "user.name=Demo Engineer", "-c", "user.email=engineer@example.com", "commit", "-m",
           "R5: paginate the evaluator submission list")
    ws.git(target, "checkout", "-q", "main")
    print(f"Sample repository ready at {target} (git, branch main) with a pull-request branch '{DEMO_BRANCH}'.")


def settings_from(args) -> pipeline.Settings:
    return pipeline.Settings(samples=args.samples, temperature=args.temperature, min_confidence=args.min_confidence,
                             verify=not args.no_verify, trace=not getattr(args, "no_trace", False),
                             lint=not getattr(args, "skip_lint", True))


def positive_rpm(value: str) -> float:
    rpm = float(value)
    if rpm <= 0:
        raise argparse.ArgumentTypeError("--rpm must be greater than 0")
    return rpm


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if seconds <= 0:
        raise argparse.ArgumentTypeError("--max-wait must be greater than 0")
    return seconds


def add_rpm_option(s: argparse.ArgumentParser) -> None:
    s.add_argument("--rpm", type=positive_rpm, help="at most this many LLM requests per minute, retries included "
                   "(e.g. 20), to stay under a provider's per-minute limit instead of retrying; default: no spacing")
    s.add_argument("--max-wait", type=positive_seconds, help="when rate-limited, wait as long as the provider's "
                   "retry-after asks, up to this many seconds (e.g. 1200); if it asks for longer, stop that call at once. "
                   "Default: wait at most 30 s and retry")


def llm_from(args) -> LLM:
    llm = LLM.from_env()
    llm.rpm = getattr(args, "rpm", None)
    llm.max_wait = getattr(args, "max_wait", None)
    return llm


def print_provider_errors(state: dict) -> None:
    errors = state.get("provider_errors") or []
    if errors:
        final = sum(1 for e in errors if e.get("final"))
        print(f"Provider rejected {len(errors)} request(s); {final} got no answer after every retry. "
              "Status and rate-limit headers are in results.json under provider_errors.")


def add_judge_options(s: argparse.ArgumentParser) -> None:
    s.add_argument("--samples", type=int, default=3, help="self-consistency: judge runs per requirement (default 3; 1 disables)")
    s.add_argument("--temperature", type=float, default=0.7, help="temperature of the judge runs when --samples > 1 (default 0.7)")
    s.add_argument("--min-confidence", type=float, default=0.67, help="below this share of agreeing runs, ask a human (default 0.67)")
    s.add_argument("--no-verify", action="store_true", help="skip the verifier (critic) agent")
    add_rpm_option(s)


def print_statuses(state: dict) -> None:
    counts: dict[str, int] = {}
    for r in state["results"].values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    review = [rid for rid, r in state["results"].items() if r["status"] == "needs_review"]
    print(f"Checked {len(state['results'])} requirements: {counts}. Needs human review: {review or 'none'}")


def cmd_analyze(args) -> None:
    runner = pipeline.analyze
    if args.engine == "graph":
        from . import graph

        runner = graph.analyze
    state = runner(Path(args.repo), Path(args.prd), Path(args.run), llm_from(args), settings_from(args))
    print_statuses(state)
    if not args.no_trace:
        untested = sum(1 for r in state["traceability"] if r["status"] == "untested")
        print(f"Traceability: {untested} of {len(state['traceability'])} criteria have no test. See {Path(args.run) / 'TRACEABILITY.md'}")
    u = state["usage"]
    print(f"LLM usage: {u['calls']} calls, {u['retries']} retries, {u['prompt_tokens'] + u['completion_tokens']} tokens, {u['seconds']:.1f}s")
    print_provider_errors(state)
    print(f"Report: {Path(args.run) / 'REPORT.md'}")


def cmd_lint_prd(args) -> None:
    state = pipeline.lint_prd(Path(args.prd), Path(args.out), llm_from(args))
    verdicts = {rid: r["verdict"] for rid, r in state["reviews"].items()}
    print(f"Reviewed {len(verdicts) + len(state['failures'])} requirements: {verdicts}. Needs human review: {list(state['failures'])}")
    print_provider_errors(state)
    print(f"PRD review: {Path(args.out) / 'PRD_REVIEW.md'}")


def _print_review(result: dict, base: str) -> None:
    print(f"Reviewed {', '.join(result['claimed'])} against {base}: overall risk {result['overall_risk'].upper()}")
    for reason in result["risk_reasons"]:
        print(f"  - {reason}")
    print(f"Review: {result['review_path']}")


def cmd_review_pr(args) -> None:
    pr_text = Path(args.pr_body_file).read_text(encoding="utf-8") if args.pr_body_file else None
    if args.engine == "graph":
        return _review_with_graph(args, pr_text)
    result = review.review_pr(Path(args.repo), args.base, Path(args.prd), Path(args.run), llm_from(args),
                              requirements=args.requirements, pr_text=pr_text, settings=settings_from(args))
    _print_review(result, args.base)
    print_provider_errors(result)
    if args.post:
        print(review.post_review(Path(args.repo), Path(result["review_path"]), args.pr) or "Comment posted.")
    else:
        print("Not posted (pass --post to add it as a PR comment).")


def _review_with_graph(args, pr_text: str | None) -> None:
    """LangGraph run with a human checkpoint: the graph pauses before posting until a person answers."""
    from . import graph

    run = graph.ReviewRun(Path(args.repo), args.base, Path(args.prd), Path(args.run), llm_from(args),
                          requirements=args.requirements, pr_text=pr_text, settings=settings_from(args),
                          post=args.post, pr=args.pr)
    out = run.start()
    _print_review(out["review"], args.base)
    if not out["pending"]:
        print("Not posted (pass --post to add it as a PR comment).")
        return
    q = out["pending"]
    if args.yes:
        answer = "yes"
    elif sys.stdin.isatty():
        answer = input(f"{q['question']} PR {q['pr'] or '(current branch)'}, overall risk {q['overall_risk'].upper()}. "
                       f"Read {q['review_path']} first. [y/N] ")
    else:
        answer = "no"
        print("No terminal to confirm, so nothing was posted. Re-run with --yes to approve posting.")
    done = run.resume(answer)
    print(f"Comment posted: {done['posted']}" if done["approved"] else "Not posted: a person declined at the checkpoint.")


def cmd_scope(args) -> None:
    allowed = [a.strip() for a in args.allowed.split(",") if a.strip()]
    print(pipeline.scope_only(Path(args.repo), args.base, allowed))


def print_metrics(name: str, m: dict) -> None:
    for row in m["rows"]:
        mark = "PASS" if row["match"] else ("ABSTAIN" if row["got"] == "needs_review" else "FAIL")
        print(f"  {mark:7} {row['id']}: expected {row['expected']}, got {row['got']}"
              + (f" (majority verdict {row['judged']})" if row["got"] == "needs_review" and row["judged"] else ""))
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"  # noqa: E731
    print(f"[{name}] accuracy {pct(m['accuracy'])} on {m['cases']} | abstained {pct(m['abstention_rate'])} | "
          f"selective accuracy {pct(m['selective_accuracy'])} | abstentions that avoided a wrong verdict "
          f"{pct(m['abstentions_that_avoided_a_wrong_verdict'])}"
          + (f" | injection cases fooled: {len(m['fooled'])}/{m['adversarial_cases']}" if m["adversarial_cases"] else ""))
    if m.get("incomplete"):
        print(f"  INCOMPLETE [{name}]: not a measurement. Rerun when the provider limit has reset.")
        for reason in m["incomplete"]:
            print(f"    - {reason}")


def cmd_eval(args) -> None:
    result = pipeline.evaluate(Path(args.run), Path(args.expected), Path(args.expected_trace))
    print_metrics(Path(args.expected).stem, result)
    t = result.get("traceability")
    if t:
        print(f"[traceability] tested/untested accuracy {t['accuracy']:.0%} ({t['correct']}/{t['cases']} criteria) | "
              f"false 'tested': {len(t['false_tested'])} | missed tests: {len(t['missed_tests'])} | not checked: {t['not_checked']}")
        for item in t["false_tested"]:
            print(f"  FALSE TESTED  {item}")
        for item in t["missed_tests"]:
            print(f"  MISSED TEST   {item}")
    print(f"Details: {Path(args.run) / 'EVAL.md'}")


def cmd_eval_suite(args) -> None:
    import os

    if not os.environ.get("LLM_API_KEY"):
        print("LLM_API_KEY is not set: skipping the accuracy evaluation and regression gate (nothing was measured).")
        return
    from .evaluation import SUITES

    by_name = {suite.name: suite for suite in SUITES}
    suites = [by_name[name] for name in args.suite] if args.suite else SUITES
    if args.update_baseline and sorted(x.name for x in suites) != sorted(by_name):
        sys.exit("--update-baseline needs every suite in one run; drop --suite or list all of them.")
    baseline_path = Path(args.baseline)
    baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else {}
    out = Path(args.out)
    s = settings_from(args)
    llm = llm_from(args)
    result = pipeline.eval_suite(out, llm, s, suites=suites, baseline=baseline)
    for name, m in result["results"].items():
        print_metrics(name, m)
    for note in result["notes"]:
        print(f"Note: {note}")
    print_provider_errors({"provider_errors": llm.provider_errors})
    print(f"Details: {out / 'EVAL.md'}")
    if args.update_baseline:
        if result["failures"]:
            sys.exit("Not updating the baseline: the gate failed. " + "; ".join(result["failures"]))
        from .evaluation import new_baseline

        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(new_baseline(result["results"], llm.model, result["settings"], result["run"]), indent=2) + "\n")
        print(f"Baseline updated: {baseline_path}")
    elif result["failures"]:
        sys.exit("Regression gate FAILED: " + "; ".join(result["failures"]))
    else:
        print("Regression gate passed.")


def main(argv: list[str] | None = None) -> None:
    _load_dotenv()
    p = argparse.ArgumentParser(prog="spec2code", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("demo-setup", help="copy the sample service into a fresh git repo")
    s.add_argument("--target", default="demo-repo")
    s.set_defaults(func=cmd_demo_setup)

    s = sub.add_parser("lint-prd", help="review the PRD for vague, untestable, conflicting or unscoped requirements")
    s.add_argument("--prd", required=True)
    s.add_argument("--out", default="runs/prd-review", help="folder for PRD_REVIEW.md")
    add_rpm_option(s)
    s.set_defaults(func=cmd_lint_prd)

    s = sub.add_parser("analyze", help="check the code against the PRD and write REPORT.md")
    s.add_argument("--repo", required=True)
    s.add_argument("--prd", required=True)
    s.add_argument("--run", default="runs/latest", help="folder for this run's outputs")
    s.add_argument("--no-trace", action="store_true", help="skip the traceability matrix (fewer LLM calls)")
    s.add_argument("--skip-lint", action="store_true", help="skip the PRD quality review (fewer LLM calls)")
    s.add_argument("--engine", choices=["sequential", "graph"], default="sequential",
                   help="'graph' runs the same stages through LangGraph (pip install -e '.[graph]')")
    add_judge_options(s)
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("review-pr", help="review a human-written branch against the requirements it claims")
    s.add_argument("--repo", required=True, help="checked-out branch to review")
    s.add_argument("--base", default="main", help="base branch or commit to diff against (default main)")
    s.add_argument("--prd", required=True)
    s.add_argument("--requirements", help="comma-separated requirement IDs the PR claims, e.g. R1,R5")
    s.add_argument("--pr-body-file", help="file with the PR title and body; requirement IDs such as R5 are read from it")
    s.add_argument("--run", default="runs/review", help="folder for REVIEW.md and review.json")
    s.add_argument("--post", action="store_true", help="post REVIEW.md as a PR comment with `gh pr comment` (off by default)")
    s.add_argument("--pr", help="PR number or URL for --post (default: the PR of the current branch)")
    s.add_argument("--no-trace", action="store_true", help="skip the test traceability check")
    s.add_argument("--engine", choices=["sequential", "graph"], default="sequential",
                   help="'graph' runs through LangGraph and pauses for a human before posting")
    s.add_argument("--yes", action="store_true", help="with --engine graph --post: approve posting at the checkpoint")
    add_judge_options(s)
    s.set_defaults(func=cmd_review_pr)

    s = sub.add_parser("scope", help="scope guard only: compare the current branch with a base branch")
    s.add_argument("--repo", required=True)
    s.add_argument("--base", default="main")
    s.add_argument("--allowed", required=True, help="comma-separated files the change is allowed to touch")
    s.set_defaults(func=cmd_scope)

    s = sub.add_parser("eval", help="score a run against a human answer key: accuracy, precision/recall, confusion, abstentions")
    s.add_argument("--run", default="runs/latest")
    s.add_argument("--expected", default=str(HERE / "examples" / "expected_statuses.json"))
    s.add_argument("--expected-trace", default=str(HERE / "examples" / "expected_traceability.json"),
                   help="traceability answer key; used when the run has a traceability matrix")
    s.set_defaults(func=cmd_eval)

    s = sub.add_parser("eval-suite", help="run the sample and adversarial suites and the regression gate (needs LLM_API_KEY)")
    s.add_argument("--out", default="runs/eval")
    s.add_argument("--baseline", default=str(HERE / "evals" / "baseline.json"))
    s.add_argument("--update-baseline", action="store_true", help="record this run as the new baseline")
    s.add_argument("--suite", action="append", choices=["sample", "adversarial"],
                   help="run only this suite; repeat to choose the order (default: sample, then adversarial)")
    add_judge_options(s)
    s.set_defaults(func=cmd_eval_suite, no_trace=True)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except (ValueError, PermissionError, RuntimeError, ImportError, ws.GitError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
