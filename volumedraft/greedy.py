"""逐项选取仍有合法完成路径的最高 Schur 增益。"""

from .factor import factor
from .feasibility import can_complete
from .result import report
from .schur import extend, extension

def select_indices(batch):
    current = factor(batch,batch.required)
    remaining = batch.optional
    evaluated = 0
    while len(current.positions) < batch.policy.size:
        allowed = [i for i in remaining if can_complete(batch,current.positions+(i,),tuple(j for j in remaining if i!=j))]
        best = max(allowed,key=lambda i:(extension(batch,current,i)[1],-i))
        evaluated += len(allowed)
        current = extend(batch,current,best)
        remaining = tuple(i for i in remaining if i != best)
    return tuple(sorted(current.positions)),current.value,evaluated

def select(batch):
    indices,value,evaluated = select_indices(batch)
    return report(batch,indices,value,'greedy',evaluated)
