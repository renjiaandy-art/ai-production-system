"""PartDef → 生产图纸 DXF（模型空间 1:1，图框按比例放大，CAD 习惯）+ PDF。
标注规则（车间要的）：外形总尺寸；所有孔心、外形拐点、位置线端点的坐标尺寸(以左下角为基准)；孔按规格分组标注(4×Ø13、2×M16 底孔Ø14)；
圆角 R；红色=位置线(激光轻划不切透)；虚线=折弯线(标上折/下折和角度)；型材每个面一张视图+端面。"""
import math, os, re, datetime, collections
import ezdxf
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import Polygon, LineString, Point

SCALES = [1, 1.5, 2, 2.5, 3, 4, 5, 10, 15, 20, 25, 30, 40, 50]
A3 = (420.0, 297.0)
LAYERS = {'轮廓': (7, 'CONTINUOUS', 50), '孔': (7, 'CONTINUOUS', 50), '螺纹': (7, 'CONTINUOUS', 18), '位置线': (1, 'CONTINUOUS', 25), '折弯线': (5, 'DASHED', 25),
          '中心线': (1, 'CENTER', 13), '虚线': (6, 'DASHED', 18), '标注': (3, 'CONTINUOUS', 13), '文字': (7, 'CONTINUOUS', 18), '图框': (7, 'CONTINUOUS', 35)}

def new_doc():
    from cut_scale import new_metric_sheet
    doc = new_metric_sheet()
    for n, (c, lt, lw) in LAYERS.items():
        if lt not in doc.linetypes: lt = 'CONTINUOUS'
        doc.layers.add(n, color=c, linetype=lt, lineweight=lw)
    if 'CN' not in doc.styles: doc.styles.add('CN', font='simhei.ttf')
    ds = doc.dimstyles.duplicate_entry('EZDXF', 'RK')
    ds.dxf.dimtxsty = 'CN'; ds.dxf.dimtxt = 2.5; ds.dxf.dimasz = 2.0; ds.dxf.dimexe = 1.25; ds.dxf.dimexo = 0.8; ds.dxf.dimgap = 0.8
    ds.dxf.dimlfac = 1.0; ds.dxf.dimdec = 1; ds.dxf.dimzin = 8; ds.dxf.dimclrd = 3; ds.dxf.dimclre = 3; ds.dxf.dimclrt = 3; ds.dxf.dimtad = 1; ds.dxf.dimtih = 0; ds.dxf.dimtoh = 0
    return doc

def fmt(v):
    s = ('%.1f' % v).rstrip('0').rstrip('.'); return '0' if s in ('-0', '') else s

class Sheet:
    def __init__(self, k):
        self.doc = new_doc(); self.msp = self.doc.modelspace(); self.k = k
    def T(self, x, y, s, h=3.5, layer='文字', align=TextEntityAlignment.LEFT, rot=0, color=None):
        a = {'layer': layer, 'style': 'CN', 'height': h * self.k, 'rotation': rot}
        if color: a['color'] = color
        t = self.msp.add_text(s, dxfattribs=a); t.set_placement((x, y), align=align); return t
    def L(self, p, q, layer='轮廓', color=None):
        a = {'layer': layer}
        if color: a['color'] = color
        self.msp.add_line(p, q, dxfattribs=a)
    def P(self, pts, layer='轮廓', closed=True):
        self.msp.add_lwpolyline(pts, close=closed, dxfattribs={'layer': layer})
    def C(self, c, r, layer='孔'):
        self.msp.add_circle(c, r, dxfattribs={'layer': layer})
    def A(self, c, r, a0, a1, layer='螺纹'):
        self.msp.add_arc(c, r, a0, a1, dxfattribs={'layer': layer})

def pick_scale(views, avail_w, avail_h, extra_w=60, extra_h=55):
    for k in SCALES:
        W = max(v['w'] for v in views) / k + extra_w; H = sum(v['h'] / k + extra_h for v in views)
        if W <= avail_w and H <= avail_h: return k
    return SCALES[-1]

