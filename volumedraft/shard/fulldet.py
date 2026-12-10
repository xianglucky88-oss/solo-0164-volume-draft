"""d×d Gram 矩阵的精确行列式、逆与秩一更新（全部 Fraction）。"""

from fractions import Fraction


def dot(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True))


def matvec(matrix, vector):
    return tuple(dot(row, vector) for row in matrix)


def outer(left, right):
    return tuple(tuple(a * b for b in right) for a in left)


def add_matrices(left, right):
    return tuple(tuple(a + b for a, b in zip(lrow, rrow, strict=True))
                 for lrow, rrow in zip(left, right, strict=True))


def scale_matrix(matrix, factor):
    return tuple(tuple(value * factor for value in row) for row in matrix)


def gram_matrix(records, dim):
    """由候选（含质量）构建 d×d Gram：Σ q_i² x_i x_iᵀ。"""
    matrix = [[Fraction(0) for _ in range(dim)] for _ in range(dim)]
    for record in records:
        qx = tuple(record.quality * value for value in record.features)
        block = outer(qx, qx)
        for a in range(dim):
            for b in range(dim):
                matrix[a][b] += block[a][b]
    return tuple(tuple(row) for row in matrix)


def bareiss_determinant(matrix):
    """无分数消元的精确行列式，支持奇异、Fraction 元素与 0×0 空矩阵。"""
    rows = [list(row) for row in matrix]
    size = len(rows)
    if size == 0:
        return Fraction(1)
    previous = Fraction(1)
    sign = 1
    for k in range(size - 1):
        pivot_index = next((r for r in range(k, size) if rows[r][k] != 0), None)
        if pivot_index is None:
            return Fraction(0)
        if pivot_index != k:
            rows[k], rows[pivot_index] = rows[pivot_index], rows[k]
            sign = -sign
        pivot = rows[k][k]
        for i in range(k + 1, size):
            for j in range(k + 1, size):
                rows[i][j] = (rows[i][j] * pivot - rows[i][k] * rows[k][j]) / previous
        previous = pivot
    return sign * rows[-1][-1]


def inverse_and_determinant(matrix, dim):
    """Gauss–Jordan 求逆与行列式；奇异返回 (None, det)。"""
    aug = [list(row) + [Fraction(1 if j == i else 0) for j in range(dim)]
           for i, row in enumerate(matrix)]
    determinant = Fraction(1)
    for col in range(dim):
        pivot_row = next((r for r in range(col, dim) if aug[r][col] != 0), None)
        if pivot_row is None:
            return None, bareiss_determinant(matrix)
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
            determinant = -determinant
        pivot = aug[col][col]
        determinant *= pivot
        aug[col] = [value / pivot for value in aug[col]]
        for r in range(dim):
            if r == col:
                continue
            factor = aug[r][col]
            if factor:
                aug[r] = [a - factor * b for a, b in zip(aug[r], aug[col], strict=True)]
    return tuple(tuple(row[dim:]) for row in aug), determinant


def rank_one_update(determinant, inverse, row, quality_sq, dim):
    """加边 G → G + q² x xᵀ 的 det 与逆（Sherman–Morrison）。"""
    u = tuple(quality_sq * value for value in row)
    inv_u = matvec(inverse, u)
    u_inv_u = dot(u, inv_u)
    new_determinant = determinant * (1 + u_inv_u)
    new_inverse = add_matrices(
        inverse, scale_matrix(outer(inv_u, inv_u), -1 / (1 + u_inv_u)))
    return new_determinant, new_inverse
