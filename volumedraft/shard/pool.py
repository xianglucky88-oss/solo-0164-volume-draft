"""冻结候选池、候选记录与查询参数的声明。

原始特征和逐条标签只存在于站点本地；FrozenPool 在查询端只持有
公开元数据（名称、类别、资格状态、必选/禁选）和分片汇总。
"""

from dataclasses import dataclass, field
from fractions import Fraction

from .rationals import rational, rational_vector, positive_rational


# 三种可观察终态：无合法名单 / 有名单但梯度零波动 / 有正波动。
NO_LEGAL_LIST = 'no_legal_list'
OK_ZERO_VARIANCE = 'ok_zero_variance'
OK_POSITIVE_VARIANCE = 'ok_positive_variance'


@dataclass(frozen=True)
class Record:
    """站点持有的一条候选：原始特征、标签与质量均不出站。"""
    name: str
    category: str
    features: tuple[Fraction, ...]
    label: Fraction
    quality: Fraction = Fraction(1)

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError('候选名称必须为非空字符串')
        if not isinstance(self.category, str) or not self.category:
            raise ValueError('候选类别必须为非空字符串')
        if len(set(self.features)) == 0:
            raise ValueError('候选必须有特征')
        if self.quality <= 0:
            raise ValueError('样本质量必须为正有理数')


def make_record(name, category, features, label, quality=1):
    return Record(
        name=name,
        category=category,
        features=rational_vector(features),
        label=rational(label),
        quality=positive_rational(quality),
    )


@dataclass(frozen=True)
class CategoryBounds:
    """一次查询中某类别的席位上下限（含端点）。"""
    minimum: int
    maximum: int

    def __post_init__(self):
        if type(self.minimum) is not int or type(self.maximum) is not int:
            raise ValueError('类别配额必须为整数')
        if not 0 <= self.minimum <= self.maximum:
            raise ValueError('类别配额上下限非法')


@dataclass(frozen=True)
class ShardQuery:
    """对同一冻结池反复下发的查询参数：非空名单大小、类别配额、无截距线性头。"""
    size: int
    bounds: dict[str, CategoryBounds]
    head: tuple[Fraction, ...]

    def __post_init__(self):
        if type(self.size) is not int or self.size < 1:
            raise ValueError('名单大小必须为正整数（非空名单）')
        if not isinstance(self.bounds, dict) or not self.bounds:
            raise ValueError('必须为每个公开类别给出上下限')
        if any(not isinstance(bound, CategoryBounds) for bound in self.bounds.values()):
            raise ValueError('类别配额类型非法')
        if any(not isinstance(value, Fraction) for value in self.head):
            raise ValueError('线性头必须是有理向量')
        if not self.head:
            raise ValueError('线性头不能为空')


def make_query(size, raw_bounds, raw_head):
    bounds = {
        category: CategoryBounds(minimum=lo, maximum=hi)
        for category, (lo, hi) in raw_bounds.items()
    }
    return ShardQuery(size=size, bounds=bounds, head=rational_vector(raw_head))


@dataclass(frozen=True)
class QueryResult:
    """一次查询的精确有理交付。"""
    status: str
    total_score: Fraction | None
    gradient_mean: tuple[Fraction, ...] | None
    covariance: tuple[tuple[Fraction, ...], ...] | None
    legal_list_count: int
    reused_shards: tuple[str, ...] = field(default_factory=tuple)

    def as_rational_strings(self):
        from .rationals import dump_number
        if self.status == NO_LEGAL_LIST:
            return {
                'status': self.status,
                'legal_list_count': 0,
                'total_score': None,
                'gradient_mean': None,
                'covariance': None,
            }
        return {
            'status': self.status,
            'legal_list_count': self.legal_list_count,
            'total_score': dump_number(self.total_score),
            'gradient_mean': [dump_number(v) for v in self.gradient_mean],
            'covariance': [[dump_number(v) for v in row] for row in self.covariance],
        }


@dataclass(frozen=True)
class PublicCandidate:
    """可公开的候选元数据；不含特征、标签与质量。"""
    name: str
    category: str
    status: str  # 'optional' | 'required' | 'excluded'


@dataclass(frozen=True)
class FrozenPool:
    """查询端持有的冻结池：公开元数据 + 全局固定量 + 分片集合。"""
    pool_id: str
    dim: int
    ridge: Fraction
    categories: tuple[str, ...]
    public: tuple[PublicCandidate, ...]
    shards: tuple  # tuple[StationShard]

    def __post_init__(self):
        names = [item.name for item in self.public]
        if len(names) != len(set(names)):
            raise ValueError('候选名称在池内必须唯一')
        seen_categories = {item.category for item in self.public}
        if set(self.categories) != seen_categories:
            raise ValueError('公开类别与候选类别不一致')
        shard_ids = [shard.station_id for shard in self.shards]
        if len(shard_ids) != len(set(shard_ids)):
            raise ValueError('分片站点标识必须唯一')
        for shard in self.shards:
            shard.check_pool(self)
