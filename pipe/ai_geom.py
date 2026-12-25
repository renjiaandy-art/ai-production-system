"""读图结果 → 精确几何。模型只给顶点、圆弧、倒圆和孔位数据，这里按毫米 1:1 算出线和真圆弧，供下料图和实体共用。
轮廓格式：[{"x":,"y":,"r":倒圆半径}, {"arc_to":[x,y],"r":弧半径,"cw":顺时针?,"large":大于半圆?}, ...] 首尾自动闭合"""
import math

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon

EPS = 1e-9


class GeomError(ValueError):
    pass


def need(ok, why):
    if not ok:
        raise GeomError(why)


def num(v, what='数值'):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise GeomError('%s 不是数字：%r' % (what, v))
    need(math.isfinite(f) and abs(f) < 1e5, '%s 超出范围：%r' % (what, v))
    return f


# ---------- 边：('L',a,b) / ('A',a,b,c,r,cw) ----------
def arc_edge(a, b, r, cw, large=False):
    d = math.dist(a, b)
    need(d > 1e-6, '圆弧两端重合')
    need(d / 2 <= r * 1.002 + 0.02, 'R%g 的圆弧够不到两端（弦长 %.2f）' % (r, d))
    r = max(r, d / 2)
    h = math.sqrt(max(0.0, r * r - d * d / 4))
    ux, uy = (b[0] - a[0]) / d, (b[1] - a[1]) / d
    s = (-1 if cw else 1) * (-1 if large else 1)
    c = ((a[0] + b[0]) / 2 - uy * h * s, (a[1] + b[1]) / 2 + ux * h * s)
    return ('A', a, b, c, r, bool(cw))


def sweep(e):
    _, a, b, c, r, cw = e
    t = (math.atan2(b[1] - c[1], b[0] - c[0]) - math.atan2(a[1] - c[1], a[0] - c[0])) % (2 * math.pi)
    return t - 2 * math.pi if cw else t


def tangent(e, p):
    if e[0] == 'L':
        d = math.dist(e[1], e[2])
        return ((e[2][0] - e[1][0]) / d, (e[2][1] - e[1][1]) / d)
    c, r = e[3], math.dist(e[3], p)
    v = (-(p[1] - c[1]) / r, (p[0] - c[0]) / r)
    return (-v[0], -v[1]) if e[5] else v


def on_edge(e, p, tol=1e-4):
    if e[0] == 'L':
        t = tangent(e, p)
        s = (p[0] - e[1][0]) * t[0] + (p[1] - e[1][1]) * t[1]
        return -tol <= s <= math.dist(e[1], e[2]) + tol
    f = sweep((e[0], e[1], p) + e[3:]) if math.dist(p, e[1]) > tol else 0
    return abs(f) <= abs(sweep(e)) + tol / e[4]


def _offsets(e, r):
    if e[0] == 'L':
        t = tangent(e, e[1])
        return [('L', (e[1][0] - t[1] * s * r, e[1][1] + t[0] * s * r), t) for s in (1, -1)]
    return [('C', e[3], q) for q in {e[4] + r, abs(e[4] - r)} if q > EPS]


def _meet(p, q):
    if p[0] == 'C' and q[0] == 'L':
        p, q = q, p
    if p[0] == 'L' and q[0] == 'L':
        k = p[2][0] * q[2][1] - p[2][1] * q[2][0]
        if abs(k) < 1e-9:
            return []
        w = (q[1][0] - p[1][0], q[1][1] - p[1][1])
        s = (w[0] * q[2][1] - w[1] * q[2][0]) / k
        return [(p[1][0] + s * p[2][0], p[1][1] + s * p[2][1])]
    if p[0] == 'L':
        w = (q[1][0] - p[1][0], q[1][1] - p[1][1])
        s = w[0] * p[2][0] + w[1] * p[2][1]
        f = (p[1][0] + s * p[2][0], p[1][1] + s * p[2][1])
        h = q[2] ** 2 - math.dist(f, q[1]) ** 2
        if h < -1e-9:
            return []
        h = math.sqrt(max(0, h))
        return [(f[0] + s2 * h * p[2][0], f[1] + s2 * h * p[2][1]) for s2 in (1, -1)]
    d = math.dist(p[1], q[1])
    if d < EPS or d > p[2] + q[2] + 1e-9 or d < abs(p[2] - q[2]) - 1e-9:
        return []
    a = (p[2] ** 2 - q[2] ** 2 + d * d) / (2 * d)
    h = math.sqrt(max(0, p[2] ** 2 - a * a))
    u = ((q[1][0] - p[1][0]) / d, (q[1][1] - p[1][1]) / d)
    return [(p[1][0] + a * u[0] - s * h * u[1], p[1][1] + a * u[1] + s * h * u[0]) for s in (1, -1)]


