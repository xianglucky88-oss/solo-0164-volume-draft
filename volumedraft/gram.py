"""建立带正整数对角正则的 Gram 矩阵。"""

from .quality import scale

def gram(candidates,ridge):
    vectors = tuple(map(scale,candidates))
    return tuple(tuple(sum(a*b for a,b in zip(left,right,strict=True)) + (ridge if i==j else 0)
                       for j,right in enumerate(vectors)) for i,left in enumerate(vectors))
