"""AI生产系统 · 焊缝节点大样 / 局部剖视(工程师 2026-12-08：每一处焊缝都要引线标注；三视图看不到的用局部剖；节点图放在图纸空白处)
做法：
- 三维贴合(contacts3d)按连通块拆成一处处焊缝；焊缝走向 = 贴合点主方向
- 每处焊缝做一个"横截焊缝"的局部剖视：剖切面过焊缝中点、垂直焊缝走向；剖面画剖面线(薄板涂黑)，剖切面后面一段看得见的棱线细线画
- 剖面上两件交角处画焊脚三角(a×√2)，引线 + ISO 2553 焊缝符号；同一剖面经过的其它焊缝一起标
- 主视图上画剖切符号(粗短线 + 箭头 + 字母)，节点图标 "A-A  M 1:2"
"""
import math, itertools
import numpy as np
from shapely.geometry import LineString, Polygon, Point, MultiLineString, box
from shapely.ops import unary_union, polygonize
from shapely import affinity
from hlr import project, VIEWS, make_view
import proddraw as PD
from drawing_colors import category

LETTERS = [c for c in 'ABCDEFGHJKLMNPRSTUVWXYZ'] + ['A%d' % i for i in range(1, 40)]


def comps(c, vs):
    """贴合体素中心 → 连通块(隔 1 格也算连着)，大的在前"""
    K = np.round(c / vs).astype(np.int64); idx = {tuple(k): i for i, k in enumerate(K.tolist())}
    seen = np.zeros(len(K), bool); out = []; nb = list(itertools.product((-2, -1, 0, 1, 2), repeat=3))
    for i in range(len(K)):
        if seen[i]: continue
        st = [i]; seen[i] = True; g = []
        while st:
            j = st.pop(); g.append(j); k = K[j]
            for d in nb:
                q = idx.get((k[0] + d[0], k[1] + d[1], k[2] + d[2]))
                if q is not None and not seen[q]: seen[q] = True; st.append(q)
        out.append(c[g])
    return sorted(out, key=len, reverse=True)


def weld_dir(cp):
    """焊缝走向：贴合点主方向(接近坐标轴就取坐标轴)"""
    if len(cp) < 3: return np.array([1.0, 0, 0])
    X = cp - cp.mean(0); w, v = np.linalg.eigh(X.T @ X)
    e = v[:, -1]
    if w[-1] < 4 * max(w[-2], 1e-9):                                   # 面接触/一圈：取跨度最大的坐标轴
        e = np.eye(3)[int(np.argmax(np.ptp(cp, 0)))]
    k = int(np.argmax(np.abs(e)))
    if abs(e[k]) > 0.96: e = np.eye(3)[k]
    return e / np.linalg.norm(e)


def view_along(e):
    best = max(VIEWS.items(), key=lambda kv: abs(kv[1][2] @ e))
    if abs(best[1][2] @ e) > 0.99: return best[0], best[1]
    up = np.array([0, 1.0, 0]) if abs(e[1]) < 0.9 else np.array([0, 0, 1.0])
    return None, make_view(e, up)


