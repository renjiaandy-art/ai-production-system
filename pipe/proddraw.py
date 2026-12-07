"""AI生产系统 · 零件生产图纸（按工厂现有图纸格式：A3 图框 + 分区 + 标题栏，带尺寸标注的 DXF + PDF）
用法(库)：
  plate_drawing(dxf_in, out_base, info)       钢板/折弯件：外形、孔阵列、开口、斜边角度、折弯线(方向/角度/R)、截面
  profile_drawing(out_base, info)             扁钢/铝管/圆钢：长度、截面、坡口
info: name, dno(图号 如 L1D30938221A-AB-2), mat, t, qty, kg, fold(可无){base,deg}, std(drawstd.json)
规则来源：工厂生产图(共享盘 …/三维工程图/*.pdf) + 工程师审图 2026-12-07（knowledge/review/lessons-log.md）
- 尺寸界线贴工件边，数字不压线；孔按孔径分组标 n-Ød(带公差)；规则孔阵标 n*p=总长；斜边标角度
- 折弯件出展开图：折弯线 + 到边距离 + “上/下 角度 R”；另画折弯截面
"""
import os, sys, json, math, collections
import ezdxf
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import Polygon, Point
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
ezdxf.options.support_dirs.append(HERE)
STD = json.load(open(os.path.join(HERE, 'drawstd.json')))
_LOC = os.path.join(os.path.dirname(HERE), 'projects', '_cfg', 'drawstd.json')      # 本厂信息(公司名等)，不入库
if os.path.exists(_LOC): STD.update(json.load(open(_LOC)))
SCALES = [1, 2, 2.5, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100]
PW, PH = 420.0, 297.0                       # A3 横放
TB = (225.0, 5.0, 415.0, 61.0)              # 标题栏(图纸坐标 mm)

def new_doc(S):
    doc = ezdxf.new('R2010', setup=True)
    doc.styles.add('CN', font='simhei.ttf')
    for n, lw in (('OUT', 50), ('THIN', 18), ('CENTER', 18), ('HIDDEN', 18), ('DIM', 18), ('FRAME', 50), ('TEXT', 18), ('BEND', 18)):
        doc.layers.add(n, lineweight=lw)
    doc.layers.get('CENTER').dxf.linetype = 'CENTER'; doc.layers.get('BEND').dxf.linetype = 'DASHDOT'; doc.layers.get('HIDDEN').dxf.linetype = 'HIDDEN'
    doc.header['$LTSCALE'] = S * 0.4
    ds = doc.dimstyles.new('SX')
    for k, v in dict(dimtxsty='CN', dimtxt=3.5, dimasz=2.5, dimexe=1.5, dimexo=0.8, dimscale=S, dimgap=0.8, dimdec=2, dimadec=0, dimzin=8, dimazin=2,
                     dimtad=1, dimtih=0, dimtoh=0, dimclrd=0, dimclre=0, dimtmove=2, dimdsep=46).items():
        ds.dxf.set(k, v)
    return doc

def fmt(v):
    v = round(v, 2); return ('%d' % v) if abs(v - round(v)) < 0.005 else ('%.2f' % v).rstrip('0').rstrip('.')

