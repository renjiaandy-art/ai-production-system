"""AI生产系统 · 按图装配三维（钣金折弯 + 整机摆放）
用法: cadenv/bin/python3 pipe/asm3d.py <项目代号> [数据目录]
  规格: projects/<代号>/asm.json（人读图写的装配规格，见 docs/装配规格说明）
  零件几何: projects/<代号>/out/prod/<代号>/<pn>.dxf（下料图本身：CUT 层=外形/孔，BEND 层=折弯线）
  输出: 数据目录(默认 projects/<代号>/mes/web/d/<代号>)下 geo.json / inst.json / book.json / mesh.bin 改为整机装配模式
  （输出时转成查看器的 Y 朝上坐标；asm.json 里一律按 Z 朝上写）
坐标约定（每台在 asm.json 的 frame 里写清楚）：X 沿机长，Y 横向，Z 向上，单位 mm。
零件局部坐标：下料图平面 x,y（以外形包围盒左下角为原点），z = 板厚方向 0..t。
摆放: axes=[局部x,局部y,局部z 对应的整机方向]，如 ["+Y","+Z","-X"]；左手系(行列式-1)时自动把零件沿局部 y 镜像。
      anchor={"flat":[x,y,z], "world":[X,Y,Z]}：零件上一点(展开平面坐标，折弯件按基准面)对到整机一点。
折弯: fold={"base":基准段序号, "deg":[每条折弯线的角度…]}，折弯线按位置从小到大排；角度正=朝局部 +z 方向折起。
依附: on={"part":"1.1","flat":[s,l],"x":"l"} 贴在另一零件(折弯件)展开图某点的外表面上（z 朝外）。
型材/管: box / tubes 见规格说明。"""
import os, sys, json, math, glob, collections
import numpy as np
import ezdxf
from shapely.geometry import Polygon, LineString, Point, box as sbox, MultiPolygon
from shapely.ops import polygonize, unary_union

RKM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AX = {'+X': (1, 0, 0), '-X': (-1, 0, 0), '+Y': (0, 1, 0), '-Y': (0, -1, 0), '+Z': (0, 0, 1), '-Z': (0, 0, -1)}

# ---------------- 几何小工具 ----------------
def euler_xyz(R):
    """旋转矩阵 → three.js Euler 'XYZ'（度）"""
    m13 = max(-1.0, min(1.0, R[0, 2])); y = math.asin(m13)
    if abs(m13) < 0.9999999: x = math.atan2(-R[1, 2], R[2, 2]); z = math.atan2(-R[0, 1], R[0, 0])
    else: x = math.atan2(R[2, 1], R[1, 1]); z = 0.0
    return [round(math.degrees(v), 6) for v in (x, y, z)]
def M4(R=None, t=None):
    M = np.eye(4)
    if R is not None: M[:3, :3] = R
    if t is not None: M[:3, 3] = t
    return M
def rot_axis(axis, ang):
    c, s = math.cos(ang), math.sin(ang)
    if axis == 'x': return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == 'y': return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])

