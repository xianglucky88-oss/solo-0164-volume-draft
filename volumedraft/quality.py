"""将行质量乘到表征向量上。"""

def scale(candidate):
    return tuple(candidate.quality * value for value in candidate.features)
