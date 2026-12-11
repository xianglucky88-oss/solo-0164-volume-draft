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

## 送标服务（坐标块分片 + 离线复核）

在旧精确评分之上新增 `volumedraft.delivery`：同版登记 1–4 行冻结参考批、
行质量、坐标块范围与对角正则；各站只持有互不重叠坐标块并在站内计算块 Gram；
对每候选给出所选块上参考批原分、加入候选的精确倍率、排除指定参考行后相对
缩减批的精确倍率；支持缺件/冲突/过期/填充/重送去重的逐查询隔离，以及
封存归档与复核端逐项离线核验。详见 [DELIVERY.md](DELIVERY.md)。

```sh
python3 -B -m volumedraft delivery acceptance   # 题目三条验收 + 等价性，全过退出 0
python3 -B -m unittest discover -s tests        # 28 个测试（含集中式等价矩阵与 CLI）
```

[产品规格](PROJECT_SPEC.md)列出边界、模块职责和公开工作流。示例会核对可观察结果。正式测试套件留待后续工作。
