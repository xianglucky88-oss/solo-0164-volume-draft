"""复核端：仅依赖原始查询、同版登记与封存的各站资料，离线逐项核验报告。

核验是“重新计算 + 逐字段比对”，不调用评分端或任何站点：

- 报告声称的块集合、主动排除块、排除参考名单、参考成员与原始查询逐项比对，
  替用另一条查询的作用域会产生带字段路径的错项；
- 每个候选的分母（原分/缩减参考批原分）、两个精确倍率及其分子分逐项重算比对；
- 每份报告独立核验，单份报告出错（甚至抛异常）不影响同批其余报告。
"""

from __future__ import annotations

import hmac
from fractions import Fraction
from typing import Any, Mapping, Sequence

from .canonical import iso_now, parse_ratio, as_int_score, canonical_hash
from .errors import (
    ADD_RATIO_MISMATCH,
    ADD_SCORE_MISMATCH,
    ARCHIVE_SEAL_MISMATCH,
    CANDIDATE_ITEM_EXTRA,
    CANDIDATE_ITEM_MISSING,
    CANDIDATE_SET_MISMATCH,
    EXCLUDE_REFS_SUBSTITUTED,
    EXCLUDED_BLOCKS_SUBSTITUTED,
    ITEM_EXCLUDE_REFS_MISMATCH,
    QUERY_ID_MISMATCH,
    RANK_MISMATCH,
    RATIO_FORMAT_INVALID,
    RATIO_NOT_DERIVED,
    REDUCED_ADD_RATIO_MISMATCH,
    REDUCED_ADD_SCORE_MISMATCH,
    REDUCED_DENOMINATOR_MISMATCH,
    REFERENCE_DENOMINATOR_MISMATCH,
    REFERENCE_SET_SUBSTITUTED,
    REVIEW_EXCEPTION,
    STATUS_MISMATCH,
    BLOCK_SET_SUBSTITUTED,
    UNKNOWN_QUERY,
    VERSION_MISMATCH,
)
from .materials import MaterialStore
from .queries import normalize_query
from .registry import Registry, registry_from_dict
from .report import build_report
from .seal import verify_archive_seal, archive_materials


def _finding(code: str, message: str, *, scope: str = "item", query_id: str | None = None,
              candidate_id: str | None = None, field: str | None = None,
              expected: Any = None, actual: Any = None) -> dict[str, Any]:
    return {
        "code": code,
        "severity": "error",
        "scope": scope,
        "query_id": query_id,
        "candidate_id": candidate_id,
        "field": field,
        "expected": expected,
        "actual": actual,
        "message": message,
    }


def _as_registry(registry: Registry | Mapping[str, Any]) -> Registry:
    return registry if isinstance(registry, Registry) else registry_from_dict(registry)


def _store_from_archive(registry: Registry, archive: Any, as_of: str | None) -> MaterialStore:
    if isinstance(archive, MaterialStore):
        return archive
    store = MaterialStore(registry, as_of=as_of)
    if isinstance(archive, Mapping):
        envelopes = archive_materials(archive)
        if not envelopes and isinstance(archive.get("materials"), list):
            envelopes = [dict(item) for item in archive["materials"] if isinstance(item, Mapping)]
    elif isinstance(archive, Sequence) and not isinstance(archive, (str, bytes)):
        envelopes = [dict(item) for item in archive if isinstance(item, Mapping)]
    else:
        envelopes = []
    for envelope in envelopes:
        store.add(envelope)
    return store


def _scope_of_report(report: Mapping[str, Any]) -> dict[str, list[str]]:
    scope = report.get("scope")
    if isinstance(scope, Mapping):
        return {
            "reference_ids": list(scope.get("reference_ids", []) or []),
            "selected_blocks": list(scope.get("selected_blocks", []) or []),
            "excluded_blocks": list(scope.get("excluded_blocks", []) or []),
            "exclude_refs": list(scope.get("exclude_refs", []) or []),
        }
    return {
        "reference_ids": list(report.get("reference_ids", []) or []),
        "selected_blocks": list(report.get("selected_blocks", []) or []),
        "excluded_blocks": list(report.get("excluded_blocks", []) or []),
        "exclude_refs": list(report.get("exclude_refs", []) or []),
    }


def _sorted(values: Sequence[Any]) -> list[str]:
    return sorted(str(v) for v in values)


