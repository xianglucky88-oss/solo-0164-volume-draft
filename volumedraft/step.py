"""声明分步训练中一步的席位、站内上下限、强制与禁选名单及步长。"""

from dataclasses import dataclass
from fractions import Fraction

from .material import rate
from .quota import Quota

@dataclass(frozen=True)
class Step:
    size: int
    quotas: tuple[Quota,...] = ()
    required: frozenset[str] = frozenset()
    excluded: frozenset[str] = frozenset()
    rate: Fraction = Fraction(1)

    def __post_init__(self):
        if type(self.size) is not int or not 0 <= self.size <= 64:
            raise ValueError('invalid step size')
        if type(self.quotas) is not tuple or any(not isinstance(q,Quota) for q in self.quotas):
            raise ValueError('invalid step quotas')
        if len({q.group for q in self.quotas}) != len(self.quotas):
            raise ValueError('duplicate step quota')
        if type(self.required) is not frozenset or type(self.excluded) is not frozenset:
            raise ValueError('invalid required or excluded candidates')
        if self.required & self.excluded:
            raise ValueError('required and excluded candidates overlap')
        if any(not isinstance(name,str) or not name for name in self.required | self.excluded):
            raise ValueError('required and excluded names must be nonempty')
        try:
            step_rate = rate(self.rate)
        except ValueError:
            raise ValueError('invalid descent rate') from None
        object.__setattr__(self,'rate',step_rate)
