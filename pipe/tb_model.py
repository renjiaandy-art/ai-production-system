"""AI生产系统 · 塔臂三维：按客户图纸建实体(OpenCascade) → 整机 STEP(实体名 = BOM 序号) → 系统三维(sx_mesh)
用法: cadenv/bin/python3 tb_model.py <订单代号>
数据(客户资料推出来的，不进 git)：
  projects/_cfg/tb_parts.json     零件几何库：零件号 → 实体参数(按零件图/切割 DXF)，各订单通用
  projects/_cfg/tb_weld/<部件号>.json  部件装配：每个零件放在哪(按部件图尺寸)，why = 依据
部件坐标(Z 朝上)：原点 = 部件图基准(一般是一端铰点轴心)，X 沿主管，Y 沿铰点轴，Z 竖直(管高方向)
零件局部坐标：长度方向 = 局部 x；矩形管截面 a 沿局部 y、b 沿局部 z；钢板 = DXF 平面 x,y + 板厚 z
放置：{"pos": [x,y,z], "axes": ["+X","+Y","+Z"]} 局部 x/y/z 轴分别对应部件里的方向(可写向量)"""
import os, sys, re, json, math, glob
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2, gp_Vec, gp_Trsf, gp_Circ, gp_Ax1
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse, BRepAlgoAPI_Common
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet, BRepFilletAPI_MakeChamfer
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Circle
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.TopTools import TopTools_HSequenceOfShape
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
CFG = RKM + '/projects/_cfg'
AX = {'+X': (1, 0, 0), '-X': (-1, 0, 0), '+Y': (0, 1, 0), '-Y': (0, -1, 0), '+Z': (0, 0, 1), '-Z': (0, 0, -1)}

def box(x0, y0, z0, x1, y1, z1): return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()
def cyl(p, d, r, h): return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*p), gp_Dir(*d)), r, h).Shape()
def cut(a, b): return BRepAlgoAPI_Cut(a, b).Shape()
def fuse(a, b): return BRepAlgoAPI_Fuse(a, b).Shape()
def common(a, b): return BRepAlgoAPI_Common(a, b).Shape()
def unify(s): u = ShapeUpgrade_UnifySameDomain(s, True, True, True); u.Build(); return u.Shape()
def volume(s): g = GProp_GProps(); BRepGProp.VolumeProperties_s(s, g); return g.Mass()

def fillet_x_edges(s, r):
    """圆角：所有平行于 x 轴的直棱(矩形管外角/内角)"""
    if r <= 0: return s
    f = BRepFilletAPI_MakeFillet(s); e = TopExp_Explorer(s, TopAbs_EDGE); n = 0
    while e.More():
        ed = TopoDS.Edge_s(e.Current()); c = BRepAdaptor_Curve(ed)
        if c.GetType() == GeomAbs_Line:
            d = c.Line().Direction()
            if abs(d.X()) > 0.999: f.Add(r, ed); n += 1
        e.Next()
    return f.Shape() if n else s

def rtube(P):
    """矩形管：截面 a(局部 y) × b(局部 z) × 壁厚 t，长度沿局部 x [0, L]，外角 R=2t、内角 R=t(冷弯管)
    ends: [{"x": 轴心x, "z": 轴心z(默认 b/2), "r": 圆头半径}] 端部切成圆头；arcends: [{"xc","R","bumps"}] 按切管图的大圆弧+凸起小圆弧；zholes: 窄面通孔；holes: [{"x","z","d"}] 沿局部 y 贯通；cuts: [[x0,y0,z0,x1,y1,z1],…] 方孔/缺口"""
    a, b, t, L = P['a'], P['b'], P['t'], P['L']
    ro = P.get('r_out', 2 * t); ri = P.get('r_in', max(ro - t, 0.5))
    s = cut(fillet_x_edges(box(0, -a / 2, 0, L, a / 2, b), ro), fillet_x_edges(box(-1, -a / 2 + t, t, L + 1, a / 2 - t, b - t), ri))
    ends = P.get('ends') or []
    if ends:
        xs = sorted(e['x'] for e in ends)
        keep = box(xs[0], -a, -1, xs[-1], a, b + 1) if len(xs) > 1 else (box(xs[0], -a, -1, L + 1, a, b + 1) if ends[0]['x'] < L / 2 else box(-1, -a, -1, xs[0], a, b + 1))
        for e in ends: keep = fuse(keep, cyl((e['x'], -a, e.get('z', b / 2)), (0, 1, 0), e['r'], 2 * a))
        s = common(s, keep)
    ae = P.get('arcends') or []                                       # 切管图管端：大圆弧 R(圆心 xc, 过管端尖点) + 叠加的凸起小圆弧 bumps [[x, z, r], …]
    if ae:
        lf = [e['xc'] for e in ae if e['xc'] < L / 2]; rt = [e['xc'] for e in ae if e['xc'] >= L / 2]
        keep = box(lf[0] if lf else -1, -a, -1, rt[0] if rt else L + 1, a, b + 1)
        for e in ae:
            keep = fuse(keep, cyl((e['xc'], -a, e.get('zc', b / 2)), (0, 1, 0), e['R'], 2 * a))
            for bx, bz, br in e.get('bumps') or []: keep = fuse(keep, cyl((bx, -a, bz), (0, 1, 0), br, 2 * a))
        s = common(s, keep)
    for h in P.get('holes') or []:
        s = cut(s, cyl((h['x'], -a, h.get('z', b / 2)), (0, 1, 0), h['d'] / 2, 2 * a))
        if h.get('ch'):                                                 # 孔口 45° 倒角(装配时朝部件里面)
            from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
            sd = h.get('side', 1); y0 = sd * a / 2; r0 = h['d'] / 2 + h['ch']
            s = cut(s, BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(h['x'], y0 + sd * 0.01, h.get('z', b / 2)), gp_Dir(0, -sd, 0)), r0, h['d'] / 2 - 0.01, h['ch'] + 0.02).Shape())
    for h in P.get('zholes') or []: s = cut(s, cyl((h['x'], h.get('y', 0), -1), (0, 0, 1), h['d'] / 2, b + 2))   # 窄面上的通孔(上下两面穿通)
    for c in P.get('cuts') or []: s = cut(s, box(*c))
    for poly in P.get('xzcuts') or []: s = cut(s, xz_prism(poly, a))       # 侧面(XZ)多边形切口：斜切角、缺口
    return unify(s)

def xz_prism(poly, a):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    mp = BRepBuilderAPI_MakePolygon()
    for x, z in poly: mp.Add(gp_Pnt(x, -a, z))
    mp.Close(); f = BRepBuilderAPI_MakeFace(mp.Wire()).Face()
    return BRepPrimAPI_MakePrism(f, gp_Vec(0, 2 * a, 0)).Shape()

