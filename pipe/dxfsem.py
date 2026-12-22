"""AI生产系统 v3 · DXF 语义解析：把一张人工拆图 / 零件图里的每根线分成「切割线 / 位置线(红) / 中心线 / 虚线(折弯或不可见) / 标注 / 图框」，
再按空间把切割线聚成若干视图，每个视图求出外轮廓、内孔（圆孔保留真圆）、圆角半径。
规则（以后新项目照用，均可在 RULES 里改）：
  - 颜色解析：BYLAYER→图层色，BYBLOCK→块插入色；红色(1)且实线 = 位置线（激光轻划，不切透，焊接定位用）
  - 线型含 CENTER/点画/DASHDOT/ISO08 或图层名含 中心/PUNKTOWA/osie/CENTER = 中心线（不参与几何）
  - 线型含 HIDDEN/DASH/虚线/PHANTOM 或图层名含 虚线/PRZERYW = 虚线（折弯线或不可见轮廓）
  - 图层 FORMAT/图框 = 图框；DIMENSION/TEXT/MTEXT/LEADER/HATCH 和细线层(4-CIENKA/细实线/剖面线) = 标注
"""
import math, re, collections
import ezdxf
from ezdxf import recover
from shapely.geometry import LineString, Polygon, Point, MultiLineString
from shapely.ops import polygonize, unary_union, linemerge

RULES = {
    'center_lt': re.compile(r'CENTER|点画|DASHDOT|ISO0?8|ISO10|PHANTOM2|中心', re.I),
    'center_layer': re.compile(r'中心|PUNKTOWA|osie|CENTER|AXIS', re.I),
    'hidden_lt': re.compile(r'HIDDEN|DASH|虚线|PHANTOM|ISO02|ACAD_ISO02', re.I),
    'hidden_layer': re.compile(r'虚线|PRZERYW|HIDDEN', re.I),
    'frame_layer': re.compile(r'^FORMAT$|图框|标题栏|TITLE|RAMTAB|RAMKA|^2细线层$|明细', re.I),
    'anno_layer': re.compile(r'CIENKA|细实线|剖面|HATCH|WYMIAR|ODNOSNIK|尺寸|标注|TEXT|DIM', re.I),
}
ROLE_KEEP = ('cut', 'mark', 'hidden')

def _color(e, layer, ins_color):
    c = e.dxf.get('color', 256)
    if c == 256: c = layer.color if layer is not None else 7
    elif c == 0: c = ins_color if ins_color not in (None, 0, 256) else 7
    return abs(c)

def _ltype(e, layer, ins_lt):
    lt = e.dxf.get('linetype', 'BYLAYER') or 'BYLAYER'
    if lt.upper() == 'BYLAYER': lt = layer.dxf.get('linetype', 'Continuous') if layer is not None else 'Continuous'
    elif lt.upper() == 'BYBLOCK': lt = ins_lt or 'Continuous'
    return lt

def _role(etype, layer_name, color, lt):
    """以线条实际显示的线型/颜色为准；图层名只在线型跟随图层时作参考"""
    if etype in ('DIMENSION', 'TEXT', 'MTEXT', 'LEADER', 'MULTILEADER', 'HATCH', 'ATTRIB', 'ATTDEF', 'SOLID', 'POINT', 'TOLERANCE'): return 'anno'
    if RULES['frame_layer'].search(layer_name): return 'frame'
    if RULES['center_lt'].search(lt): return 'center'
    if RULES['hidden_lt'].search(lt): return 'hidden'
    if color == 1: return 'mark'
    if RULES['anno_layer'].search(layer_name): return 'thin'
    return 'cut'

def _arc_pts(cx, cy, r, a0, a1, step=math.radians(5)):
    a0, a1 = math.radians(a0), math.radians(a1)
    if a1 <= a0: a1 += 2 * math.pi
    n = max(2, int(math.ceil((a1 - a0) / step)))
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]

