"""最小对照：单分片、无必选、无类别限制，逐名单核对（新 Gram 引擎）。"""
import sys
from fractions import Fraction

sys.path.insert(0, '/workspace')

from volumedraft.shard import (
    build_shard, FrozenPool, make_query, make_record,
    merge_shards, run_query, reference_moments,
)
from volumedraft.shard.pool import PublicCandidate


def case(records, size, head):
    categories = ('x',)
    shard = build_shard('S', 'p', categories, 1, 8, records, (),
                        tuple(r.name for r in records))
    public = tuple(PublicCandidate(r.name, 'x', 'optional') for r in records)
    pool = FrozenPool('p', dim=len(records[0].features), ridge=Fraction(1),
                      categories=categories, public=public, shards=(shard,))
    query = make_query(size, {'x': (0, 8)}, head)
    result = run_query(pool, query)
    reference = reference_moments({r.name: r for r in records}, pool, query, Fraction(1))
    print('engine Z =', result.total_score, ' ref Z =', reference.total_score,
          ' status', result.status, reference.status)
    assert result.total_score == reference.total_score
    assert result.legal_list_count == reference.legal_list_count
    assert result.gradient_mean == reference.gradient_mean
    assert result.covariance == reference.covariance
    print('OK')


case([
    make_record('a', 'x', (1, 0), 1, quality=2),
    make_record('b', 'x', (1, 0), 0, quality=1),
], 1, (1, 1))

case([
    make_record('a', 'x', (1, 0), 1, quality=2),
    make_record('b', 'x', (1, 0), 0, quality=1),
], 2, (1, 1))

case([
    make_record('a', 'x', (1, 0), 1),
    make_record('b', 'x', (0, 1), 0),
    make_record('c', 'x', (1, 1), 1),
], 2, (1, 1))
print('ALL MINIMAL OK')
