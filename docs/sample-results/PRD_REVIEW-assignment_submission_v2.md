# PRD review: assignment_submission_v2

Generated 2026-12-28 by Spec2Code, before any code was checked.

## Summary

6 requirements reviewed: **0 ready**, 6 need work.

| ID | Requirement | Verdict | High | Medium | Low |
|---|---|---|---|---|---|
| R1 | File type and size limits | ⚠️ Needs work | 0 | 2 | 2 |
| R2 | Deadline enforcement | ❌ Not testable as written | 2 | 1 | 1 |
| R3 | Fast submission with background processing | ⚠️ Needs work | 0 | 3 | 1 |
| R4 | Submission confirmation | ❌ Not testable as written | 1 | 2 | 0 |
| R5 | Paginated list for evaluators | ⚠️ Needs work | 0 | 2 | 1 |
| R6 | Audit trail | ❌ Not testable as written | 3 | 1 | 0 |

## Details

### R1: File type and size limits

- 🟡 medium **vague** on “Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.”: The phrase "clear message" is not defined, so tests cannot verify the exact response content.
- 🟡 medium **vague** on “Files larger than 20 MB are rejected with HTTP 413 and a clear message.”: The phrase "clear message" is not defined, making it impossible to verify the response body.
- ⚪ low **missing edge case** on “Files larger than 20 MB are rejected with HTTP 413 and a clear message.”: The requirement does not specify whether a file exactly 20 MB should be accepted or rejected, creating ambiguity at the size boundary.
- ⚪ low **missing edge case** on “Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.”: The requirement does not define handling of zero‑byte files, which may be considered invalid or accepted.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message. | Only files with MIME types "application/pdf" or "application/vnd.openxmlformats-officedocument.wordprocessingml.document" are accepted; any request with a different MIME type must be responded with HTTP 415 and a JSON body: {"error":"Unsupported file type. Only PDF and DOCX are allowed."}. |
| Files larger than 20 MB are rejected with HTTP 413 and a clear message. | If the uploaded file size exceeds 20,480,000 bytes (20 MB), the server must respond with HTTP 413 and a JSON body: {"error":"File size exceeds the maximum allowed limit of 20 MB."}. |

### R2: Deadline enforcement

- 🔴 high **vague** on “If the assignment allows late submissions, a late submission is accepted and marked as late.”: The criterion refers to "allows late submissions" and "marked as late" without defining where this flag is stored or how the late status is represented, making it impossible to verify.
- 🔴 high **untestable** on “If the assignment allows late submissions, a late submission is accepted and marked as late.”: The phrase "marked as late" does not specify an observable output (e.g., a field value), so a test cannot assert the behavior.
- 🟡 medium **missing edge case**: The requirement does not define the behavior for a submission whose timestamp is exactly equal to the assignment deadline; it is unclear whether it should be accepted or rejected.
- ⚪ low **missing scope**: The requirement does not specify which user role or API endpoint the deadline enforcement applies to; it should clarify that it applies to learner submissions via the submission endpoint.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed". | When a learner submits to POST /assignments/{assignmentId}/submissions with a submission timestamp later than the assignment's deadline (stored in UTC), the API must respond with HTTP status 409 and JSON body {"error":"Deadline has passed"}. |
| If the assignment allows late submissions, a late submission is accepted and marked as late. | If the assignment record has the boolean field allowLate set to true, a learner submission submitted after the deadline must be accepted with HTTP 201 and the stored submission record must have the boolean field isLate set to true. |

### R3: Fast submission with background processing

