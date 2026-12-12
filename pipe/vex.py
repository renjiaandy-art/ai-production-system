"""原图矢量提取：从客户 PDF（CAD 导出的矢量图）里按区域取出一个零件视图的精确几何 → 下料图覆盖文件
用法:
  python3 vex.py <pdf> <页> <x0> <y0> <x1> <y1> [--L 长 --W 宽] [--scale S] [--rot 0|90|180|270] [--mirror] [--src 说明] [--out 覆盖文件.json]
  区域 x0..y1 为页面比例(0~1，左上 0,0)，框住零件视图本身（尺寸线可以带进来，会被过滤）。
规则（茵梦达/西门子图纸）：粗实线=零件轮廓和孔；外形=粗线围成的最大封闭环；孔=外形内的粗线圆/小封闭环；
折弯线=外形内贯穿的细线/点划线。比例：给了 BOM 长宽就在标准比例里自动选，误差>1.5% 报警。
输出坐标 mm，y 向上，原点=外形左下角。"""
import sys, json, math, argparse, collections
import fitz, numpy as np
from shapely.geometry import LineString, Polygon, Point
from shapely.ops import polygonize, unary_union, linemerge
SCALES = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12.5, 15, 20, 25, 30, 40, 50]
K = 25.4 / 72
def bez(p0, p1, p2, p3, n=8):
    return [((1 - t) ** 3 * p0.x + 3 * (1 - t) ** 2 * t * p1.x + 3 * (1 - t) * t * t * p2.x + t ** 3 * p3.x,
             (1 - t) ** 3 * p0.y + 3 * (1 - t) ** 2 * t * p1.y + 3 * (1 - t) * t * t * p2.y + t ** 3 * p3.y) for t in np.linspace(0, 1, n + 1)]
