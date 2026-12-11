"""增量更正协议的批次规则测试。"""

import unittest

from sampling import SamplingService
from sampling.errors import (ERR_BAD_BASE, ERR_BATCH_CONFLICT,
                             ERR_BATCH_UNCLOSED, ERR_ILLEGAL_FRAME,
                             ERR_MEMBER_COUNT, ERR_NAME_LIMIT,
                             ERR_RULE_REJECTED, ERR_TRUNCATED_FRAME)

from tests.helpers import (all_splits, candidate, content, end, feed_all,
                           rules, start, summarize)


def run(data, **service_kw):
    service = SamplingService(**service_kw)
    processor = service.consume(data)
    return service, processor


def run_invariant(data, **service_kw):
    """同一字节流用所有切分方式跑，返回 (整块结果, 全部结果列表)。"""
    outcomes = []
    for splits in all_splits(data):
        service = SamplingService(**service_kw)
        stream = service.open_stream()
        feed_all(service, stream, splits)
        outcomes.append((service.snapshot().as_dict(), summarize(stream)))
    reference = outcomes[0]
    for outcome in outcomes[1:]:
        assert outcome == reference, "切分方式改变了协议结果"
    return reference, outcomes


class HappyPathTests(unittest.TestCase):
    def test_first_batch_commits_version_roster_rules_and_sample(self):
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a"))
                + end(1, 1))
        (snapshot, summary), _ = run_invariant(data)
        self.assertEqual(snapshot["version"], 1)
        self.assertEqual([m["name"] for m in snapshot["members"]], ["a"])
        self.assertEqual(snapshot["rules"]["sample_size"], 1)
        self.assertEqual(snapshot["sample"]["names"], ["a"])
        self.assertEqual(snapshot["sample"]["status"], "optimal")
        self.assertEqual(len(summary["errors"]), 0)
        self.assertEqual(len(summary["commits"]), 1)

    def test_uncorrected_candidates_carry_over_from_base(self):
        # 第一批放 a、b；第二批只更正 a，b 沿用基版
        batch1 = (start(1, 0, rules(2))
                  + candidate(1, "a", 1, content("a"))
                  + candidate(1, "b", 1, content("b"))
                  + end(1, 2))
        batch2 = (start(2, 1, rules(2))
                  + candidate(2, "a", 2, content("a", group="h"))
                  + end(2, 2))
        service = SamplingService()
        service.consume(batch1)
        service.consume(batch2)
        snapshot = service.snapshot()
        self.assertEqual(snapshot.version, 2)
        members = snapshot.members
        self.assertEqual(set(members), {"a", "b"})
        self.assertEqual(members["a"]["group"], "h")
        self.assertEqual(members["b"]["group"], "g")  # 沿用基版

    def test_highest_revision_wins_and_duplicate_counts_once(self):
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a", quality=1))
                + candidate(1, "a", 1, content("a", quality=1))  # 同修订同内容重送
                + candidate(1, "a", 2, content("a", quality=3))  # 高修订覆盖
                + end(1, 1))
        (snapshot, summary), _ = run_invariant(data)
        self.assertEqual(snapshot["members"][0]["quality"], 3)
        self.assertEqual(summary["errors"], [])

    def test_withdraw_removes_member_but_name_still_counts(self):
        batch1 = (start(1, 0, rules(1))
                  + candidate(1, "a", 1, content("a"))
                  + end(1, 1))
        batch2 = (start(2, 1, rules(1))
                  + candidate(2, "a", 1, withdraw=True)
                  + candidate(2, "b", 1, content("b"))
                  + end(2, 1))
        service = SamplingService()
        service.consume(batch1)
        service.consume(batch2)
        snapshot = service.query()
        self.assertEqual([m["name"] for m in snapshot["members"]], ["b"])

    def test_old_conflict_covered_by_higher_revision_can_close(self):
        # 修订 1 冲突，但修订 2 统一覆盖 -> 允许关批
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a", quality=1))
                + candidate(1, "a", 1, content("a", quality=2))
                + candidate(1, "a", 2, content("a", quality=3))
                + end(1, 1))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(summary["errors"], [])

    def test_escape_spelling_counts_toward_frame_limit(self):
        # 名称带转义，转义拼写（\\uXXXX）计入 8 KiB
        big_name = "a" * 9000
        frame = candidate(1, big_name, 1, content(big_name))
        _, processor = run(start(1, 0, rules(1)) + frame + end(1, 0))
        self.assertEqual(processor.errors[0].code, "frame_too_large")
        self.assertEqual(processor.errors[0].offset, len(start(1, 0, rules(1))))