- 🟡 medium **vague** on “The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning.”: The phrase "responds as soon as the file is saved" does not define a measurable time bound, making it impossible to verify whether the response is timely.
- 🟡 medium **missing edge case** on “Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed").”: The acceptance criteria do not specify the system behavior when file conversion or virus scanning fails beyond setting status to "failed"; expected error messages, retry logic, and audit logging are undefined.
- 🟡 medium **missing edge case** on “The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning.”: The criteria do not cover the scenario where the file cannot be saved (e.g., storage error); the required error response and status are not defined.
- ⚪ low **missing scope**: It is unclear which API endpoint, HTTP method, and user role (e.g., learner) are subject to this requirement; the scope only lists source files.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning. | The POST /submissions endpoint must return an HTTP 202 response within 200 ms after the file is successfully persisted to storage, without waiting for conversion or virus scanning to complete. |
| Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed"). | After a submission is saved, the system must create a background job that performs file conversion and virus scanning. The submission status, accessible via GET /submissions/{id}, must transition from "processing" to "ready" upon successful completion, or to "failed" if either conversion or scanning fails, and the final status must be observable within 5 seconds of job completion. |

### R4: Submission confirmation

- 🔴 high **vague** on “The learner receives a notification confirming the submission.”: The acceptance criterion 'The learner receives a notification confirming the submission.' does not specify the notification channel, content, timing, or how receipt is verified, making it impossible to test.
- 🟡 medium **missing edge case**: The requirement does not define behavior when the notification cannot be delivered (e.g., email bounce, push failure) or when the learner has disabled notifications.
- 🟡 medium **missing scope**: It is unclear whether the notification applies only to the submitting learner or also to other stakeholders, and which notification mechanisms (in‑app, email, SMS) are in scope.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| The learner receives a notification confirming the submission. | After a successful submission, the system sends an in‑app notification to the submitting learner within 5 seconds. The notification must have the title "Submission Received" and body "Your submission for assignment <assignmentId> has been received." The notification must be persisted and retrievable via GET /learners/{learnerId}/notifications with status "unread". |

### R5: Paginated list for evaluators

- 🟡 medium **missing edge case** on “The evaluator list endpoint returns at most 20 submissions per page by default.”: The requirement does not specify behavior for page numbers beyond the available range, non‑numeric or negative page values, or when there are zero submissions. Tests need expected outcomes for these edge cases.
- 🟡 medium **missing edge case** on “The response includes the total count and supports a page parameter.”: It is unclear how the API should respond to invalid or missing page parameters, and what the format of the total count field is. Edge cases such as missing page param, non‑integer values, or extremely large page numbers need definition.
- ⚪ low **missing scope**: The requirement does not specify which HTTP method and URL path constitute the "evaluator list endpoint", nor does it define which user roles (e.g., evaluators, admins) are authorized to access it.

### R6: Audit trail

- 🔴 high **missing edge case** on “Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.”: The criterion does not specify whether audit logging must occur for submissions that are rejected (e.g., due to invalid file type, size limit, or missed deadline). Without this, tests cannot verify logging of failed attempts.
- 🔴 high **missing edge case** on “Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.”: The requirement does not address concurrent submissions; it is unclear that each concurrent request will generate a distinct audit entry without loss or duplication, making it untestable for high‑load scenarios.
- 🔴 high **missing edge case** on “Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.”: There is no guidance on what should happen if the audit‑logging operation fails (e.g., database outage). Tests cannot determine the expected system behavior in that failure case.
- 🟡 medium **missing scope** on “Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.”: It is unclear whether the audit log must include only successful submissions or also attempts that are rejected, and whether actions by other roles (e.g., evaluators) need to be logged. The scope of what constitutes a "submission" is not fully defined.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp. | When a submission request is received (regardless of success or rejection), the system must create an audit log entry in the audit store (e.g., the audit_logs table) that includes: learnerId (string), assignmentId (string), submissionId (string, generated for the attempt), and timestamp (ISO‑8601 UTC). The entry must be persisted before the HTTP response is returned and must be retrievable via GET /audit?submissionId={submissionId} with a 200 status and a JSON body containing those four fields. |

---
_6 LLM calls, 0 retries, 15500 tokens, 13.5s in the model (openai/gpt-oss-120b). Suggestions are for the product manager to accept or reject; Spec2Code does not change the PRD._