def review_report(
    report: Mapping[str, Any],
    query: Mapping[str, Any] | Any,
    registry: Registry | Mapping[str, Any],
    archive: Any = None,
    *,
    as_of: str | None = None,
    hmac_key: str | bytes | None = None,
) -> dict[str, Any]:
    """核验单份报告，返回逐项发现与 ``verified`` 结论。绝不抛出业务异常。"""
    reviewed_at = iso_now()
    query_id = report.get("query_id") if isinstance(report, Mapping) else None
    findings: list[dict[str, Any]] = []

    try:
        reg = _as_registry(registry)
    except Exception as exc:  # 登记本身不可用：无法核验
        return {
            "query_id": query_id, "verified": False, "reviewed_at": reviewed_at,
            "findings": [_finding("registry_invalid", f"registry unusable: {exc}", scope="query", query_id=query_id)],
            "checked_items": 0,
        }

    if not isinstance(report, Mapping):
        return {
            "query_id": None, "verified": False, "reviewed_at": reviewed_at,
            "findings": [_finding(REVIEW_EXCEPTION, "report is not a JSON object", scope="query")],
            "checked_items": 0,
        }

    # 归档封存完整性（资料被篡改会在这里留痕，重算也会失败）。
    seal_problems: list[dict[str, str]] = []
    if isinstance(archive, Mapping) and isinstance(archive.get("materials"), list):
        seal_problems = verify_archive_seal(archive, hmac_key=hmac_key)
        for problem in seal_problems:
            findings.append(_finding(
                ARCHIVE_SEAL_MISMATCH,
                problem.get("message", "archive seal verification failed"),
                scope="archive", field=f"archive.{problem.get('code')}",
                candidate_id=problem.get("material_id"), actual=problem,
            ))

    # 原始查询必须存在且同版合法。
    normalized_query = None
    if hasattr(query, "query_id"):  # 已是 Query
        normalized_query = query
        if query.version != reg.version:
            findings.append(_finding(VERSION_MISMATCH, f"query version {query.version!r} != {reg.version!r}",
                                     scope="query", query_id=query_id, field="version",
                                     expected=reg.version, actual=query.version))
    elif isinstance(query, Mapping):
        if str(query.get("query_id")) != str(query_id):
            findings.append(_finding(
                QUERY_ID_MISMATCH,
                f"report query_id {query_id!r} does not match original query {query.get('query_id')!r}",
                scope="query", query_id=query_id, field="query_id",
                expected=query.get("query_id"), actual=query_id,
            ))
        try:
            normalized_query = normalize_query(query, reg)
        except Exception as exc:
            findings.append(_finding(getattr(exc, "code", "query_invalid"), f"original query invalid: {exc}",
                                    scope="query", query_id=query_id))
    else:
        findings.append(_finding(UNKNOWN_QUERY, "no original query supplied for report", scope="query", query_id=query_id))

    report_version = report.get("version")
    if report_version != reg.version:
        findings.append(_finding(VERSION_MISMATCH, f"report version {report_version!r} != registered {reg.version!r}",
                                 scope="query", query_id=query_id, field="version",
                                 expected=reg.version, actual=report_version))

    if normalized_query is None:
        return _result(query_id, reviewed_at, findings, 0)

    # 作用域比对：任何一维被另一条查询替用都精确指出。
    scope = _scope_of_report(report)
    expected_scope = normalized_query.scope_dict()
    scope_checks = (
        ("selected_blocks", BLOCK_SET_SUBSTITUTED, "scope.selected_blocks", "所选坐标块集合"),
        ("excluded_blocks", EXCLUDED_BLOCKS_SUBSTITUTED, "scope.excluded_blocks", "主动排除块集合"),
        ("exclude_refs", EXCLUDE_REFS_SUBSTITUTED, "scope.exclude_refs", "排除参考行名单"),
        ("reference_ids", REFERENCE_SET_SUBSTITUTED, "scope.reference_ids", "参考成员集合"),
    )
    for key, code, field, label in scope_checks:
        actual = _sorted(scope.get(key, ()))
        expected = _sorted(expected_scope[key])
        if actual != expected:
            findings.append(_finding(
                code, f"{label}与原始查询不一致（可能替用了另一条查询）",
                scope="query", query_id=query_id, field=field, expected=expected, actual=actual,
            ))

    # 报告自带的整包封存哈希（若有）。
    seal = report.get("seal")
    if isinstance(seal, Mapping) and isinstance(seal.get("report_sha256"), str):
        recomputed = canonical_hash({k: v for k, v in report.items() if k != "seal"})
        if not hmac.compare_digest(recomputed, seal["report_sha256"]):
            findings.append(_finding("report_seal_mismatch", "report self hash mismatch",
                                     scope="query", query_id=query_id, field="seal.report_sha256",
                                     expected=recomputed, actual=seal["report_sha256"]))

    # 用封存资料离线重算期望报告。
    effective_as_of = as_of or report.get("as_of") or normalized_query.as_of
    store = _store_from_archive(reg, archive, effective_as_of)
    try:
        expected = build_report(reg, normalized_query, store)
    except Exception as exc:  # 复核端自身异常不能拖垮同批其他报告
        findings.append(_finding(REVIEW_EXCEPTION, f"recompute failed: {type(exc).__name__}: {exc}",
                                 scope="query", query_id=query_id))
        return _result(query_id, reviewed_at, findings, 0)

    # 状态比对（blocked 报告必须确实因块问题被阻止）。
    submitted_status = report.get("status")
    if submitted_status != expected["status"]:
        findings.append(_finding(
            STATUS_MISMATCH, f"report status {submitted_status!r} != recomputed {expected['status']!r}",
            scope="query", query_id=query_id, field="status",
            expected=expected["status"], actual=submitted_status,
        ))

    if expected["status"] == "blocked":
        expected_codes = {err.get("code") for err in expected.get("errors", [])}
        actual_codes = {err.get("code") for err in report.get("errors", []) if isinstance(err, Mapping)}
        if expected_codes != actual_codes:
            findings.append(_finding(
                STATUS_MISMATCH, "blocking error codes do not match recomputation",
                scope="query", query_id=query_id, field="errors",
                expected=sorted(expected_codes), actual=sorted(actual_codes),
            ))
        return _result(query_id, reviewed_at, findings, 0)

    # 逐项字段比对。
    expected_items = {item["candidate_id"]: item for item in expected["items"]}
    submitted_items = report.get("items")
    if not isinstance(submitted_items, list):
        findings.append(_finding(CANDIDATE_SET_MISMATCH, "report items must be a list",
                                 scope="query", query_id=query_id, field="items"))
        return _result(query_id, reviewed_at, findings, len(expected_items))

    submitted_by_id: dict[str, Mapping[str, Any]] = {}
    for item in submitted_items:
        if isinstance(item, Mapping) and isinstance(item.get("candidate_id"), str):
            submitted_by_id[item["candidate_id"]] = item
        else:
            findings.append(_finding(CANDIDATE_SET_MISMATCH, f"malformed item {item!r}",
                                     scope="item", query_id=query_id))

    for cid, expected_item in expected_items.items():
        submitted_item = submitted_by_id.get(cid)
        if submitted_item is None:
            findings.append(_finding(
                CANDIDATE_ITEM_MISSING, f"candidate {cid!r} item missing from report",
                query_id=query_id, candidate_id=cid, field="items",
                expected=expected_item, actual=None,
            ))
            continue
        _compare_item(findings, query_id, cid, submitted_item, expected_item)

    for cid in submitted_by_id.keys() - expected_items.keys():
        findings.append(_finding(
            CANDIDATE_ITEM_EXTRA, f"report contains unknown candidate {cid!r}",
            query_id=query_id, candidate_id=cid, field="items",
            expected=sorted(expected_items), actual=cid,
        ))

    # 排名身份/次序核对。
    if list(report.get("ranking", [])) != expected["ranking"]:
        findings.append(_finding(
            RANK_MISMATCH, "candidate ranking does not match exact ratios",
            scope="query", query_id=query_id, field="ranking",
            expected=expected["ranking"], actual=report.get("ranking"),
        ))
    if "reduced_ranking" in report and list(report.get("reduced_ranking", [])) != expected.get("reduced_ranking", []):
        findings.append(_finding(
            RANK_MISMATCH, "reduced-reference candidate ranking does not match exact ratios",
            scope="query", query_id=query_id, field="reduced_ranking",
            expected=expected.get("reduced_ranking"), actual=report.get("reduced_ranking"),
        ))

    return _result(query_id, reviewed_at, findings, len(expected_items))


