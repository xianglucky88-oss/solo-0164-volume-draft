"""随机化模糊测试：多分片、随机头/配额/质量/标签下与穷举精确一致。"""

import random
import sys
from fractions import Fraction

sys.path.insert(0, '/workspace')

from volumedraft.shard import (
    build_shard, FrozenPool, PublicCandidate, make_record,
    merge_shards, run_query, reference_moments,
)
from volumedraft.shard.pool import NO_LEGAL_LIST


def random_pool(rng, dim, categories, n_candidates):
    names = [f'c{i}' for i in range(n_candidates)]
    records = []
    # 保证每个公开类别至少出现一次。
    cat_sequence = list(categories) + [
        categories[rng.randrange(len(categories))]
        for _ in range(n_candidates - len(categories))]
    rng.shuffle(cat_sequence)
    for i, name in enumerate(names):
        cat = cat_sequence[i]
        features = tuple(rng.randint(-3, 3) for _ in range(dim))
        label = rng.randint(-2, 2)
        quality = rng.randint(1, 4)
        record = make_record(name, cat, features, label, quality=quality)
        records.append(record)
    # 拆成 2-3 个站点。
    shuffled = records[:]
    rng.shuffle(shuffled)
    groups = [[] for _ in range(rng.choice((2, 3)))]
    for i, record in enumerate(shuffled):
        groups[i % len(groups)].append(record)
    shards = []
    sid = 0
    for group in groups:
        if not group:
            continue
        opt = tuple(r.name for r in group)
        shards.append(build_shard(
            f'S{sid}', 'pool', categories, 1, 8, group, (), opt))
        sid += 1
    public = tuple(PublicCandidate(r.name, r.category, 'optional')
                   for r in records)
    pool = FrozenPool('pool', dim, Fraction(1), tuple(categories),
                      public, tuple(shards))
    return pool, {r.name: r for r in records}


def main():
    rng = random.Random(20261210)
    trials = 0
    for _ in range(60):
        dim = rng.choice((1, 2, 3))
        categories = ('x',) if dim == 1 else ('x', 'y')
        n = rng.randint(max(1, len(categories)), 8)
        pool, records = random_pool(rng, dim, categories, n)
        merged = merge_shards(pool.shards, pool.dim, 8)
        for _ in range(4):
            size = rng.randint(1, n)
            head = tuple(rng.randint(-2, 2) for _ in range(dim))
            bounds = {c: (rng.randint(0, size), rng.randint(0, size) + size)
                      for c in categories}
            # 保证 lo<=hi。
            bounds = {c: (min(lo, hi), max(lo, hi)) for c, (lo, hi) in bounds.items()}
            query = __import__('volumedraft.shard', fromlist=['make_query']).make_query(
                size, bounds, head)
            result = run_query(pool, query, merged)
            reference = reference_moments(records, pool, query, Fraction(1))
            assert result.status == reference.status
            if result.status == NO_LEGAL_LIST:
                continue
            assert result.total_score == reference.total_score
            assert result.legal_list_count == reference.legal_list_count
            assert result.gradient_mean == reference.gradient_mean
            assert result.covariance == reference.covariance
            trials += 1
    print(f'fuzz OK: {trials} legal-pool/query combinations exact')


if __name__ == '__main__':
    main()
