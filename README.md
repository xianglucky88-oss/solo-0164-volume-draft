# Volume Draft

面向为向量标注挑选多样性批次的模型工程师。输入为整数表征、加权行质量、批大小及每类配额。库返回满足配额的批次、精确 Gram 行列式及搜索完成状态。

## 运行

使用 Python **3.11.2**，仅依赖标准库。在仓库根目录直接运行示例。

```sh
python3 -B -m volumedraft greedy
python3 -B -m volumedraft --help
```

准备好基础镜像后可以离线构建和执行。`PYTHON_IMAGE` 可指向本地已有的等版本镜像标签。

```sh
docker build --pull=false --network=none -t volume-draft:local .
docker run --rm --network none volume-draft:local
```

## API 示例

```python
from volumedraft import Candidate, Policy, Quota, prepare, solve, verify

rows = (Candidate("a", "left", (4, 0)), Candidate("b", "left", (3, 0)),
        Candidate("c", "right", (0, 3)))
batch = prepare(rows, Policy(2, quotas=(Quota("right", 1, 1),)))
result = solve(batch)
assert verify(batch, result)
print(result.names, result.value, result.status)  # ('a', 'c') 170 optimal
```

[产品规格](PROJECT_SPEC.md)列出边界、模块职责和公开工作流。示例会核对可观察结果。

## 分片离线汇总与精确有理梯度统计

`volumedraft.shard` 支持各站在报齐候选资料后离线：原始特征与逐条标签
留在站点，查询端只接收按类别计数键控的固定大小分片，对同一冻结候选池
反复指定非空名单大小、类别上下限与无截距线性头。

体积分值沿用原规则 `score(L)=det(λI+Σ q_i²x_ix_iᵀ)`，质量只影响体积
分值；梯度用原始特征、标签与给定头按样本等权平均平方损失计算。全部结果
为精确有理数（`fractions.Fraction`），并区分三种状态：无合法名单
（`no_legal_list`）、梯度恰好零波动（`ok_zero_variance`）、有正波动
（`ok_positive_variance`）。

```python
from fractions import Fraction
from volumedraft.shard import (
    build_shard, FrozenPool, PublicCandidate, make_record, make_query,
    merge_shards, run_query, reference_moments,
)

records = [make_record('a', 'x', (1, 0), 1, quality=2),
           make_record('b', 'x', (1, 0), 0),
           make_record('c', 'y', (1, 1), 1)]
shard = build_shard('S', 'pool', ('x', 'y'), ridge=1, max_size=8,
                    records=records, required_names=(),
                    optional_names=('a', 'b', 'c'))
public = tuple(PublicCandidate(r.name, r.category, 'optional') for r in records)
pool = FrozenPool('pool', dim=2, ridge=Fraction(1),
                  categories=('x', 'y'), public=public, shards=(shard,))
merged = merge_shards(pool.shards, pool.dim, 8)   # 一次合并，反复查询

query = make_query(2, {'x': (0, 8), 'y': (0, 8)}, head=(1, 1))
result = run_query(pool, query, merged)
# result.total_score：所有合法名单体积分值总和（Fraction）
# result.gradient_mean / result.covariance：精确有理梯度均值与完整协方差
# 与持有完整候选池的独立穷举逐元素精确一致：
reference = reference_moments({r.name: r for r in records}, pool, query, Fraction(1))
assert result.total_score == reference.total_score
assert result.covariance == reference.covariance
```

分片表的键只含逐类别计数（整数元组），键数受
`(max_size+1)^(类别数)` 封顶，与候选条数无关；同一冻结池更换查询头或
类别配额时直接复用已合并资料，无需站点重新参与。验收测试见
`scripts/test_shard.py`（`python3 -I scripts/test_shard.py`）。

