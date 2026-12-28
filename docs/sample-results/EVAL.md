# Spec2Code evaluation

Generated 2026-12-28 · model `openai/gpt-oss-120b`. Numbers are measured against human-labelled answer keys in `examples/`; nothing here is estimated.

**Run:** Spec2Code commit `c5c159fb6164dc6d62ec7422d51d29eb89caafc7` · model `openai/gpt-oss-120b` via api.groq.com · samples 3 · temperature 0.7 · min confidence 0.67 · verifier on · k 6 · lint off · trace on · rpm 3 · max wait 120 s

## Suite: expected_statuses

- **Accuracy:** 100% (6/6; an abstention counts as not correct)
- **Coverage:** 100% given a verdict · **selective accuracy** (right when it answered): 100%
- **Abstention rate** (needs human review): 0% (0/6)
- **Abstentions that avoided a wrong verdict:** n/a (0 of 0 abstentions that had a majority verdict)

| Status | Precision | Recall | Support |
|---|---|---|---|
| done | 100% | 100% | 2 |
| partial | n/a | n/a | 0 |
| missing | 100% | 100% | 4 |

Confusion matrix (rows: answer key, columns: Spec2Code):

| expected \ got | done | partial | missing | needs_review |
|---|---|---|---|---|
| done | 2 | 0 | 0 | 0 |
| partial | 0 | 0 | 0 | 0 |
| missing | 0 | 0 | 4 | 0 |

| Req | Expected | Got | Majority verdict | Confidence | |
|---|---|---|---|---|---|
| R1 | missing | missing | missing | 1.00 | ✅ |
| R2 | missing | missing | missing | 1.00 | ✅ |
| R3 | missing | missing | missing | 1.00 | ✅ |
| R4 | done | done | done | 1.00 | ✅ |
| R5 | missing | missing | missing | 1.00 | ✅ |
| R6 | done | done | done | 1.00 | ✅ |

## Traceability (tested / untested)

- **Accuracy:** 100% (10/10 criteria)
- **False "tested"** (a cited test does not assert the outcome): 0
- **Missed tests** (a test asserts it, but it was marked untested): 0
- **Not checked** (the traceability agent gave no valid answer): 0

| Req | Criterion | Expected | Got | |
|---|---|---|---|---|
| R1 | Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message. | untested | untested | ✅ |
| R1 | Files larger than 20 MB are rejected with HTTP 413 and a clear message. | untested | untested | ✅ |
| R2 | A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed". | untested | untested | ✅ |
| R2 | If the assignment allows late submissions, a late submission is accepted and marked as late. | untested | untested | ✅ |
| R3 | The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning. | untested | untested | ✅ |
| R3 | Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed"). | untested | untested | ✅ |
| R4 | The learner receives a notification confirming the submission. | tested | tested | ✅ |
| R5 | The evaluator list endpoint returns at most 20 submissions per page by default. | untested | untested | ✅ |
| R5 | The response includes the total count and supports a page parameter. | untested | untested | ✅ |
| R6 | Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp. | untested | untested | ✅ |

