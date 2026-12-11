"""运行一轮分步训练：换版、资格更正、回执归档、确认与名额交付。

一轮 = 若干步，每步有名额人数、站内上下限、强制与禁选名单；所有步骤加在一起
必须满足整轮各站名额，同一真实样本一轮最多参加一步。每一步的名单按调用方的固定
优先顺序排列，并取比较时最靠前、且仍能完成全部剩余步骤的合法名单。

已确认步骤计入整轮且不可撤销。计划因资格更正而换版（版本标签递增）；旧计划的
迟到或重复回执不参与新一步，也不会把旧步再应用。确认时按确认前同一版参数和整个
名单的无截距线性头平均平方损失求整体梯度，按指定正有理步长做一次下降，并交付
更新后参数与剩余名额。
"""

from dataclasses import dataclass
from fractions import Fraction

from . import material as training
from .quota import Quota
from .receipt import Receipt, as_receipt
from .schedule import NoLegalList, registry, select
from .step import Step

class TrainingError(ValueError):
    """分步训练的输入或状态不成立。"""

class Conflict(TrainingError):
    """同一样本身份携带了不同的训练资料。"""

class MissingMaterial(TrainingError):
    """当前入选样本的有效训练资料尚未到齐。"""

class Finished(TrainingError):
    """所有步骤都已确认，不能再继续。"""

@dataclass(frozen=True)
class Allowance:
    """整轮剩余名额：剩余席位总数与各站剩余下限、上限。"""
    seats: int
    groups: tuple[tuple[str,int,int],...]

    def as_dict(self):
        return {'seats':self.seats,'groups':{group:[low,high] for group,low,high in self.groups}}

@dataclass(frozen=True)
class Confirmation:
    """一次确认交付的名单、整体梯度、下降后参数、损失与剩余名额。"""
    plan: str
    index: int
    names: tuple[str,...]
    gradient: tuple[Fraction,...]
    parameters: tuple[Fraction,...]
    remaining: Allowance
    loss: Fraction

def _is_batch(value):
    if isinstance(value,(dict,)) or isinstance(value,Receipt):
        return False
    if isinstance(value,(tuple,list)):
        return not (len(value) == 4 and isinstance(value[0],str) and isinstance(value[1],str))
    return True

