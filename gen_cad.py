"""把三维模型导出成真正的 CAD 实体：web/d/<项目>/cad/<BOM序号|root>.step / .igs（Z 轴向上，单位 mm，零件带 BOM序号+图号+名称）。
用法: /root/rkcq/bin/python gen_cad.py [项目...]"""
import json, math, os, re, sys
from OCP.gp import gp_Pnt, gp_Trsf, gp_Circ, gp_Ax2, gp_Dir, gp_Vec
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.TopLoc import TopLoc_Location
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.TDataStd import TDataStd_Name
from OCP.STEPCAFControl import STEPCAFControl_Writer
try:
    from OCP.IGESCAFControl import IGESCAFControl_Writer
except ImportError:
    IGESCAFControl_Writer = None
try:
    from OCP.IGESControl import IGESControl_Writer
except ImportError:
    IGESControl_Writer = None
from OCP.STEPControl import STEPControl_AsIs
from OCP.Interface import Interface_Static
from OCP.IFSelect import IFSelect_RetDone
W = os.environ.get('RK_D', '/root/rk/mes/web/d')
def R(rot):
    rx, ry, rz = [math.radians(a) for a in (rot or [0, 0, 0])]
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    X = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]; Y = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]; Z = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    mm = lambda A, B: [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mm(mm(X, Y), Z)
def trsf(rot, pos):
    m = R(rot); t = gp_Trsf(); t.SetValues(m[0][0], m[0][1], m[0][2], pos[0], m[1][0], m[1][1], m[1][2], pos[1], m[2][0], m[2][1], m[2][2], pos[2]); return t
def wire_poly(pts):
    pts = [p for i, p in enumerate(pts) if i == 0 or abs(p[0] - pts[i - 1][0]) > 1e-3 or abs(p[1] - pts[i - 1][1]) > 1e-3]
    while len(pts) > 3 and abs(pts[-1][0] - pts[0][0]) < 1e-3 and abs(pts[-1][1] - pts[0][1]) < 1e-3: pts = pts[:-1]
    mp = BRepBuilderAPI_MakePolygon(); last = None
    for p in pts:
        if last and abs(p[0] - last[0]) < 1e-4 and abs(p[1] - last[1]) < 1e-4: continue
        mp.Add(gp_Pnt(p[0], p[1], 0)); last = p
    mp.Close(); return mp.Wire()
def as_circle(pts):
    if len(pts) < 16: return None
    cx = sum(p[0] for p in pts) / len(pts); cy = sum(p[1] for p in pts) / len(pts); rs = [math.hypot(p[0] - cx, p[1] - cy) for p in pts]; m = sum(rs) / len(rs)
    return (cx, cy, m) if m > 0 and (max(rs) - min(rs)) / m < 0.012 else None
def wire_any(pts, inner=False):
    c = as_circle(pts)
    if c: return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(c[0], c[1], 0), gp_Dir(0, 0, -1 if inner else 1)), c[2])).Edge()).Wire()
    return wire_poly(pts[::-1] if inner else pts)
