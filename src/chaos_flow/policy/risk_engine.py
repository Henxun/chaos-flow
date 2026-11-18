"""Risk Engine —— 加权评分 + 硬规则上调。硬规则永远压过分数。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import ConfigBundle, level_for_score

FACTOR_KEYS = ("data_safety", "architecture_impact", "security", "compatibility", "reversibility", "scope")

LEVEL_ORDER = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}


@dataclass
class RiskAssessment:
    level: str
    score: float
    score_before_hard_rules: float
    factors: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    hard_rules: list[dict] = field(default_factory=list)
    approval_required: bool = False
    approval: dict[str, Any] = field(default_factory=dict)
    mitigation: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _factor_value(raw: Any, scale: dict[str, float]) -> float:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return max(0.0, min(1.0, float(raw)))
    text = str(raw).strip().lower()
    if text in scale:
        return float(scale[text])
    try:
        return max(0.0, min(1.0, float(text)))
    except ValueError:
        return float(scale.get("medium", 0.5))


class RiskEngine:
    def __init__(self, bundle: ConfigBundle):
        self.bundle = bundle
        self.cfg = bundle.risk
        self.weights = {k: float(v) for k, v in (self.cfg.get("weights") or {}).items()}
        self.scale = {k: float(v) for k, v in (self.cfg.get("factor_scale") or {}).items()} or {
            "low": 0.0, "medium": 0.5, "high": 1.0
        }
        self.hard_rules = list(self.cfg.get("hard_rules") or [])

    def assess(
        self,
        *,
        factors: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        reasons: list[str] | None = None,
        mitigation: list[str] | None = None,
        conditions: list[str] | None = None,
    ) -> RiskAssessment:
        raw = dict(factors or {})
        values: dict[str, float] = {}
        why: list[str] = list(reasons or [])
        for key in FACTOR_KEYS:
            if key not in self.weights:
                continue
            if key in raw:
                values[key] = _factor_value(raw[key], self.scale)
            else:
                values[key] = float(self.scale.get("medium", 0.5))
                why.append(f"{key} 未声明，按 medium 计入")

        score = sum(self.weights.get(k, 0.0) * v for k, v in values.items())
        score = round(max(0.0, min(100.0, score)), 2)
        base_level = level_for_score(self.cfg, score)

        tag_set = {str(t) for t in (tags or [])}
        triggered = [rule for rule in self.hard_rules if str(rule.get("match")) in tag_set]
        level = base_level
        for rule in triggered:
            minimum = str(rule.get("minimum") or "R2")
            if LEVEL_ORDER.get(minimum, 0) > LEVEL_ORDER.get(level, 0):
                level = minimum
            why.append(f"硬规则命中 {rule.get('match')} → 至少 {minimum}")

        if not why:
            why.append(f"仅按加权因子计算得分 {score}")

        approval_required, approval = self._needs_approval(level, tag_set, conditions or [])

        return RiskAssessment(
            level=level,
            score=score,
            score_before_hard_rules=score,
            factors=values,
            reasons=why,
            hard_rules=triggered,
            approval_required=approval_required,
            approval=approval,
            mitigation=list(mitigation or []),
        )

    def _needs_approval(self, level: str, tags: set[str], conditions: list[str]) -> tuple[bool, dict]:
        execution = self.cfg.get("execution") or {}
        cfg = execution.get(level) or {}
        if level == "R3":
            return True, {"required": True, "reason": "R3 必须人工审批", "kind": "level"}
        if level == "R2":
            gate = (cfg.get("approval") or {})
            declared = gate.get("conditions_from") or []
            if isinstance(declared, str):
                # 允许写成顶层键名（如 r2_approval_conditions），指向列表
                needed = list(self.cfg.get(declared) or [])
            else:
                needed = list(declared) or list(self.cfg.get("r2_approval_conditions") or [])
            hits = sorted(set(needed) & (tags | set(conditions)))
            if hits:
                return True, {
                    "required": True,
                    "reason": "R2 条件审批命中：" + ", ".join(hits),
                    "kind": "conditional",
                    "conditions": hits,
                }
            return False, {"required": False, "reason": "R2 未命中条件，带影响分析与回滚方案自动推进", "kind": "none"}
        if not cfg.get("autonomous", True):
            return True, {"required": True, "reason": f"{level} 被配置为需审批", "kind": "level"}
        return False, {"required": False, "reason": f"{level} 自动执行", "kind": "none"}

    def requires(self, level: str, field: str) -> bool:
        cfg = (self.cfg.get("execution") or {}).get(level) or {}
        return bool(cfg.get(field, False))