def yz_prism(poly, xr):
    """YZ 平面多边形沿 x 从 xr[0] 拉到 xr[1]：长棱倒角、沿 x 的槽"""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    mp = BRepBuilderAPI_MakePolygon()
    for y, z in poly: mp.Add(gp_Pnt(xr[0], y, z))
    mp.Close(); f = BRepBuilderAPI_MakeFace(mp.Wire()).Face()
    return BRepPrimAPI_MakePrism(f, gp_Vec(xr[1] - xr[0], 0, 0)).Shape()

def pipe(P):
    """圆管/轴套：外径 od、内径 id、长 L 沿局部 x，轴线在局部 y=z=0；chamfer 两端外倒角；steps: [{"x0","x1","od"}] 外圆台阶(车削后)"""
    s = cut(cyl((0, 0, 0), (1, 0, 0), P['od'] / 2, P['L']), cyl((-1, 0, 0), (1, 0, 0), P['id'] / 2, P['L'] + 2))
    ch = P.get('ch')                                                    # 两端外圆倒角 [左, 右]（零件图 2*45° 等）
    if ch:
        mk = BRepFilletAPI_MakeChamfer(s); e = TopExp_Explorer(s, TopAbs_EDGE); n = 0
        while e.More():
            ed = TopoDS.Edge_s(e.Current()); c = BRepAdaptor_Curve(ed)
            if c.GetType() == GeomAbs_Circle and abs(c.Circle().Radius() - P['od'] / 2) < 0.05:
                x = c.Circle().Location().X(); d = ch[0] if abs(x) < 0.05 else (ch[1] if abs(x - P['L']) < 0.05 else 0)
                if d: mk.Add(d, ed); n += 1
            e.Next()
        if n: s = mk.Shape()
    for st in P.get('steps') or []:
        ring = cut(cyl((st['x0'], 0, 0), (1, 0, 0), P['od'] / 2 + 1, st['x1'] - st['x0']), cyl((st['x0'] - 1, 0, 0), (1, 0, 0), st['od'] / 2, st['x1'] - st['x0'] + 2))
        s = cut(s, ring)
    return unify(s)

def sheet(P):
    """折弯件：path = 板一侧表面的折线 [[x,z],…](侧视，折弯点按两面延长线交点，跟图纸"尺寸到交点"一致)，
    t 板厚向 side(+1/-1) 一侧偏，W 宽度沿局部 y(居中)；r = 折弯内半径(数字或每个弯一个)，外侧半径 = r + t，同心；
    cuts: [[x0,y0,z0,x1,y1,z1],…] 方切口；cyls: [{"p":[x,y,z],"d":[dx,dy,dz],"r":半径,"h":长}] 圆孔/圆角切除"""
    pts = [np.array(q, float) for q in P['path']]; t = P['t'] * P.get('side', 1); n = len(pts)
    segs = [(pts[i], pts[i + 1]) for i in range(n - 1)]
    nrm = []
    for a, b in segs:
        d = (b - a) / np.linalg.norm(b - a); nrm.append(np.array([d[1], -d[0]]))
    off = [pts[0] + t * nrm[0]]
    for i in range(1, len(segs)):                                       # 相邻两段偏移线求交 = 另一面的折弯交点
        a1 = segs[i - 1][0] + t * nrm[i - 1]; d1 = segs[i - 1][1] - segs[i - 1][0]
        a2 = segs[i][0] + t * nrm[i]; d2 = segs[i][1] - segs[i][0]
        k = np.linalg.solve(np.array([d1, -d2]).T, a2 - a1); off.append(a1 + k[0] * d1)
    off.append(pts[-1] + t * nrm[-1])
    rr = P.get('r', 0); rr = rr if isinstance(rr, list) else [rr] * (n - 2)
    def fillet(poly, radii):
        out = [poly[0]]
        for i in range(1, len(poly) - 1):
            Q = poly[i]; R_ = radii[i - 1]
            d1 = (Q - poly[i - 1]) / np.linalg.norm(Q - poly[i - 1]); d2 = (poly[i + 1] - Q) / np.linalg.norm(poly[i + 1] - Q)
            if R_ <= 0: out.append(Q); continue
            phi = math.acos(max(-1, min(1, float(np.dot(-d1, d2))))); td = R_ / math.tan(phi / 2)
            z = d1[0] * d2[1] - d1[1] * d2[0]; nn = np.array([-d1[1], d1[0]]) if z > 0 else np.array([d1[1], -d1[0]])
            T1 = Q - d1 * td; T2 = Q + d2 * td; Cc = T1 + nn * R_
            a1 = math.atan2(*(T1 - Cc)[::-1]); a2 = math.atan2(*(T2 - Cc)[::-1]); sw = a2 - a1
            while sw > math.pi: sw -= 2 * math.pi
            while sw < -math.pi: sw += 2 * math.pi
            m = max(4, int(abs(sw) / math.radians(7.5)))
            out += [Cc + R_ * np.array([math.cos(a1 + sw * j / m), math.sin(a1 + sw * j / m)]) for j in range(m + 1)]
        out.append(poly[-1]); return out
    ro, ri = [], []                                                    # 每个弯：材料在弯的内侧 → 参考面是外侧(R+t)
    for i in range(1, n - 1):
        d1 = pts[i] - pts[i - 1]; d2 = pts[i + 1] - pts[i]; z = d1[0] * d2[1] - d1[1] * d2[0]
        nn = np.array([-d1[1], d1[0]]) if z > 0 else np.array([d1[1], -d1[0]])
        inside = np.dot(nn, t * nrm[i - 1]) > 0; r = rr[i - 1]
        ro.append(r + abs(t) if inside and r else r); ri.append(r if inside else (r + abs(t) if r else 0))
    A = fillet(pts, ro); B = fillet(off, ri)
    s = xz_prism([tuple(q) for q in A + B[::-1]], P['W'] / 2)
    for c in P.get('cuts') or []: s = cut(s, box(*c))
    for c in P.get('cyls') or []: s = cut(s, cyl(tuple(c['p']), tuple(c['d']), c['r'], c['h']))
    return unify(s)

def bar(P): return cyl((0, 0, 0), (1, 0, 0), P['d'] / 2, P['L'])

