"""持有一个已选子集的精确 LDL 分解。"""

from dataclasses import dataclass
from fractions import Fraction

@dataclass(frozen=True)
class Factor:
    positions: tuple[int,...] = ()
    rows: tuple[tuple[Fraction,...],...] = ()
    pivots: tuple[Fraction,...] = ()
    value: Fraction = Fraction(1)