def slice_part(p, ctr, U, Vv, D, R):
    """网格与剖切面(过 ctr、法向 D)的截面 → 面内 (u,v) 多边形(相对 ctr)，只留 R 范围内"""
    V = p['V']; s = (V - ctr) @ D; s = np.where(np.abs(s) < 1e-7, 1e-7, s)
    F = p['F']; sf = s[F]; m = (sf.min(1) < 0) & (sf.max(1) > 0)
    if not m.any(): return None
    F = F[m]; uv = np.c_[(V - ctr) @ U, (V - ctr) @ Vv]
    segs = []
    E = [np.sort(F[:, [0, 1]], 1), np.sort(F[:, [1, 2]], 1), np.sort(F[:, [2, 0]], 1)]
    X = []
    for e in E:
        a, b = e[:, 0], e[:, 1]; cr = (s[a] * s[b]) < 0; t = s[a] / np.where(cr, s[a] - s[b], 1)
        P = uv[a] + (uv[b] - uv[a]) * t[:, None]; X.append((cr, P))
    for i in range(len(F)):
        q = [X[k][1][i] for k in range(3) if X[k][0][i]]
        if len(q) == 2: segs.append((tuple(np.round(q[0], 4)), tuple(np.round(q[1], 4))))
    if not segs: return None
    polys = list(polygonize(unary_union(MultiLineString(segs))))
    if not polys:                                                       # 网格不封闭：截线加粗当截面
        g = unary_union(MultiLineString(segs)).buffer(0.6).intersection(Point(0, 0).buffer(R * 1.5, 64))
        return g if not g.is_empty else None
    g = polys[0]
    for q in polys[1:]: g = g.symmetric_difference(q)               # 外轮廓 / 孔交替(奇偶规则)
    g = g.buffer(0).intersection(Point(0, 0).buffer(R * 1.5, 64))
    return g if not g.is_empty else None


def fillets(A, B, leg):
    """两件截面交角处的焊脚三角形(闭运算补出的角 → 凸包)"""
    if A is None or B is None or A.distance(B) > leg: return []
    cl = lambda g: g.buffer(leg, 16).buffer(-leg, 16)
    G = cl(unary_union([A, B])).difference(cl(A)).difference(cl(B)).difference(unary_union([A, B]))
    out = []
    for g in getattr(G, 'geoms', [G]):
        if g.is_empty or g.area < 0.08 * leg * leg: continue
        if g.distance(A) > 0.05 * leg or g.distance(B) > 0.05 * leg: continue
        h = g.convex_hull
        if h.area > 2.5 * leg * leg: h = h.intersection(Point(h.centroid).buffer(leg))   # 缝隙太长的只画焊脚大小
        out.append(h)
    return out


@category('HATCHING')
def hatch(sh, g, ang, sp=1.6):
    """剖面线：薄的涂黑，厚的 45° 细线(相邻件方向相反)"""
    for p in getattr(g, 'geoms', [g]):
        if p.is_empty or p.area < 0.05: continue
        thin = p.area / max(p.length / 2, 1e-6) < 1.3
        if thin:
            h = sh.m.add_hatch(dxfattribs={'layer': 'OUT'}); h.set_solid_fill(color=7)
            h.paths.add_polyline_path(list(p.exterior.coords)[:-1], is_closed=True, flags=1)
            for i in p.interiors: h.paths.add_polyline_path(list(i.coords)[:-1], is_closed=True, flags=16)
            continue
        x0, y0, x1, y1 = p.bounds; c = ((x0 + x1) / 2, (y0 + y1) / 2); L = math.hypot(x1 - x0, y1 - y0) / 2 + 1
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        n = int(L / sp) + 1
        for k in range(-n, n + 1):
            o = k * sp; ln = LineString([(c[0] - ca * L - sa * o, c[1] - sa * L + ca * o), (c[0] + ca * L - sa * o, c[1] + sa * L + ca * o)])
            r = p.intersection(ln)
            for s in getattr(r, 'geoms', [r]):
                if s.geom_type == 'LineString' and s.length > 0.2: sh.line(s.coords[0], s.coords[-1], 'THIN')


