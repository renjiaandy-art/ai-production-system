"""AI生产系统 · 零件三维实体 → 精确视图几何(出图的几何一律来自三维，不再由二维推算)
- part_solid(code, path)：客户 STEP 里这个件号对应的实体(cust3d/compare.json 的映射)，缓存成 BREP
- bent_frame(s)：钣金折弯件坐标系 X ⟂ 折弯轴、Y ∥ 折弯轴、Z = 主面法向；返回变换后的实体
- main_view(s)：沿 Z 投影 → 外形多边形(含开口)、圆孔(圆柱面，精确圆心/直径)、折弯切线(过渡线)
- profile(s)：沿 Y(折弯轴)消隐投影 → 截面线条(真实 R 弧) + 各段外形尺寸(外表面虚拟尖角之间)、折弯角、内 R"""
import os, sys, json, math
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
import numpy as np
from OCP.gp import gp_Trsf, gp_Ax3, gp_Pnt, gp_Dir, gp_Ax2
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
from OCP.BRepTools import BRepTools
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Shape
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
import proj3d as PJ

_CACHE = {}
def part_solid(code, path):
    """客户 STEP 里件号 path 的实体(第一个安装位置)；没有返回 None"""
    R = '%s/projects/%s' % (RKM, code); key = (code, path)
    if key in _CACHE: return _CACHE[key]
    try: cmp_ = json.load(open(R + '/cust3d/compare.json'))
    except Exception: return None
    it = next((i for i in cmp_['items'] if i['path'] == path), None)
    if not it or not it.get('cust'): return None
    name = it['cust']; cdir = R + '/cust3d/parts'; os.makedirs(cdir, exist_ok=True)
    fn = '%s/%s.brep' % (cdir, path)
    if os.path.exists(fn):
        s = TopoDS_Shape(); BRepTools.Read_s(s, fn, BRep_Builder()); _CACHE[key] = s; return s
    import cust3d
    stp = [f for f in os.listdir(R + '/cust3d') if f.lower().endswith(('.stp', '.step'))]
    if not stp: return None
    if (code, '*') not in _CACHE: _CACHE[(code, '*')] = cust3d.split(cust3d.solids(R + '/cust3d/' + stp[0]))
    s = next((sh for n, sh in _CACHE[(code, '*')] if n == name), None)
    if s is None: return None
    BRepTools.Write_s(s, fn); _CACHE[key] = s; return s

def _cyls(s):
    out = []
    for f in PJ.faces(s):
        sa = BRepAdaptor_Surface(f)
        if sa.GetType() == GeomAbs_Cylinder:
            c = sa.Cylinder(); a = c.Axis(); d = a.Direction(); l = a.Location()
            out.append(dict(r=c.Radius(), d=np.array([d.X(), d.Y(), d.Z()]), p=np.array([l.X(), l.Y(), l.Z()]), sweep=sa.LastUParameter() - sa.FirstUParameter(), f=f))
    return out

def _xf(s, X, Y, Z, o=(0, 0, 0)):
    T = gp_Trsf(); T.SetTransformation(gp_Ax3(gp_Pnt(*o), gp_Dir(*Z), gp_Dir(*X)))   # 世界 → 零件坐标(单参数：点在新坐标系里的坐标)
    return BRepBuilderAPI_Transform(s, T, True).Shape()

def bbox(s):
    b = Bnd_Box(); BRepBndLib.Add_s(s, b, False); return b.Get()

def bent_frame(s):
    """→ (变换后实体, 折弯数)；Z = 最大平面法向；Y = 折弯圆柱轴(无折弯时为主面内最长方向)；X = Y×Z；原点移到包围盒最小角"""
    X0, Y0, Z, _ = PJ.part_frame(s)
    bends = [c for c in _cyls(s) if c['sweep'] < math.pi - 0.01 and abs(c['d'] @ Z) < 0.1]
    if bends:                                                           # Y 严格取折弯轴，Z 取主面法向去掉 Y 分量(主面可能是斜段，不能让轴歪)
        cl = []                                                         # 折弯轴方向聚类，取折弯最多的那个方向(端头小翻边可能歪几度)
        for b in bends:
            d = b['d'] / np.linalg.norm(b['d'])
            for c in cl:
                if abs(c[0] @ d) > 0.9995: c[1] += 1; break
            else: cl.append([d, 1])
        Y = max(cl, key=lambda c: c[1])[0]; Z = Z - (Z @ Y) * Y; Z /= np.linalg.norm(Z)
    else: Y = X0
    X = np.cross(Y, Z); X /= np.linalg.norm(X)
    s2 = _xf(s, X, Y, Z); x0, y0, z0, x1, y1, z1 = bbox(s2)
    T = gp_Trsf(); T.SetTranslation(gp_Pnt(x0, y0, z0), gp_Pnt(0, 0, 0)); s3 = BRepBuilderAPI_Transform(s2, T, True).Shape()
    return s3, len(bends) // 2

