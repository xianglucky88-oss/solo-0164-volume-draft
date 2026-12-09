"""用 Schur 补求一行的确定性边际增益。"""

from fractions import Fraction
from .decomposition import Factor

def extension(batch, factor, index):
    parts = []
    for position, row, pivot in zip(factor.positions,factor.rows,factor.pivots,strict=True):
        adjust = sum(a*b*d for a,b,d in zip(parts,row,factor.pivots))
        parts.append((batch.matrix[index][position]-adjust) / pivot)
    gain = Fraction(batch.matrix[index][index]) - sum(v*v*d for v,d in zip(parts,factor.pivots))
    return tuple(parts), gain

def extend(batch,factor,index):
    row,gain = extension(batch,factor,index)
    return Factor(factor.positions + (index,), factor.rows + (row,), factor.pivots + (gain,),factor.value * gain)
