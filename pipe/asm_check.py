"""总装对原图：把三维里每一件按几个正视方向投影，叠到客户总图的线条上，找出摆偏的件。
用法 cadenv/bin/python3 pipe/asm_check.py 项目代号 [总成序号] [--pics 目录] [--dir 还没上线的 web/d/代号 目录]
原图和三维都从系统里取，结果存 web/d/<代号>/asm-check.json，上线检查会看它。--pics 出对照图：黑线是原图，绿线是对上的件，红线是报偏的件，蓝线是没核到的件。
只报“挪一段距离后明显更吻合”的件。图上没画、被挡住、线条太密的件不下结论，列在“没核到”里由人看。"""
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

import ai_pose as pose
import shop_rules as S

HOME = Path(__file__).resolve().parents[1]
SCALES = (1, 1/2, 1/2.5, 1/3, 1/4, 1/5, 1/6, 1/7.5, 1/8, 1/10, 1/12, 1/12.5, 1/14, 1/15, 1/16, 1/18, 1/20, 1/22, 1/25, 1/30, 1/40, 1/50)
VIEWS = {'前视': ((1, 0, 0), (0, 0, 1)), '后视': ((-1, 0, 0), (0, 0, 1)), '俯视': ((1, 0, 0), (0, 1, 0)), '仰视': ((1, 0, 0), (0, -1, 0)),
         '右视': ((0, 1, 0), (0, 0, 1)), '左视': ((0, -1, 0), (0, 0, 1))}
TURN = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)  # 网页三维是 Y 向上，换成 Z 向上


def read_step(f):
    from OCP.STEPControl import STEPControl_Reader
    r = STEPControl_Reader()
    if r.ReadFile(str(f)) != 1:
        return None
    r.TransferRoots()
    s = r.OneShape()
    return None if s.IsNull() else s


def frame(d, k, shape):
    """STEP 有的按网页坐标（Y 向上）存，有的已经是 Z 向上。拿网页三维的外包比一下"""
    m = json.loads((d/'mesh.json').read_text())
    a, n = m['parts'][k][:2]
    with open(d/'mesh.bin', 'rb') as fh:
        fh.seek(a*4)
        p = np.frombuffer(fh.read(n*12), '<f4').reshape(-1, 3)
    lo, hi = pose.bounds(shape)
    return TURN if np.abs(p.min(0)-lo).max()+np.abs(p.max(0)-hi).max() < 2 else np.eye(3)


def originals(code):
    """系统里存的客户原图，只留大图幅的矢量图页"""
    import sqlite3
    import tempfile
    f = next(x for x in (HOME/'state/v3/d1/miniflare-D1DatabaseObject').glob('*.sqlite') if 'metadata' not in x.name)
    c = sqlite3.connect(str(f), timeout=30)
    c.execute('pragma query_only=1')
    d, out = Path(tempfile.mkdtemp(prefix='asm_')), []
    for (k,) in c.execute("select key from files where key like ? and lower(key) like '%.pdf'", ('drawing/%s/%%' % code,)).fetchall():
        g = d/re.sub(r'[/ ]', '_', k.split('/', 2)[2])
        g.write_bytes(b''.join(r[0] for r in c.execute('select data from blobs where key=? order by idx', (k,))))
        out.append(g)
    return out


def pages_for(files, book, top):
    """这个总成自己的图优先：按总成和下面零件写的图号找，找不到就全看"""
    node = next((o for o in S.walk(book['tree']) if (o.get('p') or '') == (top or '')), {})
    no = {str(x) for o in [node]+(node.get('kids') or []) for x in (o.get('dw'), o.get('no'), o.get('dwr')) if x and len(str(x)) >= 6}
    mine = [f for f in files if any(f.stem.startswith(re.sub(r'[/ ]', '_', n)) or n.startswith(f.stem) for n in no)]
    return mine or files


def tops(book):
    """要核的总成：下面直接有两件以上自制件的"""
    return [o.get('p') or '' for o in S.walk(book['tree']) if sum(S.made(k) for k in o.get('kids') or []) >= 2]


def load(code, top, d):
    """总成 top 下的自制件实体，每件单独一个，坐标 Z 向上"""
    book, inst = json.loads((d/'book.json').read_text()), json.loads((d/'inst.json').read_text())
    made = {o['p']: o for o in S.walk(book['tree']) if S.made(o)}
    out, turn = {}, None
    for r in inst['inst']:
        k, p = r[0], r[1]
        if p not in made or not (not top or p.startswith(top+'.')) or re.search('换热管|冷却管|铝管|棉', str(made[p].get('n'))):
            continue
        if sum(x.startswith(p+'~') for x in out) >= 24:
            continue
        f = next((q for q in (d/'stp'/(k.replace('~', '_')+'.step'), d/'stp'/(k+'.step')) if q.is_file()), None)
        s = read_step(f) if f else None
        if s is not None:
            if turn is None:
                turn = frame(d, k, s)
            out['%s~%s' % (p, k.rpartition('~')[2])] = pose.moved(s, turn, (0, 0, 0))
    return book, made, out


