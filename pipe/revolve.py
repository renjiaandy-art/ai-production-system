"""车削件/棒料：从侧视图(或剖视图)按轴线回转成三维。
外形 = 视图外轮廓在轴线上方的一半；剖视图里打了剖面线的区域 = 实体，空白 = 内孔。
输出：沿轴线一段段的环形 extrude（外 R + 内孔 r），锥面/倒角切成细段近似。"""
import math
from shapely.geometry import Polygon, LineString, box, MultiPolygon
from shapely.ops import unary_union

def axis_y(view_poly, centers=()):
    b = view_poly.bounds
    for c in centers:                       # 水平中心线
        (x0, y0), (x1, y1) = c[0], c[-1]
        if abs(y1 - y0) < 0.05 and abs(x1 - x0) > 0.5 * (b[2] - b[0]): return y0
    return (b[1] + b[3]) / 2

def rings(material, y_axis, x0, x1, slices=None):
    """material=实体区域(含上下两半)；按 x 切片，每片求上半部分的径向区间 → [(xa, xb, r_out, r_in)]"""
    up = material.intersection(box(x0 - 1, y_axis, x1 + 1, y_axis + 1e5))
    xs = set([x0, x1])
    for g in (up.geoms if hasattr(up, 'geoms') else [up]):
        if g.is_empty or g.geom_type != 'Polygon': continue
        xs.update(round(p[0], 3) for p in g.exterior.coords)
        for i in g.interiors: xs.update(round(p[0], 3) for p in i.coords)
    xs = sorted(x for x in xs if x0 - 0.01 <= x <= x1 + 0.01)
    out = []
    for a, b in zip(xs, xs[1:]):
        if b - a < 0.05: continue
        n = 1
        # 斜边(锥面/倒角)：切细
        mid = (a + b) / 2
        def radial(x):
            ln = LineString([(x, y_axis), (x, y_axis + 1e5)]); s = up.intersection(ln)
            segs = [s] if s.geom_type == 'LineString' else list(getattr(s, 'geoms', []))
            iv = sorted((min(g.coords[0][1], g.coords[-1][1]) - y_axis, max(g.coords[0][1], g.coords[-1][1]) - y_axis) for g in segs if g.length > 1e-6)
            return iv
        ra, rb = radial(a + 1e-3), radial(b - 1e-3)
        if ra and rb and abs(ra[-1][1] - rb[-1][1]) > 0.2: n = max(2, min(12, int(abs(ra[-1][1] - rb[-1][1]) / 0.5)))
        for k in range(n):
            xa, xb = a + (b - a) * k / n, a + (b - a) * (k + 1) / n
            iv = radial((xa + xb) / 2)
            if not iv: continue
            r_out = iv[-1][1]; r_in = iv[0][0] if iv[0][0] > 0.2 else 0.0
            out.append((round(xa - x0, 3), round(xb - x0, 3), round(r_out, 3), round(r_in, 3)))
    # 合并相邻同径段
    m = []
    for s in out:
        if m and abs(m[-1][2] - s[2]) < 0.01 and abs(m[-1][3] - s[3]) < 0.01 and abs(m[-1][1] - s[0]) < 0.01: m[-1] = (m[-1][0], s[1], s[2], s[3])
        else: m.append(s)
    return m

def circle(r, n=64): return [[round(r * math.cos(2 * math.pi * i / n), 3), round(r * math.sin(2 * math.pi * i / n), 3)] for i in range(n)]

def to_shapes(rs, mat='gen'):
    """环段 → extrude 形体，轴线沿 X（rot y=90°：局部 z → 世界 x）"""
    out = []
    for (xa, xb, ro, ri) in rs:
        s = {'type': 'extrude', 'profile': circle(ro), 'depth': round(xb - xa, 3), 'pos': [xa, 0, 0], 'rot': [0, 90, 0], 'mat': mat}
        if ri > 0.2: s['holes'] = [{'c': [0, 0], 'r': ri}]
        out.append(s)
    return out
