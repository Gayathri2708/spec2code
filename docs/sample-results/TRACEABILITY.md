# Traceability matrix: assignment_submission_v2

Repository: `demo-repo` · Generated 2026-12-28 by Spec2Code

Each acceptance criterion, the code the compliance check cited for it, and the tests that exercise it. "Met" is the compliance verdict for the criterion; "tested" means a test runs and asserts it.

| Req | Criterion | Met | Code evidence | Tests | Status |
|---|---|---|---|---|---|
| R1 | Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message. | ❌ | `src/routes/assignments.js:30` | – | ⚠️ untested |
| R1 | Files larger than 20 MB are rejected with HTTP 413 and a clear message. | ❌ | `src/routes/assignments.js:30`<br>`src/services/storage.js:4` | – | ⚠️ untested |
| R2 | A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed". | ❌ | `src/routes/assignments.js:25`<br>`src/routes/assignments.js:34`<br>`src/services/submissionService.js:7` | – | ⚠️ untested |
| R2 | If the assignment allows late submissions, a late submission is accepted and marked as late. | ❌ | `src/services/submissionService.js:12`<br>`src/services/submissionService.js:7` | – | ⚠️ untested |
| R3 | The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning. | ❌ | `src/services/submissionService.js:9`<br>`src/services/submissionService.js:10` | – | ⚠️ untested |
| R3 | Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed"). | ❌ | `src/services/submissionService.js:15`<br>`src/services/submissionService.js:8` | – | ⚠️ untested |
| R4 | The learner receives a notification confirming the submission. | ✅ | `src/services/submissionService.js:26` | `test/submission.test.js:15 (a submission is stored, audited and the learner is notified)` | 🧪 tested |
| R5 | The evaluator list endpoint returns at most 20 submissions per page by default. | ❌ | `src/routes/assignments.js:41`<br>`src/services/submissionService.js:31` | – | ⚠️ untested |
| R5 | The response includes the total count and supports a page parameter. | ❌ | `src/routes/assignments.js:42`<br>`src/routes/assignments.js:38` | – | ⚠️ untested |
| R6 | Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp. | ✅ | `src/services/submissionService.js:19` | – | ⚠️ untested |

## Suggested test cases for untested criteria

Written as text for an engineer to implement. Spec2Code does not write test code.

### R1: Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.

- **Reject unsupported file type**
  - Given A learner submits a file named 'image.png' with mime type 'image/png' and size 500KB
  - When The submission is sent to the server
  - Then The response has HTTP status 415 and an error message indicating the file type is not supported
- **Accept DOCX file**
  - Given A learner submits a file named 'report.docx' with mime type 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' and size 1MB
  - When The submission is processed
  - Then The response is successful (e.g., HTTP 200) and the file is stored

### R1: Files larger than 20 MB are rejected with HTTP 413 and a clear message.

- **Reject oversized file**
  - Given A learner submits a PDF file named 'large.pdf' with size 21 MB
  - When The submission is processed
  - Then The response has HTTP status 413 and an error message indicating the file exceeds the size limit
- **Accept file within size limit**
  - Given A learner submits a PDF file named 'small.pdf' with size 19 MB
  - When The submission is processed
  - Then The response is successful (e.g., HTTP 200) and the file is stored

### R2: A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed".

- **Reject submission after deadline**
  - Given An assignment whose deadline has passed and a learner attempts to submit
  - When The learner submits a file after the deadline
  - Then The API responds with HTTP 409 and the message "Deadline has passed"

### R2: If the assignment allows late submissions, a late submission is accepted and marked as late.

- **Accept late submission when allowed**
  - Given An assignment that allows late submissions and a learner submits after the deadline
  - When The learner submits a file after the deadline
  - Then The submission is accepted (e.g., HTTP 200) and is marked as late (e.g., submission.late is true)

### R3: The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning.

- **Immediate response after file save**
  - Given A learner submits a PDF file for an assignment.
  - When The submit endpoint is called.
  - Then The API responds quickly with a submission object whose status is 'processing' (or 'submitted') and does not wait for conversion or virus scanning to complete.

### R3: Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed").

- **Background processing updates status to ready**
  - Given A submission is in 'processing' state after being saved.
  - When The background conversion and virus scanning jobs finish successfully.
  - Then The submission status changes to 'ready'.
- **Background processing updates status to failed on error**
  - Given A submission is in 'processing' state.
  - When The background job encounters a conversion error or virus detection.
  - Then The submission status changes to 'failed'.

### R5: The evaluator list endpoint returns at most 20 submissions per page by default.

- **Default pagination limit**
  - Given There are more than 20 submissions in the system
  - When The evaluator requests the list endpoint without specifying a page parameter
  - Then The response contains at most 20 submissions
- **Custom page parameter works**
  - Given There are at least 30 submissions in the system
  - When The evaluator requests the list endpoint with page=2
  - Then The response contains the next set of submissions and still respects the 20‑item limit per page

### R5: The response includes the total count and supports a page parameter.

- **Response includes total count**
  - Given There are 45 submissions in the system
  - When The evaluator requests the list endpoint
  - Then The response JSON contains a totalCount field equal to 45
- **Page parameter returns correct slice**
  - Given There are 45 submissions in the system
  - When The evaluator requests the list endpoint with page=3
  - Then The response contains submissions 41‑45 and the totalCount remains 45

### R6: Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.

- **Audit entry records all required fields on successful submission**
  - Given A learner submits an assignment with valid data
  - When The submission service processes the submission
  - Then An audit log entry exists containing the learner ID, assignment ID, submission ID and a timestamp
- **No audit entry is created when submission fails validation**
  - Given A learner attempts to submit an assignment with invalid data
  - When The submission service rejects the submission
  - Then No audit log entry is created for that submission
