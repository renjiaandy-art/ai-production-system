"""AI生产系统 · 部件/焊接件生产图（工程师 2026-12-07：件号、明细表带图号、焊接符号、重要尺寸和公差）
用法: python3 asm_draw.py <项目代号> [部件序号，默认 BOM 第一层所有焊接部件]
读 web/d/<代号>/geo.json + inst.json + mesh.bin(系统里的三维) + book.json(BOM)
输出 projects/<代号>/out/prod/<代号>/<部件零件号>.pdf/_图.dxf，并登记到 work/<代号>_prod.json
做法：
- 三维 → 主视/俯视/左视(第一角画法：俯视在主视下方，左视在主视右侧)，深度缓冲消隐，只画看得见的棱线和轮廓线
- 件号：每个零件在露得最多的视图上引出，圆圈编号 = BOM 序号末位
- 明细表：标题栏上方，序号/图号/名称/数量/材料/单重/总重/备注
- 焊缝：视图上两个零件贴合的地方(相邻像素属于不同零件且深度接近) = 焊缝，按 ISO 2553 画角焊缝符号 a 值=0.7×较薄件厚度
  (胀管连接的冷却管、标准件、外购件不算焊缝)
"""
import os, sys, json, math, collections
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
import proddraw as PD
from proddraw import Sheet, fmt, tw, TH

def rotm(r):
    a, b, c = [math.radians(x) for x in r]
    Rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    Ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    Rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return Rx @ Ry @ Rz                                                 # three.js Euler 'XYZ'

def extrude_mesh(s):
    import mapbox_earcut as ec
    def ring(pts):
        a = np.array(pts, float)
        if len(a) > 1 and np.allclose(a[0], a[-1]): a = a[:-1]
        return a
    outer = ring(s['profile'])
    def area(a): return 0.5 * np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1])
    if area(outer) < 0: outer = outer[::-1]
    holes = []
    for h in s.get('holes') or []:
        if h.get('r'):
            n = 20; t = np.linspace(0, 2 * np.pi, n, endpoint=False); a = np.c_[h['c'][0] + h['r'] * np.cos(t), h['c'][1] + h['r'] * np.sin(t)]
        elif h.get('w'): a = np.array([[h['x'], h['y']], [h['x'] + h['w'], h['y']], [h['x'] + h['w'], h['y'] + h['h']], [h['x'], h['y'] + h['h']]])
        elif h.get('pts'): a = ring(h['pts'])
        else: continue
        if area(a) > 0: a = a[::-1]
        holes.append(a)
    rings = [outer] + holes; P2 = np.vstack(rings); ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    try: tri = np.array(ec.triangulate_float64(P2, ends), np.int64).reshape(-1, 3)
    except Exception: tri = np.zeros((0, 3), np.int64)
    d = max(s.get('depth') or 1, 0.3); n = len(P2)
    V = np.vstack([np.c_[P2, np.zeros(n)], np.c_[P2, np.full(n, d)]])
    F = [tri[:, ::-1], tri + n]; E = []
    o = 0
    for r in rings:
        m = len(r); idx = np.arange(o, o + m); nx = np.roll(idx, -1)
        F.append(np.c_[idx, nx, nx + n]); F.append(np.c_[idx, nx + n, idx + n])
        E += [np.c_[idx, nx], np.c_[idx + n, nx + n]]
        # 竖棱：拐角处(转角 > 25°)
        pv = r[np.roll(np.arange(m), 1)]; nv = r[np.roll(np.arange(m), -1)]
        a1 = np.arctan2(r[:, 1] - pv[:, 1], r[:, 0] - pv[:, 0]); a2 = np.arctan2(nv[:, 1] - r[:, 1], nv[:, 0] - r[:, 0])
        tr = np.abs((a2 - a1 + np.pi) % (2 * np.pi) - np.pi); sharp = idx[tr > math.radians(25)]
        E.append(np.c_[sharp, sharp + n]); o += m
    return V, np.vstack(F), np.vstack(E)

