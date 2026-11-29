"""面板聚合层边界单测：空事件流 / 缺字段事件 / 单事件任务 / 只有 events 无 task.yaml。

与 test_panel.py 的分工：那边测 examples 真实数据的 golden 数字、多任务合并、
孤儿事件、路由与静态资产；这里只补它们没碰的「退化输入」面。

数据全部为合成 fixture（仅限测试，非真实运行），按设计 §4.1 口径断言：
- 全局 = 各任务之和；无 task.yaml 的目录不算任务，其事件不计入全局。
- 缺 risk_level → 归 "null" 桶（无风险级别 ≠ R0）。
- 缺 details / stage 的事件不得让聚合抛异常。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT  # noqa: F401 —— 确保 src 在 sys.path

from chaos_flow.config import load_bundle
from chaos_flow.panel.aggregate import Aggregator
from chaos_flow.panel.source import PanelSource

TASK_YAML = (
    "id: TASK-Z\ntitle: Z\nstatus: CREATED\ntype: feature\n"
    "created_at: '2026-11-18T10:00:00Z'\nupdated_at: '2026-11-18T10:00:00Z'\n"
    "request:\n  tags: []\n  acceptance_criteria: []\n"
    "risk:\n  level: R1\n  score: 20.0\n  factors: {}\n  reasons: []\n  approval_required: false\n"
    "execution:\n  autonomous: true\n  review_cycles: 0\n  implementation_retries: 0\n"
    "  test_retries: 0\n  history: []\n"
)


def build_project(base: Path, *, events: list[dict] | None, task_yaml: bool = True,
                  write_events: bool = True) -> Aggregator:
    """合成一个项目根：TASK-Z/task.yaml + events.jsonl（均按参数可选）。"""
    task_dir = base / "TASK-Z"
    task_dir.mkdir(parents=True, exist_ok=True)
    if task_yaml:
        (task_dir / "task.yaml").write_text(TASK_YAML, encoding="utf-8")
    if write_events:
        (base / "events.jsonl").write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in (events or [])),
            encoding="utf-8",
        )
    return Aggregator(PanelSource("project", base / "events.jsonl", base, {}), load_bundle(None).workflow)


class EmptyEventStreamTests(unittest.TestCase):
    """events.jsonl 存在但 0 事件：看板归零，状态机结构不受影响。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.agg = build_project(Path(self._tmp.name), events=[])

    def test_summary_totals_are_zero_but_task_still_listed(self):
        s = self.agg.summary()
        self.assertEqual(
            s["totals"],
            {"events": 0, "tasks": 1, "gate_passed": 0, "gate_failed": 0, "risk_null_events": 0},
        )
        self.assertEqual([t["id"] for t in s["tasks"]], ["TASK-Z"])
        self.assertEqual(s["tasks"][0]["gate_failed"], 0)

    def test_rejection_buckets_are_empty(self):
        s = self.agg.summary()
        self.assertEqual(s["stage_rejections"], {})
        self.assertEqual(s["rejection_edges"], [])
        self.assertEqual(s["rejection_reasons"], {"codes": {}, "violation_kinds": {}, "failed_checks": {}})

    def test_risk_and_stay_distributions_are_empty(self):
        s = self.agg.summary()
        self.assertEqual(s["risk_distribution"], {"task_levels": {"R1": 1}, "event_levels": {}})
        self.assertEqual(s["stage_stay"], {"per_task": {"TASK-Z": {}}, "per_stage_total": {}})

    def test_flow_structure_intact_with_zero_rejections(self):
        # 空事件不影响状态机形状：节点/边仍来自 workflow 配置
        f = self.agg.flow()
        workflow = load_bundle(None).workflow
        self.assertEqual(len(f["nodes"]), len(workflow["states"]))
        self.assertEqual(len(f["edges"]), sum(len(v) for v in workflow["transitions"].values()))
        self.assertEqual(sum(e["reject_count"] for e in f["edges"]), 0)
        self.assertEqual(f["node_rejections"], [])
        self.assertTrue(all(n["entered_by"] == [] for n in f["nodes"]))

    def test_timeline_without_events_or_history_is_empty(self):
        tl = self.agg.timeline("TASK-Z")
        self.assertEqual(tl["data_source"], "events")
        self.assertEqual(tl["points"], [])
        self.assertEqual(tl["stay"], {"segments": [], "total_seconds": 0})


