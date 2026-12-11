"""协议常量与基础校验小工具。"""

MARKER = 0x1E          # 帧起始字节（Record Separator）
TERMINATOR = 0x0A      # 帧结束字节（换行）
FRAME_LIMIT = 8192     # 两端标记之间最多 8 KiB 原始字节（空白与转义拼写计入）
NAME_LIMIT = 64        # 旧选样入口的候选/名称上限，也是单批更正名称数上限


def is_int(value):
    """严格整数判定：bool 不是整数。"""
    return type(value) is int


def is_positive_int(value):
    return type(value) is int and value > 0
