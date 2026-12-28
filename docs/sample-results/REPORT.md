# Requirement compliance report: assignment_submission_v2

Repository: `demo-repo` · Generated 2026-12-28 by Spec2Code

## Summary

6 requirements checked: **2 done, 0 partial, 4 missing**.

Confidence is the share of independent judge runs that agree. The verifier is a second agent that tries to prove the verdict wrong from the same code. Low confidence or a well-evidenced challenge sends the requirement to a person.

| ID | Requirement | Status | Confidence | Verifier | Summary |
|---|---|---|---|---|---|
| R1 | File type and size limits | ❌ Missing | 1.00 (3/3) | ✅ holds | The code does not perform any validation of file type or size, nor does it return the required HTTP 415 or 413 responses. |
| R2 | Deadline enforcement | ❌ Missing | 1.00 (3/3) | ✅ holds | The code does not enforce assignment deadlines nor handle late‑submission policies. |
| R3 | Fast submission with background processing | ❌ Missing | 1.00 (3/3) | ✅ holds | The current implementation processes conversion and virus scanning synchronously before responding and never uses a background status flow, so none of the acceptance criteria are satisfied. |
| R4 | Submission confirmation | ✅ Done | 1.00 (3/3) | ✅ holds | The submission service sends a learner notification after a successful submission, satisfying the confirmation requirement. |
| R5 | Paginated list for evaluators | ❌ Missing | 1.00 (3/3) | ✅ holds | The evaluator submissions endpoint does not implement pagination, does not limit results to 20 per page, and does not return total count or accept a page parameter. |
| R6 | Audit trail | ✅ Done | 1.00 (3/3) | ✅ holds | Submission service logs an audit entry containing learnerId, assignmentId, submissionId and a timestamp for every submission. |

## Details

### R1: File type and size limits

**Status:** ❌ Missing · **Confidence:** 1.00 (3/3), votes: missing 3 · **Verifier:** ✅ holds

**Findings:**
- ❌ **Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.**
  - The handler forwards the submitted file directly to submissionService without inspecting mimeType, and there is no logic that returns a 415 status.
  - Evidence: `src/routes/assignments.js:30`: File object is passed to submissionService.submit without mime type validation.
- ❌ **Files larger than 20 MB are rejected with HTTP 413 and a clear message.**
  - No size check is performed before storing the file; sizeBytes is stored as‑is.
  - Evidence: `src/routes/assignments.js:30`: File size is not validated before submission.
  - Evidence: `src/services/storage.js:4`: saveFile stores the file regardless of size.

**Verifier:** The code excerpts show no validation of mime type or file size before forwarding to submissionService, confirming both criteria are correctly marked as NOT MET.

**Suggested improvements:**
- Add mime type validation (allow only application/pdf and application/vnd.openxmlformats-officedocument.wordprocessingml.document) in the submission endpoint and return HTTP 415 with a descriptive error when rejected.
- Add size validation (e.g., if sizeBytes > 20 * 1024 * 1024) and return HTTP 413 with a clear message.
- Encapsulate validation logic in a dedicated service or middleware for reuse and testability.
- Write unit and integration tests covering accepted types/sizes and rejected cases (wrong mime, oversized files).
- Consider streaming uploads to avoid loading large files into memory and to enforce size limits early.

### R2: Deadline enforcement

**Status:** ❌ Missing · **Confidence:** 1.00 (3/3), votes: missing 3 · **Verifier:** ✅ holds

**Findings:**
- ❌ **A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed".**
  - The POST /assignments/:id/submissions handler directly calls submissionService.submit and always returns 201; there is no check of the assignment deadline and no 409 response.
  - Evidence: `src/routes/assignments.js:25`: Handler invokes submit without deadline logic
  - Evidence: `src/routes/assignments.js:34`: Always sends 201 on success
  - Evidence: `src/services/submissionService.js:7`: submit function lacks any deadline verification
- ❌ **If the assignment allows late submissions, a late submission is accepted and marked as late.**
  - The submission creation sets status 'submitted' and never records a 'late' flag; no logic checks assignment settings for late acceptance.
  - Evidence: `src/services/submissionService.js:12`: Creates submission with fixed status 'submitted'
  - Evidence: `src/services/submissionService.js:7`: No handling of late‑submission policy

