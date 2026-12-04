# vview.py pdf page x0 y0 x1 y1 [scale]  -> segments of thick lines polygonized; circles by radius (mm on part = pt*0.3528*scale)
import sys, fitz, collections, numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union
d = fitz.open(sys.argv[1]); pg = d[int(sys.argv[2]) - 1]; W, H = pg.rect.width, pg.rect.height
x0, y0, x1, y1 = [float(v) for v in sys.argv[3:7]]; R = fitz.Rect(x0 * W, y0 * H, x1 * W, y1 * H); S = float(sys.argv[7]) if len(sys.argv) > 7 else 1
k = 25.4 / 72 * S
circ = collections.Counter(); segs = []; widths = collections.Counter()
for p in pg.get_drawings():
    w = round(p.get('width') or 0, 2)
    items = p['items']; kinds = set(i[0] for i in items)
    if kinds == {'c'} and len(items) == 4:                      # 4 bezier = circle
        r = p['rect']
        if R.contains(r): circ[(w, round(r.width / 2 * k, 2))] += 1
        continue
    for it in items:
        if it[0] == 'l':
            a, b = it[1], it[2]
            if R.contains(a) and R.contains(b): segs.append((w, (a.x, a.y), (b.x, b.y))); widths[w] += 1
        elif it[0] == 'c':
            a, b = it[1], it[4]
            if R.contains(a) and R.contains(b): segs.append((w, (a.x, a.y), (b.x, b.y))); widths[w] += 1
print('circles (width, r_mm):', sorted(circ.items(), key=lambda t: -t[1])[:12])
print('seg widths:', widths.most_common())
for w in sorted(widths):
    ls = [LineString([a, b]) for ww, a, b in segs if ww == w]
    polys = sorted(polygonize(unary_union(ls)), key=lambda p: -p.area)[:4]
    for P in polys:
        bx = P.bounds; print('  w=%s loop bbox %.1f x %.1f mm, verts %d' % (w, (bx[2] - bx[0]) * k, (bx[3] - bx[1]) * k, len(P.exterior.coords)))
