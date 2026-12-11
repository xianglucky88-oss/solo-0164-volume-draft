# 送标服务：坐标块分片的精确多样性评分与离线复核

本目录在既有 `volumedraft` 精确 Gram 体积评分（质量加权特征行 + 正整数对角正则
`ridge` + Bareiss 整数行列式，空批行列式为 1）之上，新增“送标服务”子包
[`volumedraft/delivery/`](volumedraft/delivery/)，覆盖题目要求的完整链路：

```
同版登记(Registry) → 各站持有互不重叠坐标块、站内计算块 Gram 资料
   → 封存归档(SealArchive) → 评分端成批评分(Report)
   → 复核端仅凭 原始查询 + 登记 + 封存资料 + 报告 离线逐项核验(Review)
```

仅依赖 Python 3.11 标准库，不改动旧十个工作流的任何可观察结果。

## 三个核心数值

对一条查询（版本 `v`、正则 `λ`、冻结参考批 `R`（1–4 行，含登记行质量）、
所选坐标块集合 `B`、排除参考行名单 `E⊆R`、候选 `c`（带行质量 `q_c`））：

1. **参考批原分（分母）**

   `D_R(B) = det( A_R )`，其中 `A[i][j] = q_i q_j · Σ_{k∈B} x_{i,k} x_{j,k} + λ·[i=j]`，
   坐标只取所选块覆盖的维度。

2. **加入候选的精确倍率**

   `add_ratio(c) = D_{R∪{c}}(B) / D_R(B)`，以约分 `Fraction`
   （`{num, den, text}`）给出，同时给出分子整数分 `add_score`。

3. **排除指定参考行后相对缩减参考批的精确倍率**

   `R' = R \ E`；`reduced_reference_score = D_{R'}(B)`
   （`R'` 为空时按旧口径取 `1`），
   `reduced_add_ratio(c) = D_{R'∪{c}}(B) / D_{R'}(B)`。

排名规则与旧 `ranking.py` 一致：倍率降序，同分按候选 id 字典序。

分布式正确性来自 Gram 的可加性：块资料只携带**原始坐标的块内内积贡献**
`G_b[i][j]=Σ_{k∈range(b)} x_i,k x_j,k`；评分端把所选块相加后统一施加
登记质量与一次对角正则，数学上等价于把完整特征行投影到所选坐标后调用旧入口
`volumedraft.gram.gram` + `volumedraft.determinant.bareiss`。
`tests/test_delivery.py::PartitionEquivalenceTests` 在 5 种划片、
多组质量/正则、正负坐标、候选乱序与重送/填充包装下逐字段比对集中式旧评分。

## 协议 JSON 形状

### 登记 `registry.json`（同版）

```json
{
  "schema": "volumedraft.registry/v1",
  "version": "v1",
  "ridge": 1,
  "reference": [{"id": "r1", "quality": 2}, {"id": "r2", "quality": 1}],
  "blocks": [
    {"block_id": "b0", "start": 0, "end": 2, "station_id": "st-a"},
    {"block_id": "b1", "start": 2, "end": 4, "station_id": "st-b"}
  ],
  "stations": [
    {"station_id": "st-a", "blocks": ["b0"]},
    {"station_id": "st-b", "blocks": ["b1"]}
  ]
}
```

校验：参考成员 1–4 行且 id 唯一；质量与 `ridge` 为 1..1000 整数；
块区间 `0≤start<end` 且互不重叠；站点对块的归属一致。

### 查询 `queries.json`

顶层可以是 `{"queries": [...]}` 或查询列表。每条查询：

```json
{
  "query_id": "q-full",
  "version": "v1",
  "as_of": "2026-12-11T05:00:00Z",
  "reference_ids": ["r1", "r2"],
  "candidates": [{"id": "cA", "quality": 1}, {"id": "cB", "quality": 1}],
  "blocks": {"selected": ["b0", "b1"], "excluded": []},
  "exclude_refs": []
}
```

也支持扁平键 `selected_blocks` / `excluded_blocks` /
`excluded_reference_ids`，以及 `select_all_blocks + excluded_blocks` 写法。
`as_of` 是过期判定与离线复核的固定评分时刻（不使用复核机墙上时钟）。

### 块资料信封（各站交付）

站点在站内用原始坐标切片调用 `build_block_material`（或 CLI `station`），
产出的信封只含块 Gram 聚合，不含原始坐标：

```json
{
  "schema": "volumedraft.block-material/v1",
  "version": "v1",
  "material_id": "mat-...",
  "station_id": "st-a",
  "block_id": "b0",
  "range": [0, 2],
  "width": 2,
  "rows": ["r1", "r2", "cA"],
  "gram": [[16, 0, 0], [0, 9, 0], [0, 0, 0]],
  "expires_at": "2099-01-01T00:00:00Z",
  "padding": false,
  "content_sha256": "<canonical-json-sha256>"
}
```

### 报告 `reports.json`

批次文档 `{"schema": ".../delivery-batch/v1", "reports": [...]}`；
每条报告含 `scope`（块集合/排除块/排除名单/参考成员的回显）、
`block_status`、`status`（`ok`/`blocked`）、`errors`、
`items[]`（每个候选的六个精确整数/有理数字段与 `rank`）、`ranking`、
`material_sources` 与批次级 `material_ingestion` 摄入统计。

## 资料治理规则（稳定错误码）

