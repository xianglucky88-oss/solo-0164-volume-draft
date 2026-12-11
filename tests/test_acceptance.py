"""对应题面两项验收的端到端测试。

验收一：连接开放时交付的名单、版本和选样结果可查询且与旧入口一致。
验收二：活动批过程中和失败后查询已确认名单；单次错误、错误位置正确，
后续批仍从正确基版接续。
并对同一条流按整块、逐字节、半字符、半转义切分，结果在相同逻辑位置一致。
"""

import json
import unittest

from sampling import SamplingService
from sampling.errors import (ERR_BAD_BASE, ERR_BATCH_CONFLICT,
                             ERR_BATCH_UNCLOSED, ERR_ILLEGAL_FRAME,
                             ERR_MEMBER_COUNT, ERR_TRUNCATED_FRAME)
from volumedraft import Candidate, Policy, prepare, solve

from tests.helpers import (all_splits, candidate, content, end, feed_all,
                           rules, start, summarize)


class AcceptanceOneTests(unittest.TestCase):
    """验收一：连接开放时的完整交付。"""

    def build_stream(self):
        batch1 = (start(1, 0, rules(2, quotas=[{"group": "r",
                                                "minimum": 1, "maximum": 1}]))
                  + candidate(1, "a", 1, content("a", group="l", features=(2, 0)))
                  + candidate(1, "b", 1, content("b", group="r", features=(0, 3)))
                  + end(1, 2))
        # 第二批：撤回 a，新增 c，b 沿用基版
        batch2 = (start(2, 1, rules(1))
                  + candidate(2, "a", 1, withdraw=True)
                  + candidate(2, "c", 1, content("c", group="r", features=(0, 4)))
                  + end(2, 2))
        return batch1 + batch2

    def test_delivered_while_connection_open(self):
        data = self.build_stream()
        service = SamplingService()
        stream = service.open_stream()
        # 按字节喂入，连接尚未关闭时第一次成功关批就应可查询
        for index, byte in enumerate(data):
            stream.feed(bytes([byte]))
            if service.confirmed_version == 1:
                mid = service.query()
                self.assertEqual(mid["version"], 1)
                self.assertEqual({m["name"] for m in mid["members"]}, {"a", "b"})
                self.assertEqual(mid["rules"]["sample_size"], 2)
                break
        rest = data[index + 1:]
        stream.feed(rest)
        stream.finish()

        final = service.query()
        self.assertEqual(final["version"], 2)
        self.assertEqual({m["name"] for m in final["members"]}, {"b", "c"})

        # 交付的名单能直接进入旧选样入口，选样结果与服务内保存的一致
        candidates = tuple(
            Candidate(m["name"], m["group"], tuple(m["features"]), m["quality"])
            for m in final["members"])
        rule = final["rules"]
        policy = Policy(rule["sample_size"],
                        ridge=rule.get("ridge", 1),
                        quotas=tuple(),
                        required=frozenset(rule.get("required", [])),
                        excluded=frozenset(rule.get("excluded", [])))
        legacy = solve(prepare(candidates, policy))
        self.assertEqual(list(legacy.names), final["sample"]["names"])
        self.assertEqual(legacy.value, final["sample"]["value"])
        self.assertEqual(legacy.status, final["sample"]["status"])
        self.assertEqual(stream.errors, ())

    def test_chunk_invariance_of_delivery(self):
        data = self.build_stream()
        ref_snapshot, ref_summary = None, None
        for i, splits in enumerate(all_splits(data)):
            service = SamplingService()
            stream = feed_all(service, service.open_stream(), splits)
            snapshot = service.snapshot().as_dict()
            summary = summarize(stream)
            if i == 0:
                ref_snapshot, ref_summary = snapshot, summary
            else:
                self.assertEqual(snapshot, ref_snapshot)
                self.assertEqual(summary, ref_summary)
        self.assertEqual(ref_snapshot["version"], 2)
        self.assertEqual(ref_summary["errors"], [])