def _foot(e, c):
    if e[0] == 'L':
        t = tangent(e, e[1])
        s = (c[0] - e[1][0]) * t[0] + (c[1] - e[1][1]) * t[1]
        return (e[1][0] + s * t[0], e[1][1] + s * t[1])
    d = math.dist(e[3], c)
    if d < EPS:
        return None
    return (e[3][0] + (c[0] - e[3][0]) * e[4] / d, e[3][1] + (c[1] - e[3][1]) * e[4] / d)


def fillet(e1, e2, r):
    """两条相接的边之间倒圆，返回 (缩短的 e1, 圆弧, 缩短的 e2)。本来就相切时原样返回"""
    v = e1[2]
    t1, t2 = tangent(e1, v), tangent(e2, v)
    if abs(t1[0] * t2[1] - t1[1] * t2[0]) < 1e-3 and t1[0] * t2[0] + t1[1] * t2[1] > 0:
        return e1, None, e2
    best = None
    for o1 in _offsets(e1, r):
        for o2 in _offsets(e2, r):
            for c in _meet(o1, o2):
                a, b = _foot(e1, c), _foot(e2, c)
                if not a or not b or math.dist(a, b) < 1e-6 or not on_edge(e1, a) or not on_edge(e2, b):
                    continue
                if abs(math.dist(a, c) - r) > 1e-5 or abs(math.dist(b, c) - r) > 1e-5:
                    continue
                for cw in (False, True):
                    arc = ('A', a, b, c, r, cw)
                    ta, tb = tangent(arc, a), tangent(arc, b)
                    if (ta[0] * tangent(e1, a)[0] + ta[1] * tangent(e1, a)[1] > 0.9999
                            and tb[0] * tangent(e2, b)[0] + tb[1] * tangent(e2, b)[1] > 0.9999):
                        k = math.dist(c, v)
                        if best is None or k < best[0]:
                            best = (k, a, b, arc)
    need(best, '顶点 (%.2f, %.2f) 放不下 R%g 倒圆' % (v[0], v[1], r))
    _, a, b, arc = best
    return (e1[0], e1[1], a) + e1[3:], arc, (e2[0], b, e2[2]) + e2[3:]


def ring(vertices):
    """顶点表 → 闭合的线/弧边列表（逆时针）"""
    need(isinstance(vertices, list) and len(vertices) >= 2, '轮廓顶点不足')
    pts, arrive = [], []
    for v in vertices:
        need(isinstance(v, dict), '轮廓顶点格式不对')
        if 'arc_to' in v:
            q = v['arc_to']
            q = (q.get('x'), q.get('y')) if isinstance(q, dict) else q
            p = (num(q[0], '圆弧终点'), num(q[1], '圆弧终点'))
            arc = (num(v.get('r'), '圆弧半径'), bool(v.get('cw')), bool(v.get('large')))
            need(arc[0] > 0, '圆弧半径须为正数')
            f = 0.0
        else:
            p, arc, f = (num(v.get('x'), 'x'), num(v.get('y'), 'y')), None, num(v.get('r') or 0, '倒圆')
        if pts and math.dist(pts[-1][:2], p) < 1e-4:
            pts[-1] = pts[-1][:2] + (max(pts[-1][2], f),)
            continue
        pts.append(p + (f,))
        arrive.append(arc)
    if len(pts) > 1 and math.dist(pts[0][:2], pts[-1][:2]) < 1e-4:
        arrive[0] = arrive[0] or arrive[-1]
        pts[0] = pts[0][:2] + (max(pts[0][2], pts[-1][2]),)
        pts.pop()
        arrive.pop()
    n = len(pts)
    need(n >= 2, '轮廓顶点不足')
    edges = []
    for i in range(n):                                  # edges[i]：pts[i] → pts[i+1]
        a, b, arc = pts[i][:2], pts[(i + 1) % n][:2], arrive[(i + 1) % n]
        edges.append(arc_edge(a, b, *arc) if arc else ('L', a, b))
    arcs = {}
    for i in range(n):
        r = pts[i][2]
        if r > 0:
            edges[i - 1], arcs[i], edges[i] = fillet(edges[i - 1], edges[i], r)
    out = []
    for i in range(n):
        if arcs.get(i):
            out.append(arcs[i])
        if math.dist(edges[i][1], edges[i][2]) > 1e-6:
            out.append(edges[i])
    for e in out:
        need(e[0] == 'A' or math.dist(e[1], e[2]) > 1e-6, '存在零长度边')
    p = poly(out)
    need(p.is_valid and p.area > 0.01, '轮廓自相交或面积为零')
    return out if _signed(out) > 0 else reverse(out)


def reverse(edges):
    return [(e[0], e[2], e[1]) + (e[3:5] + (not e[5],) if e[0] == 'A' else ()) for e in reversed(edges)]