def plate_from_dxf(f, t, raw=False):
    """切割 DXF(1:1 净尺寸) → 外轮廓 + 孔 → 拉伸板厚；局部原点 = 轮廓包围盒左下角(raw=True 时保留 DXF 原坐标，便于按圆心/孔心定位)"""
    from ezdxf import recover
    doc, _ = recover.readfile(f); msp = doc.modelspace(); edges = []
    for e in msp:
        T = e.dxftype()
        try:
            if T == 'LINE':
                a, b = e.dxf.start, e.dxf.end
                if math.dist((a.x, a.y), (b.x, b.y)) > 1e-4: edges.append(BRepBuilderAPI_MakeEdge(gp_Pnt(a.x, a.y, 0), gp_Pnt(b.x, b.y, 0)).Edge())
            elif T == 'ARC':
                c = e.dxf.center; r = e.dxf.radius; a0 = math.radians(e.dxf.start_angle); a1 = math.radians(e.dxf.end_angle)
                if a1 <= a0: a1 += 2 * math.pi
                edges.append(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(c.x, c.y, 0), gp_Dir(0, 0, 1)), r), a0, a1).Edge())
            elif T == 'CIRCLE':
                c = e.dxf.center; edges.append(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(c.x, c.y, 0), gp_Dir(0, 0, 1)), e.dxf.radius)).Edge())
            elif T in ('LWPOLYLINE', 'POLYLINE'):
                pts = [(p[0], p[1]) for p in (e.get_points('xy') if T == 'LWPOLYLINE' else [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices])]
                if e.closed and pts[0] != pts[-1]: pts.append(pts[0])
                for p, q in zip(pts, pts[1:]):
                    if math.dist(p, q) > 1e-4: edges.append(BRepBuilderAPI_MakeEdge(gp_Pnt(p[0], p[1], 0), gp_Pnt(q[0], q[1], 0)).Edge())
        except Exception: pass
    seq = TopTools_HSequenceOfShape()
    for ed in edges: seq.Append(ed)
    wires = TopTools_HSequenceOfShape(); ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(seq, 0.05, False, wires)
    faces = []
    for i in range(1, wires.Length() + 1):
        w = TopoDS.Wire_s(wires.Value(i)); mf = BRepBuilderAPI_MakeFace(w, True)
        if mf.IsDone():
            fc = mf.Face(); g = GProp_GProps(); BRepGProp.SurfaceProperties_s(fc, g); faces.append((abs(g.Mass()), fc))
    faces.sort(key=lambda q: -q[0])
    if not faces: raise ValueError('DXF 没有闭合轮廓: ' + f)
    s = BRepPrimAPI_MakePrism(faces[0][1], gp_Vec(0, 0, t)).Shape()
    for _, fc in faces[1:]: s = cut(s, BRepPrimAPI_MakePrism(fc, gp_Vec(0, 0, t + 2)).Shape().Moved(trsf_loc(0, 0, -1)))
    from OCP.Bnd import Bnd_Box; from OCP.BRepBndLib import BRepBndLib
    if raw: return s
    bb = Bnd_Box(); BRepBndLib.Add_s(s, bb); x0, y0, _, _, _, _ = bb.Get()
    return s.Moved(trsf_loc(-x0, -y0, 0))

def trsf_loc(x, y, z):
    from OCP.TopLoc import TopLoc_Location
    T = gp_Trsf(); T.SetTranslation(gp_Vec(x, y, z)); return TopLoc_Location(T)

def plate_box(P): return box(0, 0, 0, P['L'], P['W'], P['t'])

def make_part(no, P, dxfs):
    k = P['type']
    if k == 'rtube': return rtube(P)
    if k == 'pipe': return pipe(P)
    if k == 'bar': return bar(P)
    if k == 'sheet': return sheet(P)
    if k == 'plate':
        f = P.get('dxf') and next((d for d in dxfs if os.path.basename(d) == P['dxf']), None) or dxfs_by_no(dxfs).get(no)
        if not f and not (P.get('L') and P.get('W')):
            import site_rules
            raise site_rules.ReviewRequired('专用规则待复核：缺本批零件下料 DXF，不能用验具或外接矩形代替 '+no)
        s = plate_from_dxf(f, P['t'], P.get('raw_xy')) if f else plate_box(P)
        for b in P.get('bore') or []:                                   # 机加工扩孔：DXF 上的毛坯孔(d_from) → 成品孔径 d
            cs, _ = dxf_circles(f, P.get('raw_xy')); c = min(cs, key=lambda q: abs(q[2] - b['d_from']))
            s = cut(s, cyl((c[0], c[1], -1), (0, 0, 1), b['d'] / 2, P['t'] + 2))
        if P.get('x_len'):                                              # DXF 方向不定：让指定的边长沿局部 x
            from OCP.Bnd import Bnd_Box; from OCP.BRepBndLib import BRepBndLib
            bb = Bnd_Box(); BRepBndLib.Add_s(s, bb); x0, y0, _, x1, y1, _ = bb.Get()
            if abs((x1 - x0) - P['x_len']) > abs((y1 - y0) - P['x_len']): s = place(s, {'pos': [y1 - y0, 0, 0], 'axes': ['+Y', '-X', '+Z']})
        for h in P.get('holes') or []: s = cut(s, cyl((h['x'], h['y'], -1), (0, 0, 1), h['d'] / 2, P['t'] + 2))
        for hc in P.get('hole_cone') or []:                              # 整孔锥形(工程师 12-12：油缸耳板大孔是通的锥孔)：DXF 毛坯孔补实，再从 d0(底面) 到 d1(顶面) 切锥孔
            from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
            cs, _ = dxf_circles(f, P.get('raw_xy')); c = min(cs, key=lambda q: abs(q[2] - hc['d_from'])); t_ = P['t']
            s = fuse(s, cyl((c[0], c[1], 0), (0, 0, 1), c[2] / 2 + 0.5, t_)); k_ = (hc['d1'] - hc['d0']) / 2 / t_
            s = cut(s, BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(c[0], c[1], -1), gp_Dir(0, 0, 1)), hc['d0'] / 2 - k_, hc['d1'] / 2 + k_, t_ + 2).Shape())
        for hc in P.get('hole_ch') or []:                                # 孔口 45° 坡口(焊轴套)：DXF 孔 d_from 在 top 面扩到 to
            from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
            cs, _ = dxf_circles(f, P.get('raw_xy')); c = min(cs, key=lambda q: abs(q[2] - hc['d_from'])); w = (hc['to'] - c[2]) / 2
            z0 = P['t'] + 0.01 if hc.get('face', 'top') == 'top' else -0.01; dz = -1 if hc.get('face', 'top') == 'top' else 1
            s = cut(s, BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(c[0], c[1], z0), gp_Dir(0, 0, dz)), hc['to'] / 2 + 0.01, c[2] / 2 - 0.01, w + 0.02).Shape())
        for c in P.get('cuts') or []: s = cut(s, box(*c))                 # 成品加工：减薄、开槽
        for c in P.get('yzcuts') or []: s = cut(s, yz_prism(c['poly'], c['x']))   # 沿 x 的倒角(截面三角形)
        er = P.get('edge_r')                                             # 外轮廓棱边倒圆(两面)：{"r", "xmin"(只倒 x 大于它的区域), "skip_r"(不倒的圆，如镗孔)}
        if er:                                                           # 外轮廓棱边倒圆：两个板面一圈一圈分开倒(一起倒 OCC 常出不合法实体)，每圈检查合法
            from OCP.BRep import BRep_Tool
            from OCP.TopExp import TopExp
            from OCP.BRepCheck import BRepCheck_Analyzer
            s = unify(s); sp_ = er.get('split'); rest = None; body = s          # 先合并共面(切口会把板面切碎，倒圆就失败)
            if sp_ is not None: rest = common(s, box(-1e4, -1e4, -1, sp_, 1e4, P['t'] + 1)); body = common(s, box(sp_, -1e4, -1, 1e4, 1e4, P['t'] + 1))
            def loop_edges(sh, zv):
                out = []; e = TopExp_Explorer(sh, TopAbs_EDGE)
                while e.More():
                    ed = TopoDS.Edge_s(e.Current()); c = BRepAdaptor_Curve(ed); mid = c.Value((c.FirstParameter() + c.LastParameter()) / 2)
                    pts = (BRep_Tool.Pnt_s(TopExp.FirstVertex_s(ed)), BRep_Tool.Pnt_s(TopExp.LastVertex_s(ed)), mid)
                    if all(abs(q.Z() - zv) < 1e-3 for q in pts) and min(q.X() for q in pts) > er.get('xmin', -1e9) \
                       and not (sp_ is not None and max(abs(q.X() - sp_) for q in pts) < 1e-3) \
                       and not any(abs(math.hypot(mid.X() - sk[0], mid.Y() - sk[1]) - sk[2]) < 0.5 for sk in er.get('skip', [])) \
                       and not any(ed.IsSame(x) for x in out): out.append(ed)
                    e.Next()
                return out
            res = []                                                     # 每个板面单独在原体上倒，再求交 = 两面都倒好
            for zv in (0.0, P['t']):
                E = loop_edges(body, zv)
                if not E: continue
                mf = BRepFilletAPI_MakeFillet(body); [mf.Add(er['r'], x) for x in E]
                try:
                    mf.Build()
                    if mf.IsDone() and BRepCheck_Analyzer(mf.Shape()).IsValid(): res.append(mf.Shape()); continue
                except Exception: pass
                print('  倒圆失败 %s 板面 z=%g，这一圈保持尖角' % (no, zv))
            if len(res) == 2:
                both = unify(common(res[0], res[1]))
                body = both if BRepCheck_Analyzer(both).IsValid() else res[0]
            elif res: body = res[0]
            s = unify(fuse(rest, body)) if rest is not None else body
        return unify(s)
    if k == 'box':
        s = plate_box(P)
        for h in P.get('holes') or []: s = cut(s, cyl((h['x'], h['y'], -1), (0, 0, 1), h['d'] / 2, P['t'] + 2))
        return s
    raise ValueError('未知零件类型 %s %s' % (no, k))

