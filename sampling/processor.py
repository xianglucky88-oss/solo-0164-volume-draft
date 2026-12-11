"""流处理器：在一条不能重读的连接上驱动整个增量更正协议。

设计目标：

* 处理器只按到达顺序消费字节，不支持重读；
* 同一条流无论按整块、逐字节、半字符还是半转义切分喂入，
  事件（确认交付与错误，含错误位置）完全一致；
* 更正进行中以及失败后，:class:`~sampling.service.SamplingService` 的已确认
  名单与规则保持原值，只有完整通过的关批才原子交付新版本。
"""

from .batch import BatchConflict, BatchState, NameLimitExceeded
from .errors import (ERR_BAD_BASE, ERR_BATCH_CONFLICT, ERR_BATCH_UNCLOSED,
                     ERR_ILLEGAL_FRAME, ERR_MEMBER_COUNT, ERR_NAME_LIMIT,
                     ERR_RULE_REJECTED, ERR_TRUNCATED_FRAME, ErrorEvent,
                     FramingError, ProtocolError)
from .events import Commit, _DeadStart
from .framing import FrameSplitter
from .legacy import run_legacy_entry
from .validation import CANDIDATE, END, START, parse_payload, validate


class StreamProcessor:
    """消费一条字节流并维护所属服务的确认状态。

    每次成功关批立即把新版本原子写入服务（连接仍开放，选样端可查询），
    并通过 :meth:`events` / :meth:`commits` / :meth:`errors` 暴露可观察结果。
    """

    def __init__(self, service, node_budget=20_000):
        self._service = service
        self._node_budget = node_budget
        self._splitter = FrameSplitter()
        self._active = None       # BatchState：健康的活动批
        self._dead = None         # _DeadStart：开始帧已被拒、吞掉后续帧
        self._aborted = None      # 被帧层错误打断的批号，吞掉其剩余帧
        self._events = []         # Commit 与 ErrorEvent，按发生顺序
        self._commits = []
        self._errors = []
        self._finished = False

    # ---- 对外观察 -------------------------------------------------------

    @property
    def events(self):
        return tuple(self._events)

    @property
    def commits(self):
        return tuple(self._commits)

    @property
    def errors(self):
        return tuple(self._errors)

    # ---- 喂入 -----------------------------------------------------------

    def feed(self, chunk):
        if self._finished:
            raise ProtocolError("stream already closed")
        for event in self._splitter.feed(chunk):
            kind = event[0]
            if kind == "frame":
                _, offset, payload = event
                self._on_frame(offset, payload)
            else:
                _, offset, error_event = event
                self._frame_layer_error(offset, error_event)
        return self

    def finish(self):
        """连接关闭：处理截断帧并对未关批做最终检查。"""
        if self._finished:
            raise ProtocolError("stream already closed")
        for event in self._splitter.finish():
            _, offset, error_event = event
            self._frame_layer_error(offset, error_event)
        if self._active is not None:
            self._report(ErrorEvent(self._active.start_offset, ERR_BATCH_UNCLOSED))
            self._active = None
        # _DeadStart/_aborted 已在其首个错误处报过，流末不再重复
        self._dead = None
        self._aborted = None
        self._finished = True
        return self

    # ---- 帧层错误 -------------------------------------------------------

    def _frame_layer_error(self, offset, error_event):
        """帧层错误会打断任何活动批：活动批只报这首个错误。"""
        if error_event.code == ERR_TRUNCATED_FRAME:
            error_event = self._classify_truncated(offset, error_event)
        if self._active is not None:
            # 记录被打断的批号，该批后续候选/结束帧一律吞掉，不再产生错误
            self._aborted = self._active.batch_id
            self._active.failed = True
            self._active = None
        self._dead = None
        self._report(error_event)

    def _classify_truncated(self, offset, original):
        """流末未闭合帧：内容能解析为合法 JSON 对象才算截断，否则是非法帧。

        分帧器只知道缺结束换行；UTF-8/JSON 是否成立在这里按帧原文判断，
        错误位置不变（仍是该帧起始字节）。
        """
        payload = self._splitter.frame_payload(offset)
        if payload is None:
            return original
        try:
            frame = validate(parse_payload(payload))
        except FramingError:
            return ErrorEvent(offset, ERR_ILLEGAL_FRAME)
        if frame["type"] not in (START, CANDIDATE, END):
            return ErrorEvent(offset, ERR_ILLEGAL_FRAME)
        return original

    # ---- 帧分派 ---------------------------------------------------------

    def _on_frame(self, offset, payload):
        try:
            frame = validate(parse_payload(payload))
        except FramingError as exc:
            self._frame_layer_error(offset, ErrorEvent(offset, exc.code))
            return
        kind = frame["type"]
        if kind == START:
            self._on_start(offset, frame)
        elif kind == CANDIDATE:
            self._on_candidate(offset, frame)
        else:
            self._on_end(offset, frame)

    def _on_start(self, offset, frame):
        # 新的格式正确开始帧独立校验基版；上一批若仍开放先报未关批
        if self._active is not None:
            self._report(ErrorEvent(self._active.start_offset, ERR_BATCH_UNCLOSED))
            self._active = None
        self._dead = None
        self._aborted = None

        snapshot = self._service.snapshot()
        batch_id = frame["batch_id"]
        base_version = frame["base_version"]
        if (base_version != snapshot.version
                or batch_id in snapshot.failed_batches
                or batch_id in snapshot.used_batches):
            self._report(ErrorEvent(offset, ERR_BAD_BASE))
            self._dead = _DeadStart(offset=offset, batch_id=batch_id)
            return
        self._active = BatchState(frame, offset, snapshot.members)

    def _on_candidate(self, offset, frame):
        if self._dead is not None:
            return
        if self._aborted is not None:
            if frame["batch_id"] == self._aborted:
                return
            self._aborted = None
        active = self._active
        if active is None:
            self._report(ErrorEvent(offset, ERR_ILLEGAL_FRAME))
            return
        if frame["batch_id"] != active.batch_id:
            self._fail_active(offset, ERR_ILLEGAL_FRAME)
            return
        active.add_candidate(frame)

    def _on_end(self, offset, frame):
        if self._dead is not None:
            if frame["batch_id"] == self._dead.batch_id:
                self._dead = None
            return
        if self._aborted is not None:
            if frame["batch_id"] == self._aborted:
                self._aborted = None
            return
        active = self._active
        if active is None:
            self._report(ErrorEvent(offset, ERR_ILLEGAL_FRAME))
            return
        if frame["batch_id"] != active.batch_id:
            self._fail_active(offset, ERR_ILLEGAL_FRAME)
            return
        self._close_batch(offset, active, frame["member_count"])

    # ---- 关批 -----------------------------------------------------------

    def _close_batch(self, offset, active, declared_count):
        # 1. 最高修订冲突 -> 整批拒绝
        if active.highest_revision_conflict() is not None:
            self._fail_active(offset, ERR_BATCH_CONFLICT)
            return
        # 2. 名称数上限（含撤回）
        try:
            active.check_name_limit()
        except NameLimitExceeded:
            self._fail_active(offset, ERR_NAME_LIMIT)
            return
        # 3. 应用更正得到有效成员（基版在开始帧已固定）
        try:
            members_map = active.apply()
        except BatchConflict:
            self._fail_active(offset, ERR_BATCH_CONFLICT)
            return
        # 4. 成员数核对
        if declared_count != len(members_map):
            self._fail_active(offset, ERR_MEMBER_COUNT)
            return
        # 5/6. 规则与名单必须能直接进入旧选样入口并完成选样
        members = tuple(members_map[name] for name in sorted(members_map))
        try:
            _, _, result_dict = run_legacy_entry(members, active.rules,
                                                 node_budget=self._node_budget)
        except (ValueError, TypeError):
            self._fail_active(offset, ERR_RULE_REJECTED)
            return

        commit = Commit(
            version=active.batch_id,
            members=members,
            rules=active.rules,
            sample=result_dict,
        )
        self._service._commit(commit)
        active.closed = True
        self._active = None
        self._commits.append(commit)
        self._events.append(commit)

    def _fail_active(self, offset, code):
        active = self._active
        if active is None or active.failed:
            return
        active.failed = True
        self._service._mark_failed(active.batch_id)
        self._active = None
        self._report(ErrorEvent(offset, code))

    # ---- 工具 -----------------------------------------------------------

    def _report(self, error_event):
        self._errors.append(error_event)
        self._events.append(error_event)
