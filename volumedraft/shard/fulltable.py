"""候选子集的 r×r Gram 多重集（按实际子集大小，不做 d 维零填充）。

每个类别计数键保存该可选计数下所有子集 T 的 Gram 矩阵
G_T[i,j]=q_i q_j x_iᵀx_j（r×r，r=|T|，Fraction）。跨站合并时两个
子集的 Gram 构成并集的分块 Gram：

    [ G_L   G_LR ]
    [ G_RL  G_R  ]

故还需保存各子集的质量加权特征向量以计算跨站内积。查询端加入
必选种子后用 Bareiss 精确求 det(G_Tfull)，配合 λ^(d-|Tfull|)
得到行列式主子式展开的每一项。键只含逐类别计数，矩阵规模只由
子集大小（≤最大名单大小）决定，与候选总条数无关。
"""

from fractions import Fraction

from .fulldet import add_matrices, outer, bareiss_determinant
from .keys import w_key, add_counts, sum_counts, zero_counts


def _dot(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True))


def _scaled(record):
    return tuple(record.quality * value for value in record.features)


def build_gram_table(records, category_index, max_size, dim):
    """dict[计数键] -> list[(gram, vectors)]，每子集一条（多重集）。

    gram：r×r 子集 Gram；vectors：该子集各候选的质量加权特征向量，
    供跨站合并计算跨站内积。
    """
    zero = zero_counts(sorted(category_index))
    table = {w_key(zero): [(_empty_square(), ())]}
    for record in records:
        cat = category_index[record.category]
        vector = _scaled(record)
        next_table = {key: list(items) for key, items in table.items()}
        for counts, items in table.items():
            if sum_counts(counts) >= max_size:
                continue
            key = w_key(add_counts(counts, cat))
            bucket = next_table.setdefault(key, [])
            for gram, vectors in items:
                bucket.append(_append_candidate(gram, vectors, vector))
        table = {key: items for key, items in next_table.items() if items}
    return table


def _empty_square():
    return ()


def _append_candidate(gram, vectors, vector):
    """把候选向量 v 追加到子集 Gram：新增行列由内积构成。"""
    r = len(vectors)
    if r == 0:
        return ((_dot(vector, vector),),), (vector,)
    new_row = tuple(_dot(old, vector) for old in vectors) + (_dot(vector, vector),)
    new_gram = tuple(row + (new_row[j],) for j, row in enumerate(gram)) + (new_row,)
    return new_gram, (*vectors, vector)


def merge_gram_tables(left, right, max_size, dim):
    """跨站合并两个子集 Gram 多重集，构造并集的分块 Gram。"""
    result = {}
    for counts_l, items_l in left.items():
        for counts_r, items_r in right.items():
            counts = tuple(a + b for a, b in zip(counts_l, counts_r, strict=True))
            if sum_counts(counts) > max_size:
                continue
            bucket = result.setdefault(counts, [])
            for gram_l, vec_l in items_l:
                for gram_r, vec_r in items_r:
                    bucket.append(_block_merge(gram_l, vec_l, gram_r, vec_r))
    return {key: items for key, items in result.items() if items}


def _block_merge(gram_l, vec_l, gram_r, vec_r):
    rl, rr = len(vec_l), len(vec_r)
    if rl == 0:
        return gram_r, vec_r
    if rr == 0:
        return gram_l, vec_l
    cross = tuple(tuple(_dot(a, b) for b in vec_r) for a in vec_l)
    top = tuple(gram_l[i] + cross[i] for i in range(rl))
    bottom = tuple(tuple(cross[i][j] for i in range(rl)) + gram_r[j]
                   for j in range(rr))
    return top + bottom, (*vec_l, *vec_r)


def merge_with_seed(item, required_vectors):
    """把必选候选向量（质量加权）作为前部分块并入子集 Gram。

    item=(gram, vectors) 为可选子集；必选 Gram 由 required_vectors
    即时构造，再用分块合并得到完整名单子集的方阵 Gram。
    """
    if not required_vectors:
        return item[0]
    required_gram = _gram_from_vectors(required_vectors)
    merged_gram, _ = _block_merge(required_gram, required_vectors, *item)
    return merged_gram


def _gram_from_vectors(vectors):
    size = len(vectors)
    return tuple(tuple(_dot(vectors[i], vectors[j]) for j in range(size))
                 for i in range(size))
