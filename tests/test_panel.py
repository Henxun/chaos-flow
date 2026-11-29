"""Panel 聚合层与布局单测。

断言口径见 docs/panel-architecture.md §7（A2–A8 的单测部分）；
examples 数字是 golden 断言（真实数据实测值，写死是对的）。
多任务 fixture 的数据为合成（设计 §7 要求），测试内注明。
"""

from __future__ import annotations

import importlib.resources
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

from chaos_flow.config import load_bundle
from chaos_flow.panel.aggregate import Aggregator
from chaos_flow.panel.layout import FLOW_LAYOUT, autosuggest_layout, resolve_layout
from chaos_flow.panel.server import validate_host
from chaos_flow.panel.source import PanelSource, resolve_source
from chaos_flow.util import ChaosError


def examples_aggregator() -> Aggregator:
    """examples 真实数据 + 全局 workflow 配置。"""
    return Aggregator(resolve_source(examples=True, root=None), load_bundle(None).workflow)


class FlowStructureTests(unittest.TestCase):
    """A2：状态机结构完整性（期望值从 workflow 动态取，不硬编码 14/51）。"""

    @classmethod
    def setUpClass(cls):
        cls.agg = examples_aggregator()
        cls.workflow = load_bundle(None).workflow

    def test_flow_nodes_match_states(self):
        flow = self.agg.flow()
        states = self.workflow["states"]
        self.assertEqual(len(flow["nodes"]), len(states))
        self.assertEqual([n["id"] for n in flow["nodes"]], list(states))

    def test_flow_edges_match_transitions(self):
        flow = self.agg.flow()
        expected = sum(len(v) for v in self.workflow["transitions"].values())
        self.assertEqual(len(flow["edges"]), expected)

    def test_flow_node_kinds_present(self):
        kinds = {n["kind"] for n in self.agg.flow()["nodes"]}
        self.assertEqual(kinds, {"normal", "abnormal", "terminal"})

    def test_task_visited_nines_states(self):
        entered = {n["id"] for n in self.agg.flow()["nodes"] if n["entered_by"]}
        self.assertEqual(len(entered), 9)
        self.assertIn("IMPLEMENTING", entered)
        self.assertNotIn("BLOCKED", entered)


class RejectionEdgesGoldenTests(unittest.TestCase):
    """A3：拒绝边 golden 断言（examples 实测七条，合计 11）。"""

    @classmethod
    def setUpClass(cls):
        cls.edges = examples_aggregator().summary()["rejection_edges"]

    def test_seven_edges_eleven_rejections(self):
        self.assertEqual(len(self.edges), 7)
        self.assertEqual(sum(e["count"] for e in self.edges), 11)

    def test_artifact_nine_check_two(self):
        a = [e for e in self.edges if e["kind"] == "artifact"]
        b = [e for e in self.edges if e["kind"] == "check"]
        self.assertEqual(sum(e["count"] for e in a), 9)
        self.assertEqual(sum(e["count"] for e in b), 2)

    def test_edge_shapes_match_examples(self):
        got = {
            (e["from"], e["to"], e.get("gate")): e["count"]
            for e in self.edges
        }
        self.assertEqual(
            got,
            {
                ("CREATED", "ANALYZING", None): 3,
                ("ANALYZING", "DESIGNING", None): 1,
                ("IMPLEMENTING", "REVIEWING", None): 1,
                ("REVIEWING", "VERIFYING", None): 3,
                ("VERIFYING", "COMPLETED", None): 1,
                ("REVIEWING", None, "review"): 1,
                ("COMPLETED", None, "acceptance"): 1,
            },
        )

    def test_event_ids_cover_eleven_events(self):
        ids = [eid for e in self.edges for eid in e["event_ids"]]
        self.assertEqual(len(ids), 11)
        self.assertEqual(len(set(ids)), 11)