| 情形 | 处理 | 状态/码 |
| --- | --- | --- |
| 查询显式排除的块 | 不要求资料、不参与计算 | `block_status[bid]="excluded"` |
| 所选块无任何可用资料 | 仅该查询 blocked | `block_missing` |
| 同版同块两份语义内容不同 | 块冲突，仅阻止选该块的查询 | `block_conflict` |
| 所选块资料全部过期（`as_of >= expires_at`） | 不计入 | `block_expired` |
| 填充整包 `padding:true/kind:"padding"` 或 `padding_rows` | 整包忽略 / 剥离填充行 | 摄入事件 `padding_ignored` |
| 完全相同资料重送（规范语义签名相同） | 只保留一份，合并有效期 | 摄入事件 `duplicate`，`duplicates+1` |
| 版本不符 / 块范围或矩阵形状不符 / 站点归属不符 / 自哈希不符 | 拒绝该资料 | `block_version_mismatch` 等 |
| 资料缺少查询宇宙中的行 | 仅该查询 blocked | `row_missing` |
| 单条查询非法或失败 | 批内隔离 | 报告 `status="blocked"`，其余查询照常 |

## 离线复核

`review` 只读取 `--registry`、`--queries`（复核端持有的原始查询）、
`--archive`（封存资料）与 `--reports`，不连接评分端或站点。它用封存资料
重建 `MaterialStore` 并重算期望报告，然后逐报告、逐候选、逐字段比对：

- 作用域被另一条查询替用：`block_set_substituted`、
  `excluded_blocks_substituted`、`exclude_refs_substituted`、
  `reference_set_substituted`（带 `field` 路径与 expected/actual）；
- 分母被换：`reference_denominator_mismatch`、
  `reduced_denominator_mismatch`；
- 倍率/分子结果被换：`add_ratio_mismatch`、`add_score_mismatch`、
  `reduced_add_ratio_mismatch`、`reduced_add_score_mismatch`；
- 条目排除名单、排名、内部算术自洽（倍率=分子/分母）、归档哈希链、
  报告自哈希各有对应码；
- 每份报告独立结论；单份出错或异常不影响同批其他报告。
CLI 发现错项时退出码为 `2`，全部通过为 `0`，用法错误为 `1`。

## 命令行演练

```sh
cd /workspace

# 内置验收（三条规定验收 + 跨查询替用 + 划片等价性），JSON 输出，全过退出 0
python3 -B -m volumedraft delivery acceptance

# 1) 各站在站内从原始坐标切片生成资料（坐标文件不出站）
python3 -B -m volumedraft.delivery station \
  --registry reg.json --block b0 --station st-a \
  --coordinates coords-b0.json --expires-at 2099-01-01T00:00:00Z --out mat-b0.json
python3 -B -m volumedraft.delivery station \
  --registry reg.json --block b1 --station st-b \
  --coordinates coords-b1.json --expires-at 2099-01-01T00:00:00Z --out mat-b1.json

# 2) 向复核端封存同版资料（单文件归档；也可 --archive-dir 写目录形态，--hmac-key 可选）
python3 -B -m volumedraft.delivery seal --registry reg.json \
  --material mat-b0.json --material mat-b1.json --out archive.json

# 3) 评分端成批评分
python3 -B -m volumedraft.delivery score --registry reg.json \
  --queries queries.json --archive archive.json --as-of 2026-12-11T05:00:00Z \
  --out reports.json

# 4) 复核端离线逐项核验（篡改任一倍率后退出码 2，并定位候选与字段）
python3 -B -m volumedraft.delivery review --registry reg.json \
  --queries queries.json --archive archive.json --reports reports.json --out review.json

# 或用一个场景 JSON 跑通全流水线并落盘 archive/reports/review 三件套
python3 -B -m volumedraft.delivery run --scenario scenario.json --outdir delivery-out

# 测试套件（28 个用例，含 5 种划片的集中式等价矩阵与子进程 CLI 演练）
python3 -B -m unittest discover -s tests -v
```

旧入口保持不变：`python3 -B -m volumedraft greedy|exact|...|empty`。
`python3 -B -m volumedraft delivery ...` 与
`python3 -B -m volumedraft.delivery ...`、
`python3 -B -m volumedraft.submission ...` 等价。

## Python API 速览

```python
from volumedraft import (
    registry_from_dict, build_block_material, seal_archive,
    score_batch, review_batch, run_acceptance,
)

registry = registry_from_dict(registry_doc)
material = build_block_material(registry, "b0", {"r1": [4, 0], "cA": [0, 0]},
                                station_id="st-a", expires_at="2099-01-01T00:00:00Z")
archive = seal_archive([material], registry.version)
batch = score_batch(registry, queries_doc, archive, as_of="2026-12-11T05:00:00Z")
review = review_batch(batch, queries_doc, registry, archive, as_of="2026-12-11T05:00:00Z")
assert review["verified"]
```

## 内置验收数据集（可手算）

4 维坐标、两个 2 维块：`r1=(4,0,0,0)`、`r2=(0,3,0,0)`（原分 170）；
`cA=(0,0,5,0)` 信号全在被删块 b1（全块倍率 `26/1`，只留 b0 时 `1/1`）；
`cB=(4,0,0,0)` 与 r1 同向（两种划片均为 `33/17`）——删块后 cA/cB 排名翻转；
`cX=(4,3,0,0)` 对完整参考批倍率 `483/170`，排除 r2 后为 `186/17`，
排除全部参考行（空批口径）为 `26/1`。`run_acceptance()` 对这些常量、
排名翻转、倍率改变、单倍率篡改定位、跨查询替用和划片/包装/次序等价性
共 9 组检查全部断言。
