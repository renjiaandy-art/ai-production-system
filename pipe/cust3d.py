"""AI生产系统 · 客户三维模型(STEP)导入 + 与自建三维对照（只读对照，不改下料图/生产图）
python3 cust3d.py <项目代号> <客户stp>
输出：
  projects/<代号>/cust3d/<原文件名>.stp     客户原件(留底)
  projects/<代号>/cust3d/compare.json       逐件对照：客户实体 ↔ BOM 行 ↔ 自建模型，尺寸/数量/重量差，严重不符标记
  web/d/<代号>/cust3d.json + cust3d.bin     客户模型网格(网页「客户三维模型」标签页显示)
以客户资料为准：差异只记录、出报告，由工程师/业务确认后再改图"""
import os, sys, json, math, shutil, re, collections
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
from sx_step import solids, obb, faces, area, face_2d
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.Bnd import Bnd_OBB
from OCP.TopAbs import TopAbs_FACE, TopAbs_VERTEX
from OCP.BRepTools import BRepTools
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location
from OCP.TopAbs import TopAbs_REVERSED
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
RHO = 7.85e-6                                                        # kg/mm³ 钢
STD = re.compile(r'^DSV-Norm')                                       # 标准件：DIN/ISO 标准库件名，或外形 <40mm 且 <0.2kg 的小件(螺母/接地端子/管接头)：数量对照，不比外形
def props(s):
    g = GProp_GProps(); BRepGProp.VolumeProperties_s(s, g); V = g.Mass()
    fs = list(faces(s)); A = sum(area(f) for f in fs); holes = set(); hw = 0; ha = 0; span = {}
    for f in fs:
        sa = BRepAdaptor_Surface(f)
        if sa.GetType() == GeomAbs_Cylinder and sa.Cylinder().Radius() < 40 and sa.LastUParameter() - sa.FirstUParameter() > math.pi - 0.02:   # 孔壁(半圆以上)
            r_ = sa.Cylinder().Radius(); sp = sa.LastUParameter() - sa.FirstUParameter(); hw += area(f); ha += r_ * r_ * sp / 2
        if sa.GetType() == GeomAbs_Cylinder and sa.Cylinder().Radius() < 40:           # 孔 = 同轴同径的圆柱面拼起来满 360°(折弯面、凹圆角不算)
            c = sa.Cylinder(); a = c.Axis(); l = a.Location(); d = a.Direction(); dv = (d.X(), d.Y(), d.Z()); sg = 1 if max(dv, key=abs) > 0 else -1
            k = (round(c.Radius(), 1), round(l.X() * d.Y() - l.Y() * d.X(), 0) * sg, round(l.Y() * d.Z() - l.Z() * d.Y(), 0) * sg, round(l.Z() * d.X() - l.X() * d.Z(), 0) * sg, tuple(round(abs(x), 2) for x in dv))
            # Complete through walls on opposite flanges share an axis but not an axial interval.
            if sa.LastUParameter()-sa.FirstUParameter() > 2*math.pi-0.05:
                k += (round((l.X()*d.X()+l.Y()*d.Y()+l.Z()*d.Z()+(sa.FirstVParameter()+sa.LastVParameter())/2)*sg, 2),)
            span[k] = span.get(k, 0) + (sa.LastUParameter() - sa.FirstUParameter())
    hd = sorted(round(2 * k[0], 1) for k, v in span.items() if v > 2 * math.pi - 0.05); holes = hd
    big = max(fs, key=area) if fs else None; planar = bool(big) and BRepAdaptor_Surface(big).GetType() == GeomAbs_Plane
    return V, A, len(hd), planar, hw, ha, hd
