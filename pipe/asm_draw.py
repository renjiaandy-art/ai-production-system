"""AI生产系统 · 部件/焊接件生产图（工程师 2026-12-07：件号、明细表带图号、焊接符号、重要尺寸和公差）
用法: python3 asm_draw.py <项目代号> [部件序号，默认 BOM 第一层所有焊接部件]
读 web/d/<代号>/geo.json + inst.json + mesh.bin(系统里的三维) + book.json(BOM)
输出 projects/<代号>/out/prod/<代号>/<部件零件号>.pdf/_图.dxf，并登记到 work/<代号>_prod.json
做法：
- 三维 → 主视/俯视/左视(第一角画法：俯视在主视下方，左视在主视右侧)，深度缓冲消隐，只画看得见的棱线和轮廓线
- 件号：每个零件在露得最多的视图上引出，圆圈编号 = BOM 序号末位
- 明细表：标题栏上方，序号/图号/名称/数量/材料/单重/总重/备注
- 焊缝：视图上两个零件贴合的地方(相邻像素属于不同零件且深度接近) = 焊缝，按 ISO 2553 画角焊缝符号 a 值=0.7×较薄件厚度
  (胀管连接的冷却管、标准件、外购件不算焊缝)
"""
import os, sys, json, math, collections, glob
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
import proddraw as PD
from drawing_colors import category
from proddraw import Sheet, fmt, tw, TH

from hlr import rotm, extrude_mesh, mesh_edges, VIEWS, project, make_view

def occ_of(o, p):
    """实例路径 '3#0|3.1#0' 里部件 p 那一段(哪一套)"""
    return next((e for e in (o or '').split('|') if e.split('#')[0] == p), None)

def load(code):
    D = '%s/projects/%s/mes/web/d/%s' % (RKM, code, code)
    geo = json.load(open(D + '/geo.json')); inst = json.load(open(D + '/inst.json'))['inst']; mj = json.load(open(D + '/mesh.json'))
    buf = open(D + '/mesh.bin', 'rb').read(); A = np.frombuffer(buf[:mj['posBytes']], np.float32); I = np.frombuffer(buf[mj['posBytes']:], np.uint32)
    parts = []; cache = {}
    for k, p, occ, t, r in inst:
        for j, s in enumerate(geo.get(k, [])):
            ck = (k, j)
            if ck not in cache:
                m = s.get('m')
                if m and m in mj['parts']:
                    o, n, io, ni = mj['parts'][m]; V = A[o:o + n * 3].reshape(-1, 3).astype(float); F = I[io:io + ni * 3].reshape(-1, 3).astype(np.int64)
                    Ef, Es, f1, f2, N = mesh_edges(V, F)
                elif s.get('type') == 'extrude' and s.get('profile'):
                    V, F, Ef = extrude_mesh(s); Es = np.zeros((0, 2), np.int64); f1 = f2 = np.zeros(0, np.int64)
                    N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
                else: cache[ck] = None; continue
                cache[ck] = (V, F, Ef, Es, f1, f2, N, s.get('mat'))
            c = cache[ck]
            if c is None: continue
            V, F, Ef, Es, f1, f2, N, mat = c
            R1 = rotm(s.get('rot') or [0, 0, 0]); T1 = np.array(s.get('pos') or [0, 0, 0], float); R2 = rotm(r); T2 = np.array(t, float)
            W = (V @ R1.T + T1) @ R2.T + T2; NW = N @ (R2 @ R1).T
            parts.append(dict(path=p, V=W, F=F, Ef=Ef, Es=Es, f1=f1, f2=f2, N=NW, mat=mat, occ=occ))
    return parts

def contacts(P, parts, ok):
    """贴合处：相邻像素属于两个不同零件、深度差小 → {(a,b): [像素]}"""
    Z, ID, pix = P['Z'], P['ID'], P['pix']; out = collections.defaultdict(list)
    for dx, dy in ((1, 0), (0, 1)):
        a = ID[:-dx or None, :-dy or None]; b = ID[dx:, dy:]; za = Z[:-dx or None, :-dy or None]; zb = Z[dx:, dy:]
        m = (a >= 0) & (b >= 0) & (a != b) & (np.abs(za - zb) < 3 * pix + 6)
        for i, j in zip(*np.nonzero(m)):
            pa, pb = parts[a[i, j]]['path'], parts[b[i, j]]['path']
            if pa == pb or not (ok(pa) and ok(pb)): continue
            out[tuple(sorted((pa, pb)))].append((i, j))
    return out

def slot(sh, rect, at, w, h, m0=16):
    """视图外圈找空位(件号/焊缝符号太挤时)：返回框左下角"""
    x0, y0, x1, y1 = rect; best = None
    for m in (m0, m0 + 10, m0 + 20, m0 + 30):
        cands = []
        for t in np.linspace(0, 1, 60):
            cands += [(x0 - m - w, y0 + (y1 - y0) * t - h / 2), (x1 + m, y0 + (y1 - y0) * t - h / 2),
                      (x0 + (x1 - x0) * t - w / 2, y1 + m), (x0 + (x1 - x0) * t - w / 2, y0 - m - h)]
        for cx, cy in cands:
            if cx < 28 or cx + w > sh.PW - 7 or cy < 9 or cy + h > sh.PH - 9: continue
            if cx + w > sh.TB[0] - 1 and cy < sh.TB[3] + 1: continue
            if sh.occ.hit(cx, cy, cx + w, cy + h): continue
            d = math.hypot(cx + w / 2 - at[0], cy + h / 2 - at[1])
            if best is None or d < best[0]: best = (d, cx, cy)
        if best: return best[1:]
    return None

def surf_pts(p, step):
    V = p['V']; F = p['F']; T = V[F]
    el = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2); k0 = np.argmax(el, axis=1); r_ = np.arange(len(F))
    P0 = T[r_, k0]; P1 = T[r_, (k0 + 1) % 3]; P2 = T[r_, (k0 + 2) % 3]; base = el[r_, k0]
    hgt = np.linalg.norm(np.cross(P1 - P0, P2 - P0), axis=1) / np.maximum(base, 1e-9)
    out = [V]
    BK = np.array([1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024])
    ns_ = BK[np.minimum(np.searchsorted(BK, np.ceil(base / step)), len(BK) - 1)]; nt_ = BK[np.minimum(np.searchsorted(BK, np.ceil(hgt / step)), len(BK) - 1)]
    for a_, b_ in set(zip(ns_.tolist(), nt_.tolist())):
        if a_ == 1 and b_ == 1: continue
        sel = np.nonzero((ns_ == a_) & (nt_ == b_))[0]; ss, tt = np.meshgrid(np.linspace(0, 1, a_ + 1), np.linspace(0, 1, b_ + 1)); ss = ss.ravel(); tt = tt.ravel()
        B = P0[sel][:, None, :] + (P1[sel] - P0[sel])[:, None, :] * ss[None, :, None]
        out.append((B + (P2[sel][:, None, :] - B) * tt[None, :, None]).reshape(-1, 3))
    return np.vstack(out)

