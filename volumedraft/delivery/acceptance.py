"""内置验收场景：用可手算的正交/共线数据覆盖题目明确要求的三条验收，
并附加跨查询替用与划片/回包/次序等价性检查。

运行：``python3 -B -m volumedraft delivery acceptance``
退出码 0 表示全部检查通过；输出为 JSON。
"""

from __future__ import annotations

import copy
from typing import Any

from .materials import build_block_material
from .registry import registry_from_dict
from .report import score_batch
from .review import review_batch, review_report
from .seal import seal_archive

ACCEPTANCE_AS_OF = "2026-12-11T05:00:00Z"
FAR_FUTURE = "2099-01-01T00:00:00Z"

# 4 个坐标维度；b0=[0,2) 由 st-a 持有，b1=[2,4) 由 st-b 持有。
# r1=(4,0,0,0), r2=(0,3,0,0) 在 b0 内正交，原分 17*10=170。
# cA 的信号只在被删的 b1：全块倍率 26；只选 b0 时投影为零行，倍率 1。
# cB 与 r1 同向（b0）：两种划片下倍率恒为 33/17。
# cX=(4,3,0,0) 横跨 r1/r2：对完整参考批倍率 483/170；排除 r2 后 186/17；
# 排除全部参考行（空批口径）后倍率即单行正则分 26。
FULL_COORDS: dict[str, tuple[int, ...]] = {
    "r1": (4, 0, 0, 0),
    "r2": (0, 3, 0, 0),
    "cA": (0, 0, 5, 0),
    "cB": (4, 0, 0, 0),
    "cX": (4, 3, 0, 0),
}

REGISTRY_DICT: dict[str, Any] = {
    "schema": "volumedraft.registry/v1",
    "version": "acc-v1",
    "ridge": 1,
    "reference": [{"id": "r1", "quality": 1}, {"id": "r2", "quality": 1}],
    "blocks": [
        {"block_id": "b0", "start": 0, "end": 2, "station_id": "st-a"},
        {"block_id": "b1", "start": 2, "end": 4, "station_id": "st-b"},
    ],
    "stations": [
        {"station_id": "st-a", "blocks": ["b0"]},
        {"station_id": "st-b", "blocks": ["b1"]},
    ],
}

STATIONS_DICT: dict[str, Any] = {
    "st-a": {"b0": {rid: list(vec[0:2]) for rid, vec in FULL_COORDS.items()}},
    "st-b": {"b1": {rid: list(vec[2:4]) for rid, vec in FULL_COORDS.items()}},
}


def _query(query_id: str, candidates: list[str], *, selected: list[str],
           excluded_blocks: list[str] | None = None, exclude_refs: list[str] | None = None) -> dict[str, Any]:
    return {
        "query_id": query_id,
        "version": "acc-v1",
        "as_of": ACCEPTANCE_AS_OF,
        "batch_id": "acc-batch",
        "reference_ids": ["r1", "r2"],
        "candidates": [{"id": cid, "quality": 1} for cid in candidates],
        "blocks": {"selected": selected, "excluded": excluded_blocks or []},
        "exclude_refs": exclude_refs or [],
    }


QUERIES: list[dict[str, Any]] = [
    _query("q_flip_full", ["cA", "cB"], selected=["b0", "b1"]),
    _query("q_flip_drop", ["cA", "cB"], selected=["b0"], excluded_blocks=["b1"]),
    _query("q_excl_base", ["cX"], selected=["b0", "b1"]),
    _query("q_excl_red", ["cX"], selected=["b0", "b1"], exclude_refs=["r2"]),
    _query("q_excl_all", ["cX"], selected=["b0", "b1"], exclude_refs=["r1", "r2"]),
]


