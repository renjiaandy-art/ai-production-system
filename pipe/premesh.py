"""多孔板预三角化：浏览器现场三角化 800~1000 个孔的管板/孔板要卡 1~10 秒，导入时在这里先算好。
用法: cadenv/bin/python3 pipe/premesh.py <web/d/代号 目录>...
对 geo.json 里环点数 > LIMIT 的 extrude 形体生成三角网格，追加进 mesh.bin/mesh.json，形体上加 m=<网格键>
(profile/holes 原样保留，下料图/尺寸/DXF 照旧从它们算)。可重复运行：先去掉旧的 pm: 网格再重建。"""
import json, os, sys, math, numpy as np, mapbox_earcut as earcut
LIMIT = 1500; SEG = 20
def ring_area(r): x, y = r[:, 0], r[:, 1]; return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
def clean(pts):
    a = np.asarray(pts, float)[:, :2]
    if len(a) > 1 and np.allclose(a[0], a[-1]): a = a[:-1]
    keep = [0] + [i for i in range(1, len(a)) if not np.allclose(a[i], a[i - 1])]
    return a[keep]
def hole_ring(h):
    if h.get('r'):
        t = np.linspace(0, 2 * math.pi, SEG, endpoint=False); return np.c_[h['c'][0] + h['r'] * np.cos(t), h['c'][1] + h['r'] * np.sin(t)]
    if h.get('w'): x, y, w, hh = h['x'], h['y'], h['w'], h['h']; return np.array([[x, y], [x + w, y], [x + w, y + hh], [x, y + hh]], float)
    if h.get('pts'): return clean(h['pts'])
    return None
def extrude(shape):
    outer = clean(shape['profile']); holes = [r for r in (hole_ring(h) for h in shape.get('holes') or []) if r is not None and len(r) >= 3]
    if ring_area(outer) < 0: outer = outer[::-1]                 # 外轮廓逆时针、孔顺时针 → 侧面法线朝外
    holes = [r[::-1] if ring_area(r) > 0 else r for r in holes]
    rings = [outer] + holes; flat = np.concatenate(rings); ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    tri = earcut.triangulate_float64(flat, ends).reshape(-1, 3)
    d = max(float(shape.get('depth') or 1), 0.3); n = len(flat)
    a, b, c = flat[tri[:, 0]], flat[tri[:, 1]], flat[tri[:, 2]]
    ccw = ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])) > 0
    tri[~ccw] = tri[~ccw][:, [0, 2, 1]]                           # 统一逆时针 = 顶面朝 +Z
    P = [np.c_[flat, np.zeros(n)], np.c_[flat, np.full(n, d)]]; I = [tri[:, [0, 2, 1]], tri + n]
    base = 2 * n
    for r in rings:
        q = np.roll(r, -1, axis=0); m = len(r)
        quad = np.stack([np.c_[r, np.zeros(m)], np.c_[q, np.zeros(m)], np.c_[q, np.full(m, d)], np.c_[r, np.full(m, d)]], 1).reshape(-1, 3)
        k = base + np.arange(m)[:, None] * 4
        P.append(quad); I.append(np.concatenate([np.c_[k, k + 1, k + 2], np.c_[k, k + 2, k + 3]])); base += 4 * m
    return np.concatenate(P).astype(np.float32), (np.concatenate(I).astype(np.uint32), base)
def main(D):
    # Run after the assembly exporter so existing CAD instances take priority.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    from ag.core.partrefs import attach
    count = attach(D)
    if count:
        print('标准件库匹配', count, '项')
    geo = json.load(open(D + '/geo.json'))
    pos_l, idx_l, parts = [], [], {}
    if os.path.exists(D + '/mesh.json'):                         # 保留 STEP 网格，去掉上次的 pm: 网格
        mj = json.load(open(D + '/mesh.json')); buf = open(D + '/mesh.bin', 'rb').read(); pb = mj['posBytes']
        posA = np.frombuffer(buf[:pb], np.float32); idxA = np.frombuffer(buf[pb:], np.uint32)
        for k, (po, nv, io, nt) in mj['parts'].items():
            if k.startswith('pm:'): continue
            pos_l.append(posA[po:po + nv * 3]); idx_l.append(idxA[io:io + nt * 3]); parts[k] = None
    po = sum(len(p) for p in pos_l); io = sum(len(i) for i in idx_l)
    # 重新排旧网格偏移
    off_p = off_i = 0; ks = list(parts)
    for k, p, i in zip(ks, pos_l, idx_l): parts[k] = [off_p, len(p) // 3, off_i, len(i) // 3]; off_p += len(p); off_i += len(i)
    made = 0; tris = 0
    for key, shapes in geo.items():
        for j, s in enumerate(shapes):
            s.pop('m', None) if (s.get('m') or '').startswith('pm:') else None
            if s.get('type') != 'extrude' or not s.get('holes'): continue
            npts = len(s['profile']) + sum(SEG if h.get('r') else 4 if h.get('w') else len(h.get('pts') or []) for h in s['holes'])
            if npts <= LIMIT: continue
            P, (Ix, nv) = extrude(s); mk = 'pm:%s:%d' % (key, j)
            parts[mk] = [off_p, len(P), off_i, len(Ix)]; pos_l.append(P.ravel()); idx_l.append(Ix.ravel())
            off_p += P.size; off_i += Ix.size; s['m'] = mk; made += 1; tris += len(Ix)
    if not parts: return print(D, '无需预三角化')
    pos = np.concatenate(pos_l).astype(np.float32); idx = np.concatenate(idx_l).astype(np.uint32)
    open(D + '/mesh.bin', 'wb').write(pos.tobytes() + idx.tobytes())
    json.dump({'v': 1, 'posBytes': pos.nbytes, 'parts': parts}, open(D + '/mesh.json', 'w'))
    json.dump(geo, open(D + '/geo.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    print(os.path.basename(D), '预三角化 %d 个多孔形体，%d 三角形，mesh.bin %.1f MB' % (made, tris, os.path.getsize(D + '/mesh.bin') / 1e6))
if __name__ == '__main__':
    for d in sys.argv[1:]: main(d.rstrip('/'))
