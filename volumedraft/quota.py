"""约束一个类别的批次最小和最大容量。"""

from dataclasses import dataclass

@dataclass(frozen=True)
class Quota:
    group: str
    minimum: int
    maximum: int

    def __post_init__(self):
        if (not isinstance(self.group,str) or not self.group or type(self.minimum) is not int
                or type(self.maximum) is not int or not 0 <= self.minimum <= self.maximum <= 64):
            raise ValueError('invalid quota')
