"""协议错误码与错误事件定义。"""

# 帧层错误：按该帧在原流中的起始字节报错
ERR_ILLEGAL_FRAME = "illegal_frame"        # 非法帧（空帧、非对象、JSON/UTF-8 无法解析、字段形状错）
ERR_FRAME_TOO_LARGE = "frame_too_large"    # 帧两端标记间超过 8 KiB
ERR_TRUNCATED_FRAME = "truncated_frame"    # 流末帧缺少结束换行

# 批次生命周期错误
ERR_BAD_BASE = "bad_base_version"          # 开始帧基版无效（含引用失败批次）
ERR_BATCH_CONFLICT = "batch_conflict"      # 最高修订号上同修订不同内容，整批拒绝
ERR_NAME_LIMIT = "name_limit_exceeded"     # 本批出现过的不同名称数超过旧上限（含撤回）
ERR_MEMBER_COUNT = "member_count_mismatch" # 结束帧有效成员数与实际不符
ERR_RULE_REJECTED = "rule_rejected"        # 规则校验失败或名单无法进入旧选样入口
ERR_BATCH_UNCLOSED = "batch_unclosed"      # 下一开始帧/流末时上一批仍缺结束帧

# 错误码 -> 面向人的中文说明
_MESSAGES = {
    ERR_ILLEGAL_FRAME: "非法帧：不是标记之间的单行合法 UTF-8 JSON 对象或字段形状无效",
    ERR_FRAME_TOO_LARGE: "帧超过 8 KiB 原始字节上限",
    ERR_TRUNCATED_FRAME: "截断帧：流结束时仍未遇到结束换行",
    ERR_BAD_BASE: "基版无效：必须基于最近一次确认的版本，且不能引用失败批次",
    ERR_BATCH_CONFLICT: "最高修订号存在同修订不同内容冲突，整批拒绝",
    ERR_NAME_LIMIT: "本批更正出现过的不同名称数超过旧名称数上限（含撤回）",
    ERR_MEMBER_COUNT: "结束帧声明的有效成员数与更正后的实际成员数不一致",
    ERR_RULE_REJECTED: "规则未通过或更正后的名单不能直接进入旧选样入口",
    ERR_BATCH_UNCLOSED: "上一批缺少结束帧，未关批",
}


class ProtocolError(Exception):
    """同步调用阶段抛出的编程类错误（区别于流内记录的协议错误事件）。"""


class FramingError(Exception):
    """帧层解析错误，携带错误码。"""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class ErrorEvent:
    """一次流内错误。

    offset 为报错帧在原始字节流中的起始字节位置（即起始 0x1E 的位置；
    关批校验失败按结束帧的起始字节）。
    """

    __slots__ = ("offset", "code", "message")

    def __init__(self, offset, code, message=None):
        self.offset = offset
        self.code = code
        self.message = message if message is not None else _MESSAGES.get(code, code)

    def __repr__(self):
        return f"ErrorEvent(offset={self.offset!r}, code={self.code!r})"

    def __eq__(self, other):
        if not isinstance(other, ErrorEvent):
            return NotImplemented
        return (self.offset == other.offset and self.code == other.code
                and self.message == other.message)

    def as_dict(self):
        return {"offset": self.offset, "code": self.code, "message": self.message}
