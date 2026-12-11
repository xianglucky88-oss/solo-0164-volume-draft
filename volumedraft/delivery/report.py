"""评分端：登记 + 各站资料 + 查询 -> 逐项精确报告。

批处理对每条查询独立隔离：块缺资料、冲突、过期或查询非法只产出该查询的
``blocked`` 报告，不影响同批其他查询；候选数值按候选 id 标识，与查询
次序、划片方式和回包包装无关。
"""

from __future__ import annotations

from typing import Any, Mapping

from .canonical import iso_now
from .errors import DeliveryError
from .kernel import compute_query_values
from .materials import MaterialStore
from .queries import Query, normalize_query
from .registry import Registry

REPORT_SCHEMA = "volumedraft.delivery-report/v1"
BATCH_SCHEMA = "volumedraft.delivery-batch/v1"
STATUS_OK = "ok"
STATUS_BLOCKED = "blocked"


def _now() -> str:
    return iso_now()


def build_report(
    registry: Registry,
    query: Query,
    store: MaterialStore,
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """构造单条查询报告；块不可用时返回 blocked 报告（不抛异常）。"""
    generated_at = generated_at or _now()
    block_status = store.block_status_map(query.selected_blocks, query.excluded_blocks)
    blocking = store.blocking_errors(query.selected_blocks)

    if query.as_of:
        as_of = query.as_of
    elif store.as_of_dt is not None:
        as_of = store.as_of_dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    else:
        as_of = generated_at

    base_report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "query_id": query.query_id,
        "batch_id": query.batch_id,
        "version": registry.version,
        "as_of": as_of,
        "generated_at": generated_at,
        "scope": query.scope_dict(),
        "registry": {
            "version": registry.version,
            "ridge": registry.ridge,
            "reference_ids": list(registry.reference_ids),
        },
        "block_status": block_status,
        "status": STATUS_OK,
        "errors": [],
        "items": [],
        "ranking": [],
        "reduced_ranking": [],
    }

    if blocking:
        base_report["status"] = STATUS_BLOCKED
        base_report["errors"] = blocking
        return base_report

    try:
        values = compute_query_values(registry, query, store)
    except DeliveryError as exc:
        base_report["status"] = STATUS_BLOCKED
        base_report["errors"] = [{"code": exc.code, "message": str(exc), "details": exc.details}]
        return base_report
    except (KeyError, ValueError, ZeroDivisionError) as exc:  # 防御：坏资料只阻止本查询
        base_report["status"] = STATUS_BLOCKED
        base_report["errors"] = [{"code": "score_failed", "message": f"{type(exc).__name__}: {exc}"}]
        return base_report

    base_report["items"] = values["items"]
    base_report["ranking"] = values["ranking"]
    base_report["reduced_ranking"] = values["reduced_ranking"]
    base_report["reference_score"] = values["reference_score"]
    base_report["reduced_reference_score"] = values["reduced_reference_score"]
    # 资料来源留痕：每个所选块实际使用的代表资料与重送计数。
    sources: dict[str, Any] = {}
    for block_id in query.selected_blocks:
        material, _ = store.usable_material(block_id)
        slot = store._slots[block_id]
        sources[block_id] = {
            "material_id": material.get("material_id") if material else None,
            "station_id": material.get("station_id") if material else None,
            "content_sha256": material.get("content_sha256") if material else None,
            "duplicate_resends_merged": slot.duplicates,
        }
    base_report["material_sources"] = sources
    return base_report