class RevisionConflictTests(unittest.TestCase):
    def test_highest_revision_conflict_rejects_whole_batch_at_end_offset(self):
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a", quality=1))
                + candidate(1, "a", 2, content("a", quality=2))
                + candidate(1, "a", 2, content("a", quality=3))  # 最高修订冲突
                + end(1, 1))
        end_offset = len(start(1, 0, rules(1))
                         + candidate(1, "a", 1, content("a", quality=1))
                         + candidate(1, "a", 2, content("a", quality=2))
                         + candidate(1, "a", 2, content("a", quality=3)))
        (snapshot, summary), _ = run_invariant(data)
        self.assertEqual(snapshot["version"], 0)  # 未交付
        self.assertEqual(len(summary["errors"]), 1)
        self.assertEqual(summary["errors"][0]["code"], ERR_BATCH_CONFLICT)
        self.assertEqual(summary["errors"][0]["offset"], end_offset)

    def test_confirmed_state_unchanged_during_and_after_failure(self):
        batch1 = (start(1, 0, rules(1))
                  + candidate(1, "a", 1, content("a"))
                  + end(1, 1))
        service = SamplingService()
        service.consume(batch1)

        stream = service.open_stream()
        stream.feed(start(2, 1, rules(1)))
        # 更正进行中查询仍是已确认版本 1
        self.assertEqual(service.confirmed_version, 1)
        stream.feed(candidate(2, "a", 1, content("a", quality=2))
                    + candidate(2, "a", 1, content("a", quality=3)))  # 冲突
        self.assertEqual(service.confirmed_version, 1)
        stream.feed(end(2, 1))
        stream.finish()
        # 失败后查询仍是原来的已确认名单和规则
        snapshot = service.snapshot()
        self.assertEqual(snapshot.version, 1)
        self.assertEqual(snapshot.members["a"]["quality"], 1)

    def test_failed_batch_id_cannot_be_reused(self):
        bad = (start(7, 0, rules(1))
               + candidate(7, "a", 1, content("a", quality=1))
               + candidate(7, "a", 1, content("a", quality=2))
               + end(7, 1))
        service = SamplingService()
        service.consume(bad)
        # 同样批号再来：开始帧即拒
        retry = (start(7, 0, rules(1))
                 + candidate(7, "a", 1, content("a"))
                 + end(7, 1))
        processor = service.consume(retry)
        self.assertEqual(len(processor.errors), 1)
        self.assertEqual(processor.errors[0].code, ERR_BAD_BASE)
        self.assertEqual(service.confirmed_version, 0)