def flatten(edges, step=1.0):
    pts = []
    for e in edges:
        pts.append(e[1])
        if e[0] == 'A':
            s = sweep(e)
            k = max(6, int(abs(math.degrees(s)) / step))
            a0 = math.atan2(e[1][1] - e[3][1], e[1][0] - e[3][0])
            at = [s * i / k for i in range(1, k)]
            for q in range(4):
                f = (q * math.pi / 2 - a0) % (2 * math.pi)
                f = f - 2 * math.pi if s < 0 else f
                if 1e-9 < abs(f) < abs(s) - 1e-9:
                    at.append(f)
            pts += [(e[3][0] + e[4] * math.cos(a0 + f), e[3][1] + e[4] * math.sin(a0 + f)) for f in sorted(at, key=abs)]
    return pts


def _signed(edges):
    p = flatten(edges)
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1])) / 2


def poly(edges):
    return Polygon(flatten(edges))


def slot_ring(s):
    x, y, w, ln, an = num(s.get('x')), num(s.get('y')), num(s.get('w'), '长孔宽'), num(s.get('len'), '长孔长'), math.radians(num(s.get('ang') or 0))
    need(0 < w < ln, '长孔尺寸不对 %s×%s' % (s.get('len'), s.get('w')))
    a, r, u = (ln - w) / 2, w / 2, (math.cos(an), math.sin(an))
    q = [(x + u[0] * a * i - u[1] * r * j, y + u[1] * a * i + u[0] * r * j) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return [('L', q[0], q[1]), arc_edge(q[1], q[2], r, False), ('L', q[2], q[3]), arc_edge(q[3], q[0], r, False)]


class Flat:
    """平面件：外轮廓、内轮廓（边列表）、圆孔 (x,y,d)、折弯线 [((x0,y0),(x1,y1))]"""

    def __init__(self, outer, inner=(), holes=(), bends=()):
        self.outer, self.inner, self.holes, self.bends = outer, list(inner), [tuple(h) for h in holes], list(bends)
        base = poly(outer)
        g = base
        for x, y, d in self.holes:
            c = Point(x, y).buffer(d / 2, 48)
            need(base.contains(c), '孔 Ø%g (%.1f, %.1f) 超出外形' % (d, x, y))
            g = g.difference(c)
        for r in self.inner:
            c = poly(r)
            need(c.is_valid and base.buffer(1e-6).contains(c), '内部开口超出外形')
            g = g.difference(c)
        need(g.geom_type == 'Polygon', '开孔把零件切断了')
        self.poly = g
        x0, y0, x1, y1 = base.bounds
        self.size = (x1 - x0, y1 - y0)

    def area(self):
        a = _exact(self.outer) - sum(math.pi * d * d / 4 for _, _, d in self.holes)
        return a - sum(_exact(r) for r in self.inner)

    def moved(self, dx, dy):
        t = lambda p: (p[0] + dx, p[1] + dy)
        mv = lambda es: [(e[0], t(e[1]), t(e[2])) + ((t(e[3]),) + e[4:] if e[0] == 'A' else ()) for e in es]
        return Flat(mv(self.outer), [mv(r) for r in self.inner], [(x + dx, y + dy, d) for x, y, d in self.holes],
                    [(t(a), t(b)) for a, b in self.bends])

    def origin(self):
        x0, y0 = poly(self.outer).bounds[:2]
        return self.moved(-x0, -y0)

    def dxf(self, bends=True):
        from cut_scale import new_cut_drawing
        doc = new_cut_drawing()
        doc.layers.add('CUT', color=7)
        doc.layers.add('BEND', color=1)
        m = doc.modelspace()
        for es in [self.outer] + self.inner:                # 线和真圆弧，出图脚本不认多段线里的弧度
            for e in es:
                if e[0] == 'L':
                    m.add_line(e[1], e[2], dxfattribs={'layer': 'CUT'})
                else:
                    a, b = (e[2], e[1]) if e[5] else (e[1], e[2])
                    deg = lambda p: math.degrees(math.atan2(p[1] - e[3][1], p[0] - e[3][0])) % 360
                    m.add_arc(e[3], e[4], deg(a), deg(b), dxfattribs={'layer': 'CUT'})
        for x, y, d in self.holes:
            m.add_circle((x, y), d / 2, dxfattribs={'layer': 'CUT'})
        for a, b in self.bends if bends else ():
            m.add_line(a, b, dxfattribs={'layer': 'BEND'})
        return doc


def adopt(flat, bend, client):
    """外形改用客户下料 DXF 的精确线条，方向转到和读图结果一致；折弯线按长度比例落到客户外形上"""
    best = None
    c = client.origin()
    for mir in (False, True):
        for q in range(4):
            def tr(p, q=q, mir=mir):
                x, y = (-p[0], p[1]) if mir else p
                for _ in range(q):
                    x, y = -y, x
                return (x, y)
            mv = lambda es: [(e[0], tr(e[1]), tr(e[2])) + ((tr(e[3]), e[4], e[5] != mir) if e[0] == 'A' else ()) for e in es]
            fix = lambda es: es if _signed(es) > 0 else reverse(es)
            f = Flat(fix(mv(c.outer)), [fix(mv(r)) for r in c.inner], [tr((x, y)) + (d,) for x, y, d in c.holes]).origin()
            g = affinity.translate(f.poly, (flat.size[0] - f.size[0]) / 2, (flat.size[1] - f.size[1]) / 2)
            d = g.symmetric_difference(flat.poly).area / flat.poly.area
            if best is None or d < best[0] - 1e-6:
                best = (d, f)
    d, f = best
    if not bend:
        return d, f, None
    s = f.size[0] / flat.size[0]
    zones = [((a + b) / 2 * s - (b - a) / 2, (a + b) / 2 * s + (b - a) / 2) for a, b in bend['zones']]
    f, info = _bent(f, zones, {k: v for k, v in bend.items() if k != 'zones'}, 0, f.size[1], 0)
    return d, f, info


def measured(flat):
    """按下料文件同一套量法得到外形尺寸，并和精确值互相核对"""
    from cut_output import geometry
    w, h = list(geometry(flat.dxf(bends=False).modelspace()))[:2]
    need(abs(w-flat.size[0]) < 0.02 and abs(h-flat.size[1]) < 0.02, '外形尺寸两种量法不一致')
    return [round(w, 6), round(h, 6)]


def _exact(edges):
    s = sum(e[1][0] * e[2][1] - e[2][0] * e[1][1] for e in edges) / 2
    return abs(s + sum(e[4] ** 2 * (sweep(e) - math.sin(sweep(e))) / 2 for e in edges if e[0] == 'A'))


def from_read(j, k=0.44):
    """读图 JSON → (Flat 展开/平板, 折弯信息或 None)。
    折弯件的坐标用“虚拟展开”：X 依次累加各边外形尺寸（量到外侧尖角），Y 沿折弯线；这里换算成真实展开。"""
    outer = ring(j.get('outline'))
    inner = [ring(c if isinstance(c, list) else c.get('outline') or c.get('points')) for c in j.get('cutouts') or []]
    inner += [slot_ring(s) for s in j.get('slots') or []]
    holes = []
    for h in j.get('holes') or []:
        h = [h.get('x'), h.get('y'), h.get('d')] if isinstance(h, dict) else h
        holes.append((num(h[0]), num(h[1]), num(h[2], '孔径')))
        need(holes[-1][2] > 0, '孔径须为正数')
    if j.get('kind') != 'bent':
        return Flat(outer, inner, holes).origin(), None
    t, b = num(j.get('t'), '板厚'), j.get('bend') or {}
    legs = [num(x, '折弯边长') for x in (b.get('legs') or []) if not b.get('flat')]
    angs = [num(x, '折弯角') for x in b.get('turn') or []]
    ri = [num(x, '内圆角') for x in (b.get('ri') if isinstance(b.get('ri'), list) else [b.get('ri')] * len(angs))]
    dirs = [str(x) for x in b.get('dir') or []]
    if b.get('flat'):                                       # 图上直接给了展开图：坐标已是真实展开
        at = [num(x, '折弯线位置') for x in b.get('at') or []]
        need(len(at) == len(angs) == len(ri) == len(dirs) and at, '折弯数据不全')
        need(all(0 < a < 180 for a in angs) and all(d in ('up', 'down') for d in dirs) and at == sorted(at) and t > 0, '折弯角、方向或位置不对')
        f, (x0, y0, x1, y1) = Flat(outer, inner, holes), poly(outer).bounds
        known = (b.get('legs') or [None])
        ends = [(known[0], at[0] - x0, 0), (known[-1] if len(known) == len(at) + 1 else None, x1 - at[-1], -1)]
        fit = []
        for leg, run, i in ends:                            # 边长 = 折弯线到边 + 外角缩进 - 半个弯弧
            if leg:
                rad = math.radians(angs[i])
                fit.append((((run - num(leg) + (ri[i] + t) * math.tan(rad / 2)) * 2 / rad) - ri[i]) / t)
        good = [q for q in fit if 0.28 <= q <= 0.5]
        need(len(good) == len(fit), '展开图和成形边长对不上（反算折弯系数 %s）' % '、'.join('%.2f' % q for q in fit))
        k = round(sum(good) / len(good), 4) if good else k
        zones = [(m - math.radians(a) * (r + k * t) / 2, m + math.radians(a) * (r + k * t) / 2) for m, a, r in zip(at, angs, ri)]
        need(zones[0][0] > x0 and zones[-1][1] < x1 and all(p[1] < q[0] + 1e-6 for p, q in zip(zones, zones[1:])), '折弯线位置超出外形')
        return _bent(f, zones, dict(t=t, ri=ri, deg=angs, dirs=dirs, legs=[], k=k), y0, y1, x0)
    need(len(legs) >= 2 and len(angs) == len(legs) - 1 == len(ri) == len(dirs), '折弯数据不全')
    need(all(0 < a < 180 for a in angs) and all(r >= 0 for r in ri) and all(d in ('up', 'down') for d in dirs), '折弯角、内圆角或方向不对')
    need(all(l > 0 for l in legs) and t > 0, '折弯边长或板厚不对')
    x0, y0, x1, y1 = poly(outer).bounds
    need(abs(x1 - x0 - sum(legs)) < 0.6, '虚拟展开长 %.2f 与各边之和 %.2f 不符' % (x1 - x0, sum(legs)))
    zones, shift, at = [], 0.0, x0
    maps = []                                           # (虚拟起, 虚拟止, 平移量)
    start = x0
    for i, a in enumerate(angs):
        at += legs[i]
        rad = math.radians(a)
        sb, ba = (ri[i] + t) * math.tan(rad / 2), rad * (ri[i] + k * t)
        need(at - sb > start - 1e-6, '第 %d 道折弯两侧直边不够' % (i + 1))
        maps.append((start, at - sb, -shift))
        zones.append((at - sb - shift, at - sb - shift + ba))
        start = at + sb
        shift += 2 * sb - ba
    need(x1 >= start - 1e-6, '最后一边直边不够')
    maps.append((start, x1, -shift))

    rough = []

    def split(es):                                          # 斜边跨过折弯：在圆角区两头断开，各段分别展开
        out = []
        for e in es:
            if e[0] == 'L' and abs(e[1][1] - e[2][1]) > 1e-6 and abs(e[1][0] - e[2][0]) > 1e-6:
                (xa, ya), (xb, yb) = e[1], e[2]
                cut = sorted({q for m0, m1 in zip(maps, maps[1:]) for q in (m0[1], m1[0]) if min(xa, xb) + 1e-6 < q < max(xa, xb) - 1e-6}, reverse=xb < xa)
                ps = [e[1]] + [(q, ya + (yb - ya) * (q - xa) / (xb - xa)) for q in cut] + [e[2]]
                if any(min(xa, xb) <= m0[1] + 1e-6 and max(xa, xb) >= m1[0] - 1e-6 for m0, m1 in zip(maps, maps[1:])):
                    rough.append(xa)
                out += [('L', p, q) for p, q in zip(ps, ps[1:])]
            else:
                out.append(e)
        return out

    def mx(p):
        for a, b_, s in maps:
            if a - 1e-6 <= p[0] <= b_ + 1e-6:
                return (p[0] + s, p[1])
        for m0, m1, (z0, z1) in zip(maps, maps[1:], zones):     # 圆角区内：按弧长比例过渡，只供示意
            v0, a = m0[1], m1[0]
            if v0 < p[0] < a:
                rough.append(p[0])
                return (z0 + (p[0] - v0) / (a - v0) * (z1 - z0), p[1])
        raise GeomError('外形或孔 (%.1f, %.1f) 超出外形' % p)

    def edge(e):
        a, b_ = mx(e[1]), mx(e[2])
        if e[0] == 'L':
            return ('L', a, b_)
        dx = a[0] - e[1][0]
        need(abs((b_[0] - e[2][0]) - dx) < 1e-6, '有圆弧跨过折弯，展开位置定不了')
        return ('A', a, b_, (e[3][0] + dx, e[3][1])) + e[4:]
    holes = [mx((x, y)) + (d,) for x, y, d in holes]
    f = Flat([edge(e) for e in split(outer)], [[edge(e) for e in split(r)] for r in inner], holes)
    info = dict(t=t, ri=ri, deg=angs, dirs=dirs, legs=legs, k=k)
    if rough:
        info['rough'] = '有边在折弯圆角段里转折或斜着穿过，这一小段（弧长 %.0f mm）的过渡边图上没标，按直线过渡示意' % max(b_ - a for a, b_ in zones)
    return _bent(f, zones, info, y0, y1, poly(f.outer).bounds[0])


def _bent(f, zones, info, y0, y1, x0):
    lines = []
    for a, b_ in zones:
        m = (a + b_) / 2
        g = LineString([(m, y0 - 1), (m, y1 + 1)]).intersection(f.poly)
        need(g.geom_type == 'LineString', '折弯线穿过开口')
        lines.append(tuple(sorted(g.coords)))
        band = Polygon([(a, y0 - 1), (b_, y0 - 1), (b_, y1 + 1), (a, y1 + 1)])
        for x, y, d in f.holes:
            need(not band.intersects(Point(x, y).buffer(d / 2)), '孔 Ø%g 压在折弯圆角上' % d)
    f.bends = lines
    return f.origin(), dict(info, zones=[(a - x0, b_ - x0) for a, b_ in zones])


def match(a, b, mirror=(False, True)):
    """两张平面图在旋转（和镜像）下的最佳重合：(不重合面积占比, 是否镜像)"""
    best = (9.0, False)
    pa, pb = a.simplify(1e-4), b.simplify(1e-4)
    cb = pb.envelope.centroid
    for mir in mirror:
        g0 = affinity.scale(pa, -1 if mir else 1, 1, origin=(0, 0))
        for r in (0, 90, 180, 270):
            g = affinity.rotate(g0, r, origin=(0, 0))
            c = g.envelope.centroid
            g = affinity.translate(g, cb.x - c.x, cb.y - c.y)
            try:
                d = g.symmetric_difference(pb).area / pb.area
            except Exception:
                d = g.buffer(0.001).symmetric_difference(pb.buffer(0.001)).area / pb.area
            if d < best[0] - 1e-9:
                best = (d, mir)
    return best


# ---------- 实体（OCC）----------
def same_flat(a, b, mirror=(False, True), tol=0.6):
    """两张展开图是不是同一张。只比面积占比会漏掉大板上的小孔错位和小倒角，所以孔逐个对圆心，外形和开口按边长给容差。返回空串或差别"""
    def turn(g, mir, r, d=None):
        g = affinity.rotate(affinity.scale(g, -1 if mir else 1, 1, origin=(0, 0)), r, origin=(0, 0))
        return affinity.translate(g, *d) if d else g

    def openings(f):                                        # 圆孔单独比，这里只留长孔和异形开口
        rest = list(f.holes)
        out = []
        for i in f.poly.interiors:
            q = Polygon(i)
            c = q.centroid
            h = next((h for h in rest if math.dist((c.x, c.y), h[:2]) < 0.02 and abs(q.area - math.pi * h[2] ** 2 / 4) < 0.02 * q.area), None)
            if h:
                rest.remove(h)
            else:
                out.append(q)
        return out
    A, B = Polygon(a.poly.exterior).buffer(0), Polygon(b.poly.exterior).buffer(0)
    cb, best = B.envelope.centroid, (9e9, '外形对不上')
    lim = min(0.004 * B.area, 0.05 * B.length + 2)
    ia, ib = openings(a), openings(b)
    for mir in mirror:
        for r in (0, 90, 180, 270):
            c = turn(A, mir, r).envelope.centroid
            d = (cb.x - c.x, cb.y - c.y)
            diff = turn(A, mir, r, d).symmetric_difference(B).area
            if diff > lim:
                best = min(best, (1e6 + diff, '外形对不上，不重合 %.0f mm²（%.1f%%）' % (diff, 100 * diff / B.area)))
                continue
            left, bad = list(b.holes), []
            for x, y, dia in a.holes:
                q = turn(Point(x, y), mir, r, d)
                k = min(left, key=lambda h: math.dist((q.x, q.y), h[:2]) + 5 * abs(h[2] - dia), default=None)
                if k and math.dist((q.x, q.y), k[:2]) <= tol and abs(k[2] - dia) <= 0.11:
                    left.remove(k)
                else:
                    bad.append(dia)
            if bad or left:
                n = max(len(bad), len(left))
                best = min(best, (n, '有 %d 个孔的位置或直径对不上（Ø%s）' % (n, '、Ø'.join('%g' % v for v in sorted(set(bad) or {h[2] for h in left})[:4]))))
                continue
            if len(ia) != len(ib):
                best = min(best, (0.6, '内部开口数量不同'))
            elif all(any(turn(q, mir, r, d).symmetric_difference(o).area <= 0.02 * o.area + 1 for o in ib) for q in ia):
                return ''
            else:
                best = min(best, (0.5, '内部开口或长孔对不上'))
    return best[1]


def same_solid(a, b, full=None):
    """型材件、回转件逐实体比。允许掉头和绕轴转，不允许左右手互换。full 是没开孔时的体积，开孔的差别按去掉的量给容差"""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    def box(s):
        q = Bnd_Box()
        BRepBndLib.AddOptimal_s(s, q, False, False)
        return q.Get()
    qa, qb = box(a), box(b)
    if any(abs((qa[i + 3] - qa[i]) - (qb[i + 3] - qb[i])) > 0.3 for i in range(3)):
        return '外形尺寸不同（%s / %s）' % tuple('×'.join('%.1f' % (q[i + 3] - q[i]) for i in range(3)) for q in (qa, qb))
    ca, cb = [[(q[i] + q[i + 3]) / 2 for i in range(3)] for q in (qa, qb)]
    va, vb = volume(a), volume(b)
    cut = max((full or 0) - vb, 0)
    lim = max(20.0, 0.02 * cut if cut > 1 else 5e-4 * vb)
    best = 9e9
    for s in ((1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1)):
        t = gp_Trsf()
        t.SetValues(s[0], 0, 0, cb[0] - s[0] * ca[0], 0, s[1], 0, cb[1] - s[1] * ca[1], 0, 0, s[2], cb[2] - s[2] * ca[2])
        c = volume(BRepAlgoAPI_Common(BRepBuilderAPI_Transform(a, t, True).Shape(), b).Shape())
        best = min(best, va + vb - 2 * c)
        if best <= lim:
            return ''
    return '孔、槽或台阶对不上，不重合 %.0f mm³' % best


def face(edges, holes, inner):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
    P = lambda p: gp_Pnt(p[0], p[1], 0)

    def wire(es):
        w = BRepBuilderAPI_MakeWire()
        for e in es:
            if e[0] == 'L':
                w.Add(BRepBuilderAPI_MakeEdge(P(e[1]), P(e[2])).Edge())
            else:
                s = sweep(e) / 2
                a0 = math.atan2(e[1][1] - e[3][1], e[1][0] - e[3][0]) + s
                mid = (e[3][0] + e[4] * math.cos(a0), e[3][1] + e[4] * math.sin(a0))
                w.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(P(e[1]), P(mid), P(e[2])).Value()).Edge())
        need(w.IsDone(), '轮廓接不成闭合线')
        return w.Wire()
    f = BRepBuilderAPI_MakeFace(wire(edges))
    for r in inner:
        f.Add(wire(reverse(r)))
    for x, y, d in holes:
        c = gp_Circ(gp_Ax2(gp_Pnt(x, y, 0), gp_Dir(0, 0, -1)), d / 2)
        f.Add(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(c).Edge()).Wire())
    return f.Face()


