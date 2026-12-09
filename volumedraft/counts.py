"""统计一组选定位置或可用位置的组容量。"""

from collections import Counter

def by_group(candidates, positions):
    return Counter(candidates[i].group for i in positions)
