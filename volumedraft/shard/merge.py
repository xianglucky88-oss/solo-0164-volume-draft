"""站点分片的跨站合并（与查询参数无关，一次合并反复查询）。

- W：坐标单元 Gram，按类别计数卷积；
- full：可选子集的 r×r Gram 多重集，分块合并；
- member：可选子集的成员级 head 无关矩，跨站拼接；
- 必选候选的向量与各类公开聚合直接求和。
"""

from fractions import Fraction

from .fulltable import merge_gram_tables
from .gramspace import convolve_gram
from .keys import w_key, zero_counts, sum_counts
from .moments import merge_member_tables
from .station import _zero_vector, _zero_matrix, _add_vectors, _add_matrices


def merge_w(left, right, max_size):
    result = {}
    for counts_l, gram_l in left.items():
        for counts_r, gram_r in right.items():
            counts = tuple(a + b for a, b in zip(counts_l, counts_r, strict=True))
            if sum_counts(counts) > max_size:
                continue
            product = convolve_gram(gram_l, gram_r)
            existing = result.get(counts)
            if existing is None:
                result[counts] = dict(product)
            else:
                for key, coef in product.items():
                    existing[key] = existing.get(key, Fraction(0)) + coef
                result[counts] = {k: v for k, v in existing.items() if v}
    return result


def merge_shards(shards, dim, max_size):
    categories = shards[0].categories
    w = {w_key(zero_counts(categories)): {((), ()): Fraction(1)}}
    member, full = {}, {}
    base_w = {((), ()): Fraction(1)}
    required_vectors = ()
    mandatory_members = []
    base_u, base_v = _zero_vector(dim), _zero_vector(dim)
    base_xx = _zero_matrix(dim)
    x_sum = [_zero_vector(dim) for _ in categories]
    yx_sum = [_zero_vector(dim) for _ in categories]
    xx_sum = [_zero_matrix(dim) for _ in categories]
    y2xx_sum = [_zero_matrix(dim) for _ in categories]
    optional_members = [[] for _ in categories]

    for shard in shards:
        w = merge_w(w, shard.w_table, max_size)
        member = (dict(shard.member_table) if not member
                  else merge_member_tables(member, shard.member_table, max_size, dim))
        full = (dict(shard.full_table) if not full
                else merge_gram_tables(full, shard.full_table, max_size, dim))
        base_w = convolve_gram(base_w, shard.required_w)
        required_vectors = required_vectors + shard.required_vectors
        mandatory_members.extend(shard.required_members)
        base_u = _add_vectors(base_u, shard.required_u)
        base_v = _add_vectors(base_v, shard.required_v)
        base_xx = _add_matrices(base_xx, shard.required_xx)
        for c in range(len(categories)):
            x_sum[c] = _add_vectors(x_sum[c], shard.optional_x_sum[c])
            yx_sum[c] = _add_vectors(yx_sum[c], shard.optional_yx_sum[c])
            xx_sum[c] = _add_matrices(xx_sum[c], shard.optional_xx_sum[c])
            y2xx_sum[c] = _add_matrices(y2xx_sum[c], shard.optional_y2xx_sum[c])
            optional_members[c].extend(shard.optional_members[c])

    return {
        'w': w, 'member': member, 'full': full,
        'base_w': base_w, 'required_vectors': required_vectors,
        'mandatory_members': mandatory_members,
        'base_u': base_u, 'base_v': base_v, 'base_xx': base_xx,
        'x_sum': tuple(x_sum), 'yx_sum': tuple(yx_sum), 'xx_sum': tuple(xx_sum),
        'y2xx_sum': tuple(y2xx_sum),
        'optional_members': tuple(tuple(m) for m in optional_members),
    }
