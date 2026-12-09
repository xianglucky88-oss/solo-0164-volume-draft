"""列出余池每一候选相对基底的精确体积倍数。"""

from .factor import factor
from .schur import extension

def gains(batch,picked,available):
    current = factor(batch,picked)
    return {i:extension(batch,current,i)[1] for i in available}
