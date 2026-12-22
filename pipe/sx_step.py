"""AI生产系统 · 客户三维(STEP) → 平板件下料几何（写 projects/<代号>/overrides/<零件号>.json，sx_dxf.py 优先用）
python3 sx_step.py <项目代号> <stp>
- 按 板厚 + 外形尺寸 把三维零件对到 BOM 钢板行
- 平板件：取最大平面投影 → 外轮廓 + 孔/缺口（精确）
- 折弯件：外形用 BOM 下料尺寸，主面上的孔按主面位置放入，标「折弯件：展开/折弯线待核」"""
import os, sys, json, math
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE); import sxbom
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.TDF import TDF_LabelSequence, TDF_Label
from OCP.TDataStd import TDataStd_Name
from OCP.TopLoc import TopLoc_Location
from OCP.Bnd import Bnd_OBB
from OCP.BRepBndLib import BRepBndLib
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE, TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Circle, GeomAbs_Line
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
def solids(path):
    from OCP.IFSelect import IFSelect_RetDone
    if not os.path.isfile(path):
        raise ValueError('缺少 STEP 源文件，不能核实下料几何 '+os.path.basename(path))
    doc = TDocStd_Document(TCollection_ExtendedString('d'))
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    if r.ReadFile(str(path)) != IFSelect_RetDone or not r.Transfer(doc):
        raise ValueError('STEP 读取失败，不能核实下料几何 '+os.path.basename(path))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()); out = []
    def nm(l):
        a = TDataStd_Name(); return a.Get().ToExtString() if l.FindAttribute(TDataStd_Name.GetID_s(), a) else ''
    def walk(l, loc):
        if st.IsAssembly_s(l):
            cs = TDF_LabelSequence(); st.GetComponents_s(l, cs)
            for i in range(1, cs.Length() + 1):
                c = cs.Value(i); ref = TDF_Label(); st.GetReferredShape_s(c, ref); walk(ref, loc.Multiplied(st.GetLocation_s(c)))
            return
        out.append((nm(l), st.GetShape_s(l).Moved(loc)))
    fr = TDF_LabelSequence(); st.GetFreeShapes(fr)
    for i in range(1, fr.Length() + 1): walk(fr.Value(i), TopLoc_Location())
    return out
def obb(s):
    b = Bnd_OBB(); BRepBndLib.AddOBB_s(s, b, True, True, True)
    return sorted([2 * b.XHSize(), 2 * b.YHSize(), 2 * b.ZHSize()], reverse=True)
def faces(s):
    e = TopExp_Explorer(s, TopAbs_FACE)
    while e.More(): yield TopoDS.Face_s(e.Current()); e.Next()
def area(f):
    g = GProp_GProps(); BRepGProp.SurfaceProperties_s(f, g); return g.Mass()
def face_2d(f):
    """平面 → 2D：外轮廓线段、圆孔、其它内轮廓线段（面自身坐标系）"""
    sa = BRepAdaptor_Surface(f); pl = sa.Plane(); ax = pl.Position(); o = ax.Location(); X = ax.XDirection(); Y = ax.YDirection()
    P = lambda p: ((p.X() - o.X()) * X.X() + (p.Y() - o.Y()) * X.Y() + (p.Z() - o.Z()) * X.Z(), (p.X() - o.X()) * Y.X() + (p.Y() - o.Y()) * Y.Y() + (p.Z() - o.Z()) * Y.Z())
    outer = BRepTools.OuterWire_s(f); segs, circles = [], []
    w = TopExp_Explorer(f, TopAbs_WIRE)
    while w.More():
        wire = TopoDS.Wire_s(w.Current()); is_outer = wire.IsSame(outer)
        es = []; ee = TopExp_Explorer(wire, TopAbs_EDGE)
        while ee.More(): es.append(TopoDS.Edge_s(ee.Current())); ee.Next()
        if not is_outer and len(es) <= 2:
            c = BRepAdaptor_Curve(es[0])
            if c.GetType() == GeomAbs_Circle:
                ci = c.Circle(); circles.append((P(ci.Location()), ci.Radius())); w.Next(); continue
        for e in es:
            c = BRepAdaptor_Curve(e)
            if c.GetType() == GeomAbs_Line: pts = [P(c.Value(c.FirstParameter())), P(c.Value(c.LastParameter()))]
            else:
                d = GCPnts_QuasiUniformDeflection(c, 0.2); pts = [P(d.Value(i)) for i in range(1, d.NbPoints() + 1)]
            for i in range(len(pts) - 1): segs.append((pts[i], pts[i + 1]))
        w.Next()
    return segs, circles
