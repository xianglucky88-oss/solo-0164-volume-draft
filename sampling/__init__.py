"""增量更正选样服务。

录入端在一条不能重读的连接上，以 0x1E 开始、换行结束的单行 UTF-8 JSON 帧
分批提交增量更正；选样端可随时查询最近一次确认的名单、规则与选样结果。

公开接口见 :class:`SamplingService` 与 :class:`StreamProcessor`。
"""

from .errors import ErrorEvent, ProtocolError
from .events import Commit
from .processor import StreamProcessor
from .service import SamplingService
from .types import FRAME_LIMIT, MARKER, TERMINATOR

__all__ = (
    "SamplingService",
    "StreamProcessor",
    "ProtocolError",
    "Commit",
    "ErrorEvent",
    "FRAME_LIMIT",
    "MARKER",
    "TERMINATOR",
)
