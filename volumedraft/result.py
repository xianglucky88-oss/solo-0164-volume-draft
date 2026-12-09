"""定义选中名称、行列式、完成状态和访问计数。"""

from dataclasses import dataclass

@dataclass(frozen=True)
class Result:
    names: tuple[str,...]
    value: int
    status: str
    visited: int

def report(batch,positions,value,status,visited):
    return Result(tuple(batch.candidates[i].name for i in sorted(positions)),int(value),status,visited)