def grab(pg, R):
    """→ segs[(w, dashed, [(x,y)...])], circles[(w, cx, cy, r)]  (单位 pt，页面坐标)"""
    segs, circ = [], []
    for p in pg.get_drawings():
        if p.get('fill') is not None and p.get('color') is None: continue          # 填充(文字轮廓/箭头)跳过
        w = round(p.get('width') or 0, 2); dashed = p.get('dashes') not in (None, '[] 0', '')
        it = p['items']; r = p['rect']
        if it and all(i[0] == 'c' for i in it) and len(it) >= 2 and abs(r.width - r.height) < 0.02 * max(r.width, 1e-6) + 0.05 \
                and abs(it[0][1].x - it[-1][4].x) < 0.05 and abs(it[0][1].y - it[-1][4].y) < 0.05:
            if R.contains(r): circ.append((w, (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, r.width / 2))
            continue
        for i in it:
            if i[0] == 'l': pts = [(i[1].x, i[1].y), (i[2].x, i[2].y)]
            elif i[0] == 'c': pts = bez(i[1], i[2], i[3], i[4])
            elif i[0] == 're': q = i[1]; pts = [(q.x0, q.y0), (q.x1, q.y0), (q.x1, q.y1), (q.x0, q.y1), (q.x0, q.y0)]
            else: continue
            if all(R.contains(fitz.Point(*a)) for a in (pts[0], pts[-1])): segs.append((w, dashed, pts))
    return segs, circ
def snap(pts, g=0.02): return [(round(x / g) * g, round(y / g) * g) for x, y in pts]
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('pdf'); ap.add_argument('page', type=int); ap.add_argument('box', type=float, nargs=4)
    ap.add_argument('--L', type=float); ap.add_argument('--W', type=float); ap.add_argument('--scale', type=float)
    ap.add_argument('--rot', type=int, default=0); ap.add_argument('--mirror', action='store_true'); ap.add_argument('--src', default=''); ap.add_argument('--out')
    ap.add_argument('--width', type=float, help='轮廓线宽(pt)，默认自动取最粗且成环的'); ap.add_argument('--nobend', action='store_true'); ap.add_argument('--png'); ap.add_argument('--snap-d', help='孔径归整 测得:实际,…（重叠符号使测得直径偏大）'); ap.add_argument('--leaders', action='store_true', help='去掉引线末端的小圈'); ap.add_argument('--keep-d', help='只保留这些孔径(逗号)'); ap.add_argument('--add-holes', help='补孔 x:y:d;…'); ap.add_argument('--drop-slots', action='store_true'); ap.add_argument('--min-slot', type=float, default=0, help='开口最小边(mm)，更小的当标注丢掉'); ap.add_argument('--bends-x', help='手工给折弯线 x 位置(mm，逗号分隔)，竖直贯穿'); ap.add_argument('--bends-y', help='手工给折弯线 y 位置'); ap.add_argument('--debug', action='store_true')
    a = ap.parse_args()
    d = fitz.open(a.pdf); pg = d[a.page - 1]; PW, PH = pg.rect.width, pg.rect.height
    R = fitz.Rect(a.box[0] * PW, a.box[1] * PH, a.box[2] * PW, a.box[3] * PH)
    segs, circ = grab(pg, R)
    widths = sorted({w for w, _, _ in segs if w > 0.3}, reverse=True)
    best = None
    for w in ([a.width] if a.width else widths):
        ls = [LineString(snap(p)) for ww, dsh, p in segs if ww == w and not dsh and len(p) > 1 and LineString(p).length > 0]
        if not ls: continue
        polys = sorted(polygonize(unary_union(ls)), key=lambda P: -P.area)
        if polys: best = (w, polys[0], polys); break             # 最粗且能成环的线宽 = 可见轮廓线
    if not best: sys.exit('没找到封闭外形')
    W0, outer, polys = best
    # 外形可能被内部线分成几块 → 合并所有同线宽、互相邻接的块
    shape = unary_union([P for P in polys if P.within(outer.buffer(0.5)) or P.touches(outer) or P.intersects(outer)])
    outer = Polygon(shape.exterior) if shape.geom_type == 'Polygon' else max(shape.geoms, key=lambda P: P.area)
    outer = Polygon(outer.exterior)
    o2 = outer.buffer(-1.5, join_style=2).buffer(1.5, join_style=2)               # 去掉引线箭头连进来的小毛刺(<3pt)
    if o2.geom_type == 'Polygon' and abs(o2.area - outer.area) < 0.01 * outer.area: outer = Polygon(o2.exterior)
    bx = outer.bounds; bw, bh = (bx[2] - bx[0]) * K, (bx[3] - bx[1]) * K
    S = a.scale
    if not S:
        if a.L and a.W:
            ef = lambda s: min(abs(bw * s - a.L) / a.L + abs(bh * s - a.W) / a.W, abs(bw * s - a.W) / a.W + abs(bh * s - a.L) / a.L)
            S = min(SCALES, key=ef)
            if ef(S) > 0.03:                                  # 非常用比例(如 1:1.2、1.5:1 放大图)：长宽比吻合就按 BOM 换算
                s2 = max(a.L, a.W) / max(bw, bh)
                if ef(s2) < 0.01: S = round(s2, 4)
        else: S = 1
    k = K * S; ox, oy = bx[0], bx[3]
    def tr(x, y):
        X, Y = (x - ox) * k, (oy - y) * k
        if a.mirror: X = bw * k - X
        for _ in range((a.rot // 90) % 4): X, Y = -Y, X
        return X, Y
    # 外形内的孔
    holes, slots = [], []
    inner = outer.buffer(-0.2)
    thin2 = [p for ww, dsh, p in segs if ww < W0 * 0.7 and len(p) == 2]
    def leader(cx, cy, r):
        # 引线/指引线：细线一端落在圆内或圆周上、另一端远在圆外；中心线十字则两端都在圆外
        for (x1, y1), (x2, y2) in thin2:
            d1, d2 = math.hypot(x1 - cx, y1 - cy), math.hypot(x2 - cx, y2 - cy)
            if (d1 <= r * 1.15) != (d2 <= r * 1.15) and max(d1, d2) > r * 3: return True
        return False
    def slash(cx, cy, r):                                                  # 形位公差框里的位置度符号“⊕”：圆的正上方和正下方都紧贴一条框线(框格上下边)
        ab = set()
        for ww, dsh, p in segs:
            if len(p) != 2: continue
            (x1, y1), (x2, y2) = p
            if abs(y1 - y2) > 0.05 * r or min(x1, x2) > cx or max(x1, x2) < cx: continue
            d = (y1 + y2) / 2 - cy
            if 1.05 * r < abs(d) < 2.3 * r: ab.add(d > 0)
        if len(ab) == 2: return True
        for ww, dsh, p in segs:                                              # 文字“Ø”：一条直斜线穿过圆心，两端刚出圆(≤2.1r)；PCD 弧线是曲线不算
            if len(p) != 2: continue
            (x1, y1), (x2, y2) = p; L_ = math.hypot(x2 - x1, y2 - y1)
            if not (2.2 * r < L_ < 4.2 * r) or abs(x2 - x1) < 0.2 * L_ or abs(y2 - y1) < 0.2 * L_: continue
            if max(math.hypot(x1 - cx, y1 - cy), math.hypot(x2 - cx, y2 - cy)) > 2.1 * r: continue
            if abs((x2 - x1) * (cy - y1) - (y2 - y1) * (cx - x1)) / L_ < 0.2 * r: return True
        return False
    cen = collections.Counter((round(cx, 1), round(cy, 1)) for _, cx, cy, _ in circ)
    led = []
    for w, cx, cy, r in circ:
        if cen[(round(cx, 1), round(cy, 1))] >= 3: continue                 # 同心多圈 = 标记符号，不是孔
        if not (w >= W0 * 0.7 and inner.contains(Point(cx, cy)) and r * k > 0.5): continue
        if slash(cx, cy, r): continue                                        # 文字里的“Ø”字形(圆里一条斜线穿过圆心)，不是孔
        if a.leaders and leader(cx, cy, r): led.append((w, cx, cy, r)); continue   # 引线末端的圈(只在机壳这类标注密的大图上开)
        holes.append((tr(cx, cy), round(r * k, 3)))
    ds_ = {round(r_ * 2, 1) for _, r_ in holes}
    for w, cx, cy, r in led:                                                 # 引线指着的真孔(“4x Ø10.5”引到组里一个孔上)：孔径和别的孔相同就保留(RJ 12-12：0652 机壳漏孔)
        if round(r * k * 2, 1) in ds_: holes.append((tr(cx, cy), round(r * k, 3)))
    for P in polys[1:]:
        pass
    ls_all = [LineString(snap(p)) for ww, dsh, p in segs if ww >= W0 * 0.7 and not dsh and len(p) > 1]
    for P in polygonize(unary_union(ls_all)) if ls_all else []:
        if P.area < outer.area * 0.97 and P.within(outer.buffer(0.3)) and P.exterior.distance(outer.exterior) > 0.3:
            n = len(P.exterior.coords) - 1; bb = P.bounds
            if P.exterior.length * k / max(n, 1) < 4 or min(bb[2] - bb[0], bb[3] - bb[1]) * k < 6: continue   # 文字笔画：边多且短
            mr = P.minimum_rotated_rectangle; e = list(mr.exterior.coords); sides = sorted(math.dist(e[i], e[i + 1]) for i in range(4))
            if sides[0] * k < 6: continue                                     # 斜细条(引线/箭头) 不是开口
            inside_bits = sum(1 for ww, dsh, p in segs if len(p) > 2 and P.contains(Point(p[len(p) // 2])) and LineString(p).length < (bb[2] - bb[0]) * 0.5)
            if inside_bits >= 3 and sides[0] * k < 120: continue            # 小框里有字 = 理论尺寸框/形位公差框（大开口里有标注文字不算）
            c = P.centroid
            if any(abs(c.x - cx) < 0.3 and abs(c.y - cy) < 0.3 for _, cx, cy, _ in circ): continue
            mr0 = P.envelope                                                    # 开口去毛刺(RJ 12-12：方孔一边把引线箭头当轮廓、孔内 2 个小尖刺)
            if abs(mr0.area - P.area) < 0.02 * mr0.area:                      # 基本是矩形 → 取正矩形，圆角按原图(四角到轮廓的缺口中位数反算 R)
                ex0 = mr0.exterior; cs = list(ex0.coords)[:4]
                gaps = sorted(P.exterior.distance(Point(c_)) for c_ in cs)
                R_ = (gaps[1] + gaps[2]) / 2 / (math.sqrt(2) - 1) if gaps[2] > 0.05 else 0
                P = mr0.buffer(-R_, join_style=2).buffer(R_, resolution=4) if R_ > 0.05 else mr0
            else:
                P2 = P.buffer(-1.2, join_style=2).buffer(1.2, join_style=2)
                if P2.geom_type == 'Polygon' and abs(P2.area - P.area) < 0.03 * P.area: P = Polygon(P2.exterior).simplify(0.02)
            slots.append([tr(x, y) for x, y in P.exterior.coords])
    # 折弯线：外形内、两端靠近外形边界的细线/点划线（合并共线虚线段）
    bends = []
    if not a.nobend:
        thin = [LineString(p) for ww, dsh, p in segs if (ww < W0 * 0.7 or dsh) and len(p) == 2]
        merged = linemerge(unary_union(thin)) if thin else None
        cand = list(merged.geoms) if merged is not None and merged.geom_type == 'MultiLineString' else ([merged] if merged is not None and not merged.is_empty else [])
        # 共线虚线段: 按方向+截距聚类
        groups = collections.defaultdict(list)
        for L_ in cand:
            (x1, y1), (x2, y2) = L_.coords[0], L_.coords[-1]
            if math.hypot(x2 - x1, y2 - y1) < 1: continue
            ang = round(math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180, 0)
            if ang in (0, 180): key = ('h', round(y1, 0))
            elif ang == 90: key = ('v', round(x1, 0))
            else: continue
            groups[key].append(L_)
        span = min(bx[2] - bx[0], bx[3] - bx[1])
        for (o, c), Ls in groups.items():
            u = unary_union(Ls); b = u.bounds
            line = LineString([(b[0], c), (b[2], c)]) if o == 'h' else LineString([(c, b[1]), (c, b[3])])
            inside = line.intersection(outer)
            if inside.length < 0.6 * (bx[2] - bx[0] if o == 'h' else bx[3] - bx[1]): continue
            e1, e2 = Point(line.coords[0]), Point(line.coords[-1])
            # 折弯线止于外形边上；中心线会伸出外形 → 端点到外形边界 ≤1.5pt 且不在外形外面超过 1pt
            if any(outer.exterior.distance(e) > 1.5 or (not outer.buffer(1.0).contains(e)) for e in (e1, e2)): continue
            if any(abs(c - c2) < 0.5 and o == o2 for o2, c2, _ in bends): continue
            bends.append((o, c, [tr(*line.coords[0]), tr(*line.coords[-1])]))
    if a.debug:
        thin = [(ww, dsh, p) for ww, dsh, p in segs if (ww < W0 * 0.7 or dsh) and len(p) == 2 and LineString(p).intersects(outer)]
        for ww, dsh, p in sorted(thin, key=lambda t: -LineString(t[2]).length)[:15]: print('thin', ww, dsh, [tuple(round(v * k, 1) for v in tr(*q)) for q in p], round(LineString(p).length * k, 1))
    ext = [tr(x, y) for x, y in outer.exterior.coords]
    def _sd(r_):                                                          # 孔径归整(矢量测量有 ±0.03 误差：10.52→10.5、27.98→28、21.99→22)
        d_ = r_ * 2
        for q_ in (0.5, 0.1):
            if abs(d_ - round(d_ / q_) * q_) <= 0.031: return round(round(d_ / q_) * q_, 2) / 2
        return r_
    holes = [(c, _sd(r)) for c, r in holes]
    if a.snap_d:
        mp = [tuple(map(float, t.split(':'))) for t in a.snap_d.split(',')]
        holes = [(c, next((d2 / 2 for d1, d2 in mp if abs(r * 2 - d1) < 0.1), r)) for c, r in holes]
    if a.keep_d: kd = [float(v) for v in a.keep_d.split(',')]; holes = [h for h in holes if any(abs(h[1] * 2 - d) < 0.15 for d in kd)]
    if a.add_holes:
        for t_ in a.add_holes.split(';'):
            if t_.strip(): x_, y_, d_ = map(float, t_.split(':')); holes.append(((x_, y_), d_ / 2))
    if a.drop_slots: slots = []
    if a.min_slot: slots = [sl for sl in slots if min(max(p[0] for p in sl) - min(p[0] for p in sl), max(p[1] for p in sl) - min(p[1] for p in sl)) >= a.min_slot]
    if a.bends_x or a.bends_y:
        auto = bends; bends = []
        xs_, ys_ = [p[0] for p in ext], [p[1] for p in ext]
        from shapely.geometry import Polygon as _P
        op = _P(ext)
        for v in (a.bends_x or '').split(','):
            if v.strip(): ln = LineString([(float(v), min(ys_) - 1), (float(v), max(ys_) + 1)]).intersection(op); c0, c1 = ln.bounds[1], ln.bounds[3]; bends.append(('v', float(v), [(float(v), c0), (float(v), c1)]))
        for v in (a.bends_y or '').split(','):
            if v.strip(): ln = LineString([(min(xs_) - 1, float(v)), (max(xs_) + 1, float(v))]).intersection(op); c0, c1 = ln.bounds[0], ln.bounds[2]; bends.append(('h', float(v), [(c0, float(v)), (c1, float(v))]))
        print('自动识别折弯线(参考):', [round(b[2][0][0] if b[0] == 'v' else b[2][0][1], 1) for b in auto])
    segs_out = [[list(map(lambda v: round(v, 3), ext[i])), list(map(lambda v: round(v, 3), ext[i + 1]))] for i in range(len(ext) - 1)]
    for s in slots: segs_out += [[list(map(lambda v: round(v, 3), s[i])), list(map(lambda v: round(v, 3), s[i + 1]))] for i in range(len(s) - 1)]
    xs = [p[0] for p in ext]; ys = [p[1] for p in ext]
    L_, W_ = max(xs) - min(xs), max(ys) - min(ys)
    dia = collections.Counter(round(r * 2, 2) for _, r in holes)
    err = ''
    if a.L and a.W:
        e = min(abs(L_ - a.L) / a.L + abs(W_ - a.W) / a.W, abs(L_ - a.W) / a.W + abs(W_ - a.L) / a.L)
        if e > 0.03: err = '外形 %.1fx%.1f 与 BOM %gx%g 不符(%.1f%%)' % (L_, W_, a.L, a.W, e * 50)
    rep = {'scale': S, 'line_w': W0, 'size': [round(L_, 2), round(W_, 2)], 'holes': dict(dia), 'slots': len(slots), 'bends': len(bends), 'err': err}
    print(json.dumps(rep, ensure_ascii=False))
    if a.png:
        import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(10, 10 * max(W_, 1) / max(L_, 1) + 0.6)); ax.set_aspect('equal'); ax.axis('off')
        ax.plot(xs, ys, 'k-', lw=0.8)
        for sl in slots: ax.plot([p[0] for p in sl], [p[1] for p in sl], 'b-', lw=0.8)
        for (cx, cy), r in holes: ax.add_patch(plt.Circle((cx, cy), r, fill=False, color='g', lw=0.5))
        for b in bends: ax.plot([b[2][0][0], b[2][1][0]], [b[2][0][1], b[2][1][1]], 'r--', lw=1)
        ax.set_title('%gx%g  1:%g  holes %s  slots %d  bends %d' % (round(L_), round(W_), S, dict(dia), len(slots), len(bends)), fontsize=8)
        fig.savefig(a.png, dpi=90, bbox_inches='tight'); plt.close(fig)
    if a.out:
        json.dump({'segs': segs_out, 'circles': [[[round(c[0], 3), round(c[1], 3)], r] for c, r in holes],
                   'bends': [[[round(v, 3) for v in b[2][0]], [round(v, 3) for v in b[2][1]]] for b in bends],
                   'src': '原图矢量 ' + a.src, 'confidence': 'high', 'flag': err, 'vex': rep}, open(a.out, 'w'), ensure_ascii=False)
if __name__ == '__main__': main()
