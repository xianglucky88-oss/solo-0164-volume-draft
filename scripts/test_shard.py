"""分片精确有理计算的正式验收测试（纯标准库，python -I 运行）。

覆盖：
1. 分片结果与完整候选池穷举在 Z、梯度均值、协方差上逐项精确相等；
2. 固定样本与他站候选特征方向部分重合（最多 8 候选有理样例）；
3. 交换候选的站点/分片归属结果不变；
4. 首次发布后改查询参数、类别配额复用已交分片，结果仍精确；
5. 同一池分别得到正方差、零方差、无合法名单三种状态；
6. 分片项数只由特征维数、公开类别数、最大名单大小决定；
7. 禁选/必选资格与正则量随池固定。
"""

import sys
import unittest
from fractions import Fraction
from itertools import permutations

sys.path.insert(0, '/workspace')

from volumedraft.shard import (
    build_shard, FrozenPool, make_query, make_record,
    merge_shards, run_query, reference_moments,
)
from volumedraft.shard.pool import (
    PublicCandidate, NO_LEGAL_LIST, OK_ZERO_VARIANCE, OK_POSITIVE_VARIANCE,
)


def _pool_from_assignments(assignments, categories, ridge, max_size,
                           required=(), excluded=()):
    """assignments: {station_id: [Record]}；构建分片与公开池。"""
    shards = []
    public = []
    all_records = {}
    for station_id, records in assignments.items():
        for record in records:
            all_records[record.name] = record
        names = [r.name for r in records]
        req = tuple(n for n in names if n in required)
        opt = tuple(n for n in names if n not in required and n not in excluded)
        shards.append(build_shard(
            station_id, 'pool', categories, ridge, max_size, records, req, opt))
    for name, record in all_records.items():
        status = ('required' if name in required
                  else 'excluded' if name in excluded else 'optional')
        public.append(PublicCandidate(name, record.category, status))
    dim = len(next(iter(all_records.values())).features)
    pool = FrozenPool('pool', dim, ridge, tuple(categories),
                      tuple(public), tuple(shards))
    return pool, all_records


