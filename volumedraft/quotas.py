"""把显式配额与未声明组的默认容量绑定。"""

def bounds(candidates, policy):
    result = {candidate.group:(0,policy.size) for candidate in candidates}
    result.update({q.group:(q.minimum,q.maximum) for q in policy.quotas})
    return tuple((group,*pair) for group,pair in sorted(result.items()))

def feasible(batch, counts):
    return all(lo <= counts[group] <= hi for group,lo,hi in batch.bounds)
