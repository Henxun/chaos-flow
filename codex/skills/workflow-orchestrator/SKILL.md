---
name: workflow-orchestrator
description: Execute software engineering tasks through the project's autonomous development workflow. Use for new features, refactoring, bug fixes, architecture changes and multi-step development tasks.
---

# Workflow Orchestrator

## Objective

Complete software engineering tasks autonomously while respecting project
architecture, quality gates and risk policy.

The workflow engine (`chaos`) is the authority. You are the driver, not the judge.

## Startup

1. Read applicable `AGENTS.md` files.
2. `chaos status <TASK-ID>` — read the real state.
3. Inspect `git status`; identify existing uncommitted changes.
4. `memory.search` for prior decisions that constrain this task.
5. Classify risk: `chaos risk <TASK-ID>` if factors changed.
6. If a previous run left a `WAITING_APPROVAL` record, stop and report it.

Never overwrite unrelated user changes.

## Execution

Follow the task's flow (see `workflow.flows` in `config/workflow.yaml`):

```
ANALYZING → DESIGNING → TEST_PLANNING → TDD → IMPLEMENTING → REVIEWING → VERIFYING → COMPLETED
```

Small fixes skip stages. `bugfix` does not need a full architecture design; an IPC
protocol change cannot skip one. Do not force the ten-stage path onto a one-line fix.

Per stage:

1. Query the owner agent from `config/agent-routing.yaml`.
2. Delegate. One writer per file.
3. Fill the stage's artifact from `templates/`.
4. Run `chaos gate <TASK-ID>` when a gate exists.
5. `chaos next <TASK-ID> --apply`.

## Autonomous Rules

- Continue automatically when all gates pass.
- Do not ask the user questions answerable from the repository.
- Make reversible low-risk decisions autonomously and record them.
- Never silently change approved architecture.
- Never silently reduce test coverage.
- Retry failures within configured limits (`workflow.limits`).
- Escalate when the same failure repeats past budget.

## Risk Policy

- R0/R1: proceed.
- R2: ensure impact analysis, migration and rollback exist in `design.md`,
  and `risk.mitigation` is populated. Pause if an approval condition is hit.
- R3: never execute without explicit approval.

## Agent Coordination

- requirement owns `requirement.md` + `analysis.md`
- architect owns `design.md`
- tester owns `test-plan.md` and test code
- developer owns implementation files
- reviewer is read-only
- qa owns `verification.md` and evidence
- memory owns long-term memory writes

Do not let two agents edit the same file. Use `chaos worktree create` for genuinely
independent work; keep tightly coupled changes serial.

## Quality Gates

Do not advance until required artifacts exist and pass:

- leftover `<<FILL>>` markers → rejected
- design missing `Migration Strategy` / `Rollback Strategy` on R2/R3 → rejected
- review result not `APPROVED` → rejected
- `verification.md` without commands/results/evidence → rejected

If design changes during implementation, return to design.
If review finds a critical issue, fix and re-review within budget.
If verification fails, find the root cause; do not re-run until it goes green.

## Completion

Produce `acceptance.md` + `final-report.md`, run the acceptance gate, then:

- `chaos report <TASK-ID>`
- hand memory extraction to the memory agent
- report to the user: summary, changed files, decisions, test results, review
  findings, risk exceptions, remaining issues, memory updates

Never claim success without verification evidence.