def tris(s):
    BRepMesh_IncrementalMesh(s, 0.6, False, 0.4, True); P = []; I = []
    for f in faces(s):
        loc = TopLoc_Location(); T = BRep_Tool.Triangulation_s(f, loc)
        if T is None: continue
        tr = loc.Transformation(); o = len(P) // 3; rev = f.Orientation() == TopAbs_REVERSED
        for i in range(1, T.NbNodes() + 1):
            p = T.Node(i).Transformed(tr); P += [p.X(), p.Y(), p.Z()]
        for i in range(1, T.NbTriangles() + 1):
            a, b, c = T.Triangle(i).Get()
            I += [o + a - 1, o + c - 1, o + b - 1] if rev else [o + a - 1, o + b - 1, o + c - 1]
    return P, I
def bbox(s):
    b = Bnd_Box(); BRepBndLib.Add_s(s, b, True); x0, y0, z0, x1, y1, z1 = b.Get(); return [x0, y0, z0, x1, y1, z1]
def minrect(pts):
    P = sorted(set((round(x, 3), round(y, 3)) for x, y in pts))
    if len(P) < 3: return None
    def cr(o, a, b): return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in P:
        while len(lo) >= 2 and cr(lo[-2], lo[-1], p) <= 0: lo.pop()
        lo.append(p)
    for p in reversed(P):
        while len(up) >= 2 and cr(up[-2], up[-1], p) <= 0: up.pop()
        up.append(p)
    h = np.array(lo[:-1] + up[:-1]); best = None
    for i in range(len(h)):
        e = h[(i + 1) % len(h)] - h[i]; a = math.atan2(e[1], e[0]); c, s_ = math.cos(-a), math.sin(-a)
        Q = h @ np.array([[c, -s_], [s_, c]]).T; w, l = np.ptp(Q[:, 0]), np.ptp(Q[:, 1])
        if best is None or w * l < best[0]: best = (w * l, sorted([float(w), float(l)], reverse=True))
    return best[1]
def split(inst):
    """一个零件里可能有多个实体(多实体件/焊接件子体)：拆成单个实体，外形相同的合并计数"""
    out = []
    for n, s in inst:
        bs = []; e = TopExp_Explorer(s, TopAbs_SOLID)
        while e.More(): bs.append(TopoDS.Solid_s(e.Current())); e.Next()
        if len(bs) <= 1: out.append((n, s)); continue
        sig = {}
        for b in bs:
            g = GProp_GProps(); BRepGProp.VolumeProperties_s(b, g); k = (tuple(round(x) for x in obb(b)), round(g.Mass() / 1000))
            sig.setdefault(k, len(sig))
        for b in bs:
            g = GProp_GProps(); BRepGProp.VolumeProperties_s(b, g); k = (tuple(round(x) for x in obb(b)), round(g.Mass() / 1000))
            out.append((n if len(sig) == 1 else '%s·%d' % (n, sig[k] + 1), b))
    return out
def unf2(s, L, t):
    """折弯件展开宽：各平面(垂直不折方向量宽度，按外轮廓)+各折弯圆柱弧长，两面求和 /2 = 中性层(K=0.5)展开"""
    b = Bnd_OBB(); BRepBndLib.AddOBB_s(s, b, True, True, True)
    ax = [(b.XDirection(), 2 * b.XHSize()), (b.YDirection(), 2 * b.YHSize()), (b.ZDirection(), 2 * b.ZHSize())]
    d, _ = min(ax, key=lambda a: abs(a[1] - L)); D = np.array([d.X(), d.Y(), d.Z()]); tot = 0; nb = 0
    e = TopExp_Explorer(s, TopAbs_FACE)
    while e.More():
        f = TopoDS.Face_s(e.Current()); e.Next(); sa = BRepAdaptor_Surface(f); ty = sa.GetType()
        if ty == GeomAbs_Plane:
            n = sa.Plane().Axis().Direction(); N = np.array([n.X(), n.Y(), n.Z()])
            if abs(N @ D) > 0.05: continue
            U = np.cross(N, D); w = BRepTools.OuterWire_s(f); P = []
            v = TopExp_Explorer(w, TopAbs_VERTEX)
            while v.More(): p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(v.Current())); P.append(np.array([p.X(), p.Y(), p.Z()]) @ U); v.Next()
            wd = max(P) - min(P) if P else 0
            if wd > t + 0.5: tot += wd
        elif ty == GeomAbs_Cylinder:
            c = sa.Cylinder(); a = c.Axis().Direction()
            if abs(a.X() * D[0] + a.Y() * D[1] + a.Z() * D[2]) < 0.99: continue
            sp = sa.LastUParameter() - sa.FirstUParameter()
            if sp > math.pi + 0.01: continue
            tot += c.Radius() * sp; nb += 1
    return tot / 2, nb // 2
