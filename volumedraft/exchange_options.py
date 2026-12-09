"""枚举不会丢失强制成员的合法单步换行。"""

from .selection import valid

def swaps(batch,picked):
    chosen = set(picked)
    for left in sorted(chosen - set(batch.required)):
        for right in batch.optional:
            if right not in chosen:
                neighbor = tuple(sorted((chosen - {left}) | {right}))
                if valid(batch,neighbor):
                    yield neighbor
