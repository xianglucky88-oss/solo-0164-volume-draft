"""保存一支有序组合搜索的前缀和后缀。"""

from dataclasses import dataclass
from .decomposition import Factor

@dataclass(frozen=True)
class Branch:
    current: Factor
    remaining: tuple[int,...]
