---
name: project-memory
description: Retrieve and curate long-term project knowledge via the memory MCP tools, keeping memory accurate and non-duplicated.
---

# Project Memory

## Objective

Make later tasks cheaper without letting stale knowledge poison them.

## Retrieval (any agent)

At task start:

```
memory.search(project_id, query, limit=8)
```

Search by decision, constraint and failure mode — not by the whole task title.
Treat results as context: verify against current code before relying on them.
`SUPERSEDED` and `INVALID` entries are excluded by default and should stay excluded.

## Curation (memory agent only)

At task end:

1. `memory.search` for each candidate topic to avoid duplicates.
2. `memory.create` verified architecture decisions, reusable fixes, constraints,
   conventions. These land as `PROPOSED`.
3. Promote to `VERIFIED` only when `verification.md` / `code-review.md` support it.
4. `memory.supersede` an old entry when a new decision replaces it. Never delete.
5. `memory.feedback` to record a human correction with its reason.

## Constraints

- Detail goes in `docs/decisions/` and `docs/architecture/`; memory holds the index.
- No credentials, no transient debugging notes, no unverified guesses.
- One fact per entry. Split "uses shared memory" and "Windows unverified" into two.
- Always record `source_task_id` and `source_file`.

## Output Artifacts

New/updated memory entries plus feedback records.

## Quality Criteria

- No duplicate entries (the curator rejects ≥0.92 similarity).
- Every VERIFIED entry has evidence.
- Retrieval actually surfaces relevant prior decisions.

## Failure Handling

If memory and current code disagree, the code wins. Mark the memory `SUPERSEDED`
and say why.
