---
name: workflow-report
description: Produce the acceptance report and final report from real evidence, including honest gaps.
---

# Workflow Report

## Objective

Hand the user a report where every claim traces to an artifact or a command output.

## Execution Steps

1. `chaos report <TASK-ID>` for the mechanical summary (history, risk, events).
2. Fill `acceptance.md`: requirement coverage table mapping each criterion to evidence.
3. Fill `final-report.md`: goal, deliverables, deviations, verification summary, leftovers.
4. Run `chaos gate <TASK-ID>` for the acceptance gate.
5. State known limitations and residual risks explicitly.

## Constraints

- No claim without evidence.
- Unverified platform behavior is stated as unverified, never as supported.
- Deviations from design are listed even when harmless.
- Do not copy verification output you did not run.

## Output Artifacts

`acceptance.md`, `final-report.md`, `chaos report` output.

## Quality Criteria

- Coverage table: every criterion has a row and a concrete evidence pointer.
- Residual risks section is non-empty when the task has unverified areas.
- Final decision matches the evidence level.

## Failure Handling

If verification is incomplete, the decision must be
`ACCEPTED WITH KNOWN LIMITATIONS` or `REJECTED` — never a plain `ACCEPTED`.
