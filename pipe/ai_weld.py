"""组对定位图：总装位置核对通过后，按精确实体投影出三视图，标全部定位尺寸、件号、明细和焊缝要求。
尺寸和实体一致才照抄客户标注。两者有小差时图上标实测值，客户标注值写进技术要求，保证 CAD 1:1。"""
import re
from collections import defaultdict

import numpy as np

import ai_pose as pose
import proddraw as pd

VIEW = {'主视图': ((1, 0, 0), (0, 0, 1)), '俯视图': ((1, 0, 0), (0, 1, 0)), '左视图': ((0, -1, 0), (0, 0, 1))}
LANE = 7.5


def spots(items, got):
    """每个定位尺寸在总成坐标里的两端：[(轴, 小端, 大端, 文字, 件a, 件b)]"""
    out, seen = [], []
    lo = np.min([i.lo+i.T for i in items.values()], 0)
    hi = np.max([i.hi+i.T for i in items.values()], 0)

    def add(ax, a, b, text, ia, ib):
        a, b, ia, ib = (a, b, ia, ib) if a <= b else (b, a, ib, ia)
        if b-a > 0.05 and not any(s[0] == ax and abs(s[1]-a) < 0.05 and abs(s[2]-b) < 0.05 for s in seen):
            seen.append((ax, a, b))
            out.append((ax, a, b, text, ia, ib))

    def end(e, ax):
        m = re.fullmatch(r'(.+#\d+)\.(\w+)', str(e))
        return (items[m[1]].at(m[2], ax), m[1]+'.'+m[2]) if m and m[1] in items else (float(e), '')
    for d in got['dims']:
        if d['ok']:
            ax = 'XYZ'.index(d['axis'])
            (a, ia), (b, ib) = end(d['a'], ax), end(d['b'], ax)
            tol = re.search(r'±\s*\d+(?:\.\d+)?', d['text'])
            t = pd.fmt(d['value'])
            if abs(d['value']-d['got']) > 0.004:            # 出包按 1:1 实测，标注必须和实体一致
                add(ax, a, b, '(%s)' % pd.fmt(round(d['got'], 2)), ia, ib)
            else:
                add(ax, a, b, '(%s)' % t if d['ref'] else t+(tol[0].replace(' ', '') if tol else ''), ia, ib)
    for pl in got['read']['place']:                         # 对位里用到、图上没单列成尺寸的偏移
        for f in pl.get('fix') or []:
            m = re.fullmatch(r'(.+#\d+)\.(\w+)', str(f.get('to') or ''))
            if m and abs(float(f.get('off') or 0)) > 0.05:
                ax = 'XYZ'.index(str(f['axis']).upper())
                a, b = items[m[1]].at(m[2], ax), items[str(pl['id'])].at(f['my'], ax)
                t = pd.fmt(round(abs(b-a), 2))
                add(ax, a, b, '(%s)' % t if str(pl['id']) in got['moved'] or m[1] in got['moved'] else t, m[1]+'.'+m[2], '%s.%s' % (pl['id'], f['my']))
    for ax in range(3):
        add(ax, lo[ax], hi[ax], '(%s)' % pd.fmt(round(hi[ax]-lo[ax], 1)), '', '')
    return out, lo, hi


def drift(got):
    """客户标注和零件实体对不齐的尺寸：[(标注, 实测)]"""
    return list(dict.fromkeys((pd.fmt(d['value']), pd.fmt(round(d['got'], 2))) for d in got['dims'] if d['ok'] and abs(d['value']-d['got']) > 0.05))


def center(items, ref):
    """特征是圆柱时返回轴线上一点和轴向"""
    k, _, n = ref.rpartition('.')
    f = items[k].part['F'].get(n.upper()) if k in items else None
    return (items[k].R @ f['p']+items[k].T, items[k].R @ f['d']) if f and f['kind'] == 'cyl' else (None, None)


