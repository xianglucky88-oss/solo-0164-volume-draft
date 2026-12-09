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

[产品规格](PROJECT_SPEC.md)列出边界、模块职责和公开工作流。示例会核对可观察结果。正式测试套件留待后续工作。
