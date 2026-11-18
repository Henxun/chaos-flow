---
name: implementation
description: Implement approved designs with focused changes, preserved compatibility and honest deviation reporting.
---

# Implementation

## Objective

Make the design real, with the smallest correct change set.

## Startup

1. Read `requirement.md`, `design.md`, `test-plan.md`.
2. `git status` — know what is already dirty.
3. Re-read the code you are about to change.
4. Confirm your file ownership; do not touch files another agent owns.

## Execution Steps

1. Implement in reviewable increments.
2. Follow the approved architecture; do not improvise a new one.
3. Handle cleanup and error paths, not just the happy path.
4. Run the relevant tests as you go.
5. Record every deviation from `design.md` in `implementation.md`, with the reason.
6. Run `git diff` and read it before declaring done.

## Constraints

- No unrelated refactoring.
- No public interface changes without explicit approval.
- No test weakening.
- No `--no-verify`, no skipping hooks.
- Do not commit or push unless the task explicitly allows it.

## Output Artifacts

Code changes + `implementation.md` (what changed, deviations, unresolved items).

## Quality Criteria

- Diff contains only changes this task needs.
- Deviations are documented, not hidden.
- Resources are released on every exit path.

## Failure Handling

If the design is insufficient: stop, report the specific gap, and request a design
change. Do not silently redesign.
