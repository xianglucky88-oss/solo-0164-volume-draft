"""用当前边际独立上界控制最优树搜索。"""

from math import prod
from .schur import extension

def bound(batch,current,remaining,needed):
    gains = sorted((extension(batch,current,i)[1] for i in remaining),reverse=True)
    return current.value * prod(gains[:needed])
