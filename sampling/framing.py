"""字节级流式分帧器。

帧由原始字节 0x1E 开始、换行 0x0A 结束，两端标记之间最多 8 KiB。
分帧只依赖字节，不依赖喂入数据块的切分方式：同一条流按整块、逐字节、
半个 UTF-8 字符或半个转义切分，产出的帧与错误位置完全一致。

分帧器不持有超过 8 KiB 的帧原文（外加一个字节的标记余量），
未闭合标记同样受此约束。
"""

from .errors import (ERR_FRAME_TOO_LARGE, ERR_ILLEGAL_FRAME, ERR_TRUNCATED_FRAME,
                     ErrorEvent)
from .types import FRAME_LIMIT, MARKER, TERMINATOR


# 分帧器内部状态
_GAP = "gap"          # 两帧之间，只允许空白间隙，等待下一个 0x1E
_IN_FRAME = "frame"   # 已见 0x1E，正在累积帧原文


class FrameSplitter:
    """把原始字节流切成 ``(起始偏移, 帧原文字节)`` 与帧层错误。

    用法：反复 :meth:`feed` 数据块，最后调用 :meth:`finish`。
    每个事件为二元组：

    * ``("frame", offset, payload)``：一个在标记之间闭合的帧；
    * ``("error", offset, ErrorEvent)``：帧层错误，offset 为出错帧的起始字节，
      间隙杂散字节按杂散段的起始字节报错。
    """

    def __init__(self):
        self._state = _GAP
        self._buf = bytearray()
        self._frame_start = 0     # 当前帧起始 0x1E 在原流中的绝对偏移
        self._gap_start = 0       # 间隙杂散字节段的起始偏移
        self._gap_reported = False  # 当前杂散段是否已报过非法帧
        self._over_limit = False  # 当前帧是否已越过 8 KiB
        self._frame_reported = False  # 当前帧是否已报过帧层错误
        self._pending = {}       # 起始偏移 -> 未闭合帧原文（供上层分类）
        self._offset = 0          # 已消费字节总数（下一字节的绝对偏移）

    def frame_payload(self, start_offset):
        """取出并移除未闭合帧在给定起始偏移处累积的原文；不存在返回 None。"""
        payload = self._pending.pop(start_offset, None)
        return None if payload is None else bytes(payload)

    def feed(self, chunk):
        events = []
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise TypeError("frame stream must be bytes-like")
        # 块内每字节都按其在原流中的绝对偏移定位，与切分方式无关
        base = self._offset
        for index, byte in enumerate(chunk):
            events.extend(self._on_byte(byte, base + index))
        self._offset += len(chunk)
        return events

    def finish(self):
        """流结束：截断帧、未闭合超限帧与未消费杂散字节在此报错。"""
        events = []
        if self._state == _GAP:
            # 间隙里残留的杂散字节（含半个 UTF-8 字符），尚未报告过才报
            if self._buf and not self._gap_reported:
                events.append(("error", self._gap_start,
                               ErrorEvent(self._gap_start, ERR_ILLEGAL_FRAME)))
            self._reset_gap()
        elif self._state == _IN_FRAME:
            # 起始标记之后没有遇到结束换行：截断；已报过超限则不重复
            if not self._frame_reported:
                self._pending[self._frame_start] = bytes(self._buf)
                events.append(("error", self._frame_start,
                               ErrorEvent(self._frame_start, ERR_TRUNCATED_FRAME)))
            self._reset_gap()
        return events

    # ---- 内部 -----------------------------------------------------------

    def _on_byte(self, byte, absolute_offset):
        if self._state == _GAP:
            if byte == MARKER:
                self._open_frame(absolute_offset)
                return ()
            # 间隙只容忍空白；其余字节累积，段首报错一次，驻留同样受 8 KiB 约束
            if not self._buf:
                self._gap_start = absolute_offset
                self._gap_reported = False
            if len(self._buf) < FRAME_LIMIT:
                self._buf.append(byte)
            if not self._gap_reported:
                # 杂散段的首个字节即确定该段非法，整段只报这一次
                self._gap_reported = True
                return [("error", self._gap_start,
                         ErrorEvent(self._gap_start, ERR_ILLEGAL_FRAME))]
            return ()
        # _IN_FRAME
        if byte == TERMINATOR:
            start = self._frame_start
            if self._over_limit:
                # 超限已在越过 8 KiB 时报过，闭合时不再重复
                event = None
            else:
                event = ("frame", start, bytes(self._buf))
            self._reset_gap()
            return (event,) if event is not None else ()
        if byte == MARKER:
            # 未闭合帧中途遇到新起始标记：旧帧非法（若已报错则不重复），
            # 从该标记重新开帧
            events = ()
            if not self._frame_reported:
                events = (("error", self._frame_start,
                           ErrorEvent(self._frame_start, ERR_ILLEGAL_FRAME)),)
            self._open_frame(absolute_offset)
            return events
        if self._over_limit:
            # 已报超限：不再驻留任何新原文，缓冲恒等于上限
            return ()
        self._buf.append(byte)
        if len(self._buf) > FRAME_LIMIT:
            self._over_limit = True
            self._frame_reported = True
            # 立即截到上限，保证解析额外驻留的帧原文也不超过 8 KiB
            del self._buf[FRAME_LIMIT:]
            return [("error", self._frame_start,
                     ErrorEvent(self._frame_start, ERR_FRAME_TOO_LARGE))]
        return ()
    def _open_frame(self, absolute_offset):
        self._state = _IN_FRAME
        self._buf = bytearray()
        self._frame_start = absolute_offset
        self._over_limit = False
        self._frame_reported = False

    def _reset_gap(self):
        self._state = _GAP
        self._buf = bytearray()
        self._gap_reported = False
        self._over_limit = False
        self._frame_reported = False
