"""折弯件：从拆图的"薄带剖面"读折弯序列，在展开图上定折弯线，再把展开图折成三维。
- section_from_strip(poly, t)：厚度≈t 的细长多边形 → 中性层折线 [(长度, 转角°)...]、内圆角
- bends_single_axis(flat, sec)：单方向折弯 → 展开图上的折弯线(平行)，带 上折/下折+角度
- bends_notched_box(flat)：四角带缺口的盘/盒 → 缺口内角连线为折弯线，四边上折 90°
- fold(flat, bends, t)：展开图按折弯线切面、绕折弯线旋转 → 三维 extrude 形体列表"""
import math, collections
import numpy as np
from shapely.geometry import Polygon, LineString, Point, box
from shapely.ops import split, unary_union

K_FACTOR = 0.4          # 中性层系数（车间可改）

def _edges(poly):
    c = list(poly.exterior.coords)
    return [(np.array(c[i]), np.array(c[i + 1])) for i in range(len(c) - 1)]

def section_from_strip(poly, t, tol=0.25):
    """薄带剖面 → 段列表 [{len, dir, mid0, mid1}] + 转角；只用长直边成对的部分"""
    es = [(a, b) for a, b in _edges(poly) if np.linalg.norm(b - a) > max(1.5 * t, 4.0)]
    segs = []; used = set()
    for i, (a, b) in enumerate(es):
        if i in used: continue
        d = (b - a) / np.linalg.norm(b - a); n = np.array([-d[1], d[0]]); best = None
        for j, (c, e) in enumerate(es):
            if j == i or j in used: continue
            d2 = (e - c) / np.linalg.norm(e - c)
            if abs(abs(d @ d2) - 1) > 0.002: continue
            dist = abs((c - a) @ n)
            if abs(dist - t) > max(tol, 0.08 * t): continue
            # 投影重叠
            s = sorted([0, (b - a) @ d]); s2 = sorted([(c - a) @ d, (e - a) @ d])
            ov = min(s[1], s2[1]) - max(s[0], s2[0])
            if ov <= t: continue
            if best is None or ov > best[0]: best = (ov, j, c, e)
        if best:
            ov, j, c, e = best; used.update((i, j))
            # 中线：两条边投影重叠段的中点连线
            s = sorted([0, (b - a) @ d]); s2 = sorted([(c - a) @ d, (e - a) @ d]); lo, hi = max(s[0], s2[0]), min(s[1], s2[1])
            off = ((c - a) @ n) / 2
            m0 = a + d * lo + n * off; m1 = a + d * hi + n * off
            segs.append({'p': m0, 'q': m1, 'len': hi - lo})
    if not segs: return None
    # 按首尾相近排成一条链
    chain = [segs.pop(0)]
    while segs:
        tail = chain[-1]['q']; head = chain[0]['p']; best = None
        for k, s in enumerate(segs):
            for end, flip in ((tail, False), (head, True)):
                for rev in (False, True):
                    p = s['q'] if rev else s['p']
                    dd = np.linalg.norm(p - end) if not flip else np.linalg.norm((s['p'] if rev else s['q']) - end)
                    if best is None or dd < best[0]: best = (dd, k, flip, rev)
        dd, k, flip, rev = best; s = segs.pop(k)
        if rev: s = {'p': s['q'], 'q': s['p'], 'len': s['len']}
        if flip: chain.insert(0, s)
        else: chain.append(s)
        if dd > 6 * t + 40: break
    # 转角（左转为正）
    out = []
    for i, s in enumerate(chain):
        d = (s['q'] - s['p']) / max(s['len'], 1e-9); ang = 0.0
        if i + 1 < len(chain):
            s2 = chain[i + 1]; d2 = (s2['q'] - s2['p']) / max(s2['len'], 1e-9)
            ang = math.degrees(math.atan2(d[0] * d2[1] - d[1] * d2[0], d @ d2))
        gap = float(np.linalg.norm(chain[i + 1]['p'] - s['q'])) if i + 1 < len(chain) else 0.0
        out.append({'len': float(s['len']), 'turn': round(ang, 2), 'gap': gap})
    return out