SOL = {}
def unf_sec(p, L, t):
    """折弯件展开宽度：垂直于不折方向切 9 刀，截面周长 ≈ 2×中性层长 + 2t，取最大(避开开孔处)"""
    k = (p['name'], round(L)); 
    if k in SOL: return SOL[k]
    from OCP.Bnd import Bnd_OBB
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopAbs import TopAbs_EDGE
    s = p['_s']; b = Bnd_OBB(); BRepBndLib.AddOBB_s(s, b, True, True, True)
    ax = [(b.XDirection(), 2 * b.XHSize()), (b.YDirection(), 2 * b.YHSize()), (b.ZDirection(), 2 * b.ZHSize())]
    d, sz = min(ax, key=lambda a: abs(a[1] - L)); c = b.Center(); best = 0
    bb = bbox(s); wd = [bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]; i = min(range(3), key=lambda i: abs(wd[i] - L))
    if abs(wd[i] - L) < 0.01 * L + 2:                                  # 世界坐标轴对得上就用世界轴(OBB 可能斜，斜切会偏长)
        from OCP.gp import gp_Dir as _D
        d = _D(*[1.0 if j == i else 0.0 for j in range(3)]); sz = wd[i]
        from OCP.gp import gp_Pnt as _P
        c = _P((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)
    for f in list(np.linspace(-0.45, 0.45, 19)) + [0.5 - 3 / sz, -0.5 + 3 / sz, 0.5 - 8 / sz, -0.5 + 8 / sz]:      # 两端留边一般不开孔
        o = gp_Pnt(c.X() + f * sz * d.X(), c.Y() + f * sz * d.Y(), c.Z() + f * sz * d.Z())
        sec = BRepAlgoAPI_Section(s, gp_Pln(o, gp_Dir(d.X(), d.Y(), d.Z()))); sec.Build(); tot = 0
        e = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
        while e.More(): tot += GCPnts_AbscissaPoint.Length_s(BRepAdaptor_Curve(TopoDS.Edge_s(e.Current()))); e.Next()
        best = max(best, tot / 2 - t)
    SOL[k] = best; return best
def unf(p, L, t, W=None):
    """两种独立算法(平面宽+折弯弧 / 截面周长)，取更接近 BOM 的那个；返回 (展开宽, 折弯数)"""
    k = ('f', p['name'], round(L))
    if k not in SOL: SOL[k] = unf2(p['_s'], L, t)
    a, nb = SOL[k]; b = unf_sec(p, L, t)
    v = a if W is None or abs(a - W) <= abs(b - W) else b
    return v, nb
def ubent(p, bd):
    for Ls, Wu in ((bd[0], bd[1]), (bd[1], bd[0])):
        if any(abs(x - Ls) < 0.01 * Ls + 2 for a_ in p['alts'] for x in a_): b, nb = unf(p, Ls, bd[2], Wu); return [0.0, round(b - Wu, 1), nb]
    return None
def bom_rows(root):
    out = []
    def walk(n, mult, dep):
        for k in n.get('kids', []):
            q = (k.get('qty') or 0) * mult
            out.append(dict(k, tq=q, dep=dep)); walk(k, q, dep + 1)
    walk(root, 1, 0); return out
def our_holes(code):
    g = json.load(open('%s/web/d/%s/geo.json' % (RKM, code))); out = {}
    for key, shp in g.items():
        out.setdefault(key.split('-')[-1].split('~')[0], sum(len(x.get('holes') or []) for x in shp))
    return out
def our_hd(code):
    g = json.load(open('%s/web/d/%s/geo.json' % (RKM, code))); out = {}
    for key, shp in g.items():
        if '~' in key: continue
        out[key.split('-')[-1]] = sorted(round(2 * h['r'], 1) for x in shp for h in (x.get('holes') or []) if isinstance(h, dict) and 0 < h.get('r', 0) < 40)
    return out
def hsum(l):
    c = collections.Counter(round(x) for x in l); return ' '.join('%d×Ø%g' % (v, k) for k, v in sorted(c.items())) or '无'
def our_dims(code):
    """自建三维每个件号的外形(局部坐标包络，排序后的三向尺寸)"""
    D = '%s/web/d/%s' % (RKM, code); g = json.load(open(D + '/geo.json')); out = {}
    mj = json.load(open(D + '/mesh.json')) if os.path.exists(D + '/mesh.json') else {'parts': {}}
    A = np.frombuffer(open(D + '/mesh.bin', 'rb').read()[:mj.get('posBytes', 0)], np.float32) if mj['parts'] else None
    def R3(r):                                                        # three.js Euler XYZ(度)
        a, b, c = [math.radians(x) for x in r]
        Rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]); Ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
        Rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]]); return Rx @ Ry @ Rz
    for key in sorted(g, key=lambda k: '~a0' in k):                   # 装配形态(~a0，折弯后)优先
        pts = []
        for s in g[key]:
            if s.get('m') and s['m'] in mj['parts'] and A is not None:
                a, n = mj['parts'][s['m']][:2]; P = A[a:a + n * 3].reshape(-1, 3)
            elif s.get('profile'):
                pr = np.array(s['profile'], float); z = s.get('depth', 0)
                P = np.vstack([np.c_[pr, np.zeros(len(pr))], np.c_[pr, np.full(len(pr), z)]])
            else: continue
            if s.get('rot') or s.get('pos'): P = P @ R3(s.get('rot') or [0, 0, 0]).T + np.array(s.get('pos') or [0, 0, 0])
            pts.append(P)
        if not pts: continue
        P = np.vstack(pts); P = P - P.mean(0); _, _, Vt = np.linalg.svd(P[::max(1, len(P) // 20000)], full_matrices=False); Q = P @ Vt.T; d = Q.max(0) - Q.min(0)   # 主轴方向量外形(斜放的件不虚大)
        out[key.split('-')[-1].split('~')[0]] = sorted([round(float(x), 1) for x in d], reverse=True)
    return out
def main(code, stp):
    R = '%s/projects/%s' % (RKM, code); W = '%s/web/d/%s' % (RKM, code)
    root = json.load(open('%s/work/%s.json' % (R, code)))['root']; rows = bom_rows(root)
    os.makedirs(R + '/cust3d', exist_ok=True); dst = R + '/cust3d/' + os.path.basename(stp)
    if not os.path.exists(dst): shutil.copyfile(stp, dst)
    inst = split(solids(stp)); cnt = collections.Counter(n for n, _ in inst)
    uniq = {}
    for n, s in inst: uniq.setdefault(n, s)
    parts = {}
    for n, s in uniq.items():
        V, A, nh, planar, hw, ha, hd = props(s); d = obb(s)
        alts = [list(d)]; bb = bbox(s); alts.append(sorted([bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]], reverse=True))
        if planar and d[2] < 60:                                    # 平板：主面最小外接矩形 / 主面自身坐标外框(OBB 对异形板不紧)
            try:
                segs, _ = face_2d(max(faces(s), key=area)); P2 = [p for sg in segs for p in sg]; mr = minrect(P2)
                if mr and mr[0] <= d[0] + 0.5 and abs(area(max(faces(s), key=area)) * d[2] / V - 1) < 0.15:
                    d = [mr[0], mr[1], d[2]]; xs = [p[0] for p in P2]; ys = [p[1] for p in P2]
                    alts += [list(d), sorted([max(xs) - min(xs), max(ys) - min(ys)], reverse=True) + [d[2]]]
            except Exception: pass
        t_ = 2 * V / A if A else 0
        parts[n] = dict(name=n, n=cnt[n], dims=[round(x, 1) for x in d], V=V, kg=round(V * RHO, 2), t=round(t_, 2), holes=nh, planar=planar, std=bool(STD.match(n)) or (d[0] < 40 and V * RHO < 0.2), hd=hd, env=t_ > 40, A=A, hw=hw, ha=ha, _s=s, alts=[[round(x, 1) for x in a] for a in alts], bb=[round(x, 1) for x in bb])
    for n, p in parts.items():                                         # 未命名合并体(SOLID/COMPOUND)和已命名零件位置完全重合 = 建模重复体，不算
        if re.match(r'^(SOLID|COMPOUND)', n) and not p['env']:
            p['dup'] = any(m != n and not re.match(r'^(SOLID|COMPOUND)', m) and max(abs(a - b) for a, b in zip(p['bb'], q['bb'])) < 0.5 for m, q in parts.items())
    # ---- 网格(按件名合并所有安装位置) ----
    pos = []; idx = []; meta = []; vo = 0; io = 0; BB = None
    for n in sorted(uniq, key=lambda x: -parts[x]['kg']):
        Pn = []; In = []
        for nm, s in inst:
            if nm != n: continue
            P, I = tris(s); o = len(Pn) // 3; Pn += P; In += [i + o for i in I]
            if parts[n]['env']: continue
            b = bbox(s); BB = b if BB is None else [min(BB[i], b[i]) for i in range(3)] + [max(BB[i + 3], b[i + 3]) for i in range(3)]
        meta.append(dict(name=n, v=[vo, len(Pn) // 3], i=[io, len(In)])); pos += Pn; idx += In; vo += len(Pn) // 3; io += len(In)
    pa = np.array(pos, np.float32); ia = np.array(idx, np.uint32)
    W2 = '%s/mes/web/d/%s' % (R, code)
    for w_ in (W, W2):
        if os.path.isdir(w_): open(w_ + '/cust3d.bin', 'wb').write(pa.tobytes() + ia.tobytes())
    # ---- 对照：客户实体 ↔ BOM 行 ----
    def bdims(r):
        if (r.get('H') or 0) > 0: return sorted([r['L'], r.get('W') or r['H'], r['H']], reverse=True)
        m = re.search(r'(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)', r.get('zh', '') + ' ' + r.get('spec', '')); m2 = re.search(r'[ØΦφ]\s*(\d+(?:\.\d+)?)', r.get('zh', ''))
        if r.get('sec') == 'flat' and m: return sorted([r['L'], float(m.group(1)), float(m.group(2))], reverse=True)
        if m: return [r['L'], float(m.group(1)), float(m.group(1))]                  # 管：外径×壁厚 → 包络 L×D×D
        if m2: return [r['L'], float(m2.group(1)), float(m2.group(1))]
        return None
    cand = [r for r in rows if r.get('cls') in ('raw', 'drawing') and (r.get('L') or 0) > 0 and bdims(r)]
    ours_h = our_holes(code)
    pairs = []
    for r in cand:
        bd = bdims(r); t = bd[2]
        for n, p in parts.items():
            if (p['std'] and STD.match(n)) or p['env'] or p.get('dup'): continue          # 小件也可能是 BOM 里的小板(如 30×30 垫块)，照样参加尺寸匹配
            oh = ours_h.get(r['path']); pen = (0.5 if oh is not None and (oh > 50) != (p['holes'] > 50) else 0) + (0.3 if re.match(r'^(SOLID|COMPOUND)', n) else 0)
            d = min(p['alts'], key=lambda a: abs(a[0] - bd[0]) + abs(a[1] - bd[1]) + abs(a[2] - bd[2])); size = (abs(d[0] - bd[0]) + abs(d[1] - bd[1])) / (bd[0] + bd[1])
            if abs(d[2] - t) < 0.6 and size <= 0.06: pairs.append((size + pen, r['path'], n, 'flat' if r.get('sec') in (None, 'plate') else 'bar', d))
            elif r.get('sec') in ('flat', 'bar', 'pipe') and bd[1] in [round(x) for x in d] and abs(p['V'] - bd[0] * bd[1] * bd[2]) < 0.03 * bd[0] * bd[1] * bd[2] and size > 0.06:
                pairs.append((0.1 + pen, r['path'], n, 'rolled', d))          # 扁钢/圆钢 弯成圈或折弯：截面对 + 体积对 = 长度对
            elif abs(p['t'] - t) < (max(0.6, 0.25 * t) if p['holes'] > 30 else 0.6) and d[2] > t + 1 and r.get('sec') in (None, 'plate'):
                for Ls, Wu in ((bd[0], bd[1]), (bd[1], bd[0])):                # 不折的那一向 = 客户某一向尺寸；另一向是展开
                    if not any(abs(x - Ls) < 0.01 * Ls + 2 for a_ in p['alts'] for x in a_): continue
                    b, _ = unf(p, Ls, t, Wu); e = abs(b - Wu) / Wu                      # 折弯件：表面积反推展开宽度，对 BOM 下料宽
                    if e <= 0.06: pairs.append((e + 0.02 + pen, r['path'], n, 'bent', p['dims']))
    asg = {}; used = set()
    for sc, path, n, kind, dd_ in sorted(pairs, key=lambda x: x[:4]):
        if path in asg or n in used: continue
        asg[path] = (n, kind, sc, dd_); used.add(n)
    byp = {r['path']: r for r in rows}
    var = {}
    for path, (n, kind, sc, cd) in asg.items():                       # 客户把同一 BOM 行拆成几种零件(孔不同/镜像)：数量合起来对
        need = byp[path]['tq'] - parts[n]['n']
        for m, q in sorted(parts.items(), key=lambda kv: kv[0]):
            if need <= 0: break
            if m in used or q['std'] or q['env'] or q.get('dup') or kind not in ('flat', 'bar'): continue
            if any(max(abs(a - b) for a, b in zip(al, cd)) < 1 for al in q['alts']): var.setdefault(path, []).append(m); used.add(m); need -= q['n']
    ours = our_dims(code); ours_hd = our_hd(code)
    items = []
    for path, (n, kind, sc, cd) in sorted(asg.items(), key=lambda kv: [int(x) for x in kv[0].split('.')]):
        r = byp[path]; p = parts[n]; bd = bdims(r)
        dd = [round(cd[i] - bd[i], 1) for i in range(3)] if kind in ('flat', 'bar') else [round(p['V'] / bd[1] / bd[2] - bd[0], 1), 0.0, 0.0] if kind == 'rolled' else ubent(p, bd)
        od = ours.get(path) if not (p['n'] == 1 and r['tq'] > 20) else None; odd = [round(cd[i] - od[i], 1) for i in range(3)] if od else None
        flags = []
        vs = var.get(path, []); cqt = p['n'] + sum(parts[m]['n'] for m in vs)
        if vs: flags.append('客户分 %d 种零件：%s（孔数 %s）' % (1 + len(vs), ' / '.join('%s×%d' % (x, parts[x]['n']) for x in [n] + vs), '/'.join(str(parts[x]['holes']) for x in [n] + vs)))
        if r['tq'] and cqt != r['tq'] and not (p['n'] == 1 and r['tq'] > 20): flags.append('数量：客户模型 %d 件，BOM %g 件' % (cqt, r['tq']))
        elif p['n'] == 1 and r['tq'] > 20: flags.append('客户模型只画 1 根代表(BOM %g)' % r['tq'])
        if dd and max(abs(x) for x in dd[:2]) > (3 + 1.2 * dd[2] if kind == 'bent' else 3): flags.append(('展开宽差 %+.1f mm(%d 道弯，K 系数差每弯约 1mm 已扣)' % (dd[1], dd[2])) if kind == 'bent' else '下料尺寸差 %s mm' % dd[:2])
        if odd and max(abs(x) for x in odd) > 5: flags.append('自建模型外形差 %s mm' % odd)
        oh_ = ours_hd.get(path)
        if oh_ is not None and kind in ('flat', 'bent') and collections.Counter(round(x) for x in oh_) != collections.Counter(round(x) for x in p['hd']):
            flags.append('孔：自建 %s ↔ 客户 %s' % (hsum(oh_), hsum(p['hd'])))
        items.append(dict(path=path, ohd=oh_, chd=p['hd'], zh=r.get('zh', ''), mcode=r.get('mcode', ''), bom=bd, bomq=r['tq'], cust=n, cdims=[round(x, 1) for x in cd], cq=cqt, variants=vs, kind=kind,
                          d_bom=dd, ours=od, d_ours=odd, holes=p['holes'], kg=p['kg'], flags=flags))
    top = (root['kids'][0]['path'] + '.') if root.get('kids') else ''
    stdb = [r for r in rows if r.get('cls') in ('std', 'buy') and r.get('uom', 'ST') == 'ST' and r['tq'] >= 1 and r['path'].startswith(top)]
    NUT = {6: (12.7, 5), 8: (16.2, 6.5), 10: (19.6, 8), 12: (21.9, 10), 16: (27.7, 13), 20: (34.6, 16)}     # DIN929 焊接螺母 e(对角) / h
    def nut_of(p):
        for m_, (e_, h_) in NUT.items():
            if abs(p['dims'][0] - e_) < 0.7 and abs(p['dims'][2] - h_) < 0.6: return m_
    stdm = []
    for r in sorted(stdb, key=lambda r: (not re.search(r'nut', r.get('name', ''), re.I), -r['tq'])):   # 焊接螺母先按规格对，其余按数量对
        mm = re.search(r'DIN ?929-M(\d+)', r.get('name', ''))
        c = [n for n, p in parts.items() if n not in used and not p['env'] and not p.get('dup') and p['dims'][0] < 80 and (nut_of(p) == int(mm.group(1)) if mm else (p['n'] == round(r['tq']) and nut_of(p) is None))]
        if len(c) >= 1:
            n = min(c, key=lambda n: (parts[n]['n'] != round(r['tq']), not parts[n]['std'], parts[n]['dims'][0])); used.add(n); stdm.append(dict(path=r['path'], zh=r.get('zh', ''), name=r.get('name', ''), q=r['tq'], cust=n, cq=parts[n]['n'], dims=parts[n]['dims'], ok=parts[n]['n'] == round(r['tq'])))
        else: stdm.append(dict(path=r['path'], zh=r.get('zh', ''), name=r.get('name', ''), q=r['tq'], cust=None, cq=0, dims=None, ok=False))
    lone_c = [parts[n] for n in parts if n not in used]
    lone_b = [dict(path=r['path'], zh=r.get('zh', ''), mcode=r.get('mcode', ''), cls=r.get('cls'), dims=bdims(r), q=r['tq']) for r in cand if r['path'] not in asg]
    kg_c = sum(p['kg'] * p['n'] for p in parts.values() if not p['env'] and not p.get('dup'))
    for it in items:                                                   # 只画 1 根代表的管子按 BOM 数量补；铝管按铝密度
        p = parts[it['cust']]; r = byp[it['path']]; f = 2.7 / 7.85 if 'alu' in (r.get('sec') or '') or 'AW-' in r.get('spec', '') else 1
        if p['n'] == 1 and it['bomq'] > 20: kg_c += p['kg'] * (f * it['bomq'] - 1)
        elif f != 1: kg_c -= p['kg'] * p['n'] * (1 - f)
    node1 = root['kids'][0] if root.get('kids') else {}
    rep = dict(code=code, stp=os.path.basename(stp), top=re.match(r'([A-Z0-9]+?)A?_', os.path.basename(stp)).group(1), node1=node1.get('mcode', ''),
               n_solid_types=len(parts), n_inst=len(inst), cust_bbox=[round(BB[i + 3] - BB[i], 1) for i in range(3)], cust_kg=round(kg_c, 1), bom_tw=node1.get('tw') or node1.get('uw'),
               our_bbox=None, items=items, std=stdm, cust_only=[{k: v for k, v in p.items() if k not in ('A', 'hw', 'ha', '_s', 'alts')} for p in lone_c], bom_only=lone_b, parts=sorted(({k: v for k, v in p.items() if k not in ('A', 'hw', 'ha', '_s', 'alts')} for p in parts.values()), key=lambda p: -p['kg']))
    try:
        ib = json.load(open(W + '/inst.json'))['bbox']; rep['our_bbox'] = [round(ib[1][i] - ib[0][i], 1) for i in range(3)]
    except Exception: pass
    json.dump(rep, open(R + '/cust3d/compare.json', 'w'), ensure_ascii=False, indent=1)
    json.dump(dict(v=1, stp=rep['stp'], posBytes=pa.nbytes, bbox=BB, parts=meta, map={v[0]: k for k, v in asg.items()}, rep=dict((k, rep[k]) for k in ('top', 'node1', 'cust_bbox', 'our_bbox', 'cust_kg', 'bom_tw', 'n_solid_types', 'n_inst')), items=items, std=stdm,
                   cust_only=[dict(name=p['name'], n=p['n'], dims=p['dims'], kg=p['kg'], std=p['std'], env=p['env'], dup=p.get('dup', False), holes=p['holes']) for p in lone_c], bom_only=lone_b),
              open(W + '/cust3d.json', 'w'), ensure_ascii=False)
    if os.path.isdir(W2): shutil.copyfile(W + '/cust3d.json', W2 + '/cust3d.json')
    print('==', code, '客户', rep['stp'], '| 实体种类', len(parts), '安装件', len(inst), '| 网格 %.1f MB' % ((pa.nbytes + ia.nbytes) / 1e6))
    print('   外形包络 客户', rep['cust_bbox'], '自建', rep['our_bbox'], '| 重量 客户 %.1f kg  BOM %s kg' % (kg_c, rep['bom_tw']))
    print('   对上 %d 件 / BOM 有尺寸行 %d / 客户非标件 %d' % (len(items), len(cand), sum(1 for p in parts.values() if not p['std'])))
    for it in items:
        print('   %-5s %-14s BOM %s×%g  客户 %s×%d %s  对BOM差 %s  对自建差 %s  孔%d %s' % (it['path'], it['zh'][:12], [round(x) for x in it['bom']], it['bomq'], it['cdims'], it['cq'], it['kind'], it['d_bom'], it['d_ours'], it['holes'], ' ⚠ ' + '；'.join(it['flags']) if it['flags'] else ''))
    print('   客户有、BOM 未对上(非标准件)：'); [print('     %-28s ×%d %s %.1fkg t=%.1f 孔%d%s' % (p['name'], p['n'], p['dims'], p['kg'], p['t'], p['holes'], ' (包络体)' if p['env'] else ' (重复体)' if p.get('dup') else '')) for p in lone_c if not p['std']]
    print('   标准件 %d 种 / %d 件' % (sum(1 for p in lone_c if p['std']), sum(p['n'] for p in lone_c if p['std'])))
    print('   标准件对数量：'); [print('     %-5s %-26s BOM %g  客户 %s' % (m['path'], m['name'][:26], m['q'], ('%s ×%d%s' % (m['cust'], m['cq'], '' if m['ok'] else '  ⚠ 数量不符')) if m['cust'] else '— ⚠ 客户三维里没找到')) for m in stdm]
    print('   BOM 有、客户未对上：'); [print('     %-5s %-14s %s %s ×%g' % (b['path'], b['zh'][:12], b['mcode'], [round(x) for x in b['dims']], b['q'])) for b in lone_b]
if __name__ == '__main__': main(*sys.argv[1:3])