class SparseEventFieldTests(unittest.TestCase):
    """缺 risk_level / details / stage / timestamp 的事件不得让聚合抛异常。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        events = [
            # 无 risk_level、无 details、无 stage
            {"event_id": "e1", "task_id": "TASK-Z", "event_type": "task.created",
             "timestamp": "2026-11-18T10:00:00Z"},
            # gate.failed 完全缺 details：只计失败，不产生拒绝边
            {"event_id": "e2", "task_id": "TASK-Z", "event_type": "gate.failed",
             "timestamp": "2026-11-18T10:01:00Z"},
            # B 形状但缺 checks：节点拒绝成立、失败检查项为空
            {"event_id": "e3", "task_id": "TASK-Z", "event_type": "gate.failed", "stage": "REVIEWING",
             "timestamp": "2026-11-18T10:02:00Z", "details": {"gate": "review"}},
            # 未知 event_type：kind=other，不报错
            {"event_id": "e4", "task_id": "TASK-Z", "event_type": "something.new",
             "timestamp": "2026-11-18T10:03:00Z"},
            {"event_id": "e5", "task_id": "TASK-Z", "event_type": "task.transitioned",
             "timestamp": "2026-11-18T10:04:00Z", "details": {"from": "CREATED", "to": "ANALYZING"}},
            # gate.failed 缺 timestamp：时间线 point 的 ts 为 None，不崩
            {"event_id": "e6", "task_id": "TASK-Z", "event_type": "gate.failed", "stage": "CREATED"},
        ]
        self.agg = build_project(Path(self._tmp.name), events=events)

    def test_missing_risk_level_counts_as_null_bucket(self):
        s = self.agg.summary()
        self.assertEqual(s["totals"]["risk_null_events"], 6)
        self.assertEqual(s["risk_distribution"]["event_levels"], {"null": 6})
        # 任务卡的风险等级来自 task.yaml，不受事件缺字段影响
        self.assertEqual(s["risk_distribution"]["task_levels"], {"R1": 1})

    def test_gate_failed_without_details_counts_but_adds_no_edge(self):
        s = self.agg.summary()
        self.assertEqual(s["totals"]["gate_failed"], 3)
        self.assertEqual(sum(e["count"] for e in s["rejection_edges"]), 1)
        self.assertEqual([e["kind"] for e in s["rejection_edges"]], ["check"])

    def test_gate_failed_without_stage_uses_none_bucket(self):
        self.assertEqual(self.agg.summary()["stage_rejections"], {"None": 1, "REVIEWING": 1, "CREATED": 1})

    def test_unknown_event_type_becomes_other_point(self):
        kinds = {p["kind"] for p in self.agg.timeline("TASK-Z")["points"]}
        self.assertIn("other", kinds)
        self.assertIn("created", kinds)
        self.assertIn("transition", kinds)

    def test_missing_timestamp_point_keeps_none_without_crashing(self):
        points = self.agg.timeline("TASK-Z")["points"]
        self.assertEqual(len(points), 6)
        self.assertIn(None, [p["ts"] for p in points])

    def test_flow_node_rejection_without_checks_has_empty_check_list(self):
        f = self.agg.flow()
        self.assertEqual(len(f["node_rejections"]), 1)
        self.assertEqual(f["node_rejections"][0]["gate"], "review")
        # 缺 checks 时聚合仍给出 state，不因缺字段丢失节点归属
        self.assertEqual(f["node_rejections"][0]["state"], "REVIEWING")


class SingleEventTaskTests(unittest.TestCase):
    """只有一个 task.created 事件的任务：计数为 1，不产生拒绝与停留。"""

    def test_single_created_event(self):
        with tempfile.TemporaryDirectory() as t:
            agg = build_project(
                Path(t),
                events=[{"event_id": "e1", "task_id": "TASK-Z", "event_type": "task.created",
                         "timestamp": "2026-11-18T10:00:00Z", "stage": "CREATED", "risk_level": "R1"}],
            )
            s = agg.summary()
            self.assertEqual(s["totals"]["events"], 1)
            self.assertEqual(s["totals"]["gate_failed"], 0)
            self.assertEqual(s["totals"]["gate_passed"], 0)
            self.assertEqual(s["stage_rejections"], {})
            tl = agg.timeline("TASK-Z")
            self.assertEqual(len(tl["points"]), 1)
            self.assertEqual(tl["points"][0]["kind"], "created")
            self.assertEqual(tl["points"][0]["stage"], "CREATED")
            # 无 transition → 无停留段
            self.assertEqual(tl["stay"]["segments"], [])


class EventsWithoutTaskYamlTests(unittest.TestCase):
    """只有 events、没有 task.yaml 的目录：不是任务，其事件不计入全局。"""

    def test_dir_without_task_yaml_is_not_a_task(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            agg = build_project(
                base,
                task_yaml=False,
                events=[{"event_id": "e1", "task_id": "TASK-Z", "event_type": "gate.failed",
                         "stage": "CREATED", "timestamp": "2026-11-18T10:00:00Z",
                         "details": {"attempted": "ANALYZING", "code": "artifact_missing",
                                     "violations": [{"kind": "missing_file"}]}}],
            )
            s = agg.summary()
            self.assertEqual(s["totals"], {"events": 0, "tasks": 0, "gate_passed": 0,
                                           "gate_failed": 0, "risk_null_events": 0})
            self.assertEqual(s["tasks"], [])
            self.assertEqual(s["rejection_edges"], [])
            f = agg.flow()
            self.assertEqual(sum(e["reject_count"] for e in f["edges"]), 0)
            self.assertIsNone(agg.timeline("TASK-Z"))

    def test_events_referencing_missing_dir_are_excluded(self):
        # 连目录都没有：事件只是孤儿，不能把 tasks 撑起来
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            (base / "events.jsonl").write_text(
                json.dumps({"event_id": "e1", "task_id": "TASK-GHOST", "event_type": "gate.passed",
                            "stage": "CREATED", "timestamp": "2026-11-18T10:00:00Z"}) + "\n",
                encoding="utf-8",
            )
            agg = Aggregator(PanelSource("project", base / "events.jsonl", base, {}), load_bundle(None).workflow)
            self.assertEqual(agg.summary()["totals"]["tasks"], 0)
            self.assertIsNone(agg.timeline("TASK-GHOST"))


class MissingEventsFileTests(unittest.TestCase):
    """events.jsonl 不存在（降级路径的边界变体：且 task 无 history）。"""

    def test_missing_events_file_degrades_to_empty_events(self):
        with tempfile.TemporaryDirectory() as t:
            agg = build_project(Path(t), events=None, write_events=False)
            s = agg.summary()
            self.assertEqual(s["totals"]["events"], 0)
            self.assertEqual(s["totals"]["tasks"], 1)
            tl = agg.timeline("TASK-Z")
            # 无 transition 事件且无 history：data_source 维持 events，points 为空
            self.assertEqual(tl["data_source"], "events")
            self.assertEqual(tl["points"], [])


if __name__ == "__main__":
    unittest.main()