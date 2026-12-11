# sampling —— 增量更正选样服务

录入端在一条**不能重读的连接**上，按帧分批提交增量更正；选样端可随时查询
最近一次确认的名单、规则和选样结果。确认后的名单直接进入既有 `volumedraft`
旧选样入口（`prepare` + `solve`）。

## 线格式

* 每个帧为单行 UTF-8 JSON：起始字节 `0x1E`，结束字节换行 `0x0A`。
* 两端标记之间最多 **8 KiB** 原始字节，空白与转义拼写计入；
  解析额外驻留的帧原文与未闭合标记同样不超过 8 KiB。
* 分帧只依赖字节，与喂入时的数据块切分无关：同一条流按整块、逐字节、
  半个 UTF-8 字符或半个转义切分，事件与错误位置完全一致。

### 帧类型

| 帧 | 关键字段 |
| --- | --- |
| 开始 | `type="start"`、`batch_id`、`base_version`、`rules` |
| 候选 | `type="candidate"`、`batch_id`、`name`、`revision`，且 `content` 与 `withdraw:true` 二选一 |
| 结束 | `type="end"`、`batch_id`、`member_count` |

## 批次规则

* 每批只能基于最近一次确认的版本；基版无效（含引用失败批次、批号复用）
  在**开始帧起始字节**拒绝。
* 未更正的候选沿用基版；基版名单在开始帧时刻固定。
* 修订号为正整数，同名候选以本批最高修订号为准。
* 同修订同内容重送只计一次；同修订不同内容记冲突。
* 最高修订号仍有冲突 → 整批拒绝（按结束帧起始字节报错）；
  旧冲突若已被更高修订覆盖，则允许关批。
* 本批出现过的不同名称（含撤回）受旧名称数上限 64 约束。
* 只有完整结束帧、成员数、规则及旧选样入口全部通过，且连接仍开放时，
  才把版本、名单、规则和选样结果**一起原子交付**。
* 更正进行中与失败后，查询始终返回原来的已确认状态。

## 错误位置

* 非法、超限、截断帧：按该帧在原流中的**起始字节**报错
  （流末未闭合但内容是合法 JSON 对象的为截断，内容本身无法解析的为非法）。
* 关批校验失败（冲突、名称上限、成员数、规则/旧入口拒绝）：按**结束帧
  起始字节**报错。
* 完整帧之间遇到格式正确的下一开始帧或流末，上一批缺结束帧：按上一批
  **开始帧起始字节**报未关批。
* 活动批只报首个错误；其后的帧层错误会打断该批并吞掉其剩余帧。
* 下一个格式正确的开始帧独立校验基版，即使紧跟在半个 UTF-8 字符或
  未闭合转义之后，也能从正确基版接续。

## 用法

```python
from sampling import SamplingService

service = SamplingService()
stream = service.open_stream()          # 一条不能重读的连接
stream.feed(start_frame)                 # 可任意分块喂入原始字节
stream.feed(candidate_frames)
stream.feed(end_frame)
stream.finish()                          # 关闭连接

service.query()                          # 最近确认的版本/名单/规则/选样结果
stream.errors                            # 本连接的错误（含绝对字节偏移）
stream.commits                           # 本连接的成功交付
```

运行端到端演示：

```sh
python3 -B -m sampling.demo
```

## 模块

| 路径 | 职责 |
| --- | --- |
| `sampling/framing.py` | 字节级流式分帧、8 KiB 约束与帧层错误定位 |
| `sampling/validation.py` | UTF-8/JSON 解析与三类帧的形状校验 |
| `sampling/batch.py` | 修订号、重送去重、冲突与名称上限规则 |
| `sampling/legacy.py` | 名单/规则到 `volumedraft` 旧选样入口的适配 |
| `sampling/processor.py` | 连接状态机、批次生命周期、原子交付与错误分类 |
| `sampling/service.py` | 已确认状态持有与查询 |
| `sampling/demo.py` | 端到端演示 |
| `tests/` | 分帧、协议规则与两项验收的测试（含切分不变性与模糊测试） |
