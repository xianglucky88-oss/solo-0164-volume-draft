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

## 分步训练

一轮训练由若干步组成，每步有名额人数、站内上下限、强制与禁选名单，整轮另有各站名额；
同一真实样本一轮最多参加一步。每一步的名单按调用方给出的固定优先顺序排列，取比较时
最靠前、且仍能完成全部剩余步骤的合法名单。

```python
from volumedraft import Sample, Step, Quota, Receipt, TrainingRound

samples = (Sample('a', 'x'), Sample('b', 'x'), Sample('c', 'y'),
           Sample('d', 'y'), Sample('e', 'z'))
steps = (Step(2, quotas=(Quota('y', 1, 1),)), Step(2, quotas=(Quota('x', 1, 1),)))
round_ = TrainingRound(samples, steps, quotas=(Quota('x', 2, 2), Quota('y', 1, 1), Quota('z', 1, 1)),
                       priority=('e', 'a', 'b', 'c', 'd'))
round_.deliver([Receipt(round_.version, 'a', (2, 1), 3), Receipt(round_.version, 'c', (0, 3), 6), ...])
first = round_.confirm()   # names ('a', 'c'), gradient (-6, -21), parameters (6, 21)
```

`deliver` 归档分片回执，回执必须带当前计划版本和样本身份；换版后旧计划的迟到或重复回执
不参与新一步。`confirm` 只在当前入选样本资料到齐时交付名单、整体梯度、一次下降后的参数
与剩余名额；同号异料报告冲突。

[产品规格](PROJECT_SPEC.md)列出边界、模块职责和公开工作流。示例会核对可观察结果。正式测试套件留待后续工作。
