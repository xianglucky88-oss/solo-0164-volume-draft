"""处理器对外发出的不可变事件与确认版本快照。"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Commit:
    """一次成功关批后交付的完整确认状态。

    只有完整结束帧、成员数、规则及旧选样入口全部通过，且连接仍开放时，
    才会产生该事件；版本、名单和规则一起原子交付。
    """

    version: int
    members: tuple  # tuple[dict]，每项为完整候选内容（含 name）
    rules: dict
    sample: dict    # 旧选样入口结果：names/value/status/visited

    def as_dict(self):
        return {
            "version": self.version,
            "members": self.members,
            "rules": self.rules,
            "sample": self.sample,
        }


@dataclass
class _DeadStart:
    """基版无效的开始帧占位：其后到下一开始帧之间的候选/结束帧都被吞掉。"""

    offset: int
    batch_id: object = field(default=None)
