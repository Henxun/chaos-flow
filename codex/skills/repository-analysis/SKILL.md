---
name: repository-analysis
description: Understand how the existing code actually works before designing or changing it.
---

# Repository Analysis

## Objective

Produce `analysis.md` describing the real current implementation and the impact of
the intended change.

## Execution Steps

1. Locate entry points and the call chain for the affected behavior.
2. Read the code — not the README alone. Note where docs and code disagree.
3. Trace the data flow end to end, including failure branches.
4. List existing tests that cover this area, and the gaps.
5. Identify reuse opportunities (existing abstractions, fixtures, utilities).
6. Build the impact table: area / impact / needs change / risk.
7. Measure when the requirement is quantitative (throughput, latency, size).

## Constraints

- Do not modify code.
- Do not describe architecture you have not read.
- Cite paths and line ranges for every claim.
- If a number matters, measure it or mark it unknown.

## Output Artifacts

`analysis.md` — Repository Analysis, Impact, Reuse Opportunities, Open Questions.

## Quality Criteria

- Every claim maps to a file you actually opened.
- The impact table covers the blast radius, including build/packaging.
- Unknowns are labeled unknown, not smoothed over.

## Failure Handling

If the codebase is too large to trace fully, narrow to the affected slice, say what
you bounded, and list what remains unread.