def main_view(s):
    """沿 -Z 看(俯视主面)：外形 = 全部三角面投影的并集(折弯边按真实板厚出现)；圆孔 = 轴向 ∥ Z 的整圆柱面"""
    import cust3d
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    P, I = cust3d.tris(s); P = np.array(P).reshape(-1, 3); I = np.array(I).reshape(-1, 3)
    polys = []
    for a, b, c in I:
        q = [tuple(P[a][:2]), tuple(P[b][:2]), tuple(P[c][:2])]
        ar = abs((q[1][0] - q[0][0]) * (q[2][1] - q[0][1]) - (q[1][1] - q[0][1]) * (q[2][0] - q[0][0]))
        if ar > 1e-6: polys.append(Polygon(q))
    try: U = unary_union(polys).buffer(0.01).buffer(-0.01)
    except Exception:                                                   # 精度异常：每个三角形略放大再并(GEOS non-noded)
        from shapely import set_precision
        U = unary_union([set_precision(q.buffer(0.002), 0.001) for q in polys]).buffer(0.01).buffer(-0.01)
    if U.geom_type == 'MultiPolygon': U = max(U.geoms, key=lambda g: g.area)
    holes = []; seen = set()
    for c in _cyls(s):
        if abs(c['d'][2]) > 0.999 and c['sweep'] > 2 * math.pi - 0.05:
            k = (round(c['p'][0], 1), round(c['p'][1], 1), round(c['r'], 2))
            if k not in seen: seen.add(k); holes.append((c['p'][0], c['p'][1], c['r']))
    hv = PJ.hlr(s, (0, 0, 1), (0, 1, 0))
    return U, holes, hv

def profile(s, t=None):
    """沿折弯轴(Y)看的截面：消隐线条 + 精确尺寸：各段外形长度(外表面虚拟尖角之间)、折弯内角、内 R"""
    hv = PJ.hlr(s, (0, -1, 0), (0, 0, 1))                               # 视线 -Y 方向看过来：图上 x = X，y = Z
    pl = []                                                             # 平行于折弯轴的平面 → 截面上的直线
    for f in PJ.faces(s):
        sa = BRepAdaptor_Surface(f)
        if sa.GetType() != GeomAbs_Plane: continue
        n = sa.Plane().Axis().Direction(); N = np.array([n.X(), n.Y(), n.Z()])
        if abs(N[1]) > 0.05: continue
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_VERTEX
        from OCP.TopoDS import TopoDS
        from OCP.BRep import BRep_Tool
        e = TopExp_Explorer(f, TopAbs_VERTEX); V = []
        while e.More(): p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(e.Current())); V.append((p.X(), p.Z())); e.Next()
        if not V: continue
        d = np.array([-N[2], N[0]]); c0 = np.mean(V, 0); ts = [(np.array(v) - c0) @ d for v in V]
        a, b = c0 + d * min(ts), c0 + d * max(ts)
        if np.linalg.norm(b - a) < 0.5: continue
        pl.append(dict(a=a, b=b, n=np.array([N[0], N[2]]), L=np.linalg.norm(b - a)))
    cy = [c for c in _cyls(s) if abs(c['d'][1]) > 0.99 and c['sweep'] < math.pi - 0.01]
    rin = sorted(set(round(c['r'], 1) for c in cy))
    return hv, pl, cy, rin

def _ldist(c, ln):
    a, b = ln['a'], ln['b']; d = (b - a) / (np.linalg.norm(b - a) or 1); v = c - a
    return abs(v[0] * d[1] - v[1] * d[0])