def developed(sec, t, chain_pts=None):
    """直段(不含圆弧) + 每个折弯的中性层弧长 → (各直段长, 折弯列表[{after,turn,arc,R}])"""
    L = [s['len'] for s in sec]; bends = []
    for i, s in enumerate(sec[:-1]):
        th = math.radians(abs(s['turn']))
        if th < 1e-3: continue
        c = s.get('gap', 0.0)
        Rm = c / (2 * math.sin(th / 2)) if c > 1e-6 else t / 2            # 中线半径
        Rn = max(Rm - t / 2, 0) + K_FACTOR * t                              # 中性层半径
        bends.append({'after': i, 'turn': s['turn'], 'arc': Rn * th, 'R_in': round(max(Rm - t / 2, 0), 2)})
    return L, bends

def bends_single_axis(flat_poly, sec, t):
    """→ 折弯线列表 [{p,q,angle,dir}]（展开图坐标，平行于展开图某一边）"""
    L, bends = developed(sec, t)
    if not bends: return [], None
    b = flat_poly.bounds; W, H = b[2] - b[0], b[3] - b[1]
    total = sum(L) + sum(x['arc'] for x in bends)
    axis = 0 if abs(W - total) <= abs(H - total) else 1
    span = W if axis == 0 else H; sc = span / total if total > 0 else 1
    pos = 0.0; out = []
    for i, s in enumerate(L):
        pos += s; bb = next((x for x in bends if x['after'] == i), None)
        if bb:
            c = (pos + bb['arc'] / 2) * sc; pos += bb['arc']
            if axis == 0: p, q = (b[0] + c, b[1] - 1), (b[0] + c, b[3] + 1)
            else: p, q = (b[0] - 1, b[1] + c), (b[2] + 1, b[1] + c)
            out.append({'p': p, 'q': q, 'angle': round(abs(bb['turn']), 1), 'dir': 'up' if bb['turn'] > 0 else 'down', 'R': bb['R_in']})
    return out, {'axis': axis, 'span': round(span, 2), 'developed': round(total, 2), 'fit': round(span - total, 2)}


def bends_notched_box(flat_poly, tol=0.5):
    """四角各有一个矩形缺口的展开图（盘/盒）：缺口内角 → 折弯线；四边上折 90°"""
    P = flat_poly; b = P.bounds; env = box(*b); notch = env.difference(P)
    parts = [g for g in (notch.geoms if hasattr(notch, 'geoms') else [notch]) if g.area > 1]
    if len(parts) != 4: return None
    for g in parts:
        gb = g.bounds; w, h = gb[2] - gb[0], gb[3] - gb[1]
        if min(w, h) < 8 or abs(g.area - w * h) > 0.05 * w * h: return None      # 小圆角/倒角不算缺口
    xs, ys = [], []
    for g in parts:
        gb = g.bounds
        if not ((abs(gb[0] - b[0]) < tol or abs(gb[2] - b[2]) < tol) and (abs(gb[1] - b[1]) < tol or abs(gb[3] - b[3]) < tol)): return None
        xs.append(gb[2] if abs(gb[0] - b[0]) < tol else gb[0]); ys.append(gb[3] if abs(gb[1] - b[1]) < tol else gb[1])
    x0, x1 = min(xs), max(xs); y0, y1 = min(ys), max(ys)
    return [{'p': (x0, y0), 'q': (x0, y1), 'angle': 90, 'dir': 'up'}, {'p': (x1, y0), 'q': (x1, y1), 'angle': 90, 'dir': 'up'},
            {'p': (x0, y0), 'q': (x1, y0), 'angle': 90, 'dir': 'up'}, {'p': (x0, y1), 'q': (x1, y1), 'angle': 90, 'dir': 'up'}]

# ---------------- 折成三维 ----------------
def _rot_axis(u, ang):
    u = u / np.linalg.norm(u); x, y, z = u; c, s = math.cos(ang), math.sin(ang); C = 1 - c
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s], [y * x * C + z * s, c + y * y * C, y * z * C - x * s], [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])