**Verifier:** The code excerpts show no deadline check or 409 response in the POST /assignments/:id/submissions handler, and the submission service always creates a submission with status 'submitted' without any late flag or late‑submission logic. Therefore the first reviewer’s judgments that both criteria are NOT MET are correct.

**Suggested improvements:**
- Add deadline lookup (e.g., from Assignment model) in the POST handler and return 409 with message "Deadline has passed" when now > deadline.
- When an assignment permits late submissions, record a 'late' flag on the Submission (e.g., status='late' or a boolean) and adjust notifications.
- Write unit tests for on‑time, late‑allowed, and past‑deadline submissions covering response codes and payloads.
- Validate input timestamps and guard against clock skew; consider using server‑side time.
- Ensure error handling returns proper JSON error structure for 409 cases.

### R3: Fast submission with background processing

**Status:** ❌ Missing · **Confidence:** 1.00 (3/3), votes: missing 3 · **Verifier:** ✅ holds

**Findings:**
- ❌ **The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning.**
  - The submit function awaits `storage.convertAndScan` after saving the file, blocking the response until conversion and scanning complete.
  - Evidence: `src/services/submissionService.js:9`: await storage.saveFile(file);
  - Evidence: `src/services/submissionService.js:10`: await storage.convertAndScan(stored); // blocks response
- ❌ **Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed").**
  - The code creates the submission with a static status `'submitted'` and never sets a "processing" state or updates it later. No background job or queue is used.
  - Evidence: `src/services/submissionService.js:15`: status: 'submitted',
  - Evidence: `src/services/submissionService.js:8`: Comment indicates conversion/scanning happens before responding.

**Verifier:** The code excerpts confirm that the submit function awaits conversion and scanning before responding and that the submission status is set statically to 'submitted' with no background processing or status updates. Therefore the first reviewer's judgments of NOT MET for both criteria are accurate.

**Suggested improvements:**
- Refactor `submit` to: (a) save the file, (b) create a submission record with status `processing`, (c) return the submission immediately, and (d) enqueue a background job that performs conversion and virus scanning.
- Implement a background worker (e.g., using a message queue like Bull or a simple setImmediate) that calls `storage.convertAndScan`, updates the submission status to `ready` on success or `failed` on error.
- Add unit/integration tests verifying that the HTTP response is returned before conversion completes and that the status transitions correctly after the background job finishes.
- Include error handling in the background job to catch conversion or scan failures and record appropriate audit logs.
- Consider adding timeout and retry logic for the background processing to avoid hanging jobs.
- Ensure the API response includes a location or identifier so the client can poll or subscribe to status changes.

### R4: Submission confirmation

**Status:** ✅ Done · **Confidence:** 1.00 (3/3), votes: done 3 · **Verifier:** ✅ holds

**Findings:**
- ✅ **The learner receives a notification confirming the submission.**
  - In submit(), after creating the Submission record the code calls notifyLearner with a confirmation message, fulfilling the notification requirement.
  - Evidence: `src/services/submissionService.js:26`: await notifyLearner(learnerId, `Your assignment ${assignmentId} was submitted.`);

**Verifier:** The code calls await notifyLearner with a confirmation message after creating the submission, satisfying the requirement that the learner receives a notification.

**Suggested improvements:**
- Add error handling for notifyLearner failures (e.g., try/catch with retry or fallback)
- Write unit/integration tests that verify notifyLearner is called with the correct learnerId and message content
- Consider queuing the notification to avoid delaying the HTTP response if the notification service is slow
- Validate that the learnerId exists before attempting to send the notification to prevent silent failures

### R5: Paginated list for evaluators

**Status:** ❌ Missing · **Confidence:** 1.00 (3/3), votes: missing 3 · **Verifier:** ✅ holds

**Findings:**
- ❌ **The evaluator list endpoint returns at most 20 submissions per page by default.**
  - The handler directly returns all submissions from `submissionService.listForAssignment` without applying any limit or offset, so there is no 20‑item default cap.
  - Evidence: `src/routes/assignments.js:41`: Calls listForAssignment and returns the raw array as `items`.
  - Evidence: `src/services/submissionService.js:31`: `listForAssignment` returns every submission for the assignment.
