"""资源驻留、跨批接续与规则形状的补充测试。"""

import unittest

from sampling import SamplingService
from sampling.framing import FrameSplitter
from sampling.types import FRAME_LIMIT

from tests.helpers import (all_splits, candidate, content, end, feed_all,
                           rules, start, summarize)


class BufferResidencyTests(unittest.TestCase):
    def test_overlimit_frame_does_not_retain_more_than_limit(self):
        splitter = FrameSplitter()
        # 远超 8 KiB 的未闭合帧
        splitter.feed(bytes([0x1E]) + b"a" * (FRAME_LIMIT * 4))
        self.assertLessEqual(len(splitter._buf), FRAME_LIMIT)
        events = splitter.finish()
        # 超限只报一次
        self.assertEqual(len(events), 0)

    def test_gap_stray_bytes_are_capped(self):
        splitter = FrameSplitter()
        splitter.feed(b"x" * (FRAME_LIMIT * 3))
        self.assertLessEqual(len(splitter._buf), FRAME_LIMIT)
        events = splitter.finish()
        self.assertEqual(len(events), 0)  # 首字节已报过，流末不重复

    def test_closed_oversize_frame_single_error_then_next_frame_ok(self):
        big = bytes([0x1E]) + b"a" * (FRAME_LIMIT + 10) + b"\n"
        good = start(1, 0, rules(1))
        data = big + good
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
        # 超限帧被丢弃；其后的合法开始帧正常开批，流末报未关批
        self.assertEqual([e["code"] for e in summary["errors"]],
                         ["frame_too_large", "batch_unclosed"])
        self.assertEqual(summary["errors"][1]["offset"], len(big))
        self.assertEqual(snapshot["version"], 0)


class ResumeAfterFrameErrorTests(unittest.TestCase):
    def test_next_batch_resumes_from_confirmed_base_after_abort(self):
        good1 = (start(1, 0, rules(1))
                 + candidate(1, "a", 1, content("a"))
                 + end(1, 1))
        service = SamplingService()
        service.consume(good1)

        # 第二批被非法帧打断，结束帧被吞掉 -> 该批无交付
        broken = (start(2, 1, rules(1))
                  + b"\x1e{bad-json}\n"
                  + end(2, 1))
        stream = service.open_stream()
        stream.feed(broken)
        stream.finish()
        self.assertEqual(service.confirmed_version, 1)
        self.assertEqual(len(stream.errors), 1)
        self.assertEqual(stream.errors[0].code, "illegal_frame")

        # 第三批基于最新确认版本 1 接续
        good3 = (start(3, 1, rules(1))
                 + candidate(3, "b", 1, content("b"))
                 + end(3, 2))
        again = service.consume(good3)
        self.assertEqual(again.errors, ())
        self.assertEqual(service.confirmed_version, 3)
        self.assertEqual(set(service.snapshot().members), {"a", "b"})

    def test_batches_chain_across_many_rounds(self):
        service = SamplingService()
        # 版本 1
        service.consume(start(1, 0, rules(1))
                        + candidate(1, "a", 1, content("a"))
                        + end(1, 1))
        # 版本 2 失败（成员数不符）
        failed = service.consume(start(2, 1, rules(1)) + end(2, 3))
        self.assertEqual(failed.errors[0].code, "member_count_mismatch")
        # 版本 3 基于 1 接续成功
        ok = service.consume(start(3, 1, rules(1))
                             + candidate(3, "a", 2, content("a", quality=4))
                             + end(3, 1))
        self.assertEqual(ok.errors, ())
        snap = service.snapshot()
        self.assertEqual(snap.version, 3)
        self.assertEqual(snap.members["a"]["quality"], 4)
        # 批号 2 已进入失败集合，不能再作为基版或复用
        reuse = service.consume(start(2, 3, rules(1)))
        self.assertEqual(reuse.errors[0].code, "bad_base_version")


class RuleShapeTests(unittest.TestCase):
    def test_illegal_rules_shape_rejected_at_frame(self):
        data = start(1, 0, {"sample_size": "two"})
        p = SamplingService().consume(data)
        self.assertEqual(p.errors[0].code, "illegal_frame")
        self.assertEqual(p.errors[0].offset, 0)

    def test_boolean_is_not_integer_revision(self):
        data = (start(1, 0, rules(1))
                + b'\x1e{"type":"candidate","batch_id":1,"name":"a",'
                  b'"revision":true,"withdraw":true}\n'
                + end(1, 0))
        p = SamplingService().consume(data)
        self.assertEqual(p.errors[0].code, "illegal_frame")

    def test_nonstandard_json_constants_rejected(self):
        data = b'\x1e{"type":"start","batch_id":1,"base_version":0,' \
               b'"rules":{"sample_size":NaN}}\n'
        p = SamplingService().consume(data)
        self.assertEqual(p.errors[0].code, "illegal_frame")

    def test_required_excluded_conflict_rejected_at_start(self):
        rule = rules(1, required=["a"], excluded=["a"])
        data = start(1, 0, rule)
        p = SamplingService().consume(data)
        self.assertEqual(p.errors[0].code, "illegal_frame")
        self.assertEqual(p.errors[0].offset, 0)


if __name__ == "__main__":
    unittest.main()
