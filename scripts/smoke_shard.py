"""手工冒烟：两个站点、共线特征、必选/禁选，对照穷举参考实现。"""

import sys
from fractions import Fraction

sys.path.insert(0, '/workspace')

from volumedraft.shard import (
    build_shard, FrozenPool, make_query, make_record,
    merge_shards, run_query, reference_moments,
)
from volumedraft.shard.pool import PublicCandidate


def build_pool():
    categories = ('x', 'y')
    station_a_records = [
        make_record('a', 'x', (1, 0), 1, quality=2),
        make_record('b', 'x', (1, 0), 0, quality=1),   # 与 a 共线
        make_record('m', 'y', (0, 1), 1, quality=1),   # 必选
    ]
    station_b_records = [
        make_record('c', 'y', (1, 1), 1, quality=1),
        make_record('d', 'x', (2, 0), 2, quality=3),
        make_record('z', 'y', (0, 1), 0, quality=1),   # 禁选（无资格）
    ]
    shard_a = build_shard(
        'A', 'p1', categories, ridge=1, max_size=8,
        records=station_a_records,
        required_names=('m',), optional_names=('a', 'b'))
    shard_b = build_shard(
        'B', 'p1', categories, ridge=1, max_size=8,
        records=station_b_records,
        required_names=(), optional_names=('c', 'd'))
    public = (
        PublicCandidate('a', 'x', 'optional'),
        PublicCandidate('b', 'x', 'optional'),
        PublicCandidate('c', 'y', 'optional'),
        PublicCandidate('d', 'x', 'optional'),
        PublicCandidate('m', 'y', 'required'),
        PublicCandidate('z', 'y', 'excluded'),
    )
    pool = FrozenPool('p1', dim=2, ridge=Fraction(1), categories=categories,
                      public=public, shards=(shard_a, shard_b))
    records_by_name = {r.name: r for r in station_a_records + station_b_records}
    return pool, records_by_name


def main():
    pool, records_by_name = build_pool()
    merged = merge_shards(pool.shards, pool.dim, 8)
    query = make_query(3, {'x': (1, 3), 'y': (0, 2)}, (1, 1))
    result = run_query(pool, query, merged)
    reference = reference_moments(records_by_name, pool, query, pool.ridge)

    print('shard   :', result.status, result.legal_list_count, result.total_score)
    print('reference:', reference.status, reference.legal_list_count, reference.total_score)
    assert result.status == reference.status
    assert result.legal_list_count == reference.legal_list_count
    assert result.total_score == reference.total_score
    assert result.gradient_mean == reference.gradient_mean
    assert result.covariance == reference.covariance
    print('mean     :', result.gradient_mean)
    print('cov      :', result.covariance)
    print('SMOKE OK')


if __name__ == '__main__':
    main()