- ❌ **The response includes the total count and supports a page parameter.**
  - The JSON response only contains `{ items }`; there is no `totalCount` field and no handling of a `page` query parameter in the route.
  - Evidence: `src/routes/assignments.js:42`: Response is `send(res, 200, { items })` – no total count or pagination info.
  - Evidence: `src/routes/assignments.js:38`: No parsing of `req.url` query parameters such as `page`.

**Verifier:** The code excerpts show the evaluator list endpoint returns all submissions without any limit, offset, totalCount field, or handling of a page query parameter. Therefore both criteria are indeed not met, matching the first reviewer's judgement.

**Suggested improvements:**
- Add query‑parameter parsing (`page`, optionally `pageSize`) in the GET handler and pass them to the service layer.
- Modify `submissionService.listForAssignment` to accept pagination arguments and use a database query with `LIMIT 20 OFFSET (page-1)*20` (or equivalent).
- Return a response shape like `{ items, totalCount, page, pageSize }` so clients can navigate pages.
- Enforce a maximum page size of 20 to satisfy the default‑limit requirement.
- Add validation for the `page` parameter (must be a positive integer) and return a 400 error for invalid values.
- Write unit and integration tests covering: default page, custom page numbers, out‑of‑range pages, and verification that `totalCount` matches the full dataset.

### R6: Audit trail

**Status:** ✅ Done · **Confidence:** 1.00 (3/3), votes: done 3 · **Verifier:** ✅ holds

**Findings:**
- ✅ **Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.**
  - The submit function calls audit.log with an object that includes learnerId, assignmentId, submissionId and a timestamp (at).
  - Evidence: `src/services/submissionService.js:19`: audit.log includes required fields

**Verifier:** The code excerpts show that the submit function calls audit.log with an object containing learnerId, assignmentId, submissionId, and a timestamp (field 'at'), satisfying the audit‑trail requirement. No evidence contradicts the first reviewer’s MET judgement.

**Suggested improvements:**
- Handle potential errors from audit.log so a logging failure does not prevent the submission response.
- Add unit tests that verify audit.log is called with the correct payload for various inputs.
- Ensure the timestamp is stored in a consistent timezone (ISO 8601 UTC) and consider using a dedicated time service for testability.
- Persist audit logs to an immutable store and verify that the log entry is written before confirming submission.
- Validate that submission.id is defined before logging to avoid undefined values.

## Traceability

10 acceptance criteria: **1 tested, 9 untested**. Full matrix and suggested test cases: `TRACEABILITY.md`.

Criteria with no test that exercises them:

- **R1** ❌ Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.
- **R1** ❌ Files larger than 20 MB are rejected with HTTP 413 and a clear message.
- **R2** ❌ A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed".
- **R2** ❌ If the assignment allows late submissions, a late submission is accepted and marked as late.
- **R3** ❌ The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning.
- **R3** ❌ Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed").
- **R5** ❌ The evaluator list endpoint returns at most 20 submissions per page by default.
- **R5** ❌ The response includes the total count and supports a page parameter.
- **R6** ✅ Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.

## Next steps

- Open gaps for the engineering team: R1, R2, R3, R5.
- For a person to decide: none.
- Spec2Code does not write code. Engineers close the gaps; `spec2code review-pr` then checks their pull request.

---

**LLM usage** (openai/gpt-oss-120b): 36 calls, 6 invalid answers retried, 0 rate-limit retries, 0 calls with no answer from the provider, 87339 tokens, 50.1s in the model, 650.3s waiting to stay under --rpm.

| Agent | Calls | Retries | No answer | Tokens | Seconds |
|---|---|---|---|---|---|
| judge | 24 | 6 | 0 | 61733 | 36.0 |
| verifier | 6 | 0 | 0 | 13689 | 5.6 |
| trace | 6 | 0 | 0 | 11917 | 8.5 |

_Every finding cites code that the checker was shown; evidence outside it is rejected and retried._