_stepc = {}
def solid(s):
    if s.get('type') == 'mesh' and s.get('step'):          # v4：零件自己的精确实体
        f = '%s/%s' % (W, s['step']); f = (f, os.path.getmtime(f))          # 文件更新后缓存失效
        if f not in _stepc:
            from OCP.STEPControl import STEPControl_Reader
            rd = STEPControl_Reader(); rd.ReadFile(f[0]); rd.TransferRoots(); _stepc[f] = rd.OneShape()
        return BRepBuilderAPI_Transform(_stepc[f], trsf(s.get('rot'), s.get('pos') or [0, 0, 0]), True).Shape()
    from OCP.ShapeFix import ShapeFix_Face
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.TopTools import TopTools_ListOfShape
    d = max(float(s.get('depth') or 1), 0.3)
    def prism(w, z0, h):
        fx = ShapeFix_Face(BRepBuilderAPI_MakeFace(w).Face()); fx.FixOrientation(); fx.Perform()
        sh = BRepPrimAPI_MakePrism(fx.Face(), gp_Vec(0, 0, h)).Shape()
        if z0: tt = gp_Trsf(); tt.SetTranslation(gp_Vec(0, 0, z0)); sh = BRepBuilderAPI_Transform(sh, tt, True).Shape()
        return sh
    body = prism(wire_any(s['profile']), 0, d); tools = TopTools_ListOfShape()
    for h in s.get('holes') or []:
        try:
            if h.get('r'): w = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(h['c'][0], h['c'][1], 0), gp_Dir(0, 0, 1)), h['r'])).Edge()).Wire()
            elif h.get('w'): w = wire_poly([[h['x'], h['y']], [h['x'] + h['w'], h['y']], [h['x'] + h['w'], h['y'] + h['h']], [h['x'], h['y'] + h['h']]])
            elif h.get('pts'): w = wire_any(h['pts'])
            else: continue
            tools.Append(prism(w, -1, d + 2))
        except Exception as e: print('  孔失败', e)
    if tools.Size():
        args = TopTools_ListOfShape(); args.Append(body); c = BRepAlgoAPI_Cut(); c.SetArguments(args); c.SetTools(tools); c.Build()
        if c.IsDone(): body = c.Shape()
    return BRepBuilderAPI_Transform(body, trsf(s.get('rot'), s.get('pos') or [0, 0, 0]), True).Shape()
ZUP = trsf([90, 0, 0], [0, 0, 0])
_cache = {}
def load(code):
    f = '%s/%s/inst.json' % (W, code); mt = os.path.getmtime(f)
    c = _cache.get(code)
    if c and c['mt'] == mt: return c
    book = json.load(open('%s/%s/book.json' % (W, code))); geo = json.load(open('%s/%s/geo.json' % (W, code))); J_ = json.load(open(f)); ins = J_['inst']
    # 上级没摆、按自己装配图出的局部装配（gen_book 的 loc）：整机导出不用，点到该部件时才用
    loc = [a for arr in (J_.get('loc') or {}).values() for a in arr]
    nodes = {}
    def walk(o):
        nodes[o['p']] = o; [walk(k) for k in o.get('kids', [])]
    walk(book['tree']); c = _cache[code] = {'mt': mt, 'book': book, 'geo': geo, 'ins': ins, 'loc': loc, 'nodes': nodes, 'proto': {}}; return c
def step_ascii(f):
    """STEP 文件必须是纯 ASCII(ISO 10303-21)：中文名等按标准写成 \\X2\\XXXX\\X0\\。
    OCC 直接写 UTF-8，新版 SolidWorks 能读，老版本(2020 以下)读到非 ASCII 字符会打不开"""
    t = open(f, 'rb').read().decode('utf-8', 'replace')
    enc = lambda m: '\\X2\\' + ''.join('%04X' % ord(c) for c in m.group(0)) + '\\X0\\'
    t = re.sub(r'[^\x00-\x7f]+', enc, t)
    open(f, 'w', encoding='ascii', newline='').write(t)