def dxfs_by_no(dxfs):
    out = {}
    for f in dxfs:
        m = re.match(r'^(100\d{7})', os.path.basename(f))
        if m: out.setdefault(m.group(1), f)
    return out

def place(s, pl):
    a = [np.array(AX[v] if isinstance(v, str) else v, float) for v in pl.get('axes', ['+X', '+Y', '+Z'])]
    a = [v / np.linalg.norm(v) for v in a]; p = pl.get('pos', [0, 0, 0])
    T = gp_Trsf(); T.SetValues(a[0][0], a[1][0], a[2][0], p[0], a[0][1], a[1][1], a[2][1], p[1], a[0][2], a[1][2], a[2][2], p[2])
    return BRepBuilderAPI_Transform(s, T, True).Shape()

def dxf_circles(f, raw=False):
    """DXF 里的整圆孔：[(x, y, 直径)]，坐标同 plate_from_dxf(包围盒左下角为原点)"""
    from ezdxf import recover, bbox
    doc, _ = recover.readfile(f); msp = doc.modelspace(); ext = bbox.extents(msp, fast=False); x0, y0 = (0, 0) if raw else (ext.extmin.x, ext.extmin.y)
    return [(e.dxf.center.x - x0, e.dxf.center.y - y0, 2 * e.dxf.radius) for e in msp if e.dxftype() == 'CIRCLE'], (ext.size.x, ext.size.y)

def anchor_place(f, pl):
    """板件按孔定位：anchor = [{"d": 孔径, "at": [u, v]}, …]，(u,v) 是部件里板面内坐标(plane 指定 u/v 轴方向)；
    一个孔时用 dir(板子从孔伸出去的方向) 定转角；两个孔时转角由两孔连线定，镜像与否按第二孔距离/第三孔判断"""
    cs, (w, h) = dxf_circles(f); A = pl['anchor']
    def find(d): c = min(cs, key=lambda q: abs(q[2] - d)); assert abs(c[2] - d) < 3, ('找不到孔', d, cs); return np.array(c[:2])
    c1 = find(A[0]['d']); p1 = np.array(A[0]['at'], float)
    best = None
    for mir in (1, -1):
        M = np.diag([1, mir])
        if len(A) > 1:
            c2 = find(A[1]['d']); p2 = np.array(A[1]['at'], float); v = M @ (c2 - c1); u = p2 - p1
            th = math.atan2(u[1], u[0]) - math.atan2(v[1], v[0]); err = abs(np.linalg.norm(v) - np.linalg.norm(u))
            if len(A) > 2:
                c3 = find(A[2]['d']); Rm = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
                err += np.linalg.norm(p1 + Rm @ (M @ (c3 - c1)) - np.array(A[2]['at']))
            elif mir == -1 and not pl.get('mirror'): err += 1e6
        else:
            v = M @ (np.array([w / 2, h / 2]) - c1); u = np.array(pl.get('dir', [1, 0]), float)
            th = math.atan2(u[1], u[0]) - math.atan2(v[1], v[0]); err = 0 if (mir == 1) != bool(pl.get('mirror')) else 1e6
        if best is None or err < best[0]: best = (err, th, M)
    err, th, M = best
    Rm = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]]) @ M; t2 = p1 - Rm @ c1
    U, V, N = [np.array(AX[x] if isinstance(x, str) else x, float) for x in pl['plane']]     # 板面 u、v 轴和板厚方向(部件坐标)
    off = np.array(pl.get('pos', [0, 0, 0]), float)
    cols = [Rm[0, 0] * U + Rm[1, 0] * V, Rm[0, 1] * U + Rm[1, 1] * V, N * (1 if np.linalg.det(Rm) > 0 else 1)]
    o = off + t2[0] * U + t2[1] * V
    return {'pos': o.tolist(), 'axes': [c.tolist() for c in cols]}, err

def clash(S, items, report, notes, tol=50.0):
    """干涉自检：同一部件里实体两两求交(先比包围盒)，重叠体积 > tol mm³ 的报出来。焊接贴合(面接触)体积为 0；<50 mm³ 是圆角/焊缝级的贴合误差，不算"""
    from OCP.Bnd import Bnd_Box; from OCP.BRepBndLib import BRepBndLib
    zh = {P['path']: P['zh'] for P in S['kids']}; bb = []
    for nm, sh in items:
        b = Bnd_Box(); BRepBndLib.Add_s(sh, b); bb.append(b)
    n = 0
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if bb[i].IsOut(bb[j]): continue
            v = volume(common(items[i][1], items[j][1]))
            if v > tol:
                a, b = items[i][0].split('~')[0], items[j][0].split('~')[0]; n += 1
                report.append('部件 %s 三维干涉：%s %s × %s %s 重叠 %.0f mm³' % (S['code'], a, zh.get(a, ''), b, zh.get(b, ''), v))
                for x, y in ((a, b), (b, a)):
                    if '三维干涉' not in notes.get(x, ''): notes[x] = notes.get(x, '') + '；【待确认】三维干涉：与 %s %s 重叠 %.0f mm³，位置或外形待核对' % (y, zh.get(y, ''), v)
    print('  干涉自检 %s：%d 个实体，%d 处干涉' % (S['code'], len(items), n))

