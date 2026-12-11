"""精确体积倍率内核。

分布式路径把各站的块 Gram 贡献相加，再按同版登记施加行质量与对角正则，
最后复用旧精确评分的无分数 Bareiss 整数消元求行列式。

集中式对照路径 ``centralized_report_values`` 直接用旧入口
:func:`volumedraft.gram.gram` + :func:`volumedraft.determinant.bareiss`
对“投影到所选坐标块”的完整特征行计分，作为划片/回包等价性的裁判。
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Mapping, Sequence

from ..candidate import Candidate
from ..determinant import bareiss
from ..gram import gram
from .canonical import ratio_parts
from .errors import ROW_MISSING
from .materials import MaterialStore
from .queries import Query
from .registry import Registry


def _det(matrix: Sequence[Sequence[int]]) -> int:
    return bareiss(tuple(tuple(row) for row in matrix))


def combined_raw_gram(
    row_ids: Sequence[str],
    materials: Sequence[Mapping[str, Any]],
) -> list[list[int]]:
    """把所选块的原始 Gram 贡献按统一行序相加。

    每份块资料可能包含同批其他查询的行（多出的行忽略）；但本查询宇宙中的
    每个行都必须出现在每份所选块资料里，否则抛出 ``ROW_MISSING``。
    """
    size = len(row_ids)
    universe = list(row_ids)
    combined = [[0] * size for _ in range(size)]
    for material in materials:
        mrows = list(material["rows"])
        mgram = material["gram"]
        mpos = {row_id: i for i, row_id in enumerate(mrows)}
        missing = [rid for rid in universe if rid not in mpos]
        if missing:
            raise KeyError(
                f"row {missing[0]!r} missing from block {material.get('block_id')!r} material "
                f"(missing={missing})"
            )
        for i, left in enumerate(universe):
            mi = mpos[left]
            source_row = mgram[mi]
            for j, right in enumerate(universe):
                combined[i][j] += int(source_row[mpos[right]])
    return combined


def weighted_regularized_matrix(
    row_ids: Sequence[str],
    raw_gram: Sequence[Sequence[int]],
    qualities: Mapping[str, int],
    ridge: int,
) -> list[list[int]]:
    """``A[i][j] = q_i q_j G[i][j] + ridge * [i == j]``，与旧 gram 完全同式。"""
    size = len(row_ids)
    matrix = [[0] * size for _ in range(size)]
    for i, left in enumerate(row_ids):
        qi = qualities[left]
        for j, right in enumerate(row_ids):
            matrix[i][j] = qi * qualities[right] * int(raw_gram[i][j])
        matrix[i][i] += ridge
    return matrix


def principal_det(matrix: Sequence[Sequence[int]], picked: Sequence[int]) -> int:
    if not picked:
        # 旧精确评分的空批口径：空主子矩阵行列式为 1。
        return 1
    return _det([[matrix[i][j] for j in picked] for i in picked])


def rank_candidate_ids(ratios: Mapping[str, Fraction]) -> list[str]:
    """按精确倍率降序、同分时候选 id 字典序（沿用旧 ranking 的名字 tie-break）。"""
    return sorted(ratios, key=lambda cid: (-ratios[cid], cid))


def compute_query_values(
    registry: Registry,
    query: Query,
    store: MaterialStore,
) -> dict[str, Any]:
    """计算一条查询的全部精确数值。调用前须确认块均可用。"""
    materials: list[dict[str, Any]] = []
    for block_id in query.selected_blocks:
        material, code = store.usable_material(block_id)
        if material is None:
            raise RuntimeError(f"block {block_id!r} unavailable: {code}")
        materials.append(material)

    reference_ids = query.reference_ids
    candidate_ids = tuple(spec.id for spec in query.candidates)
    # 矩阵行序：冻结参考批（登记顺序）在前，候选按查询次序在后。
    row_ids = tuple(reference_ids) + candidate_ids
    qualities: dict[str, int] = dict(registry.reference_qualities)
    for spec in query.candidates:
        qualities[spec.id] = spec.quality

    try:
        raw_gram = combined_raw_gram(row_ids, materials)
    except KeyError as exc:
        from .errors import DeliveryError

        raise DeliveryError(str(exc), ROW_MISSING) from exc

    matrix = weighted_regularized_matrix(row_ids, raw_gram, qualities, registry.ridge)
    ref_positions = tuple(range(len(reference_ids)))
    candidate_offset = len(reference_ids)

    base_score = principal_det(matrix, ref_positions)

    excluded_set = set(query.exclude_refs)
    reduced_ref_positions = tuple(
        i for i, rid in enumerate(reference_ids) if rid not in excluded_set
    )
    reduced_base_score = principal_det(matrix, reduced_ref_positions)

    items: list[dict[str, Any]] = []
    primary_ratios: dict[str, Fraction] = {}
    reduced_ratios: dict[str, Fraction] = {}

    for offset, spec in enumerate(query.candidates):
        cpos = candidate_offset + offset
        add_positions = ref_positions + (cpos,)
        reduced_add_positions = reduced_ref_positions + (cpos,)

        add_score = principal_det(matrix, add_positions)
        add_ratio = Fraction(add_score, base_score)
        reduced_add_score = principal_det(matrix, reduced_add_positions)
        reduced_add_ratio = Fraction(reduced_add_score, reduced_base_score)

        primary_ratios[spec.id] = add_ratio
        reduced_ratios[spec.id] = reduced_add_ratio

        items.append(
            {
                "candidate_id": spec.id,
                "candidate_quality": spec.quality,
                "reference_score": base_score,
                "add_score": add_score,
                "add_ratio": ratio_parts(add_ratio),
                "excluded_refs": list(query.exclude_refs),
                "reduced_reference_score": reduced_base_score,
                "reduced_add_score": reduced_add_score,
                "reduced_add_ratio": ratio_parts(reduced_add_ratio),
            }
        )

    ranking = rank_candidate_ids(primary_ratios)
    reduced_ranking = rank_candidate_ids(reduced_ratios)
    ranks = {cid: position + 1 for position, cid in enumerate(ranking)}
    reduced_ranks = {cid: position + 1 for position, cid in enumerate(reduced_ranking)}
    for item in items:
        item["rank"] = ranks[item["candidate_id"]]
        item["reduced_rank"] = reduced_ranks[item["candidate_id"]]

    return {
        "items": items,
        "ranking": ranking,
        "reduced_ranking": reduced_ranking,
        "reference_score": base_score,
        "reduced_reference_score": reduced_base_score,
        "matrix": matrix,
        "row_ids": row_ids,
    }


def centralized_query_values(
    registry: Registry,
    query: Query,
    coordinates: Mapping[str, Sequence[int]],
) -> dict[str, Any]:
    """集中式精确评分裁判：完整（投影后）特征行走旧评分入口。

    ``coordinates`` 给出每个行 id 在全部登记坐标上的原始整数向量。
    所选块覆盖的坐标下标构成投影；随后构造旧 ``Candidate`` 并调用
    ``gram`` + ``bareiss``，返回与分布式路径同构的数值字典。
    """
    coord_indices = registry.coordinate_indices(query.selected_blocks)
    if not coord_indices:
        # 零坐标投影：旧 Candidate 不接受空特征行；此处直接用正则对角矩阵，
        # 与分布式内核的数学口径保持一致（ridge 对角、无内积项）。
        projected = {rid: () for rid in query.reference_ids + tuple(s.id for s in query.candidates)}
        ridge_only = True
    else:
        projected = {
            rid: tuple(int(coordinates[rid][index]) for index in coord_indices)
            for rid in query.reference_ids + tuple(s.id for s in query.candidates)
        }
        ridge_only = False

    qualities = dict(registry.reference_qualities)
    for spec in query.candidates:
        qualities[spec.id] = spec.quality

    row_ids = query.reference_ids + tuple(s.id for s in query.candidates)
    if ridge_only:
        matrix = [[registry.ridge if i == j else 0 for j in range(len(row_ids))] for i in range(len(row_ids))]
    else:
        rows = [
            Candidate(rid, "delivery", projected[rid], qualities[rid])
            for rid in row_ids
        ]
        gram_matrix = gram(rows, registry.ridge)
        matrix = [list(row) for row in gram_matrix]

    ref_positions = tuple(range(len(query.reference_ids)))
    base_score = principal_det(matrix, ref_positions)
    excluded_set = set(query.exclude_refs)
    reduced_ref_positions = tuple(i for i, rid in enumerate(query.reference_ids) if rid not in excluded_set)
    reduced_base_score = principal_det(matrix, reduced_ref_positions)

    items: list[dict[str, Any]] = []
    primary: dict[str, Fraction] = {}
    reduced_primary: dict[str, Fraction] = {}
    for offset, spec in enumerate(query.candidates):
        cpos = len(query.reference_ids) + offset
        add_score = principal_det(matrix, ref_positions + (cpos,))
        add_ratio = Fraction(add_score, base_score)
        reduced_add_score = principal_det(matrix, reduced_ref_positions + (cpos,))
        reduced_add_ratio = Fraction(reduced_add_score, reduced_base_score)
        primary[spec.id] = add_ratio
        reduced_primary[spec.id] = reduced_add_ratio
        items.append(
            {
                "candidate_id": spec.id,
                "reference_score": base_score,
                "add_score": add_score,
                "add_ratio": ratio_parts(add_ratio),
                "reduced_reference_score": reduced_base_score,
                "reduced_add_score": reduced_add_score,
                "reduced_add_ratio": ratio_parts(reduced_add_ratio),
            }
        )
    ranking = rank_candidate_ids(primary)
    reduced_ranking = rank_candidate_ids(reduced_primary)
    for item in items:
        item["rank"] = ranking.index(item["candidate_id"]) + 1
        item["reduced_rank"] = reduced_ranking.index(item["candidate_id"]) + 1
    return {"items": items, "ranking": ranking, "reduced_ranking": reduced_ranking}
