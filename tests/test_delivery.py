"""送标服务验收与回归测试（仅标准库 unittest，pytest 也可收集）。

运行：
    cd /workspace && python3 -B -m unittest discover -s tests -v
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from volumedraft.delivery import (  # noqa: E402
    MaterialStore,
    build_block_material,
    canonical_hash,
    registry_from_dict,
    review_batch,
    review_report,
    run_acceptance,
    run_scenario,
    score_batch,
    score_query,
    seal_archive,
)
from volumedraft.delivery.acceptance import (  # noqa: E402
    ACCEPTANCE_AS_OF,
    FAR_FUTURE,
    FULL_COORDS,
    QUERIES as ACC_QUERIES,
    REGISTRY_DICT as ACC_REGISTRY_DICT,
    _build_materials as acc_build_materials,
)
from volumedraft.delivery.kernel import centralized_query_values  # noqa: E402
from volumedraft.delivery.queries import normalize_query  # noqa: E402


def lcg_values(seed: int, count: int, modulus: int = 21, offset: int = 10):
    state = seed & 0x7FFFFFFF
    out = []
    for _ in range(count):
        state = (1103515245 * state + 12345) & 0x7FFFFFFF
        out.append(state % modulus - offset)
    return tuple(out)


def make_equivalence_fixture(partition, ridge, seed=7):
    """构造同一逻辑批在指定划片下的登记、原始坐标与站内资料。"""
    dim = 8
    refs = [("r1", 2), ("r2", 1), ("r3", 3)]
    cands = [("c0", 1), ("c1", 2), ("c2", 1), ("c3", 3), ("c4", 2), ("c5", 1)]
    coords: dict[str, tuple[int, ...]] = {}
    for index, (rid, _q) in enumerate(refs + cands):
        coords[rid] = lcg_values(seed + index * 131, dim)

    blocks = []
    stations = []
    materials = []
    for bi, (start, end) in enumerate(partition):
        bid = f"blk{bi}"
        sid = f"sta{bi}"
        blocks.append({"block_id": bid, "start": start, "end": end, "station_id": sid})
        stations.append({"station_id": sid, "blocks": [bid]})
        slice_coords = {rid: list(vec[start:end]) for rid, vec in coords.items()}
        materials.append(
            build_block_material(
                registry_from_dict({
                    "version": "eq-v1", "ridge": ridge,
                    "reference": [{"id": rid, "quality": q} for rid, q in refs],
                    "blocks": blocks, "stations": stations,
                }),
                bid, slice_coords, station_id=sid, expires_at=FAR_FUTURE,
            )
        )
    registry_dict = {
        "schema": "volumedraft.registry/v1", "version": "eq-v1", "ridge": ridge,
        "reference": [{"id": rid, "quality": q} for rid, q in refs],
        "blocks": blocks, "stations": stations,
    }
    return registry_dict, coords, materials, [b["block_id"] for b in blocks]


def query_dict(qid, cand_ids, selected, *, excluded=None, exclude_refs=None,
               version="eq-v1", as_of="2026-12-11T05:00:00Z", qualities=None,
               reference_ids=None):
    qualities = qualities or {}
    return {
        "query_id": qid, "version": version, "as_of": as_of,
        "reference_ids": list(reference_ids) if reference_ids is not None else ["r1", "r2", "r3"],
        "candidates": [{"id": cid, "quality": qualities.get(cid, 1)} for cid in cand_ids],
        "blocks": {"selected": selected, "excluded": excluded or []},
        "exclude_refs": exclude_refs or [],
    }


def canonical_items(report):
    return {
        item["candidate_id"]: (
            item["reference_score"], item["add_score"], item["add_ratio"]["num"],
            item["add_ratio"]["den"], item["add_ratio"]["text"],
            item["reduced_reference_score"], item["reduced_add_score"],
            item["reduced_add_ratio"]["num"], item["reduced_add_ratio"]["den"],
            item["reduced_add_ratio"]["text"], item["rank"],
        )
        for item in report["items"]
    }


class AcceptanceScenarioTests(unittest.TestCase):
    def test_builtin_acceptance_all_checks_pass(self):
        result = run_acceptance()
        self.assertTrue(result["ok"], msg=json.dumps(result["checks"], ensure_ascii=False, indent=2))
        required = {
            "block_deletion_ranking_flip",
            "excluded_reference_changes_ratio",
            "tampered_single_multiplier_points_to_item",
        }
        self.assertTrue(required <= set(result["checks"]))
        for name, check in result["checks"].items():
            self.assertTrue(check["passed"], msg=name)

    def test_acceptance_constants_against_old_kernel(self):
        # 直接用旧精确评分入口复核验收场景的手算常量。
        from volumedraft import Candidate
        from volumedraft.gram import gram
        from volumedraft.determinant import bareiss

        def det(rows, picked, ridge=1):
            g = gram(rows, ridge)
            return bareiss(tuple(tuple(g[i][j] for j in picked) for i in picked))

        r1 = Candidate("r1", "r", FULL_COORDS["r1"], 1)
        r2 = Candidate("r2", "r", FULL_COORDS["r2"], 1)
        cA = Candidate("cA", "c", FULL_COORDS["cA"], 1)
        cB = Candidate("cB", "c", FULL_COORDS["cB"], 1)
        cX = Candidate("cX", "c", FULL_COORDS["cX"], 1)
        self.assertEqual(det([r1, r2], (0, 1)), 170)
        self.assertEqual(Fraction(det([r1, r2, cA], (0, 1, 2)), 170), Fraction(26))
        self.assertEqual(Fraction(det([r1, r2, cB], (0, 1, 2)), 170), Fraction(33, 17))
        r10 = Candidate("r1", "r", (4, 0), 1)
        r20 = Candidate("r2", "r", (0, 3), 1)
        cA0 = Candidate("cA", "c", (0, 0), 1)
        cB0 = Candidate("cB", "c", (4, 0), 1)
        self.assertEqual(Fraction(det([r10, r20, cA0], (0, 1, 2)), 170), Fraction(1))
        self.assertEqual(Fraction(det([r10, r20, cB0], (0, 1, 2)), 170), Fraction(33, 17))
        self.assertEqual(Fraction(det([r1, cX], (0, 1)), 17), Fraction(186, 17))
        self.assertEqual(det([], ()), 1)
        self.assertEqual(det([cX], (0,)), 26)


class PartitionEquivalenceTests(unittest.TestCase):
    def test_every_partition_matches_centralized_exact_scoring(self):
        partitions = [
            [(0, 8)],
            [(0, 4), (4, 8)],
            [(0, 2), (2, 4), (4, 6), (6, 8)],
            [(i, i + 1) for i in range(8)],
            [(0, 1), (1, 4), (4, 7), (7, 8)],
        ]
        candidate_order = ["c0", "c1", "c2", "c3", "c4", "c5"]
        shuffled_order = ["c5", "c2", "c0", "c4", "c1", "c3"]
        for p_index, partition in enumerate(partitions):
            with self.subTest(partition=partition):
                registry_dict, coords, materials, block_ids = make_equivalence_fixture(
                    partition, ridge=[1, 2, 5, 1, 4][p_index], seed=101 + p_index
                )
                registry = registry_from_dict(registry_dict)
                half = max(1, len(block_ids) // 2)
                selected_subset = block_ids[:half]
                excluded_rest = block_ids[half:]
                queries = [
                    query_dict("q_all", candidate_order, block_ids),
                    query_dict("q_subset", shuffled_order, selected_subset, excluded=excluded_rest),
                    query_dict("q_excl", ["c1", "c4"], block_ids, exclude_refs=["r2"]),
                    query_dict("q_empty_refs", ["c2"], block_ids, exclude_refs=["r1", "r2", "r3"]),
                ]
                # 回包包装变化：列表 -> 归档包；并加入重送与填充。
                packaging = materials + [copy.deepcopy(m) for m in materials]
                packaging.append({
                    "schema": "volumedraft.block-material/v1", "version": "eq-v1",
                    "material_id": "mat-pad", "station_id": "sta-pad",
                    "block_id": block_ids[0], "range": list(partition[0]),
                    "width": partition[0][1] - partition[0][0],
                    "rows": ["pad-row"], "gram": [[0]], "padding": True, "kind": "padding",
                    "expires_at": FAR_FUTURE,
                })
                batch = score_batch(registry, list(reversed(queries)), packaging,
                                    as_of="2026-12-11T05:00:00Z")
                self.assertEqual(batch["summary"]["blocked_count"], 0, msg=batch["reports"])
                by_id = {r["query_id"]: r for r in batch["reports"]}
                for qraw in queries:
                    q = normalize_query(qraw, registry)
                    expected = centralized_query_values(registry, q, coords)
                    report = by_id[qraw["query_id"]]
                    self.assertEqual(report["status"], "ok")
                    exp_items = {i["candidate_id"]: i for i in expected["items"]}
                    got = canonical_items(report)
                    self.assertEqual(set(got), set(exp_items))
                    for cid, exp in exp_items.items():
                        e = (
                            exp["reference_score"], exp["add_score"],
                            exp["add_ratio"]["num"], exp["add_ratio"]["den"], exp["add_ratio"]["text"],
                            exp["reduced_reference_score"], exp["reduced_add_score"],
                            exp["reduced_add_ratio"]["num"], exp["reduced_add_ratio"]["den"],
                            exp["reduced_add_ratio"]["text"], exp["rank"],
                        )
                        self.assertEqual(got[cid], e, msg=(partition, qraw["query_id"], cid))
                    self.assertEqual(report["ranking"], expected["ranking"])

    def test_query_order_and_candidate_order_do_not_change_values(self):
        registry_dict, coords, materials, block_ids = make_equivalence_fixture(
            [(0, 3), (3, 8)], ridge=2, seed=55
        )
        registry = registry_from_dict(registry_dict)
        q_a = query_dict("qa", ["c0", "c1", "c2"], block_ids)
        q_a_reordered = query_dict("qa", ["c2", "c0", "c1"], block_ids)
        q_b = query_dict("qb", ["c1", "c0"], block_ids, exclude_refs=["r1"])
        q_b_reordered = query_dict("qb", ["c0", "c1"], block_ids, exclude_refs=["r1"])
        doc1 = score_batch(registry, [q_a, q_b], materials)
        # 颠倒查询次序，同时颠倒每条查询内的候选次序。
        doc2 = score_batch(registry, [q_b_reordered, q_a_reordered], materials)
        m1 = {r["query_id"]: canonical_items(r) for r in doc1["reports"]}
        m2 = {r["query_id"]: canonical_items(r) for r in doc2["reports"]}
        self.assertEqual(m1, m2)
        ra = next(r for r in doc1["reports"] if r["query_id"] == "qa")
        rb = next(r for r in doc2["reports"] if r["query_id"] == "qa")
        # items 排列跟随查询声明的候选次序，但身份键与数值不变。
        self.assertEqual([i["candidate_id"] for i in ra["items"]], ["c0", "c1", "c2"])
        self.assertEqual([i["candidate_id"] for i in rb["items"]], ["c2", "c0", "c1"])
        self.assertEqual(ra["ranking"], rb["ranking"])


class MaterialRuleTests(unittest.TestCase):
    def _registry(self):
        return registry_from_dict({
            "version": "rule-v1", "ridge": 1,
            "reference": [{"id": "r1", "quality": 1}],
            "blocks": [
                {"block_id": "ba", "start": 0, "end": 1, "station_id": "sa"},
                {"block_id": "bb", "start": 1, "end": 2, "station_id": "sb"},
                {"block_id": "bc", "start": 2, "end": 3, "station_id": "sc"},
            ],
            "stations": [
                {"station_id": "sa", "blocks": ["ba"]},
                {"station_id": "sb", "blocks": ["bb"]},
                {"station_id": "sc", "blocks": ["bc"]},
            ],
        })

    def _mat(self, registry, block, coords, station, **kw):
        return build_block_material(registry, block, coords, station_id=station, **kw)

    def test_duplicate_resend_counted_once(self):
        reg = self._registry()
        m = self._mat(reg, "ba", {"r1": [4], "x": [2]}, "sa", expires_at=FAR_FUTURE)
        store = MaterialStore(reg, as_of=ACCEPTANCE_AS_OF)
        e1 = store.add(m)
        e2 = store.add(copy.deepcopy(m))
        self.assertEqual(e1["outcome"], "accepted")
        self.assertEqual(e2["outcome"], "duplicate")
        self.assertEqual(store.stats()["duplicates"], 1)
        self.assertEqual(store.stats()["blocks_with_material"], 1)
        good = score_query(
            reg,
            query_dict("q", ["x"], ["ba"], version="rule-v1", reference_ids=["r1"]),
            [m, copy.deepcopy(m)],
        )
        self.assertEqual(good["status"], "ok")
        # r1=(4) 正则对角 17；x=(2) 对角 5、交叉 8；倍率 (5*17-64)/17 = 21/17。
        self.assertEqual(good["items"][0]["add_ratio"]["text"], "21/17")

    def test_conflict_blocks_only_affected_query(self):
        reg = self._registry()
        m1 = self._mat(reg, "bb", {"r1": [1], "x": [1]}, "sb", expires_at=FAR_FUTURE)
        m2 = self._mat(reg, "bb", {"r1": [1], "x": [9]}, "sb", expires_at=FAR_FUTURE)
        ma = self._mat(reg, "ba", {"r1": [4], "x": [2]}, "sa", expires_at=FAR_FUTURE)
        queries = [
            query_dict("good", ["x"], ["ba"], version="rule-v1", reference_ids=["r1"]),
            query_dict("conflict", ["x"], ["bb"], version="rule-v1", reference_ids=["r1"]),
            query_dict("missing", ["x"], ["bc"], version="rule-v1", reference_ids=["r1"]),
            query_dict("excluded", ["x"], ["ba"], excluded=["bc"], version="rule-v1",
                       reference_ids=["r1"]),
        ]
        batch = score_batch(reg, queries, [ma, m1, m2], as_of=ACCEPTANCE_AS_OF)
        by_id = {r["query_id"]: r for r in batch["reports"]}
        self.assertEqual(by_id["good"]["status"], "ok")
        self.assertEqual(by_id["excluded"]["status"], "ok")
        self.assertEqual(by_id["excluded"]["block_status"]["bc"], "excluded")
        self.assertEqual(by_id["conflict"]["status"], "blocked")
        self.assertIn("block_conflict", [e["code"] for e in by_id["conflict"]["errors"]])
        self.assertEqual(by_id["missing"]["status"], "blocked")
        self.assertIn("block_missing", [e["code"] for e in by_id["missing"]["errors"]])
        self.assertEqual(batch["summary"]["ok_count"], 2)
        self.assertEqual(batch["summary"]["blocked_count"], 2)

    def test_expired_material_excluded_and_distinct(self):
        reg = self._registry()
        expired = self._mat(reg, "bc", {"r1": [3], "x": [1]}, "sc",
                            issued_at="2026-01-01T00:00:00Z",
                            expires_at="2026-06-01T00:00:00Z")
        store = MaterialStore(reg, as_of=ACCEPTANCE_AS_OF)
        event = store.add(expired)
        self.assertEqual(event["outcome"], "expired")
        material, code = store.usable_material("bc")
        self.assertIsNone(material)
        self.assertEqual(code, "block_expired")
        report = score_query(reg, query_dict("qe", ["x"], ["bc"], version="rule-v1",
                                              reference_ids=["r1"]),
                             [expired], as_of=ACCEPTANCE_AS_OF)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["errors"][0]["code"], "block_expired")
        # 同一资料在更早的评分时刻仍有效（有效期由 as_of 锚定，而非墙上时钟）。
        early = score_query(reg, query_dict("qe2", ["x"], ["bc"], version="rule-v1",
                                            reference_ids=["r1"]),
                            [expired], as_of="2026-01-02T00:00:00Z")
        self.assertEqual(early["status"], "ok")

    def test_padding_envelope_and_padding_rows_ignored(self):
        reg = self._registry()
        real = self._mat(reg, "ba", {"r1": [4], "x": [2]}, "sa", expires_at=FAR_FUTURE)
        padding_whole = {
            "schema": "volumedraft.block-material/v1", "version": "rule-v1",
            "material_id": "pad1", "station_id": "sa", "block_id": "ba",
            "range": [0, 1], "width": 1, "rows": ["z"], "gram": [[0]],
            "padding": True, "kind": "padding", "expires_at": FAR_FUTURE,
        }
        batch = score_batch(
            reg,
            [query_dict("q", ["x"], ["ba"], version="rule-v1", reference_ids=["r1"])],
            [real, padding_whole],
        )
        self.assertEqual(batch["reports"][0]["status"], "ok")
        self.assertGreaterEqual(batch["material_ingestion"]["events"].get("padding_ignored", 0), 1)
        # 行级填充标记：把填充行混入矩阵应被剥离，剩余真实资料照常计分且与干净资料一致。
        mixed = copy.deepcopy(real)
        mixed["rows"] = ["r1", "x", "filler"]
        mixed["gram"] = [[16, 8, 0], [8, 4, 0], [0, 0, 0]]
        mixed["padding_rows"] = ["filler"]
        mixed.pop("content_sha256", None)
        store = MaterialStore(reg, as_of=ACCEPTANCE_AS_OF)
        ev = store.add(mixed)
        self.assertEqual(ev["outcome"], "accepted")
        self.assertEqual(ev["padding_rows_removed"], 1)
        material, code = store.usable_material("ba")
        self.assertIsNone(code)
        self.assertEqual(material["rows"], ["r1", "x"])
        clean = score_query(reg, query_dict("q2", ["x"], ["ba"], version="rule-v1",
                                             reference_ids=["r1"]), [real])
        mixed_report = score_query(reg, query_dict("q3", ["x"], ["ba"], version="rule-v1",
                                                    reference_ids=["r1"]), [mixed])
        self.assertEqual(mixed_report["status"], "ok")
        self.assertEqual(canonical_items(clean), canonical_items(mixed_report))

    def test_other_version_material_not_used(self):
        reg = self._registry()
        wrong = self._mat(reg, "ba", {"r1": [4]}, "sa", expires_at=FAR_FUTURE)
        wrong["version"] = "other-version"
        store = MaterialStore(reg, as_of=ACCEPTANCE_AS_OF)
        ev = store.add(wrong)
        self.assertEqual(ev["outcome"], "version_mismatch")
        _, code = store.usable_material("ba")
        self.assertEqual(code, "block_missing")

    def test_hash_tampered_material_rejected(self):
        reg = self._registry()
        m = self._mat(reg, "ba", {"r1": [4], "x": [2]}, "sa", expires_at=FAR_FUTURE)
        m["gram"][0][0] = 999  # 篡改内容但保留旧哈希
        store = MaterialStore(reg, as_of=ACCEPTANCE_AS_OF)
        ev = store.add(m)
        self.assertEqual(ev["code"], "block_hash_invalid")
        _, code = store.usable_material("ba")
        self.assertEqual(code, "block_hash_invalid")

    def test_excluded_block_without_material_is_not_error(self):
        reg = self._registry()
        ma = self._mat(reg, "ba", {"r1": [4], "x": [2]}, "sa", expires_at=FAR_FUTURE)
        report = score_query(
            reg,
            query_dict("q", ["x"], ["ba"], excluded=["bb", "bc"], version="rule-v1",
                       reference_ids=["r1"]),
            [ma],
        )
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["block_status"]["bb"], "excluded")
        self.assertEqual(report["block_status"]["bc"], "excluded")

    def test_malformed_query_isolated_without_aborting_batch(self):
        reg = self._registry()
        ma = self._mat(reg, "ba", {"r1": [4], "x": [2]}, "sa", expires_at=FAR_FUTURE)
        good = query_dict("good", ["x"], ["ba"], version="rule-v1", reference_ids=["r1"])
        bad_version = query_dict("badver", ["x"], ["ba"], version="wrong", reference_ids=["r1"])
        bad_block = query_dict("badblock", ["x"], ["nope"], version="rule-v1", reference_ids=["r1"])
        batch = score_batch(reg, [good, bad_version, bad_block, good], [ma])
        self.assertEqual([r["query_id"] for r in batch["reports"]],
                         ["good", "badver", "badblock", "good"])
        statuses = [r["status"] for r in batch["reports"]]
        self.assertEqual(statuses, ["ok", "blocked", "blocked", "ok"])
        codes = [r["errors"][0]["code"] for r in batch["reports"][1:3]]
        self.assertIn("version_mismatch", codes)
        self.assertIn("unknown_block", codes)


class EmptyReferenceConventionTests(unittest.TestCase):
    def test_exclude_all_reference_rows_uses_empty_det_one(self):
        reg = registry_from_dict({
            "version": "empty-v1", "ridge": 1,
            "reference": [{"id": "r1", "quality": 1}, {"id": "r2", "quality": 2}],
            "blocks": [{"block_id": "b0", "start": 0, "end": 2, "station_id": "s0"}],
            "stations": [{"station_id": "s0", "blocks": ["b0"]}],
        })
        mat = build_block_material(
            reg, "b0",
            {"r1": [4, 0], "r2": [0, 3], "c1": [0, 3]},
            station_id="s0", expires_at=FAR_FUTURE,
        )
        q = query_dict("q", ["c1"], ["b0"], exclude_refs=["r1", "r2"], version="empty-v1",
                       reference_ids=["r1", "r2"])
        report = score_query(reg, q, [mat])
        self.assertEqual(report["status"], "ok")
        item = report["items"][0]
        self.assertEqual(item["reduced_reference_score"], 1)  # 空批口径
        # c1=(0,3) quality1 -> 单行正则分 9+1=10
        self.assertEqual(item["reduced_add_score"], 10)
        self.assertEqual(item["reduced_add_ratio"]["text"], "10/1")
        # 主口径仍对完整参考批：r1 对角 17，r2 quality2 -> (2*3)^2+1=37；
        # r1/r2 正交，原分 17*37=629；c1 与 r2 同向：
        # A=diag(17,37)，v 到 r2 = q_r2*q_c* (0*0+3*3)=2*9=18，a=10
        # gain = 10 - 18^2/37 = (370-324)/37 = 46/37
        self.assertEqual(item["reference_score"], 629)
        self.assertEqual(item["add_ratio"]["text"], "46/37")


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = registry_from_dict(ACC_REGISTRY_DICT)
        cls.materials = acc_build_materials(cls.registry)
        cls.archive = seal_archive(cls.materials, cls.registry.version)
        cls.batch = score_batch(cls.registry, ACC_QUERIES, cls.archive, as_of=ACCEPTANCE_AS_OF)
        cls.queries = ACC_QUERIES

    def test_legal_batch_reviews_offline(self):
        review = review_batch(self.batch, self.queries, self.registry, self.archive,
                              as_of=ACCEPTANCE_AS_OF)
        self.assertTrue(review["verified"], msg=json.dumps(review, ensure_ascii=False, indent=2))
        self.assertTrue(review["archive_seal"]["ok"])

    def _tamper_report(self, query_id, candidate_id, mutate):
        report = copy.deepcopy(next(r for r in self.batch["reports"] if r["query_id"] == query_id))
        item = next(i for i in report["items"] if i["candidate_id"] == candidate_id)
        mutate(item, report)
        return report

    def test_tamper_each_field_is_pointed_at(self):
        cases = [
            ("q_flip_full", "cA", lambda it, r: it.update(add_ratio={"num": 7, "den": 1, "text": "7/1"}),
             "add_ratio_mismatch", "cA", "add_ratio"),
            ("q_flip_full", "cA", lambda it, r: it.update(reference_score=12345),
             "reference_denominator_mismatch", "cA", "reference_score"),
            ("q_flip_full", "cA", lambda it, r: it.update(add_score=1),
             "add_score_mismatch", "cA", "add_score"),
            ("q_excl_red", "cX", lambda it, r: it.update(reduced_reference_score=999),
             "reduced_denominator_mismatch", "cX", "reduced_reference_score"),
            ("q_excl_red", "cX", lambda it, r: it.update(reduced_add_score=1),
             "reduced_add_score_mismatch", "cX", "reduced_add_score"),
            ("q_excl_red", "cX", lambda it, r: it.update(reduced_add_ratio={"num": 1, "den": 1, "text": "1/1"}),
             "reduced_add_ratio_mismatch", "cX", "reduced_add_ratio"),
            ("q_excl_red", "cX", lambda it, r: it.update(excluded_refs=["r1"]),
             "item_exclude_refs_mismatch", "cX", "excluded_refs"),
        ]
        for qid, cid, mutate, code, want_cid, field in cases:
            with self.subTest(code=code):
                tampered = self._tamper_report(qid, cid, mutate)
                qraw = next(q for q in self.queries if q["query_id"] == qid)
                result = review_report(tampered, qraw, self.registry, self.archive,
                                       as_of=ACCEPTANCE_AS_OF)
                self.assertFalse(result["verified"])
                hit = [f for f in result["findings"] if f["code"] == code
                       and f.get("candidate_id") == want_cid and f.get("field") == field]
                self.assertTrue(hit, msg=f"missing {code} {field}: {result['findings']}")

    def test_batch_review_isolates_bad_report(self):
        tampered = self._tamper_report(
            "q_flip_full", "cA",
            lambda it, r: it.update(add_ratio={"num": 1, "den": 1, "text": "1/1"}),
        )
        good = copy.deepcopy(next(r for r in self.batch["reports"] if r["query_id"] == "q_flip_drop"))
        review = review_batch({"reports": [tampered, good]}, self.queries, self.registry,
                              self.archive, as_of=ACCEPTANCE_AS_OF)
        by_id = {r["query_id"]: r for r in review["results"]}
        self.assertFalse(by_id["q_flip_full"]["verified"])
        self.assertTrue(by_id["q_flip_drop"]["verified"])
        self.assertFalse(review["verified"])

    def test_cross_query_blockset_swap_detected(self):
        swapped = copy.deepcopy(next(r for r in self.batch["reports"] if r["query_id"] == "q_flip_drop"))
        swapped["query_id"] = "q_flip_full"
        qfull = next(q for q in self.queries if q["query_id"] == "q_flip_full")
        result = review_report(swapped, qfull, self.registry, self.archive, as_of=ACCEPTANCE_AS_OF)
        codes = {f["code"] for f in result["findings"]}
        self.assertIn("block_set_substituted", codes)
        self.assertIn("add_ratio_mismatch", codes)
        self.assertFalse(result["verified"])

    def test_cross_query_exclusion_and_denominator_swap_detected(self):
        swapped = copy.deepcopy(next(r for r in self.batch["reports"] if r["query_id"] == "q_excl_red"))
        swapped["query_id"] = "q_excl_base"
        qbase = next(q for q in self.queries if q["query_id"] == "q_excl_base")
        result = review_report(swapped, qbase, self.registry, self.archive, as_of=ACCEPTANCE_AS_OF)
        codes = {f["code"] for f in result["findings"]}
        self.assertIn("exclude_refs_substituted", codes)
        self.assertIn("reduced_denominator_mismatch", codes)
        self.assertIn("reduced_add_ratio_mismatch", codes)

    def test_archive_material_tamper_detected_offline(self):
        archive = copy.deepcopy(self.archive)
        archive["materials"][0]["gram"][0][0] += 1
        review = review_batch(self.batch, self.queries, self.registry, archive,
                             as_of=ACCEPTANCE_AS_OF)
        self.assertFalse(review["verified"])
        self.assertFalse(review["archive_seal"]["ok"])

    def test_review_without_archive_or_services_still_recomputes(self):
        # 复核端只拿到报告、原始查询、登记和资料信封列表（无任何运行中的服务）。
        envelopes = self.archive["materials"]
        result = review_report(
            self.batch["reports"][0],
            self.queries[0], self.registry,
            [copy.deepcopy(m) for m in envelopes],
            as_of=ACCEPTANCE_AS_OF,
        )
        self.assertTrue(result["verified"], msg=result["findings"])


class RegistryValidationTests(unittest.TestCase):
    def _base(self, **over):
        doc = {
            "version": "v", "ridge": 1,
            "reference": [{"id": "r1", "quality": 1}],
            "blocks": [{"block_id": "b0", "start": 0, "end": 2}],
        }
        doc.update(over)
        return doc

    def test_reference_batch_bounds_1_to_4(self):
        with self.assertRaises(Exception):
            registry_from_dict(self._base(reference=[]))
        with self.assertRaises(Exception):
            registry_from_dict(self._base(reference=[
                {"id": f"r{i}", "quality": 1} for i in range(5)]))
        reg = registry_from_dict(self._base(reference=[
            {"id": f"r{i}", "quality": 1} for i in range(4)]))
        self.assertEqual(len(reg.reference), 4)

    def test_overlapping_blocks_rejected(self):
        with self.assertRaises(Exception):
            registry_from_dict(self._base(blocks=[
                {"block_id": "b0", "start": 0, "end": 3},
                {"block_id": "b1", "start": 2, "end": 5},
            ]))

    def test_ridge_and_quality_bounds(self):
        with self.assertRaises(Exception):
            registry_from_dict(self._base(ridge=0))
        with self.assertRaises(Exception):
            registry_from_dict(self._base(ridge=1001))
        with self.assertRaises(Exception):
            registry_from_dict(self._base(reference=[{"id": "r1", "quality": 0}]))

    def test_unknown_block_in_query_rejected(self):
        reg = registry_from_dict(self._base())
        with self.assertRaises(Exception):
            normalize_query(
                query_dict("q", ["c"], ["nope"], version="v", reference_ids=["r1"]), reg
            )

    def test_canonical_hash_key_order_independent(self):
        self.assertEqual(canonical_hash({"a": 1, "b": [1, 2]}),
                         canonical_hash({"b": [1, 2], "a": 1}))


class ArchiveFormatTests(unittest.TestCase):
    def test_directory_archive_roundtrip_and_review(self):
        import tempfile as _tf
        from volumedraft.delivery.seal import write_archive_dir, load_archive, verify_archive_seal

        registry = registry_from_dict(ACC_REGISTRY_DICT)
        materials = acc_build_materials(registry)
        archive = seal_archive(materials, registry.version)
        with _tf.TemporaryDirectory() as tmp:
            root = write_archive_dir(archive, Path(tmp) / "archive-dir")
            loaded = load_archive(root)
            self.assertEqual(len(loaded["materials"]), 2)
            self.assertEqual(verify_archive_seal(loaded), [])
            batch = score_batch(registry, ACC_QUERIES[:2], loaded, as_of=ACCEPTANCE_AS_OF)
            review = review_batch(batch, ACC_QUERIES[:2], registry, loaded, as_of=ACCEPTANCE_AS_OF)
            self.assertTrue(review["verified"], msg=json.dumps(review["findings"] if False else review,
                                                               ensure_ascii=False)[:1000])

    def test_hmac_seal_verification(self):
        from volumedraft.delivery.seal import verify_archive_seal
        registry = registry_from_dict(ACC_REGISTRY_DICT)
        materials = acc_build_materials(registry)
        archive = seal_archive(materials, registry.version, hmac_key="review-secret")
        self.assertEqual(verify_archive_seal(archive, hmac_key="review-secret"), [])
        problems = verify_archive_seal(archive, hmac_key="wrong-key")
        self.assertTrue(any(p["code"] == "archive_hmac_mismatch" for p in problems))


class ScenarioRunnerTests(unittest.TestCase):
    def test_run_scenario_stations_pipeline(self):
        scenario = {
            "batch_id": "scn", "as_of": ACCEPTANCE_AS_OF,
            "registry": ACC_REGISTRY_DICT,
            "stations": {
                "st-a": {"b0": {rid: list(vec[0:2]) for rid, vec in FULL_COORDS.items()}},
                "st-b": {"b1": {rid: list(vec[2:4]) for rid, vec in FULL_COORDS.items()}},
            },
            "queries": [ACC_QUERIES[0]],
        }
        result = run_scenario(scenario)
        self.assertIn("archive", result)
        self.assertIn("reports", result)
        self.assertTrue(result["review"]["verified"], msg=json.dumps(result["review"], indent=2))
        report = result["reports"]["reports"][0]
        self.assertEqual(report["ranking"], ["cA", "cB"])


class CliEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")

    def tearDown(self):
        self.tmp.cleanup()

    def _run_cli(self, *args, expect=0, module="volumedraft.delivery"):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", module, *args],
            cwd=str(ROOT), env=self.env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(
            proc.returncode, expect,
            msg=f"{' '.join(args)}\nSTDOUT:{proc.stdout[-2000:]}\nSTDERR:{proc.stderr[-3000:]}",
        )
        return proc

    def test_full_file_flow_and_tamper_review_exit_code(self):
        registry = ACC_REGISTRY_DICT
        (self.dir / "registry.json").write_text(json.dumps(registry))
        queries = {"queries": [ACC_QUERIES[0], ACC_QUERIES[1]]}
        (self.dir / "queries.json").write_text(json.dumps(queries))
        for block, station, slc in [("b0", "st-a", slice(0, 2)), ("b1", "st-b", slice(2, 4))]:
            coords = {rid: list(vec[slc]) for rid, vec in FULL_COORDS.items()}
            (self.dir / f"coords-{block}.json").write_text(json.dumps(coords))
            self._run_cli(
                "station", "--registry", str(self.dir / "registry.json"),
                "--block", block, "--station", station,
                "--coordinates", str(self.dir / f"coords-{block}.json"),
                "--expires-at", FAR_FUTURE, "--out", str(self.dir / f"mat-{block}.json"),
            )
        self._run_cli(
            "seal", "--registry", str(self.dir / "registry.json"),
            "--material", str(self.dir / "mat-b0.json"),
            "--material", str(self.dir / "mat-b1.json"),
            "--out", str(self.dir / "archive.json"),
        )
        score_proc = self._run_cli(
            "score", "--registry", str(self.dir / "registry.json"),
            "--queries", str(self.dir / "queries.json"),
            "--archive", str(self.dir / "archive.json"),
            "--as-of", ACCEPTANCE_AS_OF, "--out", str(self.dir / "reports.json"),
        )
        self.assertIn('"status": "ok"', score_proc.stdout)
        review_proc = self._run_cli(
            "review", "--registry", str(self.dir / "registry.json"),
            "--queries", str(self.dir / "queries.json"),
            "--archive", str(self.dir / "archive.json"),
            "--reports", str(self.dir / "reports.json"),
            "--as-of", ACCEPTANCE_AS_OF, "--out", str(self.dir / "review.json"),
        )
        review = json.loads(review_proc.stdout)
        self.assertTrue(review["verified"])

        # 篡改一项倍率 -> review 退出码 2 且指出 cA/add_ratio。
        reports = json.loads((self.dir / "reports.json").read_text())
        target = reports["reports"][0]
        item = next(i for i in target["items"] if i["candidate_id"] == "cA")
        item["add_ratio"] = {"num": 3, "den": 1, "text": "3/1"}
        tampered_path = self.dir / "reports-tampered.json"
        tampered_path.write_text(json.dumps(reports))
        bad = self._run_cli(
            "review", "--registry", str(self.dir / "registry.json"),
            "--queries", str(self.dir / "queries.json"),
            "--archive", str(self.dir / "archive.json"),
            "--as-of", ACCEPTANCE_AS_OF, "--reports", str(tampered_path),
            expect=2,
        )
        verdict = json.loads(bad.stdout)
        self.assertFalse(verdict["verified"])
        q1 = next(r for r in verdict["results"] if r["query_id"] == "q_flip_full")
        self.assertTrue(any(
            f["code"] == "add_ratio_mismatch" and f.get("candidate_id") == "cA"
            and f.get("field") == "add_ratio" for f in q1["findings"]))
        q2 = next(r for r in verdict["results"] if r["query_id"] == "q_flip_drop")
        self.assertTrue(q2["verified"])

    def test_acceptance_cli_entry(self):
        proc = self._run_cli("delivery", "acceptance", module="volumedraft")
        result = json.loads(proc.stdout)
        self.assertTrue(result["ok"], msg=proc.stderr)

    def test_run_scenario_cli_writes_three_artifacts(self):
        scenario = {
            "batch_id": "cli-scn", "as_of": ACCEPTANCE_AS_OF,
            "registry": ACC_REGISTRY_DICT,
            "stations": {
                "st-a": {"b0": {rid: list(vec[0:2]) for rid, vec in FULL_COORDS.items()}},
                "st-b": {"b1": {rid: list(vec[2:4]) for rid, vec in FULL_COORDS.items()}},
            },
            "queries": [ACC_QUERIES[0], ACC_QUERIES[1]],
        }
        scenario_path = self.dir / "scenario.json"
        scenario_path.write_text(json.dumps(scenario, ensure_ascii=False))
        outdir = self.dir / "out"
        proc = self._run_cli("run", "--scenario", str(scenario_path), "--outdir", str(outdir))
        summary = json.loads(proc.stdout)
        self.assertTrue(summary["ok"])
        for name in ("archive.json", "reports.json", "review.json"):
            self.assertTrue((outdir / name).exists(), msg=name)
        review_doc = json.loads((outdir / "review.json").read_text())
        self.assertTrue(review_doc["verified"])

    def test_legacy_workflow_cli_unchanged(self):
        proc = self._run_cli("greedy", module="volumedraft")
        self.assertIn('"value": 170', proc.stdout)
        proc2 = self._run_cli("empty", module="volumedraft")
        self.assertIn('"value": 1', proc2.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
