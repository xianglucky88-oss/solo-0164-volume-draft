"""统一最大目标与同分字典序的比较规则。"""

def better(value, positions, incumbent, incumbent_positions):
    return value > incumbent or (value == incumbent and positions < incumbent_positions)