def order_params(R, code, no, g):
    """按本订单图纸修正零件参数：车削件内孔读本订单零件图(同号零件各订单图纸可能不同)，和别的订单不一致记【待确认】"""
    if g.get('type') == 'pipe':                                 # 车削件内孔按本订单零件图读(同号零件各订单图纸可能不同)
        bo = drawing_bore('%s/out/drawing/%s/%s.pdf' % (R, code, no))
        ok = lambda v: v and g['od'] * 0.3 < v < g['od']                   # 读到的内孔要合理(文字块可能被拆开)
        bo = bo if ok(bo) else None
        if bo and abs(bo - g['id']) > 0.05: g = dict(g, id=bo, why=re.sub(r'内孔 Ø[\d.]+', '内孔 Ø%g' % bo, g.get('why', '')))
        others = {}
        for f in glob.glob('%s/projects/*/out/drawing/*/%s.pdf' % (RKM, no)):
            oc = f.split('/')[-2]
            if oc != code: v = drawing_bore(f); others[oc] = v if ok(v) else None
        diff = {oc: v for oc, v in others.items() if v and bo and abs(v - bo) > 0.05}
        if diff: g = dict(g, why=g.get('why', '') + '；内孔按本订单零件图 Ø%g(%s；工程师 12-12：以各订单图纸尺寸为准)' % (round(bo - 0.2, 2), '，'.join('订单 %s 图纸为 Ø%g' % (oc, round(v - 0.2, 2)) for oc, v in diff.items())))
    return g

def drawing_bore(pdf):
    """车削件零件图上的内孔(数字后面紧跟 +0.30/+0.10 这种公差) → 中值；读不到返回 None"""
    try:
        import fitz
        sp = [x['text'].strip() for b in fitz.open(pdf)[0].get_text('dict')['blocks'] for l in b.get('lines', []) for x in l['spans']]
        sp = [x for x in sp if x and x not in ('+', '-')]                 # 公差的正负号是单独的文字块
    except Exception: return None
    for i in range(1, len(sp) - 1):
        if re.fullmatch(r'0\.30?', sp[i]) and re.fullmatch(r'0\.10?', sp[i + 1]) and re.fullmatch(r'\d+(\.\d+)?', sp[i - 1]):
            return float(sp[i - 1]) + 0.2
    return None

def as_solid(s):
    """倒圆/布尔后有时只剩封闭壳(没有实体)：缝成实体，CAD 里才是实体不是曲面"""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopAbs import TopAbs_SHELL
    if TopExp_Explorer(s, TopAbs_SOLID).More(): return s
    e = TopExp_Explorer(s, TopAbs_SHELL)
    if not e.More(): return s
    ms = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(e.Current())); fx = ShapeFix_Solid(ms.Solid()); fx.Perform(); return fx.Solid()

RAW = {}
def raw_blanks(code, root, lib, dxfs):
    """每个零件的原材料行 → 下料毛坯实体(局部坐标，长度沿 x)：管料 Ø外径×壁厚×下料长、棒料、矩形管、钢板(切割 DXF / 展开料)"""
    out = []
    for S in root['kids']:
        for P in S['kids']:
            raw = P['kids'][0]; sec = raw.get('sec'); g = lib.get(P['code'], {}); L = float(raw.get('L') or 0); sz = raw.get('size') or ''
            try:
                if sec == 'pipe':
                    m = re.match(r'Ø?(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)', sz); od, wl = float(m.group(1)), float(m.group(2))
                    sh = cut(cyl((0, 0, 0), (1, 0, 0), od / 2, L), cyl((-1, 0, 0), (1, 0, 0), od / 2 - wl, L + 2)); dims = {'kind': 'pipe', 'od': od, 'wall': wl, 'L': L}
                elif sec == 'bar':
                    m = re.search(r'(\d+(?:\.\d+)?)', sz); d = float(g.get('d') or m.group(1)); L = L or g.get('L')
                    sh = cyl((0, 0, 0), (1, 0, 0), d / 2, L); dims = {'kind': 'bar', 'd': d, 'L': L}
                elif sec == 'tube':
                    a, b, t = (g['a'], g['b'], g['t']) if g.get('type') == 'rtube' else map(float, re.findall(r'\d+(?:\.\d+)?', sz)[:3])
                    sh = rtube({'a': a, 'b': b, 't': t, 'L': L or g.get('L')}); dims = {'kind': 'tube'}
                elif sec == 'plate':
                    f = raw.get('dxf') and next((d for d in dxfs if os.path.basename(d) == raw['dxf']), None) or (g.get('dxf') and next((d for d in dxfs if os.path.basename(d) == g['dxf']), None)) or dxfs_by_no(dxfs).get(P['code'])
                    sh = plate_from_dxf(f, raw['H']) if f else box(0, 0, 0, raw['L'], raw['W'], raw['H']); dims = {'kind': 'plate'}
                else: continue
                out.append(('RAW-%s-%s-%s' % (code, S['code'], raw['path']), raw['path'], sh, dims, S, P, raw))
            except Exception as e: print('  毛坯失败', raw['path'], repr(e)[:80])
    return out

def solid_of(s):
    """布尔运算结果是 COMPOUND；只有一个实体时取出实体本身(STEP 里名字才挂得上)"""
    e = TopExp_Explorer(s, TopAbs_SOLID); out = []
    while e.More(): out.append(e.Current()); e.Next()
    return out[0] if len(out) == 1 else s

def write_step(items, f):
    """items: [(名称, shape)] → STEP(每个实体一个带名称的根形状)"""
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDataStd import TDataStd_Name
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    doc = TDocStd_Document(TCollection_ExtendedString('XmlOcaf')); st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    for nm, s in items:
        lb = st.AddShape(solid_of(s), False); TDataStd_Name.Set_s(lb, TCollection_ExtendedString(nm))
    import contextlib, io
    from OCP.Message import Message
    for p in [Message.DefaultMessenger_s().Printers().First()] if Message.DefaultMessenger_s().Printers().Size() else []: Message.DefaultMessenger_s().RemovePrinter(p)   # 不刷屏
    w = STEPCAFControl_Writer(); w.SetNameMode(True); w.Transfer(doc, STEPControl_AsIs); w.Write(f)