class Ent:
    __slots__ = ('t', 'role', 'layer', 'color', 'lt', 'pts', 'circle', 'arc', 'text', 'meas', 'raw', 'dp', 'dang', 'bulge', 'hpolys', 'dpts', 'dtype')
    def __init__(self, **k):
        for s in self.__slots__: setattr(self, s, k.get(s))

def load(path):
    """→ list[Ent]（块已炸开，颜色/线型已解析）"""
    try: doc = ezdxf.readfile(path)
    except Exception: doc, _ = recover.readfile(path)
    out = []
    def walk(ents, ins_color=None, ins_lt=None, depth=0):
        for e in ents:
            t = e.dxftype(); L = doc.layers.get(e.dxf.layer) if e.dxf.hasattr('layer') else None
            lname = e.dxf.get('layer', '0')
            if t == 'INSERT':
                if depth > 6: continue
                try: sub = list(e.virtual_entities())
                except Exception: continue
                walk(sub, _color(e, L, ins_color), _ltype(e, L, ins_lt), depth + 1); continue
            col = _color(e, L, ins_color); lt = _ltype(e, L, ins_lt); role = _role(t, lname, col, lt)
            k = dict(t=t, role=role, layer=lname, color=col, lt=lt, raw=e)
            if t == 'LINE': k['pts'] = [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
            elif t == 'CIRCLE': k['circle'] = (e.dxf.center.x, e.dxf.center.y, e.dxf.radius); k['pts'] = _arc_pts(e.dxf.center.x, e.dxf.center.y, e.dxf.radius, 0, 360)
            elif t == 'ARC':
                k['arc'] = (e.dxf.center.x, e.dxf.center.y, e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle)
                k['pts'] = _arc_pts(e.dxf.center.x, e.dxf.center.y, e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle)
            elif t == 'LWPOLYLINE':
                try:
                    from ezdxf import path as _P
                    pts = [(p[0], p[1]) for p in _P.make_path(e).flattening(0.05)]
                except Exception: pts = [(p[0], p[1]) for p in e.get_points('xy')]
                if e.closed and pts and pts[0] != pts[-1]: pts.append(pts[0])
                k['pts'] = pts
                try:
                    if any(abs(b) > 1e-9 for b in e.get_points('b')): k['bulge'] = True
                except Exception: pass
            elif t == 'POLYLINE':
                try:
                    from ezdxf import path as _P
                    pts = [(p[0], p[1]) for p in _P.make_path(e).flattening(0.05)]
                except Exception: pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
                if e.is_closed and pts and pts[0] != pts[-1]: pts.append(pts[0])
                k['pts'] = pts
            elif t == 'SPLINE':
                try: k['pts'] = [(p[0], p[1]) for p in e.flattening(0.1)]
                except Exception: continue
            elif t == 'ELLIPSE':
                try: k['pts'] = [(p[0], p[1]) for p in e.flattening(0.1)]
                except Exception: continue
            elif t == 'HATCH':
                hp = []
                try:
                    from ezdxf import path as _P
                    for p in _P.from_hatch(e):
                        q = [(v[0], v[1]) for v in p.flattening(0.1)]
                        if len(q) >= 3: hp.append(q)
                except Exception: pass
                k['hpolys'] = hp
                if hp: k['pts'] = [pt for q in hp for pt in q]
            elif t in ('TEXT', 'MTEXT'):
                try: k['text'] = e.plain_text() if t == 'MTEXT' else e.dxf.text
                except Exception: k['text'] = ''
                try: p = e.dxf.insert; k['pts'] = [(p.x, p.y)]
                except Exception: pass
            elif t == 'DIMENSION':
                try: m = e.get_measurement(); k['meas'] = m if isinstance(m, (int, float)) else None
                except Exception: k['meas'] = None
                k['text'] = e.dxf.get('text', '')
                try:
                    # 实际显示的文字在标注块里（CAXA/AutoCAD 改过的标注只改块里的文字）
                    blk = e.get_geometry_block()
                    if blk is not None:
                        bt = [x.plain_text() if x.dxftype() == 'MTEXT' else x.dxf.text for x in blk if x.dxftype() in ('MTEXT', 'TEXT')]
                        if bt: k['text'] = ' '.join(bt)
                except Exception: pass
                try: p = e.dxf.defpoint; k['pts'] = [(p.x, p.y)]
                except Exception: pass
                try:
                    dt0 = e.dimtype & 7; k['dtype'] = dt0; ps = []
                    for a in ('defpoint', 'defpoint2', 'defpoint3', 'defpoint4', 'defpoint5', 'text_midpoint'):
                        if e.dxf.hasattr(a): v = e.dxf.get(a); ps.append((v.x, v.y))
                    k['dpts'] = ps
                except Exception: pass
                try:
                    dt = e.dimtype & 7
                    if dt in (0, 1) and e.dxf.hasattr('defpoint2') and e.dxf.hasattr('defpoint3'):
                        a, b = e.dxf.defpoint2, e.dxf.defpoint3; k['dp'] = ((a.x, a.y), (b.x, b.y))
                        k['dang'] = e.dxf.get('angle', 0.0) if dt == 0 else math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                except Exception: pass
            out.append(Ent(**k))
    walk(doc.modelspace())
    return out

def bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; return (min(xs), min(ys), max(xs), max(ys))

def cluster(ents, gap=3.0):
    """按包围盒相交(带容差)把实体聚成视图 → list[list[Ent]]"""
    items = [e for e in ents if e.pts and len(e.pts) >= 2]
    bbs = [bbox(e.pts) for e in items]; n = len(items); par = list(range(n))
    def f(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    order = sorted(range(n), key=lambda i: bbs[i][0])
    active = []
    for i in order:
        b = bbs[i]; active = [j for j in active if bbs[j][2] + gap >= b[0]]
        for j in active:
            c = bbs[j]
            if c[1] - gap <= b[3] and b[1] - gap <= c[3]:
                # 包围盒相交还要几何上接近，避免大框套小视图
                if _near(items[i], items[j], gap): par[f(i)] = f(j)
        active.append(i)
    g = collections.defaultdict(list)
    for i in range(n): g[f(i)].append(items[i])
    return _merge_contained(list(g.values()))

def _merge_contained(groups):
    """连通分组后：落在别的分组外轮廓内部的分组（板内的孔、位置线、中心线）并进去"""
    info = []
    for gr in groups:
        pts = [p for e in gr for p in e.pts]; b = bbox(pts)
        info.append([gr, b, (b[2] - b[0]) * (b[3] - b[1]), None])
    info.sort(key=lambda x: -x[2])
    out = []
    for it in info:
        gr, b = it[0], it[1]; host = None
        for o in out:
            ob = o[1]
            if ob[0] - 0.5 <= b[0] and ob[1] - 0.5 <= b[1] and b[2] <= ob[2] + 0.5 and b[3] <= ob[3] + 0.5:
                if o[3] is None:
                    g = view_geom(o[0]); o[3] = g['outer'] if g['outer'] is not None else False
                poly = o[3]
                if poly is not False and poly.buffer(0.5).contains(Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)):
                    host = o; break
        if host: host[0] = host[0] + gr; host[3] = None
        else: out.append(it)
    return [o[0] for o in out]

def _near(a, b, gap):
    la = LineString(a.pts) if len(a.pts) > 1 else Point(a.pts[0]); lb = LineString(b.pts) if len(b.pts) > 1 else Point(b.pts[0])
    return la.distance(lb) <= gap

def _snap_lines(ents, nd=2):
    r = lambda p: (round(p[0], nd), round(p[1], nd))
    out = []
    for e in ents:
        if e.circle: continue
        pts = [r(p) for p in e.pts]
        pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
        if len(pts) >= 2: out.append(LineString(pts))
    return out

def _close_gaps(lines, tol=0.6):
    """端点吸附：把距离 < tol 的悬空端点连起来（CAD 里常见的微小缺口）"""
    ends = []
    for ln in lines:
        c = list(ln.coords); ends += [c[0], c[-1]]
    cnt = collections.Counter(ends); dang = [p for p, k in cnt.items() if k == 1]
    extra = []; used = set()
    for i, p in enumerate(dang):
        if i in used: continue
        best = None
        for j in range(i + 1, len(dang)):
            if j in used: continue
            q = dang[j]; d = math.hypot(p[0] - q[0], p[1] - q[1])
            if d < tol and (best is None or d < best[0]): best = (d, j)
        if best: used.add(best[1]); used.add(i); extra.append(LineString([p, dang[best[1]]]))
    return lines + extra

def _bridge_slots(lines, maxd=30.0):
    """外形没闭合时：两条平行线的悬空端点(腰孔/U 口底部的半圆漏画或在别的图层) → 补半圆"""
    ends = collections.defaultdict(list)
    for ln in lines:
        c = list(ln.coords)
        ends[c[0]].append((ln, c[1])); ends[c[-1]].append((ln, c[-2]))
    dang = [(p, v[0][1]) for p, v in ends.items() if len(v) == 1]
    extra = []; used = set()
    for i, (p, pn) in enumerate(dang):
        if i in used: continue
        ux, uy = p[0] - pn[0], p[1] - pn[1]; lu = math.hypot(ux, uy) or 1; ux, uy = ux / lu, uy / lu
        best = None
        for j in range(i + 1, len(dang)):
            if j in used: continue
            q, qn = dang[j]; vx, vy = q[0] - qn[0], q[1] - qn[1]; lv = math.hypot(vx, vy) or 1; vx, vy = vx / lv, vy / lv
            d = math.hypot(q[0] - p[0], q[1] - p[1])
            if d < 0.3 or d > maxd or ux * vx + uy * vy < 0.99: continue
            if abs(((q[0] - p[0]) * ux + (q[1] - p[1]) * uy) / d) > 0.05: continue        # 两端点连线要垂直于线方向
            if best is None or d < best[0]: best = (d, j)
        if best:
            d, j = best; q = dang[j][0]; used.update((i, j))
            cx, cy = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2; r = d / 2
            a0 = math.atan2(p[1] - cy, p[0] - cx); pts = []
            # 往线的延伸方向鼓出的半圆
            sgn = 1 if (math.cos(a0 + math.pi / 2) * ux + math.sin(a0 + math.pi / 2) * uy) > 0 else -1
            for k in range(25):
                a = a0 + sgn * math.pi * k / 24; pts.append((round(cx + r * math.cos(a), 2), round(cy + r * math.sin(a), 2)))
            pts[0] = p; pts[-1] = q; extra.append(LineString(pts))
    return extra

def view_geom(view):
    g = _view_geom(view)
    if g['outer'] is None or (g['outer'] is not None and g['outer'].area < 0.25 * _bbox_area(view)):
        cut = [e for e in view if e.role == 'cut']
        lines = _close_gaps(_snap_lines(cut)); br = _bridge_slots(lines)
        if br:
            g2 = _view_geom(view, extra_lines=br)
            if g2['outer'] is not None and (g['outer'] is None or g2['outer'].area > g['outer'].area * 1.5): g = g2; g['bridged'] = len(br)
    if g['outer'] is None and any(e.role == 'thin' for e in view):
        v2 = []
        for e in view:
            if e.role == 'thin':
                e = Ent(**{s: getattr(e, s) for s in Ent.__slots__}); e.role = 'cut'
            v2.append(e)
        g = _view_geom(v2); g['thin_as_cut'] = True
    if g['marks'] and g['circles_all']:
        keep = []
        for m in g['marks']:
            mid = m.interpolate(0.5, normalized=True)
            if any(math.hypot(mid.x - c[0], mid.y - c[1]) < 0.6 and m.length <= 3 * c[2] + 6 for c in g['circles_all']): continue
            keep.append(m)
        g['marks'] = keep
    # 红线若伸出外轮廓 → 它其实是轮廓的一部分(有人用红色画外形)，改当切割线重算
    if g['marks'] and (g['outer'] is None or any(not g['outer'].buffer(1.0).contains(m) for m in g['marks'])):
        v2 = []
        for e in view:
            if e.role == 'mark':
                e = Ent(**{s: getattr(e, s) for s in Ent.__slots__}); e.role = 'cut'
            v2.append(e)
        g2 = _view_geom(v2)
        if g2['outer'] is not None and (g['outer'] is None or g2['outer'].area > g['outer'].area * 1.001): g2['marks_as_cut'] = True; return g2
    return g

def _bbox_area(view):
    pts = [p for e in view if e.role == 'cut' and e.pts for p in e.pts]
    if not pts: return 0
    b = bbox(pts); return (b[2] - b[0]) * (b[3] - b[1])

def _view_geom(view, extra_lines=()):
    """一个视图 → {outer: Polygon, holes:[{kind:'circle',c,r}|{kind:'poly',poly}], arcs:[(cx,cy,r,a0,a1)], marks:[LineString], hidden:[LineString], bbox}"""
    cut = [e for e in view if e.role == 'cut']
    circles = [e.circle for e in cut if e.circle]
    lines = _close_gaps(_snap_lines(cut)) + list(extra_lines)
    polys = list(polygonize(unary_union(lines))) if lines else []
    res = {'outer': None, 'holes': [], 'arcs': [e.arc for e in cut if e.arc], 'marks': [LineString(e.pts) for e in view if e.role == 'mark' and not e.circle],
           'mark_circles': [e.circle for e in view if e.role == 'mark' and e.circle],
           'hidden': [LineString(e.pts) for e in view if e.role == 'hidden'], 'circles_all': circles}
    cand = [Polygon(p.exterior) for p in polys]
    if circles:
        big = max(circles, key=lambda c: c[2]); cp = Point(big[0], big[1]).buffer(big[2], 128)
        if not cand or cp.area > max(p.area for p in cand) * 1.02: cand.append(cp); res['outer_circle'] = big
    if not cand: return res
    outer = max(cand, key=lambda p: p.area); res['outer'] = outer
    oc = res.get('outer_circle')
    for c in circles:
        if oc and c is oc: continue
        if outer.buffer(0.01).contains(Point(c[0], c[1])) and c[2] < 0.999 * math.sqrt(outer.area / math.pi):
            res['holes'].append({'kind': 'circle', 'c': (c[0], c[1]), 'r': c[2]})
    # 非圆的内环 = 异形孔/腰孔/方孔：取 outer 内部、且不是"某个圆孔"本身的多边形，只保留最外层
    inner = [p for p in cand if p is not outer and outer.contains(p.representative_point()) and p.area < outer.area * 0.98]
    inner = [p for p in inner if not any(abs(p.area - math.pi * h['r'] ** 2) < 0.03 * math.pi * h['r'] ** 2 and p.centroid.distance(Point(h['c'])) < 0.2 * h['r'] for h in res['holes'] if h['kind'] == 'circle')]
    inner.sort(key=lambda p: -p.area); keep = []
    for p in inner:
        if any(k.contains(p.representative_point()) for k in keep): continue
        keep.append(p)
    # 去掉嵌套在圆孔里的
    keep = [p for p in keep if not any(Point(h['c']).buffer(h['r']).contains(p.representative_point()) for h in res['holes'])]
    res['holes'] += [{'kind': 'poly', 'poly': p} for p in keep]
    return res

def texts(ents):
    return [e.text for e in ents if e.t in ('TEXT', 'MTEXT') and e.text]

def dims(ents):
    return [(e.text or '', e.meas) for e in ents if e.t == 'DIMENSION']