def solid(flat, t, bend=None):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec
    plate = BRepPrimAPI_MakePrism(face(flat.outer, flat.holes, flat.inner), gp_Vec(0, 0, t)).Shape()
    if not bend:
        return plate
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    W, H = flat.size
    out, T, start = None, gp_Trsf(), 0.0

    def add(s, tr):
        nonlocal out
        s = BRepBuilderAPI_Transform(s, tr, True).Shape()
        out = s if out is None else BRepAlgoAPI_Fuse(out, s).Shape()
    for i in range(len(bend['zones']) + 1):
        end = bend['zones'][i][0] if i < len(bend['zones']) else W
        box = BRepPrimAPI_MakeBox(gp_Pnt(start, -1, -1), gp_Pnt(end, H + 1, t + 1)).Shape()
        add(BRepAlgoAPI_Common(plate, box).Shape(), T)
        if i == len(bend['zones']):
            break
        z0, z1 = bend['zones'][i]
        r, rad, up = bend['ri'][i], math.radians(bend['deg'][i]), bend['dirs'][i] == 'up'
        ys = [p[1] for p in flat.bends[i]]
        mp = BRepBuilderAPI_MakePolygon()
        for y, z in ((ys[0], 0), (ys[1], 0), (ys[1], t), (ys[0], t)):
            mp.Add(gp_Pnt(z0, y, z))
        mp.Close()
        ax = gp_Ax1(gp_Pnt(z0, 0, t + r if up else -r), gp_Dir(0, -1 if up else 1, 0))
        add(BRepPrimAPI_MakeRevol(BRepBuilderAPI_MakeFace(mp.Wire()).Face(), ax, rad).Shape(), T)
        rot, mv = gp_Trsf(), gp_Trsf()
        rot.SetRotation(ax, rad)
        mv.SetTranslation(gp_Vec(z0 - z1, 0, 0))
        T = T.Multiplied(rot).Multiplied(mv)
        start = z1
    return out