def mesh_edges(V, F, crease=25):
    """三角网格的棱线(二面角 > crease 或边界) + 用于轮廓线的(边, 两侧面)"""
    e = np.sort(np.vstack([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1); fi = np.tile(np.arange(len(F)), 3)
    key = e[:, 0].astype(np.int64) * (len(V) + 1) + e[:, 1]; o = np.argsort(key, kind='stable'); key = key[o]; e = e[o]; fi = fi[o]
    first = np.r_[True, key[1:] != key[:-1]]; starts = np.nonzero(first)[0]; cnt = np.diff(np.r_[starts, len(key)])
    E = e[starts]; f1 = fi[starts]; f2 = np.where(cnt >= 2, fi[np.minimum(starts + 1, len(fi) - 1)], -1)
    N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
    cosd = np.where(f2 >= 0, np.einsum('ij,ij->i', N[f1], N[np.maximum(f2, 0)]), -1)
    feat = (f2 < 0) | (cosd < math.cos(math.radians(crease)))
    return E[feat], E[~feat], f1[~feat], f2[~feat], N

def load(code):
    D = '%s/projects/%s/mes/web/d/%s' % (RKM, code, code)
    geo = json.load(open(D + '/geo.json')); inst = json.load(open(D + '/inst.json'))['inst']; mj = json.load(open(D + '/mesh.json'))
    buf = open(D + '/mesh.bin', 'rb').read(); A = np.frombuffer(buf[:mj['posBytes']], np.float32); I = np.frombuffer(buf[mj['posBytes']:], np.uint32)
    parts = []; cache = {}
    for k, p, occ, t, r in inst:
        for j, s in enumerate(geo.get(k, [])):
            ck = (k, j)
            if ck not in cache:
                m = s.get('m')
                if m and m in mj['parts']:
                    o, n, io, ni = mj['parts'][m]; V = A[o:o + n * 3].reshape(-1, 3).astype(float); F = I[io:io + ni * 3].reshape(-1, 3).astype(np.int64)
                    Ef, Es, f1, f2, N = mesh_edges(V, F)
                elif s.get('type') == 'extrude' and s.get('profile'):
                    V, F, Ef = extrude_mesh(s); Es = np.zeros((0, 2), np.int64); f1 = f2 = np.zeros(0, np.int64)
                    N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
                else: cache[ck] = None; continue
                cache[ck] = (V, F, Ef, Es, f1, f2, N, s.get('mat'))
            c = cache[ck]
            if c is None: continue
            V, F, Ef, Es, f1, f2, N, mat = c
            R1 = rotm(s.get('rot') or [0, 0, 0]); T1 = np.array(s.get('pos') or [0, 0, 0], float); R2 = rotm(r); T2 = np.array(t, float)
            W = (V @ R1.T + T1) @ R2.T + T2; NW = N @ (R2 @ R1).T
            parts.append(dict(path=p, V=W, F=F, Ef=Ef, Es=Es, f1=f1, f2=f2, N=NW, mat=mat))
    return parts

VIEWS = {   # (u 轴, v 轴, 看的方向: 深度 = 到观察者距离)  三维 Y 向上
    'front': (np.array([1, 0, 0]), np.array([0, 1, 0]), np.array([0, 0, -1])),
    'top': (np.array([1, 0, 0]), np.array([0, 0, -1]), np.array([0, -1, 0])),
    'left': (np.array([0, 0, 1]), np.array([0, 1, 0]), np.array([1, 0, 0])),
}

def project(parts, view, pix):
    """深度缓冲消隐 → 每个零件看得见的线段、id 图"""
    U, Vv, Dd = VIEWS[view]
    allp = np.vstack([p['V'] for p in parts]); u0, v0 = (allp @ U).min(), (allp @ Vv).min(); u1, v1 = (allp @ U).max(), (allp @ Vv).max()
    nx, ny = int((u1 - u0) / pix) + 3, int((v1 - v0) / pix) + 3
    Z = np.full(nx * ny, np.inf, np.float32); ID = np.full(nx * ny, -1, np.int32)
    for pi, p in enumerate(parts):
        V = p['V']; F = p['F']; uv = np.c_[(V @ U - u0) / pix, (V @ Vv - v0) / pix]; dz = V @ Dd
        T = uv[F]; Tz = dz[F]
        # 以最长边为底、向对顶点扫：采样数 = 底长 × 高(细长三角形不会爆)
        el = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2); k0 = np.argmax(el, axis=1); r_ = np.arange(len(F))
        P0 = T[r_, k0]; P1 = T[r_, (k0 + 1) % 3]; P2 = T[r_, (k0 + 2) % 3]; z0 = Tz[r_, k0]; z1 = Tz[r_, (k0 + 1) % 3]; z2 = Tz[r_, (k0 + 2) % 3]
        base = el[r_, k0]; cr = np.abs((P1[:, 0] - P0[:, 0]) * (P2[:, 1] - P0[:, 1]) - (P1[:, 1] - P0[:, 1]) * (P2[:, 0] - P0[:, 0]))
        hgt = cr / np.maximum(base, 1e-9)
        BK = np.array([1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 4096])
        ns_ = BK[np.searchsorted(BK, np.ceil(base * 1.4))]; nt_ = BK[np.searchsorted(BK, np.ceil(hgt * 1.4))]
        for a_, b_ in set(zip(ns_.tolist(), nt_.tolist())):
            sel = np.nonzero((ns_ == a_) & (nt_ == b_))[0]
            ss, tt = np.meshgrid(np.linspace(0, 1, a_ + 1), np.linspace(0, 1, b_ + 1)); ss = ss.ravel(); tt = tt.ravel()
            step = max(1, 3000000 // len(ss))
            for ch in range(0, len(sel), step):
                s_ = sel[ch:ch + step]
                bu = P0[s_, 0][:, None] + (P1[s_, 0] - P0[s_, 0])[:, None] * ss; bv = P0[s_, 1][:, None] + (P1[s_, 1] - P0[s_, 1])[:, None] * ss
                bz = z0[s_][:, None] + (z1[s_] - z0[s_])[:, None] * ss
                pu = (bu + (P2[s_, 0][:, None] - bu) * tt).ravel(); pv = (bv + (P2[s_, 1][:, None] - bv) * tt).ravel(); pz = (bz + (z2[s_][:, None] - bz) * tt).ravel()
                k = (np.round(pu).astype(np.int64)) * ny + np.round(pv).astype(np.int64)
                o = np.argsort(-pz, kind='stable'); kk = k[o]; zz = pz[o].astype(np.float32)
                cur = Z[kk]; w = zz < cur; Z[kk[w]] = zz[w]; ID[kk[w]] = pi
    Z = Z.reshape(nx, ny); ID = ID.reshape(nx, ny)
    eps = 2.2 * pix
    segs = collections.defaultdict(list)
    for pi, p in enumerate(parts):
        V = p['V']; uv = np.c_[(V @ U - u0) / pix, (V @ Vv - v0) / pix]; dz = V @ Dd
        E = p['Ef']
        if len(p['Es']):                                               # 轮廓线：两侧面一正一反
            d1 = p['N'][p['f1']] @ (-Dd); d2 = p['N'][p['f2']] @ (-Dd); sil = (d1 * d2) < 0
            E = np.vstack([E, p['Es'][sil]])
        if not len(E): continue
        A_, B_ = uv[E[:, 0]], uv[E[:, 1]]; za, zb = dz[E[:, 0]], dz[E[:, 1]]
        L = np.linalg.norm(B_ - A_, axis=1); keep = L > 0.05
        A_, B_, za, zb, L = A_[keep], B_[keep], za[keep], zb[keep], L[keep]
        if not len(L): continue
        ns = np.clip(np.ceil(L * 2).astype(np.int64), 1, 4000) + 1            # 每条边的采样点数
        eid = np.repeat(np.arange(len(L)), ns); st = np.cumsum(ns) - ns; t = (np.arange(ns.sum()) - np.repeat(st, ns)) / np.repeat(ns - 1, ns)
        q = A_[eid] + (B_[eid] - A_[eid]) * t[:, None]; z = za[eid] + (zb[eid] - za[eid]) * t
        qi = np.clip(np.round(q).astype(np.int64), 0, [nx - 1, ny - 1]); vis = z <= Z[qi[:, 0], qi[:, 1]] + eps
        # 连续可见的一段 → 一条线段
        brk = np.r_[True, (eid[1:] != eid[:-1]) | (vis[1:] != vis[:-1])]; rs = np.nonzero(brk)[0]; re_ = np.r_[rs[1:], len(vis)] - 1
        ok = vis[rs] & (re_ > rs)
        for i0, i1 in zip(rs[ok], re_[ok]): segs[pi].append((q[i0], q[i1]))
    return dict(segs=segs, Z=Z, ID=ID, u0=u0, v0=v0, pix=pix, w=(u1 - u0), h=(v1 - v0), nx=nx, ny=ny)

def contacts(P, parts, ok):
    """贴合处：相邻像素属于两个不同零件、深度差小 → {(a,b): [像素]}"""
    Z, ID, pix = P['Z'], P['ID'], P['pix']; out = collections.defaultdict(list)
    for dx, dy in ((1, 0), (0, 1)):
        a = ID[:-dx or None, :-dy or None]; b = ID[dx:, dy:]; za = Z[:-dx or None, :-dy or None]; zb = Z[dx:, dy:]
        m = (a >= 0) & (b >= 0) & (a != b) & (np.abs(za - zb) < 3 * pix + 6)
        for i, j in zip(*np.nonzero(m)):
            pa, pb = parts[a[i, j]]['path'], parts[b[i, j]]['path']
            if pa == pb or not (ok(pa) and ok(pb)): continue
            out[tuple(sorted((pa, pb)))].append((i, j))
    return out

def slot(sh, rect, at, w, h, m0=16):
    """视图外圈找空位(件号/焊缝符号太挤时)：返回框左下角"""
    x0, y0, x1, y1 = rect; best = None
    for m in (m0, m0 + 10, m0 + 20, m0 + 30):
        cands = []
        for t in np.linspace(0, 1, 60):
            cands += [(x0 - m - w, y0 + (y1 - y0) * t - h / 2), (x1 + m, y0 + (y1 - y0) * t - h / 2),
                      (x0 + (x1 - x0) * t - w / 2, y1 + m), (x0 + (x1 - x0) * t - w / 2, y0 - m - h)]
        for cx, cy in cands:
            if cx < 28 or cx + w > sh.PW - 7 or cy < 9 or cy + h > sh.PH - 9: continue
            if cx + w > sh.TB[0] - 1 and cy < sh.TB[3] + 1: continue
            if sh.occ.hit(cx, cy, cx + w, cy + h): continue
            d = math.hypot(cx + w / 2 - at[0], cy + h / 2 - at[1])
            if best is None or d < best[0]: best = (d, cx, cy)
        if best: return best[1:]
    return None

def surf_pts(p, step):
    V = p['V']; F = p['F']; T = V[F]
    el = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2); k0 = np.argmax(el, axis=1); r_ = np.arange(len(F))
    P0 = T[r_, k0]; P1 = T[r_, (k0 + 1) % 3]; P2 = T[r_, (k0 + 2) % 3]; base = el[r_, k0]
    hgt = np.linalg.norm(np.cross(P1 - P0, P2 - P0), axis=1) / np.maximum(base, 1e-9)
    out = [V]
    BK = np.array([1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024])
    ns_ = BK[np.minimum(np.searchsorted(BK, np.ceil(base / step)), len(BK) - 1)]; nt_ = BK[np.minimum(np.searchsorted(BK, np.ceil(hgt / step)), len(BK) - 1)]
    for a_, b_ in set(zip(ns_.tolist(), nt_.tolist())):
        if a_ == 1 and b_ == 1: continue
        sel = np.nonzero((ns_ == a_) & (nt_ == b_))[0]; ss, tt = np.meshgrid(np.linspace(0, 1, a_ + 1), np.linspace(0, 1, b_ + 1)); ss = ss.ravel(); tt = tt.ravel()
        B = P0[sel][:, None, :] + (P1[sel] - P0[sel])[:, None, :] * ss[None, :, None]
        out.append((B + (P2[sel][:, None, :] - B) * tt[None, :, None]).reshape(-1, 3))
    return np.vstack(out)

def contacts3d(parts, item_of, ok, vs=6.0):
    """三维贴合 = 焊缝：两个零件表面采样点落在同一/相邻体素 → [(件A, 件B, 体素数, 中位点)]"""
    keys = {}; pts = {}
    for p in parts:
        it = item_of(p['path'])
        if not it or not ok(p['path']): continue
        P = surf_pts(p, vs * 0.8); K = np.round(P / vs).astype(np.int64)
        keys.setdefault(it, []).append(K); pts.setdefault(it, []).append(P)
    enc = lambda K: (K[:, 0] + 100000) * 10 ** 12 + (K[:, 1] + 100000) * 10 ** 6 + (K[:, 2] + 100000)     # 每段 6 位(体素号可能为负)
    U = {}
    for it, ks in keys.items():
        K = np.unique(np.vstack(ks), axis=0); U[it] = (K, np.unique(enc(K)))
    out = []; its = sorted(U)
    nb = np.array([[0, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]])
    for i, a in enumerate(its):
        Ka, ea = U[a]; ext_a = np.unique(enc((Ka[:, None, :] + nb[None]).reshape(-1, 3)))
        for b in its[i + 1:]:
            Kb, eb = U[b]
            if Ka.min(0)[0] > Kb.max(0)[0] + 1 or Kb.min(0)[0] > Ka.max(0)[0] + 1: continue
            com = np.intersect1d(ext_a, eb, assume_unique=True)
            if len(com) >= 3:
                c = np.c_[com // 10 ** 12 - 100000, (com // 10 ** 6) % 10 ** 6 - 100000, com % 10 ** 6 - 100000] * vs
                mid = c[np.argmin(np.linalg.norm(c - np.median(c, 0), axis=1))]
                out.append((a, b, len(com), mid, c))
    return out

def weld_sym(sh, at, lab, side=1, allround=False, rect=None):
    TB = sh.TB
    """ISO 2553 角焊缝：箭头 → 基准线(实线) + 识别线(虚线) + 三角 + a 值"""
    for R in (14, 19, 25, 32, 40):
        for ang in (50, 130, -50, -130, 70, 110, -70, -110):
            ex = at[0] + R * math.cos(math.radians(ang)); ey = at[1] + R * math.sin(math.radians(ang)); d = 1 if math.cos(math.radians(ang)) > 0 else -1
            Lr = 20; x0, x1 = sorted((ex, ex + d * Lr))
            if sh.occ.hit(x0, ey - 4.5, x1, ey + 5) or not (28 < x0 and x1 < sh.PW - 8 and 10 < ey < sh.PH - 11) or (x1 > TB[0] and ey < TB[3] + 5): continue
            sh.line(at, (ex, ey), 'DIM'); sh.arrow(at, (ex, ey)); sh.line((ex, ey), (ex + d * Lr, ey), 'DIM')
            for k in range(4): xa = ex + d * (2 + k * 4.5); sh.line((xa, ey - 1.6), (xa + d * 2.6, ey - 1.6), 'DIM')       # 识别线(虚线)
            cx = ex + d * Lr * 0.55; sh.pl([(cx - 1.6, ey), (cx - 1.6, ey + 3.2), (cx + 1.6, ey)], True, 'DIM')                # 角焊缝三角(箭头侧)
            sh.text(lab, cx - 2.5, ey + 0.4, h=2.5, align='BOTTOM_RIGHT', layer='DIM', occ=False)
            if allround: sh.circle((ex, ey), 1.4, 'DIM')
            sh.occ.add(x0 - 1, ey - 3, x1 + 1, ey + 4.5); return True
    if rect:
        p = slot(sh, rect, at, 22, 8)
        if p:
            d = 1 if p[0] > at[0] else -1; ex, ey = (p[0], p[1] + 3) if d > 0 else (p[0] + 22, p[1] + 3); Lr = 20
            sh.line(at, (ex, ey), 'DIM'); sh.arrow(at, (ex, ey)); sh.line((ex, ey), (ex + d * Lr, ey), 'DIM')
            for k in range(4): xa = ex + d * (2 + k * 4.5); sh.line((xa, ey - 1.6), (xa + d * 2.6, ey - 1.6), 'DIM')
            cx = ex + d * Lr * 0.55; sh.pl([(cx - 1.6, ey), (cx - 1.6, ey + 3.2), (cx + 1.6, ey)], True, 'DIM')
            sh.text(lab, cx - 2.5, ey + 0.4, h=2.5, align='BOTTOM_RIGHT', layer='DIM', occ=False)
            sh.occ.add(p[0], p[1], p[0] + 22, p[1] + 8); return True
    return False

def node_of(book, path):
    def walk(n):
        if n.get('p') == path: return n
        for k in n.get('kids', []):
            r = walk(k)
            if r: return r
    return walk(book['tree'])

def spec_parts(R, code, spec):
    """没进整机三维的部件(盖板等)：按 sub_asm.json 用下料图 DXF 拉伸摆放 → 和整机零件同样的数据"""
    import glob
    from asm3d import read_flat
    out = []
    for it in spec['items']:
        if it.get('rect'):
            w, h = it['rect']; prof = [[0, 0], [w, 0], [w, h], [0, h]]; holes = []
        else:
            fs = glob.glob('%s/out/prod/%s/%s-*-%s.dxf' % (R, code, code, it['path']))
            if not fs: continue
            F = read_flat(fs[0]); prof = [list(p) for p in F['poly'].exterior.coords]
            holes = [{'c': [x, y], 'r': r} for x, y, r in F['circles']] + [{'pts': [list(p) for p in i.coords]} for i in F['poly'].interiors]
        V, Fc, Ef = extrude_mesh({'profile': prof, 'holes': holes, 'depth': it.get('t', 5)})
        N = np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
        Rm = rotm(it.get('rot') or [0, 0, 0]); W = V @ Rm.T + np.array(it.get('pos') or [0, 0, 0], float)
        out.append(dict(path=it['path'], V=W, F=Fc, Ef=Ef, Es=np.zeros((0, 2), np.int64), f1=np.zeros(0, np.int64), f2=np.zeros(0, np.int64), N=N @ Rm.T, mat=None))
    return out

def main(code, only=None):
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code)
    book = json.load(open(D + '/book.json')); allparts = load(code)
    prodf = '%s/work/%s_prod.json' % (R, code); prod = json.load(open(prodf)) if os.path.exists(prodf) else {}
    PROC = json.load(open(R + '/process.json')) if os.path.exists(R + '/process.json') else {}
    targets = []
    def walk(n):
        if n.get('k') == 'assembly' or (n.get('kids') and n.get('p') and any(k.get('g') for k in n['kids'])): targets.append(n)
        for k in n.get('kids', []): walk(k)
    walk(book['tree'])
    if only: targets = [t for t in targets if t['p'] in only.split(',')]
    SUB = json.load(open(R + '/sub_asm.json')) if os.path.exists(R + '/sub_asm.json') else {}
    for nd in targets:
        pre = nd['p'] + '.'
        parts = [p for p in allparts if p['path'].startswith(pre)]
        if nd['p'] in SUB: parts = spec_parts(R, code, SUB[nd['p']]); PROC = dict(PROC, asm_notes=SUB[nd['p']].get('notes') or [])
        if len(parts) < 2: continue
        draw_asm(code, R, book, nd, parts, prod, PROC)
    json.dump(prod, open(prodf, 'w'), ensure_ascii=False)
    def put(n):                                                         # 生产图纸页签直接显示焊接图(book.json 里登记)
        if n.get('pn') in prod: n['prod'] = prod[n['pn']]
        for k in n.get('kids', []): put(k)
    put(book['tree']); json.dump(book, open(D + '/book.json', 'w'), ensure_ascii=False, separators=(',', ':'))

def draw_asm(code, R, book, nd, parts, prod, PROC):
    kids = {k['p']: k for k in nd.get('kids', [])}
    def item(path): return kids.get('.'.join(path.split('.')[:len(nd['p'].split('.')) + 1]))
    def welded(path):
        k = item(path)
        if not k: return False
        if k.get('k') in ('standard', 'purchased') or k.get('c') in ('std', 'buy'): return False
        if 'TUBE' in (k.get('rt') if isinstance(k.get('rt'), list) else []) or '铝管' in (k.get('n') or ''): return False
        return True
    def thick(path):
        k = item(path) or {}
        if k.get('thickness'): return float(k['thickness'])
        import re
        m = re.findall(r'(\d+(?:\.\d+)?)', (k.get('sp2') or k.get('n') or '').split(' ')[-1])
        return min(float(x) for x in m) if m else 5.0
    allp = np.vstack([p['V'] for p in parts]); lo = allp.min(0); hi = allp.max(0); ext = hi - lo
    if ext[2] * ext[1] > ext[0] * ext[1] * 1.05:                          # 主视图取投影面最大的方向(左视面大就把模型转 90°)
        Rm = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)
        for p in parts: p['V'] = p['V'] @ Rm.T; p['N'] = p['N'] @ Rm.T
        allp = np.vstack([p['V'] for p in parts]); lo = allp.min(0); hi = allp.max(0); ext = hi - lo
    nlist = len([k for k in kids.values() if k.get('c') != 'skip'])
    RH = 5.5; list_h = RH * (nlist + 1) + 2
    notes = ['焊接件未注尺寸公差按 ISO 13920-B，未注形位公差按 ISO 13920-F（客户图纸要求）',
             '未注焊缝为连续角焊缝，焊脚 a=0.7×较薄件厚度；焊缝不得有裂纹、气孔、咬边、未焊透',
             '组对后先点焊定位，复核总体尺寸和对角线(差 ≤3)后再满焊；焊后清渣、去飞溅、矫正变形']
    if PROC.get('late_weld') and nd.get('k') == 'assembly' and nd.get('rw'): notes.append('焊接顺序：' + nd['rw'].split('焊接顺序：')[-1][:120])
    notes += PROC.get('asm_notes') or []
    if any('管板' in (k.get('n') or '') for k in kids.values()): notes.append('两端管板对应管孔同轴，孔位置度 Ø0.6；穿管前用芯棒检查，冷却管胀管连接不焊')
    notes += ['焊缝符号按 ISO 2553：实线侧三角 = 箭头侧角焊缝，a 为焊脚计算厚度；同类焊缝只标一处',
              '内部焊缝 xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx']
    nh = PD.notes_h(notes); notes.pop()
    # 区域：左侧大区放视图，右侧标题栏上方放明细表
    W1, H1, W3 = ext[0], ext[1], ext[2]                                  # 主视 X×Y，俯视 X×Z，左视 Z×Y
    def place(S, PW, PH):
        TBx = (PW - 195, 5, PW - 5, 61); area = (29, max(66, 10 + nh), PW - 7, PH - 13); list_top = TBx[3] + list_h
        forb = [(TBx[0] - 2, 5, PW - 5, list_top + 2), (25, 5, TBx[0], area[1])]
        fx0 = area[0] + 16; fy0 = area[3] - 16 - H1 / S
        rects = {'front': (fx0, fy0, fx0 + W1 / S, fy0 + H1 / S), 'top': (fx0, fy0 - 24 - W3 / S, fx0 + W1 / S, fy0 - 24),
                 'left': (fx0 + W1 / S + 28, fy0, fx0 + W1 / S + 28 + W3 / S, fy0 + H1 / S)}
        if W3 / S < 8: rects.pop('left')                               # 薄件(盖板)：左视没意义，只出主视+俯视
        for k, (a0, b0, a1, b1) in rects.items():
            e = (a0 - 14, b0 - 14, a1 + 4, b1 + 14)
            if e[0] < 27 or e[2] > PW - 6 or e[1] < 7 or e[3] > PH - 10: return None
            if any(not (e[2] < f[0] or e[0] > f[2] or e[3] < f[1] or e[1] > f[3]) for f in forb): return None
        return rects
    for size, (PW_, PH_) in (('A3', (420.0, 297.0)), ('A2', (594.0, 420.0)), ('A1', (841.0, 594.0))):
        S = next((s_ for s_ in PD.SCALES if s_ >= 1 and place(s_, PW_, PH_)), None)
        if S and (S <= 25 or size == 'A1' or nlist <= 8 and S <= 40): break
    if not S: size, PW_, PH_, S = 'A1', 841.0, 594.0, PD.SCALES[-1]
    rects = place(S, PW_, PH_) or place(PD.SCALES[-1], PW_, PH_)
    print('  外形', [round(x) for x in ext], '明细', nlist, '图幅', size, '比例', S)
    pix = S * 0.3
    sh = Sheet(size); TB = sh.TB
    sh.occ.add(25, 5, TB[0], 10 + nh)
    org = {k: (r[0], r[1]) for k, r in rects.items()}
    names = {'front': '主视图', 'top': '俯视图', 'left': '左视图'}
    projs = {}
    for v in rects:
        P = project(parts, v, pix); projs[v] = P; ox, oy = org[v]
        for pi, sg in P['segs'].items():
            for a, b in sg:
                sh.line((ox + a[0] * pix / S, oy + a[1] * pix / S), (ox + b[0] * pix / S, oy + b[1] * pix / S))
        sh.occ.add(ox, oy, ox + P['w'] / S, oy + P['h'] / S)
        sh.text('%s  %s' % (names[v], PD.sc_txt(S)), ox + P['w'] / S / 2, oy + P['h'] / S + (15 if v == 'front' else 5), h=3.5)
    def to_sheet(v, i, j):
        P = projs[v]; ox, oy = org[v]; return (ox + i * P['pix'] / S, oy + j * P['pix'] / S)
    # 总体尺寸
    for v, (wv, hv) in [x for x in (('front', (W1, H1)), ('top', (W1, W3)), ('left', (W3, H1))) if x[0] in rects]:
        ox, oy = org[v]; w = projs[v]['w'] / S; h = projs[v]['h'] / S
        sh.dim((ox, oy), (ox + w, oy), (ox, oy - 9), 0, fmt(round(wv))); sh.dim((ox, oy), (ox, oy + h), (ox - 9, oy), 90, fmt(round(hv)))
        sh.occ.add(ox - 12, oy - 12, ox + w, oy); sh.occ.add(ox - 12, oy, ox, oy + h)
    # 主要零件定位尺寸(主视图上方链式)：大件(管板、端板)的位置
    big = []
    for k in kids.values():
        ps = [p for p in parts if p['path'] == k['p'] or p['path'].startswith(k['p'] + '.')]
        if not ps or not welded(k['p']): continue
        V = np.vstack([p['V'] for p in ps]); e = V.max(0) - V.min(0)
        if e[0] < 0.1 * ext[0] and e[1] > 0.5 * ext[1]: big.append(((V[:, 0].min() + V[:, 0].max()) / 2 - lo[0], k['p']))
    if big:
        xs = sorted(set(round(x, 0) for x, _ in big)); vals = [0.0] + [x for x in xs if 1 < x < ext[0] - 1] + [ext[0]]
        ox, oy = org['front']; hh = projs['front']['h'] / S
        for a, b in zip(vals, vals[1:]):
            sh.dim((ox + a / S, oy + hh), (ox + b / S, oy + hh), (ox + a / S, oy + hh + 8), 0, fmt(round(b - a)))
        sh.occ.add(ox, oy + hh, ox + projs['front']['w'] / S, oy + hh + 12)
    # 件号：每个 BOM 项在露得最多的视图上标一次
    cnt = {}
    for v, P in projs.items():
        ID = P['ID']
        for pi in np.unique(ID[ID >= 0]):
            it = item(parts[pi]['path'])
            if not it: continue
            n = int((ID == pi).sum()); key = it['p']
            if n > cnt.get(key, (0,))[0]: cnt[key] = (n, v, pi)
    for key, (n, v, pi) in sorted(cnt.items(), key=lambda kv: [int(x) for x in kv[0].split('.')]):
        P = projs[v]; ii, jj = np.nonzero(P['ID'] == pi)
        mu, mv = np.median(ii), np.median(jj); k = np.argmin((ii - mu) ** 2 + (jj - mv) ** 2)
        at = to_sheet(v, ii[k], jj[k]); c = [(at[0] - org[v][0]) - P['w'] / S / 2, (at[1] - org[v][1]) - P['h'] / S / 2]
        ang = math.degrees(math.atan2(c[1], c[0]))
        if not sh.balloon(at, key.split('.')[-1], pref=(ang, ang + 25, ang - 25)):
            p = slot(sh, rects[v], at, 8, 8)
            if p:
                cx, cy = p[0] + 4, p[1] + 4; k_ = 4 / max(math.hypot(cx - at[0], cy - at[1]), 1e-6)
                sh.line(at, (cx - (cx - at[0]) * k_, cy - (cy - at[1]) * k_), 'DIM'); sh.m.add_circle(at, 0.6, dxfattribs={'layer': 'DIM'})
                sh.circle((cx, cy), 4, 'DIM'); sh.text(key.split('.')[-1], cx, cy, h=3.5); sh.occ.add(p[0], p[1], p[0] + 8, p[1] + 8)
    # 焊缝：三维贴合处；看得见的在视图上画焊缝符号，看不见的(内部)进焊缝表
    welds = contacts3d(parts, lambda pth: (item(pth) or {}).get('p'), welded)
    nweld = 0; table = []
    for a, b, n, mid, c in sorted(welds, key=lambda w: -w[2]):
        aval = max(3, min(8, math.floor(0.7 * min(thick(a + '.x') if False else thick(a), thick(b)))))
        Lw = n * 6.0 / 2                                                 # 粗估焊缝长(体素带宽约 2)
        placed = False
        for v in [x for x in ('front', 'left', 'top') if x in projs]:
            P = projs[v]; U_, V_, D_ = VIEWS[v]
            for q in [mid] + [c[k] for k in np.linspace(0, len(c) - 1, min(12, len(c))).astype(int)]:
                i = (q @ U_ - P['u0']) / P['pix']; j = (q @ V_ - P['v0']) / P['pix']
                ii, jj = int(round(i)), int(round(j))
                if not (0 <= ii < P['nx'] and 0 <= jj < P['ny']): continue
                if q @ D_ <= P['Z'][ii, jj] + 3 * P['pix']:
                    if weld_sym(sh, to_sheet(v, i, j), 'a%d' % aval, rect=rects[v]): placed = True; nweld += 1
                    break
            if placed: break
        table.append((a, b, aval, Lw, placed))
    print('  焊缝', len(welds), '标出', nweld)
    # 明细表
    x0, x1 = TB[0], TB[2]; cols = [('序号', 10), ('图号', 40), ('名称', 46), ('数量', 11), ('材料', 27), ('单重', 15), ('总重', 15), ('备注', 26)]
    y = TB[3]; sh.line((x0, y + RH), (x1, y + RH), 'THIN')
    xx = x0
    for nm, w in cols: sh.text(nm, xx + w / 2, y + RH / 2, h=2.5, occ=False); sh.line((xx, y), (xx, y + RH * (nlist + 1)), 'THIN'); xx += w
    sh.line((x1, y), (x1, y + RH * (nlist + 1)), 'FRAME')
    rows = [k for k in sorted(kids.values(), key=lambda k: [int(x) for x in k['p'].split('.')]) if k.get('c') != 'skip']
    for i, k in enumerate(rows):
        yy = y + RH * (i + 1); sh.line((x0, yy + RH), (x1, yy + RH), 'THIN')
        no = k.get('no') or ('%s-%s' % (nd.get('no') or '', k['p'].split('.')[-1]) if k.get('k') == 'part' or k.get('c') == 'raw' else (k.get('mc') or ''))
        mat = (k.get('material') or (k.get('sp') or '').split(',')[-1] or '').strip('_ ')
        uw = k.get('uw') or 0; q = k.get('q') or 0
        rmk = '后焊' if k['p'] in ((PROC.get('late_weld') or {}).get('parts_resolved') or []) else ('胀管' if '铝管' in (k.get('n') or '') else ('标准件' if k.get('c') == 'std' else ''))
        vals = [k['p'].split('.')[-1], no, k.get('n') or '', fmt(q), mat, fmt(uw) if uw else '', fmt(round(uw * q, 2)) if uw else '', rmk]
        xx = x0
        for (nm, w), v_ in zip(cols, vals):
            h = 2.5 if tw(v_, 2.5) < w - 1 else max(1.6, 2.5 * (w - 1) / max(tw(v_, 2.5), 1))
            sh.text(v_, xx + w / 2, yy + RH / 2, h=h, occ=False); xx += w
    sh.occ.add(x0, y, x1, y + RH * (nlist + 1))
    sh.line((x0, y + RH * (nlist + 1)), (x1, y + RH * (nlist + 1)), 'FRAME')
    hid = [(a, b, av) for a, b, av, Lw, pl in table if not pl]
    if hid:
        g = collections.defaultdict(list)
        for a, b, av in hid: g[av].append('%s+%s' % (a.split('.')[-1], b.split('.')[-1]))
        notes.append('内部焊缝(视图上看不到)：' + '；'.join('a%d 角焊：件 %s' % (av, '、'.join(v[:14]) + ('等' if len(v) > 14 else '')) for av, v in sorted(g.items())))
    pn = nd.get('pn') or '%s-%s' % (code, nd.get('no'))
    info = dict(name=nd.get('n'), dno=(nd.get('no') or '') + ' 焊接图', size=size, mat='组焊件', qty=nd.get('tq') or 1, kg=round(sum((k.get('uw') or 0) * (k.get('q') or 0) for k in rows), 1), S=S, notes=notes)
    sh.frame(info)
    base = '%s/out/prod/%s/%s_装配' % (R, code, pn); os.makedirs(os.path.dirname(base), exist_ok=True); sh.save(base)
    ent = prod.get(pn) or {'files': [], 'kind': 'assembly', 'notes': [], 'warn': [], 'src': '三维', 'v': 5}
    ent['files'] = [f for f in ent['files'] if not f['f'].endswith('_装配')] + [{'f': pn + '_装配', 'label': '焊接/装配图', 'qty': nd.get('tq') or 1, 'scale': '1:%s' % fmt(S), 'size': size, 'cut': False}]
    ent['kind'] = ent.get('kind') or 'assembly'; prod[pn] = ent
    print(code, nd['p'], nd.get('n'), '比例 1:%s' % fmt(S), '件号', len(cnt), '焊缝符号', nweld)

if __name__ == '__main__': main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
