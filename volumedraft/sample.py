"""声明训练样本的名称与所属站别。"""

from dataclasses import dataclass

@dataclass(frozen=True)
class Sample:
    name: str
    group: str

    def __post_init__(self):
        if not isinstance(self.name,str) or not self.name:
            raise ValueError('sample name must be a nonempty label')
        if not isinstance(self.group,str) or not self.group:
            raise ValueError('sample group must be a nonempty label')
