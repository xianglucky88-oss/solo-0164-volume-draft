"""定义一次选择所需的稳定坐标、矩阵及可用池。"""

from dataclasses import dataclass
from .candidate import Candidate
from .policy import Policy

@dataclass(frozen=True)
class Prepared:
    candidates: tuple[Candidate,...]
    policy: Policy
    matrix: tuple[tuple[int,...],...]
    bounds: tuple[tuple[str,int,int],...]
    required: tuple[int,...]
    optional: tuple[int,...]
