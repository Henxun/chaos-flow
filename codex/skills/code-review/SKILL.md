---
name: code-review
description: Independently review changes for correctness, concurrency, security, compatibility and architecture drift, read-only.
---

# Code Review

## Objective

Find real defects before verification, with evidence and a clear verdict.

## Startup

1. `git diff` against the task's base.
2. Read `design.md` — review against the approved design, not personal taste.
3. Read the tests; check they actually exercise the claims.

## Review Checklist

1. Functional correctness
2. Race conditions
3. Deadlocks
4. Resource leaks
5. Memory safety
6. Security
7. API compatibility
8. Platform compatibility
9. Performance regressions
10. Missing tests
11. Architecture deviations

## Output

`code-review.md` with a findings table (severity / location / problem / impact /
suggestion) and a final **Review Result**: `APPROVED` or `CHANGES REQUESTED`.

## Constraints

- Read-only. Never modify the code you review.
- Do not report speculation as a defect.
- Do not spend findings on formatting-only issues.
- A finding without a location is not a finding.

## Quality Criteria

- Every high/critical finding is reproducible or reasoned from code.
- Verdict matches the findings (any unresolved high → CHANGES REQUESTED).
- Deviations from design are called out explicitly.

## Failure Handling

If you cannot verify a suspected issue, label it "unverified suspicion" and say what
would confirm it. Do not inflate it into a defect.