def _isect(l1, l2):
    a, b = l1['a'], l1['b']; c, d = l2['a'], l2['b']; r = b - a; s_ = d - c; den = r[0] * s_[1] - r[1] * s_[0]
    if abs(den) < 1e-9: return None
    tt = ((c[0] - a[0]) * s_[1] - (c[1] - a[1]) * s_[0]) / den; return a + r * tt

def profile_chain(pl, cy):
    """截面 → 各段(腹板/翻边)链：corners = [起点, 外表面虚拟尖角…, 终点]，outer = 各段外形长，degs = 各折弯偏转角(逆时针为正)，rin = 内 R"""
    if not cy: return None
    cen = {}
    for c in cy:
        k = (round(c['p'][0], 1), round(c['p'][2], 1)); cen.setdefault(k, []).append(c['r'])
    bends = [dict(c=np.array(k), rin=min(v), rout=max(v)) for k, v in cen.items() if len(v) >= 2]
    if not bends: return None
    t = float(np.median([b['rout'] - b['rin'] for b in bends]))
    faces_ = []                                                         # 端头面(长 = t)配不成对，自然排除；开口把一个面分成几块时投影相同，去重
    for f in pl:
        if f['L'] <= 0.5: continue
        if any(min(np.linalg.norm(f['a'] - g['a']) + np.linalg.norm(f['b'] - g['b']), np.linalg.norm(f['a'] - g['b']) + np.linalg.norm(f['b'] - g['a'])) < 0.3 for g in faces_): continue
        faces_.append(f)
    legs = []; used = set()                                             # 一段 = 一对相距 t、法向相反的平面
    for i, f in enumerate(faces_):
        if i in used: continue
        best = None
        for j, g in enumerate(faces_):
            if j == i or j in used or abs(f['n'] @ g['n']) < 0.98: continue   # 平行(OCC 面法向不一定朝外)
            dd = abs((g['a'] - f['a']) @ f['n'])
            if abs(dd - t) < 0.3 * t + 0.2:
                d = (f['b'] - f['a']) / f['L']; lo1, hi1 = sorted(((f['a'] - f['a']) @ d, (f['b'] - f['a']) @ d)); lo2, hi2 = sorted(((g['a'] - f['a']) @ d, (g['b'] - f['a']) @ d))
                ovl = min(hi1, hi2) - max(lo1, lo2)
                if ovl > 0 and (best is None or ovl > best[0]): best = (ovl, j)
        if best: used |= {i, best[1]}; legs.append([f, faces_[best[1]]])
    if len(legs) < 2: return None
    def touch(leg, b):                                                  # 这一段的两面分别切 rin/rout 圆(切点要落在面段上，不能是远处共线的另一段)
        out = []
        for k, fc in enumerate(leg):
            d = (fc['b'] - fc['a']) / fc['L']; tt_ = (b['c'] - fc['a']) @ d
            out.append((_ldist(b['c'], fc) if -0.5 <= tt_ <= fc['L'] + 0.5 else 1e9, k))
        return sorted(out)
    adj = {i: [] for i in range(len(legs))}; bl = []
    for b in bends:
        tl = []
        for i, leg in enumerate(legs):
            ds = touch(leg, b)
            if abs(ds[0][0] - b['rin']) < 0.5 and abs(ds[1][0] - b['rout']) < 0.5:
                # 切点要在面段范围附近
                tl.append(i)
        if len(tl) == 2: adj[tl[0]].append((tl[1], b)); adj[tl[1]].append((tl[0], b)); bl.append((tl[0], tl[1], b))
    ends = [i for i in adj if len(adj[i]) == 1]
    if len(ends) != 2 or any(len(v) > 2 for v in adj.values()): return None
    order = [ends[0]]; bseq = []; prev = None
    while True:
        cur = order[-1]; nx = [(j, b) for j, b in adj[cur] if j != prev]
        if not nx: break
        j, b = nx[0]; bseq.append(b); prev = cur; order.append(j)
    if len(order) != len(legs): return None
    def outer_face(leg, b): return max(leg, key=lambda fc: _ldist(b['c'], fc))
    def dir_of(leg): f = leg[0]; return (f['b'] - f['a']) / f['L']
    corners = []
    for k, b in enumerate(bseq):
        p = _isect(outer_face(legs[order[k]], b), outer_face(legs[order[k + 1]], b))
        if p is None: return None
        corners.append(p)
    def far_end(leg, frm):                                              # 端头段：离折弯尖角最远的面端点(沿段方向)
        d = dir_of(leg); pts = [q for fc in leg for q in (fc['a'], fc['b'])]
        v = max(pts, key=lambda q: abs((q - frm) @ d)); return frm + d * ((v - frm) @ d)
    p0 = far_end(legs[order[0]], corners[0]); pN = far_end(legs[order[-1]], corners[-1])
    chain = [p0] + corners + [pN]
    dirs = []                                                           # 各段真实方向(面的方向，按走向定正负)；Z 形折弯时尖角连线不平行于边，角度和长度都按面方向算
    for k in range(len(order)):
        d = dir_of(legs[order[k]]); tr = chain[k + 1] - chain[k]
        dirs.append(d if d @ tr >= 0 else -d)
    outer = [float(abs((chain[i + 1] - chain[i]) @ dirs[i])) for i in range(len(chain) - 1)]
    degs = []
    for i in range(1, len(chain) - 1):
        u = dirs[i - 1]; v = dirs[i]
        a = math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)); degs.append(round(a, 1))
    return dict(chain=[tuple(map(float, q)) for q in chain], dirs=[tuple(map(float, d)) for d in dirs],
                outer=[round(o, 1) for o in outer], degs=degs, rin=round(min(b['rin'] for b in bseq), 1), t=round(t, 2))