# ---------------- 读下料图 ----------------
def read_flat(dxf):
    """→ dict(outer=Polygon(含非圆开口), circles=[(x,y,r)], bends=[(('v'|'h'), 位置)], t=None)，坐标已平移到外形包围盒左下角"""
    # 只读回与此版本下料轮廓匹配的折弯记录，避免将折弯线送入切割机。
    from cut_output import bend_lines
    d = ezdxf.readfile(dxf); ls, circ, bl = [], [], bend_lines(dxf)
    # 部分签审原件只有 0 层。仅从已核准的下料图读几何，保持交付文件原样。
    if {e.dxf.layer for e in d.modelspace()}=={'0'}:
        from pathlib import Path
        from cut_output import digest,inspect_cut
        import site_rules
        p = Path(dxf)
        spec = site_rules.verify(p.parent.name)
        signed = spec.get('plates',{}).get(p.stem)
        shop = spec.get('shop_cuts',{}).get(p.stem)
        if shop:
            from recheck import profile_digest
            if profile_digest(p) != spec['cut_profiles'][p.stem]['geometry']:
                raise site_rules.ReviewRequired('实切图形不符 '+p.stem)
        if shop or (signed and digest(p)==signed['cut']):
            inspect_cut(p,(shop or signed)['size'])
            for entity in d.modelspace():
                entity.dxf.layer = 'CUT'
    for e in d.modelspace():
        L = e.dxf.layer.upper(); ty = e.dxftype()
        if L == 'CUT' and ty == 'LINE': ls.append(LineString([(round(e.dxf.start.x, 3), round(e.dxf.start.y, 3)), (round(e.dxf.end.x, 3), round(e.dxf.end.y, 3))]))
        elif L == 'CUT' and ty == 'CIRCLE': circ.append((e.dxf.center.x, e.dxf.center.y, e.dxf.radius))
        elif L == 'CUT' and ty == 'ARC':
            # True DXF arcs are kept in the cutter file. Tessellate only the preview, matching the 0.001 mm snap used for line endpoints.
            pts = [(round(v.x, 3), round(v.y, 3)) for v in e.flattening(0.002)]
            ls.extend(LineString([a, b]) for a, b in zip(pts, pts[1:]) if a != b)
        elif L == 'CUT' and ty == 'LWPOLYLINE':
            p = [(round(x, 3), round(y, 3)) for x, y, *_ in e.get_points()]
            if e.closed: p.append(p[0])
            ls += [LineString([p[i], p[i + 1]]) for i in range(len(p) - 1) if p[i] != p[i + 1]]
        elif L == 'BEND' and ty == 'LINE': bl.append(((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)))
    polys = sorted((Polygon(P.exterior) for P in polygonize(unary_union(ls))), key=lambda P: -P.area) if ls else []   # 按外轮廓围的范围排(框类零件内孔面积比框边大)
    big = max(circ, key=lambda c: c[2]) if circ else None
    if big and (not polys or Point(big[0], big[1]).buffer(big[2]).area > polys[0].area * 1.05):   # 圆板：最大的圆就是外形
        outer = Point(big[0], big[1]).buffer(big[2], 32); circ = [c for c in circ if c is not big]
        polys = [outer] + polys
    if not polys: raise ValueError('下料图没有封闭外形: ' + dxf)
    outer = polys[0]; inner = [P for P in polys[1:] if P.within(outer.buffer(0.01)) and P.area < outer.area * 0.98]
    # 外形内的小封闭环 = 非圆开口
    keep = []
    for P in inner:
        if any(P.within(Q) for Q in inner if Q is not P and Q.area > P.area): continue
        keep.append(P)
    poly = Polygon(outer.exterior.coords, [P.exterior.coords for P in keep])
    x0, y0, _, _ = poly.bounds
    from shapely.affinity import translate
    poly = translate(poly, -x0, -y0)
    bends = []
    for (a, b) in bl:
        if abs(a[0] - b[0]) < 0.01: bends.append(('v', round(a[0] - x0, 3)))
        elif abs(a[1] - b[1]) < 0.01: bends.append(('h', round(a[1] - y0, 3)))
        else: raise ValueError('斜折弯线暂不支持: %s' % dxf)
    return dict(poly=poly, circles=[(x - x0, y - y0, r) for x, y, r in circ], bends=sorted(set(bends), key=lambda b: (b[0], b[1])))

