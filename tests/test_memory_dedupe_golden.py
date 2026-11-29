"""Q7: HashEmbedding 0.92 阈值 golden set。

业务决定（FlowPM / docs/quality-baseline-requirements.md §Q7）：保持 0.92，不降阈值、
不换 provider。DUPLICATE 收窄为「词形近乎相同」（标点/空格/大小写/全半角/等长单字同义），
语义改写与中英混排列为 Known Limitation。

阈值唯一来源 = load_bundle().memory["curation"]["dedupe_similarity"]，测试内禁止写死第二个值。
金标对用 curator.propose 真实判定（DUPLICATE / PROPOSED），逐对打印相似度与判定。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import SRC  # noqa: F401 —— 确保 src 进入 sys.path

from chaos_flow.config import load_bundle
from chaos_flow.memory.curator import MemoryCurator
from chaos_flow.memory.db import MemoryDB
from chaos_flow.memory.embeddings import build_provider, cosine

# 一段足够长的基准文本：让「等长单字同义替换」落在 0.92 附近，构成真实分离带。
BASE = "架构决策帧分发改用共享内存替代管道传输以降低拷贝开销并满足p99延迟指标要求"

# (人工标签, 文本A, 文本B)。duplicate 7 对（4 对非完全相同且覆盖标点/空格/大小写/全半角/单字同义），
# distinct 7 对（扩写/近义改写/语序变化/删减/标题同内容异/中英混排/不同主题）。
GOLDEN_PAIRS = [
    ("DUPLICATE", BASE, BASE),
    ("DUPLICATE", BASE, BASE[:20] + "：" + BASE[20:] + "。"),
    ("DUPLICATE", BASE, "  " + BASE + "  "),
    ("DUPLICATE", BASE, BASE.replace("p99", "P99")),
    ("DUPLICATE", BASE, BASE.replace("管道", "管线")),
    ("DUPLICATE", BASE, BASE.replace("改用", "改由")),
    ("DUPLICATE", BASE, BASE.replace("p99", "Ｐ９９")),
    ("PROPOSED", BASE, "架构决策帧分发改用磁盘缓存替代管道传输以降低拷贝开销并满足p99延迟指标要求"),
    ("PROPOSED", BASE, "架构决策帧分发改用临时文件替代管道传输以降低拷贝开销并满足p99延迟指标要求"),
    ("PROPOSED", BASE, "架构决策帧分发改用共享内存替代管道广播以降低拷贝开销并满足p99延迟指标要求"),
    ("PROPOSED", BASE, "架构决策帧分发改用共享内存替代管道传输以降低拷贝开销"),
    ("PROPOSED", "决策用共享内存\npipe拷贝太慢", "决策用共享内存\n收到42个feature请求"),
    ("PROPOSED", BASE, "Decision use shared memory for frame dispatch"),
    ("PROPOSED", BASE, "数据库索引重建脚本为orders表加复合索引"),
]


class DedupeGoldenSetTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_bundle()
        self.threshold = float(self.bundle.memory["curation"]["dedupe_similarity"])
        self.emb_cfg = self.bundle.memory["embedding"]
        self.provider = build_provider(self.emb_cfg)

    def _judge(self, a: str, b: str):
        """用真实 curator 判定第二条相对于第一条是 DUPLICATE 还是 PROPOSED，返回 (status, sim)。"""
        with tempfile.TemporaryDirectory() as d:
            db = MemoryDB(Path(d) / "m.db")
            try:
                db.upsert_project("p", "P", d)
                cur = MemoryCurator(db, self.bundle.memory["curation"], self.provider)
                first = cur.propose(project_id="p", type="Decision", title=a.split("\n")[0], content=a)
                second = cur.propose(project_id="p", type="Decision", title=b.split("\n")[0], content=b)
                sim = cosine(self.provider.embed_one(a), self.provider.embed_one(b))
                # 完全相同文本逐字节一致时 propose 的 sim 字段才是真值；否则用余弦实测
                return second.status, sim, first
            finally:
                db.close()

    def test_golden_pairs_match_labels_and_threshold_is_separating(self):
        dup_sims: list[float] = []
        prop_sims: list[float] = []
        for label, a, b in GOLDEN_PAIRS:
            with self.subTest(label=label, a=a[:24], b=b[:24]):
                status, sim, _ = self._judge(a, b)
                expected = "DUPLICATE" if label == "DUPLICATE" else "PROPOSED"
                print(f"  {label:9s} sim={sim:.4f} judge={status:9s} {a[:24]!r} vs {b[:24]!r}")
                self.assertEqual(status, expected)
                if label == "DUPLICATE":
                    self.assertGreaterEqual(sim, self.threshold)
                    dup_sims.append(sim)
                else:
                    self.assertLess(sim, self.threshold)
                    prop_sims.append(sim)

        # 阈值处于真实分离带：至少一对 dup 落在 [t, t+0.05]、一对 distinct 落在 [t-0.12, t)
        self.assertTrue(any(self.threshold <= s <= self.threshold + 0.05 for s in dup_sims),
                        f"没有 duplicate 落在分离带上沿：{dup_sims}")
        self.assertTrue(any(self.threshold - 0.12 <= s < self.threshold for s in prop_sims),
                        f"没有 distinct 落在分离带下沿：{prop_sims}")
        # 不许重叠：distinct 最高必须严格低于 duplicate 最低
        self.assertLess(max(prop_sims), min(dup_sims),
                        f"distinct {max(prop_sims):.4f} >= duplicate {min(dup_sims):.4f}，阈值重叠")

    def test_non_identical_duplicates_cover_four_wordform_classes(self):
        non_identical = [(a, b) for label, a, b in GOLDEN_PAIRS if label == "DUPLICATE" and a != b]
        self.assertGreaterEqual(len(non_identical), 4)


if __name__ == "__main__":
    unittest.main()