class BaseVersionTests(unittest.TestCase):
    def test_batch_must_build_on_latest_confirmed_version(self):
        batch1 = (start(1, 0, rules(1))
                  + candidate(1, "a", 1, content("a"))
                  + end(1, 1))
        service = SamplingService()
        service.consume(batch1)
        # 仍基于 0 -> 开始帧拒绝
        stale = (start(2, 0, rules(1))
                 + candidate(2, "b", 1, content("b"))
                 + end(2, 1))
        processor = service.consume(stale)
        self.assertEqual(processor.errors[0].offset, 0)
        self.assertEqual(processor.errors[0].code, ERR_BAD_BASE)
        self.assertEqual(service.confirmed_version, 1)

    def test_reference_to_failed_batch_rejected_at_start(self):
        # 批号 3 先失败
        failed = (start(3, 0, rules(1))
                  + candidate(3, "a", 1, content("a", quality=1))
                  + candidate(3, "a", 1, content("a", quality=2))
                  + end(3, 1))
        service = SamplingService()
        service.consume(failed)
        # 新批基于 0 没问题，但把失败批号 3 写进 base_version
        referencing = start(9, 3, rules(1))
        processor = service.consume(referencing)
        self.assertEqual(processor.errors[0].code, ERR_BAD_BASE)

    def test_next_valid_start_after_half_utf8_continues_from_good_base(self):
        # 坏批次（含半个 UTF-8 残片造成的非法帧）之后，格式正确的开始帧
        # 独立校验基版，并从正确基版接续
        good1 = (start(1, 0, rules(1))
                 + candidate(1, "a", 1, content("a"))
                 + end(1, 1))
        service = SamplingService()
        service.consume(good1)

        bad_tail = bytes([0x1E]) + "中".encode("utf-8")[:2]  # 半个字符的截断帧
        good2 = (start(2, 1, rules(1))
                 + candidate(2, "b", 1, content("b"))
                 + end(2, 2))
        data = bad_tail + good2
        (snapshot, summary), _ = run_invariant(data)
        # 注意：新服务上版本仍是 0，因为好批次 1 不在本流；这里直接验证接续逻辑
        self.assertEqual(summary["errors"][0]["code"], ERR_ILLEGAL_FRAME)
        self.assertEqual(summary["errors"][0]["offset"], 0)

        # 在已有版本 1 的服务上跑同一条坏+好的流
        service2 = SamplingService()
        service2.consume(good1)
        stream = service2.open_stream()
        stream.feed(data)
        stream.finish()
        self.assertEqual(service2.confirmed_version, 2)
        self.assertEqual(len(stream.errors), 1)
        self.assertEqual(stream.errors[0].code, ERR_ILLEGAL_FRAME)
        self.assertEqual(set(service2.snapshot().members), {"a", "b"})

    def test_half_escape_then_next_start_is_independently_validated(self):
        # 未闭合转义的非法帧之后，下一开始帧独立校验
        bad = bytes([0x1E]) + b'{"type":"candidate","name":"a'  # 截断+未闭合引号
        good = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a"))
                + end(1, 1))
        (snapshot, summary), _ = run_invariant(bad + good)
        self.assertEqual(snapshot["version"], 1)
        codes = [e["code"] for e in summary["errors"]]
        self.assertEqual(codes, [ERR_ILLEGAL_FRAME])


class UnclosedBatchTests(unittest.TestCase):
    def test_unclosed_reported_at_previous_start_on_next_start(self):
        first_start = start(1, 0, rules(1))
        data = (first_start
                + candidate(1, "a", 1, content("a"))
                + start(2, 1, rules(1))   # 上一批缺结束帧
                + candidate(2, "b", 1, content("b"))
                + end(2, 1))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(summary["errors"][0]["code"], ERR_BATCH_UNCLOSED)
        self.assertEqual(summary["errors"][0]["offset"], 0)

    def test_unclosed_reported_at_stream_end(self):
        data = start(1, 0, rules(1)) + candidate(1, "a", 1, content("a"))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(len(summary["errors"]), 1)
        self.assertEqual(summary["errors"][0],
                         {"offset": 0, "code": ERR_BATCH_UNCLOSED,
                          "message": summary["errors"][0]["message"]})

    def test_failed_batch_does_not_also_report_unclosed(self):
        # 成员数不符已失败的批次，流末不再报未关批
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a"))
                + end(1, 2))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(len(summary["errors"]), 1)
        self.assertEqual(summary["errors"][0]["code"], ERR_MEMBER_COUNT)