@category('SYMBOL')
def wsym(sh, at, lab, both=False, rects=(), Rs=(12, 17, 23, 30, 38, 47, 57, 68, 80), cnt=1):
    """ISO 2553 角焊缝符号：箭头 → 基准线 + (单面时)虚线识别线 + 三角 + a 值；双面角焊缝三角上下都画"""
    TB = sh.TB; Lr = 20
    for R in Rs:
        for ang in (50, 130, -50, -130, 70, 110, -70, -110, 25, 155, -25, -155):
            ex = at[0] + R * math.cos(math.radians(ang)); ey = at[1] + R * math.sin(math.radians(ang)); d = 1 if math.cos(math.radians(ang)) > 0 else -1
            tl = (' %d处' % cnt) if cnt > 1 else ''; Lt = PD.tw(tl, 2.5) + 2 if tl else 0
            x0, x1 = sorted((ex, ex + d * (Lr + Lt)))
            if not (28 < x0 and x1 < sh.PW - 8 and 10 < ey < sh.PH - 11) or (x1 > TB[0] and ey < TB[3] + 5): continue
            if any(not (x1 < r[0] or x0 > r[2] or ey + 5 < r[1] or ey - 4.5 > r[3]) for r in rects): continue
            if not sh.lead_ok([at, (ex, ey)], (x0, ey - 4.5, x1, ey + 5)): continue
            sh.line(at, (ex, ey), 'LEAD'); sh.arrow(at, (ex, ey), layer='LEAD'); sh.line((ex, ey), (ex + d * Lr, ey), 'DIM')
            cx = ex + d * Lr * 0.55
            sh.pl([(cx - 1.6, ey), (cx - 1.6, ey + 3.2), (cx + 1.6, ey)], True, 'DIM')
            if both: sh.pl([(cx - 1.6, ey), (cx - 1.6, ey - 3.2), (cx + 1.6, ey)], True, 'DIM'); sh.text(lab, cx - 2.5, ey - 0.4, h=2.5, align='TOP_RIGHT', layer='DIM', occ=False)
            else:
                for k in range(4): xa = ex + d * (2 + k * 4.5); sh.line((xa, ey - 1.6), (xa + d * 2.6, ey - 1.6), 'DIM')
            sh.text(lab, cx - 2.5, ey + 0.4, h=2.5, align='BOTTOM_RIGHT', layer='DIM', occ=False)
            if tl:
                xe = ex + d * Lr; sh.line((xe, ey), (xe + d * 2, ey + 1.6), 'DIM'); sh.line((xe, ey), (xe + d * 2, ey - 1.6), 'DIM')
                sh.text(tl.strip(), xe + d * 2.6, ey, h=2.5, align='MIDDLE_LEFT' if d > 0 else 'MIDDLE_RIGHT', layer='DIM', occ=False)
            sh.lead_commit([at, (ex, ey), (ex + d * Lr, ey)], (x0 - 1, ey - 4.5, x1 + 1, ey + 4.5))
            a0, a1 = sorted((at[0], ex)); b0, b1 = sorted((at[1], ey))
            if a1 - a0 > 4 and b1 - b0 > 4: pass
            return True
    return False


def plan(welds, item_of_thick, vs=6.0):
    """焊缝 → 节点图计划：每处焊缝(连通块)一个剖切面，能被已有剖面切到的焊缝并进去"""
    items = []
    for a, b, n, mid, c in welds:
        cs = comps(c, vs)
        for k, cp in enumerate(cs):
            if len(cp) < 3 and k > 0: continue
            items.append(dict(a=a, b=b, cp=cp, nsame=len(cs)))
    dets = []
    for w in sorted(items, key=lambda w: -len(w['cp'])):
        cp = w['cp']; ta, tb = item_of_thick(w['a']), item_of_thick(w['b'])
        hit = None
        for d in dets:
            U, Vv, D = d['view']; r = cp - d['ctr']
            near = (np.abs(r @ D) < vs * 0.8) & (np.hypot(r @ U, r @ Vv) < 0.75 * d['R'])
            if near.any(): hit = d; break
        if hit:
            if (w['a'], w['b']) not in [(x['a'], x['b']) for x in hit['welds']]: hit['welds'].append(w)
            continue
        # 同一对零件的另几处(对称/多段)：已经有节点图的不再出，只记"共 n 处"
        if any((x['a'], x['b']) == (w['a'], w['b']) for d in dets for x in d['welds']): continue
        ctr = cp[np.argmin(np.linalg.norm(cp - cp.mean(0), axis=1))]
        Rw = min(max(5 * max(ta, tb), 45.0), 160.0)
        loc = cp[np.linalg.norm(cp - ctr, axis=1) < max(Rw, 60)]           # 局部走向(一圈焊缝取中点附近那一段)
        e = weld_dir(loc if len(loc) >= 3 else cp); vname, view = view_along(e)
        dets.append(dict(ctr=ctr, view=view, vname=vname, R=Rw, welds=[w]))
    return dets