class Sheet:
    """一张 A3：模型空间按 1:1 画零件，图框/文字按比例 S 放大（DXF 里量尺寸就是实际尺寸）"""
    def __init__(self, S):
        self.S = S; self.doc = new_doc(S); self.m = self.doc.modelspace(); self.label_y = None
    def P(self, x, y): return (x * self.S, y * self.S)
    def text(self, s, x, y, h=3.5, layer='TEXT', align='MIDDLE_CENTER', paper=True, rot=0):
        p = self.P(x, y) if paper else (x, y)
        t = self.m.add_text(s, height=h * self.S, rotation=rot, dxfattribs={'style': 'CN', 'layer': layer})
        t.set_placement(p, align=TextEntityAlignment[align]); return t
    def line(self, a, b, layer='OUT', paper=False):
        if paper: a, b = self.P(*a), self.P(*b)
        return self.m.add_line(a, b, dxfattribs={'layer': layer})
    def rect(self, x0, y0, x1, y1, layer='FRAME', paper=True):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if paper: pts = [self.P(*p) for p in pts]
        self.m.add_lwpolyline(pts, close=True, dxfattribs={'layer': layer})
    def dim(self, p1, p2, base, angle=0, text=None):
        kw = dict(base=base, p1=p1, p2=p2, angle=angle, dimstyle='SX', dxfattribs={'layer': 'DIM'})
        if text: kw['text'] = text
        self.m.add_linear_dim(**kw).render()
    def adim(self, center, p1, p2, base):
        try: self.m.add_angular_dim_3p(base=base, center=center, p1=p1, p2=p2, dimstyle='SX', dxfattribs={'layer': 'DIM'}).render()
        except Exception: pass
    def leader(self, at, to, s):
        """引出标注：从 at 拉到 to，文字写在水平线上"""
        S = self.S; w = len(s) * 2.2 * S + 2 * S; d = 1 if to[0] >= at[0] else -1
        self.m.add_line(at, to, dxfattribs={'layer': 'DIM'}); self.m.add_line(to, (to[0] + d * w, to[1]), dxfattribs={'layer': 'DIM'})
        self.text(s, to[0] + d * w / 2, to[1] + 0.6 * S, h=3.5, paper=False, align='BOTTOM_CENTER', layer='DIM')

    def frame(self, info):
        R = self.rect; T = self.text
        R(0, 0, PW, PH, 'THIN'); R(25, 5, 415, 292)
        for i in range(9):                         # 分区 1-8 / A-F（工程师按分区指位置）
            x = 25 + i * (390 / 8); self.line((x, 292), (x, 297), 'THIN', True); self.line((x, 0), (x, 5), 'THIN', True)
            if i < 8: T(str(i + 1), x + 390 / 16, 294.5, 2.5); T(str(i + 1), x + 390 / 16, 2.5, 2.5)
        for i in range(7):
            y = 5 + i * (287 / 6); self.line((20, y), (25, y), 'THIN', True); self.line((415, y), (420, y), 'THIN', True)
            if i < 6: T('ABCDEF'[5 - i], 22.5, y + 287 / 12, 2.5); T('ABCDEF'[5 - i], 417.5, y + 287 / 12, 2.5)
        x0, y0, x1, y1 = TB; R(x0, y0, x1, y1)
        # 左：更改栏 + 签字栏
        for y in (54, 47, 40, 33, 26, 19, 12): self.line((x0, y), (x0 + 90, y), 'THIN', True)
        for x in (x0 + 10, x0 + 20, x0 + 36, x0 + 52, x0 + 68): self.line((x, 33), (x, y1), 'THIN', True)
        for i, s in enumerate(['标记', '处数', '分区', '更改文件号', '签名', '年月日']):
            xs = [x0, x0 + 10, x0 + 20, x0 + 36, x0 + 52, x0 + 68, x0 + 90]; T(s, (xs[i] + xs[i + 1]) / 2, 36.5, 2.2)
        for x in (x0 + 14, x0 + 45, x0 + 59): self.line((x, y0), (x, 33), 'THIN', True)
        for i, (a, b) in enumerate([('设计', '标准化'), ('校核', '工艺'), ('主管设计', '审核'), ('', '批准')]):
            yy = 29.5 - i * 7; T(a, x0 + 7, yy, 2.2); T(b, x0 + 52, yy, 2.2)
        T('AI生产系统', x0 + 29.5, 29.5, 2.2)
        # 中：材料 / 阶段标记 重量 比例 / 件数 / 张数
        xm = x0 + 90; self.line((xm, y0), (xm, y1), 'FRAME', True); self.line((xm + 50, y0), (xm + 50, y1), 'FRAME', True)
        for y in (40, 33, 26, 14): self.line((xm, y), (xm + 50, y), 'THIN', True)
        T(info.get('mat') or '', xm + 25, 50, 5)
        for x in (xm + 22, xm + 36): self.line((x, 26), (x, 40), 'THIN', True)
        T('阶段标记', xm + 11, 36.5, 2.2); T('重量', xm + 29, 36.5, 2.2); T('比例', xm + 43, 36.5, 2.2)
        T(fmt(info.get('kg') or 0), xm + 29, 29.5, 2.5); T('1:%s' % fmt(self.S) if self.S >= 1 else '%s:1' % fmt(1 / self.S), xm + 43, 29.5, 2.5)
        T('%s件/套' % fmt(info.get('qty') or 1), xm + 25, 20, 3.5)
        T('共1张  第1张', xm + 15, 9.5, 2.2); self.line((xm + 30, y0), (xm + 30, 14), 'THIN', True); T('版本', xm + 36, 9.5, 2.2)
        # 右：公司 / 名称 / 图号
        xr = xm + 50
        for y in (47, 33, 14): self.line((xr, y), (x1, y), 'THIN', True)
        T(STD['company'], xr + 25, 54, 2.8); T(info.get('name') or '', xr + 25, 40, 3.5)
        T(info.get('dno') or '', xr + 25, 23.5, 3); T('替代', xr + 5, 9.5, 2.2)
        # 技术要求
        notes = [n for n in (info.get('notes') or []) if n]
        if notes:
            T('技术要求', 30, 57, 3.5, align='MIDDLE_LEFT')        # 左下角(标题栏左边)，不和视图、孔位表抢地方
            for i, n in enumerate(notes[:9]): T('%d. %s' % (i + 1, n), 30, 51 - i * 4.8, 2.5, align='MIDDLE_LEFT')

    def save(self, base):
        self.doc.saveas(base + '_图.dxf')
        import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
        from ezdxf.addons.drawing import RenderContext, Frontend
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, LineweightPolicy
        fig = plt.figure(figsize=(PW / 25.4, PH / 25.4)); ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK, lineweight_policy=LineweightPolicy.ABSOLUTE, lineweight_scaling=1.0)
        Frontend(RenderContext(self.doc), MatplotlibBackend(ax), config=cfg).draw_layout(self.m, finalize=False)
        ax.set_xlim(0, PW * self.S); ax.set_ylim(0, PH * self.S); ax.set_aspect('equal')
        fig.savefig(base + '.pdf'); plt.close(fig)

