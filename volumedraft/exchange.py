"""在给定换行轮数内反复选择严格上升的邻居。"""

from .exchange_options import swaps
from .objective import score
from .positions import resolve
from .ranking import better
from .result import report
from .selection import valid

def improve(batch,names,rounds=8):
    picked = resolve(batch,names)
    if not valid(batch,picked) or type(rounds) is not int or not 0 <= rounds <= 64:
        raise ValueError('invalid batch or exchange round limit')
    value = score(batch,picked)
    checked = 0
    for _ in range(rounds):
        best,best_value = picked,value
        for next_batch in swaps(batch,picked):
            candidate = score(batch,next_batch)
            checked += 1
            if better(candidate,next_batch,best_value,best):
                best,best_value = next_batch,candidate
        if best_value <= value:
            break
        picked,value = best,best_value
    return report(batch,picked,value,'exchange',checked)