def turned(profile, bore=()):
    """profile/bore: [[x0,x1,d0,d1]]，沿 X 轴的圆柱或圆锥段"""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def seg(row):
        q = [num(v) for v in row] + ([num(row[2])] if len(row) == 3 else [])
        need(q[1] > q[0] and q[2] >= 0 and q[3] >= 0 and q[2] + q[3] > 0, '回转段尺寸不对 %r' % (row,))
        a = gp_Ax2(gp_Pnt(q[0], 0, 0), gp_Dir(1, 0, 0))
        return (BRepPrimAPI_MakeCylinder(a, q[2] / 2, q[1] - q[0]) if abs(q[2] - q[3]) < 1e-6
                else BRepPrimAPI_MakeCone(a, q[2] / 2, q[3] / 2, q[1] - q[0])).Shape()
    need(profile, '缺回转外形')
    rows = sorted(([num(v) for v in r] for r in profile), key=lambda r: r[0])
    need(all(abs(a[1] - b[0]) < 1e-3 for a, b in zip(rows, rows[1:])), '回转段首尾不接')
    s = seg(rows[0])
    for r in rows[1:]:
        s = BRepAlgoAPI_Fuse(s, seg(r)).Shape()
    for r in bore or ():
        s = BRepAlgoAPI_Cut(s, seg(r)).Shape()
    return s


