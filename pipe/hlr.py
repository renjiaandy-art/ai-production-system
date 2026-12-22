"""AI生产系统 · 消隐投影(三角网格 → 看得见的棱线/轮廓线)，零件图和装配图共用
project(parts, view, pix): view = 'front'|'top'|'left' 或 (U, V, D) 三个单位向量(右、上、视线方向)
"""
import math, collections
import numpy as np

def make_view(forward, up):
    f = np.array(forward, float); f /= np.linalg.norm(f); r = np.cross(f, up); r /= np.linalg.norm(r); v = np.cross(r, f)
    return (r, v, f)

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

VIEWS = {   # (u 轴, v 轴, 看的方向: 深度 = 到观察者距离)  三维 Y 向上
    'front': (np.array([1, 0, 0]), np.array([0, 1, 0]), np.array([0, 0, -1])),
    'top': (np.array([1, 0, 0]), np.array([0, 0, -1]), np.array([0, -1, 0])),
    'left': (np.array([0, 0, 1]), np.array([0, 1, 0]), np.array([1, 0, 0])),
}

def project(parts, view, pix, zr=None, win=None):
    """深度缓冲消隐 → 每个零件看得见的线段、id 图
    zr=(z0, z1): 只保留深度在这段里的材料(剖切：z0 = 剖切面，前面的切掉)；win=(u0, v0, u1, v1): 只算这个窗口(局部视图)"""
    U, Vv, Dd = VIEWS[view] if isinstance(view, str) else view
    if win: u0, v0, u1, v1 = win
    else:
        allp = np.vstack([p['V'] for p in parts]); u0, v0 = (allp @ U).min(), (allp @ Vv).min(); u1, v1 = (allp @ U).max(), (allp @ Vv).max()
    zc0, zc1 = zr if zr else (-np.inf, np.inf)
    nx, ny = int((u1 - u0) / pix) + 3, int((v1 - v0) / pix) + 3
    Z = np.full(nx * ny, np.inf, np.float32); ID = np.full(nx * ny, -1, np.int32)
    for pi, p in enumerate(parts):
        V = p['V']; F = p['F']; uv = np.c_[(V @ U - u0) / pix, (V @ Vv - v0) / pix]; dz = V @ Dd
        if zr or win:                                                  # 只留跟窗口/深度范围有交的三角形
            T = uv[F]; Tz = dz[F]
            keep = (Tz.max(1) >= zc0) & (Tz.min(1) <= zc1) & (T[:, :, 0].max(1) >= -1) & (T[:, :, 0].min(1) <= nx) & (T[:, :, 1].max(1) >= -1) & (T[:, :, 1].min(1) <= ny)
            T = T[keep]; Tz = Tz[keep]
            for _ in range(10):                                         # 大三角形(比窗口大)细分后再裁，采样才够密
                el = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2).max(1); big = el > 500
                if not big.any() or not len(T): break
                A, B, C = T[big, 0], T[big, 1], T[big, 2]; za, zb, zc = Tz[big, 0], Tz[big, 1], Tz[big, 2]
                ab, bc, ca = (A + B) / 2, (B + C) / 2, (C + A) / 2; zab, zbc, zca = (za + zb) / 2, (zb + zc) / 2, (zc + za) / 2
                T = np.concatenate([T[~big], np.stack([A, ab, ca], 1), np.stack([ab, B, bc], 1), np.stack([ca, bc, C], 1), np.stack([ab, bc, ca], 1)])
                Tz = np.concatenate([Tz[~big], np.stack([za, zab, zca], 1), np.stack([zab, zb, zbc], 1), np.stack([zca, zbc, zc], 1), np.stack([zab, zbc, zca], 1)])
                keep = (Tz.max(1) >= zc0) & (Tz.min(1) <= zc1) & (T[:, :, 0].max(1) >= -1) & (T[:, :, 0].min(1) <= nx) & (T[:, :, 1].max(1) >= -1) & (T[:, :, 1].min(1) <= ny)
                T = T[keep]; Tz = Tz[keep]
            if not len(T): continue
        else: T = uv[F]; Tz = dz[F]
        # 以最长边为底、向对顶点扫：采样数 = 底长 × 高(细长三角形不会爆)
        el = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2); k0 = np.argmax(el, axis=1); r_ = np.arange(len(T))
        P0 = T[r_, k0]; P1 = T[r_, (k0 + 1) % 3]; P2 = T[r_, (k0 + 2) % 3]; z0 = Tz[r_, k0]; z1 = Tz[r_, (k0 + 1) % 3]; z2 = Tz[r_, (k0 + 2) % 3]
        base = el[r_, k0]; cr = np.abs((P1[:, 0] - P0[:, 0]) * (P2[:, 1] - P0[:, 1]) - (P1[:, 1] - P0[:, 1]) * (P2[:, 0] - P0[:, 0]))
        hgt = cr / np.maximum(base, 1e-9)
        BK = np.array([1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 4096])
        ns_ = BK[np.minimum(np.searchsorted(BK, np.ceil(base * 1.4)), len(BK) - 1)]; nt_ = BK[np.minimum(np.searchsorted(BK, np.ceil(hgt * 1.4)), len(BK) - 1)]
        for a_, b_ in set(zip(ns_.tolist(), nt_.tolist())):
            sel = np.nonzero((ns_ == a_) & (nt_ == b_))[0]
            ss, tt = np.meshgrid(np.linspace(0, 1, a_ + 1), np.linspace(0, 1, b_ + 1)); ss = ss.ravel(); tt = tt.ravel()
            step = max(1, 3000000 // len(ss))
            for ch in range(0, len(sel), step):
                s_ = sel[ch:ch + step]
                bu = P0[s_, 0][:, None] + (P1[s_, 0] - P0[s_, 0])[:, None] * ss; bv = P0[s_, 1][:, None] + (P1[s_, 1] - P0[s_, 1])[:, None] * ss
                bz = z0[s_][:, None] + (z1[s_] - z0[s_])[:, None] * ss
                pu = (bu + (P2[s_, 0][:, None] - bu) * tt).ravel(); pv = (bv + (P2[s_, 1][:, None] - bv) * tt).ravel(); pz = (bz + (z2[s_][:, None] - bz) * tt).ravel()
                iu = np.round(pu).astype(np.int64); iv = np.round(pv).astype(np.int64)
                if zr or win:
                    m_ = (pz >= zc0) & (pz <= zc1) & (iu >= 0) & (iu < nx) & (iv >= 0) & (iv < ny); iu, iv, pz = iu[m_], iv[m_], pz[m_]
                # 先丢掉被已有面挡住的点，只排剩下的。稳定排序，结果和全部排序后再筛选逐位相同。
                k = iu * ny + iv; w = pz.astype(np.float32) < Z[k]
                if not w.any(): continue
                k = k[w]; pz = pz[w]; o = np.argsort(-pz, kind='stable'); k = k[o]
                Z[k] = pz[o].astype(np.float32); ID[k] = pi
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
        if zr or win: vis &= (z >= zc0 - eps) & (z <= zc1) & (q[:, 0] >= -0.5) & (q[:, 0] <= nx - 2.5) & (q[:, 1] >= -0.5) & (q[:, 1] <= ny - 2.5)
        # 连续可见的一段 → 一条线段
        brk = np.r_[True, (eid[1:] != eid[:-1]) | (vis[1:] != vis[:-1])]; rs = np.nonzero(brk)[0]; re_ = np.r_[rs[1:], len(vis)] - 1
        ok = vis[rs] & (re_ > rs)
        for i0, i1 in zip(rs[ok], re_[ok]): segs[pi].append((q[i0], q[i1]))
    return dict(segs=segs, Z=Z, ID=ID, u0=u0, v0=v0, pix=pix, w=(u1 - u0), h=(v1 - v0), nx=nx, ny=ny)

