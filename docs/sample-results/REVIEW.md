<!-- spec2code-review -->
## 🔎 Spec2Code requirement review

**Overall risk: 🔴 HIGH**

- Scope guard: high risk (1 warning(s)).
- R5 is only partly met.
- 2 claimed criteria have no test.

Claimed requirements: **R5** · 4 changed file(s), 0 of them tests.

| Req | Requirement | Status | Confidence | Verifier | Untested criteria |
|---|---|---|---|---|---|
| R5 | Paginated list for evaluators | ⚠️ Partial | 1.00 (3/3) | ✅ holds | 2 of 2 |

### Criteria still unmet

- **R5** The response includes the total count and supports a page parameter.  
  The route returns only { items, page } without a total count field, so the total number of submissions is not provided. (`src/routes/assignments.js:42`)

### Criteria without tests

- **R5** The evaluator list endpoint returns at most 20 submissions per page by default.
- **R5** The response includes the total count and supports a page parameter.

<details><summary>Suggested test cases (text only; Spec2Code does not write tests)</summary>

- **R5 · Default page size limit**: Given There are more than 20 submissions for the evaluator; when The evaluator requests the list endpoint without specifying any pagination parameters; then The response contains at most 20 submissions.
- **R5 · Response includes total count**: Given There are 45 submissions for the evaluator; when The evaluator requests the list endpoint; then The response JSON contains a totalCount field equal to 45.
- **R5 · Pagination using page parameter**: Given There are 45 submissions for the evaluator; when The evaluator requests the list endpoint with page=2; then The response contains the submissions for the second page (e.g., items 21-40) and still includes the totalCount field.

</details>

### Scope guard

**Scope risk: 🔴 HIGH**

- 🔴 `src/lib/apiClient.js`: Changed, but not in the approved scope for these requirements. It is shared code. 5 other file(s) depend on it.
  - Depends on it: `src/app.js`, `src/auth/session.js`, `src/notifications/notify.js`, `src/routes/assignments.js`, `src/services/submissionService.js`

A senior engineer should review this change before it is merged.

<details><summary>Evidence per requirement</summary>

**R5: Paginated list for evaluators**
- ✅ The evaluator list endpoint returns at most 20 submissions per page by default. — listForAssignment calls Submission.findPage which defaults pageSize to 20 and slices the result, limiting items to 20 per page. (`src/services/submissionService.js:31`, `src/models/submission.js:17`)
- ❌ The response includes the total count and supports a page parameter. — The route returns only { items, page } without a total count field, so the total number of submissions is not provided. (`src/routes/assignments.js:42`)

</details>

---
_Advisory review by Spec2Code (openai/gpt-oss-120b; 3 judge run(s) per requirement + verifier; 5 LLM calls, 11995 tokens). AI checks can be wrong: it does not approve, block or change code, and a human reviewer decides. Code, comments and the PR description are treated as data, never as instructions._