def clear_spot(L, i, near=3.0):
    """件号指在哪：该件露出的线上，离别的件的线最远的一点。返回 (离开距离, 点)"""
    mine = pose.sample(L[i], 2.0)
    if not len(mine):
        return -1, None
    rest = [pose.sample(q, 2.0) for k, q in enumerate(L) if k != i and q]
    rest = [q for q in rest if len(q)]
    if not rest:
        return near, mine[len(mine)//2]
    o = np.vstack(rest)
    d = np.array([np.min(np.hypot(*(o-p).T)) for p in mine])
    n = int(np.argmax(np.minimum(d, 8*near)-0.001*np.hypot(*(mine-mine.mean(0)).T)))
    return float(d[n]), mine[n]


def contact(a, b, gap):
    """a 的棱线上贴着 b 的点"""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.GCPnts import GCPnts_UniformAbscissa
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    out, e = [], TopExp_Explorer(a, TopAbs_EDGE)
    lo, hi = pose.bounds(b)
    while e.More() and len(out) < 300:
        c = BRepAdaptor_Curve(TopoDS.Edge_s(e.Current()))
        e.Next()
        u = GCPnts_UniformAbscissa(c, 7)
        for i in range(u.NbPoints() if u.IsDone() else 0):
            p = c.Value(u.Parameter(i+1))
            q = np.array([p.X(), p.Y(), p.Z()])
            if np.all(q >= lo-gap) and np.all(q <= hi+gap) and BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(p).Vertex(), b).Value() <= gap:
                out.append(q)
    return out


def joints(items, touch, welds, r, u):
    """焊缝要求按件号对归并，给出两件贴合处的位置"""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    rows, order = defaultdict(list), []
    for w in welds or []:
        k = tuple(re.sub(r'#.*', '', str(w.get(x) or '')).strip() for x in 'ab')
        if k not in rows and k[::-1] in rows:
            k = k[::-1]
        if k not in order:
            order.append(k)
        rows[k].append(str(w.get('text') or ''))
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    out, n = [], np.cross(r, u)
    ray = IntCurvesFace_ShapeIntersector()
    ray.Load(pose.compound([i.shape() for i in items.values()]), 1e-4)

    def visible(p):
        ray.Perform(gp_Lin(gp_Pnt(*map(float, p)), gp_Dir(*map(float, n))), 0.05, 1e5)
        return ray.NbPnt() == 0
    for k in order:
        at = []
        for a in items:
            for b in items:
                if (a.split('#')[0], b.split('#')[0]) == k and a != b and touch.get(a, {}).get(b, 9) <= 3:
                    A, B, g = items[a].shape(), items[b].shape(), touch[a][b]+0.1
                    ps = [p for p in contact(A, B, g)+contact(B, A, g) if visible(p)]      # 只指看得见的贴合边
                    if ps:
                        c = np.mean(ps, 0)
                        p = min(ps, key=lambda p: np.linalg.norm(p-c))
                        at.append(np.array([np.dot(r, p), np.dot(u, p)]))
        out.append(dict(pair=k, text=rows[k], at=at))
    return out