# ---------------- 折弯：展开 → 各面 + 变换 ----------------
def fold(F, t, spec):
    """返回 faces=[(Polygon(展开坐标), circles, T 4x4 展开坐标→零件局部)]；无折弯时一个面 T=I"""
    bends = F['bends']; poly = F['poly']; circles = F['circles']
    if not bends or not spec: return [(poly, circles, np.eye(4))]
    o = bends[0][0]
    if any(b[0] != o for b in bends): raise ValueError('折弯线需全部平行')
    pos = [b[1] for b in bends]; deg = spec['deg']
    if len(deg) != len(pos): raise ValueError('折弯角个数 %d ≠ 折弯线 %d (%s)' % (len(deg), len(pos), pos))
    x0, y0, x1, y1 = poly.bounds; lo, hi = (x0, x1) if o == 'v' else (y0, y1)
    cuts = [lo - 1] + pos + [hi + 1]; n = len(cuts) - 1; base = spec.get('base', None)
    strips = []
    for i in range(n):
        S = sbox(cuts[i], y0 - 1, cuts[i + 1], y1 + 1) if o == 'v' else sbox(x0 - 1, cuts[i], x1 + 1, cuts[i + 1])
        strips.append(poly.intersection(S))
    if base is None: base = max(range(n), key=lambda i: strips[i].area)
    T = [None] * n; T[base] = np.eye(4); h = t / 2
    axis = 'y' if o == 'v' else 'x'
    def hinge(bpos, ang):            # 绕折弯线(板厚中面)转 ang
        c = np.array([bpos, 0, h]) if o == 'v' else np.array([0, bpos, h])
        return M4(t=c) @ M4(rot_axis(axis, ang)) @ M4(t=-c)
    for i in range(base + 1, n):     # 正侧：+x(+y) 一侧往 +z 抬 → 绕 y 转 -θ(绕 x 转 +θ)
        th = math.radians(deg[i - 1]); T[i] = T[i - 1] @ hinge(pos[i - 1], -th if o == 'v' else th)
    for i in range(base - 1, -1, -1):
        th = math.radians(deg[i]); T[i] = T[i + 1] @ hinge(pos[i], th if o == 'v' else -th)
    faces = []
    for i in range(n):
        g = strips[i]
        for P in (g.geoms if isinstance(g, MultiPolygon) else [g]):
            if P.is_empty or P.area < 1: continue
            cs = [c for c in circles if P.buffer(-0.001).contains(Point(c[0], c[1]))]
            faces.append((P, cs, T[i]))
    return faces

# ---------------- 摆放 ----------------
def placement(axes, mirror_flat_y=None):
    R = np.array([AX[a] if isinstance(a, str) else np.array(a, float) / np.linalg.norm(a) for a in axes], float).T   # 列 = 局部 x,y,z 在整机里的方向（可写 ±X/±Y/±Z 或任意向量，如斜板）
    if np.linalg.det(R) > 0: return R, None
    D = np.diag([1, -1, 1]); return R @ D, D               # 左手系：先把零件沿局部 y 镜像
def shapes_of(faces, Mpart, t, mirrorD, H):
    """faces → geo shapes（每个面一个 extrude，pos/rot 已含整机变换）"""
    out = []
    for P, cs, T in faces:
        if mirrorD is not None:                            # 镜像：y → H - y（几何本身翻过来，变换保持纯旋转）
            from shapely.affinity import scale as sscale
            P = sscale(P, 1, -1, origin=(0, H / 2)); cs = [(x, H - y, r) for x, y, r in cs]
            Fm = np.diag([1, -1, 1, 1]); Fm[1, 3] = H; T = Fm @ T @ Fm    # 折弯变换也镜像
        M = Mpart @ T
        R, p = M[:3, :3], M[:3, 3]
        ext = list(P.exterior.coords)[:-1]
        if Polygon(ext).exterior.is_ccw is False: ext = ext[::-1]
        holes = [{'c': [round(x, 3), round(y, 3)], 'r': round(r, 3)} for x, y, r in cs]
        for I in P.interiors:
            pts = list(I.coords)[:-1]
            if len(pts) >= 3: holes.append({'pts': [[round(x, 3), round(y, 3)] for x, y in pts]})
        out.append({'type': 'extrude', 'profile': [[round(x, 3), round(y, 3)] for x, y in ext], 'holes': holes, 'depth': t,
                    'pos': [round(v, 3) for v in p], 'rot': euler_xyz(R)})
    return out

