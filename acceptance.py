#!/usr/bin/env python3
"""送标服务验收入口（题目三条验收 + 跨查询替用 + 划片/包装/次序等价性）。

用法：
    python3 -B acceptance.py                 # 打印 JSON，全部通过退出 0，否则 2
    python3 -B acceptance.py --out acc.json

等价于 ``python3 -B -m volumedraft delivery acceptance``。
"""

import sys

from volumedraft.delivery.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["acceptance", *sys.argv[1:]]))
