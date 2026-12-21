# Handoff: Spec2Code v2

This is Spec2Code v2, published as a single commit on `main`. It turns Spec2Code into a requirement-assurance tool. **It never writes product code.** People write the code; the agents check it against the PRD, explain gaps with `file:line` evidence, warn about risky scope, and measure their own accuracy.

## What v2 contains

| Step | Feature | Main files |
|---|---|---|
| 0 | Code generation removed: no fix agent, no `fix` or `pr` commands, read-only git helpers | `agents.py`, `workspace.py` |
| 1 | `lint-prd`: static rules plus a PRD quality agent find vague or untestable criteria, missing edge cases, conflicts and missing scope, and suggest rewrites | `prd.py`, `agents.py`, `examples/prd/weak_prd.md` |
| 2 | Traceability: criterion → code evidence → tests. A test counts only if its cited line asserts the criterion's outcome. Untested criteria get Given/When/Then ideas as text. Scored by `eval` against `examples/expected_traceability.json` | `traceability.py`, `repo.py` |
| 3 | Self-consistency (3 judge runs at temperature 0.7, majority vote, confidence) and a verifier agent that tries to prove the verdict wrong. Uncertain cases go to "needs human review" | `assess.py` |
| 4 | `review-pr`: checks only the requirements a PR claims, runs the scope guard on the diff, writes `REVIEW.md` as a PR comment, and posts it only with `--post`. Includes a GitHub Action | `review.py`, `.github/workflows/spec2code-review.yml` |
| 5 | Evals: accuracy, precision/recall, confusion matrix, abstentions. Prompt-injection fixture and defences. Regression gate against `evals/baseline.json` | `evaluation.py`, `injection.py`, `examples/adversarial-service/` |
| 6 | LangGraph runner (`--engine graph`) with a human checkpoint before posting | `graph.py` |

Every LLM output is a Pydantic model checked in code (evidence must be in the excerpts shown, comments don't count as evidence, status must match the findings) and retried if invalid. Diffs, dependencies, test candidates and risk come from code, not the LLM.

## How to run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                     # set LLM_API_KEY; optional LLM_BASE_URL, LLM_MODEL

spec2code demo-setup --target demo-repo  # sample repo on main + PR branch feature/r5-pagination
spec2code lint-prd --prd examples/prd/weak_prd.md --out runs/prd
spec2code analyze --repo demo-repo --prd examples/prd/assignment_submission_v2.md --run runs/demo
git -C demo-repo checkout feature/r5-pagination
spec2code review-pr --repo demo-repo --base main --prd examples/prd/assignment_submission_v2.md \
    --pr-body-file examples/demo/PR_BODY.md --run runs/review      # add --post [--pr N] to comment
spec2code eval --run runs/demo --expected examples/expected_statuses.json
spec2code eval-suite --out runs/eval     # sample + adversarial suites and the regression gate
spec2code eval-suite --update-baseline   # record a real run as the CI baseline
spec2code scope --repo demo-repo --base main --allowed src/models/submission.js   # no LLM
```

Useful options for `analyze` and `review-pr`: `--samples`, `--temperature`, `--min-confidence`, `--no-verify`, `--no-trace`, `--engine graph`. `analyze` also has `--skip-lint`. `review-pr --engine graph --post` asks for a y/N before posting (`--yes` approves it in advance).

See `README.md` for details and `DEMO.md` for the 12-minute manager demo.

## What passed

- `ruff check .`: clean.
- `pytest -q`: 89 passed, with no network and no API key (a fake model stands in for the LLM; everything else runs for real).
- `npm test` passes in both `examples/assignments-service` and `examples/adversarial-service`.
- Every command in `DEMO.md`'s dry run worked through the real CLI with the fake model.

- First real run (`--samples 1 --no-verify`, Groq `openai/gpt-oss-120b`, 2026-12-21): status 5/6 before the R5 answer-key correction (the miss was a labelling error); traceability 8/10 when scored afterwards against the new key. See README, Accuracy.

## Not yet verified

- **Anything with a real model:** accuracy, abstention rate, whether the injection cases hold up, cost and run time. The README's Accuracy table and `evals/baseline.json` are empty until `spec2code eval-suite` is run with a key.
- **Rate limits:** whether the Groq free tier copes with about 6 calls per requirement (36 for the sample PRD). There is retry with backoff, but it hasn't been tested against the live service.
- **A low-confidence case in a real run** may not happen. `DEMO.md` says what to show if it doesn't.
- **The GitHub Action** has never run, and it is unconfirmed whether `pull-requests: write` is exactly the permission `gh pr comment` needs.
- **Posting to a real PR** with `--post`: the tests stub the `gh` call.
- **LangGraph:** pinned to `>=1.3,<2` and tested with 1.3.5 only; other 1.x releases are untested.
- **The DocPilot and Relay numbers** in `DEMO.md` were carried over from the earlier version and not re-checked.

## Things to know

- A 2-of-3 vote (0.666…) is rounded to 0.67 so it meets the 0.67 threshold; 1 of 3 goes to a human.
- The `feature/r5-pagination` demo branch is a fixed demo file in `examples/demo/`, standing in for an engineer's PR. The tool itself does not generate code.
- The CI `eval-gate` job installs Spec2Code from the commit being tested. It runs only when started by hand (`workflow_dispatch`, with `--rpm 3`), never on push or for forks, but anyone with write access could change that code and then start it while the key is available.