def make(code, p, out):
    """生成 out.step 和 out.igs；返回 False 表示这一项没有实体"""
    c = load(code); geo, ins, nodes, proto = c['geo'], c['ins'], c['nodes'], c['proto']; o = nodes.get(p)
    if o is None: return False
    def part(key):
        if key not in proto and not key.startswith('OV:'):
            shs = []
            for s in geo.get(key, []):
                try: shs.append(solid(s))
                except Exception as e: print('  实体失败', key, e)
            if len(shs) == 1: proto[key] = shs[0]
            else:
                cc = TopoDS_Compound(); b = BRep_Builder(); b.MakeCompound(cc); [b.Add(cc, x) for x in shs]; proto[key] = cc
        return proto[key]
    def name(q):
        n = nodes.get(q) or {}; return ('%s %s %s' % (q or '总装', n.get('no') or '', n.get('n') or '')).replace('  ', ' ').strip()
    def occ_of(oc, q):
        e = oc.split('|') if oc else []
        for i, x in enumerate(e):
            if x.split('#')[0] == q: return '|'.join(e[:i + 1])
        return ''
    if p == '': sel = ins
    else:
        has = [a for a in ins if a[1] == p or a[1].startswith(p + '.')] or [a for a in c.get('loc', []) if a[1] == p or a[1].startswith(p + '.')]
        if has: pre = occ_of(has[0][2], p); sel = [a for a in has if not pre or a[2] == pre or a[2].startswith(pre + '|')] or has
        elif o.get('g'): sel = [[o['pn'], p, '', [0, 0, 0], [0, 0, 0]]]
        else: return False
    ovd = os.path.expanduser('~/AI生产系统/overrides/%s' % code); ovs = {}
    for pp_ in (os.listdir(ovd) if os.path.isdir(ovd) else []):
        mf = '%s/%s/meta.json' % (ovd, pp_)
        if os.path.exists(mf):
            m = json.load(open(mf))
            if m.get('xf') and m['fmt'] in ('step', 'stp', 'igs', 'iges', 'stl'): ovs[pp_] = ('%s/%s/orig.%s' % (ovd, pp_, m['fmt']), m)
    def ov_shape(pp):
        src, m = ovs[pp]; key = 'OV:' + pp + ':' + str(m['ts'])
        if key not in proto:
            if m['fmt'] == 'stl':
                from OCP.StlAPI import StlAPI_Reader
                from OCP.TopoDS import TopoDS_Shape
                sh = TopoDS_Shape(); StlAPI_Reader().Read(sh, src)
            else:
                from OCP.STEPControl import STEPControl_Reader
                from OCP.IGESControl import IGESControl_Reader
                rd = STEPControl_Reader() if m['fmt'] in ('step', 'stp') else IGESControl_Reader(); rd.ReadFile(src); rd.TransferRoots(); sh = rd.OneShape()
            e = m['xf']; t = gp_Trsf(); t.SetValues(e[0], e[4], e[8], e[12], e[1], e[5], e[9], e[13], e[2], e[6], e[10], e[14])
            proto[key] = BRepBuilderAPI_Transform(sh, t, True).Shape()
        return key
    items = [((ov_shape(pp) if pp in ovs else k), pp, ZUP.Multiplied(trsf(r, t))) for k, pp, oc, t, r in sel if k in geo]
    if not items: return False
    doc = TDocStd_Document(TCollection_ExtendedString('MDTV-XCAF')); st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root = st.NewShape(); TDataStd_Name.Set_s(root, TCollection_ExtendedString(name(p), True)); labs = {}
    for key, pp, t in items:
        if key not in labs:
            lb = st.AddShape(part(key), False); TDataStd_Name.Set_s(lb, TCollection_ExtendedString(name(pp), True)); labs[key] = lb
        cl = st.AddComponent(root, labs[key], TopLoc_Location(t)); TDataStd_Name.Set_s(cl, TCollection_ExtendedString(name(pp), True))
    st.UpdateAssemblies()
    for sch, ext in (('AP214IS', '.step'), ('AP203', '.step203')):      # AP203：SolidWorks 2020 以下等老版本 CAD 用
        Interface_Static.SetCVal_s('write.step.schema', sch); Interface_Static.SetCVal_s('write.step.unit', 'MM')   # 先设格式再建写出器，否则不生效
        w = STEPCAFControl_Writer(); w.SetNameMode(True)
        w.Transfer(doc, STEPControl_AsIs); w.Write(out + ext); step_ascii(out + ext)
    Interface_Static.SetCVal_s('write.step.schema', 'AP214IS')
    try:
        if IGESCAFControl_Writer: g = IGESCAFControl_Writer(); g.Transfer(doc); g.Write(out + '.igs')
        elif IGESControl_Writer:
            cc = TopoDS_Compound(); bb = BRep_Builder(); bb.MakeCompound(cc)
            for key, pp, t in items: bb.Add(cc, part(key).Moved(TopLoc_Location(t)))
            g = IGESControl_Writer('MM', 1); g.AddShape(cc); g.ComputeModel(); g.Write(out + '.igs')
    except Exception as e: print('  IGES 失败', out, e)
    return True
if __name__ == '__main__':
    import time
    code, p = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else '')
    t0 = time.time(); print(make(code, p, '/tmp/cadtest_%s_%s' % (code, p or 'root')), '%.1fs' % (time.time() - t0))
