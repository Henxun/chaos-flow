---
name: risk-assessment
description: Classify task and operation risk with the configured engine, identify hard-rule triggers, and decide whether approval is required.
---

# Risk Assessment

## Objective

Decide R0–R3 with evidence, before doing anything irreversible.

## Execution Steps

1. Enumerate the six factors: data_safety, architecture_impact, security,
   compatibility, reversibility, scope.
2. Tag the task with operation markers (`ipc_protocol_change`, `db_schema_change`,
   `production_data`, `secret_or_signing_key`, ...). Tags drive hard rules.
3. Run `chaos risk <TASK-ID> --factor k=v ... --tag ... --write`.
4. Read the result: score, level, triggered hard rules, approval decision.
5. For R2, confirm `design.md` has migration + rollback and `risk.mitigation` is filled.
6. For R3, stop and request explicit approval.

## Scoring

Score = Σ weight × factor, weights from `config/risk-policy.yaml`
(data 25 / architecture 20 / security 20 / compatibility 15 / reversibility 10 / scope 10).

Thresholds: 0–19 R0, 20–39 R1, 40–69 R2, 70–100 R3.

## Constraints

- Hard rules beat the score, always, upward only. A 15-point task touching production
  keys is still R3.
- Never lower a level to keep autonomy. Project config may only tighten governance.
- Never claim approval you did not receive.

## Output Artifacts

Updated `risk` block in `task.yaml`, plus a `risk.assessed` event.

## Quality Criteria

- Every factor value has a reason.
- Tags match what the change actually touches.
- R2/R3 have concrete mitigation, not "be careful".

## Failure Handling

If you cannot judge a factor, mark it `high` and explain. Over-classifying is
recoverable; under-classifying is not.
