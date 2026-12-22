"""AI生产系统 · 超宽板拆分（工程师 2026-12-07：超过 2 m 要拆，以折弯处为接点，从中间向两边拆，每块 ≤2 m）
split_cuts(bend_positions, L)  → 切口位置（都在折弯线上）
split_dxf(dxf_in, cuts, out_fmt) → 每块一个 DXF（仅外形、孔和开口，折弯记录独立保存），返回 [(文件, 块宽, 块内折弯序号列表)]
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
    from cut_output import save_cut, require
    poly = F['poly']; x0, y0, x1, y1 = poly.bounds; L = (x1 if kind == 'v' else y1)
    require(len(out_paths) == len(cuts)+1 and list(cuts)==sorted(set(cuts)) and all(0<v<L for v in cuts),'分片位置或数量有误')
    for cx,cy,r in F['circles']:
        require(all(abs((cx if kind=='v' else cy)-p)>r for p in cuts),'拼缝穿过或接触实切孔')
    edges = [0.0] + list(cuts) + [L]; res = []
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        cl = box(a, y0 - 1, b, y1 + 1) if kind == 'v' else box(x0 - 1, a, x1 + 1, b)
        pc = poly.intersection(cl)
        require(pc.geom_type == 'Polygon' and not pc.is_empty, '分片产生多个不相连区域，禁止丢弃小块')
        from cut_scale import new_cut_drawing
        d = new_cut_drawing(); ms = d.modelspace(); d.layers.add('CUT', color=7); d.layers.add('BEND', color=1)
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
        save_cut(d, out_paths[n], [b-a, pc.bounds[3]-pc.bounds[1] if kind=='v' else pc.bounds[2]-pc.bounds[0]])
        res.append((out_paths[n], b - a, idx))
    return res

def flat_cuts(F, maxw=SPLIT_MAX, clear=10.0, frm='bottom'):
    """无折弯的超宽平板(两个方向都 >2m)：从原图的下边往上 2m 处一条拼缝(工程师 12-07 第 2 轮：管板/端板统一这样拆)。
    frm = 原图下边在下料 DXF 里是哪条边(bottom/top/left/right)：三维提取的 DXF 可能和原图转了 90°，由 process.json "split_from" 给。
    拼缝碰孔就往原图下边方向挪到两排孔正中。返回 (kind, [位置])；不需要拆返回 None"""
    poly = F['poly']; x0, y0, x1, y1 = poly.bounds; W, H = x1 - x0, y1 - y0
    if min(W, H) <= maxw: return None
    kind = 'h' if frm in ('bottom', 'top') else 'v'; sg = 1 if frm in ('bottom', 'left') else -1
    base = {'bottom': y0, 'top': y1, 'left': x0, 'right': x1}[frm]
    def gap(c): return min((abs(c - (cy if kind == 'h' else cx)) - r for cx, cy, r in F['circles']), default=1e9)
    c0 = base + sg * maxw
    c = max((c0 - sg * k * 0.5 for k in range(0, 201)), key=lambda v: (min(gap(v), clear * 3), -abs(v - c0)))
    return (kind, [round(c, 1)])
