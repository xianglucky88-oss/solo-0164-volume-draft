"""声明一批的席位、整数正则量和固定选择集合。"""

from dataclasses import dataclass
from .quota import Quota

@dataclass(frozen=True)
class Policy:
    size: int
    ridge: int = 1
    quotas: tuple[Quota,...] = ()
    required: frozenset[str] = frozenset()
    excluded: frozenset[str] = frozenset()

    def __post_init__(self):
        if type(self.size) is not int or not 0 <= self.size <= 64 or type(self.ridge) is not int or not 1 <= self.ridge <= 1000:
            raise ValueError('invalid batch size or ridge')
        if type(self.quotas) is not tuple or any(not isinstance(q,Quota) for q in self.quotas):
            raise ValueError('invalid quota list')
        if len({q.group for q in self.quotas}) != len(self.quotas):
            raise ValueError('duplicate group quota')
        if type(self.required) is not frozenset or type(self.excluded) is not frozenset or self.required & self.excluded:
            raise ValueError('invalid required or excluded candidates')