def sections(parts, item_of, d):
    """节点剖面(各件截面)，先算好：剖不到焊缝两件的节点不出"""
    U, Vv, D = [np.asarray(x, float) for x in d['view']]; ctr = d['ctr']; R = d['R']
    near = [p for p in parts if np.all(p['V'].min(0) < ctr + 2 * R) and np.all(p['V'].max(0) > ctr - 2 * R)]
    circ = Point(0, 0).buffer(R, 72); secs = {}
    for p in near:
        it = item_of(p['path'])
        if not it: continue
        g = slice_part(p, ctr, U, Vv, D, R)
        if g is not None:
            g = g.intersection(circ)
            if not g.is_empty: secs[it] = unary_union([secs[it], g]) if it in secs else g
    d['secs'] = secs; d['near'] = near
    d['welds'] = [w for w in d['welds'] if w['a'] in secs and w['b'] in secs and secs[w['a']].distance(secs[w['b']]) < 8]
    return bool(d['welds'])


def render(sh, parts, item_of, thick, d, cc, S, letter, ballooned):
    """在图纸 cc(圆心) 处按比例 S 画节点剖视 d"""
    U, Vv, D = [np.asarray(x, float) for x in d['view']]; ctr = d['ctr']; R = d['R']; rp = R / S
    if 'secs' not in d: sections(parts, item_of, d)
    near = d['near']; secs = dict(d['secs'])
    P = lambda u, v: (cc[0] + u / S, cc[1] + v / S)
    circ = Point(0, 0).buffer(R, 72)
    # 剖切面后面看得见的棱线
    uc, vc, dc = ctr @ U, ctr @ Vv, ctr @ D
    pix = S * 0.15
    try:
        Pj = project(near, (U, Vv, D), pix, zr=(dc + 0.05, dc + 1.2 * R), win=(uc - R, vc - R, uc + R, vc + R))
        for sg in Pj['segs'].values():
            for a, b in sg:
                ln = LineString([(a[0] * pix - R, a[1] * pix - R), (b[0] * pix - R, b[1] * pix - R)]).intersection(circ)
                for s in getattr(ln, 'geoms', [ln]):
                    if s.geom_type == 'LineString' and s.length > 0: sh.line(P(*s.coords[0]), P(*s.coords[-1]), 'THIN')
    except Exception as ex: print('  节点投影失败', repr(ex)[:80])
    keys = sorted(secs, key=lambda k: [int(x) for x in k.split('.')])
    for i, it in enumerate(keys):
        g = secs[it].intersection(circ)
        if g.is_empty: continue
        gp = affinity.translate(affinity.scale(g, 1 / S, 1 / S, origin=(0, 0)), cc[0], cc[1])
        for pg in getattr(gp, 'geoms', [gp]):
            if pg.geom_type != 'Polygon': continue
            sh.pl(list(pg.exterior.coords), True, 'OUT')
            for r in pg.interiors: sh.pl(list(r.coords), True, 'OUT')
        hatch(sh, gp, 45 if i % 2 == 0 else 135)
        secs[it] = g
    sh.circle(cc, rp, 'THIN')
    sh.occ.add(cc[0] - rp, cc[1] - rp, cc[0] + rp, cc[1] + rp)
    lab = '%s-%s  %s' % (letter, letter, PD.sc_txt(S)); sh.text(lab, cc[0], cc[1] + rp + 5, h=3.5)
    # 焊脚 + 符号
    nsym = 0; done = []
    for w in d['welds']:
        A, B = secs.get(w['a']), secs.get(w['b'])
        a_ = max(3, round(1.2 * min(thick(w['a']), thick(w['b']))))          # 未注焊脚高度 z = 1.2×最薄板(工程师 12-08)
        fl = fillets(A, B, a_) if A is not None and B is not None else []
        fl = [f for f in fl if f.centroid.distance(Point(0, 0)) < R * 0.92]
        for f in fl:
            fp = affinity.translate(affinity.scale(f, 1 / S, 1 / S, origin=(0, 0)), cc[0], cc[1])
            h = sh.m.add_hatch(dxfattribs={'layer': 'WELD'}); h.set_solid_fill(color=7); h.paths.add_polyline_path(list(fp.exterior.coords)[:-1], is_closed=True, flags=1)
        txt = 'z%d' % a_
        if fl:
            f = max(fl, key=lambda f: f.area); at = P(*f.centroid.coords[0])
        elif A is not None and B is not None and A.distance(B) < 8:
            from shapely.ops import nearest_points
            q = nearest_points(A, B)[0]
            if q.distance(Point(0, 0)) > R * 0.95: continue
            at = P(q.x, q.y)
        else: continue
        both = len(fl) >= 2 and max(fl[0].distance(fl[1]), 0) > 0.5 * thick(w['a'])
        if wsym(sh, at, txt, both=both, cnt=w['nsame']): nsym += 1; done.append((w['a'], w['b']))
    # 件号(剖面里每个件)
    for it in keys:
        g = secs[it]
        if g.is_empty or g.area < 1: continue
        q = g.representative_point(); at = P(q.x, q.y)
        sh.balloon(at, it.split('.')[-1], pref=(math.degrees(math.atan2(at[1] - cc[1], at[0] - cc[0])),))
    return done


