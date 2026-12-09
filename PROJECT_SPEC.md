# Volume Draft 产品规格

## 使用范围

- 使用者为为向量标注挑选多样性批次的模型工程师。
- 输入为整数表征、加权行质量、批大小及每类配额。
- 输出为满足配额的批次、精确 Gram 行列式及搜索完成状态。
- 模块间依次处理整数 Gram、Schur 补更新、配额可完成性、近似贪心、有界精确搜索与证据。

## 规则和边界

- 候选具有名称、单一组、整数特征和正整数质量。将质量乘到特征行，构建 Gram 矩阵并加正整数对角正则。一个批次的目标是对应主子矩阵的整数行列式。
- 批次大小、逐组配额、固定成员和禁选项均为硬约束。`prepare` 检查是否有合法完成方案。`select` 每次从仍可完成的候选中选择最大条件增益。
- `solve` 使用精确 Schur 补构造上界，以贪心批初始化。搜索完毕返回 `optimal`，耗尽预算时返回 `budget_exhausted` 和当前最佳合法批。在同目标的最优组合间按名称字典序选择。
- `improve` 按合法单行换入换出进行严格改进。`verify` 用整数消元核对名称、配额和目标值；精确完成状态来自搜索。`summary` 报告组份额和删去单行所得目标比。
- 最多 64 个候选，每行 1 到 32 个整数特征，特征绝对值最多 1000。搜索节点预算最多 250000，小规模参考枚举至多 50000 种组合。

## 当前工作流

| 命令参数 | 处理过程 | 可观察结果 | 边界 |
| --- | --- | --- | --- |
| `greedy` | 绑定质量与类别，逐选最高合法边际 | 选择 a、c，得分 170 | 贪心不能插入让类别下限无解的项 |
| `exact` | 以贪心作下界，搜索并同穷举对照 | 最优 676 | 零节点预算返回有效近似 458 |
| `quota` | 设置仅 x 的双席限制，检查拟合批 | 选择 a、b 且共线得分 26 | 单席要求双下限拒绝 |
| `locks` | 预锁 d 并禁选 a，填足剩余席位 | 选择 b、d 得分 50 | 未知被锁候选拒绝 |
| `swap` | 从贪心批起步，检查合法邻接并择优 | 经一次有效交换从 458 提到 676 | 无严格上升时保留已选批 |
| `certificate` | 解析名称，验证配额，重算行列式 | 原结果被复核 | 重复坐标和伪造目标都拒绝 |
| `profile` | 核对类别配额，逐删单项再计分 | 贡献 a=17 且 c=10 | 错误批次拒绝 |
| `marginal` | 构建单行分解，比较两个候选 | 精确得到 26/17 与 10 | 若只用单项质量将高估共线候选 |
| `bound` | 取独立边际乘积，用枚举核对包络 | 858 高于真实最优 676 | 上界低于可达最优会错误剪枝 |
| `empty` | 选择合法空批，独立重算空行列式 | 空批次目标为 1 | 无候选要求一席拒绝 |

## 模块职责

| 路径 | 职责 |
| --- | --- |
| `volumedraft/__init__.py` | 向上游模型筛选程序导出批次选择、精确对照及核验接口。 |
| `volumedraft/__main__.py` | 从命令行执行实际候选池选择场景。 |
| `volumedraft/analyze.py` | 报告批次组份额与删去指定行后的条件贡献。 |
| `volumedraft/candidate.py` | 声明带正质量、组别及整数特征的候选项。 |
| `volumedraft/certificate.py` | 独立重算选中批次的可行性和行列式。 |
| `volumedraft/counts.py` | 统计一组选定位置或可用位置的组容量。 |
| `volumedraft/decomposition.py` | 持有一个已选子集的精确 LDL 分解。 |
| `volumedraft/demo.py` | 提供可手算的正交、共线、配额和近似搜索案例。 |
| `volumedraft/determinant.py` | 用无分数消元计算整数正定矩阵的行列式。 |
| `volumedraft/eligible.py` | 确定可用候选及必须纳入的稳定内部位置。 |
| `volumedraft/exact.py` | 在明确节点预算内搜索最优并保留可行回退批次。 |
| `volumedraft/exchange.py` | 在给定换行轮数内反复选择严格上升的邻居。 |
| `volumedraft/exchange_options.py` | 枚举不会丢失强制成员的合法单步换行。 |
| `volumedraft/factor.py` | 从固定坐标序逐行构建 LDL 状态。 |
| `volumedraft/feasibility.py` | 预判部分批次在余池中是否还能满足所有配额。 |
| `volumedraft/gram.py` | 建立带正整数对角正则的 Gram 矩阵。 |
| `volumedraft/greedy.py` | 逐项选取仍有合法完成路径的最高 Schur 增益。 |
| `volumedraft/marginal.py` | 列出余池每一候选相对基底的精确体积倍数。 |
| `volumedraft/objective.py` | 通过独立整数消元对完整批次计分。 |
| `volumedraft/policy.py` | 声明一批的席位、整数正则量和固定选择集合。 |
| `volumedraft/positions.py` | 将公开选中名字解析成可验证的稳定坐标。 |
| `volumedraft/prepare.py` | 验证输入并构造可行的选择实例。 |
| `volumedraft/prepared.py` | 定义一次选择所需的稳定坐标、矩阵及可用池。 |
| `volumedraft/quality.py` | 将行质量乘到表征向量上。 |
| `volumedraft/quota.py` | 约束一个类别的批次最小和最大容量。 |
| `volumedraft/quotas.py` | 把显式配额与未声明组的默认容量绑定。 |
| `volumedraft/ranking.py` | 统一最大目标与同分字典序的比较规则。 |
| `volumedraft/reference.py` | 以有界完整组合枚举核对精确搜索。 |
| `volumedraft/result.py` | 定义选中名称、行列式、完成状态和访问计数。 |
| `volumedraft/schur.py` | 用 Schur 补求一行的确定性边际增益。 |
| `volumedraft/search_node.py` | 保存一支有序组合搜索的前缀和后缀。 |
| `volumedraft/selection.py` | 核验完整选择的强制成员、禁选和配额。 |
| `volumedraft/upper.py` | 用当前边际独立上界控制最优树搜索。 |

## 验证

使用 Python 3.11.2 执行公开示例，输出为 JSON。正式测试套件留待后续工作。
