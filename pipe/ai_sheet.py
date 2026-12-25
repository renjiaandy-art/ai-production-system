"""读图导入用的补充出图：车削件台阶图；以及生产图和下料图的自动对照。"""
import math

from ezdxf import readfile

import ai_geom as geom
import proddraw as pd


def verify(path, info, flat, X):
    """生产图画的外形、孔必须和下料图一致，每个圆弧半径都要标出来，否则整张作废"""
    poly, circles = info['_drawn']
    from shapely.geometry import Point
    g = poly
    for x, y, r in circles:
        g = g.difference(Point(x, y).buffer(r, 48))
    d, _ = geom.match(g, flat.poly)
    geom.need(d < 0.004, '生产图外形与下料图不一致，差 %.2f%%' % (100*d))
    from pathlib import Path
    from drawing_pair import EXTRA
    # 大件会自动分成几张，折弯线、孔位可能在展开图、孔位图里
    stem = Path(path).name[:-len('_图.dxf')]
    docs = [readfile(p) for p in [Path(path)]+[Path(path).parent/(stem+x) for x in EXTRA] if Path(p).is_file()]
    if flat.bends:                                          # 折弯线存在下料图旁边的文件里，丢了就会画成一块平板
        geom.need(sum(len(d.modelspace().query('*[layer=="BEND"]')) for d in docs) >= len(flat.bends), '生产图漏画折弯线，应有 %d 道' % len(flat.bends))
    text = []
    for e in [e for d in docs for e in d.modelspace().query('TEXT MTEXT DIMENSION')]:
        text.append(e.dxf.text if e.dxftype() != 'MTEXT' else e.plain_text())
    joined = ' '.join(text)
    for r in sorted({a[2] for a in X['arcs']}):
        geom.need(('R'+pd.fmt(r)) in joined, '生产图漏标 R%g' % r)


def turned(base, info, profile, bore):
    """车削件：主视图画出每个台阶和内孔，轴向尺寸从左端面起逐段标，直径引出"""
    rows = [[geom.num(v) for v in r]+([geom.num(r[2])] if len(r) == 3 else []) for r in sorted(profile, key=lambda r: float(r[0]))]
    x0 = rows[0][0]
    rows = [[a-x0, b-x0, c, d] for a, b, c, d in rows]
    inner = [[geom.num(v) for v in r]+([geom.num(r[2])] if len(r) == 3 else []) for r in sorted(bore, key=lambda r: float(r[0]))]
    inner = [[a-x0, b-x0, c, d] for a, b, c, d in inner]
    L, D = rows[-1][1], max(max(r[2], r[3]) for r in rows)
    sh = pd.Sheet()
    S = next((s for s in pd.SCALES if L/s <= 230 and D/s <= 90), pd.SCALES[-1])
    ox, oy = 45+(300-L/S)/2, 185.0
    P = lambda x, y: (ox+x/S, oy+y/S)
    start = len(sh.m)
    for sgn in (1, -1):
        pts = [P(0, 0)]
        for a, b, c, d in rows:
            pts += [P(a, sgn*c/2), P(b, sgn*d/2)]
        pts.append(P(L, 0))
        for p, q in zip(pts, pts[1:]):
            if math.dist(p, q) > 1e-6:
                sh.line(p, q)
    cuts = sorted({r[1] for r in rows[:-1]} | {r[0] for r in rows[1:]})
    for x in cuts:
        h = min(max(r[2] if abs(r[0]-x) < 1e-6 else r[3] for r in rows if abs(r[0]-x) < 1e-6 or abs(r[1]-x) < 1e-6), D)/2
        sh.line(P(x, -h), P(x, h))
    for a, b, c, d in inner:
        for sgn in (1, -1):
            sh.line(P(a, sgn*c/2), P(b, sgn*d/2), 'HIDDEN')
        sh.line(P(a, -c/2), P(a, c/2), 'HIDDEN')
        sh.line(P(b, -d/2), P(b, d/2), 'HIDDEN')
    sh.line((ox-6, oy), (ox+L/S+6, oy), 'CENTER')
    sh.occ.add(ox, oy-D/2/S, ox+L/S, oy+D/2/S)
    sh.text(pd.sc_txt(S), ox+L/S/2, oy+D/2/S+52, h=3.5)
    # 轴向：短段先标靠里，总长在最外
    y = oy-D/2/S-9
    side = 0
    small = [r for r in rows if (r[1]-r[0])/S < 7]
    for a, b, c, d in rows:
        w = pd.tw(pd.fmt(b-a))
        if (b-a)/S < w+2:                                   # 段太短，数字放不下就拉到下一层左右错开
            side += 1
            yy = y-7*(1+side % 3)
            sh.dim(P(a, -c/2), P(b, -d/2), (ox, yy), 0, pd.fmt(b-a), ((P(b, 0)[0]+w/2+3), yy+1.7))
        else:
            sh.dim(P(a, -c/2), P(b, -d/2), (ox, y), 0, pd.fmt(b-a))
    if len(rows) > 1:
        sh.dim(P(0, -rows[0][2]/2), P(L, -rows[-1][3]/2), (ox, y-(30 if small else 9)), 0, pd.fmt(L))
    seen = set()
    for a, b, c, d in rows:                                 # 直径和锥段
        m = (a+b)/2
        at = P(m, (c+d)/4)
        if abs(c-d) < 1e-6:
            lab = 'Ø'+pd.fmt(c)
        elif abs(abs(c-d)/2-(b-a)) < 0.02:
            lab = 'C'+pd.fmt(b-a)
        else:
            lab = 'Ø%s→Ø%s' % (pd.fmt(c), pd.fmt(d))
        if (lab, round(a)) not in seen:
            seen.add((lab, round(a)))
            sh.leader(at, lab, pref=[60, 120, 45, 135])
    for a, b, c, d in inner:
        sh.leader(P((a+b)/2, -(c+d)/4), '内孔 Ø%s 深 %s～%s' % (pd.fmt(c), pd.fmt(a), pd.fmt(b)), pref=[-60, -120])
    sh.view(start, S, (ox, oy))
    notes = list(pd.STD['tech_profile'])+['直径和各段长度为成品尺寸，单位 mm']+list(info.get('notes_extra') or [])
    sh.frame(dict(info, S=S, notes=notes))
    sh.save(base)
    text = ' '.join(e.dxf.text for e in sh.m.query('TEXT'))
    for r in rows:
        if abs(r[2]-r[3]) < 1e-6:
            geom.need('Ø'+pd.fmt(r[2]) in text, '车削图漏标 Ø%g' % r[2])
    return S
