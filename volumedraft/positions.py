"""将公开选中名字解析成可验证的稳定坐标。"""

def resolve(batch, names):
    labels = tuple(names)
    identifiers = {c.name:i for i,c in enumerate(batch.candidates)}
    if any(not isinstance(name,str) or name not in identifiers for name in labels) or len(labels) != len(set(labels)):
        raise ValueError('unknown or duplicate selected candidate')
    return tuple(sorted(identifiers[name] for name in labels))
