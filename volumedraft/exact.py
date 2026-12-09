"""在明确节点预算内搜索最优并保留可行回退批次。"""

from .factor import factor
from .feasibility import can_complete
from .greedy import select_indices
from .ranking import better
from .result import report
from .schur import extend
from .search_node import Branch
from .upper import bound

def solve(batch,node_budget=20_000):
    if type(node_budget) is not int or not 0 <= node_budget <= 250_000:
        raise ValueError('invalid search node budget')
    best,value,_ = select_indices(batch)
    stack = [Branch(factor(batch,batch.required),batch.optional)]
    visited = 0
    while stack and visited < node_budget:
        branch = stack.pop()
        visited += 1
        current,remaining = branch.current,branch.remaining
        if not can_complete(batch,current.positions,remaining):
            continue
        needed = batch.policy.size - len(current.positions)
        if not needed:
            order = tuple(sorted(current.positions))
            if better(current.value,order,value,best):
                best,value = order,current.value
            continue
        if bound(batch,current,remaining,needed) < value:
            continue
        head,*rest = remaining
        tail = tuple(rest)
        stack.append(Branch(current,tail))
        stack.append(Branch(extend(batch,current,head),tail))
    return report(batch,best,value,'budget_exhausted' if stack else 'optimal',visited)