def volume(s):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s, g)
    return abs(g.Mass())


def dxf_flat(path):
    """客户下料 DXF → Flat，保留真圆弧。有样条或接不上的线就报错"""
    import ezdxf
    doc = ezdxf.readfile(path)
    need(doc.units in (0, 4), '客户 DXF 单位不是毫米')
    free, holes, rings = [], [], []
    for e in doc.modelspace():
        k = e.dxftype()
        if k == 'CIRCLE':
            holes.append((e.dxf.center.x, e.dxf.center.y, 2 * e.dxf.radius))
        elif k in ('LINE', 'ARC'):
            free.append(e)
        elif k == 'LWPOLYLINE':
            free += list(e.virtual_entities())
        else:
            need(k in ('TEXT', 'MTEXT', 'POINT', 'DIMENSION'), '客户 DXF 里有 %s，不能直接用' % k)
    es = []
    for e in free:
        if e.dxftype() == 'LINE':
            a, b = tuple(e.dxf.start)[:2], tuple(e.dxf.end)[:2]
            if math.dist(a, b) > 1e-6:
                es.append(('L', a, b))
        else:
            es.append(('A', tuple(e.start_point)[:2], tuple(e.end_point)[:2], tuple(e.dxf.center)[:2], e.dxf.radius, False))
    while es:
        chain = [es.pop(0)]
        while math.dist(chain[-1][2], chain[0][1]) > 0.02:
            end = chain[-1][2]
            i = next((i for i, e in enumerate(es) if min(math.dist(e[1], end), math.dist(e[2], end)) <= 0.02), None)
            need(i is not None, '客户 DXF 轮廓没有闭合')
            e = es.pop(i)
            chain.append(e if math.dist(e[1], end) <= 0.02 else reverse([e])[0])
        fixed = []                                          # 端点误差并到同一点；圆弧按新端点重算圆心
        for i, e in enumerate(chain):
            a, b = chain[i - 1][2], e[2]
            fixed.append(('L', a, b) if e[0] == 'L' else arc_edge(a, b, e[4], e[5], abs(sweep(e)) > math.pi))
        rings.append(fixed if _signed(fixed) > 0 else reverse(fixed))
    need(rings, '客户 DXF 没有闭合外形')
    rings.sort(key=lambda r: -poly(r).area)
    return Flat(rings[0], rings[1:], holes).origin()