class SummaryGoldenTests(unittest.TestCase):
    """A4：看板核心数字（真实数据实测值）。"""

    @classmethod
    def setUpClass(cls):
        cls.s = examples_aggregator().summary()

    def test_totals(self):
        self.assertEqual(
            self.s["totals"],
            {"events": 29, "tasks": 1, "gate_passed": 5, "gate_failed": 11, "risk_null_events": 9},
        )

    def test_stage_rejections(self):
        self.assertEqual(
            self.s["stage_rejections"],
            {"REVIEWING": 4, "CREATED": 3, "IMPLEMENTING": 1, "ANALYZING": 1, "VERIFYING": 1, "COMPLETED": 1},
        )

    def test_rejection_reasons(self):
        rr = self.s["rejection_reasons"]
        self.assertEqual(rr["codes"], {"artifact_missing": 9})
        self.assertEqual(
            rr["violation_kinds"],
            {"missing_file": 9, "placeholder_left": 2, "too_short": 1, "missing_section": 1},
        )
        self.assertEqual(sum(rr["violation_kinds"].values()), 13)
        self.assertEqual(rr["failed_checks"], {"review_result_ok": 1, "acceptance_criteria_closed": 1})

    def test_risk_distribution(self):
        self.assertEqual(self.s["risk_distribution"]["task_levels"], {"R2": 1})
        self.assertEqual(self.s["risk_distribution"]["event_levels"], {"R2": 20, "null": 9})

    def test_stage_stay_e1_corrected(self):
        per_task = self.s["stage_stay"]["per_task"]["TASK-001"]
        self.assertEqual(per_task["IMPLEMENTING"], 105)  # E1 修正：66+39
        self.assertEqual(per_task["REVIEWING"], 107)     # E1 修正：40+67
        self.assertEqual(
            {k: per_task[k] for k in ("CREATED", "ANALYZING", "DESIGNING", "TEST_PLANNING", "TDD", "VERIFYING", "COMPLETED")},
            {"CREATED": 166, "ANALYZING": 106, "DESIGNING": 20, "TEST_PLANNING": 0, "TDD": 0, "VERIFYING": 156, "COMPLETED": 0},
        )
        self.assertEqual(sum(per_task.values()), 660)

    def test_rework(self):
        self.assertEqual(self.s["rework"]["review_cycles"], 1)
        self.assertEqual(self.s["rework"]["implementation_retries"], 0)
        self.assertEqual(self.s["rework"]["test_retries"], 0)
        self.assertEqual(
            self.s["rework"]["backward_transitions"],
            [{"from": "REVIEWING", "to": "IMPLEMENTING", "count": 1}],
        )

    def test_task_card_fields(self):
        card = self.s["tasks"][0]
        self.assertEqual(card["id"], "TASK-001")
        self.assertEqual(card["status"], "COMPLETED")
        self.assertEqual(card["type"], "feature")
        self.assertEqual(card["risk_level"], "R2")
        self.assertEqual(card["risk_score"], 60.0)
        self.assertEqual(card["tags"], ["ipc_protocol_change"])
        self.assertEqual(
            card["risk_factors"],
            {"data_safety": 0.0, "architecture_impact": 1.0, "security": 0.5,
             "compatibility": 1.0, "reversibility": 0.5, "scope": 1.0},
        )
        self.assertTrue(any("ipc_protocol_change" in r for r in card["risk_reasons"]))
        self.assertEqual(card["acceptance_criteria_count"], 2)
        self.assertFalse(card["approval_required"])
        self.assertTrue(card["autonomous"])
        self.assertEqual(card["current_agent"], "memory")
        self.assertEqual(card["gate_passed"], 5)
        self.assertEqual(card["gate_failed"], 11)
        self.assertTrue(card["has_backward_transition"])
        self.assertEqual(card["stages_visited"], 9)