def pick_scale(w, h, aw, ah):
    for s in SCALES:
        if w / s <= aw and h / s <= ah: return s
    return SCALES[-1]

def runs(vals, tol=0.05):
    """等距序列检测：返回 (起点, 间距, 个数) 或 None"""
    if len(vals) < 3: return None
    d = [b - a for a, b in zip(vals, vals[1:])]
    p = snap((vals[-1] - vals[0]) / (len(vals) - 1))
    return (vals[0], p, len(vals)) if p > 0.5 and all(abs(x - p) < max(tol, 0.2) for x in d) else None

def uniq(vals, tol=0.05):
    out = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol: out.append(v)
    return out

def snap(v):
    """矢量提取有 ±0.05 抖动：靠近整数/0.5 的吸过去，其余保留 0.1"""
    r = round(v)
    if abs(v - r) < 0.08: return float(r)
    h = round(v * 2) / 2
    if abs(v - h) < 0.06: return h
    return round(v, 1)

def snap_poly(poly):
    from shapely.geometry import Polygon as Pg
    f = lambda cs: [(snap(x), snap(y)) for x, y in cs]
    q = Pg(f(poly.exterior.coords), [f(i.coords) for i in poly.interiors]).buffer(0)
    if q.geom_type == 'MultiPolygon': q = max(q.geoms, key=lambda g: g.area)
    return q.simplify(0.2)

