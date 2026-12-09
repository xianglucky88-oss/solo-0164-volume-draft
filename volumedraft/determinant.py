"""用无分数消元计算整数正定矩阵的行列式。"""

def bareiss(matrix):
    if not matrix:
        return 1
    rows = [list(row) for row in matrix]
    previous = 1
    for k in range(len(rows)-1):
        pivot = rows[k][k]
        for i in range(k+1,len(rows)):
            for j in range(k+1,len(rows)):
                rows[i][j] = (rows[i][j]*pivot - rows[i][k]*rows[k][j]) // previous
        previous = pivot
    return rows[-1][-1]
