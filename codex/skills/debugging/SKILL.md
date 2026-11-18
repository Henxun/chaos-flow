---
name: debugging
description: Locate root causes with evidence before changing code — reproduce, isolate, hypothesize, verify.
---

# Debugging

## Objective

Fix the cause, not the symptom, and prove the cause with evidence.

## Execution Steps

1. Reproduce deterministically. Write the exact command.
2. Capture the real error, not a paraphrase.
3. Narrow: bisect inputs, configs, commits, platforms.
4. Form one hypothesis at a time, with a prediction.
5. Test the hypothesis cheaply before editing code.
6. Fix the cause; keep the reproduction as a regression test.
7. Verify the original symptom is gone, and nothing else broke.

## Constraints

- No shotgun edits — one hypothesis, one change.
- Do not fix by disabling assertions, retries or tests.
- Do not declare a root cause you cannot demonstrate.

## Output Artifacts

Reproduction command, evidence, root cause statement, fix, regression test.

## Quality Criteria

- The reproduction fails before the fix and passes after.
- The explanation predicts what you observed.
- A regression test prevents recurrence.

## Failure Handling

If it is not reproducible, document the conditions and instrumentation needed, and
report as blocked rather than shipping a guess.
