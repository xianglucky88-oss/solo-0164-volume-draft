"""查询端：对同一冻结池反复指定名单大小、类别配额与无截距线性头。

合并后的分片资料与查询参数无关；每次查询：

1. 公开计数 DP 求每个类别计数键的合法完成方案数与合法名单总数；
2. 体积分值总和 Z 用行列式主子式展开，对每条可选子集 Gram 按
   λ^(d-r)·det(G_T) 加权，并区分含/不含必选候选两条路径；
3. 梯度矩在完整名单级计算：成员多重集里大小恰为可选席位数的条目
   即每份合法名单，用其完整 Gram 求 det、用全体成员的 head 无关
   矩合成梯度均值与完整协方差。

全程 Fraction 精确，区分无合法名单与梯度恰好零波动。
"""

from functools import lru_cache
from fractions import Fraction
from math import comb

from .keys import sum_counts
from .merge import merge_shards
from .pool import (
    FrozenPool, ShardQuery, QueryResult,
    NO_LEGAL_LIST, OK_ZERO_VARIANCE, OK_POSITIVE_VARIANCE,
)


def _outer(left, right):
    return tuple(tuple(a * b for b in right) for a in left)


def _scale_matrix(matrix, factor):
    return tuple(tuple(value * factor for value in row) for row in matrix)


def _scale_vector(vector, factor):
    return tuple(value * factor for value in vector)


def _add_vectors(left, right):
    return tuple(a + b for a, b in zip(left, right, strict=True))


def _add_matrices(left, right):
    return tuple(tuple(a + b for a, b in zip(lrow, rrow, strict=True))
                 for lrow, rrow in zip(left, right, strict=True))


def _zero_vector(dim):
    return tuple(Fraction(0) for _ in range(dim))


def _zero_matrix(dim):
    return tuple(tuple(Fraction(0) for _ in range(dim)) for _ in range(dim))


def residual_count(available, lowers, uppers, target, marked):
    categories = len(available)
    remaining = tuple(available[c] - marked[c] for c in range(categories))
    if any(value < 0 for value in remaining):
        return 0
    floors = tuple(max(0, lowers[c] - marked[c]) for c in range(categories))
    ceilings = tuple(uppers[c] - marked[c] for c in range(categories))
    if any(ceilings[c] < floors[c] for c in range(categories)):
        return 0
    if target < sum(floors) or target > sum(min(remaining[c], ceilings[c])
                                            for c in range(categories)):
        return 0

    @lru_cache(maxsize=None)
    def recurse(index, left):
        if index == categories:
            return 1 if left == 0 else 0
        total = 0
        upper = min(remaining[index], ceilings[index], left)
        for take in range(floors[index], upper + 1):
            total += comb(remaining[index], take) * recurse(index + 1, left - take)
        return total

    return recurse(0, target)


def legal_completion_count(available, required_counts, lowers, uppers, size):
    need = size - sum(required_counts)
    if need < 0:
        return 0
    return residual_count(available, lowers, uppers, need,
                          tuple(0 for _ in available))


def _validate_query(pool, query):
    if len(query.head) != pool.dim:
        raise ValueError('线性头维数与候选特征维数不一致')
    if set(query.bounds) != set(pool.categories):
        raise ValueError('查询配额必须覆盖全部公开类别')
    required_counts = [0 for _ in pool.categories]
    cat_index = {category: j for j, category in enumerate(pool.categories)}
    for item in pool.public:
        if item.status == 'required':
            required_counts[cat_index[item.category]] += 1
    for category, bound in query.bounds.items():
        j = cat_index[category]
        if bound.minimum > bound.maximum or bound.minimum < 0:
            raise ValueError('类别配额非法')
        if required_counts[j] > bound.maximum:
            return None
    if query.size < sum(required_counts):
        return None
    available = [0 for _ in pool.categories]
    for item in pool.public:
        if item.status == 'optional':
            available[cat_index[item.category]] += 1
    return tuple(required_counts), tuple(available)


def _gram_degree(gram):
    """Gram 单元字典的统一阶数；空字典/度 0 返回 0。"""
    if not gram:
        return 0
    return len(next(iter(gram))[0])


def _convolve(base_w, gram):
    from .gramspace import convolve_gram
    return convolve_gram(base_w, gram)


def _base_gram_matrix(merged, dim):
    """从必选基坐标单元重建必选候选的 d×d Gram（度 1 单元即 Gram 元素）。"""
    base = _zero_matrix(dim)
    base_w = merged['base_w']
    for (left, right), coef in base_w.items():
        if len(left) == 1 and len(right) == 1:
            rows = [list(row) for row in base]
            rows[left[0]][right[0]] += coef
            base = tuple(tuple(row) for row in rows)
    return base


def _regularized_determinant(gram, ridge, dim):
    from .fulldet import inverse_and_determinant
    regularized = tuple(
        tuple(gram[a][b] + (ridge if a == b else 0) for b in range(dim))
        for a in range(dim))
    _inverse, determinant = inverse_and_determinant(regularized, dim)
    return determinant


