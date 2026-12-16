"""AI生产系统 · 给只有显示网格的三维零件补精确实体(STEP)，网页「导出 STEP/IGES」拼装配用 —— 设计师要在 SolidWorks 里改
用法: cadenv/bin/python3 geo_step.py <项目代号> [stp]     (asm3d / sx_mesh 生成三维后自动调用)
来源(都不改显示网格，只补实体)：
  客户整机 STEP 的零件(sx_mesh: 名称~序号)  → 原样取 STEP 里的实体
  条钢/单根管/圆环(asm3d 'pr:'，asm.json 参数) → 按参数建实体
  管束('tb:')                               → 从网格取每根管的起止圆心和内外径，逐根建空心管
  型材(bx:) / 盖板(pl:, 下料 DXF 拉伸)        → 按 mesh_extra.json 参数建
坐标：asm.json / 客户 STEP 是 Z 朝上，网页是 Y 朝上；实体按网页坐标存，gen_cad 导出时再转回 Z 朝上"""
import os, sys, json, glob, math
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2, gp_Vec, gp_Trsf, gp_Pln, gp_Circ
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism, BRepPrimAPI_MakeHalfSpace
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE

def V2W():                                                    # Z 朝上 → 网页 Y 朝上 (x, y, z) → (x, z, -y)
    T = gp_Trsf(); T.SetValues(1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0); return T
def tf(s, T): return BRepBuilderAPI_Transform(s, T, True).Shape()
def P(v): return gp_Pnt(*map(float, v))
def D(v): return gp_Dir(*map(float, v))
def compound(shs):
    c = TopoDS_Compound(); b = BRep_Builder(); b.MakeCompound(c); [b.Add(c, x) for x in shs]; return c
def has_faces(s): return TopExp_Explorer(s, TopAbs_FACE).More()

def hollow(c0, c1, ro, ri):
    """空心管：c0→c1，外半径 ro，内半径 ri"""
    c0 = np.array(c0, float); c1 = np.array(c1, float); L = np.linalg.norm(c1 - c0); d = (c1 - c0) / L
    o = BRepPrimAPI_MakeCylinder(gp_Ax2(P(c0), D(d)), ro, L).Shape()
    return BRepAlgoAPI_Cut(o, BRepPrimAPI_MakeCylinder(gp_Ax2(P(c0 - d), D(d)), ri, L + 2).Shape()).Shape() if ri > 0 else o

def halfspace_cut(s, q, n, keep):
    """用过 q、法向 n 的平面切掉不含 keep 点的一侧"""
    f = BRepBuilderAPI_MakeFace(gp_Pln(P(q), D(n)), -1e4, 1e4, -1e4, 1e4).Face()
    away = np.array(q, float) - (np.array(keep, float) - np.array(q, float))
    return BRepAlgoAPI_Cut(s, BRepPrimAPI_MakeHalfSpace(f, P(away)).Solid()).Shape()

def prim_solid(it):
    """asm3d.prim_mesh 的精确版(Z 朝上)：bar 条钢 / tube 单根管(可斜切端面) / ring 圆环带"""
    AX = {'+X': (1, 0, 0), '-X': (-1, 0, 0), '+Y': (0, 1, 0), '-Y': (0, -1, 0), '+Z': (0, 0, 1), '-Z': (0, 0, -1)}
    if 'bar' in it:
        b = it['bar']; p0 = np.array(b['p0'], float); p1 = np.array(b['p1'], float); L = np.linalg.norm(p1 - p0); d = (p1 - p0) / L
        up = np.array(b.get('up', [0, 0, 1]), float); u = up - d * (up @ d); u /= np.linalg.norm(u); v = np.cross(d, u)
        return BRepPrimAPI_MakeBox(gp_Ax2(P(p0 - u * b['w'] / 2 - v * b['h'] / 2), D(d), D(u)), b['w'], b['h'], L).Shape()
    if 'tube' in it:
        t = it['tube']; p0 = np.array(t['p0'], float); p1 = np.array(t['p1'], float); d = (p1 - p0) / np.linalg.norm(p1 - p0)
        ro = t['od'] / 2; ri = max(ro - t.get('wall', 1.0), ro * 0.5); cut = t.get('cut'); ext = 2 * t['od'] if cut else 0
        s = hollow(p0 - d * ext, p1 + d * ext, ro, ri)
        if cut:
            mid = (p0 + p1) / 2
            for q, n, e in ((p0, cut[0], -d * ext), (p1, cut[1], d * ext)):
                if n is None: s = halfspace_cut(s, q, d, mid); continue
                n = np.array(AX[n] if isinstance(n, str) else n, float); s = halfspace_cut(s, q, n / np.linalg.norm(n), mid)
        return s
    r = it['ring']; c = np.array(r['c'], float); ax = np.array(r['axis'], float); ax /= np.linalg.norm(ax)
    u = np.cross(ax, [0, 0, 1] if abs(ax[2]) < 0.9 else [1, 0, 0]); u /= np.linalg.norm(u); v = np.cross(ax, u)
    a0 = math.radians(r.get('a0', 0)); a1 = math.radians(r.get('a1', 360)); xd = u * math.cos(a0) + v * math.sin(a0); ang = (a1 - a0) if 'a0' in r else 2 * math.pi
    o = BRepPrimAPI_MakeCylinder(gp_Ax2(P(c), D(ax), D(xd)), r['r_out'], r['w'], ang).Shape()
    i = BRepPrimAPI_MakeCylinder(gp_Ax2(P(c - ax), D(ax), D(xd)), r['r_in'], r['w'] + 2, ang).Shape()
    return BRepAlgoAPI_Cut(o, i).Shape()

