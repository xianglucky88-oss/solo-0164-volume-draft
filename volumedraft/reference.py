"""以有界完整组合枚举核对精确搜索。"""

from itertools import combinations
from math import comb
from .objective import score
from .ranking import better
from .result import report
from .selection import valid

def exhaustive(batch):
    needed = batch.policy.size - len(batch.required)
    if comb(len(batch.optional),needed)>50_000:
        raise ValueError('reference combinations exceed limit')
    best,value,count = (),0,0
    for picked in combinations(batch.optional,needed):
        count += 1
        full = tuple(sorted(batch.required + picked))
        if valid(batch,full) and better(candidate:=score(batch,full),full,value,best):
            best,value = full,candidate
    return report(batch,best,value,'exhaustive',count)
