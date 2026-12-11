"""字节级分帧器单元测试。"""

import unittest

from sampling.errors import (ERR_FRAME_TOO_LARGE, ERR_ILLEGAL_FRAME,
                             ERR_TRUNCATED_FRAME)
from sampling.framing import FrameSplitter
from sampling.types import FRAME_LIMIT, MARKER, TERMINATOR

from tests.helpers import all_splits, encode


def run_splitter(data, splits):
    splitter = FrameSplitter()
    events = []
    for piece in splits:
        events.extend(splitter.feed(piece))
    events.extend(splitter.finish())
    return events


class FramingTests(unittest.TestCase):
    def test_basic_frame_roundtrip(self):
        data = encode({"a": 1}) + encode({"b": 2})
        for splits in all_splits(data):
            events = run_splitter(data, splits)
            frames = [e for e in events if e[0] == "frame"]
            self.assertEqual(len(frames), 2)
            self.assertEqual(frames[0][1], 0)
            self.assertEqual(frames[1][1], len(encode({"a": 1})))

    def test_offsets_are_absolute_stream_positions(self):
        first = encode({"x": "y"})
        second = encode({"z": 1})
        events = run_splitter(first + second, [first + second])
        self.assertEqual(events[0][0], "frame")
        self.assertEqual(events[0][1], 0)
        self.assertEqual(events[1][1], len(first))

    def test_limit_boundary_8192_allowed_8193_rejected(self):
        # 两端标记之间恰好 FRAME_LIMIT 字节合法
        payload = b" " * FRAME_LIMIT
        ok = bytes([MARKER]) + payload + bytes([TERMINATOR])
        events = run_splitter(ok, [ok])
        self.assertEqual([e[0] for e in events], ["frame"])

        too_long = bytes([MARKER]) + b" " * (FRAME_LIMIT + 1) + bytes([TERMINATOR])
        events = run_splitter(too_long, [too_long])
        self.assertEqual(events[0][0], "error")
        self.assertEqual(events[0][1], 0)
        self.assertEqual(events[0][2].code, ERR_FRAME_TOO_LARGE)

    def test_overlimit_reported_at_frame_start_even_byte_by_byte(self):
        data = bytes([MARKER]) + b"a" * (FRAME_LIMIT + 5) + bytes([TERMINATOR])
        for splits in all_splits(data):
            events = run_splitter(data, splits)
            errors = [e for e in events if e[0] == "error"]
            self.assertEqual(len(errors), 1)
            self.assertEqual(errors[0][1], 0)
            self.assertEqual(errors[0][2].code, ERR_FRAME_TOO_LARGE)

    def test_truncated_at_stream_end(self):
        data = bytes([MARKER]) + b'{"type":"start"}'
        for splits in all_splits(data):
            events = run_splitter(data, splits)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0][0], "error")
            self.assertEqual(events[0][1], 0)
            self.assertEqual(events[0][2].code, ERR_TRUNCATED_FRAME)

    def test_half_utf8_char_at_end_reports_illegal(self):
        # 一个完整帧之后，流末残留半个 UTF-8 字符：内容无法解码，归非法帧
        good = encode({"ok": True})
        tail = "中".encode("utf-8")[:2]
        data = good + tail
        for splits in all_splits(data):
            events = run_splitter(data, splits)
            self.assertEqual(events[0][0], "frame")
            self.assertEqual(events[0][1], 0)
            self.assertEqual(events[1][0], "error")
            self.assertEqual(events[1][1], len(good))
            self.assertEqual(events[1][2].code, ERR_ILLEGAL_FRAME)

    def test_unclosed_frame_then_new_marker(self):
        # 未闭合帧中途出现下一个起始标记：旧帧非法，新帧独立成帧
        data = (bytes([MARKER]) + b'{"a":1' + bytes([MARKER])
                + b'{"b":2}' + bytes([TERMINATOR]))
        for splits in all_splits(data):
            events = run_splitter(data, splits)
            self.assertEqual(events[0][0], "error")
            self.assertEqual(events[0][1], 0)
            self.assertEqual(events[0][2].code, ERR_ILLEGAL_FRAME)
            self.assertEqual(events[1][0], "frame")
            self.assertEqual(events[1][1], len(b'\x1e{"a":1'))

    def test_stray_bytes_between_frames(self):
        data = encode({"a": 1}) + b"garbage" + encode({"b": 2})
        events = run_splitter(data, [data])
        self.assertEqual(events[0][0], "frame")
        stray = events[1]
        self.assertEqual(stray[0], "error")
        self.assertEqual(stray[1], len(encode({"a": 1})))
        self.assertEqual(stray[2].code, ERR_ILLEGAL_FRAME)
        self.assertEqual(events[2][0], "frame")

    def test_chunk_invariance(self):
        pieces = [
            encode({"type": "start", "batch_id": 1, "base_version": 0,
                    "rules": {"sample_size": 1}}),
            encode({"type": "candidate", "batch_id": 1, "name": "α",
                    "revision": 1,
                    "content": {"name": "α", "group": "g", "features": [1]}}),
            encode({"type": "end", "batch_id": 1, "member_count": 1}),
        ]
        data = b"".join(pieces)
        reference = run_splitter(data, [data])
        for splits in all_splits(data):
            self.assertEqual(run_splitter(data, splits), reference)


if __name__ == "__main__":
    unittest.main()
