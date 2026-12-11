"""一站式逻辑批场景：登记 + 查询 + 各站原始坐标/交付物 -> 归档、报告、复核。

场景字典两种资料来源可并存：

- ``materials``：已经构造好的各站交付信封（模拟回包）；
- ``stations``：``{station_id: {block_id: {row_id: [坐标切片...]}}}``，
  由本模块以“站内角色”调用 :func:`build_block_material` 生成块资料，
  原始坐标不会离开构造过程（只产出块 Gram 资料）。

该入口也是“改变划片、填充、回包和查询次序后与集中精确评分一致”的
等价性演练底座。
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

from .materials import build_block_material
from .registry import Registry, registry_from_dict
from .report import score_batch
from .review import review_batch
from .seal import seal_archive


def build_materials_from_stations(
    registry: Registry,
    stations: Mapping[str, Any],
    *,
    as_of: str | None = None,
    include_padding: bool = False,
) -> list[dict[str, Any]]:
    """按站/块从原始坐标切片生成封存块资料。"""
    materials: list[dict[str, Any]] = []
    for station_id, blocks in stations.items():
        if not isinstance(blocks, Mapping):
            continue
        for block_id, rows_coords in blocks.items():
            if block_id not in registry.block_map:
                raise ValueError(f"station {station_id!r} reports unknown block {block_id!r}")
            if not isinstance(rows_coords, Mapping):
                raise ValueError(f"station {station_id!r} block {block_id!r} coordinates must be an object")
            envelope = build_block_material(
                registry,
                block_id,
                rows_coords,
                station_id=station_id,
                expires_at=as_of and _future(as_of),
            )
            materials.append(envelope)
    if include_padding:
        materials.append(_padding_envelope(registry))
    return materials


def _future(as_of: str) -> str:
    # 场景默认资料在 as_of 之后仍有效：给一个足够晚的到期时间。
    return "2099-01-01T00:00:00Z"


def _padding_envelope(registry: Registry) -> dict[str, Any]:
    return {
        "schema": "volumedraft.block-material/v1",
        "version": registry.version,
        "material_id": "mat-padding-filler",
        "station_id": "station-padding",
        "block_id": registry.blocks[0].block_id,
        "range": [registry.blocks[0].start, registry.blocks[0].end],
        "width": registry.blocks[0].width,
        "rows": ["__padding__"],
        "gram": [[0]],
        "padding": True,
        "kind": "padding",
        "expires_at": "2099-01-01T00:00:00Z",
    }


def run_scenario(scenario: Mapping[str, Any], *, hmac_key: str | bytes | None = None) -> dict[str, Any]:
    """执行完整送标-封存-评分-离线复核流水线，返回三件套结果。"""
    registry = registry_from_dict(scenario["registry"])
    as_of = scenario.get("as_of")

    materials: list[dict[str, Any]] = []
    if isinstance(scenario.get("materials"), list):
        materials.extend(copy.deepcopy(item) for item in scenario["materials"] if isinstance(item, Mapping))
    if isinstance(scenario.get("stations"), Mapping):
        materials.extend(build_materials_from_stations(registry, scenario["stations"], as_of=as_of))

    archive = seal_archive(materials, registry.version, hmac_key=hmac_key)
    batch_doc = score_batch(
        registry,
        scenario.get("queries", []),
        archive,
        as_of=as_of,
        batch_id=scenario.get("batch_id"),
    )
    review_doc = review_batch(
        batch_doc,
        scenario.get("queries", []),
        registry,
        archive,
        as_of=as_of,
        hmac_key=hmac_key,
    )
    return {"archive": archive, "reports": batch_doc, "review": review_doc}