class TrainingRound:
    """一轮分步训练的计划版本与已确认状态。"""

    __slots__ = ('_registry','_steps','_eligibility','_quotas','_priority','_confirmed',
                 '_used','_parameters','_revision','_version','_archive','_materials')

    def __init__(self,samples,steps,quotas=(),priority=None,initial=None):
        self._registry = registry(samples)
        if not self._registry:
            raise TrainingError('a training round needs at least one sample')
        self._steps = self._step_tuple(steps)
        self._eligibility = [frozenset(self._registry)] * len(self._steps)
        self._quotas = self._quota_tuple(quotas)
        self._priority = self._priority_tuple(priority)
        if initial is None:
            self._parameters = None
        else:
            values = tuple(training.exact(value) for value in initial)
            if not values:
                raise TrainingError('initial parameters must not be empty')
            self._parameters = values
        self._confirmed = []
        self._used = ()
        self._materials = {}
        self._revision = 1
        self._version = self._label(1)
        self._archive = {self._version:{}}

    @staticmethod
    def _label(revision):
        return f'v{revision}'

    @staticmethod
    def _step_tuple(steps):
        steps = tuple(steps)
        if not steps:
            raise TrainingError('a training round needs at least one step')
        if len(steps) > 8 or any(not isinstance(step,Step) for step in steps):
            raise TrainingError('invalid step plan')
        return steps

    @staticmethod
    def _quota_tuple(quotas):
        quotas = tuple(quotas)
        if any(not isinstance(q,Quota) for q in quotas):
            raise TrainingError('invalid round quotas')
        if len({q.group for q in quotas}) != len(quotas):
            raise TrainingError('duplicate round quota')
        return quotas

    def _priority_tuple(self,priority):
        if priority is None:
            return tuple(sorted(self._registry))
        if any(not isinstance(name,str) or name not in self._registry for name in priority):
            raise TrainingError('unknown priority sample')
        if len(set(priority)) != len(priority):
            raise TrainingError('duplicate priority sample')
        return tuple(priority)

    def __repr__(self):
        return f'<training round {self._version} {self.index}/{len(self._steps)} steps>'

    @property
    def version(self):
        """当前计划版本标签，回执须引用它。"""
        return self._version

    @property
    def index(self):
        """下一个待确认步骤的序号，也等于已确认步骤数。"""
        return len(self._confirmed)

    @property
    def steps(self):
        """整轮步骤定义。"""
        return self._steps

    @property
    def quotas(self):
        """整轮各站名额。"""
        return self._quotas

    @property
    def priority(self):
        """调用方给出的固定样本优先顺序。"""
        return self._priority

    @property
    def samples(self):
        return tuple(self._registry[name] for name in sorted(self._registry))

    @property
    def confirmed(self):
        """已确认步骤的交付记录。"""
        return tuple(self._confirmed)

    @property
    def used(self):
        """已确认步骤消费的样本身份，按确认顺序排列。"""
        return self._used

    @property
    def remaining_steps(self):
        return self._steps[self.index:]

    @property
    def parameters(self):
        return () if self._parameters is None else self._parameters

    @property
    def status(self):
        """open 可继续，complete 全部确认，blocked 无合法剩余名单。"""
        if self.index == len(self._steps):
            return 'complete'
        try:
            self.names
        except NoLegalList:
            return 'blocked'
        return 'open'

    @property
    def names(self):
        """当前步骤按优先顺序排列且余步仍可完成的合法名单。"""
        if self.index == len(self._steps):
            raise Finished('all training steps are already confirmed')
        return select(self.samples,self.remaining_steps,self._eligibility[self.index:],
                      self._quotas,self._priority,self._used)

    def deliver(self,receipts):
        """归档一批分片回执，返回被本计划版本接受的数量。

        属于其他计划版本的回执不参与当前步骤（旧计划的迟到回执直接忽略，
        也不会把旧步再应用）；同号同料重复回执幂等接受；同号异料立刻报告冲突。
        回执到达顺序与分片方式不影响归档结果。
        """
        if not _is_batch(receipts):
            receipts = (receipts,)
        staged = dict(self._archive[self._version])
        accepted = 0
        for raw in tuple(receipts):
            try:
                item = as_receipt(raw)
            except ValueError:
                raise TrainingError('expected training receipts') from None
            if item.plan != self._version:
                continue
            if item.sample not in self._registry:
                raise TrainingError('receipt for unknown training sample')
            known = staged.get(item.sample,self._materials.get(item.sample))
            if known is not None and known != item.material():
                raise Conflict(f'conflicting training material for sample {item.sample!r}')
            if item.sample not in staged and item.sample not in self._materials:
                accepted += 1
            staged[item.sample] = item.material()
        self._archive[self._version] = staged
        return accepted

    def confirm(self):
        """确认当前步骤，一并交付名单、整体梯度、下降后参数与剩余名额。"""
        if self.index == len(self._steps):
            raise Finished('all training steps are already confirmed')
        try:
            names = self.names
        except NoLegalList:
            raise TrainingError('no legal training list remains') from None
        store = self._archive[self._version]
        missing = tuple(name for name in names if name not in store)
        if missing:
            raise MissingMaterial(f'training material missing for {missing!r}')
        materials = tuple(store[name] for name in names)
        width = self._width(materials)
        base = self._parameters if self._parameters is not None else self._baseline_width()
        if materials:
            gradient = training.gradient(base,materials)
            loss = training.mean_squared_loss(base,materials)
        else:
            gradient = tuple(Fraction(0) for _ in range(width))
            loss = Fraction(0)
        parameters = training.descend(base,gradient,self._steps[self.index].rate)
        for name,material in zip(names,materials,strict=True):
            self._materials[name] = material
        consumed = self._used + names
        record = Confirmation(self._version,self.index,names,gradient,parameters,
                              self._allowance(consumed,self.index + 1),loss)
        self._confirmed.append(record)
        self._used = consumed
        self._parameters = parameters
        return record

    def _width(self,materials):
        widths = {len(item.features) for item in materials}
        if len(widths) > 1:
            raise TrainingError('selected training materials disagree on dimension')
        if widths:
            width = widths.pop()
            if self._parameters is not None and len(self._parameters) != width:
                raise TrainingError('selected training materials disagree with the plan dimension')
            return width
        if self._parameters is not None:
            return len(self._parameters)
        return len(self._baseline_width())

    def _baseline_width(self):
        """确认前同一版参数须与资料同宽；首步尚无参数时按已归档资料的宽度定基线。"""
        if self._parameters is not None:
            return tuple(Fraction(0) for _ in range(len(self._parameters)))
        widths = {len(item.features) for item in list(self._archive[self._version].values())}
        if len(widths) > 1:
            raise TrainingError('training materials disagree on dimension')
        if not widths:
            return ()
        return tuple(Fraction(0) for _ in range(widths.pop()))

    def _allowance(self,consumed,start):
        seats = sum(step.size for step in self._steps[start:])
        counted = {}
        for name in consumed:
            group = self._registry[name].group
            counted[group] = counted.get(group,0) + 1
        rows = tuple((q.group,max(q.minimum - counted.get(q.group,0),0),
                      max(q.maximum - counted.get(q.group,0),0))
                     for q in sorted(self._quotas,key=lambda q:q.group))
        return Allowance(seats,rows)

    def allowance(self):
        """整轮剩余名额。"""
        return self._allowance(self._used,self.index)

    def revise(self,steps=None,eligibility=None,quotas=None,priority=None):
        """前一步确认后更正剩余计划或资格，换版并返回新版本标签。

        只有剩余步骤可以更正；已确认步骤不可撤销，其样本保持已消费。
        """
        if self.index == len(self._steps):
            raise Finished('all training steps are already confirmed')
        remaining = len(self._steps) - self.index
        new_steps = tuple(self._steps[self.index:]) if steps is None else self._step_tuple(steps)
        if len(new_steps) != remaining:
            raise TrainingError('revised plan must cover exactly the remaining steps')
        new_eligibility = tuple(self._eligibility[self.index:]) if eligibility is None else tuple(
            frozenset(names) for names in eligibility)
        if len(new_eligibility) != remaining:
            raise TrainingError('every remaining step needs an eligibility set')
        for names in new_eligibility:
            if frozenset(names) - frozenset(self._registry):
                raise TrainingError('unknown eligible sample')
        for step,names in zip(new_steps,new_eligibility,strict=True):
            if not frozenset(step.required) <= names:
                raise TrainingError('required sample is not eligible')
            if step.size > len(names - frozenset(self._used)):
                raise TrainingError('step needs more samples than are eligible')
        new_quotas = self._quotas if quotas is None else self._quota_tuple(quotas)
        new_priority = self._priority if priority is None else self._priority_tuple(priority)
        self._steps = self._steps[:self.index] + new_steps
        self._eligibility = list(self._eligibility[:self.index]) + list(new_eligibility)
        self._quotas = new_quotas
        self._priority = new_priority
        self._revision += 1
        self._version = self._label(self._revision)
        self._archive[self._version] = {}
        return self._version

    def receipts(self,version=None):
        """按计划版本查看已归档的回执资料。"""
        return dict(self._archive[self._version if version is None else version])