def score_query(
    registry: Registry,
    query: Query | Mapping[str, Any],
    materials: Any,
    *,
    as_of: str | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """便捷单查询入口：materials 可以是信封列表、MaterialStore 或归档字典。"""
    if not isinstance(query, Query):
        query = normalize_query(query, registry)
    store = _coerce_store(registry, materials, as_of or query.as_of)
    return build_report(registry, query, store, generated_at=generated_at)


def _coerce_store(registry: Registry, materials: Any, as_of: str | None) -> MaterialStore:
    if isinstance(materials, MaterialStore):
        return materials
    store = MaterialStore(registry, as_of=as_of)
    envelopes = _iter_envelopes(materials)
    for envelope in envelopes:
        store.add(envelope)
    return store


def _iter_envelopes(materials: Any) -> list[dict[str, Any]]:
    if materials is None:
        return []
    if isinstance(materials, Mapping):
        if isinstance(materials.get("materials"), list):
            return [item for item in materials["materials"] if isinstance(item, Mapping)]
        # 单个信封
        if "block_id" in materials and "gram" in materials:
            return [dict(materials)]
        return []
    if isinstance(materials, (list, tuple)):
        result: list[dict[str, Any]] = []
        for item in materials:
            if isinstance(item, Mapping) and isinstance(item.get("materials"), list):
                result.extend(sub for sub in item["materials"] if isinstance(sub, Mapping))
            elif isinstance(item, Mapping):
                result.append(dict(item))
        return result
    return []


def _raw_query_list(queries: Any) -> list[Any]:
    if isinstance(queries, Mapping) and isinstance(queries.get("queries"), list):
        return list(queries["queries"])
    if isinstance(queries, (list, tuple)):
        return list(queries)
    raise DeliveryError("queries must be a list or an object with a queries list", "query_invalid")


def _invalid_query_report(raw: Any, exc: Exception, generated_at: str, version: str) -> dict[str, Any]:
    query_id = raw.get("query_id") or raw.get("id") if isinstance(raw, Mapping) else None
    code = getattr(exc, "code", "query_invalid")
    return {
        "schema": REPORT_SCHEMA,
        "query_id": query_id if isinstance(query_id, str) else None,
        "batch_id": raw.get("batch_id") if isinstance(raw, Mapping) else None,
        "version": version,
        "as_of": generated_at,
        "generated_at": generated_at,
        "scope": {
            "reference_ids": [], "selected_blocks": [],
            "excluded_blocks": [], "exclude_refs": [],
        },
        "registry": {"version": version},
        "block_status": {},
        "status": STATUS_BLOCKED,
        "errors": [{"code": code, "message": str(exc)}],
        "items": [],
        "ranking": [],
    }


def score_batch(
    registry: Registry,
    queries: Any,
    materials: Any,
    *,
    as_of: str | None = None,
    batch_id: str | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """对一批查询评分，返回批次报告文档（逐查询隔离，顺序与输入一致）。

    单条查询非法、块缺资料/冲突/过期或计算失败都只产出该查询的 blocked
    报告，不影响同批其他查询。
    """
    raw_queries = _raw_query_list(queries)
    generated_at = generated_at or _now()

    valid: list[tuple[int, Query]] = []
    invalid: dict[int, dict[str, Any]] = {}
    first_as_of: str | None = as_of
    for index, raw in enumerate(raw_queries):
        if isinstance(raw, Query):
            valid.append((index, raw))
            first_as_of = first_as_of or raw.as_of
            continue
        try:
            query = normalize_query(raw, registry)
        except DeliveryError as exc:
            invalid[index] = _invalid_query_report(raw, exc, generated_at, registry.version)
            continue
        valid.append((index, query))
        first_as_of = first_as_of or query.as_of

    store = _coerce_store(registry, materials, first_as_of)

    reports_by_index: dict[int, dict[str, Any]] = dict(invalid)
    for raw_index, query in valid:
        reports_by_index[raw_index] = build_report(registry, query, store, generated_at=generated_at)

    reports = [reports_by_index[i] for i in range(len(raw_queries))]
    ok_count = sum(1 for report in reports if report["status"] == STATUS_OK)
    blocked = [report["query_id"] for report in reports if report["status"] != STATUS_OK]
    return {
        "schema": BATCH_SCHEMA,
        "batch_id": batch_id or (valid[0][1].batch_id if valid else None),
        "version": registry.version,
        "generated_at": generated_at,
        "registry_hash": registry.content_hash(),
        "material_ingestion": store.stats(),
        "reports": reports,
        "summary": {
            "query_count": len(reports),
            "ok_count": ok_count,
            "blocked_count": len(reports) - ok_count,
            "blocked_query_ids": blocked,
        },
    }


def reports_by_id(batch_doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {report["query_id"]: report for report in batch_doc.get("reports", [])}