def main(code, stp):
    R = '%s/projects/%s' % (RKM, code); root = json.load(open('%s/work/%s.json' % (R, code)))['root']
    import site_rules
    signed = site_rules.verify(code,R,root).get('approved',{})
    pays = json.load(open('%s/work/%s_payloads.json' % (R, code))); pn_of = {r['part_no'].split('-', 2)[-1]: r['part_no'] for p in pays for r in p['parts']}
    plates = [(par, k) for par, k, q, nm in sxbom.plate_list(root)]
    sol = {}
    for name, s in solids(stp):
        if name not in sol: sol[name] = (s, obb(s))
    os.makedirs(R + '/overrides', exist_ok=True); used = set(); n = 0
    assign = {}; info = {}
    for name, (s, d) in sol.items():
        fs = sorted(faces(s), key=area, reverse=True)
        if not fs or BRepAdaptor_Surface(fs[0]).GetType() != GeomAbs_Plane: continue
        vol = GProp_GProps(); BRepGProp.VolumeProperties_s(s, vol); info[name] = (vol.Mass(), sum(area(f) for f in fs) / 2)
    for phase in ('flat', 'bent'):
        pairs = []
        for par, k in plates:
            if k['path'] in assign: continue
            t, L, W = k['H'], k['L'], k['W']
            for name, (s, d) in sol.items():
                if name in used or name not in info: continue
                flat = abs(d[2] - t) < 0.6; V, A = info[name]
                size = (abs(d[0] - max(L, W)) + abs(d[1] - min(L, W))) / (L + W)
                if phase == 'flat':
                    if not flat or size > 0.03: continue
                    pairs.append((size, k['path'], name, 'flat'))
                else:
                    if flat or d[2] < t + 1 or A <= 0 or abs(V / A - t) > 0.5: continue
                    err = abs(V - L * W * t) / (L * W * t)
                    if not (err <= 0.12 or (size <= 0.15 and err <= 0.45)): continue
                    pairs.append((size + err * 0.3, k['path'], name, 'bent'))
        for sc, path, name, kind in sorted(pairs):
            if path in assign or name in used: continue
            assign[path] = (sc, name, kind); used.add(name)
    for par, k in plates:
        if k['path'] not in assign: continue
        t, L, W = k['H'], k['L'], k['W']; best = assign[k['path']]
        _, name, kind = best; s = sol[name][0]
        f0 = max(faces(s), key=lambda f: area(f) if BRepAdaptor_Surface(f).GetType() == GeomAbs_Plane else 0)
        segs, circles = face_2d(f0)
        if kind == 'bent':                 # 外形 = BOM 下料尺寸，主面孔居中放置
            xs = [p[0] for sg in segs for p in sg]; ys = [p[1] for sg in segs for p in sg]
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2; fw, fh = max(xs) - min(xs), max(ys) - min(ys)
            BL, BW = (max(L, W), min(L, W)) if fw >= fh else (min(L, W), max(L, W))
            rect = [(cx - BL / 2, cy - BW / 2), (cx + BL / 2, cy - BW / 2), (cx + BL / 2, cy + BW / 2), (cx - BL / 2, cy + BW / 2)]
            bends = [((min(xs), cy - BW / 2), (min(xs), cy + BW / 2)), ((max(xs), cy - BW / 2), (max(xs), cy + BW / 2)), ((cx - BL / 2, min(ys)), (cx + BL / 2, min(ys))), ((cx - BL / 2, max(ys)), (cx + BL / 2, max(ys)))]
            bends = [b for b in bends if abs(b[0][0] - b[1][0]) < 1 and abs(b[0][0] - (cx - BL / 2)) > 2 and abs(b[0][0] - (cx + BL / 2)) > 2 or abs(b[0][1] - b[1][1]) < 1 and abs(b[0][1] - (cy - BW / 2)) > 2 and abs(b[0][1] - (cy + BW / 2)) > 2]
            g = dict(segs=[(rect[i], rect[(i + 1) % 4]) for i in range(4)], circles=circles, bends=bends, src=name, pending_flat=True,
                     flag='折弯件：外形取 BOM 下料尺寸、孔取三维主面(居中)，展开尺寸和折弯线待核')
        else: g = dict(segs=segs, circles=circles, bends=[], src=name, flag='')
        pn = pn_of.get(k['path'])
        of = '%s/overrides/%s.json' % (R, pn)
        if 'overrides/'+pn+'.json' in signed: continue
        if os.path.exists(of) and json.load(open(of)).get('src', '').startswith('原图'): continue   # 人工按原图提取过(V 类)的不覆盖
        json.dump(g, open(of, 'w')); n += 1
        print(k['path'], 't%g' % t, '%dx%d' % (L, W), '←', name, kind, 'holes', len(circles))
    if 'overrides/_map.json' not in signed:
        json.dump({v[1]: k for k, v in assign.items()}, open(R + '/overrides/_map.json', 'w'))
    print('三维提取', n, '/', len(plates))
if __name__ == '__main__': main(*sys.argv[1:3])
