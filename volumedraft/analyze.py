"""报告批次组份额与删去指定行后的条件贡献。"""

from .counts import by_group
from .objective import score
from .positions import resolve
from .selection import valid
from fractions import Fraction

def summary(batch,names):
    positions = resolve(batch,names)
    if not valid(batch,positions):
        raise ValueError('invalid batch for contribution report')
    value = score(batch,positions)
    return {'groups':dict(by_group(batch.candidates,positions)), 'value':value,
            'contributions':{batch.candidates[i].name:Fraction(value,score(batch,tuple(j for j in positions if i != j)))
                             for i in positions}}
