"""独立重算选中批次的可行性和行列式。"""

from .objective import score
from .positions import resolve
from .selection import valid

def verify(batch,result):
    try:
        picked = resolve(batch,result.names)
    except ValueError:
        return False
    return valid(batch,picked) and score(batch,picked) == result.value
