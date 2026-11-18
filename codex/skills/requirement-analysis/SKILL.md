---
name: requirement-analysis
description: Turn a user goal into verifiable requirements with scope, constraints, acceptance criteria and explicit assumptions.
---

# Requirement Analysis

## Objective

Produce `requirement.md` that a developer can implement and a tester can verify.

## Inputs

User goal; existing `AGENTS.md`; related docs; prior memory entries.

## Execution Steps

1. Read the goal literally, then restate it in one sentence.
2. Search existing code/docs for what already exists (avoid re-specifying implemented behavior).
3. Separate functional from non-functional requirements.
4. Write acceptance criteria that are testable or observable — never "fast", always "< 16ms p99".
5. List non-goals to stop scope creep.
6. List assumptions with the consequence if wrong.

## Constraints

- No business code changes.
- No invented requirements.
- Facts and assumptions must be visually separated.
- Every criterion needs a verification method.

## Output Artifacts

`requirement.md` — all sections from `templates/requirement.md`, no `<<FILL>>` left.

## Quality Criteria

- A tester can derive test cases directly from the criteria.
- No requirement depends on an unstated assumption.
- Non-goals actually exclude something.

## Failure Handling

If the goal is ambiguous and the repository cannot resolve it, list the open
questions with a recommended answer each, then ask once. Do not guess silently.
