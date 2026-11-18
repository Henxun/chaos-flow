---
name: test-planning
description: Design a test strategy covering normal, boundary, failure, concurrency, resource and platform cases before implementation.
---

# Test Planning

## Objective

Produce `test-plan.md` that tells implementers exactly what must pass.

## Execution Steps

1. Derive cases from acceptance criteria, not from the implementation.
2. Cover five families explicitly: normal, boundary, failure, concurrency, resource lifecycle.
3. For failure tests, define the injected fault and the expected degraded behavior.
4. For concurrency tests, name the observable (no duplicate seq, no half-written frame).
5. For resource tests, define the leak signal (fd count, segment count, memory).
6. List platform-specific cases with the platform that must run them.
7. Define expected results with numbers where possible.

## Constraints

- A test case must be falsifiable.
- "Works correctly" is not a case.
- Regression set must be named explicitly.

## Output Artifacts

`test-plan.md` — every section from the template filled.

## Quality Criteria

- An engineer can implement the tests without re-reading the design.
- Failure cases have both the injection and the expected recovery.
- Expected results include counts and thresholds.

## Failure Handling

If a scenario cannot be tested in the current environment, say so in Known Gaps and
say who must test it, rather than deleting the case.