def main(code):
    R = '%s/projects/%s' % (RKM, code); root = json.load(open('%s/work/%s.json' % (R, code)))['root']
    import site_rules
    site_rules.verify(code,R,root)
    lib = json.load(open(CFG + '/tb_parts.json'))
    src = next(d for d in glob.glob(RKM + '/projects/_src/*') if code in os.path.basename(d))
    dxfs = sorted(glob.glob(RKM + '/projects/_src/塔臂 */**/*.dxf', recursive=True) + glob.glob(RKM + '/projects/_src/塔臂 */**/*.DXF', recursive=True))
    dxfs = [f for f in dxfs if not any(k in os.path.basename(f) for k in ('验具', '检具', '工装'))]   # 检具(线切割验具)不是零件
    dxfs.sort(key=lambda f: (src not in f, f))                          # 本订单的 DXF 优先，没有再用别的订单同零件号的
    items, report, cache, mp, prod3d = [], [], {}, {}, {}
    notes = {}                                                          # BOM 序号 → 建模依据(零件图 + 部件图)，显示在“建模说明”，【待确认】进问题清单
    gap = 0
    for S in root['kids']:
        wf = '%s/tb_weld/%s.json' % (CFG, S['code'])
        if not os.path.exists(wf): report.append('部件 %s %s 还没有装配规格' % (S['code'], S['zh'])); continue
        W = json.load(open(wf)); off = np.array([0, gap, 0], float); ymax = 0
        bypart = {P['code']: P for P in S['kids']}
        placed = set()
        for it in W['parts']:
            no = it['part']; P = bypart.get(no)
            if P is None: report.append('部件 %s 规格里的零件 %s 不在本订单 BOM' % (S['code'], no)); continue
            g = lib.get(no)
            if not g: report.append('零件 %s %s 没有几何参数' % (no, P['zh'])); continue
            g = order_params(R, code, no, g)
            if no not in cache: cache[no] = make_part(no, g, dxfs)
            insts = it.get('inst') or [it]
            notes[P['path']] = '零件：%s；装配(部件 %s)：%s' % (g.get('why', ''), S['code'], it.get('why', ''))
            if len(insts) != P['qty']: report.append('部件 %s 零件 %s 放了 %d 件，BOM %g 件' % (S['code'], no, len(insts), P['qty']))
            for k, pl in enumerate(insts):
                if pl.get('anchor'):                                    # 板件按孔定位
                    f = dxfs_by_no(dxfs).get(no); pl, err = anchor_place(f, pl)
                    if err > 3: report.append('部件 %s 零件 %s 按孔定位误差 %.1f mm' % (S['code'], no, err))
                s = place(cache[no], pl)
                s = BRepBuilderAPI_Transform(s, gp_Trsf(), True).Shape().Moved(trsf_loc(*off))
                nm = '%s~%d' % (P['path'], k); items.append((nm, s)); mp[nm] = P['path']; placed.add(no)
        clash(S, [(nm, sh) for nm, sh in items if nm.split('~')[0].rsplit('.', 1)[0] == S['path']], report, notes)
        for P in S['kids']:
            if P['code'] not in placed: report.append('部件 %s 零件 %s %s 没有放进三维' % (S['code'], P['code'], P['zh']))
        gap += W.get('span_y', 1000) + 400                              # 四个部件分开摆放(各自独立焊接、发货)
    RAW[code] = [] if root.get('fold_raw') else raw_blanks(code, root, lib, dxfs)   # 塔臂：原材料并到零件行，不单独建毛坯(工程师 12-12 更正)
    os.makedirs(R + '/src', exist_ok=True); os.makedirs(R + '/overrides', exist_ok=True)
    stp = '%s/src/%s_三维(按图建模).stp' % (R, code); write_step(items, stp)
    json.dump(mp, open(R + '/overrides/_map.json', 'w'), ensure_ascii=False, indent=0)
    json.dump({'parts': {no: round(volume(s) * 7.85e-6, 3) for no, s in cache.items()}, 'report': report}, open(R + '/work/tb_model.json', 'w'), ensure_ascii=False, indent=0)
    print(code, '实体', len(items), '零件种类', len(cache), 'STEP', os.path.basename(stp)); [print(' -', r) for r in report]
    draw_missing(code, root, cache)
    def norm(t):                                                        # 【待确认：原因】/句尾【待确认】 → 统一成“【待确认】说明”，问题清单才收得到
        out = []
        for seg in re.split(r'[；;]', t):
            m = re.search(r'【待确认[：:]?([^】]*)】', seg)
            if m:
                body = seg.replace(m.group(0), '').strip(' ，,'); out.append('【待确认】' + (m.group(1) + '：' if m.group(1) else '') + body)
            else: out.append(seg)
        return '；'.join(out)
    notes = {k: norm(v) for k, v in notes.items()}
    json.dump(notes, open(R + '/work/tb_notes.json', 'w'), ensure_ascii=False, indent=0)
    return stp, items

def draw_part(s, out, title, sub):
    """没有客户零件图的件：三维实体投影出工程图(主视/俯视/左视，第一角画法)，外形尺寸和孔径取自实体 → PDF"""
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    import proj3d as PJ
    matplotlib.rcParams['pdf.fonttype'] = 42; matplotlib.rcParams['font.sans-serif'] = ['PingFang SC', 'Heiti SC', 'Arial Unicode MS']
    V = {'主视图': PJ.hlr(s, (0, -1, 0), (0, 0, 1)), '俯视图': PJ.hlr(s, (0, 0, 1), (0, 1, 0)), '左视图': PJ.hlr(s, (-1, 0, 0), (0, 0, 1))}
    def ext(v):
        P = np.array([q for pl in v['vis'] + v['hid'] for q in pl]); return P.min(0), P.max(0)
    E = {k: ext(v) for k, v in V.items()}
    fw, fh = E['主视图'][1] - E['主视图'][0]; tw, th = E['俯视图'][1] - E['俯视图'][0]; sw, sh = E['左视图'][1] - E['左视图'][0]
    gap = max(fw, fh, th, sw) * 0.25 + 30
    org = {'主视图': np.array([0, 0]), '俯视图': np.array([0, -(fh / 2 + gap + th / 2)]), '左视图': np.array([fw / 2 + gap + sw / 2, 0])}   # 第一角：俯视在下、左视在右
    fig = plt.figure(figsize=(16.54, 11.69)); ax = fig.add_axes([0.05, 0.12, 0.9, 0.78]); ax.set_aspect('equal'); ax.axis('off')
    for k, v in V.items():
        c = (E[k][0] + E[k][1]) / 2; o = org[k] - c
        for pl in v['hid']: ax.plot(*zip(*[(x + o[0], y + o[1]) for x, y in pl]), color='0.45', lw=0.6, ls=(0, (4, 2)))
        for pl in v['vis'] + v['smooth']: ax.plot(*zip(*[(x + o[0], y + o[1]) for x, y in pl]), color='k', lw=1.0)
        lo, hi = E[k][0] + o, E[k][1] + o; d = gap * 0.28
        ax.annotate('', (lo[0], lo[1] - d), (hi[0], lo[1] - d), arrowprops=dict(arrowstyle='<->', lw=0.6)); ax.text((lo[0] + hi[0]) / 2, lo[1] - d - gap * 0.06, '%.1f' % (hi[0] - lo[0]), ha='center', va='top', fontsize=9)
        if k != '俯视图':
            ax.annotate('', (hi[0] + d, lo[1]), (hi[0] + d, hi[1]), arrowprops=dict(arrowstyle='<->', lw=0.6)); ax.text(hi[0] + d + gap * 0.05, (lo[1] + hi[1]) / 2, '%.1f' % (hi[1] - lo[1]), va='center', rotation=90, fontsize=9)
        ax.text((lo[0] + hi[0]) / 2, hi[1] + gap * 0.18, k, ha='center', fontsize=11)
    holes, _ = PJ.features(s); hd = sorted({round(h['r'] * 2, 1) for h in holes if h['sweep'] > 300})
    fig.text(0.05, 0.96, title, fontsize=15, va='top'); fig.text(0.05, 0.925, sub, fontsize=10, va='top', color='#333')
    fig.text(0.05, 0.05, '本图由三维模型投影生成(客户未提供该零件图)：视图为消隐投影，外形尺寸取自三维实体' + ('；孔/内径 Ø' + '、Ø'.join('%g' % d for d in hd) if hd else '') + '。未注公差按 IT12；第一角画法。', fontsize=9, color='#333')
    fig.savefig(out); plt.close(fig)

