"""声明带正质量、组别及整数特征的候选项。"""

from dataclasses import dataclass

@dataclass(frozen=True)
class Candidate:
    name: str
    group: str
    features: tuple[int,...]
    quality: int = 1

    def __post_init__(self):
        if any(not isinstance(v,str) or not v for v in (self.name,self.group)):
            raise ValueError('candidate name and group must be nonempty')
        if (type(self.features) is not tuple or not 1 <= len(self.features) <= 32
                or any(type(v) is not int or abs(v)>1000 for v in self.features)):
            raise ValueError('invalid integer feature row')
        if type(self.quality) is not int or not 1 <= self.quality <= 1000:
            raise ValueError('invalid candidate quality')
