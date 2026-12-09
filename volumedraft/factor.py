"""从固定坐标序逐行构建 LDL 状态。"""

from .decomposition import Factor
from .schur import extend

def factor(batch,positions):
    result = Factor()
    for index in positions:
        result = extend(batch,result,index)
    return result