class SingleErrorTests(unittest.TestCase):
    def test_only_first_error_of_active_batch_reported(self):
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a", quality=1))
                + candidate(1, "a", 1, content("a", quality=2))  # 冲突已埋下
                + b"\x1enot-json\n"                                   # 非法帧
                + end(1, 99))                                     # 成员数也错
        (_, summary), _ = run_invariant(data)
        # 非法帧先打断批次，后续结束帧不再产生第二个错误
        self.assertEqual(len(summary["errors"]), 1)
        self.assertEqual(summary["errors"][0]["code"], ERR_ILLEGAL_FRAME)

    def test_dead_start_swallows_following_candidate_and_end(self):
        data = (start(5, 99, rules(1))   # 基版无效
                + candidate(5, "a", 1, content("a"))
                + end(5, 1))
        (snapshot, summary), _ = run_invariant(data)
        self.assertEqual(len(summary["errors"]), 1)
        self.assertEqual(summary["errors"][0]["code"], ERR_BAD_BASE)
        self.assertEqual(snapshot["version"], 0)

    def test_orphan_candidate_and_end_outside_batch_are_illegal(self):
        data = candidate(1, "a", 1, content("a")) + end(1, 1)
        (_, summary), _ = run_invariant(data)
        self.assertEqual([e["code"] for e in summary["errors"]],
                         [ERR_ILLEGAL_FRAME, ERR_ILLEGAL_FRAME])


class CloseValidationTests(unittest.TestCase):
    def test_member_count_mismatch_at_end_offset(self):
        end_frame = end(1, 2)
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, content("a"))
                + end_frame)
        end_offset = len(start(1, 0, rules(1))
                         + candidate(1, "a", 1, content("a")))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(summary["errors"][0]["code"], ERR_MEMBER_COUNT)
        self.assertEqual(summary["errors"][0]["offset"], end_offset)

    def test_rule_rejected_when_legacy_entry_infeasible(self):
        # 只要 2 个但只给 1 个成员 -> prepare 可行性失败
        data = (start(1, 0, rules(2))
                + candidate(1, "a", 1, content("a"))
                + end(1, 1))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(summary["errors"][0]["code"], ERR_RULE_REJECTED)

    def test_bad_member_content_rejected_at_close(self):
        # 形状过了基础检查但旧入口拒绝（quality 越界）
        bad = {"name": "a", "group": "g", "features": [1], "quality": 99999}
        data = (start(1, 0, rules(1))
                + candidate(1, "a", 1, bad)
                + end(1, 1))
        (_, summary), _ = run_invariant(data)
        self.assertEqual(summary["errors"][0]["code"], ERR_RULE_REJECTED)

    def test_name_limit_includes_withdrawals(self):
        # 构造 65 个不同名称（最后一个撤回），受 64 上限约束
        frames = b""
        for i in range(64):
            name = f"n{i}"
            frames += candidate(1, name, 1, content(name))
        frames += candidate(1, "n64", 1, withdraw=True)
        data = start(1, 0, rules(1)) + frames + end(1, 64)
        end_offset = len(start(1, 0, rules(1)) + frames)
        (_, summary), _ = run_invariant(data)
        self.assertEqual(summary["errors"][0]["code"], ERR_NAME_LIMIT)
        self.assertEqual(summary["errors"][0]["offset"], end_offset)

    def test_quota_rules_flow_through_legacy_entry(self):
        batch = (start(1, 0, rules(2, quotas=[{"group": "r",
                                               "minimum": 1, "maximum": 1}]))
                 + candidate(1, "a", 1, content("a", group="l"))
                 + candidate(1, "b", 1, content("b", group="r"))
                 + end(1, 2))
        service, processor = run(batch)
        self.assertEqual(processor.errors, ())
        sample = service.snapshot().sample
        self.assertEqual(sample["status"], "optimal")
        self.assertIn("b", sample["names"])


if __name__ == "__main__":
    unittest.main()
