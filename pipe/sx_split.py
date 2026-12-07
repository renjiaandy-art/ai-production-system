"""AI生产系统 · 超宽板拆分（工程师 2026-12-07：超过 2 m 要拆，以折弯处为接点，从中间向两边拆，每块 ≤2 m）
split_cuts(bend_positions, L)  → 切口位置（都在折弯线上）
split_dxf(dxf_in, cuts, out_fmt) → 每块一个 DXF（CUT 外形/孔/开口，BEND 剩下的折弯线），返回 [(文件, 块宽, 块内折弯序号列表)]
process.json 可写 "split": {"1.1": [切口位置...]} 人工指定（覆盖自动）"""
import ezdxf
from shapely.geometry import box, Polygon, LineString
SPLIT_MAX = 2000.0

def split_cuts(bpos, L, maxw=SPLIT_MAX):
    if L <= maxw or not bpos: return []
    B = [0.0] + sorted(bpos) + [L]
    i = max(j for j in range(len(B) - 1) if B[j] <= L / 2)          # 含中点的段
    lo, hi = i, i + 1
    while lo > 0 and hi < len(B) - 1 and B[hi + 1] - B[lo - 1] <= maxw: lo -= 1; hi += 1   # 中间块对称往外长
    cuts = [B[lo], B[hi]]
    cuts += side_cuts(B[:lo + 1], maxw) + side_cuts(B[hi:], maxw)
    return sorted(set(c for c in cuts if 0 < c < L))

def side_cuts(Bs, maxw):
    """一侧（边界序列）最少块数拆分；块数相同时让“带折弯的块”总宽最小（大平板不折弯，小折边拼一块）"""
    n = len(Bs); INF = (10 ** 9, 0.0)
    best = [INF] * n; prev = [None] * n; best[0] = (0, 0.0)
    for j in range(1, n):
        for i in range(j):
            w = Bs[j] - Bs[i]
            if w > maxw and j - i > 1: continue
            c = (best[i][0] + 1, best[i][1] + (w if j - i > 1 else 0.0))
            if c < best[j]: best[j] = c; prev[j] = i
    out = []; j = n - 1
    while j and prev[j] is not None:
        i = prev[j]
        if 0 < i: out.append(Bs[i])
        j = i
    return out

def split_dxf(F, cuts, kind, out_paths):
    """F = asm3d.read_flat 结果(已平移到原点)；kind 'v' 折弯线竖直(沿 x 切) / 'h'；out_paths 每块输出文件"""
    poly = F['poly']; x0, y0, x1, y1 = poly.bounds; L = (x1 if kind == 'v' else y1)
    edges = [0.0] + list(cuts) + [L]; res = []
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        cl = box(a, y0 - 1, b, y1 + 1) if kind == 'v' else box(x0 - 1, a, x1 + 1, b)
        pc = poly.intersection(cl)
        if pc.geom_type != 'Polygon': pc = max(getattr(pc, 'geoms', [pc]), key=lambda g: g.area)
        d = ezdxf.new('R2010'); ms = d.modelspace(); d.layers.add('CUT', color=7); d.layers.add('BEND', color=1)
        sh = (lambda x, y: (x - a, y)) if kind == 'v' else (lambda x, y: (x, y - a))
        ms.add_lwpolyline([sh(*p) for p in pc.exterior.coords], close=True, dxfattribs={'layer': 'CUT'})
        for it in pc.interiors: ms.add_lwpolyline([sh(*p) for p in it.coords], close=True, dxfattribs={'layer': 'CUT'})
        for cx, cy, r in F['circles']:
            v = cx if kind == 'v' else cy
            if a < v < b: ms.add_circle(sh(cx, cy), r, dxfattribs={'layer': 'CUT'})
        idx = []
        for i, (k, p) in enumerate(sorted(F['bends'], key=lambda q: q[1])):
            if a + 0.5 < p < b - 0.5:
                idx.append(i)
                if kind == 'v': ms.add_line(sh(p, y0), sh(p, y1), dxfattribs={'layer': 'BEND'})
                else: ms.add_line(sh(x0, p), sh(x1, p), dxfattribs={'layer': 'BEND'})
        d.saveas(out_paths[n]); res.append((out_paths[n], b - a, idx))
    return res

def flat_cuts(F, maxw=SPLIT_MAX, clear=20.0):
    """无折弯的超宽平板(两个方向都 >2m)：选一条直拼缝，使每块短边 ≤2m。
    优先：拼缝不穿过孔区(管板孔阵完整，胀管密封不受影响) → 离孔 ≥clear → 拼缝处外形是整宽直边 → 靠近孔区边缘。
    返回 (kind, [cut]) kind 'h'=沿 y 切(水平缝) / 'v'=沿 x 切；不需要拆返回 None"""
    poly = F['poly']; x0, y0, x1, y1 = poly.bounds; W, H = x1 - x0, y1 - y0
    if min(W, H) <= maxw: return None
    cs = F['circles']; best = None
    for kind, lo, hi, span in (('h', y1 - maxw, y0 + maxw, W), ('v', x1 - maxw, x0 + maxw, H)):
        vals = [(cy if kind == 'h' else cx, r) for cx, cy, r in cs]
        fmin = min((v - r for v, r in vals), default=None); fmax = max((v + r for v, r in vals), default=None)
        c = lo
        while c <= hi:
            cl = min((abs(c - v) - r for v, r in vals), default=1e9)
            if cl >= clear:
                inside = fmin is not None and fmin < c < fmax
                ln = poly.intersection(LineString([(x0 - 1, c), (x1 + 1, c)] if kind == 'h' else [(c, y0 - 1), (c, y1 + 1)])).length
                edge = min(abs(c - fmin), abs(c - fmax)) if fmin is not None else 0
                key = (0 if inside else 1, ln >= span - 1, -edge if not inside else 0, -abs(c - (lo + hi) / 2))
                if best is None or key > best[0]: best = (key, kind, round(c, 1))
            c += 1.0
    return (best[1], [best[2]]) if best else None