def bundle_from_mesh(A, part, seg=16):
    """管束网格(asm3d.tube_mesh 布局：每根 4*seg 个点 = 外起/外终/内起/内终 圆环) → 逐根空心管(网页坐标)"""
    po, nv = part[0], part[1]; V = A[po:po + nv * 3].reshape(-1, 3).astype(float); shs = []
    for k in range(nv // (4 * seg)):
        o = k * 4 * seg; c0 = V[o:o + seg].mean(0); c1 = V[o + seg:o + 2 * seg].mean(0)
        ro = np.linalg.norm(V[o:o + seg] - c0, axis=1).mean(); ri = np.linalg.norm(V[o + 2 * seg:o + 3 * seg] - c0, axis=1).mean()
        shs.append(hollow(c0, c1, ro, ri))
    return compound(shs)

def plate_solid(R0, code, pl):
    """sx_mesh 盖板：自己的下料 DXF 外形+孔，中心 center、板面 u/v、法向 normal，厚 t(Z 朝上)"""
    import asm3d
    AX = {'+X': (1, 0, 0), '-X': (-1, 0, 0), '+Y': (0, 1, 0), '-Y': (0, -1, 0), '+Z': (0, 0, 1), '-Z': (0, 0, -1)}
    fs = glob.glob('%s/out/prod/%s/%s-*-%s.dxf' % (R0, code, code, pl['path']))
    F = asm3d.read_flat(fs[0]); x0, y0, x1, y1 = F['poly'].bounds; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    mp = BRepBuilderAPI_MakePolygon()
    for x, y in list(F['poly'].exterior.coords)[:-1]: mp.Add(gp_Pnt(x - cx, y - cy, 0))
    mp.Close(); mf = BRepBuilderAPI_MakeFace(mp.Wire(), True)
    for x, y, r in F['circles']:
        w = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(x - cx, y - cy, 0), gp_Dir(0, 0, -1)), r)).Edge()).Wire(); mf.Add(w)
    s = BRepPrimAPI_MakePrism(mf.Face(), gp_Vec(0, 0, pl.get('t', 5))).Shape()
    n = np.array(AX[pl['normal']], float); u = np.array(AX[pl['u']], float); v = np.cross(n, u); c = np.array(pl['center'], float)
    T = gp_Trsf(); T.SetValues(u[0], v[0], n[0], c[0], u[1], v[1], n[1], c[1], u[2], v[2], n[2], c[2]); return tf(s, T)

