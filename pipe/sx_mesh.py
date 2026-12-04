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
    pos_all, idx_all, parts, geo, inst = [], [], {}, {}, []
    vo = io_ = 0; cnt = {}
    for name, s in solids(stp):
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
    pos = np.concatenate(pos_all); idx = np.concatenate(idx_all)
    with open(D + '/mesh.bin', 'wb') as f: f.write(pos.tobytes()); f.write(idx.tobytes())
    json.dump({'v': 1, 'posBytes': pos.nbytes, 'parts': parts}, open(D + '/mesh.json', 'w'))
    P3 = pos.reshape(-1, 3); lo, hi = P3.min(0).tolist(), P3.max(0).tolist()
    json.dump(geo, open(D + '/geo.json', 'w'), separators=(',', ':'))
    json.dump({'v': 1, 'mode': 'asm', 'bbox': [lo, hi], 'inst': inst, 'loc': {}}, open(D + '/inst.json', 'w'), separators=(',', ':'))
    for o in nodes.values():
        if o['p'] in set(mp.values()) or o['p'] == tube: o['g'] = 1
    json.dump(book, open(D + '/book.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    print(code, '实体', len(inst), '三角形', io_, '顶点', vo, 'mesh.bin %.1f MB' % ((pos.nbytes + idx.nbytes) / 1e6), '外形', [round(h - l) for l, h in zip(lo, hi)])
if __name__ == '__main__': main(*sys.argv[1:3])
