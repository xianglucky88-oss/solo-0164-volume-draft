"""增量更正选样服务的端到端演示。

运行：python3 -B -m sampling.demo

演示内容：
1. 第一条连接分批提交更正，连接开放时即交付版本、名单、规则与选样结果；
2. 活动批进行中与失败后，查询始终返回原已确认状态，且只报首个错误；
3. 后续批次从正确基版接续；同一条流按整块/逐字节/半字符切分结果一致。
"""

import json

from . import SamplingService
from .types import MARKER, TERMINATOR


def frame(obj):
    return (bytes([MARKER])
            + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            + bytes([TERMINATOR]))


def start(batch_id, base_version, rules):
    return frame({"type": "start", "batch_id": batch_id,
                  "base_version": base_version, "rules": rules})


def candidate(batch_id, name, revision, content=None, withdraw=False):
    obj = {"type": "candidate", "batch_id": batch_id,
           "name": name, "revision": revision}
    if withdraw:
        obj["withdraw"] = True
    else:
        obj["content"] = content
    return frame(obj)


def end(batch_id, member_count):
    return frame({"type": "end", "batch_id": batch_id,
                  "member_count": member_count})


def member(name, group, features, quality=1):
    return {"name": name, "group": group, "features": list(features),
            "quality": quality}


def split_byte_by_byte(data):
    return [bytes([b]) for b in data]


def split_half_multibyte(data):
    cuts = {0, len(data)}
    for index, byte in enumerate(data):
        if byte >= 0x80:  # 多字节 UTF-8 字符的中间位置
            cuts.add(index)
    cuts = sorted(cuts)
    return [data[a:b] for a, b in zip(cuts, cuts[1:]) if b > a]


def main():
    # ---- 第一批：建立版本 1 的可选样名单 ----
    batch1 = (
        start(1, 0, {"sample_size": 2,
                     "quotas": [{"group": "r", "minimum": 1, "maximum": 1}]})
        + candidate(1, "alpha", 1, member("alpha", "l", (2, 0)))
        + candidate(1, "beta", 1, member("beta", "r", (0, 3)))
        + end(1, 2)
    )

    service = SamplingService()
    stream = service.open_stream()
    stream.feed(batch1)
    print("== 第一批关批后（连接仍开放）可查询的确认状态 ==")
    print(json.dumps(service.query(), ensure_ascii=False, sort_keys=True))

    # ---- 第二批：最高修订冲突，整批拒绝，确认状态不变 ----
    print("\n== 第二批制造最高修订冲突 ==")
    stream2 = service.open_stream()
    stream2.feed(start(2, 1, {"sample_size": 2}))
    stream2.feed(candidate(2, "alpha", 1, member("alpha", "l", (2, 0), 2)))
    print("更正进行中查询版本仍为:", service.confirmed_version)
    stream2.feed(candidate(2, "alpha", 2, member("alpha", "l", (2, 0), 3)))
    stream2.feed(candidate(2, "alpha", 2, member("alpha", "l", (2, 0), 4)))
    stream2.feed(end(2, 2))
    stream2.finish()
    print("错误（仅首个，位置为结束帧起始字节）:",
          [(e.offset, e.code) for e in stream2.errors])
    print("失败后查询版本仍为:", service.confirmed_version)

    # ---- 第三批：基于最近确认版本 1 接续，撤回 alpha、新增 gamma ----
    batch3 = (
        start(3, 1, {"sample_size": 2})
        + candidate(3, "alpha", 1, withdraw=True)
        + candidate(3, "gamma", 1, member("gamma", "r", (0, 5)))
        + end(3, 2)
    )
    stream3 = service.consume(batch3)
    print("\n== 第三批从正确基版接续 ==")
    print("错误:", stream3.errors)
    print(json.dumps(service.query(), ensure_ascii=False, sort_keys=True))

    # ---- 切分不变性：同一条流整块 / 逐字节 / 半字符 ----
    print("\n== 同一条流不同切分的结果一致性 ==")
    for label, splits in (("整块", [batch1]),
                          ("逐字节", split_byte_by_byte(batch1)),
                          ("半字符", split_half_multibyte(batch1))):
        svc = SamplingService()
        proc = svc.open_stream()
        for piece in splits:
            proc.feed(piece)
        proc.finish()
        result = svc.query()
        print(label, "-> 版本", result["version"],
              "选样", result["sample"]["names"],
              "错误", [(e.offset, e.code) for e in proc.errors])


if __name__ == "__main__":
    main()