def level(s, ch):
    """绕折弯轴(Y)转，使截面首尾连线水平(对称件的正视图才对称)"""
    if not ch: return s
    k = max(range(len(ch['outer'])), key=lambda i: ch['outer'][i])          # 最长段(主面)放平；对称件的中间段放平 = 首尾连线水平
    a, b = np.array(ch['chain'][k]), np.array(ch['chain'][k + 1]); ang = math.atan2(b[1] - a[1], b[0] - a[0])
    if ang > math.pi / 2: ang -= math.pi
    if ang < -math.pi / 2: ang += math.pi
    if abs(ang) < math.radians(0.2): return s
    from OCP.gp import gp_Ax1
    T = gp_Trsf(); T.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 1, 0)), ang)   # 视图 x = X、y = Z；绕 +Y 转 ang 使 X→Z 方向的倾角归零
    s2 = BRepBuilderAPI_Transform(s, T, True).Shape()
    x0, y0, z0, x1, y1, z1 = bbox(s2); T2 = gp_Trsf(); T2.SetTranslation(gp_Pnt(x0, y0, z0), gp_Pnt(0, 0, 0))
    s3 = BRepBuilderAPI_Transform(s2, T2, True).Shape()
    ch2 = profile_chain(*profile(s3)[1:3])
    if ch2:
        k2 = max(range(len(ch2['outer'])), key=lambda i: ch2['outer'][i]); a2, b2 = np.array(ch2['chain'][k2]), np.array(ch2['chain'][k2 + 1])
        a_ = math.atan2(b2[1] - a2[1], b2[0] - a2[0]); a_ = a_ - math.pi if a_ > math.pi / 2 else (a_ + math.pi if a_ < -math.pi / 2 else a_)
        if abs(a_) > abs(ang):                                          # 方向转反了：反着转
            T.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 1, 0)), -ang); s2 = BRepBuilderAPI_Transform(s, T, True).Shape()
            x0, y0, z0, x1, y1, z1 = bbox(s2); T2 = gp_Trsf(); T2.SetTranslation(gp_Pnt(x0, y0, z0), gp_Pnt(0, 0, 0)); s3 = BRepBuilderAPI_Transform(s2, T2, True).Shape()
    return s3


def flip_z(s):
    """绕 X 轴转 180°(Z、Y 反向)：截面/正视图换成从另一面看"""
    from OCP.gp import gp_Ax1
    T = gp_Trsf(); T.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), math.pi); s2 = BRepBuilderAPI_Transform(s, T, True).Shape()
    x0, y0, z0, x1, y1, z1 = bbox(s2); T2 = gp_Trsf(); T2.SetTranslation(gp_Pnt(x0, y0, z0), gp_Pnt(0, 0, 0))
    return BRepBuilderAPI_Transform(s2, T2, True).Shape()

