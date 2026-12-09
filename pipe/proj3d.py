"""AI生产系统 · 三维投影出图(原型)：零件视图不再由 2D 下料图推算，而是由三维实体精确消隐投影生成
来源：客户 STEP(优先，以客户资料为准) → 按 BOM 件号取实体；视图用 OpenCascade HLR(可见线/切线(折弯 R 过渡线)/隐藏线)
用法: python3 proj3d.py <代号> <件号> [out.png]"""
import os, sys, json, math
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
import numpy as np
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir, gp_Trsf, gp_Ax3
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Line
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

def faces(s):
    e = TopExp_Explorer(s, TopAbs_FACE); out = []
    while e.More(): out.append(TopoDS.Face_s(e.Current())); e.Next()
    return out
def farea(f): g = GProp_GProps(); BRepGProp.SurfaceProperties_s(f, g); return g.Mass()

def part_frame(s):
    """钣金件坐标系：Z = 最大平面的法向(板厚方向)，X = 主面内最长方向(PCA)，原点 = 包围盒角"""
    fs = [(farea(f), f) for f in faces(s)]
    pl = [(a, f) for a, f in fs if BRepAdaptor_Surface(f).GetType() == GeomAbs_Plane]
    a, f = max(pl, key=lambda q: q[0]); ax = BRepAdaptor_Surface(f).Plane().Axis().Direction(); Z = np.array([ax.X(), ax.Y(), ax.Z()])
    pts = []
    e = TopExp_Explorer(s, TopAbs_EDGE)
    while e.More():
        c = BRepAdaptor_Curve(TopoDS.Edge_s(e.Current()))
        for k in range(5):
            p = c.Value(c.FirstParameter() + (c.LastParameter() - c.FirstParameter()) * k / 4); pts.append([p.X(), p.Y(), p.Z()])
        e.Next()
    P = np.array(pts); P2 = P - np.outer(P @ Z, Z)
    C = np.cov((P2 - P2.mean(0)).T); w, v = np.linalg.eigh(C); X = v[:, -1]; X = X - (X @ Z) * Z; X /= np.linalg.norm(X); Y = np.cross(Z, X)
    return X, Y, Z, P

def to_local(s):
    X, Y, Z, P = part_frame(s)
    T = gp_Trsf(); T.SetTransformation(gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(*Z), gp_Dir(*X)))   # 世界 → 零件坐标
    s2 = BRepBuilderAPI_Transform(s, T, True).Shape()
    return s2

def edges_of(shape, defl=0.05):
    out = []
    if shape is None or shape.IsNull(): return out
    e = TopExp_Explorer(shape, TopAbs_EDGE)
    while e.More():
        ed = TopoDS.Edge_s(e.Current()); c = BRepAdaptor_Curve(ed)
        if c.GetType() == GeomAbs_Line:
            a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter()); out.append([(a.X(), a.Y()), (b.X(), b.Y())])
        else:
            d = GCPnts_QuasiUniformDeflection(c, defl)
            if d.IsDone(): out.append([(d.Value(i).X(), d.Value(i).Y()) for i in range(1, d.NbPoints() + 1)])
        e.Next()
    return out

def hlr(s, eye, up):
    """eye：视线方向(从物体指向观察者)；up：图纸上方方向 → {'vis','smooth','outline','hid'} 各为折线列表(视图 2D 坐标)"""
    algo = HLRBRep_Algo(); algo.Add(s)
    xd = np.cross(up, eye)
    ax = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*eye), gp_Dir(*xd))
    algo.Projector(HLRAlgo_Projector(ax)); algo.Update(); algo.Hide()
    h = HLRBRep_HLRToShape(algo)
    return dict(vis=edges_of(h.VCompound()) + edges_of(h.OutLineVCompound()), smooth=edges_of(h.Rg1LineVCompound()), hid=edges_of(h.HCompound()) + edges_of(h.OutLineHCompound()))

def features(s):
    """精确特征：圆柱面 → 孔(轴向、半径、位置)或折弯(R、角度)"""
    holes, bends = [], []
    for f in faces(s):
        sa = BRepAdaptor_Surface(f)
        if sa.GetType() != GeomAbs_Cylinder: continue
        cy = sa.Cylinder(); a = cy.Axis(); sp = sa.LastUParameter() - sa.FirstUParameter()
        rec = dict(r=round(cy.Radius(), 2), axis=[round(a.Direction().X(), 3), round(a.Direction().Y(), 3), round(a.Direction().Z(), 3)], p=[round(a.Location().X(), 2), round(a.Location().Y(), 2), round(a.Location().Z(), 2)], sweep=round(math.degrees(sp), 1))
        (holes if sp > math.pi + 0.01 or abs(a.Direction().Z()) > 0.99 else bends).append(rec)
    return holes, bends

if __name__ == '__main__':
    import cust3d
    code, path = sys.argv[1], sys.argv[2]
    R = '%s/projects/%s' % (RKM, code); cmp_ = json.load(open(R + '/cust3d/compare.json'))
    it = next(i for i in cmp_['items'] if i['path'] == path); name = it['cust']
    stp = [f for f in os.listdir(R + '/cust3d') if f.lower().endswith(('.stp', '.step'))][0]
    inst = cust3d.split(cust3d.solids(R + '/cust3d/' + stp)); s = next(sh for n, sh in inst if n == name)
    s = to_local(s)
    holes, bends = features(s)
    print(name, 'holes', len(holes), 'bend faces', len(bends), sorted(set(b['r'] for b in bends)))
    views = {'top': hlr(s, (0, 0, 1), (0, 1, 0)), 'front': hlr(s, (0, -1, 0), (0, 0, 1)), 'side': hlr(s, (1, 0, 0), (0, 0, 1))}
    json.dump(dict(name=name, holes=holes, bends=bends, views=views), open('/tmp/r10d/proj_%s.json' % path, 'w'))
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    fig, axs = plt.subplots(1, 3, figsize=(18, 6))
    for ax, (k, v) in zip(axs, views.items()):
        for pl in v['hid']: ax.plot(*zip(*pl), color='0.6', lw=0.5, ls='--')
        for pl in v['smooth']: ax.plot(*zip(*pl), color='g', lw=0.6)
        for pl in v['vis']: ax.plot(*zip(*pl), color='k', lw=1)
        ax.set_aspect('equal'); ax.set_title(k)
    fig.savefig(sys.argv[3] if len(sys.argv) > 3 else '/tmp/r10d/proj.png', dpi=90)
