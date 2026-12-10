"""冻结候选池的分片离线汇总与查询端精确有理梯度统计。

体积分值沿用 Volume Draft 原规则：对名单 L，

    score(L) = det(λI + Σ_{i∈L} q_i² x_i x_iᵀ)

其中 x_i 为原始整数/有理特征行，q_i 为样本质量（只影响体积分值，
不进入梯度），λ 为随候选池固定的对角正则量。

本子包在不汇集任何原始特征或逐条标签的前提下，交付：

- 所有合法名单的体积分值总和 Z；
- 体积分值加权的、样本等权平均平方损失对无截距线性头的梯度均值；
- 该梯度的完整协方差矩阵。

全部结果以精确有理数（fractions.Fraction）给出，并区分
「无合法名单」与「梯度恰好零波动」两种状态。
"""

from .pool import (
    FrozenPool, ShardQuery, QueryResult, PublicCandidate, Record,
    CategoryBounds, make_query, make_record,
    NO_LEGAL_LIST, OK_ZERO_VARIANCE, OK_POSITIVE_VARIANCE,
)
from .station import build_shard, StationShard
from .merge import merge_shards
from .engine import run_query
from .reference import reference_moments, reference_score

__all__ = (
    'FrozenPool', 'ShardQuery', 'QueryResult', 'PublicCandidate', 'Record',
    'CategoryBounds', 'make_query', 'make_record',
    'NO_LEGAL_LIST', 'OK_ZERO_VARIANCE', 'OK_POSITIVE_VARIANCE',
    'build_shard', 'StationShard',
    'merge_shards', 'run_query',
    'reference_moments', 'reference_score',
)
