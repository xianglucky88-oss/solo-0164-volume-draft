"""成批候选查询的规范化与校验。

一条查询固定同版登记中的冻结参考批（1-4 行），携带一批新候选、
所选坐标块、查询主动排除的块，以及排除的指定参考行名单。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .canonical import parse_iso
from .errors import (
    DeliveryError,
    UNKNOWN_BLOCK,
    UNKNOWN_REFERENCE,
)
from .registry import MAX_QUALITY, Registry


@dataclass(frozen=True)
class CandidateSpec:
    id: str
    quality: int = 1


@dataclass(frozen=True)
class Query:
    query_id: str
    version: str
    candidates: tuple[CandidateSpec, ...]
    selected_blocks: tuple[str, ...]
    excluded_blocks: tuple[str, ...]
    exclude_refs: tuple[str, ...]
    reference_ids: tuple[str, ...]
    as_of: str | None = None
    batch_id: str | None = None
    raw: Mapping[str, Any] | None = None

    def scope_dict(self) -> dict[str, Any]:
        return {
            "reference_ids": list(self.reference_ids),
            "selected_blocks": list(self.selected_blocks),
            "excluded_blocks": list(self.excluded_blocks),
            "exclude_refs": list(self.exclude_refs),
        }


def _id_list(value: Any, what: str, *, allow_empty: bool = True) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str) or not isinstance(value, (list, tuple)) or any(not isinstance(item, str) or not item for item in value):
        raise DeliveryError(f"{what} must be a list of nonempty strings", "query_invalid")
    if not allow_empty and not value:
        raise DeliveryError(f"{what} must not be empty", "query_invalid")
    if len(set(value)) != len(value):
        raise DeliveryError(f"{what} contains duplicates", "query_invalid")
    return tuple(value)


def normalize_query(raw: Mapping[str, Any], registry: Registry) -> Query:
    """把外部 JSON 查询规范化为稳定的内部表示并按登记校验。"""
    if not isinstance(raw, Mapping):
        raise DeliveryError("query must be a JSON object", "query_invalid")

    query_id = raw.get("query_id") or raw.get("id")
    if not isinstance(query_id, str) or not query_id.strip():
        raise DeliveryError("query.query_id must be a nonempty string", "query_invalid")
    query_id = query_id.strip()

    version = raw.get("version")
    if not isinstance(version, str) or not version:
        raise DeliveryError(f"query {query_id!r} missing version", "query_invalid")
    if version != registry.version:
        raise DeliveryError(
            f"query {query_id!r} version {version!r} != registered {registry.version!r}",
            "version_mismatch",
        )

    as_of = raw.get("as_of")
    if as_of is not None:
        try:
            parse_iso(as_of)
        except ValueError as exc:
            raise DeliveryError(f"query {query_id!r} has invalid as_of: {exc}", "query_invalid") from exc

    # 候选批次（保持查询给出的次序；身份去重）。
    raw_candidates = raw.get("candidates")
    if raw_candidates is None:
        raw_candidates = raw.get("candidate_ids")
    if not isinstance(raw_candidates, list):
        raise DeliveryError(f"query {query_id!r} candidates must be a list", "query_invalid")
    candidates: list[CandidateSpec] = []
    seen_candidates: set[str] = set()
    for index, item in enumerate(raw_candidates):
        if isinstance(item, str):
            cid, quality = item, 1
        elif isinstance(item, Mapping):
            cid = item.get("id") or item.get("name")
            quality = item.get("quality", 1)
        else:
            raise DeliveryError(f"query {query_id!r} candidate[{index}] invalid", "query_invalid")
        if not isinstance(cid, str) or not cid.strip():
            raise DeliveryError(f"query {query_id!r} candidate[{index}] missing id", "query_invalid")
        cid = cid.strip()
        if cid in seen_candidates:
            raise DeliveryError(f"query {query_id!r} duplicate candidate {cid!r}", "query_invalid")
        seen_candidates.add(cid)
        if isinstance(quality, bool) or not isinstance(quality, int) or not 1 <= quality <= MAX_QUALITY:
            raise DeliveryError(
                f"candidate {cid!r} quality must be an integer in [1, {MAX_QUALITY}]",
                "query_invalid",
            )
        candidates.append(CandidateSpec(cid, quality))

    reference_ids = registry.reference_ids
    raw_refs = raw.get("reference_ids") or raw.get("reference")
    if raw_refs is not None:
        declared_refs = _id_list(raw_refs, f"query {query_id!r} reference_ids")
        if set(declared_refs) != set(reference_ids) or len(declared_refs) != len(reference_ids):
            raise DeliveryError(
                f"query {query_id!r} reference batch does not match frozen registration {reference_ids}",
                "query_invalid",
            )
        # 以登记顺序为准，保证冻结批身份与顺序同版。
        reference_ids = tuple(rid for rid in registry.reference_ids if rid in set(declared_refs))

    # 块选择：支持 selected_blocks / blocks.selected，以及 all_blocks+excluded 写法。
    selected = raw.get("selected_blocks")
    excluded = raw.get("excluded_blocks")
    blocks_field = raw.get("blocks")
    if isinstance(blocks_field, Mapping):
        if selected is None:
            selected = blocks_field.get("selected", blocks_field.get("include"))
        if excluded is None:
            excluded = blocks_field.get("excluded", blocks_field.get("exclude"))
    if selected is None and raw.get("select_all_blocks"):
        excluded = excluded or ()
        excluded_set = set(_id_list(excluded, "excluded_blocks"))
        selected = [bid for bid in registry.block_ids if bid not in excluded_set]
    selected_blocks = _id_list(selected if selected is not None else [], f"query {query_id!r} selected_blocks", allow_empty=True)
    excluded_blocks = _id_list(excluded or (), f"query {query_id!r} excluded_blocks")

    unknown_selected = [bid for bid in selected_blocks if bid not in registry.block_map]
    unknown_excluded = [bid for bid in excluded_blocks if bid not in registry.block_map]
    if unknown_selected:
        raise DeliveryError(
            f"query {query_id!r} selects unregistered blocks {unknown_selected}",
            UNKNOWN_BLOCK,
            {"blocks": unknown_selected},
        )
    if unknown_excluded:
        raise DeliveryError(
            f"query {query_id!r} excludes unregistered blocks {unknown_excluded}",
            UNKNOWN_BLOCK,
            {"blocks": unknown_excluded},
        )
    overlap = set(selected_blocks) & set(excluded_blocks)
    if overlap:
        raise DeliveryError(
            f"query {query_id!r} blocks both selected and excluded: {sorted(overlap)}",
            "query_invalid",
        )

    exclude_refs = _id_list(
        raw.get("exclude_refs") or raw.get("excluded_reference_ids") or raw.get("exclude_reference_ids") or (),
        f"query {query_id!r} exclude_refs",
    )
    unknown_refs = [rid for rid in exclude_refs if rid not in registry.reference_ids]
    if unknown_refs:
        raise DeliveryError(
            f"query {query_id!r} excludes unregistered reference rows {unknown_refs}",
            UNKNOWN_REFERENCE,
            {"references": unknown_refs},
        )

    batch_id = raw.get("batch_id")
    if batch_id is not None and not isinstance(batch_id, str):
        raise DeliveryError(f"query {query_id!r} batch_id must be a string", "query_invalid")

    return Query(
        query_id=query_id,
        version=version,
        candidates=tuple(candidates),
        selected_blocks=selected_blocks,
        excluded_blocks=excluded_blocks,
        exclude_refs=exclude_refs,
        reference_ids=reference_ids,
        as_of=as_of,
        batch_id=batch_id,
        raw=raw,
    )


def normalize_query_list(raw_batch: Any, registry: Registry) -> tuple[Query, ...]:
    """接受查询列表或 ``{"queries": [...]}`` 文档。"""
    if isinstance(raw_batch, Mapping) and isinstance(raw_batch.get("queries"), list):
        raw_queries = raw_batch["queries"]
    elif isinstance(raw_batch, list):
        raw_queries = raw_batch
    else:
        raise DeliveryError("queries must be a list or an object with a queries list", "query_invalid")
    return tuple(normalize_query(item, registry) for item in raw_queries)
