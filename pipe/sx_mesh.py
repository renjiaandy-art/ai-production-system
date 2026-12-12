"""AI生产系统 · 客户整机三维(STEP) → 系统三维查看器(mesh.bin/mesh.json + geo/inst 装配模式)
python3 sx_mesh.py <项目代号> <stp>   （在 gen_book 之后运行；零件按 sx_step 的对应关系挂到 BOM 序号上）"""
import os, sys, json, re, struct
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
from sx_step import solids
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location
def tess(shape, defl):
    BRepMesh_IncrementalMesh(shape, defl, False, 0.6, True)
    P, I = [], []; e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        f = TopoDS.Face_s(e.Current()); loc = TopLoc_Location(); tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is not None:
            T = loc.Transformation(); base = len(P); rev = f.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbNodes() + 1):
                p = tri.Node(i).Transformed(T); P.append((p.X(), p.Y(), p.Z()))
            for i in range(1, tri.NbTriangles() + 1):
                a, b, c = tri.Triangle(i).Get(); I.append((base + a - 1, base + (c if rev else b) - 1, base + (b if rev else c) - 1))
        e.Next()
    return P, I
def main(code, stp):
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code)
    mp = json.load(open(R + '/overrides/_map.json')) if os.path.exists(R + '/overrides/_map.json') else {}
    book = json.load(open(D + '/book.json')); nodes = {}
    def walk(o): nodes[o['p']] = o; [walk(k) for k in o.get('kids', [])]
    walk(book['tree'])
    tube = next((p for p, o in nodes.items() if '铝管' in o['n']), None)
    asm = next((p for p, o in nodes.items() if o.get('c') == 'drawing' and p and '机壳' in o['n']), '')
    X = json.load(open(R + '/mesh_extra.json')) if os.path.exists(R + '/mesh_extra.json') else {}   # 人工补充：隐藏/补映射/标准件/型材/管束
    mp = dict(mp, **X.get('map', {})); hide = set(X.get('hide', [])); stdn = X.get('std', {})
    pos_all, idx_all, parts, geo, inst = [], [], {}, {}, []
    vo = io_ = 0; cnt = {}; extra_paths = set()
    def add(k, P, I, path, mat):
        nonlocal vo, io_
        parts[k] = [vo * 3, len(P), io_ * 3, len(I)]
        P = [(x, z, -y) for x, y, z in P]
        pos_all.append(np.array(P, np.float32).ravel()); idx_all.append(np.array(I, np.uint32).ravel()); vo += len(P); io_ += len(I)
        geo[k] = [{'type': 'mesh', 'm': k, 'profile': [[0, 0], [1, 0], [1, 1]], 'depth': 1, 'mat': mat, 'pos': [0, 0, 0], 'rot': [0, 0, 0]}]
        occ = [('%s#0' % '.'.join(path.split('.')[:i + 1])) for i in range(len(path.split('.')))] if path else []
        inst.append([k, path, '|'.join(occ), [0, 0, 0], [0, 0, 0]])
    tb = X.get('tubes'); ref_shape = None
    for name, s in solids(stp):
        if tb and name == tb.get('ref_step') and ref_shape is None: ref_shape = s
        if name in hide: continue                      # 例：COMPOUND 是外形包络，不是管束(工程师 12-07：管子显示成了箱体)
        if name in stdn:                               # 标准件：半透明
            P, I = tess(s, 0.5)
            if P: k = '%s~%d' % (name, cnt.get(name, 0)); cnt[name] = cnt.get(name, 0) + 1; add(k, P, I, stdn[name] or asm, 'std')
            continue
        path = mp.get(name) or (tube if name == 'COMPOUND' and tube else asm)
        P, I = tess(s, 3.0 if name == 'COMPOUND' else 0.8)
        if not P: continue
        k = '%s~%d' % (name, cnt.get(name, 0)); cnt[name] = cnt.get(name, 0) + 1
        parts[k] = [vo * 3, len(P), io_ * 3, len(I)]
        P = [(x, z, -y) for x, y, z in P]                 # STEP Z 朝上 → 查看器 Y 朝上
        pos_all.append(np.array(P, np.float32).ravel()); idx_all.append(np.array(I, np.uint32).ravel()); vo += len(P); io_ += len(I)
        geo[k] = [{'type': 'mesh', 'm': k, 'profile': [[0, 0], [1, 0], [1, 1]], 'depth': 1, 'mat': 'steel' if path != tube else 'al', 'pos': [0, 0, 0], 'rot': [0, 0, 0]}]
        occ = [('%s#0' % '.'.join(path.split('.')[:i + 1])) for i in range(len(path.split('.')))] if path else []
        inst.append([k, path, '|'.join(occ), [0, 0, 0], [0, 0, 0]])
    for i, b in enumerate(X.get('boxes', [])):        # 型材/扁钢(STEP 里没有的)
        (x0, y0, z0), (x1, y1, z1) = b['box']
        P = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        I = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
        add('bx:%s:%d' % (b['path'], i), P, I, b['path'], 'steel'); extra_paths.add(b['path'])
    AX = {'+X': (1, 0, 0), '-X': (-1, 0, 0), '+Y': (0, 1, 0), '-Y': (0, -1, 0), '+Z': (0, 0, 1), '-Z': (0, 0, -1)}
    npl = {}
    for i, pl in enumerate(X.get('plates', [])):       # STEP 里没有的板件(盖板等)：用它自己的下料 DXF 拉伸，贴在开口外面(工程师 12-07 第 3 轮：顶盖板漏建)
        import glob; sys.path.insert(0, HERE); import asm3d, asm_draw
        fs = glob.glob('%s/out/prod/%s/%s-*-%s.dxf' % (R, code, code, pl['path']))
        if not fs: print('盖板无下料图', pl['path']); continue
        F = asm3d.read_flat(fs[0]); x0, y0, x1, y1 = F['poly'].bounds; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        prof = [[x - cx, y - cy] for x, y in F['poly'].exterior.coords]; holes = [{'c': [x - cx, y - cy], 'r': r} for x, y, r in F['circles']]
        V, Fc, _ = asm_draw.extrude_mesh({'profile': prof, 'holes': holes, 'depth': pl.get('t', 5)})
        n = np.array(AX[pl['normal']], float); u = np.array(AX[pl['u']], float); v = np.cross(n, u)
        W = np.array(pl['center'], float) + V[:, :1] * u + V[:, 1:2] * v + V[:, 2:3] * n
        add('pl:%s:%d' % (pl['path'], i), [tuple(p) for p in W], [tuple(t) for t in Fc.tolist()], pl['path'], 'steel'); extra_paths.add(pl['path'])
        npl[pl['path']] = npl.get(pl['path'], -1) + 1; seg = pl['path'].split('.')   # 同一盖板装几处 = 几套部件(工程师 12-09：吹扫口盖板组件画成了两块板相距 2180)
        inst[-1][2] = '|'.join('%s#%d' % ('.'.join(seg[:j + 1]), npl[pl['path']] if j == 0 else 0) for j in range(len(seg)))
    if tb:                                             # 空心管阵列：取 STEP 管板上的管孔(圆柱面)中心，沿 X 拉空心管
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import asm3d
        from OCP.TopExp import TopExp_Explorer; from OCP.TopAbs import TopAbs_FACE
        from OCP.BRepAdaptor import BRepAdaptor_Surface; from OCP.GeomAbs import GeomAbs_Cylinder; from OCP.TopoDS import TopoDS
        cs = set(); e = TopExp_Explorer(ref_shape, TopAbs_FACE)
        while e.More():
            a = BRepAdaptor_Surface(TopoDS.Face_s(e.Current()))
            if a.GetType() == GeomAbs_Cylinder and abs(a.Cylinder().Radius() * 2 - tb['hole_d']) < 0.3:
                l = a.Cylinder().Location(); cs.add((round(l.Y(), 2), round(l.Z(), 2)))
            e.Next()
        cen = [(tb['x0'], y, z) for y, z in sorted(cs)]
        P, I = asm3d.tube_mesh(cen, (1, 0, 0), tb['x0'], tb['len'], tb['od'], tb.get('wall', 1.0))
        add('tb:%s' % tb['path'], P.tolist(), I.tolist(), tb['path'], 'al'); extra_paths.add(tb['path'])
        print('冷却管', len(cen), '根 (BOM', nodes[tb['path']].get('q'), ')')
    pos = np.concatenate(pos_all); idx = np.concatenate(idx_all)
    with open(D + '/mesh.bin', 'wb') as f: f.write(pos.tobytes()); f.write(idx.tobytes())
    json.dump({'v': 1, 'posBytes': pos.nbytes, 'parts': parts}, open(D + '/mesh.json', 'w'))
    P3 = pos.reshape(-1, 3); lo, hi = P3.min(0).tolist(), P3.max(0).tolist()
    json.dump(geo, open(D + '/geo.json', 'w'), separators=(',', ':'))
    json.dump({'v': 1, 'mode': 'asm', 'bbox': [lo, hi], 'inst': inst, 'loc': {}}, open(D + '/inst.json', 'w'), separators=(',', ':'))
    for o in nodes.values():
        if o['p'] in set(mp.values()) or o['p'] in extra_paths or o['p'] in set(stdn.values()) or (o['p'] == tube and 'COMPOUND' not in hide): o['g'] = 1
    json.dump(book, open(D + '/book.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    try:
        import geo_step; geo_step.attach(code, stp)                    # 补精确实体：网页导出 STEP/IGES 给设计师在 CAD 里改
    except Exception as e: print('补精确实体失败', e)
    print(code, '实体', len(inst), '三角形', io_, '顶点', vo, 'mesh.bin %.1f MB' % ((pos.nbytes + idx.nbytes) / 1e6), '外形', [round(h - l) for l, h in zip(lo, hi)])
if __name__ == '__main__': main(*sys.argv[1:3])
