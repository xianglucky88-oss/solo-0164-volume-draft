"""核验完整选择的强制成员、禁选和配额。"""

from .counts import by_group
from .quotas import feasible

def valid(batch,picked):
    allowed = set(batch.required + batch.optional)
    chosen = set(picked)
    return (len(picked) == len(chosen) == batch.policy.size and set(batch.required) <= chosen <= allowed
            and feasible(batch,by_group(batch.candidates,picked)))
