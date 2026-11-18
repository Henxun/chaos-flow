---
name: tdd-development
description: Write failing tests first, prove they fail for the intended reason, then implement until green.
---

# TDD Development

## Objective

Prove each behavior with a test that fails first, then make it pass.

## Execution Steps

1. Pick the smallest unit from `test-plan.md`.
2. Write the test.
3. Run it. Confirm it fails, and confirm the failure message matches the expected reason.
4. Implement the minimum to pass.
5. Run again. Green.
6. Refactor with tests green.
7. Repeat. Keep the regression set green throughout.

## Constraints

- Never weaken an existing test to make new code pass.
- A test that passes before the implementation is a broken test — fix the test.
- Do not implement behaviors not covered by a test or an explicit design decision.

## Output Artifacts

Test code plus a record of: which test failed first, and its exact failure output.

## Quality Criteria

- Every acceptance criterion has at least one test.
- Failure-first is demonstrated, not asserted.
- Test names state the behavior, not the function.

## Failure Handling

If a test cannot fail for the intended reason (environment, mocking limitation),
record that explicitly in the test plan's Known Gaps instead of pretending.
