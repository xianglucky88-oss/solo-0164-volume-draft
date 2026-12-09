"""从命令行执行实际候选池选择场景。"""

import argparse
import json
from .demo import CASES

def main():
    parser = argparse.ArgumentParser(description='带配额的 Gram 体积批次选择示例')
    parser.add_argument('workflow',choices=CASES)
    print(json.dumps(CASES[parser.parse_args().workflow](),ensure_ascii=False,sort_keys=True))

if __name__ == '__main__':
    main()