class TimelineGoldenTests(unittest.TestCase):
    """A5：时间线 points / stay（E1 修正值）。"""

    @classmethod
    def setUpClass(cls):
        cls.tl = examples_aggregator().timeline("TASK-001")

    def test_data_source_is_events(self):
        self.assertEqual(self.tl["data_source"], "events")

    def test_point_kinds(self):
        kinds = {}
        for p in self.tl["points"]:
            kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
        self.assertEqual(
            kinds,
            {"created": 1, "risk_assessed": 1, "gate_failed": 11, "transition": 10,
             "gate_passed": 5, "completed": 1},
        )

    def test_stay_segments(self):
        segs = {s["state"]: s for s in self.tl["stay"]["segments"]}
        self.assertEqual(segs["IMPLEMENTING"]["parts_seconds"], [66, 39])
        self.assertEqual(segs["IMPLEMENTING"]["total_seconds"], 105)
        self.assertEqual(segs["REVIEWING"]["parts_seconds"], [40, 67])
        self.assertEqual(segs["REVIEWING"]["total_seconds"], 107)
        self.assertEqual(self.tl["stay"]["total_seconds"], 660)

    def test_lanes_and_report(self):
        agents = [lane["agent"] for lane in self.tl["lanes"]]
        self.assertIn("orchestrator", agents)
        self.assertIn(None, agents)  # 门禁泳道
        self.assertIsNotNone(self.tl["report_markdown"])

    def test_unknown_task_returns_none(self):
        self.assertIsNone(examples_aggregator().timeline("TASK-404"))

    def test_timeline_history_fallback(self):
        """A8：删掉 events.jsonl 后降级 history，口径不变（不动仓库 examples/）。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        shutil.copytree(ROOT / "examples", base / "examples")
        (base / "examples" / "events.jsonl").unlink()
        src = PanelSource("examples", base / "examples" / "events.jsonl", base / "examples", {})
        tl = Aggregator(src, load_bundle(None).workflow).timeline("TASK-001")
        self.assertEqual(tl["data_source"], "history")
        kinds = [p["kind"] for p in tl["points"]]
        self.assertEqual(kinds.count("transition"), 10)
        segs = {s["state"]: s for s in tl["stay"]["segments"]}
        self.assertEqual(segs["IMPLEMENTING"]["total_seconds"], 105)
        self.assertEqual(segs["REVIEWING"]["total_seconds"], 107)


class LayoutAndHostTests(unittest.TestCase):
    """A6 单测部分 + 布局兜底。"""

    def test_validate_host_whitelist(self):
        self.assertEqual(validate_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(validate_host("::1"), "::1")
        self.assertEqual(validate_host("localhost"), "127.0.0.1")

    def test_validate_host_fail_closed(self):
        for bad in ("0.0.0.0", "192.168.1.5", "example.com", "", "127.0.0.2", "localhost.localdomain"):
            with self.subTest(host=bad):
                with self.assertRaises(ChaosError):
                    validate_host(bad)

    def test_layout_covers_all_workflow_states(self):
        states = load_bundle(None).workflow["states"]
        self.assertTrue(all(s in FLOW_LAYOUT for s in states))

    def test_autosuggest_appends_unknown_without_touching_known(self):
        layout = autosuggest_layout(["CREATED", "STAGING", "PAIRING"], {})
        for state, coord in FLOW_LAYOUT.items():
            self.assertEqual(layout[state], coord)
        self.assertIn("STAGING", layout)
        self.assertIn("PAIRING", layout)
        self.assertNotEqual(layout["STAGING"], layout["PAIRING"])

    def test_resolve_layout_passthrough(self):
        states = load_bundle(None).workflow["states"]
        self.assertEqual(resolve_layout(states, {}), FLOW_LAYOUT)


class PackagingTests(unittest.TestCase):
    """A7（零依赖）+ 静态资产可被 importlib.resources 读到（防安装后 404）。"""

    def test_dependencies_unchanged(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('dependencies = ["PyYAML>=6.0"]', text)

    def test_static_assets_readable_via_importlib(self):
        base = importlib.resources.files("chaos_flow.panel") / "static"
        for name, min_size in (("index.html", 300), ("app.js", 2000), ("style.css", 300)):
            data = (base / name).read_bytes()
            self.assertGreater(len(data), min_size, name)


class MultiTaskMergeTests(unittest.TestCase):
    """合成 fixture（数据为构造，非真实运行）：全局 = 各任务之和。"""

    def _fixtures(self, base: Path) -> None:
        events: list[dict] = []
        # 任务 A：R1，一次 A 形状拒绝，无回退
        (base / "TASK-A").mkdir(parents=True)
        (base / "TASK-A" / "task.yaml").write_text(
            "id: TASK-A\ntitle: A\nstatus: COMPLETED\ntype: feature\n"
            "created_at: '2026-11-18T10:00:00Z'\nupdated_at: '2026-11-18T10:06:00Z'\n"
            "request:\n  tags: []\n  acceptance_criteria: []\n"
            "risk:\n  level: R1\n  score: 30.0\n  factors: {}\n  reasons: []\n"
            "  approval_required: false\n"
            "execution:\n  autonomous: true\n  review_cycles: 0\n"
            "  implementation_retries: 0\n  test_retries: 0\n"
            "  history:\n"
            "  - {from: CREATED, to: ANALYZING, at: '2026-11-18T10:02:00Z'}\n"
            "  - {from: ANALYZING, to: COMPLETED, at: '2026-11-18T10:06:00Z'}\n",
            encoding="utf-8",
        )
        events.append({"event_id": "e-a1", "task_id": "TASK-A", "timestamp": "2026-11-18T10:00:00Z", "agent": "orchestrator", "event_type": "task.created", "stage": "CREATED", "risk_level": "R1", "result": "success", "details": {}})
        events.append({"event_id": "e-a2", "task_id": "TASK-A", "timestamp": "2026-11-18T10:01:00Z", "agent": "orchestrator", "event_type": "gate.failed", "stage": "CREATED", "risk_level": None, "result": "failure", "details": {"attempted": "ANALYZING", "code": "artifact_missing", "reasons": [], "violations": [{"artifact": "analysis.md", "kind": "missing_file", "detail": "x"}]}})
        # 任务 B：R3，两次不同边拒绝，两圈回退
        (base / "TASK-B").mkdir(parents=True)
        (base / "TASK-B" / "task.yaml").write_text(
            "id: TASK-B\ntitle: B\nstatus: REVIEWING\ntype: feature\n"
            "created_at: '2026-11-18T11:00:00Z'\nupdated_at: '2026-11-18T11:30:00Z'\n"
            "request:\n  tags: []\n  acceptance_criteria: []\n"
            "risk:\n  level: R3\n  score: 90.0\n  factors: {}\n  reasons: []\n"
            "  approval_required: true\n"
            "execution:\n  autonomous: false\n  review_cycles: 2\n"
            "  implementation_retries: 0\n  test_retries: 0\n"
            "  history:\n"
            "  - {from: CREATED, to: ANALYZING, at: '2026-11-18T11:02:00Z'}\n"
            "  - {from: ANALYZING, to: IMPLEMENTING, at: '2026-11-18T11:05:00Z'}\n"
            "  - {from: IMPLEMENTING, to: REVIEWING, at: '2026-11-18T11:10:00Z'}\n"
            "  - {from: REVIEWING, to: IMPLEMENTING, at: '2026-11-18T11:15:00Z'}\n"
            "  - {from: IMPLEMENTING, to: REVIEWING, at: '2026-11-18T11:20:00Z'}\n"
            "  - {from: REVIEWING, to: IMPLEMENTING, at: '2026-11-18T11:25:00Z'}\n",
            encoding="utf-8",
        )
        events.append({"event_id": "e-b1", "task_id": "TASK-B", "timestamp": "2026-11-18T11:00:00Z", "agent": "orchestrator", "event_type": "task.created", "stage": "CREATED", "risk_level": "R3", "result": "success", "details": {}})
        events.append({"event_id": "e-b2", "task_id": "TASK-B", "timestamp": "2026-11-18T11:03:00Z", "agent": None, "event_type": "gate.failed", "stage": "ANALYZING", "risk_level": None, "result": "failure", "details": {"attempted": "DESIGNING", "code": "artifact_missing", "reasons": [], "violations": [{"artifact": "design.md", "kind": "missing_file", "detail": "x"}]}})
        events.append({"event_id": "e-b3", "task_id": "TASK-B", "timestamp": "2026-11-18T11:12:00Z", "agent": None, "event_type": "gate.failed", "stage": "REVIEWING", "risk_level": None, "result": "failure", "details": {"gate": "review", "checks": [{"name": "review_result_ok", "passed": False, "detail": "changes requested"}]}})
        with (base / "events.jsonl").open("w", encoding="utf-8") as fh:
            for e in events:
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")

    def test_global_equals_sum_of_tasks(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self._fixtures(base)
        src = PanelSource("project", base / "events.jsonl", base, {})
        agg = Aggregator(src, load_bundle(None).workflow)

        summary = agg.summary()
        self.assertEqual(summary["totals"]["tasks"], 2)
        self.assertEqual(summary["totals"]["gate_failed"], 3)
        self.assertEqual(summary["totals"]["events"], 5)
        self.assertEqual(summary["risk_distribution"]["task_levels"], {"R1": 1, "R3": 1})
        self.assertEqual(summary["risk_distribution"]["event_levels"], {"R1": 1, "R3": 1, "null": 3})
        self.assertEqual(summary["stage_rejections"], {"CREATED": 1, "ANALYZING": 1, "REVIEWING": 1})
        self.assertEqual(summary["rejection_reasons"]["violation_kinds"], {"missing_file": 2})
        self.assertEqual(summary["rejection_reasons"]["failed_checks"], {"review_result_ok": 1})
        self.assertEqual(summary["rework"]["review_cycles"], 2)
        self.assertEqual(
            summary["rework"]["backward_transitions"],
            [{"from": "REVIEWING", "to": "IMPLEMENTING", "count": 2}],
        )
        # stay 合并：A 的 CREATED 120s + B 的 CREATED 120s = 240
        per_stage = summary["stage_stay"]["per_stage_total"]
        self.assertEqual(per_stage["CREATED"], 240)
        # 拒绝边：两条 A 形状 + 一条 B 形状
        edges = summary["rejection_edges"]
        self.assertEqual(sum(e["count"] for e in edges), 3)
        self.assertEqual(len([e for e in edges if e["kind"] == "artifact"]), 2)
        self.assertEqual(len([e for e in edges if e["kind"] == "check"]), 1)
        # 任务卡
        cards = {t["id"]: t for t in summary["tasks"]}
        self.assertTrue(cards["TASK-A"]["autonomous"])
        self.assertFalse(cards["TASK-B"]["autonomous"])
        self.assertTrue(cards["TASK-B"]["approval_required"])
        self.assertFalse(cards["TASK-A"]["has_backward_transition"])
        self.assertTrue(cards["TASK-B"]["has_backward_transition"])


class OrphanEventTests(unittest.TestCase):
    """孤儿事件（引用不存在任务目录）不计入全局：全局 = 各任务之和（设计 §4.1）。

    场景：任务目录被清理/归档后 events.jsonl 残留其事件。
    数据为合成（沙箱副本追加，不动仓库 examples/）。
    """

    def _sandbox_with_orphans(self) -> Path:
        base = Path(tempfile.mkdtemp()) / "examples"
        shutil.copytree(ROOT / "examples", base)
        orphans = [
            {"event_id": "evt-orphan-1", "task_id": "TASK-999", "timestamp": "2026-11-18T01:00:00Z",
             "agent": None, "event_type": "gate.failed", "stage": "CREATED", "risk_level": None,
             "result": "failure",
             "details": {"attempted": "ANALYZING", "code": "artifact_missing", "reasons": [],
                         "violations": [{"artifact": "x.md", "kind": "missing_file", "detail": "y"}]}},
            {"event_id": "evt-orphan-2", "task_id": "TASK-999", "timestamp": "2026-11-18T01:01:00Z",
             "agent": None, "event_type": "gate.passed", "stage": "CREATED", "risk_level": "R1",
             "result": "success", "details": {}},
        ]
        with (base / "events.jsonl").open("a", encoding="utf-8") as fh:
            for e in orphans:
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
        return base.parent / "examples"

    def test_orphan_events_excluded_from_summary(self):
        base = self._sandbox_with_orphans()
        self.addCleanup(lambda: shutil.rmtree(base.parent, ignore_errors=True))
        src = PanelSource("examples", base / "events.jsonl", base, {})
        agg = Aggregator(src, load_bundle(None).workflow)
        s = agg.summary()
        # 全局 = 各任务之和：孤儿事件的 +1/+1 不出现
        self.assertEqual(s["totals"]["gate_failed"], 11)
        self.assertEqual(s["totals"]["gate_passed"], 5)
        self.assertEqual(s["totals"]["events"], 29)
        self.assertEqual(s["totals"]["risk_null_events"], 9)
        self.assertEqual([t["id"] for t in s["tasks"]], ["TASK-001"])
        self.assertEqual(sum(t["gate_failed"] for t in s["tasks"]), s["totals"]["gate_failed"])
        self.assertEqual(len(s["rejection_edges"]), 7)  # 孤儿拒绝边不进全局

    def test_orphan_events_excluded_from_flow(self):
        base = self._sandbox_with_orphans()
        self.addCleanup(lambda: shutil.rmtree(base.parent, ignore_errors=True))
        src = PanelSource("examples", base / "events.jsonl", base, {})
        flow = Aggregator(src, load_bundle(None).workflow).flow()
        self.assertEqual(sum(e["reject_count"] for e in flow["edges"]), 9)  # A 形状仍 9
        self.assertEqual(len(flow["node_rejections"]), 2)  # B 形状仍 2


class ServerRoutesTests(unittest.TestCase):
    """HTTP 集成：三条视图路由 + 三视图导航 + 静态资产可达（A1 简化版，线程内起服务）。"""

    @classmethod
    def setUpClass(cls):
        from chaos_flow.panel.server import make_server

        cls.source = resolve_source(examples=True, root=None)
        cls.workflow = load_bundle(None).workflow
        cls.server = make_server(cls.source, cls.workflow, "127.0.0.1", 0)
        import threading

        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _get(self, path: str):
        import urllib.request

        with urllib.request.urlopen(self.base + path, timeout=10) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")

    def test_loopback_only_bind(self):
        self.assertIn(self.server.server_address[0], ("127.0.0.1", "::1"))

    def test_index_redirects_to_flow(self):
        import urllib.request

        with urllib.request.urlopen(self.base + "/", timeout=10) as resp:
            self.assertEqual(resp.status, 200)  # urllib 自动跟随 301
            self.assertEqual(resp.url.rsplit("/", 1)[-1], "flow")

    def test_three_view_pages_served(self):
        for path in ("/flow", "/quality", "/timeline/TASK-001"):
            with self.subTest(path=path):
                status, ctype, body = self._get(path)
                self.assertEqual(status, 200)
                self.assertTrue(ctype.startswith("text/html"))
                self.assertIn("chaos-flow 面板", body)
                # 三视图导航一键可达
                self.assertIn('href="/flow"', body)
                self.assertIn('href="/quality"', body)
                self.assertIn('href="/timeline"', body)
                # 任务选择器与视图容器存在
                self.assertIn('id="task-select"', body)
                self.assertIn('id="view"', body)

    def test_static_assets_served(self):
        for name, ctype_part in (("index.html", "text/html"), ("app.js", "text/javascript"), ("style.css", "text/css")):
            with self.subTest(name=name):
                status, ctype, _ = self._get("/static/" + name)
                self.assertEqual(status, 200)
                self.assertIn(ctype_part, ctype)


class StaticAssetContractTests(unittest.TestCase):
    """前端资产契约：三视图渲染函数存在、安全渲染只用 textContent。"""

    BASE = importlib.resources.files("chaos_flow.panel") / "static"

    @classmethod
    def setUpClass(cls):
        cls.app_js = (cls.BASE / "app.js").read_text(encoding="utf-8")
        cls.index_html = (cls.BASE / "index.html").read_text(encoding="utf-8")
        cls.style_css = (cls.BASE / "style.css").read_text(encoding="utf-8")

    def test_three_view_renderers_present(self):
        for fn in ("renderFlow", "renderQuality", "renderTimeline"):
            self.assertIn("function " + fn, self.app_js, fn)

    def test_no_innerhtml_anywhere(self):
        # 精确匹配赋值/调用模式；注释里出现"不使用 innerHTML"字样不算
        import re

        self.assertIsNone(re.search(r"\.innerHTML\s*[=+]", self.app_js), "app.js 不得使用 innerHTML 赋值")
        self.assertIsNone(re.search(r"innerHTML\s*=", self.index_html), "index.html 内联脚本不得使用 innerHTML")

    def test_quality_view_covers_required_metrics(self):
        # goal stage 4 验收口径：检查项拒绝计数、风险分布、阶段停留、任务类型分布、返工
        for token in ("stage_rejections", "rejection_reasons", "risk_distribution",
                      "stage_stay", "rework"):
            self.assertIn(token, self.app_js, token)
        self.assertIn("任务类型分布", self.app_js)
        self.assertIn("返工指标", self.app_js)

    def test_timeline_view_covers_required_features(self):
        # 纵向泳道（B2 裁决）、簇展开、UTC/本地切换、停留带状图、门禁拒绝标注
        self.assertIn("clusterByTs", self.app_js)
        self.assertIn("localTime", self.app_js)
        self.assertIn("stayBelt", self.app_js)
        self.assertIn("gate_failed", self.app_js)
        self.assertIn("data_source", self.app_js)
        # B2：每 agent 一条纵向泳道、可折叠、null 归门禁泳道
        self.assertIn("renderSwimGrid", self.app_js)
        self.assertIn("LANE_COLLAPSED", self.app_js)
        self.assertIn("门禁", self.app_js)  # null agent 的泳道名

    def test_timeline_default_task_redirect(self):
        # /timeline 无 id 时跳到第一个任务（首页一键到达三视图的落点）
        self.assertIn("location.replace(\"/timeline/\"", self.app_js)

    def test_css_has_view_styles(self):
        for cls in (".num-card", ".cluster", ".belt-seg", ".tz-toggle", ".swim-grid", ".swim-head", ".swim-mark", ".pt-decision"):
            self.assertIn(cls, self.style_css, cls)


class S1S3RegressionTests(unittest.TestCase):
    """FlowReview stage 5 问题清单的回归锁。

    S1：`::1` 白名单放行后必须真能绑定（AF_INET6），不是 gaierror。
    S3：非法端口（负数 / 超范围）给友好错误 + exit 2，不抛裸 traceback。
    """

    def test_ipv6_loopback_actually_binds_and_serves(self):
        """S1：::1 起服务 + 真实 HTTP 请求 + 关闭。"""
        import threading
        import urllib.request

        from chaos_flow.panel.server import make_server

        src = resolve_source(examples=True, root=None)
        server = make_server(src, load_bundle(None).workflow, "::1", 0)
        self.assertEqual(server.server_address[0], "::1")
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        # 本机回环请求不得走系统代理（CI/开发机常见 http_proxy 会劫持 [::1] 变 502）
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open("http://[::1]:%d/api/meta" % server.server_address[1], timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["tasks"], ["TASK-001"])
        finally:
            server.shutdown()
            server.server_close()

    def test_bad_ports_return_two_without_traceback(self):
        """S3：--port -5 / 99999 → 友好信息 + exit 2，异常不外漏。"""
        from chaos_flow.panel.server import run_panel

        for bad_port in (-5, 99999):
            with self.subTest(port=bad_port):
                code = run_panel(None, examples=True, port=bad_port, open_browser=False)
                self.assertEqual(code, 2)


class BadTaskYamlRegressionTests(unittest.TestCase):
    """stage 6 健壮性缺口的回归锁（FlowTest 实测发现的 medium/low-medium）。

    缺口 1：单个坏 task.yaml 曾让 /api/summary /api/flow /api/timeline 全 500
            且响应体泄漏绝对路径。
    缺口 2：transition 事件缺 timestamp 曾让停留计算抛 ValueError。
    fixture 为合成（沙箱副本 + 手写坏数据，仅限测试），不动仓库 examples/。
    """

    def _sandbox(self, break_yaml: bool, bad_ts_events: int) -> Path:
        base = Path(tempfile.mkdtemp()) / "examples"
        shutil.copytree(ROOT / "examples", base)
        if break_yaml:
            (base / "TASK-001" / "task.yaml").write_text(
                "id: TASK-001\n  bad: [unclosed\n", encoding="utf-8"
            )
        if bad_ts_events:
            with (base / "events.jsonl").open("a", encoding="utf-8") as fh:
                for i in range(bad_ts_events):
                    fh.write(json.dumps({
                        "event_id": f"evt-badts-{i}", "task_id": "TASK-001", "timestamp": None,
                        "agent": "x", "event_type": "task.transitioned", "stage": "CREATED",
                        "risk_level": None, "result": "success",
                        "details": {"from": "CREATED", "to": "BLOCKED", "reason": None},
                    }, ensure_ascii=False) + "\n")
        return base

    def _agg(self, base: Path) -> Aggregator:
        src = PanelSource("examples", base / "events.jsonl", base, {})
        return Aggregator(src, load_bundle(None).workflow)

    def test_bad_task_yaml_degrades_not_500_and_no_path_leak(self):
        base = self._sandbox(break_yaml=True, bad_ts_events=0)
        self.addCleanup(lambda: shutil.rmtree(base.parent, ignore_errors=True))
        agg = self._agg(base)
        summary = agg.summary()
        self.assertEqual(summary["totals"]["tasks"], 0)
        self.assertEqual(summary["tasks"], [])
        flow = agg.flow()
        self.assertEqual(len(flow["nodes"]), 14)  # 状态机仍完整
        self.assertEqual(len(flow["edges"]), 51)
        raw = json.dumps(summary, ensure_ascii=False) + json.dumps(flow, ensure_ascii=False)
        self.assertNotIn("/var/", raw)
        self.assertNotIn("/tmp/", raw)
        self.assertNotIn("/private/", raw)
        # Chief 要求②：跳过不静默——meta 暴露 skipped_tasks 且无路径
        meta = agg.meta()
        self.assertEqual(meta["tasks"], [])
        self.assertEqual(len(meta["skipped_tasks"]), 1)
        self.assertEqual(meta["skipped_tasks"][0]["task_id"], "TASK-001")
        self.assertIn("无法解析", meta["skipped_tasks"][0]["reason"])
        self.assertNotIn("/", meta["skipped_tasks"][0]["reason"])

    def test_missing_timestamp_transition_skipped_in_stay_not_crash(self):
        base = self._sandbox(break_yaml=False, bad_ts_events=2)
        self.addCleanup(lambda: shutil.rmtree(base.parent, ignore_errors=True))
        agg = self._agg(base)
        tl = agg.timeline("TASK-001")
        self.assertEqual(tl["data_source"], "events")
        self.assertEqual(tl["stay"]["total_seconds"], 660)  # 坏步骤不参与停留
        self.assertEqual(len(tl["points"]), 31)  # 事件本身保留（29+2）
        s = agg.summary()
        self.assertEqual(s["totals"]["events"], 31)
        self.assertEqual(s["totals"]["gate_failed"], 11)  # 正常数字不受影响


if __name__ == "__main__":
    unittest.main()