@category('SECTION')
def mark(sh, v, P_, to_sheet, D, ctr, R, S, letter):
    """主视图上画剖切符号：剖切面迹线两端粗短线 + 箭头(看的方向) + 字母"""
    U_, V_, Dv = VIEWS[v]
    if abs(Dv @ D) > 0.15: return False
    i = (ctr @ U_ - P_['u0']) / P_['pix']; j = (ctr @ V_ - P_['v0']) / P_['pix']
    c = to_sheet(v, i, j); dp = np.array([D @ U_, D @ V_], float); dp /= np.linalg.norm(dp); tr = np.array([-dp[1], dp[0]])
    ext = max(R / S, 2.5)
    for sgn in (1, -1):
        a = np.array(c) + sgn * tr * (ext + 0.8); b = a + sgn * tr * 4
        sh.pl([tuple(a), tuple(b)], layer='OUT', const_width=0.7)
        e_ = b + dp * 3.5
        sh.__dict__.setdefault('mocc', []).append((min(a[0], b[0], e_[0]) - 1, min(a[1], b[1], e_[1]) - 1, max(a[0], b[0], e_[0]) + 1, max(a[1], b[1], e_[1]) + 1))
        e = b + dp * 3.5; sh.line(tuple(b), tuple(e), 'DIM'); sh.arrow(tuple(e), tuple(b))
        w_ = PD.tw(letter, 3); small = [r for r in sh.occ.r if (r[2] - r[0]) * (r[3] - r[1]) < 600]     # 只避开字、件号圈、符号(视图大框不算)
        def free(t):
            bx_ = (t[0] - w_ / 2 - 0.4, t[1] - 1.9, t[0] + w_ / 2 + 0.4, t[1] + 1.9)
            if any(PD._seg_box(p, q, bx_, 0.2) for p, q in sh.lsegs): return False      # 字母不压引线
            if any(not (bx_[2] < r[0] or bx_[0] > r[2] or bx_[3] < r[1] or bx_[1] > r[3]) for r in sh.tocc): return False   # 不压任何文字(尺寸数字、标题)
            return not any(not (t[0] + w_ / 2 + 0.6 < a or t[0] - w_ / 2 - 0.6 > c_ or t[1] + 2.1 < b_ or t[1] - 2.1 > d) for a, b_, c_, d in small)
        cands = [e + dp * 2.2 + sgn * tr * (0.5 + 2.2 * k) for k in range(6)] + [b + dp * (-2.5 - 2.2 * k) + sgn * tr * 1.5 for k in range(4)] + [e + dp * (4.5 + 2.2 * k) for k in range(4)]
        cands += [e + dp * (2.2 + 2.2 * k) + sgn * tr * (0.5 + 2.2 * j) for k in range(1, 6) for j in range(-3, 6)]
        cands += [b + np.array([math.cos(math.radians(a)), math.sin(math.radians(a))]) * rr for rr in (5, 7, 9, 12, 15) for a in range(0, 360, 30)]
        t = next((q for q in cands if free(q)), cands[0])
        sh.text(letter, t[0], t[1], h=3, occ=True); sh.__dict__.setdefault('mocc', []).append((t[0] - w_ / 2 - 0.5, t[1] - 2, t[0] + w_ / 2 + 0.5, t[1] + 2))
    return True


