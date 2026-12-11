"""送标服务（Volume Draft Delivery）。

在旧精确 Gram 体积评分之上，支持坐标块分片部署、冻结参考批（1-4 行）、
成批候选查询、精确倍率、资料封存与离线逐项复核。

公开入口::

    from volumedraft.delivery import (
        Registry, registry_from_dict, load_registry,
        build_block_material, MaterialStore, load_archive, seal_archive,
        normalize_query, score_query, score_batch,
        review_report, review_batch, run_scenario, run_acceptance,
    )

命令行::

    python3 -B -m volumedraft delivery acceptance
    python3 -B -m volumedraft.delivery acceptance
"""

from .acceptance import run_acceptance
from .canonical import canonical_hash, canonical_dumps, parse_ratio, ratio_parts
from .errors import DeliveryError
from .materials import (
    MaterialStore,
    build_block_material,
    load_material_file,
    seal_material,
    verify_material_hash,
)
from .queries import CandidateSpec, Query, normalize_query, normalize_query_list
from .registry import Registry, load_registry, registry_from_dict
from .report import build_report, score_batch, score_query
from .review import review_batch, review_report
from .scenario import run_scenario
from .seal import load_archive, seal_archive, verify_archive_seal, write_archive, write_archive_dir

__all__ = [
    "run_acceptance",
    "canonical_hash",
    "canonical_dumps",
    "parse_ratio",
    "ratio_parts",
    "DeliveryError",
    "MaterialStore",
    "build_block_material",
    "load_material_file",
    "seal_material",
    "verify_material_hash",
    "CandidateSpec",
    "Query",
    "normalize_query",
    "normalize_query_list",
    "Registry",
    "load_registry",
    "registry_from_dict",
    "build_report",
    "score_batch",
    "score_query",
    "review_batch",
    "review_report",
    "run_scenario",
    "load_archive",
    "seal_archive",
    "verify_archive_seal",
    "write_archive",
    "write_archive_dir",
]