def contacts3d(parts, item_of, ok, vs=6.0):
    """三维贴合 = 焊缝：两个零件表面采样点落在同一/相邻体素 → [(件A, 件B, 体素数, 中位点)]"""
    keys = {}; pts = {}
    for p in parts:
        it = item_of(p['path'])
        if not it or not ok(p['path']): continue
        P = surf_pts(p, vs * 0.8); K = np.round(P / vs).astype(np.int64)
        keys.setdefault(it, []).append(K); pts.setdefault(it, []).append(P)
    enc = lambda K: (K[:, 0] + 100000) * 10 ** 12 + (K[:, 1] + 100000) * 10 ** 6 + (K[:, 2] + 100000)     # 每段 6 位(体素号可能为负)
    U = {}
    for it, ks in keys.items():
        e = np.unique(enc(np.vstack(ks)))                               # 编码与 (x, y, z) 字典序一致，比按行去重快得多
        U[it] = (np.c_[e // 10 ** 12 - 100000, (e // 10 ** 6) % 10 ** 6 - 100000, e % 10 ** 6 - 100000], e)
    out = []; its = sorted(U)
    nb = np.array([[0, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]])
    for i, a in enumerate(its):
        Ka, ea = U[a]; ext_a = np.unique(enc((Ka[:, None, :] + nb[None]).reshape(-1, 3)))
        for b in its[i + 1:]:
            Kb, eb = U[b]
            if Ka.min(0)[0] > Kb.max(0)[0] + 1 or Kb.min(0)[0] > Ka.max(0)[0] + 1: continue
            com = np.intersect1d(ext_a, eb, assume_unique=True)
            if len(com) >= 3:
                c = np.c_[com // 10 ** 12 - 100000, (com // 10 ** 6) % 10 ** 6 - 100000, com % 10 ** 6 - 100000] * vs
                mid = c[np.argmin(np.linalg.norm(c - np.median(c, 0), axis=1))]
                out.append((a, b, len(com), mid, c))
    return out

@category('SYMBOL')
def weld_sym(sh, at, lab, side=1, allround=False, rect=None):
    TB = sh.TB
    """ISO 2553 角焊缝：箭头 → 基准线(实线) + 识别线(虚线) + 三角 + a 值"""
    for R in (14, 19, 25, 32, 40):
        for ang in (50, 130, -50, -130, 70, 110, -70, -110):
            ex = at[0] + R * math.cos(math.radians(ang)); ey = at[1] + R * math.sin(math.radians(ang)); d = 1 if math.cos(math.radians(ang)) > 0 else -1
            Lr = 20; x0, x1 = sorted((ex, ex + d * Lr))
            if not (28 < x0 and x1 < sh.PW - 8 and 10 < ey < sh.PH - 11) or (x1 > TB[0] and ey < TB[3] + 5): continue
            if not sh.lead_ok([at, (ex, ey)], (x0, ey - 4.5, x1, ey + 5)): continue
            sh.line(at, (ex, ey), 'LEAD'); sh.arrow(at, (ex, ey), layer='LEAD'); sh.line((ex, ey), (ex + d * Lr, ey), 'DIM')
            sh.lead_commit([at, (ex, ey), (ex + d * Lr, ey)], (x0 - 1, ey - 3, x1 + 1, ey + 4.5))
            for k in range(4): xa = ex + d * (2 + k * 4.5); sh.line((xa, ey - 1.6), (xa + d * 2.6, ey - 1.6), 'DIM')       # 识别线(虚线)
            cx = ex + d * Lr * 0.55; sh.pl([(cx - 1.6, ey), (cx - 1.6, ey + 3.2), (cx + 1.6, ey)], True, 'DIM')                # 角焊缝三角(箭头侧)
            sh.text(lab, cx - 2.5, ey + 0.4, h=2.5, align='BOTTOM_RIGHT', layer='DIM', occ=False)
            if allround: sh.circle((ex, ey), 1.4, 'DIM')
            return True
    if rect:
        p = slot(sh, rect, at, 22, 8)
        if p:
            d = 1 if p[0] > at[0] else -1; ex, ey = (p[0], p[1] + 3) if d > 0 else (p[0] + 22, p[1] + 3); Lr = 20
            sh.line(at, (ex, ey), 'DIM'); sh.arrow(at, (ex, ey)); sh.line((ex, ey), (ex + d * Lr, ey), 'DIM')
            for k in range(4): xa = ex + d * (2 + k * 4.5); sh.line((xa, ey - 1.6), (xa + d * 2.6, ey - 1.6), 'DIM')
            cx = ex + d * Lr * 0.55; sh.pl([(cx - 1.6, ey), (cx - 1.6, ey + 3.2), (cx + 1.6, ey)], True, 'DIM')
            sh.text(lab, cx - 2.5, ey + 0.4, h=2.5, align='BOTTOM_RIGHT', layer='DIM', occ=False)
            sh.occ.add(p[0], p[1], p[0] + 22, p[1] + 8); return True
    return False

def node_of(book, path):
    def walk(n):
        if n.get('p') == path: return n
        for k in n.get('kids', []):
            r = walk(k)
            if r: return r
    return walk(book['tree'])

def spec_parts(R, code, spec):
    """没进整机三维的部件(盖板等)：按 sub_asm.json 用下料图 DXF 拉伸摆放 → 和整机零件同样的数据"""
    import glob
    from asm3d import read_flat
    out = []
    for it in spec['items']:
        if it.get('rect'):
            w, h = it['rect']; prof = [[0, 0], [w, 0], [w, h], [0, h]]; holes = []
        else:
            fs = glob.glob('%s/out/prod/%s/%s-*-%s.dxf' % (R, code, code, it['path']))
            if not fs: continue
            F = read_flat(fs[0]); prof = [list(p) for p in F['poly'].exterior.coords]
            holes = [{'c': [x, y], 'r': r} for x, y, r in F['circles']] + [{'pts': [list(p) for p in i.coords]} for i in F['poly'].interiors]
        V, Fc, Ef = extrude_mesh({'profile': prof, 'holes': holes, 'depth': it.get('t', 5)})
        N = np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
        Rm = rotm(it.get('rot') or [0, 0, 0]); W = V @ Rm.T + np.array(it.get('pos') or [0, 0, 0], float)
        out.append(dict(path=it['path'], V=W, F=Fc, Ef=Ef, Es=np.zeros((0, 2), np.int64), f1=np.zeros(0, np.int64), f2=np.zeros(0, np.int64), N=N @ Rm.T, mat=None))
    return out

def main(code, only=None):
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code)
    book = json.load(open(D + '/book.json')); allparts = load(code)
    prodf = '%s/work/%s_prod.json' % (R, code); prod = json.load(open(prodf)) if os.path.exists(prodf) else {}
    PROC = json.load(open(R + '/process.json')) if os.path.exists(R + '/process.json') else {}
    targets = []
    def walk(n):
        if n.get('k') == 'assembly' or (n.get('kids') and n.get('p') and any(k.get('g') for k in n['kids'])): targets.append(n)
        for k in n.get('kids', []): walk(k)
    walk(book['tree'])
    if only: targets = [t for t in targets if t['p'] in only.split(',')]
    SUB = json.load(open(R + '/sub_asm.json')) if os.path.exists(R + '/sub_asm.json') else {}
    for nd in targets:
        pre = nd['p'] + '.'
        parts = [p for p in allparts if p['path'].startswith(pre)]
        oc = [occ_of(q.get('occ'), nd['p']) for q in parts]; first = next((x for x in oc if x), None)   # 一台装几套：图上只画一套(工程师 12-09)
        if first: parts = [q for q, x in zip(parts, oc) if x in (first, None)]
        if nd['p'] in SUB: parts = spec_parts(R, code, SUB[nd['p']]); PROC = dict(PROC, asm_notes=SUB[nd['p']].get('notes') or [])
        if len(parts) < 2:                                              # 一套里只有一个零件(如吹扫口盖板组件)：不出装配图，直接用零件图(工程师 12-09)
            pfx = (nd.get('pn') or '')[:len(nd.get('pn') or '') - len(nd['p'])]; kk = lambda k: k.get('pn') or (pfx + k['p'])
            kid = next((k for k in nd.get('kids', []) if kk(k) in prod), None)
            if kid and nd.get('pn') and prod.get(nd['pn'], {}).get('kind', 'assembly') == 'assembly':
                e = dict(prod[kk(kid)]); e['notes'] = list(e.get('notes') or []) + ['本组件只有一个零件(%s)，按零件图生产' % kid['p']]; prod[nd['pn']] = e
                for f_ in glob.glob('%s/out/prod/%s/%s_装配*' % (R, code, nd['pn'])): os.remove(f_)
            continue
        import site_rules
        if site_rules.hook('assembly_sheet', code, nd, R, prod, default=False): continue
        draw_asm(code, R, book, nd, parts, prod, PROC)
    json.dump(prod, open(prodf, 'w'), ensure_ascii=False)
    def put(n):                                                         # 生产图纸页签直接显示焊接图(book.json 里登记)
        if n.get('pn') in prod: n['prod'] = prod[n['pn']]
        for k in n.get('kids', []): put(k)
    put(book['tree']); json.dump(book, open(D + '/book.json', 'w'), ensure_ascii=False, separators=(',', ':'))

def center_lines(sh, code, nd, parts, projs, to_sheet, S, Rm, lo, hi):
    """国标细点画线(GB/T 4457.4)：整体对称中心线、圆孔/圆口中心线、管/杆轴线；超出轮廓 3mm"""
    D_ = '%s/projects/%s/mes/web/d/%s' % (RKM, code, code)
    geo = json.load(open(D_ + '/geo.json')); inst = json.load(open(D_ + '/inst.json'))['inst']
    pref = nd['p'] + '.'
    circ = []; axes = []; first = next((occ_of(o, nd['p']) for k, p, o, t, r in inst if (p == nd['p'] or p.startswith(pref)) and occ_of(o, nd['p'])), None)
    for k, p, occ, t, r in inst:
        if not (p == nd['p'] or p.startswith(pref)): continue
        if first and occ_of(occ, nd['p']) not in (first, None): continue
        for s in geo.get(k, []):
            if s.get('type') != 'extrude': continue
            R1 = rotm(s.get('rot') or [0, 0, 0]); T1 = np.array(s.get('pos') or [0, 0, 0], float); R2 = rotm(r); T2 = np.array(t, float)
            nrm = Rm @ (R2 @ R1 @ np.array([0, 0, 1.0]))
            for h in s.get('holes', []):
                if 'r' not in h or h['r'] < 6: continue
                c = Rm @ ((np.array([h['c'][0], h['c'][1], 0.0]) @ R1.T + T1) @ R2.T + T2)
                circ.append((c, nrm, h['r'], s.get('depth') or 0))
    try:
        A = json.load(open('%s/projects/%s/asm.json' % (RKM, code)))['parts']
        for path, v in A.items():
            if not (path.startswith(pref)): continue
            for it in (v.get('inst') or [v]):
                A2M = lambda q: np.array([q[0], q[2], -q[1]], float)          # 装配坐标(X,Y,Z 上) → 网格坐标(X,上,-Y)
                tb = it.get('tube') or (v.get('tube') if it is v else None)
                if tb: axes.append((Rm @ A2M(tb['p0']), Rm @ A2M(tb['p1']), tb['od'] / 2))
                rg = it.get('ring')
                if rg: circ.append((Rm @ A2M(np.array(rg['c'], float) + np.array(rg['axis'], float) * rg['w'] / 2), Rm @ A2M(rg['axis']), rg['r_out'], rg['w']))
    except Exception: pass
    # 整体对称(按零件包围盒成对)
    bbs = [(p['V'].min(0), p['V'].max(0)) for p in parts]; ctr = (lo + hi) / 2; sym = []
    for k in range(3):
        ok = 0
        for a, b in bbs:
            ma, mb = a.copy(), b.copy(); ma[k], mb[k] = 2 * ctr[k] - b[k], 2 * ctr[k] - a[k]
            if any(np.all(np.abs(ma - c) < 3) and np.all(np.abs(mb - d) < 3) for c, d in bbs): ok += 1
        sym.append(ok >= 0.85 * len(bbs))
    seen = set()
    for v, P in projs.items():
        U, V_, Dv = [np.asarray(x, float) for x in VIEWS[v]]
        f = lambda q: to_sheet(v, (q @ U - P['u0']) / P['pix'], (q @ V_ - P['v0']) / P['pix'])
        a0 = f(lo); a1 = f(hi); x0, x1 = sorted((a0[0], a1[0])); y0, y1 = sorted((a0[1], a1[1]))
        for k in range(3):
            if not sym[k]: continue
            e = np.eye(3)[k]; c = f(ctr)
            if abs(e @ U) > 0.99: sh.line((c[0], y0 - 3), (c[0], y1 + 3), 'CENTER')
            elif abs(e @ V_) > 0.99: sh.line((x0 - 3, c[1]), (x1 + 3, c[1]), 'CENTER')
        for c3, n3, r, dep in circ:
            c = f(c3); rp = r / S
            if abs(n3 @ Dv) > 0.99:
                key = (v, round(c[0], 1), round(c[1], 1))
                if key in seen or rp < 1.2: continue
                seen.add(key); e = rp + 3
                sh.line((c[0] - e, c[1]), (c[0] + e, c[1]), 'CENTER'); sh.line((c[0], c[1] - e), (c[0], c[1] + e), 'CENTER')
            elif abs(n3 @ Dv) < 0.02 and rp >= 2:                          # 侧面看：孔轴线(穿过板厚)
                d2 = np.array([n3 @ U, n3 @ V_]); d2 /= (np.linalg.norm(d2) or 1)
                L = max(dep, 1) / S / 2 + 3
                c2 = f(c3 - n3 * dep / 2)
                sh.line((c2[0] - d2[0] * L, c2[1] - d2[1] * L), (c2[0] + d2[0] * L, c2[1] + d2[1] * L), 'CENTER')
        for p0, p1, r in axes:
            a = f(p0); b = f(p1); L = math.dist(a, b)
            if L < 2:
                e = r / S + 3; sh.line((a[0] - e, a[1]), (a[0] + e, a[1]), 'CENTER'); sh.line((a[0], a[1] - e), (a[0], a[1] + e), 'CENTER'); continue
            u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
            sh.line((a[0] - u[0] * 3, a[1] - u[1] * 3), (b[0] + u[0] * 3, b[1] + u[1] * 3), 'CENTER')


# ---------- 剖切字母、视图标题最后定位(自检同一套判据：不压字、不被线穿) ----------
import drawcheck as DC
from ezdxf.enums import TextEntityAlignment as _TA

@category('SECTION')
def cut_mark(sh, v, P_, to_sheet, D, ctr, R, S, letter):
    """WD.mark 画剖切符号；记下每端的字母和它的粗短线/箭头，出图前 settle() 再给字母找位置"""
    n0 = len(list(sh.m))
    import weld_detail as WD_
    ok = WD_.mark(sh, v, P_, to_sheet, D, ctr, R, S, letter)
    if ok:
        new = list(sh.m)[n0:]
        arr = [e for e in new if e.dxftype() == 'LINE' and e.dxf.layer == 'DIM']
        bars = [e for e in new if e.dxftype() == 'LWPOLYLINE']
        txt = [e for e in new if e.dxftype() == 'TEXT']
        for a_, b_, t_ in zip(arr, bars, txt):
            p = [np.array(q[:2], float) for q in b_.get_points('xy')]
            out = p[-1] - p[0]; out /= (np.linalg.norm(out) or 1)
            sh.__dict__.setdefault('labels', []).append(dict(kind='mark', ent=t_, h=3.0, b=np.array((a_.dxf.start[0], a_.dxf.start[1]), float), e=np.array((a_.dxf.end[0], a_.dxf.end[1]), float), t=out))
    return ok

def _pseg(p, a, b):
    a = np.asarray(a, float); b = np.asarray(b, float); d = b - a; L2 = d @ d
    k = 0 if L2 < 1e-12 else min(1, max(0, (np.asarray(p) - a) @ d / L2)); return float(np.linalg.norm(np.asarray(p) - (a + d * k)))

def _clip(a, b, r):
    """线段 ab 落在矩形 r 内的参数区间 (t0, t1)，不相交 → None"""
    t0, t1 = 0.0, 1.0; dx, dy = b[0] - a[0], b[1] - a[1]
    for p_, q_ in ((-dx, a[0] - r[0]), (dx, r[2] - a[0]), (-dy, a[1] - r[1]), (dy, r[3] - a[1])):
        if abs(p_) < 1e-12:
            if q_ < 0: return None
            continue
        t = q_ / p_
        if p_ < 0: t0 = max(t0, t)
        else: t1 = min(t1, t)
        if t0 > t1: return None
    return t0, t1

def settle(sh):
    """出图前最后一步：视图标题、剖切字母放到不压字、不进件号圈、不被线穿的地方(判据同 drawcheck T1/T2/T3)；原位没问题的不动。
    标题：本视图上方(不进别的视图，至少一截在视图正上方)离原位最近的空位；上方被别的视图的尺寸/符号占满了才放视图下方。
    字母：本剖切符号粗短线/箭头旁 9mm 内，离自己的箭头比离别的剖切箭头近，离首选位置(箭头外侧)最近的空位。
    字母周围全是图线(密排管束、孔阵里)：按 GB/T 4458.4「图线穿过数字处断开」把字母框里的轮廓/细线断开，
    挑代价最小的位置(框里的线端/拐角、整个藏进框里的小图形都加代价)；尺寸线、引线、焊缝符号、圆不断。"""
    labs = sh.__dict__.get('labels') or []
    if not labs: return
    texts, segs, rings = [], [], []
    for e in list(sh.m):
        o = dict(texts=[], segs=[], dims=[], circles=[], solids=[]); DC.collect([e], o)
        for t in o['texts']: t['ent'] = e; texts.append(t)
        for s in o['segs']: segs.append((s[0], s[1], s[2], e))
        for cx_, cy_, r_, L_ in o['circles']:
            if L_ in ('DIM', 'LEAD') and r_ >= 2.5: rings.append((cx_, cy_, r_))     # 件号圈：字母/标题不进圈里
    PW, PH, TB = sh.PW, sh.PH, sh.TB
    views = [l['rect'] for l in labs if l['kind'] == 'title']
    anchors = [(l['b'], l['e']) for l in labs if l['kind'] == 'mark']
    SB = [None]
    def sbox():                                                          # 线段包围盒(numpy 粗筛，密图上几万条线)
        if SB[0] is None or SB[0][1] != len(segs) or SB[0][2] is not segs[-1][3]:
            A = np.array([(min(q[0][0], q[1][0]), min(q[0][1], q[1][1]), max(q[0][0], q[1][0]), max(q[0][1], q[1][1])) for q in segs] or np.zeros((0, 4)))
            SB[0] = (A, len(segs), segs[-1][3] if segs else None)
        return SB[0][0]
    TBX = [None]
    def tbox():
        if TBX[0] is None: TBX[0] = np.array([t['box'] for t in texts] or np.zeros((0, 4)), float)
        return TBX[0]
    def test(s, x, y, h, me, gap=2.0):                                   # gap：和别的字至少隔开(字母挨着读成一个，如 A3A7)
        box = DC.text_box(s, x, y, h, 0, 0.5, 0.5)
        if box[0] < 27 or box[1] < 7 or box[2] > PW - 7 or box[3] > PH - 7 or DC.ov(box, (TB[0] - 1, TB[1], TB[2], TB[3] + 1)) > 0: return None
        pb = (box[0] - gap, box[1] - 0.4, box[2] + gap, box[3] + 0.4); bi = (box[0] + 0.15, box[1] + 0.15, box[2] - 0.15, box[3] - 0.15)
        T = tbox(); mt = (T[:, 0] < pb[2]) & (T[:, 2] > pb[0]) & (T[:, 1] < pb[3]) & (T[:, 3] > pb[1]) if len(T) else []
        tx = [texts[i] for i in np.nonzero(mt)[0] if texts[i]['ent'] is not me] if len(T) else []
        tx += [r_ for r_ in rings if math.hypot(max(pb[0] - r_[0], 0, r_[0] - pb[2]), max(pb[1] - r_[1], 0, r_[1] - pb[3])) < r_[2]]
        A = sbox(); m = (A[:, 0] <= bi[2]) & (A[:, 2] >= bi[0]) & (A[:, 1] <= bi[3]) & (A[:, 3] >= bi[1]) if len(A) else []
        sg = [segs[i] for i in np.nonzero(m)[0] if segs[i][2] != 'FRAME' and DC.seg_box(segs[i][0], segs[i][1], bi)] if len(A) else []
        return box, tx, sg
    def move(l, x, y):
        e = l['ent']; e.set_placement((x, y), align=_TA.MIDDLE_CENTER)
        for t in texts:
            if t['ent'] is e:
                t['box'] = DC.text_box(t['s'], x, y, l['h'], 0, 0.5, 0.5); t['obb'] = DC.text_obb(t['s'], x, y, l['h'], 0, 0.5, 0.5)
        TBX[0] = None
    def cuttable(gb):
        """字母框 gb 里的图线能不能断开(GB/T 4458.4：图线穿过数字处断开)：只断轮廓/细线(直线、无宽度无圆弧的多段线)，尺寸线/引线/焊缝符号/圆不断。
        → (要断的线段, 代价)；代价：框里的线端/拐角(丢位置信息) 每个 3，整个藏进框里的小图形(丢图形) 每个 20"""
        A = sbox(); pad = 3.0
        m = (A[:, 0] <= gb[2] + pad) & (A[:, 2] >= gb[0] - pad) & (A[:, 1] <= gb[3] + pad) & (A[:, 3] >= gb[1] - pad)
        near = [segs[i] for i in np.nonzero(m)[0] if segs[i][2] != 'FRAME']
        hit = [g for g in near if DC.seg_box(g[0], g[1], gb)]
        for g in hit:
            en = g[3]; ty = en.dxftype()
            if g[2] not in ('OUT', 'THIN', 'HIDDEN', 'CENTER', '0'): return None, g[2]
            if ty == 'LWPOLYLINE':
                if (en.dxf.get('const_width', 0) or 0) > 0 or any(abs(p_[4]) > 1e-9 for p_ in en.get_points('xyseb')): return None, '粗线/圆弧'
            elif ty != 'LINE': return None, ty
        inside = lambda p: gb[0] <= p[0] <= gb[2] and gb[1] <= p[1] <= gb[3]
        key = lambda p: (int(round(p[0] * 10)), int(round(p[1] * 10)))
        grid = collections.defaultdict(list)
        for k, g in enumerate(near):
            grid[key(g[0])].append(k); grid[key(g[1])].append(k)
        def nbr(p):
            kx, ky = key(p); return [k for dx in (-1, 0, 1) for dy in (-1, 0, 1) for k in grid.get((kx + dx, ky + dy), ())]
        par = list(range(len(near)))
        def fd(i):
            while par[i] != i: par[i] = par[par[i]]; i = par[i]
            return i
        for k, g in enumerate(near):
            for p in g[:2]:
                for j in nbr(p): par[fd(j)] = fd(k)
        comp = collections.defaultdict(list)
        for k, g in enumerate(near): comp[fd(k)].append(g)
        hidden = sum(1 for c in comp.values() if any(DC.seg_box(g[0], g[1], gb) for g in c) and all(inside(g[0]) and inside(g[1]) for g in c))
        ends = 0; idx = {id(g): k for k, g in enumerate(near)}
        for g in hit:
            for p, o in ((g[0], g[1]), (g[1], g[0])):
                if not inside(p): continue
                nb = [near[j] for j in set(nbr(p)) if near[j] is not g and (math.dist(near[j][0], p) < 0.12 or math.dist(near[j][1], p) < 0.12)]
                if len(nb) != 1: ends += 1; continue
                k = nb[0]; o2 = k[1] if math.dist(k[0], p) < 0.12 else k[0]
                u = np.subtract(o, p); v_ = np.subtract(o2, p); nu, nv = np.linalg.norm(u), np.linalg.norm(v_)
                if nu > 1e-9 and nv > 1e-9 and (u @ v_) / nu / nv > -0.64: ends += 0.5     # 拐角(>50°)
        return hit, 3.0 * ends + 20.0 * hidden
    def cur(l):
        p = l['ent'].get_placement()[1]; return float(p[0]), float(p[1])
    for l in sorted(labs, key=lambda l: l['kind'] != 'title'):
        s = l['ent'].dxf.text; h = l['h']; w = DC.tw(s, h); me = l['ent']
        x, y = cur(l); r = test(s, x, y, h, me)
        if r and not r[1] and not r[2]: continue
        if l['kind'] == 'title':
            x0, y0, x1, y1 = l['rect']; px, py = l['pref']; cands = []
            for yy in list(np.arange(y1 + 1 + h / 2, y1 + 40, 1.0)) + list(np.arange(y0 - 12, y0 - 45, -1.0)):   # 先在视图上方找；上方被别的视图的尺寸占满了才放视图下方
                for xx in np.arange(x0 - 30, x1 + 30.1, 2.0):
                    bx = (xx - w / 2, yy - h / 2, xx + w / 2, yy + h / 2)
                    if any(DC.ov((bx[0] - 2, bx[1] - 2, bx[2] + 2, bx[3] + 2), vr) > 0 for vr in views if vr != l['rect']): continue
                    if bx[2] < x0 + 3 or bx[0] > x1 - 3: continue                    # 标题至少有一截在视图正上/下方
                    cands.append((abs(xx - px) * 0.5 + abs(yy - py) + (1000 if yy < y0 else 0), xx, yy))
            for _, xx, yy in sorted(cands):
                r = test(s, xx, yy, h, me)
                if r and not r[1] and not r[2]: move(l, xx, yy); break
            else: print('  标题找不到空位', s)
            continue
        b, e_, t_ = l['b'], l['e'], l['t']; d = e_ - b; d /= (np.linalg.norm(d) or 1)
        mid = (b + e_) / 2; pref = e_ + d * (h / 2 + 0.6) + t_ * (w / 2 + 0.4)
        cands = []
        for i in np.arange(-6, 9.1, 0.5):
            for j in np.arange(-5, 9.1, 0.5):
                q = b + t_ * i + d * j
                if np.linalg.norm(q - mid) > 9: continue
                if any(_pseg(q, a2, b2) < _pseg(q, b, e_) - 0.01 for a2, b2 in anchors if not (a2 is b)): continue   # 离别的剖切箭头更近 → 会认错，不要
                cands.append((float(np.linalg.norm(q - pref)), q))
        cands.sort(key=lambda c: c[0]); best = None; why = collections.Counter()
        for sc, q in cands:
            r = test(s, q[0], q[1], h, me)
            if not r: why['框外'] += 1; continue
            if r[1]: why['压字'] += 1; continue
            if not r[2]: best = (sc, q, []); break
            if best is not None and sc >= best[0]: continue               # 代价只会在 sc 上再加，不可能更优；后面仍要找完全空的位置
            box = r[0]; gb = (box[0] - 0.5, box[1] - 0.5, box[2] + 0.5, box[3] + 0.5)
            cut, bad = cuttable(gb)
            if cut is not None:
                c2 = sc + 0.2 * len(set(id(g[3]) for g in cut)) + bad
                if best is None or c2 < best[0]: best = (c2, q, cut)
            else: why['线不能断:' + bad] += 1
        if best is None: print('  字母找不到空位', s, len(cands), dict(why.most_common(4))); continue
        _, q, cut = best; move(l, float(q[0]), float(q[1]))
        if cut:
            box = DC.text_box(s, q[0], q[1], h, 0, 0.5, 0.5); gb = (box[0] - 0.5, box[1] - 0.5, box[2] + 0.5, box[3] + 0.5)
            ents_ = []
            for g in cut:
                if not any(g[3] is x for x in ents_): ents_.append(g[3])
            for en in ents_:
                mine = [q_ for q_ in segs if q_[3] is en]; att = dict(layer=en.dxf.layer)
                for k in ('linetype', 'lineweight', 'color', 'ltscale'):
                    if en.dxf.hasattr(k): att[k] = en.dxf.get(k)
                view = sh.views.get(en)
                segs[:] = [q_ for q_ in segs if q_[3] is not en]; sh.m.delete_entity(en)
                for a, c, L, _ in mine:                                   # 整条线(多段线拆成直线)：框外的部分留下
                    iv = _clip(a, c, gb)
                    pieces = [(a, c)] if iv is None else [(a, (a[0] + (c[0] - a[0]) * iv[0], a[1] + (c[1] - a[1]) * iv[0])), ((a[0] + (c[0] - a[0]) * iv[1], a[1] + (c[1] - a[1]) * iv[1]), c)]
                    for u_, v_ in pieces:
                        if math.dist(u_, v_) > 0.05:
                            n_ = sh.m.add_line(u_, v_, dxfattribs=att)
                            if view: sh.views[n_] = view
                            segs.append((u_, v_, L, n_))
            print('  字母 %s 处断开图线 %d 条(代价 %.1f)' % (s, len(ents_), best[0]))

def draw_asm(code, R, book, nd, parts, prod, PROC):
    kids = {k['p']: k for k in nd.get('kids', [])}
    def item(path): return kids.get('.'.join(path.split('.')[:len(nd['p'].split('.')) + 1]))
    def welded(path):
        k = item(path)
        if not k: return False
        if k.get('k') in ('standard', 'purchased') or k.get('c') in ('std', 'buy'): return False
        if 'TUBE' in (k.get('rt') if isinstance(k.get('rt'), list) else []) or '铝管' in (k.get('n') or ''): return False
        return True
    def thick(path):
        k = item(path) or {}
        if k.get('thickness'): return float(k['thickness'])
        import re
        m = re.findall(r'(\d+(?:\.\d+)?)', (k.get('sp2') or k.get('n') or '').split(' ')[-1])
        return min(float(x) for x in m) if m else 5.0
    allp = np.vstack([p['V'] for p in parts]); lo = allp.min(0); hi = allp.max(0); ext = hi - lo
    Rm_used = np.eye(3)
    if ext[2] * ext[1] > ext[0] * ext[1] * 1.05:                          # 主视图取投影面最大的方向(左视面大就把模型转 90°)
        Rm = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float); Rm_used = Rm
        for p in parts: p['V'] = p['V'] @ Rm.T; p['N'] = p['N'] @ Rm.T
        allp = np.vstack([p['V'] for p in parts]); lo = allp.min(0); hi = allp.max(0); ext = hi - lo
    nlist = len([k for k in kids.values() if k.get('c') != 'skip'])
    RH = 5.5; sep_list = nlist > 8                                       # A3 上明细表长：单独一张(RJ 12-09 统一 A3，视图要大)
    list_h = 0 if sep_list else RH * (nlist + 1) + 2
    notes = ['焊接件未注尺寸公差按 ISO 13920-B，未注形位公差按 ISO 13920-F（客户图纸要求）',
             '未注焊缝为连续角焊缝，焊脚高度 z = 1.2×较薄件厚度；焊缝不得有裂纹、气孔、咬边、未焊透',
             '组对后先点焊定位，复核总体尺寸和对角线(差 ≤3)后再满焊；焊后清渣、去飞溅、矫正变形']
    if PROC.get('late_weld') and nd.get('k') == 'assembly' and nd.get('rw'): notes.append('焊接顺序：' + nd['rw'].split('焊接顺序：')[-1].split('；按')[0][:170])
    notes += PROC.get('asm_notes') or []
    if any('管板' in (k.get('n') or '') for k in kids.values()): notes.append('两端管板对应管孔同轴，孔位置度 Ø0.6；穿管前用芯棒检查，冷却管胀管连接不焊')
    notes += ['焊缝符号按 ISO 2553：实线侧三角 = 箭头侧角焊缝，上下都有三角 = 双面角焊缝，z 为焊脚高度，尾部 n处 = 相同焊缝的数量',
              '内部焊缝 xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx']
    nh = PD.notes_h(notes); notes.pop()
    # 区域：左侧大区放视图，右侧标题栏上方放明细表
    W1, H1, W3 = ext[0], ext[1], ext[2]                                  # 主视 X×Y，俯视 X×Z，左视 Z×Y
    def place(S, PW, PH):
        TBx = (PW - 195, 5, PW - 5, 61); area = (29, max(66, 10 + nh), PW - 7, PH - 13); list_top = TBx[3] + list_h
        forb = [(TBx[0] - 2, 5, PW - 5, list_top + 2), (25, 5, TBx[0], area[1])]
        fx0 = area[0] + 16; fy0 = area[3] - 16 - H1 / S
        rects = {'front': (fx0, fy0, fx0 + W1 / S, fy0 + H1 / S), 'top': (fx0, fy0 - 24 - W3 / S, fx0 + W1 / S, fy0 - 24),
                 'left': (fx0 + W1 / S + 28, fy0, fx0 + W1 / S + 28 + W3 / S, fy0 + H1 / S)}
        if W3 / S < 8: rects.pop('left')                               # 薄件(盖板)：左视没意义，只出主视+俯视
        for k, (a0, b0, a1, b1) in rects.items():
            e = (a0 - 14, b0 - 14, a1 + 4, b1 + 14)
            if e[0] < 27 or e[2] > PW - 6 or e[1] < 7 or e[3] > PH - 10: return None
            if any(not (e[2] < f[0] or e[0] > f[2] or e[3] < f[1] or e[1] > f[3]) for f in forb): return None
        return rects
    for size, (PW_, PH_) in (('A3', (420.0, 297.0)),):                 # 图纸统一 A3(RJ 12-09)
        S = next((s_ for s_ in PD.SCALES if s_ >= 1 and place(s_, PW_, PH_)), None)
        tgt = next((s_ for s_ in PD.SCALES if s_ >= max(ext) / 170), PD.SCALES[-1])        # 工程师 12-08：视图要大，客户原图 A1 1:10 左右
        if S: break
    if not S: size, PW_, PH_, S = 'A3', 420.0, 297.0, PD.SCALES[-1]
    rects = place(S, PW_, PH_) or place(PD.SCALES[-1], PW_, PH_)
    print('  外形', [round(x) for x in ext], '明细', nlist, '图幅', size, '比例', S)
    pix = S * 0.3
    sh = Sheet(size); TB = sh.TB
    sh.occ.add(25, 5, TB[0], 10 + nh)
    org = {k: (r[0], r[1]) for k, r in rects.items()}
    names = {'front': '主视图', 'top': '俯视图', 'left': '左视图'}
    projs = {}; late_titles = []; late_dims = []
    # 工程师 12-08：箱体类焊接件主视图按原图画成 A-A 全剖视(沿长度方向从中间剖开，看得见内部孔板/条板)
    import weld_detail as WD
    ctr3 = (lo + hi) / 2; Uf, Vf, Df = [np.asarray(x, float) for x in VIEWS['front']]
    hid = 0
    try:
        P0 = project(parts, 'front', pix); vis = set(item(parts[i]['path'])['p'] for i in np.unique(P0['ID'][P0['ID'] >= 0]) if item(parts[i]['path']))
        hid = len([k for k in kids.values() if welded(k['p']) and k['p'] not in vis and any(p['path'] == k['p'] or p['path'].startswith(k['p'] + '.') for p in parts)])
    except Exception: pass
    main_sec = hid >= 3 and ext[0] > 1.5 * ext[2]
    for v in rects:
        if v == 'front' and main_sec:
            P = project(parts, v, pix, zr=(ctr3 @ Df + 0.05, np.inf)); projs[v] = P; ox, oy = org[v]
            secs = {}
            for p in parts:
                it = item(p['path'])
                if not it: continue
                g = WD.slice_part(p, ctr3, Uf, Vf, Df, 1e6)
                if g is not None and not g.is_empty: secs[it['p']] = WD.unary_union([secs[it['p']], g]) if it['p'] in secs else g
            uc, vc = ctr3 @ Uf, ctr3 @ Vf
            for i_, (k_, g) in enumerate(sorted(secs.items())):
                g = WD.affinity.translate(WD.affinity.scale(g, 1 / S, 1 / S, origin=(0, 0)), ox + (uc - P['u0']) / S, oy + (vc - P['v0']) / S)
                for pg in getattr(g, 'geoms', [g]):
                    if pg.geom_type != 'Polygon': continue
                    sh.pl(list(pg.exterior.coords), True, 'OUT')
                WD.hatch(sh, g, 45 if i_ % 2 == 0 else 135)
            names = dict(names, front='A-A')
        else:
            P = project(parts, v, pix); projs[v] = P; ox, oy = org[v]
        for pi, sg in P['segs'].items():
            for a, b in sg:
                sh.line((ox + a[0] * pix / S, oy + a[1] * pix / S), (ox + b[0] * pix / S, oy + b[1] * pix / S))
        sh.occ.add(ox, oy, ox + P['w'] / S, oy + P['h'] / S)
        late_titles.append(('%s  %s' % (names[v], PD.sc_txt(S)), ox + P['w'] / S / 2, oy + P['h'] / S + (15 if v == 'front' else 5)))   # 最后再画，躲开剖切符号(工程师 12-08：字不压线)
        tt_ = late_titles[-1]; rb_ = (tt_[1] - PD.tw(tt_[0], 3.5) / 2, tt_[2] - 1.8, tt_[1] + PD.tw(tt_[0], 3.5) / 2, tt_[2] + 1.8)
        sh.occ.add(*rb_); sh.tocc.append(rb_); late_titles[-1] = tt_ + (rb_, (ox, oy, ox + P['w'] / S, oy + P['h'] / S))
    def to_sheet(v, i, j):
        P = projs[v]; ox, oy = org[v]; return (ox + i * P['pix'] / S, oy + j * P['pix'] / S)
    try: center_lines(sh, code, nd, parts, projs, to_sheet, S, Rm_used, lo, hi)
    except Exception as e: print('  中心线失败', repr(e)[:160])
    # 总体尺寸
    for v, (wv, hv) in [x for x in (('front', (W1, H1)), ('top', (W1, W3)), ('left', (W3, H1))) if x[0] in rects]:
        ox, oy = org[v]; w = projs[v]['w'] / S; h = projs[v]['h'] / S
        rw_ = (ox + w / 2 - PD.tw(fmt(round(wv))) / 2, oy - 9 + 0.3, ox + w / 2 + PD.tw(fmt(round(wv))) / 2, oy - 9 + 0.7 + PD.TH + 0.3)
        rh_ = (ox - 9 - 0.7 - PD.TH - 0.3, oy + h / 2 - PD.tw(fmt(round(hv))) / 2, ox - 9 - 0.3, oy + h / 2 + PD.tw(fmt(round(hv))) / 2)
        sh.tocc += [rw_, rh_]                                           # 先占住默认位置，件号/字母/引线都避开
        late_dims.append((ox, oy, w, h, fmt(round(wv)), fmt(round(hv)), rw_, rh_))
        sh.occ.add(ox - 12, oy - 12, ox + w, oy); sh.occ.add(ox - 12, oy, ox, oy + h)
    # 主要零件定位尺寸(主视图上方链式)：大件(管板、端板)的位置
    big = []
    for k in kids.values():
        ps = [p for p in parts if p['path'] == k['p'] or p['path'].startswith(k['p'] + '.')]
        if not ps or not welded(k['p']): continue
        V = np.vstack([p['V'] for p in ps]); e = V.max(0) - V.min(0)
        if e[0] < 0.1 * ext[0] and e[1] > 0.5 * ext[1]: big.append(((V[:, 0].min() + V[:, 0].max()) / 2 - lo[0], k['p']))
    if big:
        xs = sorted(set(round(x, 0) for x, _ in big)); vals = [0.0] + [x for x in xs if 1 < x < ext[0] - 1] + [ext[0]]
        ox, oy = org['front']; hh = projs['front']['h'] / S
        for a, b in zip(vals, vals[1:]):
            sh.dim((ox + a / S, oy + hh), (ox + b / S, oy + hh), (ox + a / S, oy + hh + 8), 0, fmt(round(b - a)))
        sh.occ.add(ox, oy + hh, ox + projs['front']['w'] / S, oy + hh + 12)
    # 件号：每个 BOM 项在露得最多的视图上标一次
    cnt = {}
    for v, P in projs.items():
        ID = P['ID']
        for pi in np.unique(ID[ID >= 0]):
            it = item(parts[pi]['path'])
            if not it: continue
            n = int((ID == pi).sum()); key = it['p']
            if n > cnt.get(key, (0,))[0]: cnt[key] = (n, v, pi)
    for key, (n, v, pi) in sorted(cnt.items(), key=lambda kv: [int(x) for x in kv[0].split('.')]):
        P = projs[v]; ii, jj = np.nonzero(P['ID'] == pi)
        mu, mv = np.median(ii), np.median(jj); k = np.argmin((ii - mu) ** 2 + (jj - mv) ** 2)
        at = to_sheet(v, ii[k], jj[k]); c = [(at[0] - org[v][0]) - P['w'] / S / 2, (at[1] - org[v][1]) - P['h'] / S / 2]
        ang = math.degrees(math.atan2(c[1], c[0]))
        if not sh.balloon(at, key.split('.')[-1], pref=(ang, ang + 25, ang - 25)) and False:
            p = slot(sh, rects[v], at, 8, 8)
            if p:
                cx, cy = p[0] + 4, p[1] + 4; k_ = 4 / max(math.hypot(cx - at[0], cy - at[1]), 1e-6)
                sh.line(at, (cx - (cx - at[0]) * k_, cy - (cy - at[1]) * k_), 'DIM'); sh.m.add_circle(at, 0.6, dxfattribs={'layer': 'DIM'})
                sh.circle((cx, cy), 4, 'DIM'); sh.text(key.split('.')[-1], cx, cy, h=3.5); sh.occ.add(p[0], p[1], p[0] + 8, p[1] + 8)
    # 焊缝：三维贴合处；看得见的在视图上画焊缝符号，看不见的(内部)进焊缝表
    welds = contacts3d(parts, lambda pth: (item(pth) or {}).get('p'), welded)
    nweld = 0; table = []
    for a, b, n, mid, c in sorted(welds, key=lambda w: -w[2]):
        aval = max(3, round(1.2 * min(thick(a), thick(b))))                  # 焊脚高度 z = 1.2×最薄板(工程师 12-08)
        Lw = n * 6.0 / 2                                                 # 粗估焊缝长(体素带宽约 2)
        placed = False
        for v in [x for x in ('front', 'left', 'top') if x in projs]:
            P = projs[v]; U_, V_, D_ = VIEWS[v]
            for q in [mid] + [c[k] for k in np.linspace(0, len(c) - 1, min(12, len(c))).astype(int)]:
                i = (q @ U_ - P['u0']) / P['pix']; j = (q @ V_ - P['v0']) / P['pix']
                ii, jj = int(round(i)), int(round(j))
                if not (0 <= ii < P['nx'] and 0 <= jj < P['ny']): continue
                if q @ D_ <= P['Z'][ii, jj] + 3 * P['pix']:
                    if weld_sym(sh, to_sheet(v, i, j), 'z%d' % aval): placed = True; nweld += 1     # 只用短引线；远处的不硬拉长线(节点图里都有)
                    break
            if placed: break
        table.append((a, b, aval, Lw, placed))
    print('  焊缝', len(welds), '标出', nweld)
    # 明细表
    lsh = Sheet(size) if sep_list else None; msh = sh
    if lsh: sh = lsh
    x0, x1 = TB[0], TB[2]; cols = [('序号', 10), ('图号', 40), ('名称', 46), ('数量', 11), ('材料', 27), ('单重', 15), ('总重', 15), ('备注', 26)]
    y = TB[3]; sh.line((x0, y + RH), (x1, y + RH), 'THIN')
    xx = x0
    for nm, w in cols: sh.text(nm, xx + w / 2, y + RH / 2, h=2.5, occ=False); sh.line((xx, y), (xx, y + RH * (nlist + 1)), 'THIN'); xx += w
    sh.line((x1, y), (x1, y + RH * (nlist + 1)), 'FRAME')
    rows = [k for k in sorted(kids.values(), key=lambda k: [int(x) for x in k['p'].split('.')]) if k.get('c') != 'skip']
    for i, k in enumerate(rows):
        yy = y + RH * (i + 1); sh.line((x0, yy + RH), (x1, yy + RH), 'THIN')
        no = k.get('no') or ('%s-%s' % (nd.get('no') or '', k['p'].split('.')[-1]) if k.get('k') == 'part' or k.get('c') == 'raw' else (k.get('mc') or ''))
        mat = (k.get('material') or (k.get('sp') or '').split(',')[-1] or '').strip('_ ')
        uw = k.get('uw') or 0; q = k.get('q') or 0
        rmk = '后焊' if k['p'] in ((PROC.get('late_weld') or {}).get('parts_resolved') or []) else ('胀管' if '铝管' in (k.get('n') or '') else ('标准件' if k.get('c') == 'std' else ''))
        vals = [k['p'].split('.')[-1], no, k.get('n') or '', fmt(q), mat, fmt(uw) if uw else '', fmt(round(uw * q, 2)) if uw else '', rmk]
        xx = x0
        for (nm, w), v_ in zip(cols, vals):
            h = 2.5 if tw(v_, 2.5) < w - 1 else max(1.6, 2.5 * (w - 1) / max(tw(v_, 2.5), 1))
            sh.text(v_, xx + w / 2, yy + RH / 2, h=h, occ=False); xx += w
    sh.occ.add(x0, y, x1, y + RH * (nlist + 1))
    sh.line((x0, y + RH * (nlist + 1)), (x1, y + RH * (nlist + 1)), 'FRAME')
    if lsh: sh.text('明细表', (x0 + x1) / 2, y + RH * (nlist + 1) + 5, h=3.5)
    sh = msh
    # 节点剖视(工程师 12-08)：每处焊缝横截一刀，剖面 + 焊脚 + 引线符号；主视图画剖切符号；放不下的放第 2 张
    import weld_detail as WD
    # 整体剖视(工程师 12-08：三视图表达不全的组件加一个视图；被挡住的用剖视)
    item_p = lambda pth: (item(pth) or {}).get('p')
    missing = [k['p'] for k in kids.values() if k['p'] not in cnt and welded(k['p']) and any(p['path'] == k['p'] or p['path'].startswith(k['p'] + '.') for p in parts)]
    fsec = WD.full_section(parts, item_p, missing) if missing else None
    dets = WD.plan(welds, thick)
    for d in dets: d['R'] = 20 * next((s_ for s_ in PD.SCALES if s_ >= d['R'] / 20), PD.SCALES[-1])
    dets = [d for d in dets if WD.sections(parts, lambda pth: (item(pth) or {}).get('p'), d)]
    L0 = 0; marks_at = []
    if main_sec and 'top' in projs:                                     # 俯视图上画 A-A 剖切位置
        half = abs(np.asarray(VIEWS['top'][0], float) @ (hi - lo)) / 2
        cut_mark(sh, 'top', projs['top'], to_sheet, Df, ctr3, half + 3 * S, S, 'A'); L0 = 1
    if fsec:
        fsec['letter'] = WD.LETTERS[L0]; L0 += 1
        for v in [x for x in ('front', 'top', 'left') if x in projs]:
            ext_ = (fsec['HI'] - fsec['LO']) / 2
            U_, V_, _ = VIEWS[v]; half = abs(np.asarray(U_, float) @ ext_) if abs(np.asarray(V_, float) @ np.asarray(VIEWS[fsec['v']][2], float)) > 0.9 else abs(np.asarray(V_, float) @ ext_)
            if cut_mark(sh, v, projs[v], to_sheet, np.asarray(VIEWS[fsec['v']][2], float), fsec['ctr'], half + 3 * S, S, fsec['letter']): break
    dets.sort(key=lambda d: (d['ctr'][1] < (lo[1] + hi[1]) / 2, d['ctr'][0]))
    for k, d in enumerate(dets):
        d['letter'] = WD.LETTERS[k + L0]; d['S'] = next((s_ for s_ in PD.SCALES if s_ >= d['R'] / 20), PD.SCALES[-1]); d['R'] = 20 * d['S']
        cand = []
        for v in [x for x in ('front', 'top', 'left') if x in projs]:
            U_, V_, D_ = VIEWS[v]; Dd = np.asarray(d['view'][2], float)
            if abs(np.asarray(D_, float) @ Dd) > 0.15: continue
            P_ = projs[v]; q = to_sheet(v, (d['ctr'] @ U_ - P_['u0']) / P_['pix'], (d['ctr'] @ V_ - P_['v0']) / P_['pix'])
            cand.append((sum(1 for m in marks_at if math.dist(m, q) < 14), v, q))
        for _, v, q in sorted(cand, key=lambda c: c[0]):
            if cut_mark(sh, v, projs[v], to_sheet, d['view'][2], d['ctr'], d['R'], S, d['letter']): marks_at.append(q); break
    # 视图标题、总尺寸最后画：数字/标题不压剖切符号和引线，压到就往外挪
    mocc = sh.__dict__.get('mocc', [])
    def clear(bx, own=None):
        ov = lambda r: not (bx[2] < r[0] or bx[0] > r[2] or bx[3] < r[1] or bx[1] > r[3])
        return not any(ov(r) for r in mocc) and not any(PD._seg_box(p, q, bx, 0.2) for p, q in sh.lsegs) and not any(ov(r) for r in sh.tocc if r is not own and r not in mocc)
    for txt, x, y, own, vr_ in late_titles:
        w_ = PD.tw(txt, 3.5)
        for dy in (0, 4, 8, 12, 16, 20, 24, -4):
            for dx in (0, -15, 15, -30, 30, -45, 45, -60, 60):
                bx = (x + dx - w_ / 2, y + dy - 1.8, x + dx + w_ / 2, y + dy + 1.8)
                if clear(bx, own): break
            else: continue
            break
        if not clear(bx, own): dx = dy = 0
        sh.__dict__.setdefault('labels', []).append(dict(kind='title', ent=sh.text(txt, x + dx, y + dy, h=3.5), h=3.5, rect=vr_, pref=(x, y)))
    for ox, oy, w, h, tw_, th_, rw_, rh_ in late_dims:
        for off in (9, 14, 19, 24):
            bx = (ox + w / 2 - PD.tw(tw_) / 2, oy - off + 0.3, ox + w / 2 + PD.tw(tw_) / 2, oy - off + 0.7 + PD.TH + 0.3)
            if clear(bx, rw_): break
        else: off = 9
        loc_ = None
        if not clear(bx, rw_):                                          # 换层也躲不开(竖着的剖切符号)：数字沿尺寸线挪开
            for sx in (-12, 12, -24, 24, -36, 36):
                bx = (ox + w / 2 + sx - PD.tw(tw_) / 2, oy - off + 0.3, ox + w / 2 + sx + PD.tw(tw_) / 2, oy - off + 0.7 + PD.TH + 0.3)
                if clear(bx, rw_): loc_ = (ox + w / 2 + sx, oy - off + 0.7 + PD.TH / 2); break
        sh.dim((ox, oy), (ox + w, oy), (ox, oy - off), 0, tw_, loc_)
        for off2 in (9, 14, 19, 24):
            bx = (ox - off2 - 0.7 - PD.TH - 0.3, oy + h / 2 - PD.tw(th_) / 2, ox - off2 - 0.3, oy + h / 2 + PD.tw(th_) / 2)
            if clear(bx, rh_): break
        else: off2 = 9
        sh.dim((ox, oy), (ox, oy + h), (ox - off2, oy), 90, th_)
    if dets:
        notes.append('每处焊缝在节点剖视图 %s-%s ~ %s-%s 中用引线标注(剖切位置见视图上的剖切符号，涂黑三角为焊缝截面)；焊接方法 135(MAG)' % (dets[0]['letter'], dets[0]['letter'], dets[-1]['letter'], dets[-1]['letter']))
    nh = PD.notes_h(notes); sheets = [sh] + ([lsh] if lsh else []); cur = sh; nh_cur = nh
    if fsec:
        fw, fh = (np.ptp(np.vstack([p['V'] for p in parts]) @ np.asarray(VIEWS[fsec['v']][0], float)) / S, np.ptp(np.vstack([p['V'] for p in parts]) @ np.asarray(VIEWS[fsec['v']][1], float)) / S)
        sp = WD.find_spot(sh, fw + 30, fh + 30, nh)
        if not sp: cur = Sheet(size); sheets.append(cur); nh_cur = 0; sp = WD.find_spot(cur, fw + 30, fh + 30, 0)
        if sp:
            try: WD.render_full(cur, parts, item_p, fsec, S, (sp[0] + 15, sp[1] + 15), fsec['letter'], missing)
            except Exception as e: print('  整体剖视失败', repr(e)[:160])
            print('  整体剖视', fsec['v'], '切到', fsec['cut'], '补件号', missing)
    for d in dets:
        sp = None
        for shx in sheets:                                              # 先填第 1 张的空白，满了再往后
            sp = WD.find_spot(shx, 88, 82, nh if shx is sh else 0)
            if sp: cur = shx; break
        if not sp:
            cur = Sheet(size); sheets.append(cur); sp = WD.find_spot(cur, 88, 82, 0)
        if not sp: continue
        cc = ((sp[0] + sp[2]) / 2, (sp[1] + sp[3]) / 2 - 4)
        start = len(cur.m)
        try: WD.render(cur, parts, lambda pth: (item(pth) or {}).get('p'), thick, d, cc, d['S'], d['letter'], None)
        except Exception as e: print('  节点失败', d['letter'], repr(e)[:120])
        cur.view(start, d['S'], cc)
    print('  节点剖视', len(dets), '图纸张数', len(sheets))
    pn = nd.get('pn') or '%s-%s' % (code, nd.get('no'))
    info = dict(name=nd.get('n'), dno=(nd.get('no') or '') + ' 焊接图', size=size, mat='组焊件', qty=nd.get('tq') or 1, kg=round(sum((k.get('uw') or 0) * (k.get('q') or 0) for k in rows), 1), S=S, notes=notes, sheets=len(sheets))
    iso_ok = False
    for shx in ([sh] + sheets[1:][-1:]):
        try: iso_ok = PD.fill_iso(shx, parts, PD.notes_h(notes) if shx is sh else 0, label='轴测图', forward=(-1.0, -0.75, -1.0), up=(0, 1, 0))
        except Exception as e: print('轴测图失败', repr(e)[:120])
        if iso_ok: break
    base = '%s/out/prod/%s/%s_装配' % (R, code, pn); os.makedirs(os.path.dirname(base), exist_ok=True)
    for k, shx in enumerate(sheets):
        shx.frame(dict(info, sheet_no=k + 1, notes=notes if k == 0 else []))
        try:
            settle(shx)                                                 # 标题/剖切字母先按规则找空位(之后 save 里 relax 只挪还压着的字)
        except Exception as e: print('  标题/字母避让失败', repr(e)[:160])
        shx.save(base if k == 0 else base + '%d' % (k + 1))
    if len(sheets) > 1:
        import fitz
        doc = fitz.open(base + '.pdf')
        for k in range(1, len(sheets)):
            d2 = fitz.open(base + '%d.pdf' % (k + 1)); doc.insert_pdf(d2); d2.close(); os.remove(base + '%d.pdf' % (k + 1))
        doc.save(base + '.tmp.pdf'); doc.close(); os.replace(base + '.tmp.pdf', base + '.pdf')
    ent = prod.get(pn) or {'files': [], 'kind': 'assembly', 'notes': [], 'warn': [], 'src': '三维', 'v': 5}
    ent['files'] = [f for f in ent['files'] if not f['f'].endswith('_装配')] + [{'f': pn + '_装配', 'label': '焊接/装配图', 'qty': nd.get('tq') or 1, 'scale': '1:%s' % fmt(S), 'size': size, 'cut': False}]
    ent['kind'] = ent.get('kind') or 'assembly'; prod[pn] = ent
    print(code, nd['p'], nd.get('n'), '比例 1:%s' % fmt(S), '件号', len(cnt), '焊缝符号', nweld)

if __name__ == '__main__': main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