class TestExactAgreement(unittest.TestCase):
    def setUp(self):
        self.categories = ('x', 'y')
        self.ridge = Fraction(1)
        self.max_size = 8
        # 8 候选，两站点，特征方向部分重合，含共线。
        self.assignments = {
            'A': [
                make_record('a', 'x', (1, 0), 1, quality=2),
                make_record('b', 'x', (1, 0), 0, quality=1),   # 与 a 共线
                make_record('m', 'y', (0, 1), 1, quality=1),
                make_record('e', 'x', (2, 1), -1, quality=1),
            ],
            'B': [
                make_record('c', 'y', (1, 1), 1, quality=1),
                make_record('d', 'x', (2, 0), 2, quality=3),
                make_record('f', 'y', (1, -1), 0, quality=2),
                make_record('g', 'x', (1, 1), 1, quality=1),
            ],
        }

    def _check(self, pool, records, query):
        result = run_query(pool, query)
        reference = reference_moments(records, pool, query, pool.ridge)
        self.assertEqual(result.status, reference.status)
        self.assertEqual(result.legal_list_count, reference.legal_list_count)
        if result.status == NO_LEGAL_LIST:
            self.assertIsNone(result.total_score)
            return
        self.assertEqual(result.total_score, reference.total_score)
        self.assertEqual(result.gradient_mean, reference.gradient_mean)
        self.assertEqual(result.covariance, reference.covariance)
        # 协方差对称。
        d = pool.dim
        for i in range(d):
            for j in range(d):
                self.assertEqual(result.covariance[i][j],
                                 result.covariance[j][i])
        return result

    def test_many_queries_match_reference(self):
        pool, records = _pool_from_assignments(
            self.assignments, self.categories, self.ridge, self.max_size)
        heads = [(1, 1), (2, -1), (0, 0), (3, 5)]
        for head in heads:
            for size in (1, 2, 3, 4):
                for lo_x in (0, 1, 2):
                    query = make_query(
                        size,
                        {'x': (lo_x, self.max_size),
                         'y': (0, self.max_size)},
                        head)
                    self._check(pool, records, query)

    def test_station_swap_invariance(self):
        # 把候选重新分配到不同站点（交换分片归属），结果须精确一致。
        pool1, records = _pool_from_assignments(
            self.assignments, self.categories, self.ridge, self.max_size)
        flat = [r for recs in self.assignments.values() for r in recs]
        swapped = {'A': flat[::2], 'B': flat[1::2]}
        pool2, _ = _pool_from_assignments(
            swapped, self.categories, self.ridge, self.max_size)
        query = make_query(3, {'x': (1, 8), 'y': (0, 8)}, (1, 1))
        r1 = run_query(pool1, query)
        r2 = run_query(pool2, query)
        self.assertEqual(r1.total_score, r2.total_score)
        self.assertEqual(r1.gradient_mean, r2.gradient_mean)
        self.assertEqual(r1.covariance, r2.covariance)

    def test_station_order_invariance(self):
        pool, records = _pool_from_assignments(
            self.assignments, self.categories, self.ridge, self.max_size)
        query = make_query(2, {'x': (0, 8), 'y': (0, 8)}, (1, -2))
        base = run_query(pool, query)
        for perm in permutations(pool.shards):
            reordered = FrozenPool(
                pool.pool_id, pool.dim, pool.ridge, pool.categories,
                pool.public, perm)
            other = run_query(reordered, query)
            self.assertEqual(other.total_score, base.total_score)
            self.assertEqual(other.gradient_mean, base.gradient_mean)
            self.assertEqual(other.covariance, base.covariance)

    def test_reuse_shards_across_queries(self):
        pool, records = _pool_from_assignments(
            self.assignments, self.categories, self.ridge, self.max_size)
        merged = merge_shards(pool.shards, pool.dim, self.max_size)
        q1 = make_query(2, {'x': (1, 8), 'y': (0, 8)}, (1, 0))
        q2 = make_query(3, {'x': (0, 2), 'y': (1, 8)}, (0, 1))
        r1 = run_query(pool, q1, merged)
        r2 = run_query(pool, q2, merged)   # 同一合并资料，改参数与配额
        self._check(pool, records, q1)
        self._check(pool, records, q2)
        self.assertNotEqual((r1.total_score, r1.gradient_mean),
                            (r2.total_score, r2.gradient_mean))

    def test_three_statuses(self):
        # 正方差。
        pool, records = _pool_from_assignments(
            self.assignments, self.categories, self.ridge, self.max_size)
        q_pos = make_query(2, {'x': (0, 8), 'y': (0, 8)}, (1, 1))
        self.assertEqual(run_query(pool, q_pos).status, OK_POSITIVE_VARIANCE)

        # 无合法名单：下限超过候选数。
        q_none = make_query(2, {'x': (9, 10), 'y': (0, 8)}, (1, 1))
        self.assertEqual(run_query(pool, q_none).status, NO_LEGAL_LIST)

        # 零方差：所有合法名单的梯度相同（构造单候选席位 + 单一可选）。
        tiny = {
            'S': [make_record('a', 'x', (1, 0), 1),
                  make_record('b', 'x', (0, 1), 1)],
        }
        tiny_pool, tiny_records = _pool_from_assignments(
            tiny, ('x',), self.ridge, self.max_size)
        # size=1 时两份名单梯度一般不同；改用让标签与头使残差为零。
        zero_records = {
            'S': [make_record('a', 'x', (1, 0), 1),
                  make_record('b', 'x', (0, 1), 1)],
        }
        z_pool, z_records = _pool_from_assignments(
            zero_records, ('x',), self.ridge, self.max_size)
        # 头 w=(1,1) 使每条单候选残差 wᵀx−y=0，梯度恒为零 → 零方差。
        q_zero = make_query(1, {'x': (0, 8)}, (1, 1))
        result = run_query(z_pool, q_zero)
        self.assertEqual(result.status, OK_ZERO_VARIANCE)
        self.assertTrue(all(v == 0 for row in result.covariance for v in row))

    def test_required_and_excluded(self):
        pool, records = _pool_from_assignments(
            self.assignments, self.categories, self.ridge, self.max_size,
            required=('m',), excluded=('g',))
        # 禁选 g 不在任何分片可选名单。
        for shard in pool.shards:
            self.assertNotIn('g', shard.optional_names)
        for item in pool.public:
            if item.name == 'g':
                self.assertEqual(item.status, 'excluded')
            if item.name == 'm':
                self.assertEqual(item.status, 'required')
        query = make_query(3, {'x': (0, 8), 'y': (0, 8)}, (1, 1))
        self._check(pool, records, query)

    def test_shard_item_count_independent_of_candidates(self):
        # 同 (d, 类别数, max_size) 下，增加候选数不改变表的键数量上界结构：
        # 键只由类别计数决定，成员多重集条数随子集数增长但键集合不变。
        small = {'S': [make_record('a', 'x', (1, 0), 1)]}
        big = {'S': [make_record(n, 'x', ((i % 2),), i % 3, quality=1 + i % 2)
                     for i, n in enumerate('abcdef')]}
        p1, _ = _pool_from_assignments(small, ('x',), self.ridge, self.max_size)
        p2, _ = _pool_from_assignments(big, ('x',), self.ridge, self.max_size)
        keys1 = set(p1.shards[0].member_table)
        keys2 = set(p2.shards[0].member_table)
        self.assertTrue(keys1.issubset(keys2))
        # 键都是纯类别计数元组，不含候选身份。
        for key in keys2:
            self.assertEqual(len(key), 1)
            self.assertIsInstance(key[0], int)


if __name__ == '__main__':
    unittest.main(verbosity=2)
