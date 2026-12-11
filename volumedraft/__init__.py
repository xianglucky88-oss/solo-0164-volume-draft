"""向上游模型筛选程序导出批次选择、精确对照及核验接口。"""

from .analyze import summary
from .candidate import Candidate
from .certificate import verify
from .exact import solve
from .exchange import improve
from .greedy import select
from .policy import Policy
from .prepare import prepare
from .quota import Quota
from .reference import exhaustive

# 坐标块分片的送标多样性评分、封存与离线复核服务。
from .delivery import (
    DeliveryError,
    MaterialStore,
    Registry,
    build_block_material,
    build_report,
    load_archive,
    load_registry,
    registry_from_dict,
    review_batch,
    review_report,
    run_acceptance,
    run_scenario,
    score_batch,
    score_query,
    seal_archive,
)

__all__ = [
    "Candidate", "Policy", "Quota", "prepare", "select", "solve", "improve",
    "verify", "summary", "exhaustive",
    # 送标服务
    "DeliveryError", "Registry", "MaterialStore",
    "registry_from_dict", "load_registry", "build_block_material",
    "score_query", "score_batch", "build_report",
    "seal_archive", "load_archive", "review_report", "review_batch",
    "run_scenario", "run_acceptance",
]
