"""问题清单的回复改完后写回结果。用法：
  cadenv/bin/python3 pipe/issue_done.py 项目代号 问题编号 "改了什么"
  cadenv/bin/python3 pipe/issue_done.py 项目代号 问题编号 --fail "为什么改不了" """
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'ag'))
from core import issuetalk  # noqa: E402

if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if x != '--fail']
    if len(a) != 3 or not a[2].strip():
        raise SystemExit(__doc__)
    r = issuetalk.finish(a[0], a[1], a[2], '--fail' not in sys.argv)
    print('已写回', a[1], r['state'])