def features(flat):
    """给出图脚本的精确特征：(ring, arcs, arc_pts, chamf, slopes, virt)，坐标同 origin() 后的展开图。
    倒圆标到两侧直边的交点；大圆弧和两侧不是直边的圆弧另给圆心"""
    W, H = flat.size
    p2 = lambda p: (round(p[0], 2), round(p[1], 2))
    es, n = flat.outer, len(flat.outer)
    ring_, arcs, chamf, slopes, virt, centers = [], [], [], [], [], []
    for i, e in enumerate(es):
        a, b = p2(e[1]), p2(e[2])
        prev, nxt = es[i - 1], es[(i + 1) % n]
        if e[0] == 'L':
            ring_.append(a)
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            if min(dx, dy) >= 0.3:
                ax = lambda q: q[0] == 'L' and min(abs(q[1][0] - q[2][0]), abs(q[1][1] - q[2][1])) < 0.05
                if math.hypot(dx, dy) <= 30 and ax(prev) and ax(nxt):
                    chamf.append((a, b, round(dx, 2) if abs(dx - dy) < 0.05 else (round(dx, 2), round(dy, 2))))
                else:
                    slopes.append((a, b))
            continue
        ps = [p2(p) for p in flatten([e], 4.0)] + [b]
        ring_ += ps[:-1]
        arcs.append((ps, ps[len(ps) // 2], round(e[4], 2)))
        hit = None
        if prev[0] == nxt[0] == 'L' and abs(sweep(e)) < math.radians(150):
            t1, t2 = tangent(prev, prev[1]), tangent(nxt, nxt[1])
            if abs(t1[0] * tangent(e, e[1])[0] + t1[1] * tangent(e, e[1])[1]) > 0.999 and abs(t2[0] * tangent(e, e[2])[0] + t2[1] * tangent(e, e[2])[1]) > 0.999:
                m = _meet(('L', prev[1], t1), ('L', nxt[1], t2))
                hit = m[0] if m and -0.01 <= m[0][0] <= W + 0.01 and -0.01 <= m[0][1] <= H + 0.01 else None
        if hit:
            virt.append(p2(hit))
        else:
            centers.append((round(e[4], 2), p2(e[3])))
    return dict(ring=ring_, arcs=arcs, chamf=chamf, slopes=slopes, virt=virt, centers=centers)


def from_dxf(path):
    """客户给的下料 DXF → Flat。只收毫米、闭合、能识别的轮廓，否则报错由人核对"""
    import ezdxf
    from ezdxf import path as ep
    from shapely.ops import polygonize, unary_union
    doc = ezdxf.readfile(path)
    lines = []
    for e in doc.modelspace():
        if e.dxftype() not in ('LINE', 'ARC', 'CIRCLE', 'LWPOLYLINE', 'POLYLINE', 'SPLINE', 'ELLIPSE'):
            continue
        p = [(round(v.x, 3), round(v.y, 3)) for v in ep.make_path(e).flattening(0.02)]
        if len(p) > 1:
            lines.append(LineString(p))
    ps = sorted(polygonize(unary_union(lines)), key=lambda p: -Polygon(p.exterior).area)
    need(ps, '没有闭合轮廓')
    g = Polygon(ps[0].exterior)
    for p in ps[1:]:
        if g.contains(p.representative_point()):
            g = g.difference(Polygon(p.exterior))
    need(g.geom_type == 'Polygon', '轮廓不是单一零件')
    return g
