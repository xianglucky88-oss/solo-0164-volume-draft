"""站点离线汇总：原始特征/标签不出站，分片与查询头无关。

站点上交三类按类别计数键控的资料：

- W：坐标单元 Gram（体积分的主子式系数），键只含逐类别计数；
- full：每个可选子集的 r×r 纯 Gram 多重集（含质量加权向量），
  供查询端做行列式主子式展开与跨站分块合并；
- member：每个可选子集成员的 head 无关矩（x、yx、xx 三元组），
  供查询端用任意线性头合成名单级梯度均值与协方差。

质量 q_i 只进 Gram（体积权重），梯度负载只用原始 x_i、y_i。
必选/禁选/资格与正则量随候选池固定；分片不含查询头，可被任意
查询参数与类别配额复用。
"""

from dataclasses import dataclass
from fractions import Fraction

from .gramspace import extend_gram
from .fulltable import build_gram_table
from .moments import build_member_table
from .keys import w_key, add_counts, sum_counts, zero_counts
from .pool import Record


def _scale_matrix(matrix, factor):
    return tuple(tuple(value * factor for value in row) for row in matrix)


def _gram_from_unit(unit_gram, dim):
    """从度 1 坐标单元 {( (a,),(b,) ): coef} 重建 d×d Gram。"""
    gram = _zero_matrix(dim)
    rows = [list(row) for row in gram]
    for (left, right), coef in unit_gram.items():
        if len(left) == 1 and len(right) == 1:
            rows[left[0]][right[0]] = coef
    return tuple(tuple(row) for row in rows)


def _zero_vector(dim):
    return tuple(Fraction(0) for _ in range(dim))


def _zero_matrix(dim):
    return tuple(tuple(Fraction(0) for _ in range(dim)) for _ in range(dim))


def _outer(left, right):
    return tuple(tuple(a * b for b in right) for a in left)


def _add_vectors(left, right):
    return tuple(a + b for a, b in zip(left, right, strict=True))


def _add_matrices(left, right):
    return tuple(tuple(a + b for a, b in zip(lrow, rrow, strict=True))
                 for lrow, rrow in zip(left, right, strict=True))


def _w_dp(records, category_index, max_size):
    zero = zero_counts(sorted(category_index))
    table = {w_key(zero): {((), ()): Fraction(1)}}
    dim = len(records[0].features)
    for record in records:
        q2 = record.quality * record.quality
        cat = category_index[record.category]
        next_table = {key: dict(gram) for key, gram in table.items()}
        for counts, gram in table.items():
            if sum_counts(counts) >= max_size:
                continue
            key = w_key(add_counts(counts, cat))
            addition = extend_gram(gram, record.features, q2, dim)
            existing = next_table.get(key)
            if existing is None:
                next_table[key] = addition
            else:
                for cell_key, coef in addition.items():
                    existing[cell_key] = existing.get(cell_key, Fraction(0)) + coef
                next_table[key] = {k: v for k, v in existing.items() if v}
        table = next_table
    return table


@dataclass(frozen=True)
class StationShard:
    """一个站点交齐后即可离线的冻结分片（与查询头无关）。"""
    station_id: str
    pool_id: str
    categories: tuple
    dim: int
    ridge: Fraction
    max_size: int
    optional_names: tuple
    required_names: tuple
    w_table: dict
    member_table: dict
    full_table: dict
    required_w: dict
    required_vectors: tuple
    required_members: tuple
    required_u: tuple
    required_v: tuple
    required_xx: tuple
    optional_x_sum: tuple
    optional_yx_sum: tuple
    optional_xx_sum: tuple
    optional_y2xx_sum: tuple
    optional_members: tuple

    def check_pool(self, pool):
        if self.pool_id != pool.pool_id or self.dim != pool.dim:
            raise ValueError('分片与候选池不匹配')
        if self.ridge != pool.ridge or tuple(self.categories) != tuple(pool.categories):
            raise ValueError('分片的正则量或公开类别与候选池不一致')
        pool_names = {item.name for item in pool.public}
        if not set(self.optional_names) <= pool_names or not set(self.required_names) <= pool_names:
            raise ValueError('分片出现候选池未知的候选名称')
        if set(self.optional_names) & set(self.required_names):
            raise ValueError('必选与可选名单重叠')

    def item_counts(self):
        return {
            'w_keys': len(self.w_table),
            'member_keys': len(self.member_table),
            'full_keys': len(self.full_table),
        }