def main(code, D=None):
    R0 = '%s/projects/%s' % (RKM, code); D = D or '%s/mes/web/d/%s' % (R0, code)
    import site_rules, shop_cut
    spec = site_rules.verify(code)
    drill_keys = {}
    if spec.get('process'):
        with open(R0+'/process.json') as stream:
            drill_keys = json.load(stream).get('shop_cut_diameters',{})
    S = json.load(open(R0 + '/asm.json'))
    book = json.load(open(D + '/book.json')); geo = json.load(open(D + '/geo.json'))
    nodes = {}
    def walk(o): nodes[o['p']] = o; [walk(k) for k in o.get('kids', [])]
    walk(book['tree'])
    TH = {}                                # BOM 板厚
    def wk(n): TH[n.get('path')] = n.get('H'); [wk(k) for k in n.get('kids', [])]
    wk(json.load(open('%s/work/%s.json' % (R0, code)))['root'])
    inst, placed, report = [], set(), []
    world_faces = {}                       # 依附用：part → [(face Polygon, T_world, t)]
    mesh_parts = {}                        # 管束等合成网格
    order = S.get('order') or list(S['parts'])
    for path in order:
        sp = S['parts'][path]; o = nodes.get(path)
        if o is None: report.append('%s BOM 里没有这一项' % path); continue
        pn = o.get('pn')
        if not pn:                                             # 子组件里的板：按下料图文件名找
            fs = glob.glob('%s/out/prod/%s/%s-*-%s.dxf' % (R0, code, code, path)); pn = os.path.basename(fs[0])[:-4] if fs else '%s-%s' % (code, path)
        t = float(sp.get('t') or TH.get(path) or 0)
        items = sp.get('inst') or [sp]
        for k, it in enumerate(items):
            it = dict(sp, **it) if it is not sp else sp
            key = '%s~a%d' % (pn, k)
            if it.get('direct_brep'):
                # No planar host or synthetic folding for a verified formed solid.
                if not it.get('formed_brep') or len(items) != 1:
                    raise ValueError('Invalid formed part '+path)
                geo[key]=[]
            elif 'round_handle' in it: geo[key]=[]
            elif it.get('analytic_profile'):
                if len(items) != int(o['q']):
                    raise ValueError('Review assembly count ' + path)
                model, points, ids = checked_instance(it, D, code, path, pn, k)
                mesh_parts[model['m']] = (points, ids)
                geo[key] = [model]
                if k == 0:
                    geo[pn] = [model]
            elif 'box' in it:                                    # 型材/扁钢：box=[min],[max]
                (a, b) = it['box']; a = np.array(a, float); b = np.array(b, float); sz = b - a
                geo[key] = [{'type': 'extrude', 'profile': [[0, 0], [sz[0], 0], [sz[0], sz[1]], [0, sz[1]]], 'holes': [], 'depth': sz[2], 'pos': list(map(float, a)), 'rot': [0, 0, 0]}]
            elif 'bar' in it or 'tube' in it or 'ring' in it:  # 斜放扁钢/单根空心管/圆环(工程师 12-07：罩内支撑件)
                P_, I_ = prim_mesh(it); mk = 'pr:%s:%d' % (path, k); mesh_parts[mk] = (P_, I_)
                geo[key] = [{'type': 'mesh', 'm': mk, 'profile': [[0, 0], [1, 0], [1, 1]], 'depth': 1, 'mat': 'al' if 'tube' in it and it['tube'].get('al') else 'steel', 'pos': [0, 0, 0], 'rot': [0, 0, 0]}]
            elif 'tubes' in it:                                # 管束：在参考板的孔位上沿某轴拉管
                tb = it['tubes']; ref = world_faces[tb['ref']]; d0 = tb['hole_d']; L = tb['len']; od = tb['od']; ax = AX[tb['axis']]
                cen = []
                for P, cs, Tw, tt in ref:
                    for x, y, r in cs:
                        if abs(2 * r - d0) < 0.2: cen.append((Tw @ np.array([x, y, tt / 2, 1]))[:3])
                pos, idx = tube_mesh(cen, ax, tb['start'], L, od, tb.get('wall', 1.0))
                mk = 'tb:%s' % path; mesh_parts[mk] = (pos, idx)
                geo[key] = [{'type': 'mesh', 'm': mk}]
                report.append('%s 冷却管 %d 根（BOM %s）' % (path, len(cen), o.get('q')))
            else:
                dxf = '%s/out/prod/%s/%s.dxf' % (R0, code, pn)
                if pn in spec.get('shop_cuts',{}) or path in drill_keys:
                    dxf = shop_cut.formed(dxf)
                F = read_flat(dxf); x0, y0, x1, y1 = F['poly'].bounds; H = y1
                F = site_rules.hook('flat_instance', code, path, it, dxf, F, read_flat, default=F)
                faces = fold(F, t, it.get('fold'))
                Rm, Dm = placement(it['axes'])
                if 'on' in it:                                 # 贴在另一零件(折弯件)的展开图某点外表面
                    on = it['on']; host = world_faces[on['part']]; s_, l_ = on['flat']
                    hit = next(((P, Tw, tt) for P, cs, Tw, tt in host if Polygon(P.exterior).buffer(0.5).contains(Point(s_, l_))), None)   # 依附点常在开口中心，忽略孔
                    if hit is None: raise ValueError('%s 依附点不在 %s 上' % (path, on['part']))
                    P, Tw, tt = hit; inside = on.get('side') == 'in'
                    pw = (Tw @ np.array([s_, l_, 0 if inside else tt, 1]))[:3]
                    Sv, Lv, Nv = Tw[:3, 0], Tw[:3, 1], Tw[:3, 2] * (-1 if inside else 1)
                    xv = {'s': Sv, '-s': -Sv, 'l': Lv, '-l': -Lv}[on.get('x', 's')]; yv = np.cross(Nv, xv)
                    Rm = np.stack([xv, yv, Nv], 1); Dm = None
                    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                    Mpart = M4(Rm, pw - Rm @ np.array([cx, cy, 0]))
                else:
                    fl = np.array(it['anchor']['flat'] + [0] * (3 - len(it['anchor']['flat'])), float)
                    if Dm is not None: fl = np.array([fl[0], H - fl[1], fl[2]])
                    Mpart = M4(Rm, np.array(it['anchor']['world'], float) - Rm @ fl)
                geo[key] = shapes_of(faces, Mpart, t, Dm, H)
                if it.get('precise_anchor'):
                    if Dm is not None or len(faces)!=1 or len(geo[key])!=1:
                        raise ValueError('Expected a single flat plate '+path)
                    geo[key][0]['pos']=(Mpart @ faces[0][2])[:3,3].tolist()
                wf = []
                for P, cs, T in faces:
                    if Dm is not None:
                        Fm = np.diag([1, -1, 1, 1]); Fm[1, 3] = H; wf.append((P, cs, Mpart @ Fm @ T @ Fm, t))
                    else: wf.append((P, cs, Mpart @ T, t))
                world_faces.setdefault(path, []).extend(wf)
            occ = '|'.join('%s#0' % '.'.join(path.split('.')[:i + 1]) for i in range(len(path.split('.')) - 1)) + ('|' if '.' in path else '') + '%s#%d' % (path, k)
            inst.append([key, path, occ, [0, 0, 0], [0, 0, 0]]); placed.add(path)
    # 查看器沿用 Y 朝上(three.js)：整机 Z 朝上 → 绕 X 转 -90°（X 不变，Z→Y，Y→-Z）
    Q = rot_axis('x', -math.pi / 2)
    for row in inst:
        for sh in geo[row[0]]:
            if sh['type'] == 'extrude':
                sh['pos'] = [round(v, 9 if S['parts'][row[1]].get('precise_anchor') else 3) for v in Q @ np.array(sh['pos'], float)]; sh['rot'] = euler_xyz(Q @ rot_from_euler(sh['rot']))
    mesh_parts = {k: ((p @ Q.T).astype(np.float32), i) for k, (p, i) in mesh_parts.items()}
    # 合成网格写进 mesh.bin（premesh.py 之后还会追加多孔板网格）
    if mesh_parts: write_mesh(D, mesh_parts)
    # 包围盒
    allp = []
    for row in inst:
        for s in geo[row[0]]:
            if s['type'] == 'extrude':
                Rr = rot_from_euler(s['rot']); p0 = np.array(s['pos'])
                for x, y in s['profile'][::max(1, len(s['profile']) // 16)]:
                    for z in (0, s['depth']): allp.append(Rr @ np.array([x, y, z]) + p0)
    allp = np.array(allp)
    old = json.load(open(D + '/inst.json'))
    json.dump({'v': old.get('v', 1), 'mode': 'asm', 'bbox': [allp.min(0).round(1).tolist(), allp.max(0).round(1).tolist()], 'inst': inst, 'loc': {}},
              open(D + '/inst.json', 'w'), ensure_ascii=False)
    json.dump(geo, open(D + '/geo.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    if any("formed_brep" in sp for sp in S["parts"].values()):
        import formed_brep
        formed_brep.apply(R0, code, D, S)
    if any("round_handle" in sp for sp in S["parts"].values()):
        import round_handle
        round_handle.apply(code,D,S)
    try:
        import geo_step; geo_step.attach(code)                         # 补精确实体：网页导出 STEP/IGES 给设计师在 CAD 里改
    except Exception as e: print('补精确实体失败', e)
    # book：去掉“未装配/平铺”标记，记录未摆放的零件
    unplaced = []
    for p, o in nodes.items():
        o.pop('tray', None); o.pop('lay', None); o.pop('up', None)
        if o.get('g') and p not in placed and not o.get('kids'): unplaced.append(p)
    for k in book.get('order', []):
        k.pop('up', None)
        if k['p'] in unplaced: k['up'] = 1
    book['asm'] = {'src': S.get('src', ''), 'note': S.get('note', '')}
    for path, sp in S['parts'].items():
        if path in nodes and sp.get('why'): nodes[path]['aw'] = sp['why']
    json.dump(book, open(D + '/book.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    print('%s 装配：%d 个实例，%d 项已摆放，未摆放 %s' % (code, len(inst), len(placed), unplaced or '无'))
    for r in report: print('  ' + r)
    print('  整机外形 %s' % (allp.max(0) - allp.min(0)).round(0).tolist())

def rot_from_euler(e):
    x, y, z = [math.radians(v) for v in e]
    return rot_axis('x', x) @ rot_axis('y', y) @ rot_axis('z', z)

def checked_instance(it, directory, code, path, pn, k):
    """Build web preview and accompanying editable STEP from one verified solid."""
    import cadquery as cq
    kind = it['analytic_profile']
    if kind == 'round_lug':
        # Three tangent arcs and the 30 degree tangent. Work in XZ, extrude along -Y.
        r, a = it['radius'], math.sqrt(3) * it['radius']
        x = it['width_to_chamfer'] - a
        h, l = it['height'], it['length']
        w = (cq.Workplane('XZ').moveTo(x, 0).lineTo(l, 0).lineTo(l, h)
             .lineTo(r, h).radiusArc((0, h-r), -r).lineTo(0, a)
             .radiusArc((r/2, a/2), -r).lineTo(x-r/2, r-a/2)
             .radiusArc((x, 0), -r).close())
        part = w.extrude(it['t']).cut(cq.Workplane('XZ').center(*it['hole']).circle(it['d']/2).extrude(it['t'])).val()
        if it['opposite']:
            part = part.rotate((0, 0, 0), (0, 0, 1), 180)
        part = part.translate(tuple(it['origin']))
    elif kind == 'tap_block':
        l, w, t = it['size']
        part = (cq.Workplane('XY').box(l, w, t, centered=(True, True, False))
                .faces('>Z').workplane().hole(it['drill']).val().translate(tuple(it['origin'])))
    elif kind == 'rolled_arc':
        from geo_step import prim_solid
        part = cq.Shape.cast(prim_solid(it))
    else:
        import site_rules
        part = site_rules.hook('analytic', kind, it, code, path, cq)
        if part is None: raise ValueError('Unknown analytic profile ' + kind)
    if not part.isValid() or len(part.Solids()) != 1 or abs(part.Volume()-it['verified_volume']) > .001:
        raise ValueError('Review assembly solid ' + path)
    s = part.Solids()[0]
    fn = 'stp/%s_a%d.step' % (pn, k)
    os.makedirs(os.path.join(directory, 'stp'), exist_ok=True)
    s.rotate((0, 0, 0), (1, 0, 0), -90).exportStep(os.path.join(directory, fn))
    verts, tris = s.tessellate(0.002, 0.035)
    xyz = np.array([v.toTuple() for v in verts], float)
    tri = np.array(tris, np.uint32)
    item = dict(type='mesh', m='pr:%s:%d' % (path, k), mat='steel', pos=[0, 0, 0], rot=[0, 0, 0], step=code+'/'+fn)
    return item, xyz, tri



def prim_mesh(it):
    """bar: {p0,p1,w,h,up}  截面 w(沿 up)×h 的条钢，p0→p1 为中心线
    tube: {p0,p1,od,wall}   单根空心管(端面平切)
    ring: {c,axis,r_in,r_out,w}  圆环带(沿 axis 方向宽 w，从 c 起)"""
    if 'bar' in it:
        b = it['bar']; p0 = np.array(b['p0'], float); p1 = np.array(b['p1'], float); d = (p1 - p0) / np.linalg.norm(p1 - p0)
        up = np.array(b.get('up', [0, 0, 1]), float); u = up - d * (up @ d); u /= np.linalg.norm(u); v = np.cross(d, u)
        cs = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        P = [q + u * a * b['w'] / 2 + v * c * b['h'] / 2 for q in (p0, p1) for a, c in cs]
        I = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)] + [(i, (i + 1) % 4, 4 + (i + 1) % 4) for i in range(4)] + [(i, 4 + (i + 1) % 4, 4 + i) for i in range(4)]
        return np.array(P, np.float32), np.array(I, np.uint32)
    if 'tube' in it:
        t = it['tube']; p0 = np.array(t['p0'], float); p1 = np.array(t['p1'], float); L = np.linalg.norm(p1 - p0); d = (p1 - p0) / L
        P, I = tube_mesh([p0], d, p0 @ d, L, t['od'], t.get('wall', 1.0), seg=24)
        cut = t.get('cut')                                      # 端面斜切(工程师 12-08：圆杆两端切斜口贴板面，不能穿进板里)
        if cut:
            P = P.astype(float); sg = 24
            for (lo, hi), q, n in (((0, sg), p0, cut[0]), ((2 * sg, 3 * sg), p0, cut[0]), ((sg, 2 * sg), p1, cut[1]), ((3 * sg, 4 * sg), p1, cut[1])):
                if n is None: continue
                n = np.array(AX[n] if isinstance(n, str) else n, float); n /= np.linalg.norm(n)
                S_ = P[lo:hi]; P[lo:hi] = S_ + np.outer(((q - S_) @ n) / (d @ n), d)
            P = P.astype(np.float32)
        return P, I
    r = it['ring']; c = np.array(r['c'], float); ax = np.array(r['axis'], float); ax /= np.linalg.norm(ax)
    u = np.cross(ax, [0, 0, 1] if abs(ax[2]) < 0.9 else [1, 0, 0]); u /= np.linalg.norm(u); v = np.cross(ax, u)
    full = 'a0' not in r; a0 = math.radians(r.get('a0', 0)); a1 = math.radians(r.get('a1', 360))
    n = 72 if full else max(8, int(abs(a1 - a0) / (2 * math.pi) * 72)); m = n if full else n + 1; P = []; I = []
    for k in range(m):
        a = a0 + (a1 - a0) * k / n; e = u * math.cos(a) + v * math.sin(a)
        for rr in (r['r_out'], r['r_in']):
            for z in (0, r['w']): P.append(c + e * rr + ax * z)
    if not full:                                              # 半圆环两端封口
        for A in (0, 4 * n): I += [(A, A + 1, A + 3), (A, A + 3, A + 2)]
    for k in range(n):
        A = 4 * k; B = 4 * ((k + 1) % m)
        for (i0, i1) in ((0, 1), (2, 3), (0, 2), (1, 3)):       # 外圆、内圆、两端面
            I += [(A + i0, B + i0, B + i1), (A + i0, B + i1, A + i1)]
    return np.array(P, np.float32), np.array(I, np.uint32)

def tube_mesh(centers, ax, start, L, od, wall=1.0, seg=16):
    """空心管阵列(工程师 12-07：管子是一根根空心管，不是箱体)：外壁 + 内壁 + 两端环面，合成一个网格"""
    ax = np.array(ax, float); u = np.cross(ax, [0, 0, 1] if abs(ax[2]) < 0.9 else [1, 0, 0]); u /= np.linalg.norm(u); v = np.cross(ax, u)
    ang = np.linspace(0, 2 * math.pi, seg, endpoint=False); ring = np.outer(np.cos(ang), u) + np.outer(np.sin(ang), v)
    ri = max(od / 2 - wall, od / 2 * 0.5)
    P, I = [], []
    for n, c in enumerate(centers):
        c = np.array(c, float); c = c - ax * (c @ ax) + ax * start      # 管起点放在 start（沿轴坐标）
        o0 = c + ring * od / 2; i0 = c + ring * ri
        P.append(np.vstack([o0, o0 + ax * L, i0, i0 + ax * L]))        # 0..s 外起, s..2s 外终, 2s..3s 内起, 3s..4s 内终
        o = n * 4 * seg
        for j in range(seg):
            k = (j + 1) % seg; A, B = o + j, o + k
            I += [[A, B, B + seg], [A, B + seg, A + seg]]                                   # 外壁
            I += [[A + 2 * seg, B + 3 * seg, B + 2 * seg], [A + 2 * seg, A + 3 * seg, B + 3 * seg]]   # 内壁(反向)
            I += [[A, A + 2 * seg, B + 2 * seg], [A, B + 2 * seg, B]]                       # 起端环
            I += [[A + seg, B + 3 * seg, A + 3 * seg], [A + seg, B + seg, B + 3 * seg]]     # 终端环
    return np.vstack(P).astype(np.float32), np.array(I, np.uint32)

def write_mesh(D, parts):
    pos_l, idx_l, ix = [], [], {}
    mf = D + '/mesh.json'
    if os.path.exists(mf):
        mj = json.load(open(mf)); buf = open(D + '/mesh.bin', 'rb').read(); pb = mj['posBytes']
        A = np.frombuffer(buf[:pb], np.float32); B = np.frombuffer(buf[pb:], np.uint32)
        for k, (po, nv, io, nt) in mj['parts'].items():
            if k.startswith('tb:') or k.startswith('pm:'): continue
            pos_l.append(A[po:po + nv * 3]); idx_l.append(B[io:io + nt * 3]); ix[k] = None
    op = oi = 0; keys = list(ix)
    for k, p, i in zip(keys, pos_l, idx_l): ix[k] = [op, len(p) // 3, oi, len(i) // 3]; op += len(p); oi += len(i)
    for k, (p, i) in parts.items():
        p = p.ravel(); i = i.ravel(); ix[k] = [op, len(p) // 3, oi, len(i) // 3]; pos_l.append(p); idx_l.append(i); op += len(p); oi += len(i)
    pos = np.concatenate(pos_l).astype(np.float32); idx = np.concatenate(idx_l).astype(np.uint32)
    open(D + '/mesh.bin', 'wb').write(pos.tobytes() + idx.tobytes())
    json.dump({'v': 1, 'posBytes': pos.nbytes, 'parts': ix}, open(mf, 'w'))

if __name__ == '__main__': main(*sys.argv[1:])