def find_spot(sh, w, h, notes_h_, cell=2.0, avoid=()):
    """图面上第一个能放下 w×h 的空位(从上往下、从左往右)"""
    x0, y0, x1, y1 = 27.0, 7.0, sh.PW - 7, sh.PH - 7
    nx, ny = int((x1 - x0) / cell), int((y1 - y0) / cell); G = np.zeros((ny, nx), bool)
    def mk(a, b, c, d, pad=2):
        i0 = max(0, int((a - pad - x0) / cell)); i1 = min(nx, int((c + pad - x0) / cell) + 1); j0 = max(0, int((b - pad - y0) / cell)); j1 = min(ny, int((d + pad - y0) / cell) + 1)
        G[j0:j1, i0:i1] = True
    for r in list(sh.occ.r) + list(avoid): mk(*r)
    mk(sh.TB[0], 0, sh.PW, sh.TB[3] + 2); mk(25, 0, sh.TB[0], 10 + notes_h_)
    cw, chh = int(math.ceil(w / cell)), int(math.ceil(h / cell))
    if cw > nx or chh > ny: return None
    I = np.zeros((ny + 1, nx + 1), np.int64); I[1:, 1:] = np.cumsum(np.cumsum(G, 0), 1)
    S_ = I[chh:, cw:] - I[:-chh, cw:] - I[chh:, :-cw] + I[:-chh, :-cw]
    ok = np.argwhere(S_ == 0)
    if not len(ok): return None
    ok = ok[np.lexsort((ok[:, 1], -ok[:, 0]))]                          # 先上后下，再左到右
    j, i = ok[0]
    return (x0 + i * cell, y0 + j * cell, x0 + (i + cw) * cell, y0 + (j + chh) * cell)


def full_section(parts, item_of, missing):
    """三视图上看不到的件 → 选一个剖切面(三个方向 × 几个位置)切到最多的这些件"""
    best = None
    bb = {}
    for p in parts:
        it = item_of(p['path'])
        if not it: continue
        lo, hi = p['V'].min(0), p['V'].max(0)
        if it in bb: bb[it] = (np.minimum(bb[it][0], lo), np.maximum(bb[it][1], hi))
        else: bb[it] = (lo, hi)
    allv = np.vstack([p['V'] for p in parts]); LO, HI = allv.min(0), allv.max(0)
    for v in ('top', 'front', 'left'):
        U, Vv, D = [np.asarray(x, float) for x in VIEWS[v]]; k = int(np.argmax(np.abs(D)))
        for q in np.linspace(0.2, 0.8, 13):
            x = LO[k] + q * (HI[k] - LO[k])
            cut = [it for it, (lo, hi) in bb.items() if lo[k] < x < hi[k]]
            sc = 3 * len([c for c in cut if c in missing]) + 0.1 * len(cut) - abs(q - 0.5)
            if best is None or sc > best[0]: best = (sc, v, k, x, cut)
    if not best or not any(c in missing for c in best[4]): return None
    _, v, k, x, cut = best
    ctr = (LO + HI) / 2; ctr[k] = x
    return dict(v=v, ctr=ctr, cut=cut, LO=LO, HI=HI)


