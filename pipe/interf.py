"""AI生产系统 · 三维干涉检查(工程师 12-08：圆杆没做斜口与其他件干涉、吊耳悬空)
用法: python3 interf.py <项目代号> [网格 mm，默认 1]
做法：两件包围盒相交的区域里，沿 Z 打竖直射线，每件求实体所占的 z 区间(射线穿面奇偶)，
两件区间重叠 = 实体互相穿透；按体积、最大穿透深度报告。贴合(焊缝)的面重叠厚度≈0，不算。
同时报告"悬空件"：与任何其它件既不贴合也不穿透的零件。
"""
import os, sys, json, collections
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from asm_draw import load


def zcols(V, F, win, g):
    """窗口内每根竖直射线(列号)上实体的 z 区间 → (col, z0, z1) 数组"""
    x0, y0, x1, y1 = win
    nx = max(int(np.ceil((x1 - x0) / g)), 1); ny = max(int(np.ceil((y1 - y0) / g)), 1)
    T = V[F]; tx0 = T[:, :, 0].min(1); tx1 = T[:, :, 0].max(1); ty0 = T[:, :, 1].min(1); ty1 = T[:, :, 1].max(1)
    sel = np.nonzero((tx1 >= x0) & (tx0 <= x1) & (ty1 >= y0) & (ty0 <= y1))[0]
    cid = []; zz = []
    ox, oy = x0 + g * 0.371, y0 + g * 0.213                       # 射线避开网格整数点(防止正好打在棱上)
    for k in sel:
        a, b, c = T[k]
        i0 = max(int(np.ceil((tx0[k] - ox) / g)), 0); i1 = min(int(np.floor((tx1[k] - ox) / g)), nx - 1)
        j0 = max(int(np.ceil((ty0[k] - oy) / g)), 0); j1 = min(int(np.floor((ty1[k] - oy) / g)), ny - 1)
        if i1 < i0 or j1 < j0: continue
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-12: continue                                # 竖直面：射线不穿
        I, J = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1), indexing='ij'); I = I.ravel(); J = J.ravel()
        px = ox + I * g; py = oy + J * g
        l1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / den
        l2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / den
        l3 = 1 - l1 - l2
        m = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        if not m.any(): continue
        cid.append(I[m] * ny + J[m]); zz.append(l1[m] * a[2] + l2[m] * b[2] + l3[m] * c[2])
    if not cid: return np.zeros(0, np.int64), np.zeros(0), np.zeros(0), ny
    cid = np.concatenate(cid); zz = np.concatenate(zz)
    o = np.lexsort((zz, cid)); cid = cid[o]; zz = zz[o]
    # 每列按 z 排序后两两成对(偶数个交点才算)
    out_c, out_a, out_b = [], [], []
    bnd = np.nonzero(np.diff(cid))[0] + 1; starts = np.r_[0, bnd]; ends = np.r_[bnd, len(cid)]
    cnt = ends - starts; ok = cnt % 2 == 0
    for s, e in zip(starts[ok], ends[ok]):
        out_c.append(np.full((e - s) // 2, cid[s])); out_a.append(zz[s:e:2]); out_b.append(zz[s + 1:e:2])
    if not out_c: return np.zeros(0, np.int64), np.zeros(0), np.zeros(0), ny
    return np.concatenate(out_c), np.concatenate(out_a), np.concatenate(out_b), ny


def overlap(A, B):
    """两组 (col,z0,z1) 的重叠：返回 (col, 重叠厚度)"""
    ca, a0, a1 = A; cb, b0, b1 = B
    if len(ca) == 0 or len(cb) == 0: return np.zeros(0, np.int64), np.zeros(0)
    ob = np.argsort(cb, kind='stable'); cb, b0, b1 = cb[ob], b0[ob], b1[ob]
    lo = np.searchsorted(cb, ca, 'left'); hi = np.searchsorted(cb, ca, 'right'); n = hi - lo
    if n.sum() == 0: return np.zeros(0, np.int64), np.zeros(0)
    ia = np.repeat(np.arange(len(ca)), n); ib = np.concatenate([np.arange(l, h) for l, h in zip(lo[n > 0], hi[n > 0])])
    d = np.minimum(a1[ia], b1[ib]) - np.maximum(a0[ia], b0[ib])
    return ca[ia], d


def check(code, g=1.0, tol=1.0, vmin=30.0):
    parts = load(code)
    bb = [(p['V'].min(0), p['V'].max(0)) for p in parts]
    res = []; touch = collections.defaultdict(set)
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            pa, pb = parts[i]['path'], parts[j]['path']
            if pa == pb: continue
            lo = np.maximum(bb[i][0], bb[j][0]); hi = np.minimum(bb[i][1], bb[j][1])
            if np.any(hi < lo - 1.5): continue
            touch[i].add(j); touch[j].add(i)                       # 包围盒挨着(≤1.5)：至少可能贴合
            if np.any(hi - lo < tol): continue
            got = []
            for perm in ((0, 1, 2), (1, 2, 0)):                      # 两个方向各打一次射线，都查到才算(防网格不封闭的奇偶误报)
                pm = list(perm); l_ = lo[pm]; h_ = hi[pm]
                win = (l_[0] - g, l_[1] - g, h_[0] + g, h_[1] + g)
                A = zcols(parts[i]['V'][:, pm], parts[i]['F'], win, g); B = zcols(parts[j]['V'][:, pm], parts[j]['F'], win, g)
                ny = A[3]
                c, d = overlap(A[:3], B[:3])
                m = d > tol
                if m.sum() < 4: break
                vol = float(d[m].sum() * g * g)
                if vol < vmin: break
                cc = np.unique(c[m]); ix = cc // ny; iy = cc % ny
                got.append((vol, float(np.percentile(d[m], 90)), len(cc), (win[0] + ix.mean() * g, win[1] + iy.mean() * g), perm))
            if len(got) < 2: continue
            vol = min(g_[0] for g_ in got); (_, dep, nc, ctr, _) = got[0]; (_, dep2, _, ctr2, _) = got[1]
            res.append(dict(a=pa, b=pb, vol=round(vol), depth=round(min(dep, dep2), 1), cols=int(nc),
                            at=[round(ctr[0]), round(ctr[1]), round(ctr2[1])], ia=i, ib=j))
    res.sort(key=lambda r: -r['vol'])
    return parts, res, touch


if __name__ == '__main__':
    code = sys.argv[1]; g = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    parts, res, touch = check(code, g)
    print('%s 零件 %d 个，干涉 %d 处' % (code, len(parts), len(res)))
    for r in res:
        print('  %-8s × %-8s  体积 %7d mm³  穿透(90%%) %6.1f  列 %5d  约在 XYZ=%s' % (r['a'], r['b'], r['vol'], r['depth'], r['cols'], r['at']))
    byp = collections.defaultdict(set)
    for i, p in enumerate(parts): byp[p['path']] |= {parts[j]['path'] for j in touch[i]} - {p['path']}
    alone = [k for k, v in byp.items() if not v]
    if alone: print('  包围盒不挨任何件(可能悬空):', sorted(set(alone)))