def run_query(pool, query, merged=None):
    if not isinstance(pool, FrozenPool) or not isinstance(query, ShardQuery):
        raise ValueError('需要 FrozenPool 与 ShardQuery')
    validated = _validate_query(pool, query)
    if validated is None:
        return _no_legal(pool)
    required_counts, available = validated
    lowers = tuple(query.bounds[c].minimum for c in pool.categories)
    uppers = tuple(query.bounds[c].maximum for c in pool.categories)

    merged = merged or merge_shards(
        pool.shards, pool.dim, max(s.max_size for s in pool.shards))
    dim, ridge, head, k = pool.dim, pool.ridge, query.head, query.size
    optional_seats = k - sum(required_counts)

    legal = legal_completion_count(available, required_counts, lowers, uppers, k)
    if legal == 0:
        return _no_legal(pool)

    # ---- Z：行列式主子式展开。对每条可选子集 T 分别累加：
    #   (a) 不含必选的子集 T：rank=picked，Gram 为可选 T 自身；
    #   (b) 含全部必选的子集 M∪T：rank=base_degree+picked，Gram 分块合并。
    # 空 T 时 (a) 给出空子集项 1，(b) 给出纯必选子式。----
    total_score = Fraction(0)
    base_w = merged['base_w']
    base_degree = _gram_degree(base_w)
    required_vectors = merged['required_vectors']
    from .fulldet import bareiss_determinant
    from .fulltable import merge_with_seed, _gram_from_vectors
    for counts, items in merged['full'].items():
        picked = sum_counts(counts)
        count = residual_count(available, lowers, uppers,
                               optional_seats - picked, counts)
        if count == 0:
            continue
        # (a) 不含必选：rank = picked。
        if picked <= dim:
            lambda_a = ridge ** (dim - picked)
            for gram, vectors in items:
                total_score += (Fraction(count) * lambda_a
                                * bareiss_determinant(gram))
        # (b) 含必选：rank = base_degree + picked；无必选时跳过避免重复。
        rank_b = base_degree + picked
        if base_degree > 0 and 0 < rank_b <= dim:
            lambda_b = ridge ** (dim - rank_b)
            for gram, vectors in items:
                full_gram = merge_with_seed((gram, vectors), required_vectors)
                total_score += (Fraction(count) * lambda_b
                                * bareiss_determinant(full_gram))
    if total_score == 0:
        return _no_legal(pool)

    # ---- 梯度矩（完整名单级；公共因子 2/k 最后统一加）。----
    # 成员表中 picked==可选席位 的条目即每份完整可选名单；逐条用其
    # 完整 Gram（必选 + 可选）求 det，用全体成员求梯度，与参考同构。
    mandatory_members = merged['mandatory_members']
    first = _zero_vector(dim)
    second = _zero_matrix(dim)
    cat_index = {c: j for j, c in enumerate(pool.categories)}
    seen_lists = 0
    for counts, items in merged['member'].items():
        if sum_counts(counts) != optional_seats:
            continue
        if any(not (lowers[c] - required_counts[c] <= counts[c]
                     <= uppers[c] - required_counts[c])
               for c in range(len(pool.categories))):
            # 含必选后的总配额校验。
            total_counts = tuple(counts[c] + required_counts[c]
                                 for c in range(len(pool.categories)))
            if any(not (lowers[c] <= total_counts[c] <= uppers[c])
                   for c in range(len(pool.categories))):
                continue
        for gram, vectors, sx, syx, sxx, members in items:
            full_gram = merge_with_seed((gram, vectors), required_vectors)
            score = _regularized_determinant(
                full_gram, ridge, len(full_gram))
            all_members = mandatory_members + members
            h_sum = _sum_h(all_members, head, dim)
            seen_lists += 1
            first = _add_vectors(first, _scale_vector(h_sum, score))
            second = _add_matrices(second,
                                   _scale_matrix(_outer(h_sum, h_sum), score))

    factor = Fraction(2, k)
    mean = _scale_vector(first, factor / total_score)
    second_moment = _scale_matrix(second, factor * factor / total_score)
    covariance = _add_matrices(
        second_moment, _scale_matrix(_outer(mean, mean), -1))
    zero_variance = all(value == 0 for row in covariance for value in row)
    status = OK_ZERO_VARIANCE if zero_variance else OK_POSITIVE_VARIANCE
    return QueryResult(
        status=status, total_score=total_score, gradient_mean=mean,
        covariance=covariance, legal_list_count=legal,
        reused_shards=tuple(s.station_id for s in pool.shards))


def _sum_h(members, head, dim):
    """Σ_i h_i，h_i=(wᵀx_i)x_i−y_i x_i；members 为 (x, yx, xx) 列表。"""
    total = _zero_vector(dim)
    for x, yx, _xx in members:
        wx = sum(a * b for a, b in zip(head, x, strict=True))
        h = _add_vectors(_scale_vector(x, wx), tuple(-v for v in yx))
        total = _add_vectors(total, h)
    return total


def _no_legal(pool):
    return QueryResult(NO_LEGAL_LIST, None, None, None, 0,
                       tuple(s.station_id for s in pool.shards))