def build_shard(station_id, pool_id, categories, ridge, max_size, records,
                required_names, optional_names):
    """构建与查询头无关的分片。"""
    categories = tuple(categories)
    category_index = {category: j for j, category in enumerate(categories)}
    if not records:
        raise ValueError('站点至少持有一条候选记录')
    dim = len(records[0].features)
    if any(len(record.features) != dim for record in records):
        raise ValueError('特征维数不一致')
    if any(not isinstance(record, Record) for record in records):
        raise ValueError('站点记录类型非法')
    by_name = {record.name: record for record in records}
    missing = (set(required_names) | set(optional_names)) - set(by_name)
    if missing:
        raise ValueError(f'分片声明的候选缺少本地记录: {sorted(missing)}')
    if set(required_names) & set(optional_names):
        raise ValueError('必选与可选名单重叠')

    required = [by_name[name] for name in sorted(required_names)]
    optional = [by_name[name] for name in sorted(optional_names)]
    if len(required) + len(optional) > max_size:
        raise ValueError('本地候选条数超过库允许的最大名单大小')
    ridge = Fraction(ridge)
    if ridge <= 0:
        raise ValueError('对角正则量必须为正')

    w_table = _w_dp(optional, category_index, max_size)
    member_table = build_member_table(
        optional, category_index, max_size, dim)

    required_w = {((), ()): Fraction(1)}
    required_u, required_v = _zero_vector(dim), _zero_vector(dim)
    required_xx = _zero_matrix(dim)
    required_vectors = ()
    required_members = []
    seed_counts = [0 for _ in categories]
    for record in required:
        required_w = extend_gram(required_w, record.features,
                                 record.quality * record.quality, dim)
        required_u = _add_vectors(required_u, record.features)
        required_v = _add_vectors(
            required_v, tuple(record.label * v for v in record.features))
        required_xx = _add_matrices(required_xx, _outer(record.features, record.features))
        required_vectors = required_vectors + (
            tuple(record.quality * v for v in record.features),)
        required_members.append((
            tuple(record.features),
            tuple(record.label * v for v in record.features),
            _outer(record.features, record.features)))
        seed_counts[category_index[record.category]] += 1
    seed_gram = _gram_from_unit(required_w, dim)
    # 分片满阶表只存可选纯 Gram 集合（无 λ、无种子）；必选种子与正则量
    # 由查询端全局统一加入，避免跨站重复。
    full_table = build_gram_table(optional, category_index, max_size, dim)

    x_sum = [_zero_vector(dim) for _ in categories]
    yx_sum = [_zero_vector(dim) for _ in categories]
    xx_sum = [_zero_matrix(dim) for _ in categories]
    y2xx_sum = [_zero_matrix(dim) for _ in categories]
    optional_members = [[] for _ in categories]
    for record in optional:
        j = category_index[record.category]
        x = record.features
        x_sum[j] = _add_vectors(x_sum[j], x)
        yx = tuple(record.label * v for v in x)
        yx_sum[j] = _add_vectors(yx_sum[j], yx)
        xx = _outer(x, x)
        xx_sum[j] = _add_matrices(xx_sum[j], xx)
        y2xx_sum[j] = _add_matrices(
            y2xx_sum[j], _scale_matrix(xx, record.label * record.label))
        optional_members[j].append((tuple(x), yx, xx))

    return StationShard(
        station_id=station_id, pool_id=pool_id, categories=categories, dim=dim,
        ridge=ridge, max_size=max_size,
        optional_names=tuple(sorted(optional_names)),
        required_names=tuple(sorted(required_names)),
        w_table=w_table, member_table=member_table,
        full_table=full_table,
        required_w=required_w, required_vectors=required_vectors,
        required_members=tuple(required_members),
        required_u=required_u, required_v=required_v,
        required_xx=required_xx,
        optional_x_sum=tuple(x_sum), optional_yx_sum=tuple(yx_sum),
        optional_xx_sum=tuple(xx_sum), optional_y2xx_sum=tuple(y2xx_sum),
        optional_members=tuple(tuple(m) for m in optional_members))