def draw_missing(code, root, cache):
    """生产图纸补齐：有客户零件图的 → 用零件图；都没有的 → 三维投影出图。写 out/prod 和 work/<代号>_prod.json"""
    R = '%s/projects/%s' % (RKM, code); PD = '%s/out/prod/%s' % (R, code); pf = '%s/work/%s_prod.json' % (R, code)
    import site_rules
    site_rules.verify(code, R, root)
    prod = json.load(open(pf)) if os.path.exists(pf) else {}; dw = '%s/out/drawing/%s' % (R, code); n1 = n2 = 0
    import shutil
    for S in root['kids']:
        for P in S['kids']:
            pn = '%s-%s-%s' % (code, S['code'], P['path'])
            if pn in prod: continue
            raw = P['kids'][0]; kind = {'plate': 'plate', 'tube': 'tube', 'pipe': 'pipe', 'bar': 'bar'}.get(raw['sec'], 'plate')
            if os.path.exists('%s/%s.pdf' % (dw, P['code'])):
                import sxdraw; sxdraw.own_copy('%s/%s.pdf' % (dw, P['code']), '%s/%s.pdf' % (PD, pn), code, S['code'], P['qty']); n1 += 1   # 一项目一号(工程师 12-12)
                site_rules.hook('tower_sheet', '%s/%s.pdf' % (PD, pn), code, P['code'], P['path'])
                prod[pn] = {'files': [{'f': pn, 'label': '零件图(客户原图)', 'qty': P['qty'], 'scale': '', 'size': '', 'cut': True, 'nodxf': True}], 'kind': kind, 'notes': ['客户零件图 %s 即生产用图' % P['code']], 'warn': [], 'src': '客户零件图', 'v': 1}
            elif P['code'] in cache:
                import sxdraw
                g = json.load(open(CFG + '/tb_parts.json')).get(P['code'], {})
                if g.get('type') == 'rtube' and sxdraw.available():          # 工厂车间图风格：截面 + 下料长度 + 孔位 + 轴测
                    sxdraw.tube_sheet(g, cache[P['code']], '%s/%s.pdf' % (PD, pn), dict(dno=P['code'], name='%s %s' % (P['zh'], P['name']), mat=raw['spec'].split(',')[-1], qty=P['qty'],
                                      used='%s塔臂%s子件用' % (code, S['code']), note=g.get('note')))
                    lab = '下料图(按三维出图)'
                else:
                    draw_part(cache[P['code']], '%s/%s.pdf' % (PD, pn), '%s  %s  %s' % (P['code'], P['zh'], P['name']), '%s %s  ×%g件/部件  所属部件 %s %s' % (raw['spec'].split(',')[-1], raw['zh'], P['qty'], S['code'], S['zh'])); lab = '三维投影工程图'
                n2 += 1
                if os.path.exists('%s/%s.pdf' % (PD, pn)): shutil.copy('%s/%s.pdf' % (PD, pn), '%s/%s.pdf' % (dw, P['code']))   # 通用件被省略的零件图：补进原图(工程师 12-12)
                prod[pn] = {'files': [{'f': pn, 'label': lab, 'qty': P['qty'], 'scale': '', 'size': 'A3', 'cut': True, 'nodxf': True}], 'kind': kind, 'notes': ['客户没有提供零件图，按部件图和三维实体出下料图'], 'warn': ['客户没有零件图，此图由系统出，请工程师核对'], 'src': '三维出图', 'v': 1}
    for S in root['kids']:                                             # 焊接部件：生产沿用客户焊接图(后面接焊后机加工图)，不出简易视图
        pn = '%s-%s-%s' % (code, S['code'], S['path'])
        if pn not in prod and os.path.exists('%s/%s.pdf' % (dw, S['code'])):
            import sxdraw; sxdraw.own_copy('%s/%s.pdf' % (dw, S['code']), '%s/%s.pdf' % (PD, pn), code, S['code'], S['qty'])
            prod[pn] = {'files': [{'f': pn, 'label': '焊接图(客户原图，含焊后机加工)', 'qty': S['qty'], 'scale': '', 'size': '', 'cut': False, 'nodxf': True}], 'kind': 'assembly', 'notes': ['生产沿用客户焊接图 %s' % S['code']], 'warn': [], 'src': '客户焊接图', 'v': 1}
    json.dump(prod, open(pf, 'w'), ensure_ascii=False, indent=0)
    print(code, '生产图纸补齐：客户零件图', n1, '三维投影出图', n2)

