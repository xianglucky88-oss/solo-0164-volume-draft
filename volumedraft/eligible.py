"""确定可用候选及必须纳入的稳定内部位置。"""

def pool(candidates, policy):
    positions = {c.name:i for i,c in enumerate(candidates)}
    if (policy.required | policy.excluded) - positions.keys():
        raise ValueError('unknown required or excluded candidate')
    required = tuple(sorted(positions[n] for n in policy.required))
    optional = tuple(i for i,c in enumerate(candidates) if c.name not in policy.required and c.name not in policy.excluded)
    return required,optional