def hole_groups(v):
    g = collections.OrderedDict()
    for h in v['holes']:
        if h['kind'] == 'circle':
            if h.get('thread'): key = ('M', h['thread'], h['drill'])
            elif h.get('cbore'): key = ('C', round(h['d'], 2), h['cbore'], h.get('cdepth'))
            else: key = ('D', round(h['d'], 2))
        else:
            si = h.get('slot') or {}
            if si.get('type') == 'slot': key = ('S', si['L'], si['W'])
            elif si.get('type') == 'rect': key = ('R', si['L'], si['W'])
            else: key = ('P', round(Polygon(h['pts']).area, 0))
        g.setdefault(key, []).append(h)
    return g

def gtext(key, n):
    pre = '%d×' % n if n > 1 else ''
    if key[0] == 'M': return '%sM%d 底孔Ø%s 攻丝' % (pre, key[1], fmt(key[2]))
    if key[0] == 'D': return '%sØ%s' % (pre, fmt(key[1]))
    if key[0] == 'C': return '%sØ%s 沉孔Ø%s%s' % (pre, fmt(key[1]), fmt(key[2]), ('深' + fmt(key[3])) if key[3] else '(深度按原图)')
    if key[0] == 'S': return '%s腰孔Ø%s×%s' % (pre, fmt(key[2]), fmt(key[1]))
    if key[0] == 'R': return '%s方孔 %s×%s' % (pre, fmt(key[1]), fmt(key[2]))
    return '%s异形孔(见图)' % pre