def render_full(sh, parts, item_of, fs, S, org, letter, balloon_items):
    """整体剖视图：剖面线 + 剖切面后看得见的棱线；org = 图纸上视图左下角"""
    v = fs['v']; U, Vv, D = [np.asarray(x, float) for x in VIEWS[v]]; ctr = fs['ctr']
    allv = np.vstack([p['V'] for p in parts]); u0, v0, u1, v1 = (allv @ U).min(), (allv @ Vv).min(), (allv @ U).max(), (allv @ Vv).max()
    P = lambda u, w: (org[0] + (u - u0) / S, org[1] + (w - v0) / S)
    pix = S * 0.3; dc = ctr @ D
    Pj = project(parts, (U, Vv, D), pix, zr=(dc + 0.05, np.inf), win=(u0, v0, u1, v1))
    for sg in Pj['segs'].values():
        for a, b in sg: sh.line((org[0] + a[0] * pix / S, org[1] + a[1] * pix / S), (org[0] + b[0] * pix / S, org[1] + b[1] * pix / S))
    secs = {}
    for p in parts:
        it = item_of(p['path'])
        if not it: continue
        g = slice_part(p, ctr, U, Vv, D, 1e6)
        if g is not None: secs[it] = unary_union([secs[it], g]) if it in secs else g
    uc, vc = ctr @ U, ctr @ Vv
    keys = sorted(secs, key=lambda k: [int(x) for x in k.split('.')])
    for i, it in enumerate(keys):
        g = affinity.translate(affinity.scale(secs[it], 1 / S, 1 / S, origin=(0, 0)), org[0] + (uc - u0) / S, org[1] + (vc - v0) / S)
        for pg in getattr(g, 'geoms', [g]):
            if pg.geom_type != 'Polygon': continue
            sh.pl(list(pg.exterior.coords), True, 'OUT')
            for r in pg.interiors: sh.pl(list(r.coords), True, 'OUT')
        hatch(sh, g, 45 if i % 2 == 0 else 135)
        secs[it] = g
    W, H = (u1 - u0) / S, (v1 - v0) / S
    sh.occ.add(org[0], org[1], org[0] + W, org[1] + H)
    sh.text('%s-%s  %s' % (letter, letter, PD.sc_txt(S)), org[0] + W / 2, org[1] + H + 6, h=3.5)
    sh.dim((org[0], org[1]), (org[0] + W, org[1]), (org[0], org[1] - 8), 0, PD.fmt(round(u1 - u0)))
    sh.occ.add(org[0], org[1] - 11, org[0] + W, org[1])
    # 件号：三视图上没出现过的件，在剖面(或看得见的地方)引出
    ID = Pj['ID']
    for it in balloon_items:
        at = None
        if it in secs and not secs[it].is_empty: q = secs[it].representative_point(); at = (q.x, q.y)
        else:
            idx = [i for i, p in enumerate(parts) if item_of(p['path']) == it]
            m = np.isin(ID, idx)
            if m.any():
                ii, jj = np.nonzero(m); k = len(ii) // 2; at = (org[0] + ii[k] * pix / S, org[1] + jj[k] * pix / S)
        if at: sh.balloon(at, it.split('.')[-1])
    return W, H
