# PRD review: weak_prd

Generated 2026-12-28 by Spec2Code, before any code was checked.

## Summary

4 requirements reviewed: **0 ready**, 4 need work.

| ID | Requirement | Verdict | High | Medium | Low |
|---|---|---|---|---|---|
| R1 | File type and size limits | ⚠️ Needs work | 0 | 5 | 1 |
| R2 | Deadline enforcement | ❌ Not testable as written | 1 | 3 | 0 |
| R7 | Fast, easy submission | ❌ Not testable as written | 1 | 2 | 0 |
| R8 | Flexible deadlines | ❌ Not testable as written | 1 | 3 | 1 |

## Details

### R1: File type and size limits

- 🟡 medium **missing edge case** on “Files larger than 20 MB are rejected with HTTP 413 and a clear message.”: The requirement does not specify the behavior for files that are exactly 20 MB; it is unclear whether they should be accepted or rejected.
- 🟡 medium **missing edge case** on “Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.”: The handling of zero‑byte (empty) files is not defined; the system should specify whether an empty file is accepted or rejected.
- 🟡 medium **missing edge case** on “Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.”: The requirement does not address case‑sensitivity of file extensions (e.g., .PDF, .Docx); behavior for such inputs is undefined.
- 🟡 medium **missing edge case** on “Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.”: It is unclear how the system should react when a file's extension matches .pdf or .docx but its MIME type does not correspond; this mismatch is not covered.
- 🟡 medium **missing edge case**: The requirement does not state whether the endpoint supports uploading multiple files in a single request; behavior for multiple files is undefined.
- ⚪ low **missing scope**: The requirement does not specify which user roles (e.g., learners, instructors) are allowed to perform the upload, leaving scope of access ambiguous.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message. | Only files with MIME types 'application/pdf' or 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' (or extensions .pdf, .docx, case‑insensitive) are accepted; any other file type must result in an HTTP 415 response with JSON body {"error": "Unsupported file type"}. |
| Files larger than 20 MB are rejected with HTTP 413 and a clear message. | If the uploaded file size exceeds 20,480,000 bytes (20 MB), the server must respond with HTTP 413 and JSON body {"error": "File size exceeds limit of 20 MB"}; files of size 20 MB or less are accepted. |

### R2: Deadline enforcement

- 🔴 high **conflict** (conflicts with R8): R2 states that submissions after the deadline are rejected unless the assignment allows late submissions, while R8 states learners can submit at any time, including after the deadline, which contradicts R2's rejection rule.
- 🟡 medium **missing edge case** on “A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed".”: The behavior for a submission submitted exactly at the deadline timestamp is not defined.
- 🟡 medium **missing edge case** on “If the assignment allows late submissions, a late submission is accepted and marked as late.”: The requirement does not specify how to handle time‑zone differences or clock skew between client and server, which could affect whether a submission is considered late.
- 🟡 medium **missing edge case** on “If the assignment allows late submissions, a late submission is accepted and marked as late.”: The requirement does not define the HTTP status code or response body for an accepted late submission.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| If the assignment allows late submissions, a late submission is accepted and marked as late. | When an assignment's `allowLateSubmissions` flag is true, a submission whose `submittedAt` timestamp is later than the assignment's `deadline` must be accepted with HTTP 200 and the response body must include a field `isLate: true`. The persisted submission record must also have `isLate` set to true. |

### R7: Fast, easy submission

- 🔴 high **missing scope**: No Scope line is provided, so it's unclear which modules, user roles, or endpoints are affected.
- 🟡 medium **vague** on “Submitting an assignment should be fast.”: The term 'fast' is subjective and not quantified, making it untestable.
- 🟡 medium **vague** on “The upload page is user-friendly and works on all devices.”: The phrase 'user-friendly' is subjective and lacks measurable criteria.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| Submitting an assignment should be fast. | Submitting an assignment must complete within 2 seconds for files up to 20 MB on a 10 Mbps connection, measured from the moment the user clicks the submit button until a success response is received. |
| The upload page is user-friendly and works on all devices. | The upload page must render correctly on iOS Safari, Android Chrome, and desktop Chrome/Firefox, and all interactive elements must be operable via touch and mouse. In a usability test with at least 10 representative users, the page must achieve a System Usability Scale (SUS) score of 80 or higher. |

### R8: Flexible deadlines

- 🔴 high **conflict** (conflicts with R2): R8 allows submissions after the deadline, while R2 states submissions after the deadline are rejected unless late submissions are allowed, causing contradictory behavior.
- 🟡 medium **vague** on “Learners can submit their work at any time, including after the deadline.”: The criterion 'Learners can submit their work at any time, including after the deadline.' does not define what 'any time' means nor how to indicate late submissions.
- 🟡 medium **vague** on “Evaluators are informed about late work.”: The criterion 'Evaluators are informed about late work.' does not specify the method, timing, or content of the notification.
- 🟡 medium **missing scope**: The requirement scope is limited to src/services/submissionService.js, but informing evaluators likely involves notification or UI components outside this file.
- ⚪ low **missing edge case**: The requirement does not specify behavior for unauthorized users attempting to submit.

**Suggested rewrites:**

| As written | Suggested |
|---|---|
| Learners can submit their work at any time, including after the deadline. | The submission API endpoint must accept POST requests for any assignment regardless of the current server time relative to the assignment deadline, returning HTTP 200 with a JSON body containing `late: true` when the submission timestamp is later than the assignment's deadline, and `late: false` otherwise. |
| Evaluators are informed about late work. | When a submission is marked as late, the system must send an email to each evaluator assigned to the assignment with subject 'Late submission received' containing the learner's name, assignment ID, and submission timestamp, and must also set a `late` flag visible in the evaluator's dashboard UI. |

---
_4 LLM calls, 0 retries, 10352 tokens, 8.8s in the model (openai/gpt-oss-120b). Suggestions are for the product manager to accept or reject; Spec2Code does not change the PRD._
