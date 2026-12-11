"""各站交付的坐标块评分资料及其摄入规则。

站点只持有登记中分配给它的互不重叠坐标块，并在站内使用原始坐标计算
**块内原始 Gram 贡献** ``G_block[i][j] = Σ_c x_i,c x_j,c``（不乘行质量、
不加正则——质量与正则由评分端按同版登记统一施加，保证与旧精确评分一致）。

摄入规则：

- 规范哈希用于封存与去重；
- ``padding``/``fill`` 标记或 ``padding_rows`` 的填充资料一律不计入；
- ``expires_at`` 早于查询 ``as_of`` 的资料过期，不计入；
- 同一 ``(版本, 块)`` 的相同语义资料重送只保留一份（重复计数）；
- 同一 ``(版本, 块)`` 出现不同语义内容即冲突，该块只阻止受影响查询；
- 缺件、哈希不符、范围/站点不符分别给出稳定错误码。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from .canonical import canonical_hash, canonical_dumps, parse_iso
from .errors import (
    BLOCK_CONFLICT,
    BLOCK_EXPIRED,
    BLOCK_HASH_INVALID,
    BLOCK_MISSING,
    BLOCK_RANGE_MISMATCH,
    BLOCK_STATION_MISMATCH,
    BLOCK_VERSION_MISMATCH,
    INGEST_ACCEPTED,
    INGEST_CONFLICT,
    INGEST_DUPLICATE,
    INGEST_EXPIRED,
    INGEST_INVALID,
    INGEST_PADDING,
    INGEST_VERSION,
)
from .registry import Registry, validate_coordinate_value

MATERIAL_SCHEMA = "volumedraft.block-material/v1"
SEAL_FIELDS = ("content_sha256",)


def block_gram_from_coordinates(
    rows: tuple[str, ...] | list[str],
    coordinates: Mapping[str, Any],
    width: int,
) -> list[list[int]]:
    """由站内原始坐标切片计算块 Gram 贡献（整数内积）。"""
    vectors: dict[str, tuple[int, ...]] = {}
    for row_id in rows:
        values = coordinates[row_id]
        if len(values) != width:
            raise ValueError(f"row {row_id!r} coordinate slice width {len(values)} != block width {width}")
        vectors[row_id] = tuple(
            validate_coordinate_value(value, row_id=row_id, coordinate=offset)
            for offset, value in enumerate(values)
        )
    return [
        [sum(vectors[left][k] * vectors[right][k] for k in range(width)) for right in rows]
        for left in rows
    ]


def material_payload(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """参与封存哈希的载荷（剔除哈希字段本身）。"""
    return {key: value for key, value in envelope.items() if key not in SEAL_FIELDS}


def seal_material(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """返回带 ``content_sha256`` 的封存资料副本。"""
    sealed = dict(envelope)
    sealed["content_sha256"] = canonical_hash(material_payload(sealed))
    return sealed


def verify_material_hash(envelope: Mapping[str, Any]) -> bool:
    declared = envelope.get("content_sha256")
    if not isinstance(declared, str):
        return False
    return canonical_hash(material_payload(envelope)) == declared


def semantic_signature(envelope: Mapping[str, Any]) -> tuple[Any, ...]:
    """评分语义签名：版本、块、行序、范围与 Gram 内容（忽略包装/时间戳/id）。"""
    gram = envelope.get("gram")
    rows = envelope.get("rows")
    return (
        envelope.get("version"),
        envelope.get("block_id"),
        tuple(rows or ()),
        tuple(tuple(row) for row in gram or ()),
        tuple(envelope.get("range") or ()),
        envelope.get("width"),
    )


def build_block_material(
    registry: Registry,
    block_id: str,
    coordinates: Mapping[str, Any],
    *,
    station_id: str | None = None,
    rows: tuple[str, ...] | list[str] | None = None,
    issued_at: str | None = None,
    expires_at: str | None = None,
    padding: bool = False,
    material_id: str | None = None,
    extra: Mapping[str, Any] | None = None,
    seal: bool = True,
) -> dict[str, Any]:
    """在持有该坐标块的站内构造一份同版块资料（原始坐标不出站）。"""
    block = registry.block_map.get(block_id)
    if block is None:
        raise ValueError(f"unknown coordinate block {block_id!r} in registry version {registry.version!r}")
    effective_station = station_id or block.station_id
    if block.station_id is not None and station_id is not None and station_id != block.station_id:
        raise ValueError(
            f"station {station_id!r} does not own block {block_id!r} "
            f"(registered owner {block.station_id!r})"
        )

    if rows is None:
        rows = tuple(sorted(coordinates.keys()))
    rows = tuple(rows)
    if len(set(rows)) != len(rows):
        raise ValueError("material rows must be unique")
    missing = [row_id for row_id in rows if row_id not in coordinates]
    if missing:
        raise ValueError(f"coordinates missing for rows: {missing}")

    gram = block_gram_from_coordinates(rows, coordinates, block.width)
    envelope: dict[str, Any] = {
        "schema": MATERIAL_SCHEMA,
        "version": registry.version,
        "material_id": material_id or f"mat-{canonical_hash((registry.version, block_id, rows, gram))[:16]}",
        "station_id": effective_station,
        "block_id": block_id,
        "range": [block.start, block.end],
        "width": block.width,
        "rows": list(rows),
        "gram": gram,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "padding": bool(padding),
        "kind": "block_gram" if not padding else "padding",
    }
    if extra:
        for key, value in extra.items():
            if key not in envelope:
                envelope[key] = value
    return seal_material(envelope) if seal else envelope


def load_material_file(path: str | Path) -> dict[str, Any]:
    import json

    with Path(path).open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"material file {path} must contain a JSON object")
    return data


class _BlockSlot:
    __slots__ = ("code", "representative", "deliveries", "duplicates", "problems", "conflict_signatures")

    def __init__(self) -> None:
        self.code: str | None = None  # 不可用时的稳定码；None 表示可用
        self.representative: dict[str, Any] | None = None
        self.deliveries: list[dict[str, Any]] = []
        self.duplicates = 0
        self.problems: list[dict[str, str]] = []
        self.conflict_signatures: list[tuple[Any, ...]] = []


class MaterialStore:
    """批量摄入各站交付物，去重、判冲突、过滤填充与过期。"""

    def __init__(self, registry: Registry, as_of: str | None = None):
        self.registry = registry
        self.as_of = parse_iso(as_of) if as_of else None
        from .canonical import as_utc

        self.as_of_dt = as_utc(self.as_of) if self.as_of else None
        self._slots: dict[str, _BlockSlot] = {bid: _BlockSlot() for bid in registry.block_ids}
        self.events: list[dict[str, Any]] = []
        self.counts: Counter[str] = Counter()

    # ------------------------------------------------------------------
    def _event(self, outcome: str, envelope: Mapping[str, Any] | None, **details: Any) -> dict[str, Any]:
        event = {
            "outcome": outcome,
            "version": (envelope or {}).get("version"),
            "station_id": (envelope or {}).get("station_id"),
            "block_id": (envelope or {}).get("block_id"),
            "material_id": (envelope or {}).get("material_id"),
            **details,
        }
        self.events.append(event)
        self.counts[outcome] += 1
        return event

    def add(self, envelope: Mapping[str, Any]) -> dict[str, Any]:
        """摄入一份交付信封；任何坏资料都只记录事件，不抛出到批处理外。"""
        if not isinstance(envelope, Mapping):
            return self._event(INGEST_INVALID, None, code="envelope_not_object")
        env = dict(envelope)

        # 1) 整包填充资料：标记为 padding/fill 的交付物一律不计入。
        if env.get("padding") is True or env.get("fill") is True or env.get("kind") in ("padding", "fill") or env.get("role") == "padding":
            return self._event(INGEST_PADDING, env, reason="padding envelope ignored")
        # 行级填充标记：把填充行从矩阵中剥离后，剩余真实资料继续正常摄入。
        padding_rows = env.get("padding_rows") or []
        padding_removed = 0
        if isinstance(padding_rows, list) and padding_rows:
            padding_removed = self._strip_padding_rows(env, padding_rows)

        # 2) 版本必须与登记同版。
        version = env.get("version")
        if version != self.registry.version:
            return self._event(
                INGEST_VERSION, env,
                code=BLOCK_VERSION_MISMATCH, expected_version=self.registry.version,
                reason="material version is not the registered version",
            )

        block_id = env.get("block_id")
        if not isinstance(block_id, str) or block_id not in self._slots:
            return self._event(INGEST_INVALID, env, code="unknown_block", reason="unknown block id")
        slot = self._slots[block_id]

        # 3) 封存哈希（若提供）必须自洽。
        if "content_sha256" in env and not verify_material_hash(env):
            slot.problems.append({"code": BLOCK_HASH_INVALID, "material_id": str(env.get("material_id"))})
            slot.code = BLOCK_HASH_INVALID
            return self._event(INGEST_INVALID, env, code=BLOCK_HASH_INVALID, reason="content hash mismatch")

        # 4) 范围与矩阵形状必须符合登记。
        block = self.registry.block_map[block_id]
        rng = env.get("range")
        gram = env.get("gram")
        rows = env.get("rows")
        shape_ok = (
            isinstance(rng, list) and len(rng) == 2 and rng == [block.start, block.end]
            and env.get("width") == block.width
            and isinstance(rows, list) and len(rows) == len(set(rows))
            and isinstance(gram, list) and len(gram) == len(rows)
            and all(isinstance(row, list) and len(row) == len(rows)
                    and all(isinstance(v, int) and not isinstance(v, bool) for v in row)
                    for row in gram)
        )
        if not shape_ok:
            slot.problems.append({"code": BLOCK_RANGE_MISMATCH, "material_id": str(env.get("material_id"))})
            slot.code = BLOCK_RANGE_MISMATCH
            return self._event(INGEST_INVALID, env, code=BLOCK_RANGE_MISMATCH, reason="range or gram shape mismatch")

        # 5) 站点归属。
        station_id = env.get("station_id")
        if block.station_id is not None and station_id is not None and station_id != block.station_id:
            slot.problems.append({"code": BLOCK_STATION_MISMATCH, "material_id": str(env.get("material_id"))})
            slot.code = BLOCK_STATION_MISMATCH
            return self._event(INGEST_INVALID, env, code=BLOCK_STATION_MISMATCH, reason="station does not own block")

        # 6) 过期判定（相对评分/复核的 as_of，而不是墙上时钟）。
        expires = parse_iso(env.get("expires_at")) if env.get("expires_at") else None
        if expires is not None and self.as_of_dt is not None and self.as_of_dt >= expires:
            slot.deliveries.append(env)
            if slot.code is None:
                slot.code = BLOCK_EXPIRED
            return self._event(INGEST_EXPIRED, env, code=BLOCK_EXPIRED, expires_at=env.get("expires_at"))

        # 7) 去重 / 冲突（语义签名）。
        signature = semantic_signature(env)
        if slot.representative is not None:
            if signature == semantic_signature(slot.representative):
                slot.duplicates += 1
                slot.deliveries.append(env)
                # 重送可能带更晚的有效期：合并为同一份资料的最新代表。
                if self._expires_later(env, slot.representative):
                    slot.representative = env
                return self._event(INGEST_DUPLICATE, env, duplicates=slot.duplicates, reason="identical material resubmitted once")
            slot.code = BLOCK_CONFLICT
            if signature not in slot.conflict_signatures:
                slot.conflict_signatures.append(signature)
            if semantic_signature(slot.representative) not in slot.conflict_signatures:
                slot.conflict_signatures.append(semantic_signature(slot.representative))
            slot.deliveries.append(env)
            return self._event(
                INGEST_CONFLICT, env, code=BLOCK_CONFLICT,
                reason="different content for the same versioned block",
            )

        slot.representative = env
        slot.deliveries.append(env)
        # 若此前只有过期/问题记录，新鲜有效资料使块恢复可用（冲突除外）。
        if slot.code in (BLOCK_EXPIRED,):
            slot.code = None
        return self._event(INGEST_ACCEPTED, env, reason="material accepted",
                           padding_rows_removed=padding_removed)

    @staticmethod
    def _strip_padding_rows(env: dict[str, Any], padding_rows: list[Any]) -> int:
        rows = env.get("rows")
        gram = env.get("gram")
        if not isinstance(rows, list) or not isinstance(gram, list):
            return 0
        pad_set = {str(r) for r in padding_rows}
        keep = [i for i, row_id in enumerate(rows) if str(row_id) not in pad_set]
        removed = len(rows) - len(keep)
        if removed:
            env["rows"] = [rows[i] for i in keep]
            env["gram"] = [[gram[i][j] for j in keep] for i in keep]
            # 行集合变化后旧自哈希不再对应载荷：移除，按规范化后的资料摄入。
            env.pop("content_sha256", None)
        return removed

    @staticmethod
    def _expires_later(candidate: Mapping[str, Any], current: Mapping[str, Any]) -> bool:
        a = parse_iso(candidate.get("expires_at")) if candidate.get("expires_at") else None
        b = parse_iso(current.get("expires_at")) if current.get("expires_at") else None
        if a is None:
            return False
        if b is None:
            return True
        return a > b

    # ------------------------------------------------------------------
    def usable_material(self, block_id: str) -> tuple[dict[str, Any] | None, str | None]:
        """返回 ``(可用资料, None)`` 或 ``(None, 不可用码)``。"""
        slot = self._slots.get(block_id)
        if slot is None:
            return None, BLOCK_MISSING
        if slot.code == BLOCK_CONFLICT:
            return None, BLOCK_CONFLICT
        if slot.problems and slot.representative is None:
            return None, slot.problems[0]["code"]
        if slot.representative is None:
            if slot.code:
                return None, slot.code
            return None, BLOCK_MISSING
        return slot.representative, None

    def block_status(self, block_id: str, selected: bool, excluded: bool) -> str:
        if excluded:
            return "excluded"
        if not selected:
            return "not_selected"
        _, code = self.usable_material(block_id)
        return "used" if code is None else code

    def block_status_map(self, selected: tuple[str, ...], excluded: tuple[str, ...]) -> dict[str, str]:
        selected_set = set(selected)
        excluded_set = set(excluded)
        return {
            bid: self.block_status(bid, bid in selected_set, bid in excluded_set)
            for bid in self.registry.block_ids
        }

    def blocking_errors(self, selected: tuple[str, ...]) -> list[dict[str, str]]:
        errors: list[dict[str, str]] = []
        for bid in selected:
            _, code = self.usable_material(bid)
            if code is not None:
                errors.append({"code": code, "block_id": bid, "message": f"selected block {bid!r} is not usable: {code}"})
        return errors

    def stats(self) -> dict[str, Any]:
        return {
            "events": dict(self.counts),
            "duplicates": sum(slot.duplicates for slot in self._slots.values()),
            "blocks_with_material": sum(1 for slot in self._slots.values() if slot.representative is not None),
            "conflicted_blocks": [bid for bid, slot in self._slots.items() if slot.code == BLOCK_CONFLICT],
        }

    def materials(self) -> list[dict[str, Any]]:
        """所有被接受为代表的资料（封存归档用）。"""
        return [slot.representative for slot in self._slots.values() if slot.representative is not None]