def publish(code, items, live=True):
    """实体 → 系统三维(mesh.bin/mesh.json/geo.json/inst.json，Y 朝上)，book 里有实体的件标 g=1，问题清单重算，复制到网站"""
    import subprocess, shutil
    from sx_mesh import tess
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code); W = '%s/web/d/%s' % (RKM, code)
    book = json.load(open(D + '/book.json')); nodes = {}
    def walk(o): nodes[o['p']] = o; [walk(k) for k in o.get('kids', [])]
    walk(book['tree'])
    pos_all, idx_all, parts, geo, inst = [], [], {}, {}, []; vo = io_ = 0; occn = {}
    for nm, s in items:
        path = nm.split('~')[0]; P, I = tess(s, 0.5)
        if not P: continue
        parts[nm] = [vo * 3, len(P), io_ * 3, len(I)]
        P = [(x, z, -y) for x, y, z in P]                                 # Z 朝上 → 查看器 Y 朝上
        pos_all.append(np.array(P, np.float32).ravel()); idx_all.append(np.array(I, np.uint32).ravel()); vo += len(P); io_ += len(I)
        # 精确实体：每个实体单独写 STEP(查看器坐标 Y 朝上)，网页「导出 STEP/IGES」用它拼装配(可在 SolidWorks 等 CAD 里编辑)，不用显示网格
        os.makedirs(D + '/stp', exist_ok=True)
        if live: os.makedirs(W + '/stp', exist_ok=True)
        T_ = gp_Trsf(); T_.SetValues(1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0)
        o_ = nodes.get(path) or {}; sf = 'stp/%s.step' % nm.replace('~', '_')
        write_step([('%s %s %s' % (path, o_.get('no') or '', o_.get('n') or ''), BRepBuilderAPI_Transform(s, T_, True).Shape())], '%s/%s' % (D, sf))
        if live: shutil.copy('%s/%s' % (D, sf), '%s/%s' % (W, sf))
        geo[nm] = [{'type': 'mesh', 'm': nm, 'step': '%s/%s' % (code, sf), 'profile': [[0, 0], [1, 0], [1, 1]], 'depth': 1, 'mat': 'steel', 'pos': [0, 0, 0], 'rot': [0, 0, 0]}]
        seg = path.split('.'); occ = '|'.join('%s#0' % '.'.join(seg[:j + 1]) for j in range(len(seg) - 1)) + ('|' if len(seg) > 1 else '') + '%s#%s' % (path, nm.split('~')[1])
        inst.append([nm, path, occ, [0, 0, 0], [0, 0, 0]])
        if path in nodes: nodes[path]['g'] = 1
    import sxdraw
    PD = '%s/out/prod/%s' % (R, code); T_ = gp_Trsf(); T_.SetValues(1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0)
    for key, path, s, dims, S, P, raw in RAW.get(code, []):
        Pm, Im = tess(s, 0.5)
        if not Pm: continue
        parts[key] = [vo * 3, len(Pm), io_ * 3, len(Im)]
        Pm = [(x, z, -y) for x, y, z in Pm]
        pos_all.append(np.array(Pm, np.float32).ravel()); idx_all.append(np.array(Im, np.uint32).ravel()); vo += len(Pm); io_ += len(Im)
        sf = 'stp/%s.step' % key; o_ = nodes.get(path) or {}
        write_step([('%s %s %s' % (path, P['code'] + ' 下料', o_.get('n') or raw.get('name') or ''), BRepBuilderAPI_Transform(s, T_, True).Shape())], '%s/%s' % (D, sf))
        if live: shutil.copy('%s/%s' % (D, sf), '%s/%s' % (W, sf))
        geo[key] = [{'type': 'mesh', 'm': key, 'step': '%s/%s' % (code, sf), 'profile': [[0, 0], [1, 0], [1, 1]], 'depth': 1, 'mat': 'steel', 'pos': [0, 0, 0], 'rot': [0, 0, 0]}]
        if path in nodes:
            o = nodes[path]; o['pn'] = key; o['g'] = 1; o['ms'] = '下料毛坯'
            if dims['kind'] in ('pipe', 'bar'):                         # 锯床下料图：把零件图上“用 Ø90*15 原材料，下料长度 86”画出来
                pn = '%s-%s-%s' % (code, S['code'], path)
                fin = lib_len = (json.load(open(CFG + '/tb_parts.json')).get(P['code'], {}) or {}).get('L')
                note = '锯床下料：%s，下料长度 %g%s；材质 %s' % ('Ø%g×%g 管料' % (dims['od'], dims['wall']) if dims['kind'] == 'pipe' else 'Ø%g 圆钢' % dims['d'], dims['L'],
                                                          ('(成品长 %g，两端留车削余量)' % fin) if fin and abs(fin - dims['L']) > 0.05 else '', raw['spec'].split(',')[-1])
                sxdraw.stock_sheet(dims['kind'], dims, s, '%s/%s.pdf' % (PD, pn), dict(dno=P['code'] + '-M', name='%s 下料毛坯' % P['zh'], mat=raw['spec'].split(',')[-1], qty=P['qty'],
                                   used='%s塔臂%s子件用' % (code, S['code']), note=note))
                o['prod'] = {'files': [{'f': pn, 'label': '锯床下料图', 'qty': P['qty'], 'scale': '', 'size': 'A3', 'cut': True, 'nodxf': True}], 'kind': 'bar', 'notes': [note], 'warn': [], 'src': '零件图下料文字', 'v': 1}
                pf_ = '%s/work/%s_prod.json' % (R, code); pj_ = json.load(open(pf_)) if os.path.exists(pf_) else {}
                pj_[pn] = o['prod']; json.dump(pj_, open(pf_, 'w'), ensure_ascii=False, indent=0)
    nf = R + '/work/tb_notes.json'
    for path, t in (json.load(open(nf)) if os.path.exists(nf) else {}).items():
        if path in nodes: nodes[path]['mnote'] = t
    pos = np.concatenate(pos_all); idx = np.concatenate(idx_all)
    with open(D + '/mesh.bin', 'wb') as f: f.write(pos.tobytes()); f.write(idx.tobytes())
    json.dump({'v': 1, 'posBytes': pos.nbytes, 'parts': parts}, open(D + '/mesh.json', 'w'))
    P3 = pos.reshape(-1, 3); asm_v = np.concatenate([P3[v0 // 3:v0 // 3 + nv] for k, (v0, nv, _, _) in parts.items() if not k.startswith('RAW-')])   # 外形只算装配里的实体(毛坯不在装配里)
    lo, hi = asm_v.min(0).tolist(), asm_v.max(0).tolist()
    json.dump(geo, open(D + '/geo.json', 'w'), separators=(',', ':'))
    json.dump({'v': 1, 'mode': 'asm', 'bbox': [lo, hi], 'inst': inst, 'loc': {}}, open(D + '/inst.json', 'w'), separators=(',', ':'))
    for o in nodes.values():                                             # 部件：下面的零件都有实体 → 部件也算有
        if o.get('kids') and all(nodes[k['p']].get('g') for k in o['kids'] if k.get('k') == 'part'): o['g'] = o.get('g') or (1 if o['p'] else None)
    json.dump(book, open(D + '/book.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    subprocess.run([sys.executable, HERE + '/gen_issues.py', code], cwd=HERE, env=dict(os.environ, RK_ROOT=R), check=True, capture_output=True)
    if not live: return
    for f in ('mesh.bin', 'mesh.json', 'geo.json', 'inst.json', 'book.json', 'issues.json'): shutil.copy('%s/%s' % (D, f), '%s/%s' % (W, f))
    print(code, '三维', len(inst), '个实体', '三角形', io_, '外形', [round(h - l) for l, h in zip(lo, hi)])

if __name__ == '__main__':
    stp, items = main(sys.argv[1])
    if '--no-publish' not in sys.argv: publish(sys.argv[1], items)
