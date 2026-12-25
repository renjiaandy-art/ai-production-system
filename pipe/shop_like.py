"""找同类件：新项目的每个自制件，去系统里已有项目找同规格或同名的件，把现成做法列出来。
用法 cadenv/bin/python3 pipe/shop_like.py <book.json 或项目代号> [件号 …]
只供参考做法，尺寸、材料仍按本单原图。"""
import json
import re
import sys
from pathlib import Path

import shop_rules as S

HOME = Path(__file__).resolve().parents[1]
STOP = re.compile(r'[tT]?\d[\d.×xX*Ø\-]*|[A-Za-z()（）·、,， ]')


def words(n):
    n = STOP.sub('', str(n or ''))
    return {n[i:i+2] for i in range(len(n)-1)}


def library(skip):
    out = []
    for x in json.loads((HOME/'web/d/index.json').read_text()):
        c = x['code']
        f = HOME/'web/d'/c/'book.json'
        if c == skip or not f.is_file():
            continue
        b = json.loads(f.read_text())
        for o in S.walk(b['tree']):
            if S.made(o) and (o.get('rw') or o.get('ro')) and [t for t in o['rt'] if t not in ('REVIEW', 'QC')]:
                out.append((c, x.get('name') or c, o))
    return out


def score(a, b):
    x, y, s, why = S.box(a), S.box(b), 0, []
    if x and y:
        if all(abs(p-q) <= 1.5 for p, q in zip(x, y)):
            s, why = s+6, ['外形规格相同']
        elif abs(x[2]-y[2]) < .1 and all(abs(p-q) <= .15*max(p, q) for p, q in zip(x, y)):
            s, why = s+2, ['厚度相同、大小接近']
    m = {str(o.get('mc')) for o in (a, b) if o.get('mc')}
    if a.get('mc') and a.get('mc') == b.get('mc'):
        s, why = s+1, why+['客户料号相同']
    if S.is_bar_frame(a) and 'SAW' in b['rt'] and re.search('框', str(b.get('n'))):
        s, why = s+4, why+['都是厚窄边框']
    w, v = words(a.get('n')), words(b.get('n'))
    if w and v:
        k = len(w & v)/min(len(w), len(v))
        if k >= .5:
            s, why = s+3*k, why+['名称相近']
    return s, why


def like(book, only=()):
    lib, rows = library(book.get('code')), []
    for o in S.walk(book['tree']):
        if not S.made(o) or only and o.get('p') not in only:
            continue
        hit = sorted(((*score(o, b), c, n, b) for c, n, b in lib), key=lambda r: -r[0])
        rows.append((o, [h for h in hit if h[0] >= 2.5][:2]))
    return rows


if __name__ == '__main__':
    p = Path(sys.argv[1])
    book = json.loads((p if p.is_file() else HOME/'web/d'/sys.argv[1]/'book.json').read_text())
    for o, hits in like(book, sys.argv[2:]):
        print('■ 件 %s %s  %s  现在：%s' % (o.get('p'), o.get('n'), o.get('sp2') or o.get('sp') or '', '>'.join(o.get('rt') or [])))
        for s, why, c, n, b in hits:
            print('   参照 %s 件 %s %s（%s）\n     路线 %s\n     说明 %s' % (c, b.get('p'), b.get('n'), '、'.join(why), '>'.join(b['rt']), (b.get('rw') or json.dumps(b.get('ro'), ensure_ascii=False))[:220]))
        if not hits:
            print('   没有找到同类件，按本厂默认做法和原图定')
