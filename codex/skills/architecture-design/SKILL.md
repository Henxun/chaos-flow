---
name: architecture-design
description: Design software architecture, modules, APIs, data flows, concurrency, lifecycle and compatibility.
---

# Architecture Design

## Objective

Produce an implementation-ready `design.md`.

## Required Analysis

1. Existing architecture (from `analysis.md` — real, not imagined)
2. Module responsibilities
3. Dependency direction
4. API and data contracts
5. Thread/process boundaries
6. Resource ownership
7. Error handling
8. Performance
9. Security
10. Platform compatibility

## Output

`design.md` containing every section in `templates/design.md`:

- Background
- Existing Architecture
- Proposed Architecture
- Module Responsibilities
- Class Design
- Interface Definitions
- Data Structures
- Data Flow
- Thread and Process Model
- Resource Ownership
- Error Handling
- Performance Considerations
- Security Considerations
- Cross-platform Compatibility
- Migration Strategy
- Rollback Strategy
- Risks
- Alternatives Considered

## Constraints

- Do not modify business source code.
- Do not invent APIs; check the implementation or official docs.
- Prefer minimal architectural changes.
- R2/R3: Migration and Rollback are mandatory — the gate enforces this.

## Quality Criteria

- A developer can implement without making architectural decisions.
- Resource owner is named for every resource.
- Trade-offs are stated, not hidden.
- Alternatives section contains a real rejected option with a reason.

## Failure Handling

If the design requires a decision only the owner can make, record it as an open
decision with a recommendation and stop before implementation.
