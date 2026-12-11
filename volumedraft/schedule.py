"""在剩余步上求可完成的合法名单，并按优先顺序取比较时最靠前的一支。

整轮每个真实样本最多参加一步；步内人数、各步站内上下限、整轮各站名额、
强制与禁选都由同一张带上下界的循环流网络表达，因此按优先顺序定下的前缀始终
保留一条能完成全部剩余步骤的合法路径。
"""

from itertools import combinations

from .flow import circulation
from .sample import Sample

class ScheduleError(ValueError):
    """输入无法组成一份分步训练计划。"""

class NoLegalList(ScheduleError):
    """剩余步已不存在可完成的合法名单。"""

def registry(samples):
    result = {}
    for sample in samples:
        if not isinstance(sample,Sample):
            raise ScheduleError('expected training samples')
        if sample.name in result:
            raise ScheduleError('duplicate training sample identity')
        result[sample.name] = sample
    return result

def groups_of(registry, steps=(), quotas=()):
    names = {sample.group for sample in registry.values()}
    names |= {q.group for q in quotas}
    names |= {q.group for step in steps for q in step.quotas}
    return tuple(sorted(names))

def named(registry, names, what):
    names = frozenset(names)
    if any(not isinstance(name,str) or name not in registry for name in names):
        raise ScheduleError(f'unknown {what} sample')
    return names

def bounds(quotas, groups, default):
    result = {group:(0,default) for group in groups}
    result.update((q.group,(q.minimum,q.maximum)) for q in quotas)
    return result

def _pinned(fixed):
    if fixed is None:
        return {}
    items = fixed.items() if hasattr(fixed,'items') else fixed
    return {index:frozenset(names) for index,names in items}

def feasible(registry, steps, eligibility, quotas, used=(), fixed=None):
    """判断剩余步能否在资格范围内用未消费样本无重复填满并守住整轮名额。

    used 是已确认步骤占用的样本身份；fixed 以剩余步序号映射本轮已定下的成员。
    """
    steps = tuple(steps)
    if not steps:
        return not _pinned(fixed)
    eligibility = tuple(tuple(names) for names in eligibility)
    if len(eligibility) != len(steps):
        raise ScheduleError('every step needs an eligibility set')
    consumed = named(registry,used,'used')
    pinned = _pinned(fixed)
    available = tuple(named(registry,names,'eligible') - consumed for names in eligibility)
    groups = groups_of(registry,steps,quotas)
    total = sum(step.size for step in steps)
    order = tuple(sorted(registry))
    source = 0
    step_base = 1
    group_base = step_base + len(steps)
    round_base = group_base + len(steps) * len(groups)
    sample_base = round_base + len(groups)
    drain = sample_base + len(order)
    arcs = []
    for index,step in enumerate(steps):
        node = step_base + index
        arcs.append((source,node,step.size,step.size))
        allowed = available[index]
        members = frozenset(step.required) | pinned.get(index,frozenset())
        if members & frozenset(step.excluded) or not members <= allowed or len(members) > step.size:
            return False
        step_bounds = bounds(step.quotas,groups,step.size)
        for offset,group in enumerate(groups):
            low,high = step_bounds[group]
            group_node = group_base + index * len(groups) + offset
            arcs.append((node,group_node,min(low,step.size),min(high,step.size)))
            for name in sorted(allowed):
                if registry[name].group != group or name in step.excluded:
                    continue
                capacity = (1,1) if name in members else (0,1)
                arcs.append((group_node,sample_base + order.index(name),*capacity))
    reachable = set()
    for names in available:
        reachable |= names
    used_by_group = {group:0 for group in groups}
    for name in consumed:
        used_by_group[registry[name].group] += 1
    round_bounds = bounds(quotas,groups,total)
    explicit = {q.group for q in quotas}
    for offset,group in enumerate(groups):
        low,high = round_bounds[group]
        if group in explicit:
            low,high = max(low - used_by_group[group],0), high - used_by_group[group]
            if high < 0:
                return False
        else:
            low,high = 0,total
        node = round_base + offset
        arcs.append((node,drain,low,high))
        for name in sorted(reachable):
            if registry[name].group == group:
                arcs.append((sample_base + order.index(name),node,0,1))
    arcs.append((drain,source,0,total))
    return circulation(drain + 1,arcs)

def ranks(registry, priority=None):
    """把调用方的固定优先顺序压成比较用的秩，缺省项按名称排在最后。"""
    if priority is None:
        return {name:index for index,name in enumerate(sorted(registry))}
    priority = tuple(priority)
    if any(not isinstance(name,str) or name not in registry for name in priority):
        raise ScheduleError('unknown priority sample')
    if len(set(priority)) != len(priority):
        raise ScheduleError('duplicate priority sample')
    tail = sorted(set(registry) - set(priority))
    return {name:index for index,name in enumerate(priority + tuple(tail))}

def complete_order(registry, priority=None):
    ranks_ = ranks(registry,priority)
    return tuple(sorted(registry,key=lambda name:ranks_[name]))

def select(samples, steps, eligibility, quotas, priority=None, used=()):
    """按优先顺序取当前步字典序最靠前且余步仍可完成的合法名单。

    返回按优先顺序排列的名字元组；不存在可完成的方案时抛出 NoLegalList。
    """
    plan = registry(samples)
    steps = tuple(steps)
    if not steps:
        raise ScheduleError('no remaining training step')
    if len(eligibility) != len(steps):
        raise ScheduleError('every step needs an eligibility set')
    consumed = named(plan,used,'used')
    availability = tuple(named(plan,names,'eligible') for names in eligibility)
    order = ranks(plan,priority)
    current = steps[0]
    allowed = availability[0] - consumed
    members = frozenset(current.required)
    if members & frozenset(current.excluded) or not members <= allowed or len(members) > current.size:
        raise NoLegalList('no legal training list remains')
    if not feasible(plan,steps,availability,quotas,consumed,fixed={0:members}):
        raise NoLegalList('no legal training list remains')
    while len(members) < current.size:
        for name in sorted(allowed - members,key=lambda name:order[name]):
            trial = members | {name}
            if feasible(plan,steps,availability,quotas,consumed,fixed={0:trial}):
                members = trial
                break
        else:
            raise NoLegalList('no legal training list remains')
    return tuple(sorted(members,key=lambda name:order[name]))

def minimal_prefix(samples, steps, eligibility, quotas, priority=None, used=()):
    """完整枚举核对的字典序最小合法性检查，供小规模参考批复核。"""
    plan = registry(samples)
    steps = tuple(steps)
    if not steps:
        raise ScheduleError('no remaining training step')
    if len(eligibility) != len(steps):
        raise ScheduleError('every step needs an eligibility set')
    consumed = named(plan,used,'used')
    availability = tuple(named(plan,names,'eligible') - consumed for names in eligibility)
    order = ranks(plan,priority)
    current = steps[0]
    base = frozenset(current.required)
    if base & frozenset(current.excluded) or not base <= availability[0]:
        raise NoLegalList('no legal training list remains')
    for extra in combinations(sorted(availability[0] - base,key=lambda n:order[n]),current.size-len(base)):
        members = frozenset(base) | frozenset(extra)
        if feasible(plan,steps,availability,quotas,consumed,fixed={0:members}):
            return tuple(sorted(members,key=lambda name:order[name]))
    raise NoLegalList('no legal training list remains')
