"""同版登记信息：版本号、正则（对角正则量 ridge）、冻结参考成员与行质量、坐标块范围。

登记信息是评分端、各站与复核端共享的唯一事实来源。所有条目在构造时
完成与旧精确评分一致的边界校验（正整数质量 1..1000、正则 1..1000）。
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .canonical import canonical_hash
from .errors import DeliveryError

REGISTRY_SCHEMA = "volumedraft.registry/v1"
MAX_QUALITY = 1000
MAX_RIDGE = 1000
MAX_REFERENCE_ROWS = 4
MIN_REFERENCE_ROWS = 1
MAX_COORD_ABS = 1000


@dataclass(frozen=True)
class ReferenceRow:
    id: str
    quality: int = 1


@dataclass(frozen=True)
class BlockRange:
    block_id: str
    start: int
    end: int
    station_id: str | None = None

    @property
    def width(self) -> int:
        return self.end - self.start

    def indices(self) -> tuple[int, ...]:
        return tuple(range(self.start, self.end))


@dataclass(frozen=True)
class Station:
    station_id: str
    blocks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Registry:
    version: str
    ridge: int
    reference: tuple[ReferenceRow, ...]
    blocks: tuple[BlockRange, ...]
    stations: tuple[Station, ...] = ()
    schema: str = REGISTRY_SCHEMA

    # ---- 派生索引 -------------------------------------------------
    @property
    def reference_ids(self) -> tuple[str, ...]:
        return tuple(row.id for row in self.reference)

    @property
    def reference_qualities(self) -> dict[str, int]:
        return {row.id: row.quality for row in self.reference}

    @property
    def block_ids(self) -> tuple[str, ...]:
        return tuple(block.block_id for block in self.blocks)

    @property
    def block_map(self) -> dict[str, BlockRange]:
        return {block.block_id: block for block in self.blocks}

    @property
    def station_map(self) -> dict[str, Station]:
        return {station.station_id: station for station in self.stations}

    def coordinate_indices(self, selected_blocks: Iterable[str] = ()) -> tuple[int, ...]:
        """按登记块顺序返回所选块覆盖的坐标下标（去重、升序）。"""
        result: set[int] = set()
        for block_id in selected_blocks:
            block = self.block_map[block_id]
            result.update(block.indices())
        return tuple(sorted(result))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "version": self.version,
            "ridge": self.ridge,
            "reference": [{"id": row.id, "quality": row.quality} for row in self.reference],
            "blocks": [
                {
                    "block_id": block.block_id,
                    "start": block.start,
                    "end": block.end,
                    **({"station_id": block.station_id} if block.station_id else {}),
                }
                for block in self.blocks
            ],
            "stations": [
                {"station_id": station.station_id, "blocks": list(station.blocks)}
                for station in self.stations
            ],
        }

    def content_hash(self) -> str:
        return canonical_hash(self.to_dict())


def _require_nonempty_str(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DeliveryError(f"{what} must be a nonempty string", "registry_invalid")
    return value


def _positive_int(value: Any, what: str, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeliveryError(f"{what} must be an integer", "registry_invalid")
    if not 1 <= value <= maximum:
        raise DeliveryError(f"{what} must be in [1, {maximum}]", "registry_invalid")
    return value


def registry_from_dict(data: Mapping[str, Any]) -> Registry:
    """从 JSON 字典构造并完整校验同版登记。"""
    if not isinstance(data, Mapping):
        raise DeliveryError("registry must be a JSON object", "registry_invalid")

    version = _require_nonempty_str(data.get("version"), "registry version")
    ridge = _positive_int(data.get("ridge", 1), "ridge (正则)", MAX_RIDGE)

    raw_reference = data.get("reference")
    if not isinstance(raw_reference, list) or not (MIN_REFERENCE_ROWS <= len(raw_reference) <= MAX_REFERENCE_ROWS):
        raise DeliveryError(
            f"frozen reference batch must contain {MIN_REFERENCE_ROWS}-{MAX_REFERENCE_ROWS} rows",
            "registry_invalid",
        )
    reference: list[ReferenceRow] = []
    seen_refs: set[str] = set()
    for index, item in enumerate(raw_reference):
        if not isinstance(item, Mapping):
            raise DeliveryError(f"reference[{index}] must be an object", "registry_invalid")
        rid = _require_nonempty_str(item.get("id"), f"reference[{index}].id")
        if rid in seen_refs:
            raise DeliveryError(f"duplicate reference member {rid!r}", "registry_invalid")
        seen_refs.add(rid)
        quality = _positive_int(item.get("quality", 1), f"reference {rid!r} quality", MAX_QUALITY)
        reference.append(ReferenceRow(rid, quality))

    raw_blocks = data.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        raise DeliveryError("registry must declare at least one coordinate block", "registry_invalid")
    blocks: list[BlockRange] = []
    seen_blocks: set[str] = set()
    intervals: list[tuple[int, int, str]] = []
    for index, item in enumerate(raw_blocks):
        if not isinstance(item, Mapping):
            raise DeliveryError(f"blocks[{index}] must be an object", "registry_invalid")
        bid = _require_nonempty_str(item.get("block_id"), f"blocks[{index}].block_id")
        if bid in seen_blocks:
            raise DeliveryError(f"duplicate coordinate block {bid!r}", "registry_invalid")
        seen_blocks.add(bid)
        start = item.get("start")
        end = item.get("end")
        if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
            raise DeliveryError(f"block {bid!r} range must be integer [start, end)", "registry_invalid")
        if not (0 <= start < end):
            raise DeliveryError(f"block {bid!r} requires 0 <= start < end", "registry_invalid")
        station_id = item.get("station_id")
        if station_id is not None:
            station_id = _require_nonempty_str(station_id, f"block {bid!r}.station_id")
        intervals.append((start, end, bid))
        blocks.append(BlockRange(bid, start, end, station_id))

    # 坐标块互不重叠（半开区间）。
    ordered = sorted(intervals, key=lambda item: (item[0], item[1]))
    for previous, current in zip(ordered, ordered[1:]):
        if current[0] < previous[1]:
            raise DeliveryError(
                f"coordinate blocks overlap: {previous[2]} [{previous[0]},{previous[1]}) "
                f"and {current[2]} [{current[0]},{current[1]})",
                "registry_invalid",
            )

    raw_stations = data.get("stations", ())
    stations: list[Station] = []
    seen_stations: set[str] = set()
    block_owner: dict[str, str] = {}
    for index, item in enumerate(raw_stations or ()):
        if not isinstance(item, Mapping):
            raise DeliveryError(f"stations[{index}] must be an object", "registry_invalid")
        sid = _require_nonempty_str(item.get("station_id"), f"stations[{index}].station_id")
        if sid in seen_stations:
            raise DeliveryError(f"duplicate station {sid!r}", "registry_invalid")
        seen_stations.add(sid)
        raw_block_ids = item.get("blocks", ())
        if not isinstance(raw_block_ids, list) or any(not isinstance(b, str) for b in raw_block_ids):
            raise DeliveryError(f"station {sid!r} blocks must be a list of block ids", "registry_invalid")
        owned: list[str] = []
        for bid in raw_block_ids:
            if bid not in seen_blocks:
                raise DeliveryError(f"station {sid!r} owns unknown block {bid!r}", "registry_invalid")
            if bid in block_owner and block_owner[bid] != sid:
                raise DeliveryError(f"block {bid!r} is owned by two stations", "registry_invalid")
            block_owner[bid] = sid
            owned.append(bid)
        stations.append(Station(sid, tuple(owned)))

    for block in blocks:
        if block.station_id is not None:
            if block.station_id not in seen_stations:
                raise DeliveryError(
                    f"block {block.block_id!r} references unknown station {block.station_id!r}",
                    "registry_invalid",
                )
            if block_owner.get(block.block_id) not in (None, block.station_id):
                raise DeliveryError(f"block {block.block_id!r} station assignment conflicts", "registry_invalid")
        elif block.block_id in block_owner:
            # 块内未写 station_id 时，以站点登记为准补全。
            object.__setattr__(block, "station_id", block_owner[block.block_id])

    return Registry(
        version=version,
        ridge=ridge,
        reference=tuple(reference),
        blocks=tuple(blocks),
        stations=tuple(stations),
        schema=str(data.get("schema", REGISTRY_SCHEMA)),
    )


def load_registry(path: str | Path) -> Registry:
    with Path(path).open("r", encoding="utf-8") as handle:
        return registry_from_dict(json.load(handle))


def validate_coordinate_value(value: Any, *, row_id: str, coordinate: int) -> int:
    """与旧 Candidate 一致的整数特征域（bool 不算整数，绝对值上限 1000）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeliveryError(
            f"coordinate {coordinate} of row {row_id!r} must be an integer",
            "coordinate_invalid",
        )
    if abs(value) > MAX_COORD_ABS:
        raise DeliveryError(
            f"coordinate {coordinate} of row {row_id!r} exceeds |{MAX_COORD_ABS}|",
            "coordinate_invalid",
        )
    return value
