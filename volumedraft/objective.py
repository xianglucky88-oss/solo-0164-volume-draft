"""通过独立整数消元对完整批次计分。"""

from .determinant import bareiss

def score(batch,picked):
    return bareiss(tuple(tuple(batch.matrix[i][j] for j in picked) for i in picked))