class AcceptanceTwoTests(unittest.TestCase):
    """验收二：进行中/失败后的确认名单、单次错误与位置、正确基版接续。"""

    def test_full_failure_scenario(self):
        good1 = (start(1, 0, rules(2))
                 + candidate(1, "a", 1, content("a"))
                 + candidate(1, "b", 1, content("b"))
                 + end(1, 2))
        service = SamplingService()
        service.consume(good1)
        base_snapshot = service.query()

        # 第二批：最高修订冲突，且中途查询
        stream = service.open_stream()
        stream.feed(start(2, 1, rules(2)))
        stream.feed(candidate(2, "a", 1, content("a", quality=2)))
        self.assertEqual(service.query(), base_snapshot)  # 进行中仍为已确认状态
        conflict_frame = candidate(2, "a", 2, content("a", quality=3))
        stream.feed(conflict_frame)
        stream.feed(candidate(2, "a", 2, content("a", quality=4)))
        end_frame = end(2, 2)
        stream.feed(end_frame)
        # 失败后仍可查询，名单/规则不变
        self.assertEqual(service.query(), base_snapshot)
        stream.finish()

        self.assertEqual(len(stream.errors), 1)  # 活动批只报首个错误
        err = stream.errors[0]
        self.assertEqual(err.code, ERR_BATCH_CONFLICT)
        expected_offset = len(start(2, 1, rules(2))
                              + candidate(2, "a", 1, content("a", quality=2))
                              + conflict_frame
                              + candidate(2, "a", 2, content("a", quality=4)))
        self.assertEqual(err.offset, expected_offset)  # 关批失败按结束帧起始字节

        # 第三批：失败批 2 不能作为基版；基于最新确认版本 1 接续成功
        good3 = (start(3, 1, rules(2))
                 + candidate(3, "b", 1, content("b", quality=5))
                 + end(3, 2))
        processor3 = service.consume(good3)
        self.assertEqual(processor3.errors, ())
        snap = service.snapshot()
        self.assertEqual(snap.version, 3)
        members = snap.members
        self.assertEqual(members["a"]["quality"], 1)   # 沿用基版
        self.assertEqual(members["b"]["quality"], 5)   # 本批更正生效

        # 引用失败批次 2 作为基版 -> 开始帧拒绝
        bad_ref = service.consume(start(4, 2, rules(1)))
        self.assertEqual(bad_ref.errors[0].code, ERR_BAD_BASE)
        self.assertEqual(service.confirmed_version, 3)

    def test_unclosed_then_next_batch_resumes(self):
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a"))
                # 缺结束帧，直接来下一个格式正确的开始帧
                + start(2, 0, rules(1))
                + candidate(2, "c", 1, content("c"))
                + end(2, 1))
        reference = None
        for i, splits in enumerate(all_splits(data)):
            service = SamplingService()
            stream = feed_all(service, service.open_stream(), splits)
            outcome = (service.snapshot().as_dict(), summarize(stream))
            if i == 0:
                reference = outcome
            else:
                self.assertEqual(outcome, reference)
        snapshot, summary = reference
        self.assertEqual(snapshot["version"], 2)
        self.assertEqual([e["code"] for e in summary["errors"]],
                         [ERR_BATCH_UNCLOSED])
        self.assertEqual(summary["errors"][0]["offset"], 0)

    def test_truncated_and_illegal_frames_keep_positions_under_chunking(self):
        good = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a"))
                + end(1, 1))
        illegal = b"\x1e{not-json}\n"
        # 内容是完整合法 JSON、仅缺结束换行 -> 真截断；位置在该帧起始字节
        truncated = b"\x1e" + json.dumps(
            {"type": "start", "batch_id": 9, "base_version": 1,
             "rules": {"sample_size": 1}},
            separators=(",", ":")).encode("utf-8")
        data = good + illegal + truncated
        illegal_offset = len(good)
        truncated_offset = len(good) + len(illegal)

        reference = None
        for i, splits in enumerate(all_splits(data)):
            service = SamplingService()
            stream = feed_all(service, service.open_stream(), splits)
            outcome = (service.snapshot().as_dict(), summarize(stream))
            if i == 0:
                reference = outcome
            else:
                self.assertEqual(outcome, reference)
        snapshot, summary = reference
        self.assertEqual(snapshot["version"], 1)
        self.assertEqual([e["code"] for e in summary["errors"]],
                         [ERR_ILLEGAL_FRAME, ERR_TRUNCATED_FRAME])
        self.assertEqual([e["offset"] for e in summary["errors"]],
                         [illegal_offset, truncated_offset])

    def test_half_escape_split_does_not_change_offsets(self):
        # 帧内含转义拼写，并在反斜杠处切分
        name = r'he said \"hi\"'
        frame_json = json.dumps(
            {"type": "candidate", "batch_id": 1, "name": name,
             "revision": 1, "content": {"name": name, "group": "g",
                                        "features": [1]}},
            ensure_ascii=False, separators=(",", ":"))
        data = (start(1, 0, rules(1))
                + b"\x1e" + frame_json.encode("utf-8") + b"\n"
                + end(1, 1))
        reference = None
        for i, splits in enumerate(all_splits(data)):
            service = SamplingService()
            stream = feed_all(service, service.open_stream(), splits)
            outcome = (service.snapshot().as_dict(), summarize(stream))
            if i == 0:
                reference = outcome
            else:
                self.assertEqual(outcome, reference)
        snapshot, summary = reference
        self.assertEqual(summary["errors"], [])
        self.assertEqual(snapshot["version"], 1)


if __name__ == "__main__":
    unittest.main()
