"""单个更正批次的累积状态与修订号规则。

规则要点：

* 修订号为正整数，同名候选以本批最高修订号为准；
* 同修订同内容的重送只计一次，同修订不同内容记为冲突；
* 最高修订号上仍有冲突则整批拒绝；已被更高修订覆盖的旧冲突允许关批；
* 本批出现过的不同名称（含撤回）受旧名称数上限约束。
"""

from .types import NAME_LIMIT


class BatchConflict(Exception):
    """最高修订号上存在同修订不同内容冲突。"""


class NameLimitExceeded(Exception):
    """本批出现过的不同名称数超过旧上限。"""


def _signature(frame):
    if frame.get("withdraw"):
        return ("withdraw",)
    return ("content", _freeze(frame["content"]))


def _freeze(value):
    if isinstance(value, dict):
        return ("dict", tuple(sorted((key, _freeze(item)) for key, item in value.items())))
    if isinstance(value, list):
        return ("list", tuple(_freeze(item) for item in value))
    return ("scalar", value)


class BatchState:
    def __init__(self, start_frame, start_offset, base_members):
        self.start_offset = start_offset
        self.batch_id = start_frame["batch_id"]
        self.base_version = start_frame["base_version"]
        self.rules = start_frame["rules"]
        # 开始帧时刻固定的基版名单：本批只能基于这个已确认版本
        self.base_members = base_members
        # name -> list[(revision, signature, frame)]，按到达顺序
        self.entries = {}
        self.failed = False
        self.closed = False

    @property
    def names_touched(self):
        return len(self.entries)

    def add_candidate(self, frame):
        """累积候选帧；返回 True 表示新计入，False 表示同修订同内容重送。"""
        name = frame["name"]
        revision = frame["revision"]
        signature = _signature(frame)
        bucket = self.entries.setdefault(name, [])
        for old_revision, old_signature, _ in bucket:
            if old_revision == revision and old_signature == signature:
                return False
        bucket.append((revision, signature, frame))
        return True

    def check_name_limit(self):
        if self.names_touched > NAME_LIMIT:
            raise NameLimitExceeded(self.names_touched)

    def highest_revision_conflict(self):
        """返回任一在最高修订号上仍冲突的名称，没有则返回 None。"""
        for name, bucket in self.entries.items():
            top = max(revision for revision, _, _ in bucket)
            top_signatures = {signature for revision, signature, _ in bucket
                              if revision == top}
            if len(top_signatures) > 1:
                return name
        return None

    def apply(self):
        """以开始帧固定的基版名单为底应用本批更正，返回更正后的成员字典。

        未更正的候选沿用基版。
        """
        conflict = self.highest_revision_conflict()
        if conflict is not None:
            raise BatchConflict(conflict)

        members = dict(self.base_members)
        for name, bucket in self.entries.items():
            top = max(revision for revision, _, _ in bucket)
            # 最高修订无冲突，签名唯一
            _, signature, frame = next(item for item in bucket if item[0] == top)
            if signature[0] == "withdraw":
                members.pop(name, None)
            else:
                members[name] = frame["content"]
        return members
