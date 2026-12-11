"""选样服务：持有最近一次确认的名单、规则与选样结果。

查询在更正进行中以及失败后始终返回原来可用的已确认状态；
新版本只在完整结束帧、成员数、规则和旧选样入口全部通过后原子写入。
"""

import copy

from .errors import ProtocolError
from .events import Commit
from .processor import StreamProcessor


class Snapshot:
    """某一时刻的已确认状态（深拷贝，调用方修改不影响服务内部）。"""

    __slots__ = ("version", "members", "rules", "sample",
                 "used_batches", "failed_batches")

    def __init__(self, version, members, rules, sample,
                 used_batches, failed_batches):
        self.version = version
        self.members = members          # dict[name, content]
        self.rules = rules
        self.sample = sample
        self.used_batches = frozenset(used_batches)
        self.failed_batches = frozenset(failed_batches)

    def as_dict(self):
        return {
            "version": self.version,
            "members": tuple(self.members[name] for name in sorted(self.members)),
            "rules": copy.deepcopy(self.rules),
            "sample": copy.deepcopy(self.sample),
        }


class SamplingService:
    """增量更正选样服务。

    初始已确认版本为 0、空名单；第一批更正的基版必须为 0。
    每条不能重读的连接用 :meth:`open_stream` 取得一个独立处理器。
    """

    INITIAL_VERSION = 0

    def __init__(self, node_budget=20_000):
        self._node_budget = node_budget
        self._version = self.INITIAL_VERSION
        self._members = {}
        self._rules = None
        self._sample = None
        self._used_batches = set()   # 成功关批的批号
        self._failed_batches = set()  # 被拒绝批次的批号（含基版无效引用）

    # ---- 查询：任何时刻都返回最近一次确认状态 ---------------------------

    def snapshot(self):
        return Snapshot(
            self._version,
            copy.deepcopy(self._members),
            copy.deepcopy(self._rules),
            copy.deepcopy(self._sample),
            frozenset(self._used_batches),
            frozenset(self._failed_batches),
        )

    @property
    def confirmed_version(self):
        return self._version

    def query(self):
        """选样端查询入口：返回最近一次确认的名单、规则和选样结果。"""
        return self.snapshot().as_dict()

    # ---- 连接 -----------------------------------------------------------

    def open_stream(self):
        return StreamProcessor(self, node_budget=self._node_budget)

    def consume(self, data):
        """便捷方法：在一条新连接上消费完整字节流并关闭，返回处理器。"""
        processor = self.open_stream()
        processor.feed(data)
        processor.finish()
        return processor

    # ---- 处理器回调 ------------------------------------------------------

    def _commit(self, commit):
        if not isinstance(commit, Commit):
            raise ProtocolError("invalid commit")
        members_map = {}
        for member in commit.members:
            members_map[member["name"]] = copy.deepcopy(member)
        self._members = members_map
        self._rules = copy.deepcopy(commit.rules)
        self._sample = copy.deepcopy(commit.sample)
        self._version = commit.version
        self._used_batches.add(commit.version)

    def _mark_failed(self, batch_id):
        self._failed_batches.add(batch_id)
