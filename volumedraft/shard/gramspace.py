"""纯系数的对角楔 Gram 单元：转移、卷积与迹。

行列式主子式展开（无交叉项）：

    det(λI + G_L) = Σ_{T⊆L, |T|≤d} λ^{d-|T|} det(G_T)
    det(G_T) = w(T) ‖∧_{i∈T} x_i‖²,  w(T) = ∏_{i∈T} q_i²
             = w(T) Σ_{I:|I|=|T|} det(X_{T,I})²

每个类别计数键 c 保存单元字典：

    M(c)[I,J] = Σ_{T: counts(T)=c} w(T) det(X_{T,I}) det(X_{T,J})

查询端只取迹 Σ_I M[I,I]；非对角单元为逐行 Laplace 转移与跨站
卷积所必需。单元数量只由特征维数 d（坐标集大小）与计数键决定，
与候选条数无关。
"""

from itertools import combinations
from fractions import Fraction


def coordinate_sets(degree, dim):
    return tuple(combinations(range(dim), degree))


def _laplace_sign(index_set, element):
    """element 在有序坐标集中 1 基位置的符号 (-1)^pos。"""
    return 1 if (index_set.index(element) + 1) % 2 == 1 else -1


def extend_gram(gram, row, quality_sq, dim):
    """候选行 x（质量平方 q²）追加到全部行列式子集的 Gram 单元转移。

    gram: dict[(I,J)] -> coef，所有键度一致（空 dict 表示度 0）。
    沿新末行 Laplace 展开。
    """
    if not gram:
        return {((a,), (b,)): quality_sq * row[a] * row[b]
                for a in range(dim) for b in range(dim)
                if row[a] and row[b]}

    new_degree = len(next(iter(gram))[0]) + 1
    new_index = coordinate_sets(new_degree, dim)
    result = {}
    for left in new_index:
        for right in new_index:
            total = Fraction(0)
            for a in left:
                xa = row[a]
                if xa == 0:
                    continue
                rest_left = tuple(v for v in left if v != a)
                sign_a = _laplace_sign(left, a) * (-1 if new_degree % 2 == 0 else 1)
                for b in right:
                    xb = row[b]
                    if xb == 0:
                        continue
                    coef = gram.get((rest_left, tuple(v for v in right if v != b)))
                    if coef is None:
                        continue
                    sign_b = _laplace_sign(right, b) * (-1 if new_degree % 2 == 0 else 1)
                    total += quality_sq * sign_a * sign_b * xa * xb * coef
            if total:
                result[(left, right)] = total
    return result


def interleave_sign(first, second):
    """两个有序、互不相交坐标元组合并时的逆序符号。"""
    inversions = sum(1 for element in second for v in first if v > element)
    return 1 if inversions % 2 == 0 else -1


def convolve_gram(left, right):
    """两个分片 Gram 单元字典的跨站 Cauchy–Binet 卷积。"""
    if not left or not right:
        return {}
    if ((), ()) in left and len(next(iter(left))[0]) == 0:
        base = left[((), ())]
        return {key: base * coef for key, coef in right.items()}
    if ((), ()) in right and len(next(iter(right))[0]) == 0:
        base = right[((), ())]
        return {key: base * coef for key, coef in left.items()}

    result = {}
    for (il, jl), coef_l in left.items():
        for (ir, jr), coef_r in right.items():
            if set(il) & set(ir) or set(jl) & set(jr):
                continue
            key = (tuple(sorted((*il, *ir))), tuple(sorted((*jl, *jr))))
            sign = interleave_sign(il, ir) * interleave_sign(jl, jr)
            result[key] = result.get(key, Fraction(0)) + sign * coef_l * coef_r
    return {key: value for key, value in result.items() if value}


def trace_gram(gram):
    """Σ_I M[I,I]：体积权重的楔平方范数总和。"""
    return sum(coef for (left, right), coef in gram.items() if left == right)
