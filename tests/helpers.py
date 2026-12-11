"""测试辅助：帧编码与多种切分喂入方式。"""

import json
import random

from sampling.types import MARKER, TERMINATOR


def encode(obj):
    """按协议编码一个 JSON 帧（0x1E + 单行 JSON + 换行）。"""
    return bytes([MARKER]) + json.dumps(obj, ensure_ascii=False,
                                        separators=(",", ":")).encode("utf-8") \
        + bytes([TERMINATOR])


def start(batch_id, base_version, rules):
    return encode({"type": "start", "batch_id": batch_id,
                   "base_version": base_version, "rules": rules})


def candidate(batch_id, name, revision, content=None, withdraw=False):
    frame = {"type": "candidate", "batch_id": batch_id,
             "name": name, "revision": revision}
    if withdraw:
        frame["withdraw"] = True
    else:
        frame["content"] = content
    return encode(frame)


def end(batch_id, member_count):
    return encode({"type": "end", "batch_id": batch_id,
                   "member_count": member_count})


def content(name, group="g", features=(1,), quality=1):
    return {"name": name, "group": group, "features": list(features),
            "quality": quality}


def rules(sample_size=1, **kw):
    obj = {"sample_size": sample_size}
    obj.update(kw)
    return obj


def feed_all(service, stream, splits):
    """按给定切点列表逐块喂入，最后关连接并返回处理器。"""
    for piece in splits:
        stream.feed(piece)
    stream.finish()
    return stream


def all_splits(data, seed=1234):
    """生成整块、逐字节、随机字节、半字符、半转义等多种切分。"""
    rng = random.Random(seed)
    results = [
        [data],                # 整块
        [bytes([b]) for b in data],  # 逐字节
    ]
    # 随机字节切点
    for _ in range(8):
        cuts = sorted({0, len(data)} | {rng.randrange(len(data) + 1)
                                        for _ in range(rng.randrange(1, 12))})
        results.append([data[a:b] for a, b in zip(cuts, cuts[1:]) if b > a])
    # 每个多字节 UTF-8 字符中间切
    boundary = set()
    for index, byte in enumerate(data):
        if byte >= 0x80:
            boundary.add(index)
    if boundary:
        cuts = sorted({0, len(data)} | boundary)
        results.append([data[a:b] for a, b in zip(cuts, cuts[1:]) if b > a])
    # 反斜杠（转义起始）前后切
    slash = {index for index, byte in enumerate(data) if byte == 0x5C}
    if slash:
        cuts = sorted({0, len(data)} | {i + 1 for i in slash} | slash)
        results.append([data[a:b] for a, b in zip(cuts, cuts[1:]) if b > a])
    return results


def summarize(processor):
    """把处理器结果转成可比较的稳定结构。"""
    return {
        "commits": [
            {"version": c.version,
             "members": c.members,
             "rules": c.rules,
             "sample": c.sample}
            for c in processor.commits
        ],
        "errors": [e.as_dict() for e in processor.errors],
    }
