"""PartDef → 三维实体（v2 查看器的 extrude 形体：profile/holes/depth/pos/rot，单位 mm）。
板件=下料外形拉伸；型材=按截面拆成几块壁板，每块壁板用拆图里对应那一面的外形和孔（端口斜切、开孔都带上）。"""
import math
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

def _holes(v, keep=None):
    out = []
    for h in v['holes']:
        if h['kind'] == 'circle':
            d = h.get('drill') or h['d']
            out.append({'c': h['c'], 'r': round(d / 2, 3)})
        else: out.append({'pts': h['pts']})
    return out

def plate(pd, var):
    v = var['views'][0]; t = pd.get('t') or 1
    return [{'type': 'extrude', 'profile': v['outer'], 'holes': _holes(v), 'depth': t, 'pos': [0, 0, 0], 'mat': 'ss' if '不锈' in (pd.get('mat') or '') else 'gen'}]

def _clip(v, y0, y1, L):
    """面视图外形在 y∈[y0,y1] 这条带里的部分 → 壁板外形(多边形点列)，y 平移到 0 起"""
    P = Polygon(v['outer']).buffer(0)
    band = box(-1, y0, L + 1, y1); g = P.intersection(band)
    if g.is_empty: return None
    if g.geom_type != 'Polygon': g = max(g.geoms, key=lambda q: q.area)
    return [[round(x, 3), round(y - y0, 3)] for x, y in list(g.exterior.coords)[:-1]]

def _hs_in(v, y0, y1, dy=0):
    out = []
    for h in v['holes']:
        if h['kind'] == 'circle':
            if y0 - 0.1 <= h['c'][1] <= y1 + 0.1:
                d = h.get('drill') or h['d']; out.append({'c': [h['c'][0], round(h['c'][1] - y0 + dy, 3)], 'r': round(d / 2, 3)})
        else:
            ys = [p[1] for p in h['pts']]
            if min(ys) >= y0 - 0.1 and max(ys) <= y1 + 0.1: out.append({'pts': [[p[0], round(p[1] - y0 + dy, 3)] for p in h['pts']]})
    return out

def profile(pd, var):
    sec = pd['section']; faces = [v for v in var['views'] if v['role'] == 'face']; L = var['L']; t = sec['t']; mat = 'gen'
    A, B = sec['a'], sec['b']
    def pick(width, used):
        for v in faces:
            if id(v) in used: continue
            if abs(v['fw'] - width) < 1.5 or abs(v['fw'] - (width - t)) < 1.5: used.add(id(v)); return v
        return None
    used = set(); shapes = []
    def wall_from(v, width):
        if v is None: return [[0, 0], [L, 0], [L, width], [0, width]], []
        dy = t if abs(v['fw'] - (width - t)) < 1.5 and abs(v['fw'] - width) >= 1.5 else 0      # 面视图只画了"腿宽-壁厚"
        p = _clip(v, 0, v['fw'], L)
        p = [[x, y + dy] for x, y in p] if p else [[0, 0], [L, 0], [L, width], [0, width]]
        return p, _hs_in(v, 0, v['fw'], dy)
    if sec['type'] == 'tube':
        H, W = A, B
        fv = pick(H, used); tv = pick(W, used); bv = pick(H, used); dv = pick(W, used)
        if fv is None and tv is None and faces: fv = faces[0]
        p, h = wall_from(fv, H); shapes.append({'type': 'extrude', 'profile': p, 'holes': h, 'depth': t, 'pos': [0, t, 0], 'rot': [90, 0, 0], 'mat': mat})
        p2, h2 = wall_from(bv or fv, H); shapes.append({'type': 'extrude', 'profile': p2, 'holes': h2 if bv else [], 'depth': t, 'pos': [0, W, 0], 'rot': [90, 0, 0], 'mat': mat})
        # 上下壁：有自己的面视图就用，否则取正面视图上下边沿的长度范围
        for v, z in ((dv, 0), (tv, H - t)):
            if v is not None: p3, h3 = wall_from(v, W)
            else:
                src = fv or faces[0]; P = Polygon(src['outer']).buffer(0)
                yb = (0, t) if z == 0 else (H - t, H); g = P.intersection(box(-1, yb[0], L + 1, yb[1]))
                x0, x1 = (g.bounds[0], g.bounds[2]) if not g.is_empty else (0, L)
                p3, h3 = [[x0, 0], [x1, 0], [x1, W], [x0, W]], []
            shapes.append({'type': 'extrude', 'profile': p3, 'holes': h3, 'depth': t, 'pos': [0, 0, z], 'mat': mat})
    elif sec['type'] == 'angle':
        fv = pick(A, used); tv = pick(B, used)
        if fv is None and tv is None and faces: fv = faces[0]
        p, h = wall_from(fv, A); shapes.append({'type': 'extrude', 'profile': p, 'holes': h, 'depth': t, 'pos': [0, t, 0], 'rot': [90, 0, 0], 'mat': mat})
        p2, h2 = wall_from(tv, B); shapes.append({'type': 'extrude', 'profile': p2, 'holes': h2, 'depth': t, 'pos': [0, 0, 0], 'mat': mat})
    elif sec['type'] == 'channel':
        tf = sec.get('tf', t); fv = pick(A, used); tv = pick(B, used); bv = pick(B, used)
        if fv is None and faces: fv = faces[0]
        p, h = wall_from(fv, A); shapes.append({'type': 'extrude', 'profile': p, 'holes': h, 'depth': t, 'pos': [0, t, 0], 'rot': [90, 0, 0], 'mat': mat})
        for v, z in ((bv, 0), (tv, A - tf)):
            p3, h3 = wall_from(v, B); shapes.append({'type': 'extrude', 'profile': p3, 'holes': h3, 'depth': tf, 'pos': [0, 0, z], 'mat': mat})
    return shapes

def bent(pd, var):
    import bend as BD, numpy as np
    from place import euler
    v = var['views'][0]; t = pd.get('t') or 1
    if not v.get('bends'): return plate(pd, var)
    faces = BD.fold(Polygon(v['outer']), _holes(v), v['bends'], t)
    out = []
    for f in faces:
        out.append({'type': 'extrude', 'profile': [[round(x, 3), round(y, 3)] for x, y in list(f['poly'].exterior.coords)[:-1]], 'holes': f['holes'], 'depth': t,
                    'pos': [round(float(x), 3) for x in f['T']], 'rot': euler(f['M']), 'mat': 'ss' if '不锈' in (pd.get('mat') or '') else 'gen'})
    return out

def build(pd, vi=0):
    var = pd['variants'][vi]
    if var.get('copy') and not pd.get('revolve'): return []
    if pd.get('revolve'):
        import revolve as RV
        return RV.to_shapes(pd['revolve'], 'ss' if '不锈' in (pd.get('mat') or '') else 'gen')
    if pd['kind'] == 'bent': return bent(pd, var)
    if pd['kind'] == 'plate': return plate(pd, var)
    if pd['kind'] in ('tube', 'angle', 'channel'): return profile(pd, var)
    return []

def weight(shapes, rho=7.85e-6):
    kg = 0
    for s in shapes:
        P = Polygon(s['profile']).buffer(0); a = P.area
        for h in s.get('holes', []):
            a -= math.pi * h['r'] ** 2 if 'r' in h else Polygon(h['pts']).area
        kg += a * s['depth'] * rho
    return kg