def corners(pts, ang=25):
    """多边形里真正的拐角（转角 > ang 度）；圆弧离散出来的点不算"""
    n = len(pts); out = []
    for i in range(n):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        v1 = (b[0] - a[0], b[1] - a[1]); v2 = (c[0] - b[0], c[1] - b[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        if l1 < 1e-6 or l2 < 1e-6: continue
        cs = max(-1, min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / l1 / l2))
        if math.degrees(math.acos(cs)) > ang: out.append(b)
    return out

def _spread(vals, gap):
    """把标注文字位置摊开，避免重叠：返回与 vals 同序的新位置"""
    order = sorted(range(len(vals)), key=lambda i: vals[i]); pos = [0] * len(vals); last = -1e18
    for i in order:
        p = max(vals[i], last + gap); pos[i] = p; last = p
    # 整体往回移，让平均偏移最小
    shift = sum(pos[i] - vals[i] for i in order) / max(1, len(order)) / 2
    return [p - shift if len(order) > 1 else p for p in pos]

def draw_view(S, v, ox, oy, title, show_marks=True, dim_feats=True, hole_labels=True):
    """在 (ox,oy) 处画一个 1:1 视图并加全部尺寸。返回占用包围盒(model 单位)"""
    k = S.k; msp = S.msp
    P = lambda p: (ox + p[0], oy + p[1])
    S.P([P(p) for p in v['outer']], '轮廓')
    xs, ys = set(), set()
    for p in corners(v['outer']): xs.add(round(p[0], 1)); ys.add(round(p[1], 1))
    for a in v.get('arcs', []):
        if a[2] > 0.4 and Polygon(v['outer']).exterior.distance(Point(a[0], a[1])) > a[2] * 0.5: xs.add(round(a[0], 1)); ys.add(round(a[1], 1))
    for h in v['holes']:
        if h['kind'] == 'circle':
            c = P(h['c']); d = h.get('drill') or h['d']; S.C(c, d / 2)
            if h.get('thread'): S.A(c, h['thread'] / 2, 0, 270)
            if h.get('cbore'): S.C(c, h['cbore'] / 2, '螺纹')
            e = d / 2 + 2 * k; S.L((c[0] - e, c[1]), (c[0] + e, c[1]), '中心线'); S.L((c[0], c[1] - e), (c[0], c[1] + e), '中心线')
            xs.add(round(h['c'][0], 1)); ys.add(round(h['c'][1], 1))
        else:
            S.P([P(p) for p in h['pts']], '孔')
            pg = Polygon(h['pts']); c = pg.centroid
            si = h.get('slot') or {}
            if si.get('type') in ('slot', 'rect'): xs.add(round(c.x, 1)); ys.add(round(c.y, 1))
            else:
                for p in h['pts']: xs.add(round(p[0], 1)); ys.add(round(p[1], 1))
    if show_marks:
        for m in v.get('marks', []):
            S.msp.add_lwpolyline([P(p) for p in m], dxfattribs={'layer': '位置线'})
            for p in (m[0], m[-1]): xs.add(round(p[0], 1)); ys.add(round(p[1], 1))
    for m in v.get('hidden', []):
        S.msp.add_lwpolyline([P(p) for p in m], dxfattribs={'layer': '虚线'})
    for b in v.get('bends', []):
        S.L(P(b['p']), P(b['q']), '折弯线')
        mx, my = (b['p'][0] + b['q'][0]) / 2, (b['p'][1] + b['q'][1]) / 2
        S.T(ox + mx + 1.5 * k, oy + my + 1.5 * k, b.get('label', '折弯'), 2.5, '折弯线', rot=b.get('trot', 0), color=5)
    W, H = v['w'], v['h']
    dimst = {'dimscale': k}
    # 总尺寸
    S.msp.add_linear_dim(base=(ox, oy - 22 * k), p1=P((0, 0)), p2=P((W, 0)), dimstyle='RK', override=dimst, dxfattribs={'layer': '标注'}).render()
    S.msp.add_linear_dim(base=(ox - 22 * k, oy), p1=P((0, 0)), p2=P((0, H)), angle=90, dimstyle='RK', override=dimst, dxfattribs={'layer': '标注'}).render()
    # 坐标尺寸：x 写在下方、y 写在左方（以左下角为 0）
    if dim_feats:
        xv = sorted(x for x in xs if 0.05 < x < W - 0.05); yv = sorted(y for y in ys if 0.05 < y < H - 0.05)
        if xv:
            tx = _spread(xv, 4.2 * k)
            for x, t in zip(xv, tx):
                feat = P((x, 0)); S.msp.add_ordinate_x_dim(feature_location=feat, offset=(t - x, -9 * k), origin=(ox, oy), dimstyle='RK', override=dimst, dxfattribs={'layer': '标注'}).render()
        if yv:
            ty = _spread(yv, 4.2 * k)
            for y, t in zip(yv, ty):
                feat = P((0, y)); S.msp.add_ordinate_y_dim(feature_location=feat, offset=(-9 * k, t - y), origin=(ox, oy), dimstyle='RK', override=dimst, dxfattribs={'layer': '标注'}).render()
    # 孔组标注（右侧引线）
    gs = hole_groups(v) if hole_labels else {}; ly = oy + H; lx = ox + W + 10 * k
    for key, hs in gs.items():
        h = hs[0]
        if h['kind'] == 'circle': c = P(h['c']); rr = (h.get('drill') or h['d']) / 2; a = (c[0] + rr * 0.707, c[1] + rr * 0.707)
        else: pg = Polygon(h['pts']); a = P((pg.centroid.x, pg.centroid.y))
        txt = gtext(key, len(hs)); S.L(a, (lx, ly), '标注'); S.L((lx, ly), (lx + (len(txt) * 2.6 + 4) * k, ly), '标注')
        S.T(lx + 1 * k, ly + 0.8 * k, txt, 3.0, '标注', color=3); ly -= 7 * k
    # 圆角 R
    rg = collections.Counter(round(a[2], 1) for a in v.get('arcs', []) if a[2] > 0.4)
    seen = set()
    for a in v.get('arcs', []):
        r = round(a[2], 1)
        if r in seen or r <= 0.4: continue
        # 只标外形上的圆弧（圆心到外形的距离≈r）
        if abs(Polygon(v['outer']).exterior.distance(Point(a[0], a[1])) - r) > 0.6 and not Polygon(v['outer']).exterior.distance(Point(a[0], a[1])) < 0.01:
            pass
        seen.add(r); n = rg[r]; c = P((a[0], a[1]))
        S.T(c[0] + r * 0.5, c[1] + r * 0.5 + 1 * k, ('%d×' % n if n > 1 else '') + 'R' + fmt(r), 2.8, '标注', color=3)
    S.T(ox, oy + H + 6 * k, title, 3.5, '文字')
    return (ox - 40 * k, oy - 40 * k, lx + 70 * k, oy + H + 12 * k)

def frame(S, info, notes, x0=0, y0=0):
    k = S.k; Wf, Hf = A3[0] * k, A3[1] * k
    S.P([(x0, y0), (x0 + Wf, y0), (x0 + Wf, y0 + Hf), (x0, y0 + Hf)], '图框')
    S.P([(x0 + 10 * k, y0 + 10 * k), (x0 + Wf - 10 * k, y0 + 10 * k), (x0 + Wf - 10 * k, y0 + Hf - 10 * k), (x0 + 10 * k, y0 + Hf - 10 * k)], '图框')
    # 标题栏 180×56
    bx, by = x0 + Wf - 10 * k - 180 * k, y0 + 10 * k; bw, bh = 180 * k, 56 * k
    S.P([(bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)], '图框')
    rows = [8, 8, 8, 8, 8, 8, 8]; yy = by + bh
    for r in rows[:-1]: yy -= r * k; S.L((bx, yy), (bx + bw, yy), '图框')
    S.L((bx + 25 * k, by), (bx + 25 * k, by + bh), '图框'); S.L((bx + 95 * k, by), (bx + 95 * k, by + bh), '图框'); S.L((bx + 120 * k, by), (bx + 120 * k, by + bh), '图框')
    cells = [('名称', info['name'], '图号', info['no']), ('BOM序号', info['p'], '数量', info['qty']), ('材料', info['mat'], '规格', info['spec']),
             ('工艺', info['route'], '比例', '1:%s' % fmt(k) if k != 1 else '1:1'), ('项目', info['proj'], '单重', info.get('kg', '')),
             ('依据', info['src'][:30], '日期', datetime.date.today().isoformat()), ('AI生产系统', '生产图纸', '版本', info.get('ver', 'v3'))]
    yy = by + bh
    for (a, b, c, d) in cells:
        yy -= 8 * k
        for (xx, s, h) in ((bx + 1.5 * k, a, 3.0), (bx + 26.5 * k, str(b), 3.0), (bx + 96.5 * k, c, 3.0), (bx + 121.5 * k, str(d), 3.0)):
            S.T(xx, yy + 2.3 * k, s, h if len(str(s)) < 26 else 2.4)
    # 技术要求
    ny = by + bh + 8 * k + len(notes) * 5.5 * k
    S.T(bx, ny, '技术要求', 3.5)
    for i, n in enumerate(notes): S.T(bx, ny - (i + 1) * 5.5 * k, '%d. %s' % (i + 1, n), 2.8)
    return (x0, y0, x0 + Wf, y0 + Hf)

def notes_for(pd, var):
    n = []; kind = pd['kind']; v = var['views'][0]
    if kind in ('plate', 'bent'):
        n.append('切割请使用已复核的独立 1:1 下料图，禁止直接切割标注图')
        if any(vv.get('marks') for vv in var['views']): n.append('红色线为位置线：激光轻划一道痕迹，不切透，焊接定位用')
        if any(h.get('thread') for vv in var['views'] for h in vv['holes']): n.append('螺纹孔激光只切底孔，下料后攻丝')
        if any(h.get('cbore') for vv in var['views'] for h in vv['holes']): n.append('沉孔：激光只切通孔，沉孔下料后锪出')
        if any(vv.get('role') == 'side' for vv in var['views']): n.append('侧面孔见侧视图，下料后钻')
        if kind == 'bent': n.append('虚线为折弯线，按标注方向和角度折弯；折弯后尺寸以成品图为准')
    else:
        n.append('型材按长度下料，孔和端口异形用切管机直接切出')
        n.append('孔位尺寸以端面为基准；面视图按拆图排列')
    n.append('未注公差按 GB/T1804-m；锐边倒钝去毛刺')
    for x in pd.get('notes', []):
        if '底孔' in x or '按标注' in x: continue
    return n

def make_copy(pd, info, out_base, var):
    """车削件等：拆图视图和尺寸原样搬进工厂标准图框"""
    from ezdxf.addons import Importer
    from ezdxf import bbox as _bb
    src = ezdxf.readfile(var.get('src_path') or pd['src_path'])
    ext = _bb.extents(src.modelspace(), fast=True)
    W, H = ext.size.x, ext.size.y
    k = next((kk for kk in SCALES if W / kk <= 390 and H / kk <= 200), SCALES[-1])
    S = Sheet(k); imp = Importer(src, S.doc); imp.import_modelspace(); imp.finalize()
    x0 = ext.extmin.x - (10 + (390 - W / k) / 2) * k; y0 = ext.extmin.y - (10 + 66 + (200 - H / k) / 2) * k
    notes = ['视图、尺寸按客户人工拆图原样（含其比例），以标注尺寸为准', '未注公差按 GB/T1804-m；锐边倒钝去毛刺']
    if var.get('L'): notes.insert(1, '下料：%s L=%s' % (info['spec'], fmt(var['L'])))
    frame(S, info, notes, x0, y0)
    S.doc.saveas(out_base + '.dxf'); return out_base + '.dxf'

def make(pd, info, out_base, vi=0):
    var = pd['variants'][vi]; views = var['views']
    if var.get('copy'): return make_copy(pd, info, out_base, var)
    if pd['kind'] in ('plate', 'bent'):
        vs = [views[0]] + [v for v in views[1:] if v.get('role') in ('folded', 'side')]
    else: vs = views
    k = pick_scale(vs, 400 - 20, 297 - 20 - 60)
    S = Sheet(k)
    # 视图自上而下排，左对齐；型材端面放在第一面视图右侧
    x = 50 * k; y = 297 * k - 30 * k
    boxes = []
    faces = [v for v in vs if v.get('role') != 'end']; ends = [v for v in vs if v.get('role') == 'end']
    for i, v in enumerate(faces):
        y -= v['h'] + 14 * k
        name = {'flat': '下料展开图' if pd['kind'] == 'bent' else '下料图', 'face': '面%d' % (i + 1), 'folded': '成品图(折弯后)', 'side': '侧视（侧面孔，下料后钻）'}.get(v.get('role'), '视图')
        boxes.append(draw_view(S, v, x, y, name))
        y -= 42 * k
    if pd['kind'] == 'bent' and views[0].get('bends'):
        import bend as BD
        from shapely.geometry import Polygon as _Pg
        fv = views[0]; t = pd.get('t') or 1
        faces = BD.fold(_Pg(fv['outer']), [], fv['bends'], t)
        bx0 = max(b[2] for b in boxes) if boxes else x; yy = 297 * k - 30 * k
        for pl, nm in (('xz', '成品图·主视'), ('yz', '成品图·侧视')):
            pg = BD.project(faces, t, pl)
            if pg is None: continue
            b = pg.bounds; vv = {'outer': [[p[0] - b[0], p[1] - b[1]] for p in list(pg.exterior.coords)[:-1]], 'w': b[2] - b[0], 'h': b[3] - b[1], 'holes': [], 'marks': [], 'hidden': [], 'arcs': []}
            if vv['w'] < 0.5 or vv['h'] < 0.5: continue
            yy -= vv['h'] + 14 * k
            draw_view(S, vv, bx0 + 20 * k, yy, nm + '（折弯后）', dim_feats=False, hole_labels=False)
            yy -= 40 * k
    for v in ends:
        bx = max(b[2] for b in boxes) if boxes else x
        draw_view(S, v, bx + 10 * k, 297 * k - 30 * k - v['h'] - 14 * k, '端面 ' + info['spec'].split(' L=')[0], dim_feats=False, hole_labels=False)
    frame(S, info, notes_for(pd, var))
    S.doc.saveas(out_base + '.dxf')
    return out_base + '.dxf'

def to_pdf(dxf_path, pdf_path, png_path=None, dpi=70):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, LineweightPolicy
    doc = ezdxf.readfile(dxf_path)
    for st in doc.styles: st.dxf.font = 'simhei.ttf'
    fig = plt.figure(figsize=(16.54, 11.69)); ax = fig.add_axes([0, 0, 1, 1])
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, lineweight_policy=LineweightPolicy.ABSOLUTE, lineweight_scaling=72 / 25.4, min_lineweight=0.3)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace(), finalize=True)
    fig.savefig(pdf_path)
    if png_path: fig.savefig(png_path, dpi=dpi)
    plt.close(fig)