def _compare_item(findings: list[dict[str, Any]], query_id: str, cid: str,
                  actual: Mapping[str, Any], expected: Mapping[str, Any]) -> None:
    def add(code: str, field: str, label: str, expected_value: Any, actual_value: Any) -> None:
        findings.append(_finding(
            code, f"candidate {cid!r} 的{label}与离线重算不一致（错项字段 {field}）",
            query_id=query_id, candidate_id=cid, field=field,
            expected=expected_value, actual=actual_value,
        ))

    # 两个分母（原分）。
    try:
        actual_base = as_int_score(actual.get("reference_score"))
        if actual_base != expected["reference_score"]:
            add(REFERENCE_DENOMINATOR_MISMATCH, "reference_score", "参考批原分（加入倍率分母）",
                expected["reference_score"], actual_base)
    except Exception:
        add(REFERENCE_DENOMINATOR_MISMATCH, "reference_score", "参考批原分（加入倍率分母）",
            expected["reference_score"], actual.get("reference_score"))

    try:
        actual_add_score = as_int_score(actual.get("add_score"))
        if actual_add_score != expected["add_score"]:
            add(ADD_SCORE_MISMATCH, "add_score", "加入候选后的行列式分子分",
                expected["add_score"], actual_add_score)
    except Exception:
        add(ADD_SCORE_MISMATCH, "add_score", "加入候选后的行列式分子分",
            expected["add_score"], actual.get("add_score"))

    # 主倍率（精确）。
    expected_ratio = parse_ratio(expected["add_ratio"])
    try:
        actual_ratio = parse_ratio(actual.get("add_ratio"))
        if actual_ratio != expected_ratio:
            add(ADD_RATIO_MISMATCH, "add_ratio", "加入候选相对原分的精确倍率",
                expected["add_ratio"], actual.get("add_ratio"))
    except Exception as exc:
        findings.append(_finding(
            RATIO_FORMAT_INVALID, f"candidate {cid!r} add_ratio not exact: {exc}",
            query_id=query_id, candidate_id=cid, field="add_ratio",
            expected=expected["add_ratio"], actual=actual.get("add_ratio"),
        ))

    # 缩减参考批分母与倍率。
    try:
        actual_red_base = as_int_score(actual.get("reduced_reference_score"))
        if actual_red_base != expected["reduced_reference_score"]:
            add(REDUCED_DENOMINATOR_MISMATCH, "reduced_reference_score", "缩减参考批原分（第二倍率分母）",
                expected["reduced_reference_score"], actual_red_base)
    except Exception:
        add(REDUCED_DENOMINATOR_MISMATCH, "reduced_reference_score", "缩减参考批原分（第二倍率分母）",
            expected["reduced_reference_score"], actual.get("reduced_reference_score"))

    try:
        actual_red_score = as_int_score(actual.get("reduced_add_score"))
        if actual_red_score != expected["reduced_add_score"]:
            add(REDUCED_ADD_SCORE_MISMATCH, "reduced_add_score", "缩减批加入候选后的行列式",
                expected["reduced_add_score"], actual_red_score)
    except Exception:
        add(REDUCED_ADD_SCORE_MISMATCH, "reduced_add_score", "缩减批加入候选后的行列式",
            expected["reduced_add_score"], actual.get("reduced_add_score"))

    expected_red_ratio = parse_ratio(expected["reduced_add_ratio"])
    try:
        actual_red_ratio = parse_ratio(actual.get("reduced_add_ratio"))
        if actual_red_ratio != expected_red_ratio:
            add(REDUCED_ADD_RATIO_MISMATCH, "reduced_add_ratio", "排除参考行后相对缩减批的精确倍率",
                expected["reduced_add_ratio"], actual.get("reduced_add_ratio"))
    except Exception as exc:
        findings.append(_finding(
            RATIO_FORMAT_INVALID, f"candidate {cid!r} reduced_add_ratio not exact: {exc}",
            query_id=query_id, candidate_id=cid, field="reduced_add_ratio",
            expected=expected["reduced_add_ratio"], actual=actual.get("reduced_add_ratio"),
        ))

    # 条目内排除名单（应与查询作用域一致）。
    actual_excl = _sorted(actual.get("excluded_refs", []))
    expected_excl = _sorted(expected.get("excluded_refs", []))
    if actual_excl != expected_excl:
        add(ITEM_EXCLUDE_REFS_MISMATCH, "excluded_refs", "该候选条目携带的排除参考行名单",
            expected_excl, actual_excl)

    if actual.get("rank") != expected.get("rank"):
        add(RANK_MISMATCH, "rank", "候选主倍率排名", expected.get("rank"), actual.get("rank"))
    if "reduced_rank" in actual and actual.get("reduced_rank") != expected.get("reduced_rank"):
        add(RANK_MISMATCH, "reduced_rank", "缩减参考批倍率排名",
            expected.get("reduced_rank"), actual.get("reduced_rank"))

    # 内部算术自洽：倍率必须等于分子分/分母。
    try:
        if isinstance(actual.get("reference_score"), int) and isinstance(actual.get("add_score"), int):
            derived = Fraction(actual["add_score"], actual["reference_score"])
            if parse_ratio(actual.get("add_ratio")) != derived:
                findings.append(_finding(
                    RATIO_NOT_DERIVED,
                    f"candidate {cid!r} add_ratio is not add_score/reference_score",
                    query_id=query_id, candidate_id=cid, field="add_ratio",
                    expected=str(derived), actual=actual.get("add_ratio"),
                ))
    except Exception:
        pass
    try:
        if isinstance(actual.get("reduced_reference_score"), int) and isinstance(actual.get("reduced_add_score"), int):
            derived = Fraction(
                actual["reduced_add_score"], actual["reduced_reference_score"])
            if parse_ratio(actual.get("reduced_add_ratio")) != derived:
                findings.append(_finding(
                    RATIO_NOT_DERIVED,
                    f"candidate {cid!r} reduced_add_ratio is not reduced_add_score/reduced_reference_score",
                    query_id=query_id, candidate_id=cid, field="reduced_add_ratio",
                    expected=str(derived), actual=actual.get("reduced_add_ratio"),
                ))
    except Exception:
        pass


