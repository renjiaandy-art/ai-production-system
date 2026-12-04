"""把 v3 新零件实体放进"老零件坐标系"，整机装配位置不用重摆。
做法：新实体(标准坐标系) → 在 24 种直角旋转里找包围盒尺寸和老模型吻合、孔位重合最多的那一种 → 平移对齐包围盒最小角。"""
import math, itertools
import numpy as np

def R(rot):
    rx, ry, rz = [math.radians(a) for a in (rot or [0, 0, 0])]
    X = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Y = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Z = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    return X @ Y @ Z

def euler(m):
    y = math.asin(max(-1, min(1, m[0, 2])))
    if abs(m[0, 2]) < 0.9999999: x = math.atan2(-m[1, 2], m[2, 2]); z = math.atan2(-m[0, 1], m[0, 0])
    else: x = math.atan2(m[2, 1], m[1, 1]); z = 0
    return [round(math.degrees(a), 4) for a in (x, y, z)]

def shape_pts(s):
    M = R(s.get('rot')); p = np.array(s.get('pos') or [0, 0, 0], float); d = s.get('depth') or 0
    pts = []
    for q in s['profile']:
        for z in (0, d): pts.append(M @ np.array([q[0], q[1], z]) + p)
    return np.array(pts)

def holes3d(s):
    M = R(s.get('rot')); p = np.array(s.get('pos') or [0, 0, 0], float); d = s.get('depth') or 0; out = []
    for h in s.get('holes') or []:
        if 'c' in h: out.append((M @ np.array([h['c'][0], h['c'][1], d / 2]) + p, h.get('r', 0)))
        elif 'pts' in h:
            c = np.mean(np.array(h['pts']), axis=0); out.append((M @ np.array([c[0], c[1], d / 2]) + p, -1))
    return out

def bbox(shapes):
    P = np.vstack([shape_pts(s) for s in shapes]); return P.min(0), P.max(0)

ROTS = []
for perm in itertools.permutations(range(3)):
    for sg in itertools.product((1, -1), repeat=3):
        M = np.zeros((3, 3))
        for i in range(3): M[i, perm[i]] = sg[i]
        if round(np.linalg.det(M)) == 1: ROTS.append(M)

def align(new, old, tol=3.0):
    """→ (旋转 3×3, 平移, 说明)"""
    nmin, nmax = bbox(new); omin, omax = bbox(old); nd = nmax - nmin; od = omax - omin
    oh = [h for s in old for h in holes3d(s)]; nh = [h for s in new for h in holes3d(s)]
    best = None
    for M in ROTS:
        d = np.abs(M @ nd); err = np.abs(d - od)
        fit = bool(np.all(err <= np.maximum(tol, 0.01 * od)))
        c = M @ np.vstack([nmin, nmax]).T; rmin = c.min(1); T = omin - rmin
        score = 0
        if oh and nh:
            for (p, r) in nh:
                q = M @ p + T
                if any(np.linalg.norm(q - o) < 2.5 and (r < 0 or ro < 0 or abs(r - ro) < 1.5) for (o, ro) in oh): score += 1
        ang = np.trace(M)                          # 越接近单位阵(不转)越优先
        key = (fit, score, -float(err.sum()) if not fit else 0, ang)
        if best is None or key > best[0]: best = (key, M, T, fit, score, err)
    key, M, T, fit, score, err = best
    note = '' if fit else '外形尺寸与原模型不同(差 %s mm)，装配位置需复核' % np.round(err, 1).tolist()
    return M, T, {'fit': fit, 'holes_matched': score, 'old_holes': len(oh), 'new_holes': len(nh), 'note': note}

def apply(shapes, M, T):
    out = []
    for s in shapes:
        Ms = M @ R(s.get('rot')); p = M @ np.array(s.get('pos') or [0, 0, 0], float) + T
        s2 = dict(s); s2['pos'] = [round(float(x), 3) for x in p]; s2['rot'] = euler(Ms); out.append(s2)
    return out
