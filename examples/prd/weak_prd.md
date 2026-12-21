# PRD: Assignment submission v2 (early draft)

Product: Learnly (fictional sample product for the Spec2Code demo)
Owner: Product Management
Status: Draft, not yet reviewed

This is an early draft of the same PRD. R1 and R2 are well written. R7 and R8 are deliberately weak, to show
what `spec2code lint-prd` catches before any code is checked.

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

### R7: Fast, easy submission
Acceptance criteria:
- Submitting an assignment should be fast.
- The upload page is user-friendly and works on all devices.

### R8: Flexible deadlines
Scope: src/services/submissionService.js
Acceptance criteria:
- Learners can submit their work at any time, including after the deadline.
- Evaluators are informed about late work.