def fold(flat_poly, holes, bends, t):
    """展开图 → 每个面一个 extrude（局部坐标=展开图坐标），带 3D 变换矩阵。返回 [{'poly','holes','M','T'}]"""
    faces = [flat_poly]
    lines = []
    for bd in bends:
        p, q = np.array(bd['p'], float), np.array(bd['q'], float); d = (q - p) / np.linalg.norm(q - p)
        ext = LineString([tuple(p - d * 1e5), tuple(q + d * 1e5)])
        # 盒子的折弯线只切到缺口内角为止：用线段本身(两端各延 0.1)而不是无限长
        seg = LineString([tuple(p - d * 0.1), tuple(q + d * 0.1)])
        lines.append((bd, seg if bd.get('segment') else ext))
    for bd, ln in lines:
        nf = []
        for f in faces:
            try: r = split(f, ln)
            except Exception: r = None
            parts = list(r.geoms) if r is not None else [f]
            nf += [g for g in parts if g.area > 0.5]
        faces = nf
    # 面的邻接：共享折弯线
    base = max(faces, key=lambda f: f.area); bi = faces.index(base)
    tr = {bi: (np.eye(3), np.zeros(3))}; queue = [bi]
    while queue:
        i = queue.pop(0); Mi, Ti = tr[i]
        for j, f in enumerate(faces):
            if j in tr: continue
            for bd, ln in lines:
                inter = faces[i].intersection(f)
                if inter.length < 1: continue
                if not ln.buffer(0.5).contains(inter): continue
                p = np.array([*bd['p'], 0.0]); q = np.array([*bd['q'], 0.0]); u = q - p
                c = f.representative_point(); side = u[0] * (c.y - p[1]) - u[1] * (c.x - p[0])
                ang = math.radians(bd['angle']) * (1 if bd['dir'] == 'up' else -1) * (1 if side < 0 else -1)
                Rl = _rot_axis(u, -ang)
                # 子面先绕折弯线(在父面局部坐标里)转，再套父面的变换
                M = Mi @ Rl; T = Mi @ (p - Rl @ p) + Ti
                tr[j] = (M, T); queue.append(j); break
    out = []
    for j, f in enumerate(faces):
        M, T = tr.get(j, (np.eye(3), np.zeros(3)))
        hs = [h for h in holes if f.buffer(0.01).contains(Point(h['c']) if 'c' in h else Polygon(h['pts']).representative_point())]
        out.append({'poly': f, 'holes': hs, 'M': M, 'T': T})
    return out

def project(faces3d, t, plane):
    """折好的各面 → 某个投影面上的外形（成品图用）。plane: 'xy'(俯) / 'xz'(主) / 'yz'(左)"""
    ix = {'xy': (0, 1), 'xz': (0, 2), 'yz': (1, 2)}[plane]; polys = []
    for f in faces3d:
        M, T = f['M'], f['T']; pts = list(f['poly'].exterior.coords)[:-1]
        P0 = [M @ np.array([x, y, 0.0]) + T for x, y in pts]; P1 = [M @ np.array([x, y, t]) + T for x, y in pts]
        for ring in (P0, P1):
            pg = Polygon([(p[ix[0]], p[ix[1]]) for p in ring])
            if pg.is_valid and pg.area > 1e-3: polys.append(pg)
        for i in range(len(pts)):
            q = [P0[i], P0[(i + 1) % len(pts)], P1[(i + 1) % len(pts)], P1[i]]
            pg = Polygon([(p[ix[0]], p[ix[1]]) for p in q])
            if pg.is_valid and pg.area > 1e-3: polys.append(pg)
    u = unary_union([p.buffer(0.01) for p in polys]).buffer(-0.01)
    if u.is_empty: return None
    if u.geom_type != 'Polygon': u = max(u.geoms, key=lambda g: g.area)
    return u

def find_bends(flat_poly, strips, t, spec=None):
    """综合：人工规格 > 四角缺口盒 > 剖面薄带。→ (bends, 说明)"""
    if spec and spec.get('bends') is not None:
        b = flat_poly.bounds; out = []
        for x in spec['bends']:
            c = x['at']
            if x.get('axis', 'x') == 'x': p, q = (b[0] + c, b[1] - 1), (b[0] + c, b[3] + 1)
            else: p, q = (b[0] - 1, b[1] + c), (b[2] + 1, b[1] + c)
            out.append({'p': p, 'q': q, 'angle': x['angle'], 'dir': x.get('dir', 'up'), 'R': x.get('R')})
        return out, '折弯参数按人工核对规格'
    bx = bends_notched_box(flat_poly)
    if bx: return bx, '四角缺口盒形：缺口内角连线为折弯线，四边上折 90°'
    best = None
    for P in strips:
        sec = section_from_strip(P, t)
        if not sec or len(sec) < 2: continue
        bs, info = bends_single_axis(flat_poly, sec, t)
        if not bs: continue
        if abs(info['fit']) <= max(3.0, 0.015 * info['span']):
            if best is None or abs(info['fit']) < abs(best[1]['fit']): best = (bs, info, sec)
    if best:
        bs, info, sec = best
        return bs, '按剖面读出 %d 道折弯，展开长 %.1f 与下料 %.1f 差 %.1f' % (len(bs), info['developed'], info['span'], info['fit'])
    return [], None
