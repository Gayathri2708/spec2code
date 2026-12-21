# PRD: Assignment submission v2

Product: Learnly (fictional sample product for the Spec2Code demo)
Owner: Product Management
Status: Approved for development

## Goal

Make assignment submission reliable and fast for learners, and easier for evaluators to review.

## Requirements

### R1: File type and size limits
Scope: src/routes/assignments.js, src/services/submissionService.js, src/services/storage.js
Acceptance criteria:
- Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message.
- Files larger than 20 MB are rejected with HTTP 413 and a clear message.

### R2: Deadline enforcement
Scope: src/routes/assignments.js, src/services/submissionService.js
Acceptance criteria:
- A submission after the assignment deadline is rejected with HTTP 409 and the message "Deadline has passed".
- If the assignment allows late submissions, a late submission is accepted and marked as late.

### R3: Fast submission with background processing
Scope: src/services/submissionService.js, src/services/storage.js
Acceptance criteria:
- The submit request responds as soon as the file is saved, without waiting for conversion or virus scanning.
- Conversion and scanning run in the background; the submission status moves from "processing" to "ready" (or "failed").

### R4: Submission confirmation
Scope: src/services/submissionService.js, src/notifications/notify.js
Acceptance criteria:
- The learner receives a notification confirming the submission.

### R5: Paginated list for evaluators
Scope: src/routes/assignments.js, src/services/submissionService.js, src/models/submission.js
Acceptance criteria:
- The evaluator list endpoint returns at most 20 submissions per page by default.
- The response includes the total count and supports a page parameter.

### R6: Audit trail
Scope: src/services/submissionService.js, src/lib/audit.js
Acceptance criteria:
- Every submission is audit-logged with the learner ID, assignment ID, submission ID and timestamp.