def _build_materials(registry, stations: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    materials: list[dict[str, Any]] = []
    source = stations or STATIONS_DICT
    for station_id, blocks in source.items():
        for block_id, rows_coords in blocks.items():
            materials.append(
                build_block_material(
                    registry, block_id, rows_coords,
                    station_id=station_id, expires_at=FAR_FUTURE,
                )
            )
    return materials


class CheckCollector:
    def __init__(self) -> None:
        self.checks: dict[str, Any] = {}
        self.failures: list[str] = []

    def check(self, name: str, passed: bool, details: dict[str, Any] | None = None) -> bool:
        self.checks[name] = {"passed": bool(passed), **(details or {})}
        if not passed:
            self.failures.append(name)
        return bool(passed)


def run_acceptance() -> dict[str, Any]:
    collector = CheckCollector()
    registry = registry_from_dict(REGISTRY_DICT)
    materials = _build_materials(registry)
    archive = seal_archive(materials, registry.version)
    batch = score_batch(registry, QUERIES, archive, as_of=ACCEPTANCE_AS_OF, batch_id="acc-batch")
    review = review_batch(batch, QUERIES, registry, archive, as_of=ACCEPTANCE_AS_OF)

    reports = {report["query_id"]: report for report in batch["reports"]}

    def item(qid: str, cid: str) -> dict[str, Any]:
        return next(item for item in reports[qid]["items"] if item["candidate_id"] == cid)

    # ------------------------------------------------------------------
    # 0) 精确数值与旧集中评分手算常量一致
    # ------------------------------------------------------------------
    q1_ca, q1_cb = item("q_flip_full", "cA"), item("q_flip_full", "cB")
    q2_ca, q2_cb = item("q_flip_drop", "cA"), item("q_flip_drop", "cB")
    q3_cx = item("q_excl_base", "cX")
    q4_cx = item("q_excl_red", "cX")
    q5_cx = item("q_excl_all", "cX")

    exact_expectations = {
        "q_flip_full.cA": (q1_ca["reference_score"], q1_ca["add_score"], q1_ca["add_ratio"]["text"]),
        "q_flip_full.cB": (q1_cb["reference_score"], q1_cb["add_score"], q1_cb["add_ratio"]["text"]),
        "q_flip_drop.cA": (q2_ca["reference_score"], q2_ca["add_score"], q2_ca["add_ratio"]["text"]),
        "q_flip_drop.cB": (q2_cb["reference_score"], q2_cb["add_score"], q2_cb["add_ratio"]["text"]),
        "q_excl_base.cX": (q3_cx["reference_score"], q3_cx["add_score"], q3_cx["add_ratio"]["text"]),
        "q_excl_red.cX.reduced": (q4_cx["reduced_reference_score"], q4_cx["reduced_add_score"],
                                   q4_cx["reduced_add_ratio"]["text"]),
        "q_excl_all.cX.reduced": (q5_cx["reduced_reference_score"], q5_cx["reduced_add_score"],
                                  q5_cx["reduced_add_ratio"]["text"]),
    }
    expected_constants = {
        "q_flip_full.cA": (170, 4420, "26/1"),
        "q_flip_full.cB": (170, 330, "33/17"),
        "q_flip_drop.cA": (170, 170, "1/1"),
        "q_flip_drop.cB": (170, 330, "33/17"),
        "q_excl_base.cX": (170, 483, "483/170"),
        "q_excl_red.cX.reduced": (17, 186, "186/17"),
        "q_excl_all.cX.reduced": (1, 26, "26/1"),
    }
    collector.check(
        "exact_constants_match_old_scoring",
        exact_expectations == expected_constants,
        {"observed": {k: list(v) for k, v in exact_expectations.items()}, "expected": expected_constants},
    )

    collector.check(
        "block_status_distinguishes_excluded_and_missing",
        reports["q_flip_drop"]["block_status"]["b1"] == "excluded"
        and reports["q_flip_drop"]["block_status"]["b0"] == "used"
        and reports["q_flip_full"]["block_status"]["b1"] == "used",
        {"q_flip_drop.block_status": reports["q_flip_drop"]["block_status"]},
    )

    # ------------------------------------------------------------------
    # 1) 验收一：删去一个坐标块后两名候选排名翻转
    # ------------------------------------------------------------------
    full_rank = reports["q_flip_full"]["ranking"]
    drop_rank = reports["q_flip_drop"]["ranking"]
    flip = full_rank.index("cA") < full_rank.index("cB") and drop_rank.index("cB") < drop_rank.index("cA")
    collector.check(
        "block_deletion_ranking_flip",
        flip and full_rank == ["cA", "cB"] and drop_rank == ["cB", "cA"],
        {
            "full_blocks_ranking": full_rank,
            "dropped_b1_ranking": drop_rank,
            "full_ratios": {"cA": q1_ca["add_ratio"]["text"], "cB": q1_cb["add_ratio"]["text"]},
            "b0_only_ratios": {"cA": q2_ca["add_ratio"]["text"], "cB": q2_cb["add_ratio"]["text"]},
            "flipped_pair": ["cA", "cB"],
        },
    )

    # ------------------------------------------------------------------
    # 2) 验收二：排除参考行后倍率改变（含空参考批口径）
    # ------------------------------------------------------------------
    exclusion_changed = q3_cx["reduced_add_ratio"]["text"] == "483/170" and q4_cx["reduced_add_ratio"]["text"] == "186/17"
    empty_convention = q5_cx["reduced_reference_score"] == 1 and q5_cx["reduced_add_ratio"]["text"] == "26/1"
    collector.check(
        "excluded_reference_changes_ratio",
        exclusion_changed and empty_convention and q4_cx["add_ratio"]["text"] == "483/170",
        {
            "with_full_reference": q3_cx["add_ratio"]["text"],
            "after_excluding_r2": q4_cx["reduced_add_ratio"]["text"],
            "after_excluding_all_refs_empty_batch": q5_cx["reduced_add_ratio"]["text"],
            "empty_reference_score": q5_cx["reduced_reference_score"],
        },
    )

    # 合法报告整批复核通过。
    collector.check("legal_batch_offline_review_passes", review["verified"],
                    {"summary": review["summary"], "archive_seal_ok": review["archive_seal"]["ok"]})

    # ------------------------------------------------------------------
    # 3) 验收三：只替换合法报告中一项倍率，离线复核指出错项；同批其余可复核
    # ------------------------------------------------------------------
    tampered = copy.deepcopy(reports["q_flip_full"])
    tampered_item = next(i for i in tampered["items"] if i["candidate_id"] == "cA")
    tampered_item["add_ratio"] = {"num": 999, "den": 1, "text": "999/1"}
    tampered_batch = {"schema": "volumedraft.delivery-batch/v1", "reports": [tampered, reports["q_flip_drop"]]}
    tampered_review = review_batch(tampered_batch, QUERIES, registry, archive, as_of=ACCEPTANCE_AS_OF)
    tampered_result = next(r for r in tampered_review["results"] if r["query_id"] == "q_flip_full")
    clean_result = next(r for r in tampered_review["results"] if r["query_id"] == "q_flip_drop")
    ratio_findings = [
        f for f in tampered_result["findings"]
        if f.get("candidate_id") == "cA" and f.get("field") == "add_ratio"
        and f.get("code") == "add_ratio_mismatch"
    ]
    collector.check(
        "tampered_single_multiplier_points_to_item",
        not tampered_result["verified"] and bool(ratio_findings) and clean_result["verified"],
        {
            "tampered_query_verified": tampered_result["verified"],
            "flagged_fields": [
                {"code": f["code"], "candidate_id": f["candidate_id"], "field": f["field"],
                 "expected": f["expected"], "actual": f["actual"]}
                for f in tampered_result["findings"]
            ],
            "other_report_q_flip_drop_verified": clean_result["verified"],
        },
    )

    # ------------------------------------------------------------------
    # 4) 跨查询替用：块集合/结果、排除名单/分母分别被指出
    # ------------------------------------------------------------------
    swap_block = copy.deepcopy(reports["q_flip_drop"])
    swap_block["query_id"] = "q_flip_full"
    swap_block_review = review_report(swap_block, QUERIES[0], registry, archive, as_of=ACCEPTANCE_AS_OF)
    swap_codes = {f["code"] for f in swap_block_review["findings"]}
    collector.check(
        "cross_query_blockset_and_result_substitution_flagged",
        not swap_block_review["verified"]
        and "block_set_substituted" in swap_codes
        and "add_ratio_mismatch" in swap_codes,
        {"codes": sorted(swap_codes),
         "findings": [_brief(f) for f in swap_block_review["findings"]]},
    )

    swap_excl = copy.deepcopy(reports["q_excl_red"])
    swap_excl["query_id"] = "q_excl_base"
    swap_excl_review = review_report(swap_excl, QUERIES[2], registry, archive, as_of=ACCEPTANCE_AS_OF)
    swap_excl_codes = {f["code"] for f in swap_excl_review["findings"]}
    collector.check(
        "cross_query_exclusion_and_denominator_substitution_flagged",
        not swap_excl_review["verified"]
        and "exclude_refs_substituted" in swap_excl_codes
        and "reduced_denominator_mismatch" in swap_excl_codes
        and "reduced_add_ratio_mismatch" in swap_excl_codes,
        {"codes": sorted(swap_excl_codes),
         "findings": [_brief(f) for f in swap_excl_review["findings"]]},
    )

    # ------------------------------------------------------------------
    # 5) 等价性：同一逻辑批改为单坐标划片 + 重送/填充包装 + 乱序查询，数值身份不变
    # ------------------------------------------------------------------
    singleton_registry_dict = {
        "schema": "volumedraft.registry/v1",
        "version": "acc-v1",
        "ridge": 1,
        "reference": REGISTRY_DICT["reference"],
        "blocks": [
            {"block_id": f"s{i}", "start": i, "end": i + 1, "station_id": f"st-s{i}"}
            for i in range(4)
        ],
        "stations": [{"station_id": f"st-s{i}", "blocks": [f"s{i}"]} for i in range(4)],
    }
    singleton_registry = registry_from_dict(singleton_registry_dict)
    singleton_stations = {
        f"st-s{i}": {f"s{i}": {rid: [vec[i]] for rid, vec in FULL_COORDS.items()}}
        for i in range(4)
    }
    singleton_materials = _build_materials(singleton_registry, singleton_stations)
    # 改变回包：每份资料重送一次（相同资料只计一次），并混入一份填充包。
    repackaged = list(singleton_materials) + [copy.deepcopy(m) for m in singleton_materials]
    repackaged.append({
        "schema": "volumedraft.block-material/v1", "version": "acc-v1",
        "material_id": "mat-fill", "station_id": "st-fill", "block_id": "s0",
        "range": [0, 1], "width": 1, "rows": ["pad"], "gram": [[0]],
        "padding": True, "kind": "padding", "expires_at": FAR_FUTURE,
    })
    shuffled_queries = [
        _query("q_flip_drop", ["cB", "cA"], selected=["s0", "s1"], excluded_blocks=["s2", "s3"]),
        _query("q_flip_full", ["cB", "cA"], selected=["s0", "s1", "s2", "s3"]),
    ]
    # 对齐到单坐标登记版本号（_query 默认 acc-v1，与 singleton 登记同版）。
    for q in shuffled_queries:
        q["version"] = "acc-v1"
    shuffled_batch = score_batch(singleton_registry, shuffled_queries, repackaged, as_of=ACCEPTANCE_AS_OF)
    shuffled_by_id = {r["query_id"]: r for r in shuffled_batch["reports"]}

    def canonical_items(report: dict[str, Any]) -> dict[str, tuple]:
        return {
            item["candidate_id"]: (
                item["reference_score"], item["add_score"], item["add_ratio"]["text"],
                item["reduced_reference_score"], item["reduced_add_score"],
                item["reduced_add_ratio"]["text"],
            )
            for item in report["items"]
        }

    equiv_drop = canonical_items(shuffled_by_id["q_flip_drop"]) == canonical_items(reports["q_flip_drop"])
    equiv_full = canonical_items(shuffled_by_id["q_flip_full"]) == canonical_items(reports["q_flip_full"])
    dedup_ok = shuffled_batch["material_ingestion"]["duplicates"] == 4
    padding_ignored = shuffled_batch["material_ingestion"]["events"].get("padding_ignored", 0) >= 1
    order_identity = (
        [i["candidate_id"] for i in shuffled_by_id["q_flip_full"]["items"]] == ["cB", "cA"]
        and [i["candidate_id"] for i in shuffled_by_id["q_flip_drop"]["items"]] == ["cB", "cA"]
    )
    collector.check(
        "partition_padding_repackage_order_equivalence",
        equiv_drop and equiv_full and dedup_ok and padding_ignored and order_identity,
        {
            "singleton_q_flip_full_ranking": shuffled_by_id["q_flip_full"]["ranking"],
            "duplicate_resends_merged": shuffled_batch["material_ingestion"]["duplicates"],
            "padding_ignored_events": shuffled_batch["material_ingestion"]["events"].get("padding_ignored"),
            "candidate_order_preserved_as_query": [
                i["candidate_id"] for i in shuffled_by_id["q_flip_full"]["items"]
            ],
        },
    )

    ok = not collector.failures
    return {
        "schema": "volumedraft.acceptance/v1",
        "ok": ok,
        "as_of": ACCEPTANCE_AS_OF,
        "checks": collector.checks,
        "failures": collector.failures,
        "review_summary": review["summary"],
    }


def _brief(finding: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": finding.get("code"),
        "query_id": finding.get("query_id"),
        "candidate_id": finding.get("candidate_id"),
        "field": finding.get("field"),
        "expected": finding.get("expected"),
        "actual": finding.get("actual"),
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description="送标服务内置验收场景")
    parser.parse_args(argv)
    try:
        result = run_acceptance()
    except Exception as exc:  # 验收脚本自身故障也要给出可诊断输出
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
