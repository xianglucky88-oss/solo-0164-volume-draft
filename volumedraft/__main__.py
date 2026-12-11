"""从命令行执行实际候选池选择场景；``delivery`` 子命令进入送标服务。"""

import argparse
import json
import sys

from .demo import CASES


def _run_legacy(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description='带配额的 Gram 体积批次选择示例')
    parser.add_argument('workflow', choices=CASES)
    args = parser.parse_args(argv)
    print(json.dumps(CASES[args.workflow](), ensure_ascii=False, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == 'delivery':
        from .delivery.cli import main as delivery_main
        return delivery_main(raw_args[1:])
    if raw_args and raw_args[0] == 'acceptance':
        from .delivery.cli import main as delivery_main
        return delivery_main(['acceptance', *raw_args[1:]])
    return _run_legacy(argv)


if __name__ == '__main__':
    raise SystemExit(main())