def hole_groups(circles):
    """孔按孔径分组（相差 ≤0.15 的算同一孔径，取众数，抖动不再拆成两组）"""
    ds = sorted(2 * r for _, _, r in circles); cl = []
    for d in ds:
        if cl and d - cl[-1][-1] <= 0.15: cl[-1].append(d)
        else: cl.append([d])
    def key(d):
        for c in cl:
            if c[0] - 1e-9 <= d <= c[-1] + 1e-9:
                m = collections.Counter(round(x, 2) for x in c).most_common(1)[0][0]
                return round(sorted(c)[len(c) // 2] * 20) / 20 if len(c) > 2 else m
    g = collections.defaultdict(list)
    for x, y, r in circles: g[key(2 * r)].append((x, y))
    return sorted(g.items(), key=lambda kv: -len(kv[1]))

def cluster(vals, tol=0.3):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol: out[-1].append(v)
        else: out.append([v])
    return [sum(c) / len(c) for c in out]

# ---------------- 钢板 / 折弯件 ----------------
class Dims:
    """先收集后摆放：四周分层(每层 7mm)，去重，太小的不标"""
    def __init__(self, W, H):
        self.W, self.H = W, H; self.lv = dict(b=0, t=0, l=0, r=0); self.seen = set(); self.items = []
    def _ok(self, key, v, force):
        if key in self.seen or (abs(v) < 2 and not force): return False
        self.seen.add(key); return True
    def h(self, side, x1, y1, x2, y2, text=None, force=False):
        if not self._ok((side, round(x1, 1), round(x2, 1)), x2 - x1, force): return
        self.lv[side] += 1; self.items.append(('h', side, self.lv[side], (x1, y1), (x2, y2), text))
    def v(self, side, x1, y1, x2, y2, text=None, force=False):
        if not self._ok((side, round(y1, 1), round(y2, 1)), y2 - y1, force): return
        self.lv[side] += 1; self.items.append(('v', side, self.lv[side], (x1, y1), (x2, y2), text))
    def render(self, sh, M, gap):
        for o, side, lv, p1, p2, text in self.items:
            if o == 'h': sh.dim(M(*p1), M(*p2), M(p1[0], -gap * lv if side == 'b' else self.H + gap * lv), text=text)
            else: sh.dim(M(*p1), M(*p2), M(-gap * lv if side == 'l' else self.W + gap * lv, p1[1]), angle=90, text=text)

def ccw(a, b):
    return (math.degrees(math.atan2(b[1], b[0]) - math.atan2(a[1], a[0]))) % 360

def plate_drawing(dxf_in, out_base, info):
    from asm3d import read_flat
    F = read_flat(dxf_in); poly = snap_poly(F['poly'])
    circles = [(snap(x), snap(y), r) for x, y, r in F['circles']]
    bends = [(k, snap(p)) for k, p in F['bends']]
    bx0, by0, bx1, by1 = poly.bounds; W, H = bx1 - bx0, by1 - by0
    if bx0 or by0:
        from shapely.affinity import translate
        poly = translate(poly, -bx0, -by0); circles = [(x - bx0, y - by0, r) for x, y, r in circles]
        bends = [(k, p - (bx0 if k == 'v' else by0)) for k, p in bends]
    t = info.get('t') or 0; fold = info.get('fold'); bent = bool(bends)
    D = Dims(W, H); notes = list(STD['tech_plate'])
    vx = [(round(a, 1), round(b, 1)) for a, b in list(poly.exterior.simplify(0.8).coords)[:-1]]
    sym = sum(any(abs((W - a) - c) < 1.0 and abs(b - d) < 1.0 for c, d in vx) for a, b in vx) >= 0.9 * len(vx)
    # ---- 外形 ----
    D.h('b', 0, 0, W, 0, force=True); D.v('l', 0, 0, 0, H, force=True)
    for top in (True, False):
        xs = [v for v in cluster([a for a, b in vx if (b > H / 2) == top], 2.0) if 2 < v < W - 2]
        yref = lambda a: (max if top else min)(b for c, b in vx if abs(c - a) < 2.1)
        side = 't' if top else 'b'
        if sym:
            for w in sorted(set(round(W - 2 * a, 1) for a in xs if a < W / 2 - 0.5))[:4]:
                a = (W - w) / 2; D.h(side, a, yref(a), a + w, yref(a))
        else:
            for a in xs[:4]: D.h(side, 0, H if top else 0, a, yref(a))
    for left in ((True,) if sym else (True, False)):
        ys = [v for v in cluster([b for a, b in vx if (a < W / 2) == left], 2.0) if 2 < v < H - 2]
        for b in ys[:4]:
            xr = (min if left else max)(a for a, c in vx if abs(c - b) < 2.1)
            D.v('l' if left else 'r', 0 if left else W, 0, xr, b)
    # ---- 斜边角度 ----
    angs = []; seen = set(); pts = vx + vx[:1]
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]; L = math.hypot(dx, dy)
        ang = math.degrees(math.atan2(abs(dy), abs(dx)))
        if L < 8 or not (0.5 < ang < 89.5): continue
        key = round(min(ang, 90 - ang), 1)
        if key in seen or len(seen) >= 3: continue
        seen.add(key); angs.append((a, b, L, ang))
    # ---- 孔 ----
    hl = []; irr = []
    for d, pts_ in hole_groups(circles):
        n = len(pts_); tol = STD['hole_tol']['tube'] if n >= STD['tube_holes_min'] else STD['hole_tol']['default']
        txt = ('%d-Ø%s' % (n, fmt(d)) if n > 1 else 'Ø%s' % fmt(d)) + (' ' + tol if tol else '')
        ys = cluster([p[1] for p in pts_]); ry = runs(ys) if n >= 6 else None
        rows = collections.defaultdict(list)
        for x, y in pts_: rows[min(ys, key=lambda v: abs(v - y))].append(x)
        pat = []
        if n >= 6:
            for yk, row in sorted(rows.items(), key=lambda kv: (-len(kv[1]), kv[0])):
                xs_ = cluster(row); rx = runs(xs_)
                if rx and all(abs(xs_[0] - q[0]) > 0.3 for q in pat): pat.append((xs_[0], xs_[-1], rx, yk))
                if len(pat) >= 2: break
        if ry or pat:
            if ry: D.v('r', W, ys[0], W, ys[-1], text='%d*%s=%s' % (ry[2] - 1, fmt(ry[1]), fmt(ys[-1] - ys[0]))); D.v('r', W, 0, W, ys[0])
            elif len(ys) == 1: D.v('r', W, 0, W, ys[0])
            for a, b, rx, yk in pat: D.h('b', a, yk, b, yk, text='%d*%s=%s' % (rx[2] - 1, fmt(rx[1]), fmt(b - a)))
            if pat: D.h('b', 0, 0, pat[0][0], pat[0][3])
        else:
            irr.append((d, pts_, txt)); continue                   # 不规则孔：进孔位表
        at = max(pts_, key=lambda p: (p[0] - p[1] * 0.3)); hl.append((at, d, txt))
    table = []
    nirr = sum(len(p) for _, p, _ in irr)
    if nirr <= 3:
        for d, pts_, txt in irr:
            for x, y in pts_: D.h('b', 0, 0, x, y); D.v('l', 0, 0, x, y)
            at = max(pts_, key=lambda p: (p[0] - p[1] * 0.3)); hl.append((at, d, txt))
    else:
        for gi, (d, pts_, txt) in enumerate(irr):
            tag = 'ABCDEFGHJKLMNPQRSTUVWXYZ'[gi % 24]
            for j, (x, y) in enumerate(sorted(pts_, key=lambda p: (round(p[1], 0), p[0]))):
                table.append(('%s%d' % (tag, j + 1), x, y, d, txt))
    # ---- 开口 ----
    ops = []
    for it in list(poly.interiors)[:4]:
        a0, b0, a1, b1 = (snap(v) for v in Polygon(it).bounds); ops.append((a0, b0, a1, b1))
        D.h('b', 0, 0, a0, b0); D.v('l', 0, 0, a0, b0)
    if len(poly.interiors) > 4: notes.append('其余开口尺寸以下料图 DXF 为准')
    # ---- 折弯线到边 ----
    hs = sorted(bends, key=lambda b: b[1]); kind = hs[0][0] if hs else None; Lb = (H if kind == 'h' else W) if hs else 0
    for _, p in hs:
        ref = 0 if p <= Lb / 2 else Lb
        if kind == 'h': D.v('r', W, min(ref, p), W, max(ref, p))
        else: D.h('t', min(ref, p), H, max(ref, p), H)
    # ---- 比例与摆放：主视图 + 四周尺寸层 + 右侧孔径标签，放进 x 32..(bent?315:330)，y 66..285 ----
    gp = 8.0; lab_w = max([len(x[2]) * 2.3 + 14 for x in hl] or [0])
    xr_max = 318 if (bent or table) else 335
    aw = xr_max - 32 - gp * (D.lv['l'] + D.lv['r']) - lab_w - 6
    ah = 285 - 66 - gp * (D.lv['b'] + D.lv['t']) - 6
    S = pick_scale(W, H, max(aw, 60), max(ah, 50)); sh = Sheet(S); P = sh.P; gap = gp * S
    ox = (32 + gp * D.lv['l'] + 4) * S; oy = (64 + gp * D.lv['b'] + 4) * S
    if H / S + gp * (D.lv['b'] + D.lv['t']) < ah: oy += (ah - H / S - gp * (D.lv['b'] + D.lv['t'])) / 2 * S
    def M(x, y): return (ox + x, oy + y)
    sh.m.add_lwpolyline([M(*p) for p in poly.exterior.coords], close=True, dxfattribs={'layer': 'OUT'})
    for it in poly.interiors: sh.m.add_lwpolyline([M(*p) for p in it.coords], close=True, dxfattribs={'layer': 'OUT'})
    for x, y, r in circles:
        sh.m.add_circle(M(x, y), r, dxfattribs={'layer': 'OUT'})
        if r * 2 / S > 4:
            e = r * 1.3; sh.m.add_line(M(x - e, y), M(x + e, y), dxfattribs={'layer': 'CENTER'}); sh.m.add_line(M(x, y - e), M(x, y + e), dxfattribs={'layer': 'CENTER'})
    if sym: sh.m.add_line(M(W / 2, -4 * S), M(W / 2, H + 4 * S), dxfattribs={'layer': 'CENTER'})
    D.render(sh, M, gap)
    for a0, b0, a1, b1 in ops:
        sh.dim(M(a0, b1), M(a1, b1), M(a0, b1 + 3 * S)); sh.dim(M(a1, b0), M(a1, b1), M(a1 + 3 * S, b0), angle=90)
    for a, b, L, ang in angs:
        c, o = (a, b) if a[1] >= b[1] else (b, a)
        u = ((o[0] - c[0]) / L, (o[1] - c[1]) / L); r = min(L * 0.7, 18 * S)
        ref = (1 if o[0] > c[0] else -1, 0) if ang <= 45 else (0, -1)
        v1, v2 = (u, ref) if ccw(u, ref) <= 180 else (ref, u)
        p1 = (c[0] + v1[0] * r, c[1] + v1[1] * r); p2 = (c[0] + v2[0] * r, c[1] + v2[1] * r)
        mid = (v1[0] + v2[0], v1[1] + v2[1]); ml = math.hypot(*mid) or 1
        sh.adim(M(*c), M(*p1), M(*p2), M(c[0] + mid[0] / ml * r * 1.15, c[1] + mid[1] / ml * r * 1.15))
    lx = W + gap * (D.lv['r'] + 1); used = []
    for at, d, txt in hl:
        ly = min(max(at[1], 0), H)
        while any(abs(ly - q) < 6 * S for q in used): ly -= 6 * S
        used.append(ly); r = d / 2
        sh.leader(M(at[0] + r * 0.7, at[1] - r * 0.7), M(lx, ly), txt)
    if table:
        for tg, x, y, d, _ in table: sh.text(tg, *M(x + d / 2 + 0.8 * S, y + d / 2 + 0.3 * S), h=2.0, paper=False, align='BOTTOM_LEFT')
        sh.text('0,0', *M(-1.5 * S, -1.5 * S), h=2.0, paper=False, align='TOP_RIGHT')
        top = 160 if bent else 272; per = max(8, int((top - 72) / 3.6) - 2); rows = table[:per * 2]
        if len(table) > len(rows): notes.append('孔位表只列前 %d 个，其余以下料图 DXF 为准' % len(rows))
        for c in range((len(rows) + per - 1) // per):
            x0 = 322 + c * 46; y0 = top
            sh.text('孔位表(原点=左下角)' if c == 0 else '', x0, y0 + 4, h=2.5, align='MIDDLE_LEFT')
            for j, hdr in enumerate(['孔号', 'X', 'Y', '孔径']): sh.text(hdr, x0 + [4, 14, 26, 38][j], y0 - 1.5, h=2.2)
            sh.line((x0, y0 + 1), (x0 + 45, y0 + 1), 'THIN', True); sh.line((x0, y0 - 3.5), (x0 + 45, y0 - 3.5), 'THIN', True)
            for i, (tg, x, y, d, _) in enumerate(rows[c * per:(c + 1) * per]):
                yy = y0 - 6 - i * 3.6
                for j, v in enumerate([tg, fmt(x), fmt(y), 'Ø' + fmt(d)]): sh.text(v, x0 + [4, 14, 26, 38][j], yy, h=2.0)
    if bent:
        degs = (fold or {}).get('deg') or []
        R = STD['bend_r'].get(fmt(t)) or (t + 1)
        for i, (k, pos) in enumerate(hs):
            dg = degs[i] if i < len(degs) else None
            lab = ('%s %s° R%s' % ('上' if dg > 0 else '下', fmt(abs(dg)), fmt(R))) if dg is not None else '折弯(角度见原图)'
            if k == 'h':
                sh.m.add_line(M(-3 * S, pos), M(W + 3 * S, pos), dxfattribs={'layer': 'BEND'}); sh.text(lab, *M(W * 0.35, pos + 1.0 * S), h=2.5, paper=False, align='BOTTOM_LEFT')
            else:
                sh.m.add_line(M(pos, -3 * S), M(pos, H + 3 * S), dxfattribs={'layer': 'BEND'}); sh.text(lab, *M(pos - 1.0 * S, H * 0.35), h=2.5, paper=False, align='BOTTOM_LEFT', rot=90)
        notes.append('折弯内圆角 R%s；“上/下”为从本视图看的折弯方向' % fmt(R))
        if not degs: notes.append('折弯角度未从装配规格取得，按原图核对')
        section(sh, hs, Lb, t, degs, R)
    elif table: notes.insert(0, '板厚 t=%s' % fmt(t))
    else:                                                       # 侧视：板厚
        s2 = P(372, 150); hh = min(H, 120 * S)
        sh.m.add_lwpolyline([(s2[0], s2[1]), (s2[0] + t, s2[1]), (s2[0] + t, s2[1] + hh), (s2[0], s2[1] + hh)], close=True, dxfattribs={'layer': 'OUT'})
        sh.leader((s2[0] + t, s2[1] + hh * 0.2), (s2[0] + t + 8 * S, s2[1] + hh * 0.2 - 6 * S), 't=%s' % fmt(t))
    if info.get('notes_extra'): notes += info['notes_extra']
    sh.frame(dict(info, notes=notes)); sh.save(out_base)
    return S

def section(sh, hs, L, t, degs, R):
    """折弯截面：按展开长度和各折弯角度画出成形后的轮廓（右上角，可独立比例）"""
    ps = [0] + [p for _, p in hs] + [L]; segs = [b - a for a, b in zip(ps, ps[1:])]
    if not degs: degs = [0] * (len(ps) - 2)
    x = y = 0.0; a = 0.0; pts = [(0, 0)]
    for i, s in enumerate(segs):
        x += s * math.cos(a); y += s * math.sin(a); pts.append((x, y))
        if i < len(degs): a += math.radians(degs[i])
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; w = max(xs) - min(xs); h = max(ys) - min(ys)
    S2 = pick_scale(max(w, h), max(w, h), 75, 75); k = sh.S / S2    # 截面在图上 ≤80mm
    cx, cy = sh.P(370, 215); mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    Q = [(cx + (px - mx) * k, cy + (py - my) * k) for px, py in pts]
    sh.m.add_lwpolyline(Q, dxfattribs={'layer': 'OUT', 'const_width': max(t * k, 0.5 * sh.S * 0.35)})
    for i in range(1, len(Q) - 1):
        if i - 1 < len(degs) and degs[i - 1]:
            sh.text('%s°' % fmt(abs(degs[i - 1])), Q[i][0] + 2 * sh.S, Q[i][1] + 2 * sh.S, h=2.5, paper=False, align='BOTTOM_LEFT')
    sh.text('折弯截面' + ('' if S2 == sh.S else ' 1:%s' % fmt(S2)), cx, cy + 45 * sh.S, h=3.5, paper=False)
    seq = []
    for i, sg in enumerate(segs):
        seq.append(fmt(sg))
        if i < len(degs): seq.append('%s%s°' % ('上' if degs[i] > 0 else '下', fmt(abs(degs[i]))))
    line, out = '', []
    for x in seq:
        if len(line) + len(x) > 34: out.append(line); line = ''
        line += (' → ' if line else '') + x
    out.append(line)
    for i, l in enumerate(['展开各段(mm)：'] + out): sh.text(l, cx - 40 * sh.S, cy - 42 * sh.S - i * 4.5 * sh.S, h=2.5, paper=False, align='MIDDLE_LEFT')

# ---------------- 扁钢 / 管 / 圆钢 ----------------
def profile_drawing(out_base, info):
    """info: kind(flat|tube|bar), L, b, h(扁钢宽厚) / od, wall / d, bevel(bool)"""
    L = info['L']; k = info['kind']
    S = pick_scale(L, 60, 300, 60); sh = Sheet(S); P = sh.P
    if k == 'flat': hh = info['b']
    elif k == 'tube': hh = info['od']
    else: hh = info['d']
    ox, oy = P(50, 170)
    def M(x, y): return (ox + x, oy + y)
    sh.m.add_lwpolyline([M(0, 0), M(L, 0), M(L, hh), M(0, hh)], close=True, dxfattribs={'layer': 'OUT'})
    sh.m.add_line(M(-3 * S, hh / 2), M(L + 3 * S, hh / 2), dxfattribs={'layer': 'CENTER'})
    if k == 'tube':
        w = info['wall']; sh.m.add_line(M(0, w), M(L, w), dxfattribs={'layer': 'HIDDEN'}); sh.m.add_line(M(0, hh - w), M(L, hh - w), dxfattribs={'layer': 'HIDDEN'})
    Lc = L + (STD['bevel_shrink'] if info.get('bevel') else 0)
    sh.dim(M(0, 0), M(L, 0), M(0, -8 * S), text=fmt(L) if not info.get('bevel') else '%s(下料 %s)' % (fmt(L), fmt(Lc)))
    sh.dim(M(L, 0), M(L, hh), M(L + 8 * S, 0), angle=90)
    if info.get('bevel'):
        for xx, sgn in ((0, 1), (L, -1)):
            sh.m.add_line(M(xx, hh), M(xx + sgn * 4 * S, hh - 4 * S), dxfattribs={'layer': 'THIN'})
        sh.leader(M(2 * S, hh - 2 * S), M(25 * S, hh + 14 * S), '两端开坡口(按焊接要求)')
    # 截面
    cx, cy = P(330, 110); k2 = 1.0
    T2 = pick_scale(max(hh, info.get('h') or 0) * 1.0, hh, 50, 50); k2 = S / T2
    if k == 'flat':
        b, h = info['b'], info['h']
        sh.m.add_lwpolyline([(cx - b * k2 / 2, cy - h * k2 / 2), (cx + b * k2 / 2, cy - h * k2 / 2), (cx + b * k2 / 2, cy + h * k2 / 2), (cx - b * k2 / 2, cy + h * k2 / 2)], close=True, dxfattribs={'layer': 'OUT'})
        sh.dim((cx - b * k2 / 2, cy - h * k2 / 2), (cx + b * k2 / 2, cy - h * k2 / 2), (cx, cy - h * k2 / 2 - 6 * S), text=fmt(b))
        sh.dim((cx + b * k2 / 2, cy - h * k2 / 2), (cx + b * k2 / 2, cy + h * k2 / 2), (cx + b * k2 / 2 + 6 * S, cy), angle=90, text=fmt(h))
        sh.text('截面 %s×%s' % (fmt(b), fmt(h)) + ('' if T2 == S else '  1:%s' % fmt(T2)), cx, cy + max(h * k2, 10 * S) + 6 * S, h=3, paper=False)
    else:
        od = hh; sh.m.add_circle((cx, cy), od * k2 / 2, dxfattribs={'layer': 'OUT'})
        if k == 'tube': sh.m.add_circle((cx, cy), (od / 2 - info['wall']) * k2, dxfattribs={'layer': 'OUT'})
        sh.text(('截面 Ø%s×%s' % (fmt(od), fmt(info['wall'])) if k == 'tube' else '截面 Ø%s' % fmt(od)) + ('' if T2 == S else '  1:%s' % fmt(T2)), cx, cy + od * k2 / 2 + 8 * S, h=3, paper=False)
    notes = list(STD['tech_profile']) + (info.get('notes_extra') or [])
    if info.get('bevel'): notes.append('坡口焊接件：下料长度加 %s（焊接收缩），焊后总长 %s' % (fmt(STD['bevel_shrink']), fmt(L)))
    sh.frame(dict(info, notes=notes)); sh.save(out_base)
    return S
