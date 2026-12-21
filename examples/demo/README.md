# Demo fixture: a human-written pull request

`spec2code demo-setup` creates the sample repository on `main` and a branch `feature/r5-pagination` with the files in
`feature-r5-pagination/` copied over, committed as "Demo Engineer". It stands in for a pull request written by a
person, so `spec2code review-pr` has something realistic to review:

- R5 is only partly done: pages of 20 and a `page` parameter, but no total count in the response.
- No test was added for it.
- The shared HTTP client timeout was changed "while I was here": scope creep into code that 5 other files depend on.

`PR_BODY.md` is the pull request description; `review-pr --pr-body-file` reads the requirement ID (R5) from it.
Spec2Code itself never writes product code; these files are a fixed part of the demo.