def lines(shape, v):
    return pose.outlines([shape], *map(np.array, VIEWS[v]))[0]


def sharp(sheet, q, k, x, y):
    """真对上时，挪开一点就对不上；落在密集线条里的假吻合，挪开照样有分"""
    s = float(sheet.hit(q, k, x, y).mean())
    off = [float(sheet.hit(q, k, x+a, y+b).mean()) for a in (-17, 0, 17) for b in (-17, 0, 17) if a or b]
    return s, s-float(np.median(off))


def best_view(sheet, pts, scales):
    """整套线在这页上最像的比例和位置：(清晰度, 吻合率, x, y, 比例)"""
    t, rows = sheet.small(), []
    W = max(sheet.ink.shape)
    q4, q9 = pts[::max(1, len(pts)//4000)], pts[::max(1, len(pts)//9000)]
    for s in scales:
        k = s*pose.INCH*t.res
        w = np.ptp(q4, 0).max()*k
        if w < .07*W*t.res/sheet.res or w > 1.02*W*t.res/sheet.res:
            continue
        a, x, y = t.locate(q4, k)
        rows.append((sharp(t, q4, k, x, y)[1], s))
    rows.sort(reverse=True)
    out = []
    for _, s in rows[:3]:
        k = s*pose.INCH*sheet.res
        a, x, y = sheet.locate(q9, k)
        a, c = sharp(sheet, q9, k, x, y)
        out.append((c, a, x, y, s))
    return max(out) if out else None


def picture(found, L, rows, dest, code, top):
    """每个对上的视图一张对照图：黑线是原图，绿线是三维里对得上的件，红线是报偏的件，蓝线是没核到的件"""
    from PIL import Image, ImageDraw
    dest.mkdir(parents=True, exist_ok=True)
    for i, h in enumerate(found):
        bad = [r['k'] for r in rows if any(q['at'] == i for q in r['bad'])]
        state = {r['k']: r['state'] for r in rows}
        im = Image.fromarray(np.where(h['sheet'].ink, 0, 255).astype(np.uint8)).convert('RGB')
        d, box = ImageDraw.Draw(im), []
        for k in L[h['view']]:
            q = [[(h['x']+u*h['k'], h['y']-w*h['k']) for u, w in x] for x in L[h['view']][k]]
            box += [p for x in q for p in x]
            for x in q if k not in bad else []:
                d.line(x, fill=(0, 165, 70) if state[k] != '没核到' else (40, 90, 235), width=1)
        for k in bad:                                       # 红线最后画，免得被盖住
            for x in L[h['view']][k]:
                d.line([(h['x']+u*h['k'], h['y']-w*h['k']) for u, w in x], fill=(225, 0, 0), width=3)
        b = np.array(box)
        lo, hi = np.maximum(b.min(0)-60, 0), np.minimum(b.max(0)+60, im.size)
        im.crop((*map(int, lo), *map(int, hi))).save(dest/('%s_%s_%d_%s.png' % (code, top or '整机', i+1, h['view'])))


def check(code, top, pdfs, reach=30, log=print, pics=None, d=None):
    book, made, shapes = load(code, top, d or HOME/'web/d'/code)
    if len(shapes) < 2:
        return []
    L = {v: {k: lines(s, v) for k, s in shapes.items()} for v in VIEWS}
    big = max(shapes, key=lambda k: np.prod(np.sort(np.ptp(np.array(pose.bounds(shapes[k])), 0))[1:]))
    found = []
    for f in pdfs:
        import fitz
        with fitz.open(f) as d:
            n = len(d)
        for page in range(n):
            with fitz.open(f) as d:
                if max(d[page].rect.width, d[page].rect.height) < 1100:
                    continue
            sh = pose.Sheet(str(f), page)
            if sh.ink.mean() < .002:
                continue
            for v in VIEWS:
                pts = pose.sample([x for k in shapes for x in L[v][k]], 4)
                b = best_view(sh, pts, SCALES)
                if b:
                    found.append(dict(sheet=sh, page=page+1, file=Path(f).name, view=v, sharp=b[0], score=b[1], x=b[2], y=b[3], scale=b[4], k=b[4]*pose.INCH*sh.res))
    found = [h for h in found if h['sharp'] >= .28 and h['score'] >= .5]
    top_scale = max([h['scale'] for h in found if h['score'] >= .7], default=0)
    found = [h for h in found if h['score'] >= .85 or h['scale'] > top_scale/3]     # 比主视图小得多的比例，吻合又一般，是撞上别的图了
    keep = []
    for h in sorted(found, key=lambda h: -h['sharp']):
        p = np.vstack([q for k in shapes for q in L[h['view']][k]])
        x0, x1, y0, y1 = h['x']+p[:, 0].min()*h['k'], h['x']+p[:, 0].max()*h['k'], h['y']-p[:, 1].max()*h['k'], h['y']-p[:, 1].min()*h['k']
        h['box'] = (x0, y0, x1, y1)
        if h['score'] < .7 and max(x1-x0, y1-y0)/h['sheet'].res < 3.5:      # 纸上不到 90 mm 的小视图，吻合又不高，多半是碰巧
            continue

        def over(q):                                        # 同一块图面只能是一个视图
            a, b = h['box'], q['box']
            w, t = min(a[2], b[2])-max(a[0], b[0]), min(a[3], b[3])-max(a[1], b[1])
            return w > 0 and t > 0 and w*t > .25*min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))
        if len(keep) < 7 and not any(h['file'] == q['file'] and h['page'] == q['page'] and over(q) for q in keep):
            keep.append(h)
    found = keep
    log('  对上的视图：'+('；'.join('%s 第%d页 %s 1:%g 吻合%.0f%%' % (h['file'][:28], h['page'], h['view'], round(1/h['scale'], 2), 100*h['score']) for h in found) or '没有，原图和三维对不起来，要人看'))
    out = []
    for k in shapes:
        see = []
        for h in found:
            p = pose.sample(L[h['view']][k], 1/h['k'])
            if len(p) < 20:
                continue
            q = p[::max(1, len(p)//500)]
            now = float(h['sheet'].hit(q, h['k'], h['x'], h['y']).mean())
            s, dx, dy = h['sheet'].shift(q, h['k'], h['x'], h['y'], reach)
            r, u = (np.array(a, float) for a in VIEWS[h['view']])
            see.append(dict(file=h['file'], at=found.index(h), view=h['view'], page=h['page'], now=now, best=s, move=r*dx+u*dy, px=1/h['k']))
        bad = [q for q in see if (q['now'] < .8 and q['best'] >= .7 and q['best']-q['now'] >= .2 or q['now'] < .35 and q['best'] >= .55 and q['best']-q['now'] >= .3) and np.abs(q['move']).max() >= max(2.5, 1.5*q['px'])]
        ok = [q for q in see if q['now'] >= .8]
        # 互证：两个视图说法相反时，信整体吻合度更高的视图。多半是另一个剖面没画全
        good, drop = [q for q in see if q['now'] >= .88 and found[q['at']]['score'] >= .75], []
        for q in bad:
            for a in range(3):
                says = [found[g['at']]['score'] for g in good if np.abs(np.array(VIEWS[g['view']])[:, a]).max() > .5]
                if abs(q['move'][a]) > 1 and says and max(says) > max(found[b['at']]['score'] for b in bad if abs(b['move'][a]) > 1):
                    drop.append((q, a))
        for q, a in drop:
            q['move'][a] = 0
        bad = [q for q in bad if np.abs(q['move']).max() >= max(2.5, 1.5*q['px'])]
        out.append(dict(k=k, n=made[k.split('~')[0]].get('n'), see=see, state='偏' if bad else '对' if ok else '没核到', bad=bad))
    if pics:
        picture(found, L, out, Path(pics), code, top)
    return out


def report(code, top, files, log=print, pics=None, d=None):
    rows = check(code, top, files, log=log, pics=pics, d=d)
    for r in rows:
        if r['state'] == '偏':
            log('  ✗ 件 %s %s：%s' % (r['k'], r['n'], '；'.join('%s吻合 %.0f%%，挪 %s 后 %.0f%%' % (q['view'], 100*q['now'], ' '.join('%s%+.0f' % (a, v) for a, v in zip('XYZ', q['move']) if abs(v) > 1), 100*q['best']) for q in r['bad'])))
    n = {s: sum(r['state'] == s for r in rows) for s in ('对', '偏', '没核到')}
    log('  合计 %d 件：对 %d，偏 %d，没核到 %d%s' % (len(rows), n['对'], n['偏'], n['没核到'], '（'+'、'.join(r['k'] for r in rows if r['state'] == '没核到')[:200]+'）' if n['没核到'] else ''))
    return rows


def run(code, only=(), pics=None, log=print, d=None):
    """核一个项目，存结果。signature 是三维的校验码，三维换了要重核"""
    d = Path(d or HOME/'web/d'/code)
    book, files, out = json.loads((d/'book.json').read_text()), originals(code), {}
    for top in only or tops(book):
        log('■ %s 总成 %s' % (code, top or '整机'))
        rows = report(code, top, pages_for(files, book, top), log=log, pics=pics, d=d)
        out[top] = dict(ok=sum(r['state'] == '对' for r in rows), miss=[r['k'] for r in rows if r['state'] == '没核到'],
                        bad=[dict(k=r['k'], n=r['n'], move=[dict(view=q['view'], now=round(q['now'], 2), best=round(q['best'], 2), xyz=[round(float(v), 1) for v in q['move']]) for q in r['bad']]) for r in rows if r['state'] == '偏'])
    if not only:
        (d/'asm-check.json').write_text(json.dumps(dict(signature=signature(d), at=int(time.time()), tops=out), ensure_ascii=False, indent=1))
    return out


def signature(d):
    import hashlib
    return hashlib.sha256((Path(d)/'mesh.bin').read_bytes()+(Path(d)/'inst.json').read_bytes()).hexdigest()[:24]


HANG = re.compile("槽板|压条|扣|挂|钩|销|搭|提手|把手|铰销|铰座")


def flipped(d):
    """靠重力或方向起作用的件（槽板、挂钩、铰销、把手）有的朝上有的朝下，多半是另一侧整体翻过去时一起翻反了。
    返回 [件号, 名称, 朝上的实例, 朝下的实例]。看的是顶点重心在上下方向偏哪边，对称的件看不出来"""
    d = Path(d)
    if not all((d/x).is_file() for x in ("mesh.json", "mesh.bin", "inst.json", "book.json")):
        return []
    parts, raw = json.loads((d/"mesh.json").read_text()).get("parts", {}), (d/"mesh.bin").read_bytes()
    name = {o["p"]: str(o.get("n")) for o in S.walk(json.loads((d/"book.json").read_text())["tree"]) if o.get("p")}
    side = {}
    for r in json.loads((d/"inst.json").read_text())["inst"]:
        k, p = r[0], r[1]
        if k not in parts or not HANG.search(name.get(p, "")):
            continue
        a, n = parts[k][:2]
        q = np.frombuffer(raw[a*4:a*4+n*12], "<f4").reshape(-1, 3)
        lo, hi = q.min(0), q.max(0)
        off = (np.unique(q.round(1), axis=0).mean(0)-(lo+hi)/2)[1]/max(hi[1]-lo[1], 1)      # 网页三维 Y 向上
        if abs(off) > .015:
            side.setdefault(p, ([], []))[off < 0].append(k)
    return [(p, name[p], u, w) for p, (u, w) in side.items() if u and w]


def verdict(d):
    """给上线检查用：返回要拦的话"""
    f = Path(d)/'asm-check.json'
    if not f.is_file():
        return ['总装还没有和原图比过位置，先跑 pipe/asm_check.py']
    r = json.loads(f.read_text())
    if r.get('signature') != signature(d):
        return ['三维改过了，要重新跑 pipe/asm_check.py']
    fine = json.loads((Path(d)/'asm-ok.json').read_text()) if (Path(d)/'asm-ok.json').is_file() else {}
    out = []
    for p, n, u, w in flipped(d):
        if not str(fine.get(p, "")).strip():
            out.append("件 %s %s 有 %d 个朝上、%d 个朝下（如 %s 和 %s），对原图看是不是有一边装反" % (p, n, len(u), len(w), u[0], w[0]))
    for top, t in r['tops'].items():
        n = t['ok']+len(t['miss'])+len(t['bad'])
        if n and len(t['miss']) > .3*n and not str(fine.get('总成 '+(top or '整机'), '')).strip():
            out.append('总成 %s 有 %d/%d 件没能和原图对上，要人工逐件核，核完把结论写进 asm-ok.json' % (top or '整机', len(t['miss']), n))
        for b in t['bad']:
            if not str(fine.get(b['k'], '')).strip():
                m = max(b['move'], key=lambda q: q['best']-q['now'])
                out.append('件 %s %s 和原图对不上，%s方向约差 %s' % (b['k'], b['n'], m['view'], ' '.join('%s%+g' % (a, v) for a, v in zip('XYZ', m['xyz']) if abs(v) > 1)))
    return out


if __name__ == '__main__':
    t, a, opt = time.time(), sys.argv[1:], {}
    for o in ('--pics', '--dir'):
        if o in a:
            i = a.index(o)
            opt[o] = a[i+1]
            del a[i:i+2]
    run(a[0], a[1:], opt.get('--pics'), d=opt.get('--dir'))
    print('%d 秒' % (time.time()-t))
