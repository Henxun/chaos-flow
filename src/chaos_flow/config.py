"""配置加载：全局 config/*.yaml + 项目 .workflow/project.yaml，带"只许收紧"的合并规则。"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import FRAMEWORK_HOME
from .util import ChaosError, read_yaml

PROJECT_CONFIG_REL = Path(".workflow/project.yaml")

#: 项目覆盖时禁止出现的子树（治理基线不能被项目改写）
FORBIDDEN_OVERRIDES = (
    ("risk", "thresholds"),
    ("risk", "weights"),
    ("risk", "factor_scale"),
    ("workflow", "states"),
    ("workflow", "transitions"),
    ("workflow", "quality"),  # 质量工具命令与覆盖率下限是治理基线
)

#: 只许收紧的布尔项：值 = "更安全"的取值。
#: 语义是「项目可以把它改到安全值，不能改回宽松值」。
TIGHTEN_ONLY_BOOLS = {
    ("workflow", "autonomous"): False,          # 全局自动推进：只能关掉
    ("workflow", "git", "auto_commit"): False,
    ("workflow", "git", "auto_push"): False,
    ("workflow", "git", "auto_merge"): False,
    ("risk", "execution", "R0", "autonomous"): False,
    ("risk", "execution", "R1", "autonomous"): False,
    ("risk", "execution", "R2", "autonomous"): False,
    ("risk", "execution", "R3", "autonomous"): False,
    ("risk", "execution", "R0", "require_review"): True,
    ("risk", "execution", "R1", "require_review"): True,
    ("risk", "execution", "R2", "require_review"): True,
    ("risk", "execution", "R3", "require_review"): True,
    ("risk", "execution", "R0", "require_tests"): True,
    ("risk", "execution", "R1", "require_tests"): True,
    ("risk", "execution", "R2", "require_tests"): True,
    ("risk", "execution", "R3", "require_tests"): True,
    ("risk", "execution", "R2", "require_impact_analysis"): True,
    ("risk", "execution", "R2", "require_rollback_plan"): True,
}

#: 只许增大的数值项（重试/并发上限）
TIGHTEN_NUMBERS = {
    ("workflow", "limits", "max_implementation_retries"): "lower",
    ("workflow", "limits", "max_review_cycles"): "lower",
    ("workflow", "limits", "max_test_retries"): "lower",
    ("workflow", "limits", "max_agent_depth"): "lower",
}

#: 只许追加的列表项
APPEND_ONLY_LISTS = {
    ("risk", "hard_rules"),
    ("risk", "r2_approval_conditions"),
}

#: 只报告不拦截的检查（报告项）。治理基线：gates.*.checks 不得列入这些。
REPORT_ONLY_CHECKS = frozenset({"no_unrelated_changes"})

#: 框架 cmd_init 自行写入 project.yaml 的项目层约定键（无全局对应项）。
#: 它们是 init 的合法产物，必须让 `chaos validate` 通过，故不纳入未知键告警。
PROJECT_OWN_KEYS = frozenset({
    ("memory", "enabled"),
    ("memory", "project_isolation"),
    ("memory", "auto_retrieve"),
    ("memory", "auto_extract"),
})


def _is_project_own(path: tuple[str, ...]) -> bool:
    """path 是某个项目约定键本身，或其前缀（其子树里仍有约定键）。"""
    for own in PROJECT_OWN_KEYS:
        if own[: len(path)] == path:
            return True
    return False


def _edit_distance(a: str, b: str) -> int:
    """标准 Levenshtein 距离，用于治理键近拼写检测。"""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _governance_paths() -> set[tuple[str, ...]]:
    """所有受治理保护的精确路径（用于未知键近拼写检测）。"""
    out: set[tuple[str, ...]] = set()
    out.update(tuple(p) for p in FORBIDDEN_OVERRIDES)
    out.update(tuple(p) for p in TIGHTEN_ONLY_BOOLS)
    out.update(tuple(p) for p in TIGHTEN_NUMBERS)
    out.update(tuple(p) for p in APPEND_ONLY_LISTS)
    return out


def _near_governance(sub_path: tuple[str, ...]) -> str | None:
    """sub_path 与某治理键的编辑距离 ≤2 时返回该治理键的点分路径。"""
    dotted = ".".join(sub_path)
    best: tuple[int, str] | None = None
    for gp in _governance_paths():
        d = _edit_distance(dotted, ".".join(gp))
        if d <= 2 and (best is None or d < best[0]):
            best = (d, ".".join(gp))
    return best[1] if best else None


def _warn_unknown(sub_path: tuple[str, ...], value: Any, warnings: list[str]) -> None:
    """为未知子树按叶子路径生成 unknown_config_key 告警（仍由调用方写入）。"""
    if isinstance(value, dict) and value:
        for key, child in value.items():
            _warn_unknown(sub_path + (key,), child, warnings)
    else:
        warnings.append("unknown_config_key:" + ".".join(sub_path))



@dataclass
class ConfigBundle:
    workflow: dict
    risk: dict
    routing: dict
    memory: dict
    project: dict = field(default_factory=dict)
    root: Path | None = None
    framework_home: Path = FRAMEWORK_HOME
    warnings: list[str] = field(default_factory=list)

    # -- 便捷访问 --
    @property
    def project_id(self) -> str:
        return str(self.project.get("id") or "unknown-project")

    @property
    def project_name(self) -> str:
        return str(self.project.get("name") or self.project_id)

    def states(self) -> list[str]:
        return list(self.workflow.get("states", []))

    def transitions(self) -> dict[str, list[str]]:
        return {k: list(v or []) for k, v in (self.workflow.get("transitions") or {}).items()}

    def limits(self) -> dict[str, int]:
        return dict(self.workflow.get("limits") or {})

    def flows(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in (self.workflow.get("flows") or {}).items()}

    def artifact_requirements(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in ((self.workflow.get("artifacts") or {}).get("required") or {}).items()}

    def artifact_sections(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in ((self.workflow.get("artifacts") or {}).get("required_sections") or {}).items()}

    def path_for(self, key: str, default: str) -> Path:
        """解析 workflow 里的相对目录（相对项目根）。"""
        rel = str(self.workflow.get(key) or default)
        root = self.root or Path.cwd()
        return root / rel


def framework_config_dir(home: Path | None = None) -> Path:
    base = home or Path(os.environ.get("CHAOS_FLOW_HOME", "")) if os.environ.get("CHAOS_FLOW_HOME") else (home or FRAMEWORK_HOME)
    path = Path(base) / "config"
    if not path.is_dir():
        raise ChaosError(f"找不到框架配置目录：{path}（可用 CHAOS_FLOW_HOME 指定）")
    return path


def load_bundle(project_root: Path | None = None, *, home: Path | None = None) -> ConfigBundle:
    cfg_dir = framework_config_dir(home)
    base = {
        "workflow": (read_yaml(cfg_dir / "workflow.yaml") or {}).get("workflow", {}),
        "risk": read_yaml(cfg_dir / "risk-policy.yaml") or {},
        "routing": read_yaml(cfg_dir / "agent-routing.yaml") or {},
        "memory": read_yaml(cfg_dir / "memory.yaml") or {},
    }
    bundle = ConfigBundle(
        workflow=copy.deepcopy(base["workflow"]),
        risk=copy.deepcopy(base["risk"]),
        routing=copy.deepcopy(base["routing"]),
        memory=copy.deepcopy(base["memory"]),
        root=project_root,
        framework_home=Path(home) if home else Path(os.environ.get("CHAOS_FLOW_HOME", "") or FRAMEWORK_HOME),
    )

    if project_root is not None:
        pconf_path = Path(project_root) / PROJECT_CONFIG_REL
        if pconf_path.exists():
            pconf = read_yaml(pconf_path) or {}
            bundle.project = dict(pconf.get("project") or {})
            _apply_section(bundle, "workflow", pconf.get("workflow") or {})
            _apply_section(bundle, "risk", pconf.get("risk") or {})
            _apply_section(bundle, "routing", pconf.get("routing") or {})
            _apply_section(bundle, "memory", pconf.get("memory") or {})
            unknown = set(pconf) - {"project", "workflow", "risk", "routing", "memory"}
            if unknown:
                bundle.warnings.append(f"project.yaml 有未识别的顶层键：{sorted(unknown)}")
        else:
            bundle.warnings.append(f"未找到 {PROJECT_CONFIG_REL.as_posix()}，使用全局配置（project.id 推断为目录名）")
            bundle.project = {"id": Path(project_root).name}

    bundle.warnings.extend(validate_bundle(bundle))
    return bundle


def _apply_section(bundle: ConfigBundle, section: str, override: dict) -> None:
    if not override:
        return
    current = getattr(bundle, section)
    setattr(bundle, section, _merge_hardened(current, override, (section,), warnings=bundle.warnings))


def _path_in(path: tuple[str, ...], table) -> bool:
    """表里登记的是精确路径或前缀路径。"""
    for entry in table:
        entry = tuple(entry)
        if path[: len(entry)] == entry:
            return True
    return False


def _merge_hardened(base: Any, override: Any, path: tuple[str, ...], *,
                    warnings: list[str] | None = None) -> Any:
    if _path_in(path, FORBIDDEN_OVERRIDES):
        raise ChaosError(
            "项目配置不得覆盖 " + ".".join(path) + "：这是治理基线，只允许框架层修改"
        )

    if path in TIGHTEN_ONLY_BOOLS and isinstance(base, bool) and isinstance(override, bool):
        safer = TIGHTEN_ONLY_BOOLS[path]
        if override == base:
            return override
        if override == safer:
            return override
        raise ChaosError(
            f"{'.'.join(path)} 只能收紧：安全取值是 {safer}，不能从 {base} 改成 {override}"
        )

    if path in TIGHTEN_NUMBERS and isinstance(base, int) and isinstance(override, int):
        direction = TIGHTEN_NUMBERS[path]
        if direction == "lower" and override > base:
            raise ChaosError(f"{'.'.join(path)} 只能收紧（不得上调到 {override}，当前上限 {base}）")
        return override

    if path in APPEND_ONLY_LISTS and isinstance(base, list) and isinstance(override, list):
        merged = copy.deepcopy(base)
        for item in override:
            if item not in merged:
                merged.append(copy.deepcopy(item))
        return merged

    if isinstance(base, dict) and isinstance(override, dict):
        out = copy.deepcopy(base)
        for key, value in override.items():
            sub_path = path + (key,)
            if key in out:
                out[key] = _merge_hardened(out[key], value, sub_path, warnings=warnings)
            else:
                # 嵌套未知键：治理键近拼写 → fail-closed；框架 init 约定键 → 静默；否则 warning + 仍写入
                if _is_project_own(sub_path):
                    out[key] = copy.deepcopy(value)
                    continue
                near = _near_governance(sub_path)
                if near is not None:
                    raise ChaosError(
                        f"near_miss:{'.'.join(sub_path)}→{near}："
                        f"疑似治理键拼写错误，正确键名是 {near}"
                    )
                if warnings is not None:
                    _warn_unknown(sub_path, value, warnings)
                out[key] = copy.deepcopy(value)
        return out
    return copy.deepcopy(override)


def validate_bundle(bundle: ConfigBundle) -> list[str]:
    problems: list[str] = []
    wf = bundle.workflow
    states = set(wf.get("states") or [])
    if not states:
        problems.append("workflow.states 为空")
    initial = wf.get("initial_state")
    if initial not in states:
        problems.append(f"initial_state={initial!r} 不在 states 里")
    trans = wf.get("transitions") or {}
    for src, targets in trans.items():
        if src not in states:
            problems.append(f"transitions 里出现未知状态 {src}")
        for tgt in targets or []:
            if tgt not in states:
                problems.append(f"{src} → {tgt}：目标状态未定义")
    for state in states:
        if state not in trans:
            problems.append(f"状态 {state} 没有 transitions 条目")
    for name, path in (bundle.flows() or {}).items():
        for state in path:
            if state not in states:
                problems.append(f"flow {name} 引用了未定义状态 {state}")
    for state, arts in bundle.artifact_requirements().items():
        if state not in states:
            problems.append(f"artifacts.required 引用了未定义状态 {state}")

    risk = bundle.risk
    weights = risk.get("weights") or {}
    total = sum(int(v) for v in weights.values()) if weights else 0
    if weights and total != 100:
        problems.append(f"risk.weights 合计 {total}，应为 100")
    thresholds = risk.get("thresholds") or {}
    expected = ["R0", "R1", "R2", "R3"]
    bounds = []
    for level in expected:
        pair = thresholds.get(level)
        if not pair or len(pair) != 2:
            problems.append(f"risk.thresholds.{level} 缺失或格式不对")
            continue
        bounds.append((int(pair[0]), int(pair[1])))
    if len(bounds) == 4:
        if bounds[0][0] != 0 or bounds[-1][1] != 100:
            problems.append("risk.thresholds 必须覆盖 0..100")
        for i in range(3):
            if bounds[i][1] + 1 != bounds[i + 1][0]:
                problems.append(f"risk.thresholds 在 {expected[i]}→{expected[i+1]} 之间不连续")
    for rule in risk.get("hard_rules") or []:
        if "match" not in rule or "minimum" not in rule:
            problems.append(f"hard_rule 缺字段：{rule}")
    return problems


def level_for_score(risk_cfg: dict, score: float) -> str:
    thresholds = risk_cfg.get("thresholds") or {}
    for level in ("R0", "R1", "R2", "R3"):
        pair = thresholds.get(level)
        if not pair:
            continue
        low, high = float(pair[0]), float(pair[1])
        if low <= score <= high:
            return level
    return "R3"
