"""提供可手算的正交、共线、配额和近似搜索案例。"""

from dataclasses import replace
from . import Candidate as C, Policy, Quota, exhaustive, improve, prepare, select, solve, summary, verify
from .factor import factor
from .marginal import gains
from .objective import score
from .upper import bound

BASE = (C('a','x',(4,0)), C('b','x',(3,0)), C('c','y',(0,3)), C('d','y',(0,2)))
TRAP = (C('a','x',(4,4)), C('b','x',(5,0)), C('c','y',(0,5)))

def reject(operation):
    try:
        operation()
    except ValueError as exc:
        return str(exc)
    raise AssertionError('expected rejection')

def greedy_case():
    batch = prepare(BASE,Policy(2,quotas=(Quota('y',1,1),)))
    result = select(batch)
    assert result.names == ('a','c') and result.value == 170
    return {'names':result.names,'value':result.value, 'work':result.visited}

def exact_case():
    batch = prepare(TRAP,Policy(2))
    exact,ref = solve(batch),exhaustive(batch)
    assert exact.status == 'optimal' and exact.names == ref.names == ('b','c') and exact.value == ref.value == 676
    limited = solve(batch,0)
    assert limited.status == 'budget_exhausted' and limited.value == 458 and verify(batch,limited)
    return {'optimum':exact.value,'zero_budget':limited.value,'nodes':exact.visited}

def quota_case():
    batch = prepare(BASE,Policy(2,quotas=(Quota('x',2,2),)))
    result = solve(batch)
    assert result.names == ('a','b') and result.value == 26
    return {'names':result.names,'failure':reject(lambda:prepare(BASE,Policy(1,quotas=(Quota('x',2,2),))))}

def locks_case():
    batch = prepare(BASE,Policy(2,required=frozenset({'d'}),excluded=frozenset({'a'})))
    result = select(batch)
    assert result.names == ('b','d') and result.value == 50
    return {'names':result.names,'failure':reject(lambda:prepare(BASE,Policy(1,required=frozenset({'z'}))))}

def swap_case():
    batch = prepare(TRAP,Policy(2))
    before = select(batch)
    upgraded = improve(batch,before.names)
    assert (before.value,upgraded.value) == (458,676) and upgraded.names == ('b','c')
    return {'before':before.value,'after':upgraded.value,'neighbors':upgraded.visited}

def certificate_case():
    batch = prepare(BASE,Policy(2))
    result = solve(batch)
    assert verify(batch,result) and not verify(batch,replace(result,value=result.value+1))
    assert not verify(batch,replace(result,names=('a','a')))
    return {'verified':True,'false_score_accepted':False}

def profile_case():
    batch = prepare(BASE,Policy(2))
    result = summary(batch,('a','c'))
    assert result['groups']=={'x':1,'y':1} and result['contributions']=={'a':17,'c':10}
    return {**result,'contributions':{n:str(v) for n,v in result['contributions'].items()}}

def marginal_case():
    batch = prepare(BASE,Policy(2))
    pivots = gains(batch,(0,),(1,2))
    assert pivots[1] * score(batch,(0,)) == score(batch,(0,1)) == 26
    assert pivots[2] == 10
    return {'collinear':str(pivots[1]),'orthogonal':str(pivots[2])}

def bound_case():
    batch = prepare(TRAP,Policy(2))
    upper = bound(batch,factor(batch,()),batch.optional,2)
    exact = exhaustive(batch)
    assert upper == 858 and upper >= exact.value
    return {'upper':str(upper),'optimum':exact.value}

def empty_case():
    batch = prepare((),Policy(0))
    empty = solve(batch)
    assert empty.names == () and empty.value == 1 and verify(batch,empty)
    return {'value':empty.value,'failure':reject(lambda:prepare((),Policy(1)))}

def training_case():
    from .sample import Sample
    from .step import Step
    from .receipt import Receipt
    from .training_round import TrainingRound
    from .report import round_report
    samples = (Sample('a','x'), Sample('b','x'), Sample('c','y'),
               Sample('d','y'), Sample('e','z'))
    steps = (Step(2,quotas=(Quota('y',1,1),)), Step(2,quotas=(Quota('x',1,1),)))
    quotas = (Quota('x',2,2), Quota('y',1,1), Quota('z',1,1))
    round_ = TrainingRound(samples,steps,quotas,priority=('e','a','b','c','d'),initial=(0,0))
    material = {'a':((2,1),3), 'b':((1,2),5), 'c':((0,3),6), 'd':((3,0),4), 'e':((1,1),2)}
    receipts = [Receipt(round_.version,name,tuple(row),target)
                for name,(row,target) in material.items()]
    # 分片交付且顺序打乱，结果不变
    round_.deliver(receipts[::-1][:3])
    round_.deliver(receipts[::-1][3:])
    first = round_.confirm()
    assert first.names == ('a','c')
    assert first.gradient == (-6,-21) and first.parameters == (6,21)
    assert first.remaining.seats == 2
    second = round_.confirm()
    assert second.names == ('e','b') and second.parameters == (-62,-90)
    assert round_.status == 'complete'
    return round_report(round_)

CASES = dict(greedy=greedy_case,exact=exact_case,quota=quota_case,locks=locks_case,swap=swap_case,
             certificate=certificate_case,profile=profile_case,marginal=marginal_case,bound=bound_case,empty=empty_case,
             training=training_case)