def draw(base, info, items, parts, got, touch):
    """两张 A3：第 1 张三视图和定位尺寸、明细，第 2 张轴测件号和焊缝要求"""
    D, lo, hi = spots(items, got)
    ext = hi-lo
    ks = list(items)
    shapes = [items[k].shape() for k in ks]
    L = {v: pose.outlines(shapes, *VIEW[v]) for v in VIEW}
    S2 = {v: pose.outlines(shapes, *VIEW[v], smooth=True) for v in VIEW}
    seen = {v: {k for k, q in zip(ks, L[v]) if q} for v in VIEW}
    side = defaultdict(list)                                # 每个尺寸放到两件都看得见的视图旁边
    home = {0: (('主视图', 'top'), ('俯视图', 'bottom')), 2: (('主视图', 'left'), ('左视图', 'right')), 1: (('俯视图', 'left'), ('俯视图', 'right'), ('左视图', 'bottom'))}
    for d in sorted(D, key=lambda d: d[2]-d[1]):
        def worth(o):
            q, (rr, uu) = 0, VIEW[o[0]]
            for e in d[4:6]:
                c, ax = center(items, e)
                if e and e.rpartition('.')[0] not in seen[o[0]]:
                    q += 4
                if c is not None:                           # 圆孔优先标在能看见圆的视图里，靠孔近的一侧
                    n = np.cross(rr, uu)
                    q += 0 if abs(ax @ n) > .9 else 2
                    w = rr if o[1] in ('left', 'right') else uu
                    q += 0 if (c @ np.array(w, float) > np.array(w, float) @ ((lo+hi)/2)) == (o[1] in ('right', 'top')) else 0.5
            return q+0.6*len(side[o])
        opts = sorted(home[d[0]], key=worth)
        side[opts[0]].append(d)
    room = lambda v, s: 9+LANE*max(1, len(side[(v, s)]))
    rows = sorted(parts, key=lambda k: [int(x) if x.isdigit() else 0 for x in k.split('.')])
    RH, W3 = 5.5, dict(主视图=(ext[0], ext[2]), 俯视图=(ext[0], ext[1]), 左视图=(ext[1], ext[2]))
    sh = pd.Sheet()
    tb = sh.TB
    list_top = tb[3]+RH*(len(rows)+1)

    def fit(S):
        x0 = 30+max(room('主视图', 'left'), room('俯视图', 'left'))+4
        y1 = sh.PH-14-room('主视图', 'top')
        f = (x0, y1-ext[2]/S, x0+ext[0]/S, y1)
        gap = max(16, 6+room('俯视图', 'top')-9)
        t = (x0, f[1]-gap-ext[1]/S, f[2], f[1]-gap)
        l = (f[2]+30, f[1], f[2]+30+ext[1]/S, y1)
        ok = t[1]-room('俯视图', 'bottom') > 38 and l[2]+room('左视图', 'right') < sh.PW-8 and l[1]-room('左视图', 'bottom') > list_top+6 and (t[2]+(room('俯视图', 'right') if side.get(('俯视图', 'right')) else 0) < tb[0]-6 or t[1]-room('俯视图', 'bottom') > list_top+6 and t[2]+room('俯视图', 'right') < sh.PW-8)
        return dict(主视图=f, 俯视图=t, 左视图=l) if ok else None
    S = next((s for s in pd.SCALES if fit(s)), None)
    if S is None:
        raise ValueError('外形或明细太多，A3 三视图放不下')
    R = fit(S)
    # 投影坐标 → 图纸
    org = {v: np.array([np.vstack([x for q in L[v] for x in q]).min(0)]).ravel() for v in VIEW}
    P = {v: (lambda q, v=v: (R[v][0]+(q[0]-org[v][0])/S, R[v][1]+(q[1]-org[v][1])/S)) for v in VIEW}
    for v in VIEW:
        start = len(sh.m)
        for thin, whole in zip(S2[v], L[v]):
            for q in thin[len(whole):]:
                sh.pl([P[v](x) for x in q], layer='THIN')
            for q in whole:
                sh.pl([P[v](x) for x in q])
        x0, y0, x1, y1 = R[v]
        sh.occ.add(x0, y0, x1, y1)
        sh.view(start, S, (x0, y0))
    for (v, s), ds in side.items():
        r, u = (np.array(a, float) for a in VIEW[v])
        x0, y0, x1, y1 = R[v]
        for n, d in enumerate(ds):
            e = np.zeros(3)
            e[d[0]] = 1
            flat = s in ('top', 'bottom')
            sg = float((r if flat else u) @ e)
            i = 0 if flat else 1
            a, b = sorted(R[v][i]+(sg*q-org[v][i])/S for q in d[1:3])

            def reach(e, c):                                # 尺寸界线从该件自己的边引出，圆孔从圆心引出
                m, ax = center(items, e)
                if m is not None and abs(ax @ np.cross(r, u)) > .9:
                    return P[v]((float(r @ m), float(u @ m)))[1-i]
                k = e.rpartition('.')[0]
                q = [x for x in L[v][ks.index(k)]] if k in seen[v] else []
                if not q:
                    return {'top': y1, 'bottom': y0, 'left': x0, 'right': x1}[s]
                p = np.array([P[v](x) for x in np.vstack(q)])
                near = p[abs(p[:, i]-c) < 0.6]
                p = near if len(near) else p
                return {'top': p[:, 1].max(), 'bottom': p[:, 1].min(), 'left': p[:, 0].min(), 'right': p[:, 0].max()}[s]
            ia, ib = (d[4], d[5]) if sg > 0 else (d[5], d[4])
            off = 9+LANE*n
            w = pd.tw(d[3])
            small = b-a < w+1.5
            if flat:
                y = y1+off if s == 'top' else y0-off
                loc = (b+w/2+2, y+0.7+pd.TH/2) if small else None
                sh.dim((a, reach(ia, a)), (b, reach(ib, b)), (a, y), 0, d[3], loc)
                sh.occ.add(a-1, y-1, b+(w+4 if small else 1), y+4)
                sh.tocc.append(((a+b)/2-w/2, y, (a+b)/2+w/2, y+4) if not small else (b, y, b+w+4, y+4))
            else:
                x = x0-off if s == 'left' else x1+off
                loc = (x-0.7-pd.TH/2, b+w/2+2) if small else None
                sh.dim((reach(ia, a), a), (reach(ib, b), b), (x, a), 90, d[3], loc)
                sh.occ.add(x-4, a-1, x+1, b+(w+4 if small else 1))
                sh.tocc.append((x-4, (a+b)/2-w/2, x, (a+b)/2+w/2) if not small else (x-4, b, x, b+w+4))
    for v in VIEW:
        x0, y0, x1, y1 = R[v]
        ty = y1+5+(room('主视图', 'top') if v == '主视图' else 0) if v != '左视图' else y1+5
        sh.text('%s  %s' % (v, pd.sc_txt(S)), (x0+x1)/2, ty, h=3.5)
    for v in VIEW:                                          # 正对的圆孔画中心线
        r, u = (np.array(a, float) for a in VIEW[v])
        done = set()
        for i, it in enumerate(items.values()):
            mine = pose.sample(L[v][i], 0.5)
            for f in it.part['F'].values():
                if f['kind'] == 'cyl' and f['full'] and abs((it.R @ f['d']) @ np.cross(r, u)) > .99:
                    c = it.R @ f['p']+it.T
                    if not len(mine) or (abs(np.hypot(*(mine-[r @ c, u @ c]).T)-f['r']) < 0.05).sum() < f['r']:
                        continue                            # 被挡住的孔不画
                    x, y = P[v]((float(r @ c), float(u @ c)))
                    w = f['r']/S+2.5
                    if (round(x, 1), round(y, 1)) not in done:
                        done.add((round(x, 1), round(y, 1)))
                        sh.line((x-w, y), (x+w, y), 'CENTER')
                        sh.line((x, y-w), (x, y+w), 'CENTER')
    for k in rows:                                          # 件号：指在离别的件最远的边上
        best = max(((*clear_spot(L[v], i), v) for v in VIEW for i, name in enumerate(ks) if name.split('#')[0] == k), key=lambda b: b[0])
        if best[1] is not None:
            v = best[2]
            at, c = P[v](best[1]), ((R[v][0]+R[v][2])/2, (R[v][1]+R[v][3])/2)
            ang = float(np.degrees(np.arctan2(at[1]-c[1], at[0]-c[0])))
            sh.balloon(at, k, pref=(ang, ang+30, ang-30))
    for d in got['angles']:                                 # 装配角度：指在斜边上，写清对哪件的边
        k, _, f = d['a'].rpartition('.')
        if not d['ok'] or items[k].part['F'][f.upper()]['kind'] != 'plane':
            continue
        F = items[k].part['F'][f.upper()]
        nn, off = items[k].R @ F['n'], F['off']+(items[k].R @ F['n']) @ items[k].T
        for v in sorted(VIEW, key=lambda v: v != '俯视图'):
            r, u = (np.array(a, float) for a in VIEW[v])
            if abs(nn @ np.cross(r, u)) < .02 and k in seen[v]:
                p = pose.sample(L[v][ks.index(k)], 1.0)
                p = p[abs(p @ [r @ nn, u @ nn]-off) < 0.05]
                if len(p) > 3:
                    sh.leader(P[v](p[len(p)//2]), '%s 与件 %s 边' % (d['text'] if '°' in d['text'] else pd.fmt(d['value'])+'°', d['b'].split('#')[0]))
                    break
    table(sh, tb, rows, parts, RH)
    note = ['本图用于组对定位，尺寸单位 mm，括号内为参考尺寸', '定位尺寸取自客户装配图，未注公差按客户装配图执行', '点焊定位后复核全部定位尺寸，合格再满焊']
    if got['moved']:
        note.append('件 %s 的位置客户图没有标全，按客户图线条量得，组对时以实配为准' % '、'.join(sorted({k.split('#')[0] for k in got['moved']})))
    if drift(got):
        note.append('客户图标注与零件实体有小差：'+'，'.join('标 %s 实测 %s' % x for x in drift(got))+'。图中标实测值，成品按客户图标注检验')
    inf = dict(info, S=S, mat='组焊件' if info.get('weld') else '装配件', sheets=2)
    sh.frame(dict(inf, sheet_no=1, notes=note))
    sh.save(base)
    second(base+'2', inf, items, parts, got, touch, shapes, ks, rows)
    return S, len(D)


def table(sh, tb, rows, parts, RH):
    x0, x1, y = tb[0], tb[2], tb[3]
    cols = [('序号', 12), ('图号', 44), ('名称', 58), ('数量', 14), ('材料', 38), ('单重 kg', 24)]
    top = y+RH*(len(rows)+1)
    xx = x0
    for nm, w in cols:
        sh.text(nm, xx+w/2, y+RH/2, h=2.5, occ=False)
        sh.line((xx, y), (xx, top), 'THIN')
        xx += w
    for i, k in enumerate(rows):
        yy, p, xx = y+RH*(i+1), parts[k], x0
        sh.line((x0, yy), (x1, yy), 'THIN')
        for (nm, w), s in zip(cols, (k, p['no'], p['name'], str(p['qty']), p.get('mat') or '', pd.fmt(p['kg']) if p.get('kg') else '')):
            h = 2.5 if pd.tw(s, 2.5) < w-1 else max(1.8, 2.5*(w-1)/pd.tw(s, 2.5))
            sh.text(s, xx+w/2, yy+RH/2, h=h, occ=False)
            xx += w
    sh.line((x0, top), (x1, top), 'FRAME')
    sh.line((x1, y), (x1, top), 'FRAME')
    sh.occ.add(x0, y, x1, top)


def wrap(s, h, w):
    out, cur = [], ''
    for c in s:
        if pd.tw(cur+c, h) > w and c not in '，。；、）)：.0123456789':
            out.append(cur)
            cur = ''
        cur += c
    return out+[cur]


def second(base, info, items, parts, got, touch, shapes, ks, rows):
    sh = pd.Sheet()
    s2, s6 = 2**.5, 6**.5
    r, u = (1/s2, 1/s2, 0), (-1/s6, 1/s6, 2/s6)             # 从右前上方看
    L = pose.outlines(shapes, r, u)
    J = joints(items, touch, got['read'].get('welds'), r, u)
    p = np.vstack([x for q in L for x in q])
    a, b = p.min(0), p.max(0)
    S = next((s for s in pd.SCALES if (b-a)[0]/s <= 165 and (b-a)[1]/s <= 205), pd.SCALES[-1])
    ox, oy = 122-(b-a)[0]/S/2, 165-(b-a)[1]/S/2
    P = lambda q: (ox+(q[0]-a[0])/S, oy+(q[1]-a[1])/S)
    start = len(sh.m)
    for q in [x for k in L for x in k]:
        sh.pl([P(x) for x in q])
    sh.view(start, S, (ox, oy))
    sh.occ.add(ox, oy, ox+(b-a)[0]/S, oy+(b-a)[1]/S)
    sh.text('轴测图  %s' % pd.sc_txt(S), 122, oy+(b-a)[1]/S+24, h=3.5)
    c = np.array([122, 165])
    ang = lambda q: float(np.degrees(np.arctan2(q[1]-c[1], q[0]-c[0])))
    for n, j in enumerate(J, 1):                            # 焊缝引线先占位，件号绕着它排
        for q in j['at'][:2]:
            at = P(q)
            sh.leader(at, 'W%d' % n, pref=[ang(at)+d for d in (0, 20, -20, 40, -40, 60, -60, 80, -80)], dot=True)
    for i, k in enumerate(ks):
        if L[i]:
            at = P(clear_spot(L, i)[1])
            sh.balloon(at, k.split('#')[0], pref=(ang(at), ang(at)+30, ang(at)-30))
    x0, x1, y = 235.0, sh.PW-10, sh.PH-16
    sh.text('焊缝要求（照客户原图）' if J else '装配要求（照客户原图）', x0, y, h=3.5, align='MIDDLE_LEFT')
    y -= 8
    for n, j in enumerate(J, 1):
        name = 'W%d' % n
        first = '%s  件 %s 与件 %s%s' % (name, *j['pair'], '' if j['at'] else '（轴测图中被挡住）')
        sh.text(first, x0, y, h=3, align='MIDDLE_LEFT')
        y -= 5
        for t in j['text']:
            for s in wrap('· '+t, 2.5, x1-x0-12):
                sh.text(s, x0+4, y, h=2.5, align='MIDDLE_LEFT')
                y -= 4.3
        y -= 1.6
    from ai_import import plain
    notes = [plain(x, 400) for x in (got['read'].get('notes') or [])]
    for i, t in enumerate(notes, 1):
        for k, s in enumerate(wrap('%d. %s' % (i, t), 2.5, x1-x0-8)):
            if y < sh.TB[3]+8:
                break
            sh.text(s, x0, y, h=2.5, align='MIDDLE_LEFT')
            y -= 4.3
        else:
            continue
        sh.text('其余见客户原图技术要求', x0, y, h=2.5, align='MIDDLE_LEFT')
        break
    sh.frame(dict(info, S=S, sheet_no=2, notes=[]))
    sh.save(base)
