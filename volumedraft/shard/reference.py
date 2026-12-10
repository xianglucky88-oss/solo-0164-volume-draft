"""参考实现：持有完整候选池时的穷举精确计算（独立校验路径）。

生产环境中原始特征与逐条标签留在各站点，本模块仅供测试与验收对照，
直接枚举所有合法名单、用 Bareiss 消元计算行列式体积分值，
再以 Fraction 求分值加权的梯度均值与完整协方差。
"""

from fractions import Fraction
from itertools import combinations

from .pool import (
    FrozenPool, ShardQuery,
    NO_LEGAL_LIST, OK_ZERO_VARIANCE, OK_POSITIVE_VARIANCE, QueryResult,
)


def _rational_determinant(matrix):
    """带分式主元消元的精确行列式（矩阵元素为 Fraction/int）。"""
    rows = [list(row) for row in matrix]
    determinant = Fraction(1)
    for k in range(len(rows)):
        pivot = rows[k][k]
        if pivot == 0:
            return Fraction(0)
        determinant *= pivot
        for i in range(k + 1, len(rows)):
            factor = rows[i][k] / pivot
            for j in range(k + 1, len(rows)):
                rows[i][j] -= factor * rows[k][j]
            rows[i][k] = Fraction(0)
    return determinant


def _gram_determinant(records, ridge):
    """det(λI + Σ q_i² x_i x_iᵀ)，与 volumedraft.gram/objective 同定义。"""
    dim = len(records[0].features)
    matrix = [[Fraction(0) for _ in range(dim)] for _ in range(dim)]
    for j in range(dim):
        matrix[j][j] = ridge
    for record in records:
        scaled = tuple(record.quality * value for value in record.features)
        for a in range(dim):
            for b in range(dim):
                matrix[a][b] += scaled[a] * scaled[b]
    return _rational_determinant(matrix)


def reference_score(records, ridge):
    return _gram_determinant(records, ridge)


def _gradient(records, head):
    """样本等权平均平方损失对无截距线性头的梯度（带因子 2）。"""
    dim = len(head)
    total = [Fraction(0) for _ in range(dim)]
    for record in records:
        prediction = sum(a * b for a, b in zip(head, record.features, strict=True))
        residual = prediction - record.label
        for j in range(dim):
            total[j] += 2 * residual * record.features[j]
    k = len(records)
    return tuple(value / k for value in total)


def reference_moments(records_by_name, pool_meta, query, ridge):
    """枚举完整池的所有合法名单，返回与 run_query 同构的 QueryResult。"""
    categories = pool_meta.categories
    cat_index = {category: j for j, category in enumerate(categories)}
    required = [item.name for item in pool_meta.public if item.status == 'required']
    optional = [item.name for item in pool_meta.public if item.status == 'optional']
    required_set, optional_set = set(required), set(optional)

    needed = query.size - len(required)
    if needed < 0 or needed > len(optional):
        return QueryResult(NO_LEGAL_LIST, None, None, None, 0)
    lowers = [query.bounds[category].minimum for category in categories]
    uppers = [query.bounds[category].maximum for category in categories]

    total_score = Fraction(0)
    first = [Fraction(0) for _ in range(pool_meta.dim)]
    second = [[Fraction(0) for _ in range(pool_meta.dim)]
              for _ in range(pool_meta.dim)]
    legal = 0

    for extra in combinations(optional, needed):
        names = tuple(sorted(required_set | set(extra)))
        counts = [0 for _ in categories]
        for name in names:
            counts[cat_index[records_by_name[name].category]] += 1
        if any(not (lowers[c] <= counts[c] <= uppers[c]) for c in range(len(categories))):
            continue
        chosen = [records_by_name[name] for name in names]
        score = _gram_determinant(chosen, ridge)
        gradient = _gradient(chosen, query.head)
        legal += 1
        total_score += score
        for a in range(pool_meta.dim):
            first[a] += score * gradient[a]
            for b in range(pool_meta.dim):
                second[a][b] += score * gradient[a] * gradient[b]

    if legal == 0 or total_score == 0:
        return QueryResult(NO_LEGAL_LIST, None, None, None, 0)

    dim = pool_meta.dim
    mean = tuple(value / total_score for value in first)
    covariance = tuple(tuple(
        second[a][b] / total_score - mean[a] * mean[b]
        for b in range(dim)) for a in range(dim))
    zero_variance = all(value == 0 for row in covariance for value in row)
    status = OK_ZERO_VARIANCE if zero_variance else OK_POSITIVE_VARIANCE
    return QueryResult(
        status=status, total_score=total_score, gradient_mean=mean,
        covariance=covariance, legal_list_count=legal)