def _result(query_id: Any, reviewed_at: str, findings: list[dict[str, Any]], checked_items: int) -> dict[str, Any]:
    return {
        "query_id": query_id,
        "verified": not findings,
        "reviewed_at": reviewed_at,
        "checked_items": checked_items,
        "finding_count": len(findings),
        "findings": findings,
    }


def review_batch(
    reports_doc: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    queries_doc: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    registry: Registry | Mapping[str, Any],
    archive: Any = None,
    *,
    as_of: str | None = None,
    hmac_key: str | bytes | None = None,
) -> dict[str, Any]:
    """复核整批报告；逐报告隔离，返回每份报告的结论与汇总。"""
    reviewed_at = iso_now()
    if isinstance(reports_doc, Mapping) and isinstance(reports_doc.get("reports"), list):
        reports = reports_doc["reports"]
    elif isinstance(reports_doc, Sequence) and not isinstance(reports_doc, (str, bytes)):
        reports = list(reports_doc)
    else:
        reports = []

    if isinstance(queries_doc, Mapping) and isinstance(queries_doc.get("queries"), list):
        queries = queries_doc["queries"]
    elif isinstance(queries_doc, Sequence) and not isinstance(queries_doc, (str, bytes)):
        queries = list(queries_doc)
    else:
        queries = []
    queries_by_id = {str(q.get("query_id")): q for q in queries if isinstance(q, Mapping)}

    try:
        reg = _as_registry(registry)
    except Exception as exc:
        return {
            "schema": "volumedraft.review-batch/v1", "verified": False, "reviewed_at": reviewed_at,
            "results": [],
            "summary": {"report_count": len(reports), "verified_count": 0, "failed_count": len(reports),
                        "finding_count": 1, "error": f"registry unusable: {exc}"},
        }

    archive_seal = {"ok": True, "problems": []}
    if isinstance(archive, Mapping) and isinstance(archive.get("materials"), list):
        problems = verify_archive_seal(archive, hmac_key=hmac_key)
        archive_seal = {"ok": not problems, "problems": problems}

    results: list[dict[str, Any]] = []
    total_findings = 0
    for report in reports:
        if not isinstance(report, Mapping):
            results.append(_result(None, reviewed_at, [_finding(REVIEW_EXCEPTION, "non-object report", scope="query")], 0))
            continue
        qid = str(report.get("query_id"))
        original_query = queries_by_id.get(qid)
        try:
            if original_query is None:
                result = _result(qid, reviewed_at, [
                    _finding(UNKNOWN_QUERY, f"no original query {qid!r} in review-held queries",
                             scope="query", query_id=qid)
                ], 0)
            else:
                result = review_report(report, original_query, reg, archive, as_of=as_of, hmac_key=hmac_key)
        except Exception as exc:  # 最后防线：单份失败不影响同批其余报告
            result = _result(qid, reviewed_at, [
                _finding(REVIEW_EXCEPTION, f"review crashed: {type(exc).__name__}: {exc}",
                         scope="query", query_id=qid)
            ], 0)
        total_findings += result["finding_count"]
        results.append(result)

    verified_count = sum(1 for result in results if result["verified"])
    return {
        "schema": "volumedraft.review-batch/v1",
        "verified": verified_count == len(results) and archive_seal["ok"],
        "reviewed_at": reviewed_at,
        "archive_seal": archive_seal,
        "results": results,
        "summary": {
            "report_count": len(results),
            "verified_count": verified_count,
            "failed_count": len(results) - verified_count,
            "finding_count": total_findings + len(archive_seal["problems"]),
        },
    }