def flanges_up(ch):
    """主面(最长段)两侧的段是往 +Z(上)还是 -Z：返回 上 的票数 - 下 的票数"""
    k = max(range(len(ch['outer'])), key=lambda i: ch['outer'][i]); c = ch['chain']
    zr = (c[k][1] + c[k + 1][1]) / 2; v = 0
    for i in range(len(c) - 1):
        if i == k: continue
        zm = (c[i][1] + c[i + 1][1]) / 2; v += (1 if zm > zr + 0.5 else -1 if zm < zr - 0.5 else 0)
    return v

def extend_end_flanges(s, ch, frm, to, tol=0.8):
    """端头翻边加长(客户批准的变更，如 15→20)：离端头 3mm 处切开，端头块外移 d，中间用截面拉伸体补上，再合并 → 精确的新实体。
    两端的切面都按原截面先算好(加长一端后截面链方向可能反过来)"""
    from OCP.gp import gp_Pln, gp_Vec
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform as _Tr
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace, BRepPrimAPI_MakePrism
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    d = to - frm; c = ch['chain']; cuts = []
    for k in (0, len(ch['outer']) - 1):
        if abs(ch['outer'][k] - frm) > tol: continue
        e, n_ = (np.array(c[0]), np.array(c[1])) if k == 0 else (np.array(c[-1]), np.array(c[-2]))
        u = (e - n_) / (np.linalg.norm(e - n_) or 1); P = e - u * 3.0
        cuts.append(((float(u[0]), 0.0, float(u[1])), (float(P[0]), 0.0, float(P[1]))))
    done = 0
    for U3, P3 in cuts:
        # 只框住这一段端头翻边：沿 u 从切点往外 60，垂直方向 ±(t+3)，Y 方向全长(无限半空间会把整件都带走)
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Ax2
        N_ = np.array([0.0, 1.0, 0.0]); u_ = np.array(U3); w_ = np.cross(N_, u_); hw = ch['t'] + 3
        o_ = np.array(P3) - w_ * hw - N_ * 1e4
        hs_tip = BRepPrimAPI_MakeBox(gp_Ax2(gp_Pnt(*o_), gp_Dir(*N_), gp_Dir(*u_)), 60.0, 2 * hw, 2e4).Solid()
        tip = BRepAlgoAPI_Common(s, hs_tip).Shape(); rest = BRepAlgoAPI_Cut(s, hs_tip).Shape()
        cf = [f for f in PJ.faces(tip) if BRepAdaptor_Surface(f).GetType() == GeomAbs_Plane]
        def on_cut(f):
            pl_ = BRepAdaptor_Surface(f).Plane(); nn = pl_.Axis().Direction(); lo = pl_.Location()
            return abs(nn.X() * U3[0] + nn.Y() * U3[1] + nn.Z() * U3[2]) > 0.999 and abs((lo.X() - P3[0]) * U3[0] + (lo.Y() - P3[1]) * U3[1] + (lo.Z() - P3[2]) * U3[2]) < 0.05
        cf = [f for f in cf if on_cut(f)]
        if not cf: continue
        T = gp_Trsf(); T.SetTranslation(gp_Vec(U3[0] * d, U3[1] * d, U3[2] * d)); tip2 = _Tr(tip, T, True).Shape()
        acc = rest
        for f in cf: acc = BRepAlgoAPI_Fuse(acc, BRepPrimAPI_MakePrism(f, gp_Vec(U3[0] * d, U3[1] * d, U3[2] * d)).Shape()).Shape()
        acc = BRepAlgoAPI_Fuse(acc, tip2).Shape()
        u_ = ShapeUpgrade_UnifySameDomain(acc, True, True, False); u_.Build(); acc = u_.Shape()
        e_ = TopExp_Explorer(acc, TopAbs_SOLID); n_s = 0
        while e_.More(): n_s += 1; e_.Next()
        if n_s != 1: return s, -1                                   # 合并失败：不改，调用方退回
        s = acc; done += 1
    return s, done
