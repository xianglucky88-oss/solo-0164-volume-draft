"""可选子集的成员级 head 无关聚合（矩在完整名单级计算）。

梯度矩的 det 权重属于完整名单 L、梯度是 L 全体成员的函数，因此
标记不能挂在行列式子集 T 上。本表对每个可选子集 T 保存其成员的
head 无关聚合：

- SX = Σ_{i∈T} x_i，SYX = Σ y_i x_i，SXX = Σ x_i x_iᵀ；
- 每类计数仍为键，配合残差计数可枚举到完整名单。

查询端把必选成员的聚合并入后，用给定 head 合成名单级
Σh_i=(wᵀSX)SX−SYX，二阶矩由逐候选 h_i h_jᵀ 的闭合聚合给出。
"""

from fractions import Fraction

from .fulltable import _append_candidate
from .keys import w_key, add_counts, sum_counts, zero_counts


def _zero_vector(dim):
    return tuple(Fraction(0) for _ in range(dim))


def _zero_matrix(dim):
    return tuple(tuple(Fraction(0) for _ in range(dim)) for _ in range(dim))


def _outer(left, right):
    return tuple(tuple(a * b for b in right) for a in left)


def _add_vectors(left, right):
    return tuple(a + b for a, b in zip(left, right, strict=True))


def _add_matrices(left, right):
    return tuple(tuple(a + b for a, b in zip(lrow, rrow, strict=True))
                 for lrow, rrow in zip(left, right, strict=True))


def build_member_table(records, category_index, max_size, dim):
    """dict[计数键] -> list[(gram, vectors, SX, SYX, SXX,
                              list[(x_i, yx_i, xx_i)])]。

    逐候选三元组保留到成员列表，供二阶矩逐对合成；列表长度即子集大小。
    """
    zero = zero_counts(sorted(category_index))
    table = {w_key(zero): [((), (), _zero_vector(dim), _zero_vector(dim),
                           _zero_matrix(dim), [])]}
    for record in records:
        x, y = record.features, record.label
        cat = category_index[record.category]
        vector = tuple(record.quality * value for value in x)
        yx = tuple(y * value for value in x)
        xx = _outer(x, x)
        next_table = {key: list(items) for key, items in table.items()}
        for counts, items in table.items():
            if sum_counts(counts) >= max_size:
                continue
            key = w_key(add_counts(counts, cat))
            bucket = next_table.setdefault(key, [])
            for gram, vectors, sx, syx, sxx, members in items:
                new_gram, new_vectors = _append_candidate(gram, vectors, vector)
                bucket.append((
                    new_gram, new_vectors,
                    _add_vectors(sx, x), _add_vectors(syx, yx),
                    _add_matrices(sxx, xx), members + [(tuple(x), yx, xx)]))
        table = {key: items for key, items in next_table.items() if items}
    return table


def merge_member_tables(left, right, max_size, dim):
    """跨站合并成员表：Gram 分块，成员聚合与逐候选列表拼接。"""
    from .fulltable import _block_merge
    result = {}
    for counts_l, items_l in left.items():
        for counts_r, items_r in right.items():
            counts = tuple(a + b for a, b in zip(counts_l, counts_r, strict=True))
            if sum_counts(counts) > max_size:
                continue
            bucket = result.setdefault(counts, [])
            for gram_l, vec_l, sxl, syxl, sxxl, mem_l in items_l:
                for gram_r, vec_r, sxr, syxr, sxxr, mem_r in items_r:
                    gram, vectors = _block_merge(gram_l, vec_l, gram_r, vec_r)
                    bucket.append((
                        gram, vectors,
                        _add_vectors(sxl, sxr), _add_vectors(syxl, syxr),
                        _add_matrices(sxxl, sxxr), mem_l + mem_r))
    return {key: items for key, items in result.items() if items}