def attach(code, stp=None, verbose=True):
    R0 = '%s/projects/%s' % (RKM, code); Dd = '%s/mes/web/d/%s' % (R0, code); W = '%s/web/d/%s' % (RKM, code)
    SRC = Dd if os.path.exists(Dd + '/geo.json') else W                 # 生成流程里先写 mes/web/d，再复制到网站
    if os.environ.get('RK_IMPORT_BUILD') == '1':
        W = SRC   # 导入尚未核对，不能提前把 STEP 和几何关联写入在线目录
    geo = json.load(open(SRC + '/geo.json'))
    todo = {k: v for k, v in geo.items() if any(s.get('type') == 'mesh' and not s.get('step') for s in v)}
    if not todo: return 0
    mj = json.load(open(SRC + '/mesh.json')); buf = open(SRC + '/mesh.bin', 'rb').read(); A = np.frombuffer(buf[:mj['posBytes']], np.float32)
    T = V2W(); out = {}                                         # geo key → (shape 网页坐标)
    # ---- asm3d 的条钢/单根管/圆环(pr:path:k) ----
    if os.path.exists(R0 + '/asm.json'):
        S = json.load(open(R0 + '/asm.json'))
        for k, v in todo.items():
            m = v[0].get('m', '')
            if m.startswith('pr:'):
                _, path, i = m.split(':'); sp = S['parts'][path]; items = sp.get('inst') or [sp]; it = items[int(i)]; it = dict(sp, **it) if it is not sp else sp
                out[k] = tf(prim_solid(it), T)
    # ---- 管束(tb:)：从网格取 ----
    for k, v in todo.items():
        m = v[0].get('m', '')
        if m.startswith('tb:') and m in mj['parts']: out[k] = bundle_from_mesh(A, mj['parts'][m])
    # ---- sx_mesh：客户整机 STEP 的零件 / 型材 / 盖板 ----
    X = json.load(open(R0 + '/mesh_extra.json')) if os.path.exists(R0 + '/mesh_extra.json') else {}
    if any(not v[0].get('m', '').startswith(('pr:', 'tb:')) and '~a' not in k for k, v in todo.items()):
        stp = stp or next(iter(sorted(glob.glob(R0 + '/src/*.stp') + glob.glob(R0 + '/src/*.step'))), None)
        if stp:
            from sx_step import solids
            hide = set(X.get('hide', [])); cnt = {}
            for name, s in solids(stp):                            # 和 sx_mesh 同样的顺序和计数 → 同样的 key
                if name in hide or not has_faces(s): continue
                k = '%s~%d' % (name, cnt.get(name, 0)); cnt[name] = cnt.get(name, 0) + 1
                if k in todo: out[k] = tf(s, T)
        for i, b in enumerate(X.get('boxes', [])):
            k = 'bx:%s:%d' % (b['path'], i)
            if k in todo: (x0, y0, z0), (x1, y1, z1) = b['box']; out[k] = tf(BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape(), T)
        for i, pl in enumerate(X.get('plates', [])):
            k = 'pl:%s:%d' % (pl['path'], i)
            if k in todo:
                try: out[k] = tf(plate_solid(R0, code, pl), T)
                except Exception as e: print('  盖板实体失败', k, e)
    # ---- 写 STEP，geo 挂 step ----
    import tb_model, shutil
    book = json.load(open(SRC + '/book.json')); nodes = {}
    def walk(o): nodes[o['p']] = o; [walk(x) for x in o.get('kids', [])]
    walk(book['tree'])
    inst = json.load(open(SRC + '/inst.json'))['inst']; path_of = {r[0]: r[1] for r in inst}
    for d_ in (W + '/stp', SRC + '/stp'): os.makedirs(d_, exist_ok=True)
    safe = lambda s: ''.join(c if c.isalnum() or c in '-_.' else '_' for c in s)
    for k, s in out.items():
        pth = path_of.get(k, ''); o = nodes.get(pth) or {}; sf = 'stp/%s.step' % safe(k)
        tb_model.write_step([('%s %s %s' % (pth, o.get('no') or '', o.get('n') or ''), s)], '%s/%s' % (W, sf))
        if SRC != W: shutil.copy('%s/%s' % (W, sf), '%s/%s' % (SRC, sf))
        for sh in geo[k]:
            if sh.get('type') == 'mesh': sh['step'] = '%s/%s' % (code, sf)
    json.dump(geo, open(SRC + '/geo.json', 'w'), separators=(',', ':'))
    if os.path.isdir(Dd) and SRC != Dd:
        import shutil
        for k in out: shutil.copy('%s/stp/%s.step' % (W, safe(k)), '%s/stp/%s.step' % (Dd, safe(k)))
        if os.path.exists(Dd + '/geo.json'):
            g2 = json.load(open(Dd + '/geo.json'))
            for k in out:
                if k in g2:
                    for sh in g2[k]:
                        if sh.get('type') == 'mesh': sh['step'] = geo[k][0]['step']
            json.dump(g2, open(Dd + '/geo.json', 'w'), separators=(',', ':'))
    if os.path.exists(W + '/inst.json'): os.utime(W + '/inst.json')                                  # 让 CAD 导出服务的缓存失效
    miss = [k for k in todo if k not in out]
    if verbose: print(code, '补精确实体', len(out), '个', ('，没补上 %d 个：%s' % (len(miss), miss[:6])) if miss else '')
    return len(out)

if __name__ == '__main__':
    attach(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
