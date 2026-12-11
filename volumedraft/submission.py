"""送标服务的扁平入口（与包内既有扁平模块风格一致）。

实现位于 :mod:`volumedraft.delivery`；本模块仅做同名再导出，
方便 ``from volumedraft.submission import score_batch, review_report``
以及 ``python3 -B -m volumedraft.submission acceptance`` 调用。
"""

from .delivery import (
    DeliveryError,
    MaterialStore,
    Query,
    Registry,
    build_block_material,
    build_report,
    load_archive,
    load_registry,
    normalize_query,
    registry_from_dict,
    review_batch,
    review_report,
    run_acceptance,
    run_scenario,
    score_batch,
    score_query,
    seal_archive,
    verify_archive_seal,
)
from .delivery.cli import main

__all__ = [
    "DeliveryError", "MaterialStore", "Query", "Registry",
    "build_block_material", "build_report", "load_archive", "load_registry",
    "normalize_query", "registry_from_dict", "review_batch", "review_report",
    "run_acceptance", "run_scenario", "score_batch", "score_query",
    "seal_archive", "verify_archive_seal", "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
