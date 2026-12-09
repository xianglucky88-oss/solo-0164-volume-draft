"""验证输入并构造可行的选择实例。"""

from .candidate import Candidate
from .eligible import pool
from .feasibility import can_complete
from .gram import gram
from .policy import Policy
from .prepared import Prepared
from .quotas import bounds

def prepare(candidates,policy):
    candidates = tuple(candidates)
    if len(candidates)>64 or not all(isinstance(c,Candidate) for c in candidates) or not isinstance(policy,Policy):
        raise ValueError('expected at most 64 candidates and a selection policy')
    candidates = tuple(sorted(candidates,key=lambda row:row.name))
    if len({c.name for c in candidates}) != len(candidates) or len({len(c.features) for c in candidates})>1:
        raise ValueError('candidate names or feature dimensions inconsistent')
    required,optional = pool(candidates,policy)
    batch = Prepared(candidates,policy,gram(candidates,policy.ridge),bounds(candidates,policy),required,optional)
    if not can_complete(batch,required,optional):
        raise ValueError('no batch can meet the policy')
    return batch
