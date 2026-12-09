"""预判部分批次在余池中是否还能满足所有配额。"""

from .counts import by_group

def can_complete(batch, picked, available):
    needed = batch.policy.size - len(picked)
    if needed < 0 or needed > len(available):
        return False
    taken = by_group(batch.candidates,picked)
    remaining = by_group(batch.candidates,available)
    minimum, maximum = 0, 0
    for group,lo,hi in batch.bounds:
        need = max(0,lo-taken[group])
        space = min(hi-taken[group],remaining[group])
        if need > space:
            return False
        minimum += need
        maximum += space
    return minimum <= needed <= maximum
