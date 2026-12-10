"""分片字典键与类别计数向量工具。

键只记录逐类别计数（G1/G2 另带标记类别与对角位），楔张量的阶信息
保存在分量键（特征坐标元组）中，因此同一名单在行列式展开里的
0..min(k,d) 各阶项不会被拆散。每张表的可能键数只由公开类别数和
库允许的最大名单大小（楔张量内部稀疏度由特征维数 d 决定）决定，
与候选池实际候选条数无关。
"""


def zero_counts(categories):
    return tuple(0 for _ in categories)


def add_counts(counts, index):
    return tuple(value + (1 if j == index else 0) for j, value in enumerate(counts))


def sum_counts(counts):
    return sum(counts)


def w_key(counts):
    return tuple(counts)


def g1_key(counts_t, counts_req):
    return tuple(counts_t), tuple(counts_req)


def g2_key(counts_t, counts_req, index_i, index_j, diagonal):
    return tuple(counts_t), tuple(counts_req), index_i, index_j, diagonal


def all_w_keys(categories, max_size):
    """枚举 W/member/full 表全部合法类别计数键（各分量和 ≤ max_size）。

    键数量只由公开类别数与最大名单大小决定，与候选条数无关。
    """
    keys = []

    def recurse(index, prefix, total):
        if index == len(categories):
            keys.append(tuple(prefix))
            return
        for value in range(max_size - total + 1):
            prefix.append(value)
            recurse(index + 1, prefix, total + value)
            prefix.pop()

    recurse(0, [], 0)
    return tuple(keys)
