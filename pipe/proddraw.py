"""AI生产系统 · 零件生产图纸 v2（工程师 2026-12-07 第 2 轮：版式向客户原图看齐）
用法(库)：
  plate_drawing(dxf_in, out_base, info)   钢板/折弯件：主视图(展开) + 板厚侧视 + 折弯图(成形截面) + 标注
  profile_drawing(out_base, info)         扁钢/管/圆钢：断开画法主视 + 俯视/截面 + 端头切角/坡口详图
info: name, dno, mat, t, qty, kg, fold{deg}, notes_extra, find(件号)
版式规则（knowledge/production-drawings.md）：
- 图纸坐标 = A3 毫米，每个视图有自己的标准比例(M 1:5 写在视图上方)，尺寸数字都是实物尺寸
- 比例只用标准值；主视图尽量占满图面；细长件用断开画法(波浪线)，比例按截面能看清来选
- 尺寸：链式标注，按“短的靠里、长的靠外”分层，同层不重叠；总长总宽在最外层
- 孔：同径分组 n-Ød H11 引出；规则孔阵 n×p=总长；法兰孔按分布圆 PCD 标；孔多且不规则出孔位表
- 倒角：n-C 值 引出到倒角；圆角 n-R；斜边两直角边入链，角度加括号作参考
- 折弯件：展开图上折弯线+“上/下 角度 R”，旁边画折弯图(成形截面)标各边外形尺寸和角度
"""
import os, sys, json, math, collections, re
import site_rules
from drawing_colors import category
import ezdxf
import numpy as np
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import Polygon, Point, LineString, box
from shapely.affinity import translate, rotate as srotate
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
ezdxf.options.support_dirs.append(HERE)
STD = json.load(open(os.path.join(HERE, 'drawstd.json')))
_LOC = os.path.join(os.path.dirname(HERE), 'projects', '_cfg', 'drawstd.json')
if os.path.exists(_LOC): STD.update(json.load(open(_LOC)))
PW, PH = 420.0, 297.0
TB = (225.0, 5.0, 415.0, 61.0)
SCALES = [0.2, 0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 10, 15, 20, 25, 30, 40, 50]   # GB/T 14690 第一、二系列
TH = 2.5                                                    # 尺寸数字字高

RA_OUT = 8.0                                                # 折弯角度标在角外时弧的最小半径(图面 mm)
LV1, LVN = 7.0, 6.0                                         # 第一层尺寸线离轮廓 / 层间距
K_FACTOR = 0.44
EXACT = False                                               # 读图导入：几何来自精确数据，尺寸保留两位，不往整数凑
TAPDRILL = {'M5': 4.2, 'M6': 5.0, 'M8': 6.8, 'M10': 8.5, 'M12': 10.2, 'M16': 14.0, 'M20': 17.5}

def fmt(v):
    v = round(v, 2); return ('%d' % v) if abs(v - round(v)) < 0.005 else ('%.2f' % v).rstrip('0').rstrip('.')
def sc_txt(S): return 'M 1:%s' % fmt(S) if S >= 1 else 'M %s:1' % fmt(1 / S)
def tw(s, h=TH): return sum(h * (1.3 if ord(c) > 255 else 0.68) for c in s)      # simhei 实测：汉字约 1.3h 宽
def snap(v):
    if EXACT: return round(v, 2)
    r = round(v)
    if abs(v - r) < 0.08: return float(r)
    h = round(v * 2) / 2
    return h if abs(v - h) < 0.06 else round(v, 1)
def cluster(vals, tol=0.3):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol: out[-1].append(v)
        else: out.append([v])
    return [sum(c) / len(c) for c in out]
def runs(vals, tol=0.2):
    if len(vals) < 3: return None
    d = [b - a for a, b in zip(vals, vals[1:])]; p = snap((vals[-1] - vals[0]) / (len(vals) - 1))
    return (vals[0], p, len(vals)) if p > 0.5 and all(abs(x - p) < tol for x in d) else None

# ======================= 图纸 =======================
def _seg_box(a, b, r, pad=0.3):
    """线段 a-b 是否穿过矩形 r=(x0,y0,x1,y1)(外扩 pad)：Liang-Barsky"""
    x0, y0, x1, y1 = r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad
    dx, dy = b[0] - a[0], b[1] - a[1]; t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0: return False
        else:
            t = q / p
            if p < 0: t0 = max(t0, t)
            else: t1 = min(t1, t)
            if t0 > t1: return False
    return True

def _seg_seg(a, b, c, d):
    """两线段是否相交(端点挨着不算)"""
    if min(math.dist(a, c), math.dist(a, d), math.dist(b, c), math.dist(b, d)) < 0.4: return False
    def cr(o, p, q): return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cr(c, d, a), cr(c, d, b), cr(a, b, c), cr(a, b, d)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


class Occ:
    """已占用区域(图纸 mm 矩形)，引出标注找空位用"""
    def __init__(self): self.r = []; self.soft = set()
    def add(self, x0, y0, x1, y1): self.r.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    def hit(self, x0, y0, x1, y1, pad=0.8, soft=False):
        """soft=True：视图本体框(板内空白)不算占用，由调用方另查图形"""
        return any(not (x1 + pad < a or x0 - pad > c or y1 + pad < b or y0 - pad > d) for i, (a, b, c, d) in enumerate(self.r) if not (soft and i in self.soft))

class Sheet:
    def __init__(self, size='A3'):
        self.size = size; self.PW, self.PH = {'A3': (420.0, 297.0), 'A2': (594.0, 420.0), 'A1': (841.0, 594.0), 'A0': (1189.0, 841.0)}[size]; self.TB = (self.PW - 195, 5.0, self.PW - 5, 61.0)
        from cut_scale import new_metric_sheet
        d = self.doc = new_metric_sheet(); self.m = d.modelspace(); self.occ = Occ()
        st_ = d.styles.add('CN', font='gbenor.shx'); st_.dxf.bigfont = 'gbcbig.shx'   # 字体(RJ 12-12：要纤细清晰)：DXF 用 CAD 国标细线字体，PDF 渲染用 pipe/fonts/SXThin.ttf(黑体细 + 补 Ø↧ 字形，装在 /Library/Fonts)
        # 国标图线(GB/T 4457.4-2002、GB/T 17450、GB/T 14665-2012)：粗:细 = 2:1；A0/A1 用 0.7/0.35，A2~A4 用 0.5/0.25
        # 粗实线=可见轮廓；细实线=尺寸线/尺寸界线/引出线/剖面线；细虚线=不可见轮廓；细点画线=中心线/对称线/轴线；细双点画线=相邻件/折弯线
        thick, thin = (70, 35) if size in ('A0', 'A1') else (50, 25)
        d.linetypes.add('GB_CENTER', pattern=[17.0, 12.0, -2.0, 1.0, -2.0], description='GB 细点画线 ____ . ____')
        d.linetypes.add('GB_HIDDEN', pattern=[5.0, 4.0, -1.0], description='GB 细虚线 ---- ----')
        d.linetypes.add('GB_PHANTOM', pattern=[21.0, 12.0, -2.0, 1.0, -2.0, 1.0, -3.0], description='GB 细双点画线')
        # 图层颜色按 GB/T 14665：粗实线 白(7)，细实线 绿(3)，虚线 黄(2)，点画线 红(1)，双点画线 粉红(6)
        for n, lw, col, lt in (('OUT', thick, 7, 'CONTINUOUS'), ('THIN', thin, 3, 'CONTINUOUS'), ('CENTER', thin, 1, 'GB_CENTER'), ('HIDDEN', thin, 2, 'GB_HIDDEN'),
                               ('DIM', thin, 3, 'CONTINUOUS'), ('FRAME', thick, 7, 'CONTINUOUS'), ('TEXT', thin, 3, 'CONTINUOUS'), ('BEND', thin, 6, 'GB_PHANTOM'),
                               ('WELD', thick, 7, 'CONTINUOUS'), ('LEAD', 18, 5, 'CONTINUOUS'), ('NODE', thin, 1, 'CONTINUOUS')):   # NODE：节点(局部放大)圈和字母，红色(RJ 12-12)     # 引线：比尺寸线还细，蓝色(工程师 12-08)
            d.layers.add(n, lineweight=lw, color=col, linetype=lt)
        self.views = {}
        self.tocc = []; self.lsegs = []; self.nogo = []                                # 已放的文字/符号框、已画的引线段(引线不压字、字不压引线)
        d.header['$LTSCALE'] = 1.0; d.header['$CELTSCALE'] = 1.0; d.header['$LWDISPLAY'] = 1
        ds = d.dimstyles.new('SX')
        for k, v in dict(dimtxsty='CN', dimtxt=TH, dimasz=2.2, dimexe=1.5, dimexo=1.0, dimscale=1, dimgap=0.7, dimdec=2, dimadec=0, dimzin=8, dimazin=2,
                         dimtad=1, dimtih=0, dimtoh=0, dimclrd=0, dimclre=0, dimtmove=2, dimdsep=46, dimtix=0, dimlwd=thin, dimlwe=thin).items():
            ds.dxf.set(k, v)
    def text(self, s, x, y, h=TH, align='MIDDLE_CENTER', rot=0, layer='TEXT', occ=True):
        t = self.m.add_text(s, height=h, rotation=rot, dxfattribs={'style': 'CN', 'layer': layer}); t.set_placement((x, y), align=TextEntityAlignment[align])
        if occ:
            w = tw(s, h); ax = {'LEFT': 0, 'CENTER': 0.5, 'RIGHT': 1}[align.split('_')[1]]; ay = {'BOTTOM': 0, 'MIDDLE': 0.5, 'TOP': 1}[align.split('_')[0]]
            bx = (x - ax * w, y - ay * h, x + (1 - ax) * w, y + (1 - ay) * h) if rot % 180 == 0 else (x - (1 - ay) * h, y - ax * w, x + ay * h, y + (1 - ax) * w)
            self.occ.add(*bx); self.tocc.append(bx)
        return t
    def line(self, a, b, layer='OUT'): return self.m.add_line(a, b, dxfattribs={'layer': layer})
    def pl(self, pts, closed=False, layer='OUT', **kw): return self.m.add_lwpolyline(pts, close=closed, dxfattribs=dict(layer=layer, **kw))
    def circle(self, c, r, layer='OUT'): return self.m.add_circle(c, r, dxfattribs={'layer': layer})
    def arrow(self, tip, frm, size=2.2, layer='DIM'):
        dx, dy = tip[0] - frm[0], tip[1] - frm[1]; L = math.hypot(dx, dy) or 1; ux, uy = dx / L, dy / L
        b = (tip[0] - ux * size, tip[1] - uy * size); n = (-uy * size * 0.18, ux * size * 0.18)
        self.m.add_solid([tip, (b[0] + n[0], b[1] + n[1]), (b[0] - n[0], b[1] - n[1])], dxfattribs={'layer': layer})
    def lead_ok(self, pts, box=None, soft=False):
        """引线折线 pts 不穿过任何已放的文字/符号/件号，不和已有引线交叉；文字框 box 不压图形、不压引线"""
        if box is not None:
            if self.occ.hit(*box, pad=0.5, soft=soft): return False
            if any(_seg_box(p, q, box, 0.4) for p, q in self.lsegs): return False
        for a, b in zip(pts, pts[1:]):
            if any(_seg_box(a, b, r, 0.4) for r in self.tocc): return False
            if any(_seg_seg(a, b, c, d) for c, d in self.lsegs): return False
        return True
    def lead_commit(self, pts, box=None):
        self.lsegs += list(zip(pts, pts[1:]))
        if box is not None: self.tocc.append(box); self.occ.add(*box)
    def dim(self, p1, p2, base, angle=0, text='', loc=None):
        kw = dict(base=base, p1=p1, p2=p2, angle=angle, dimstyle='SX', dxfattribs={'layer': 'DIM'}, text=text)
        if loc: kw['location'] = loc
        self.m.add_linear_dim(**kw).render()
        if loc and text:                                                # 数字挪到尺寸界线外：尺寸线延长到数字底下(工程师 12-09：错位移出的数字下面要有横线)
            w = tw(text) / 2 + 0.6
            if angle == 0:
                lo, hi = sorted((p1[0], p2[0])); y = base[1]
                if loc[0] - w > hi: self.line((hi, y), (loc[0] + w, y), 'DIM')
                elif loc[0] + w < lo: self.line((lo, y), (loc[0] - w, y), 'DIM')
            else:
                lo, hi = sorted((p1[1], p2[1])); x = base[0]
                if loc[1] - w > hi: self.line((x, hi), (x, loc[1] + w), 'DIM')
                elif loc[1] + w < lo: self.line((x, lo), (x, loc[1] - w), 'DIM')
    def adim(self, center, p1, p2, base, text='<>', ov=None, loc=None):
        try: self.m.add_angular_dim_3p(base=base, center=center, p1=p1, p2=p2, dimstyle='SX', text=text, override=ov, location=loc, dxfattribs={'layer': 'DIM'}).render()
        except Exception: pass
    def _geo_near(self, at, tol=0.8):
        """at 附近的轮廓线方向(度，0~180)：引线不能顺着这条边引出"""
        out = []
        for e in self.m.query('LINE LWPOLYLINE'):
            if e.dxf.layer in ('LEAD', 'DIM', 'CENTER'): continue
            if e.dxftype() == 'LINE': segs = [((e.dxf.start[0], e.dxf.start[1]), (e.dxf.end[0], e.dxf.end[1]))]
            else:
                pp = [(p[0], p[1]) for p in e.get_points('xy')]; segs = list(zip(pp, pp[1:])) + ([(pp[-1], pp[0])] if e.closed and len(pp) > 2 else [])
            for p, q in segs:
                if _seg_box(p, q, (at[0] - tol, at[1] - tol, at[0] + tol, at[1] + tol), 0) and math.dist(p, q) > 0.3:
                    out.append(math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])) % 180)
        return out
    def _dimgeo(self):
        """已画尺寸的尺寸线/界线(线段)和数字框：引线尽量不穿、文字不压"""
        segs, boxes = [], []
        for e in self.m.query('DIMENSION'):
            try: ves = list(e.virtual_entities())
            except Exception: continue
            for v in ves:
                t = v.dxftype()
                if t == 'LINE': segs.append(((v.dxf.start[0], v.dxf.start[1]), (v.dxf.end[0], v.dxf.end[1])))
                elif t == 'ARC':                                         # 角度尺寸的弧
                    try:
                        c_, r_ = v.dxf.center, v.dxf.radius; a0_, a1_ = v.dxf.start_angle, v.dxf.end_angle
                        if a1_ < a0_: a1_ += 360
                        pp = [(c_[0] + r_ * math.cos(math.radians(a0_ + (a1_ - a0_) * k / 8)), c_[1] + r_ * math.sin(math.radians(a0_ + (a1_ - a0_) * k / 8))) for k in range(9)]
                        segs += list(zip(pp, pp[1:]))
                    except Exception: pass
                elif t in ('MTEXT', 'TEXT'):
                    try:
                        ip = v.dxf.insert; tx = v.plain_text() if t == 'MTEXT' else v.dxf.text; hh = v.dxf.char_height if t == 'MTEXT' else v.dxf.height
                        rot = (v.dxf.get('rotation', 0) or 0) % 180; ww = tw(tx, hh) / 2 + 0.5; hb = hh / 2 + 0.5
                        boxes.append((ip[0] - ww, ip[1] - hb, ip[0] + ww, ip[1] + hb) if rot < 45 or rot > 135 else (ip[0] - hb, ip[1] - ww, ip[0] + hb, ip[1] + ww))
                    except Exception: pass
        return segs, boxes
    def leader(self, at, s, pref=None, arrow=True, h=TH, dot=False, layer='LEAD'):
        """引出标注(工程师 12-08/12-09)：折线引出，文字放空白处；引线不压字、字不压引线和图形；
        斜线段不能水平/竖直，也不能顺着所指的边(接近重合)；先找不穿尺寸线、尺寸界线、尺寸数字的位置"""
        w = tw(s, h) + 1.5; edir = self._geo_near(at); dsegs, dboxes = self._dimgeo()
        gsegs = []; gcirc = []                                          # 图形(轮廓线、孔)：板内空白处落字时不能压
        for e in self.m.query('LINE LWPOLYLINE CIRCLE ARC'):
            if e.dxf.layer in ('LEAD', 'DIM'): continue
            t_ = e.dxftype()
            if t_ == 'LINE': gsegs.append(((e.dxf.start[0], e.dxf.start[1]), (e.dxf.end[0], e.dxf.end[1])))
            elif t_ == 'LWPOLYLINE':
                pp = [(p[0], p[1]) for p in e.get_points('xy')]; gsegs += list(zip(pp, pp[1:])) + ([(pp[-1], pp[0])] if e.closed and len(pp) > 2 else [])
            else: c_ = e.dxf.center; r_ = e.dxf.radius; gcirc.append((c_[0] - r_, c_[1] - r_, c_[0] + r_, c_[1] + r_))
        def inner_ok(bx):
            if any(not (bx[2] < q[0] or bx[0] > q[2] or bx[3] < q[1] or bx[1] > q[3]) for q in self.nogo): return False     # 不落在开口(方孔)里
            if any(not (bx[2] + 0.6 < q[0] or bx[0] - 0.6 > q[2] or bx[3] + 0.6 < q[1] or bx[1] - 0.6 > q[3]) for q in gcirc): return False
            return not any(_seg_box(p, q, bx, 0.6) for p, q in gsegs)
        def ang_ok(a):
            if abs(math.sin(math.radians(a))) < 0.26 or abs(math.cos(math.radians(a))) < 0.26: return False      # 15° 以内算水平/竖直
            return all(min(abs((a % 180) - d), 180 - abs((a % 180) - d)) >= 25 for d in edir)
        cands = [a for a in (pref or []) + [45, 135, -45, -135, 30, 150, -30, -150, 60, 120, -60, -120, 20, 160, -20, -160, 70, 110, -70, -110] if ang_ok(a)]
        for strict in (2, 1, 0):
            for r in ((9, 13, 18, 24, 31, 40, 52, 66) if strict else (9, 13, 18, 24, 31, 40, 52, 66, 82)):
                for a in cands:
                    ex = at[0] + r * math.cos(math.radians(a)); ey = at[1] + r * math.sin(math.radians(a))
                    d = 1 if math.cos(math.radians(a)) >= -0.01 else -1
                    for ext in (0, 10, 22, 36):
                        xs, xe = ex + d * ext, ex + d * (ext + w)
                        x0, x1 = min(xs, xe, ex), max(xs, xe, ex)
                        if not (27 < x0 and x1 < self.PW - 7 and 8 < ey < self.PH - 8): continue
                        if self.TB[0] - 1 < x1 and x0 < self.TB[2] and ey < self.TB[3] + 1: continue
                        box = (min(xs, xe), ey - 0.3, max(xs, xe), ey + h + 0.8)
                        pts = [at, (ex, ey), (xe, ey)]
                        if not self.lead_ok(pts[:2], box, soft=True) or not self.lead_ok([(ex, ey), (xs, ey)]): continue
                        if self.occ.hit(*box, pad=0.5) and not inner_ok((min(ex, xe), ey - 0.3, max(ex, xe), ey + h + 0.8)): continue   # 落在板内：字和水平段不压图形
                        if strict:
                            sh_ = ((ex, ey), (xe, ey)); sl_ = (at, (ex, ey))
                            if any(_seg_box(p, q, b_, 0.6) for p, q in (sh_, sl_) for b_ in dboxes): continue      # 不穿尺寸数字
                            if any(_seg_box(p, q, box, 0.6) for p, q in dsegs): continue                          # 字不压尺寸线/界线
                            if any(not (box[2] + 0.5 < b_[0] or box[0] - 0.5 > b_[2] or box[3] + 0.5 < b_[1] or box[1] - 0.5 > b_[3]) for b_ in dboxes): continue   # 字不压尺寸数字
                            if any(_seg_box(c, e_, (min(ex, xe) - 0.3, ey - 0.8, max(ex, xe) + 0.3, ey + 0.8), 0) for c, e_ in dsegs): continue   # 水平段不压、不贴尺寸线/界线
                            if strict == 2 and any(_seg_seg(sl_[0], sl_[1], c, e_) for c, e_ in dsegs): continue   # 斜线段也不穿
                            L_ = math.dist(at, (ex, ey)) or 1; a1 = (at[0] + (ex - at[0]) * 1.2 / L_, at[1] + (ey - at[1]) * 1.2 / L_)
                            if any(_seg_seg(a1, (ex, ey), c, e_) for c, e_ in gsegs): continue                    # 斜线段不穿轮廓线/开口边
                            if any(_seg_seg((ex, ey), (xe, ey), c, e_) for c, e_ in gsegs): continue              # 水平段也不穿
                        self.line(at, (ex, ey), layer); self.line((ex, ey), (xe, ey), layer)
                        if dot: self.m.add_circle(at, 0.5, dxfattribs={'layer': layer})
                        elif arrow: self.arrow(at, (ex, ey), layer=layer)
                        self.text(s, (xs + xe) / 2, ey + 0.6, h=h, align='BOTTOM_CENTER', layer='DIM', occ=False)
                        self.lead_commit(pts, box); return (ex, ey)
        self.text(s, at[0] + 3, at[1] + 3, h=h, align='BOTTOM_LEFT', layer='DIM'); return None
    @category('BALLOON')
    def balloon(self, at, n, pref=(45,)):
        """件号：引线 + 圆圈数字；引线可折，不压字、不和别的引线交叉(工程师 12-08)"""
        r = 4.0
        for R in (14, 20, 27, 35, 45, 58, 72):
            def hv(a): return abs(math.sin(math.radians(a))) < 0.26 or abs(math.cos(math.radians(a))) < 0.26
            pf = [a for p_ in pref for a in ((p_,) if not hv(p_) else (p_ + 25, p_ - 25))]
            for a in [a for a in pf + [45, 135, -45, -135, 60, 120, -60, -120, 25, 155, -25, -155, 70, 110, -70, -110] if not hv(a)]:   # 引线不能水平/竖直(工程师 12-09)
                ex = at[0] + R * math.cos(math.radians(a)); ey = at[1] + R * math.sin(math.radians(a)); d = 1 if math.cos(math.radians(a)) >= 0 else -1
                for ext in (0, 9, 18):                                  # ext>0：折一下再水平拉到圆圈
                    cx, cy = (ex + d * (ext + r), ey) if ext else (ex, ey)
                    if not (30 < cx < self.PW - 10 and 12 < cy < self.PH - 10) or (cx + r > self.TB[0] and cy - r < self.TB[3]): continue
                    box = (cx - r, cy - r, cx + r, cy + r)
                    if ext: pts = [at, (ex, ey), (cx - d * r, cy)]
                    else: k = r / max(math.hypot(cx - at[0], cy - at[1]), 1e-6); pts = [at, (cx - (cx - at[0]) * k, cy - (cy - at[1]) * k)]
                    if not self.lead_ok(pts, box): continue
                    for p, q in zip(pts, pts[1:]): self.line(p, q, 'LEAD')
                    self.m.add_circle(at, 0.6, dxfattribs={'layer': 'LEAD'})
                    self.circle((cx, cy), r, 'DIM'); self.text(str(n), cx, cy, h=3.5, occ=False); self.lead_commit(pts, box); return (cx, cy)
        return None
    def node(self, c, r, nm, away=None):
        """节点(局部放大)标记(RJ 12-12)：红色细实线圆圈住节点，引线从圆上拉出，末端小圆圈里写字母；放大图图名用同一字母、同色"""
        self.circle(c, r, 'NODE'); rl = 3.2
        angs = [45, 135, -45, -135, 60, 120, -60, -120, 30, 150, -30, -150, 80, 100, -80, -100]
        if away: a0 = math.degrees(math.atan2(away[1], away[0])); angs.sort(key=lambda a: min(abs(a - a0) % 360, 360 - abs(a - a0) % 360))
        for R in (7, 11, 16, 22, 30):
            for a in angs:
                ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
                p0 = (c[0] + r * ca, c[1] + r * sa); lc = (c[0] + (r + R + rl) * ca, c[1] + (r + R + rl) * sa)
                bx = (lc[0] - rl - 0.5, lc[1] - rl - 0.5, lc[0] + rl + 0.5, lc[1] + rl + 0.5)
                if not (28 < bx[0] and bx[2] < self.PW - 7 and 8 < bx[1] and bx[3] < self.PH - 8) or (bx[2] > self.TB[0] and bx[1] < self.TB[3] + 2): continue
                p1 = (c[0] + (r + R) * ca, c[1] + (r + R) * sa)
                if self.occ.hit(*bx, pad=0.6) or not self.lead_ok([p0, p1], bx): continue
                self.line(p0, p1, 'NODE'); self.circle(lc, rl, 'NODE'); self.text(nm, lc[0], lc[1], h=3.5, layer='NODE', occ=False)
                self.lead_commit([p0, p1], bx); self.occ.add(*bx); self.tocc.append(bx); return lc
        lc = (c[0] + r * 0.75 + 4, c[1] + r * 0.75 + 4); self.circle(lc, rl, 'NODE'); self.text(nm, lc[0], lc[1], h=3.5, layer='NODE', occ=False); return lc
    def view(self, start, scale, center):
        """登记本次视图刚生成的整组图元。索引圈留在来源视图中。"""
        key = float(scale), float(center[0]), float(center[1])
        for e in list(self.m)[start:]:
            if e in self.views:
                raise ValueError('视图图元重复登记')
            self.views[e] = key
        return key

    def detail_ring(self, c, r, scale=None):
        # 避让完成后再画边界，给标题、尺寸数字留出间隙。
        self.detail_rings=getattr(self,'detail_rings',[])+[(c,r,scale)]
        self.keepout=getattr(self,'keepout',[])+[(c[0]-r,c[1]-r,c[0]+r,c[1]+r)]
    def node_title(self, nm, rest, x, y, h=3.5):
        """放大图图名：字母(红，圆圈) + 比例"""
        w = tw(rest, h) + 7.5; x0 = x - w / 2
        self.circle((x0 + 3.2, y), 3.2, 'NODE'); self.text(nm, x0 + 3.2, y, h=3.5, layer='NODE', occ=False)
        self.text(rest, x0 + 7.5, y, h=h, align='MIDDLE_LEFT')
    def wave(self, x, y0, y1, amp=1.2):
        """断裂线(波浪线)"""
        n = 24; pts = [(x + amp * math.sin(i / n * 2 * math.pi * 1.5), y0 + (y1 - y0) * i / n) for i in range(n + 1)]
        self.pl(pts, layer='THIN')
    def frame(self, info):
        self.model_factor = float(info.get('S') or 1)
        self.paper_checks = info.get('_paper_checks')
        R = lambda *a, layer='FRAME': self.pl([(a[0], a[1]), (a[2], a[1]), (a[2], a[3]), (a[0], a[3])], True, layer)
        T = lambda s, x, y, h=2.5, **k: self.text(s, x, y, h=h, occ=False, **k)
        L = lambda a, b, layer='THIN': self.line(a, b, layer)
        PW, PH = self.PW, self.PH; nzx = 8 if PW < 500 else 12; nzy = 6 if PH < 400 else 8; ZL = 'ABCDEFGHJK'[:nzy]
        R(0, 0, PW, PH, layer='THIN'); R(25, 5, PW - 5, PH - 5)
        for i in range(nzx + 1):
            x = 25 + i * ((PW - 30) / nzx); L((x, PH - 5), (x, PH)); L((x, 0), (x, 5))
            if i < nzx: T(str(i + 1), x + (PW - 30) / nzx / 2, PH - 2.5); T(str(i + 1), x + (PW - 30) / nzx / 2, 2.5)
        for i in range(nzy + 1):
            y = 5 + i * ((PH - 10) / nzy); L((20, y), (25, y)); L((PW - 5, y), (PW, y))
            if i < nzy: T(ZL[nzy - 1 - i], 22.5, y + (PH - 10) / nzy / 2); T(ZL[nzy - 1 - i], PW - 2.5, y + (PH - 10) / nzy / 2)
        x0, y0, x1, y1 = self.TB; R(x0, y0, x1, y1)
        for y in (54, 47, 40, 33, 26, 19, 12): L((x0, y), (x0 + 90, y))
        for x in (x0 + 10, x0 + 20, x0 + 36, x0 + 52, x0 + 68): L((x, 33), (x, y1))
        xs = [x0, x0 + 10, x0 + 20, x0 + 36, x0 + 52, x0 + 68, x0 + 90]
        for i, s in enumerate(['标记', '处数', '分区', '更改文件号', '签名', '年月日']): T(s, (xs[i] + xs[i + 1]) / 2, 36.5, 2.2)
        for x in (x0 + 14, x0 + 45, x0 + 59): L((x, y0), (x, 33))
        for i, (a, b) in enumerate([('设计', '标准化'), ('校核', '工艺'), ('主管设计', '审核'), ('', '批准')]):
            yy = 29.5 - i * 7; T(a, x0 + 7, yy, 2.2); T(b, x0 + 52, yy, 2.2)
        T('AI生产系统', x0 + 29.5, 29.5, 2.2)
        xm = x0 + 90; L((xm, y0), (xm, y1), 'FRAME'); L((xm + 50, y0), (xm + 50, y1), 'FRAME')
        for y in (40, 33, 26, 14): L((xm, y), (xm + 50, y))
        T(info.get('mat') or '', xm + 25, 50, 4.5)
        for x in (xm + 22, xm + 36): L((x, 26), (x, 40))
        T('阶段标记', xm + 11, 36.5, 2.2); T('重量', xm + 29, 36.5, 2.2); T('比例', xm + 43, 36.5, 2.2)
        T(fmt(info.get('kg') or 0), xm + 29, 29.5); T(sc_txt(info.get('S') or 1)[2:], xm + 43, 29.5)
        T('%s件/套' % fmt(info.get('qty') or 1), xm + 25, 20, 3.5)
        T('共%d张  第%d张' % (info.get('sheets') or 1, info.get('sheet_no') or 1), xm + 15, 9.5, 2.2); L((xm + 30, y0), (xm + 30, 14)); T('版本', xm + 36, 9.5, 2.2)
        xr = xm + 50
        for y in (47, 33, 14): L((xr, y), (x1, y))
        T(STD['company'], xr + 25, 54, 2.8); nm = info.get('name') or ''
        T(nm, xr + 25, 40, 3.5 if tw(nm, 3.5) < 48 else 2.8)
        T(info.get('dno') or '', xr + 25, 23.5, 3); T('替代', xr + 5, 9.5, 2.2)
        import re as _re
        notes = [_re.sub(r'[（(]原图[^)）]*[)）]', '', n) for n in (info.get('notes') or []) if n]     # 生产图不出现“见原图”(工程师 12-08)
        if notes:
            lines = []
            for i, n in enumerate(notes):
                s = '%d. %s' % (i + 1, n)
                while tw(s, 2.5) > 170:
                    k = len(s)
                    while tw(s[:k], 2.5) > 170: k -= 1
                    lines.append(s[:k]); s = '    ' + s[k:]
                lines.append(s)
            y = 12 + 4.2 * len(lines)
            T('技术要求', 30, y + 5, 3.5, align='MIDDLE_LEFT')
            for i, s in enumerate(lines): T(s, 30, y - i * 4.2, 2.5, align='MIDDLE_LEFT')
    def save(self, base, *, redraw=None, cad_only=False):
        if not getattr(self,'layout_fixed',False):
            import section_detail as SD
            for items,S,R,t,zoom in getattr(self,'section_jobs',()):
                SD.snap_radius(self,items,S,R)
                if zoom:
                    labels=getattr(self,'radius_groups',{}).get(id(items))
                    detail=SD.place(self,items,S,R,t,getattr(self,'keepout',()),labels[0] if labels else 0)
                    if labels and detail and detail.get('radius_label'):
                        for ent in labels[1]:
                            if ent.is_alive:self.m.delete_entity(ent)
            if hasattr(self,'blank_job'):
                SD.blank_iso(self,*self.blank_job,getattr(self,'keepout',()))
            if hasattr(self,'profile_job'):
                SD.profile_iso(self,self.profile_job)
        try:                                                            # 出图最后一步：被压/被线穿的尺寸数字沿尺寸线自动挪到空位(自检驱动，所有图通用)
            from relax import relax; relax(self.m, views=self.views)
        except Exception as e: print('数字避让失败', repr(e)[:100])
        from finish_drawing import ink, enlarge, ring, collect, model_views
        if getattr(self,'detail_rings',None):
            boxes=collect(self.m)['texts']
            for center,radius,scale in self.detail_rings:
                start = len(self.m)
                ring(self,center,radius,boxes)
                if scale is not None: self.view(start,scale,center)

        if not getattr(self,'layout_fixed',False): enlarge(self,getattr(self,'keepout',()))
        ink(self)
        # Project-specific shop drawing grades. Preserve source specifications and other grades.
        if site_rules.rule(os.path.basename(base), 'shop_grade'):
            for entity in self.m.query('TEXT MTEXT'):
                label = entity.dxf.text if entity.dxftype() == 'TEXT' else entity.text
                shop = re.sub(r'(?<![A-Za-z0-9_])S235JR(?![A-Za-z0-9_])', 'Q235B', label)
                if label != shop:
                    if entity.dxftype() == 'TEXT': entity.dxf.text = shop
                    else: entity.text = shop
        # 只将成功转换、回读过的制图文件置入输出目录。排版中间稿不能外流。
        import tempfile, fullscale
        target = base + '_图.dxf'
        with tempfile.TemporaryDirectory(dir=os.path.dirname(target) or '.') as td:
            draft = os.path.join(td, os.path.basename(target))
            self.doc.saveas(draft)
            if not cad_only and self.paper_checks is not None:
                # 避让打分必须针对原纸面，不能让模型空间重排改变 PDF 选版。
                import drawcheck
                self.paper_checks[target] = drawcheck.check_sheet(draft)[0]
            if redraw:
                # 断开处没有统一逆变换。按原始轮廓、整段边长重画 CAD。
                redraw()
            else:
                fullscale.convert(draft, S=getattr(self, 'model_factor', None), views=model_views(self))
                os.replace(draft, target)
        if cad_only:
            return
        # 拆分总图的微小孔只在打印时加大符号，CAD 已按真实半径另存。
        for hole in getattr(self, 'paper_holes', ()):
            hole.dxf.radius = max(hole.dxf.radius, 0.3)
        import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
        from ezdxf.addons.drawing import RenderContext, Frontend
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, LineweightPolicy
        fig = plt.figure(figsize=(self.PW / 25.4, self.PH / 25.4)); ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
        st_ = self.doc.styles.get('CN'); st_.dxf.font = 'SXThin.ttf'; st_.dxf.bigfont = ''
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, lineweight_policy=LineweightPolicy.ABSOLUTE, lineweight_scaling=72 / 25.4, min_lineweight=0.3)   # 线宽 mm→pt(之前全画成 0.25，粗实线没体现，RJ 12-09)
        Frontend(RenderContext(self.doc), MatplotlibBackend(ax), config=cfg).draw_layout(self.m, finalize=False)
        ax.set_xlim(0, self.PW); ax.set_ylim(0, self.PH); ax.set_aspect('equal')
        fig.savefig(base + '.pdf'); plt.close(fig)
        import drawing_pair
        drawing_pair.generated(target)

def pack_cols(ann, AH):
    """附图(折弯图/放大图/孔位表)竖着排在主视图右边，一列放不下就排第二列(12-12：节点多时不缩主视图比例) → [(dx, dy_top)], 总宽, 最高列高"""
    pos = []; cols = [[0.0, 0.0, 0.0]]                                   # 每列：起点 x、已用高、列宽
    for _, aw, ah in ann:
        c = cols[-1]
        if c[1] > 0 and c[1] + ah > AH: cols.append([c[0] + c[2], 0.0, 0.0]); c = cols[-1]
        pos.append((c[0], c[1])); c[1] += ah; c[2] = max(c[2], aw)
    return pos, sum(c[2] for c in cols), max(c[1] for c in cols)

def notes_h(notes):
    n = sum(1 + int(tw('%d. %s' % (i + 1, s), 2.5) // 170) for i, s in enumerate(notes))
    return 12 + 4.2 * n + 9

# ======================= 视图(模型→图纸，支持断开) =======================
class View:
    def __init__(self, S, breaks=(), gap=5.0):
        self.S = S; self.br = sorted(breaks); self.gap = gap; self.ox = self.oy = 0.0
    def u(self, x):
        """模型 x → 断开后的图纸 x(未加原点)"""
        cut = 0.0; n = 0
        for a, b in self.br:
            if x >= b: cut += b - a; n += 1
            elif x > a: return (a - cut) / self.S + n * self.gap + (x - a) / (b - a) * self.gap
        return (x - cut) / self.S + n * self.gap
    def M(self, x, y): return (self.ox + self.u(x), self.oy + y / self.S)
    def width(self, W): return self.u(W)

class DimSet:
    """一个视图四周的尺寸：先收集(模型坐标)，选好比例后分层摆放：短的靠里、长的靠外，同层不重叠"""
    def __init__(self): self.items = []; self.keys = set()
    def add(self, side, a, b, fa, fb, text=None, prio=0):
        """side b/t: 水平尺寸 x 从 a 到 b，fa/fb 是两端特征点的 y；l/r: 竖直尺寸 y 从 a 到 b，fa/fb 是特征点 x"""
        if a > b: a, b, fa, fb = b, a, fb, fa
        k = (side, round(a, 1), round(b, 1))
        opp = {'t': 'b', 'b': 't', 'l': 'r', 'r': 'l'}[side]
        if b - a < 0.3 or k in self.keys: return
        if (opp, round(a, 1), round(b, 1)) in self.keys:               # 对面已有同一段：同一尺寸不重复标(下/左优先)
            if side in 'bl':
                self.items = [i for i in self.items if not (i['side'] == opp and abs(i['a'] - a) < 0.06 and abs(i['b'] - b) < 0.06)]; self.keys.discard((opp, round(a, 1), round(b, 1)))
            else: return
        self.keys.add(k); self.items.append(dict(side=side, a=a, b=b, fa=fa, fb=fb, text=text or fmt(b - a), prio=prio))
    def chain(self, side, vals, feats, W, prio=0):
        """链式：vals 排好序(含两端)，feats[v] = 该位置特征点的另一坐标"""
        for a, b in zip(vals, vals[1:]): self.add(side, a, b, feats.get(a), feats.get(b), prio=prio)
    def layout(self, V, W, H):
        """→ 每个尺寸的层号；返回各边占用深度(mm)"""
        depth = dict(b=0.0, t=0.0, l=0.0, r=0.0); lv = collections.defaultdict(list)
        anc = collections.defaultdict(set)                                # 去重复尺寸(12-12)：两端都已从定位边直接标出的链段是多余尺寸
        for it in self.items:
            if it['a'] < 0.05: anc[it['side'] in 'bt'].add(round(it['b'], 1))
        self.items = [it for it in self.items if not (it['prio'] == 0 and it['a'] > 0.05 and round(it['a'], 1) in anc[it['side'] in 'bt'] and round(it['b'], 1) in anc[it['side'] in 'bt'])]
        for it in sorted(self.items, key=lambda i: (i['prio'], i['b'] - i['a'])):
            s = it['side']; pa = V.u(it['a']) if s in 'bt' else it['a'] / V.S; pb = V.u(it['b']) if s in 'bt' else it['b'] / V.S
            w = tw(it['text']) + 1.6; L = pb - pa
            if L >= w + 4.6: lo, hi = pa, pb; it['loc'] = None
            else:                                                       # 放不下：数字挪到外侧(右/上)
                lo, hi = pa - 0.5, pb + 2.4 + w; it['loc'] = 'out'
            n = 0
            while any(not (hi < x0 + 0.6 or lo > x1 - 0.6) for x0, x1 in lv[(s, n)]): n += 1
            lv[(s, n)].append((lo, hi)); it['lv'] = n; depth[s] = max(depth[s], LV1 + n * LVN + TH + 1)
            it['pa'], it['pb'], it['w'] = pa, pb, w
        self.place_texts(V, W, H)
        return depth
    def place_texts(self, V=None, W=None, H=None):
        """工程师 12-08：尺寸数字不能落到别的尺寸栏、不能被别的尺寸界线穿过。
        每个尺寸数字在本层找位置：居中 → 本尺寸内左右挪 → 外右 → 外左；避开外层尺寸的界线和同层别的数字"""
        Wp = V.u(W) if V is not None else None; Hp = H / V.S if V is not None else None
        def yx(it): return (-1 if it['side'] in 'bl' else 1) * (LV1 + it['lv'] * LVN) + (0 if it['side'] in 'bl' else (Hp if it['side'] == 't' else Wp))
        segs = collections.defaultdict(list); gbox = []                 # 各边尺寸线/尺寸界线(相对视图原点)；已放的数字框：四边互相避让(角上横竖尺寸数字不打架，工程师 12-09)
        if V is not None:
            for it in self.items:
                s_ = it['side']; o = yx(it)
                if s_ in 'bt':
                    segs[s_].append(((it['pa'], o), (it['pb'], o)))
                    for a_, f_ in ((it['pa'], it['fa']), (it['pb'], it['fb'])):
                        fy = (f_ if f_ is not None else (0 if s_ == 'b' else H)) / V.S; segs[s_].append(((a_, fy), (a_, o + (1.5 if s_ == 't' else -1.5))))
                else:
                    segs[s_].append(((o, it['pa']), (o, it['pb'])))
                    for a_, f_ in ((it['pa'], it['fa']), (it['pb'], it['fb'])):
                        fx = V.u(f_ if f_ is not None else (0 if s_ == 'l' else W)); segs[s_].append(((fx, a_), (o + (1.5 if s_ == 'r' else -1.5), a_)))
        def tbox(it, c, w):
            o = yx(it)
            if it['side'] in 'bt': return (c - w / 2, o + 0.3, c + w / 2, o + 0.7 + TH + 0.3)
            return (o - 0.7 - TH - 0.3, c - w / 2, o - 0.3, c + w / 2)
        for s in 'btlr':
            its = [i for i in self.items if i['side'] == s]
            oseg = [q for k_, v_ in segs.items() if k_ != s for q in v_]
            taken = collections.defaultdict(list)                       # 层 → 已放数字区间
            for it in sorted(its, key=lambda i: (i['lv'], i['b'] - i['a'])):
                pa, pb, w = it['pa'], it['pb'], it['w']
                ext = [x for o in its if o['lv'] > it['lv'] for x in (o['pa'], o['pb'])]       # 穿过本层的外层界线
                lines = [(o['pa'], o['pb']) for o in its if o['lv'] == it['lv'] and o is not it]  # 同层尺寸线
                def ok(c):
                    lo, hi = c - w / 2, c + w / 2
                    if any(lo - 0.8 < x < hi + 0.8 for x in ext): return False
                    if any(not (hi < a + 0.6 or lo > b - 0.6) for a, b in taken[it['lv']]): return False
                    if (c < pa or c > pb) and any(not (hi < a - 0.4 or lo > b + 0.4) for a, b in lines): return False
                    if V is not None:
                        if s in 'bt':                                     # 角上让给左右两边的竖向尺寸：上下尺寸的数字不外挪进有竖向尺寸的角
                            near = (lambda o: o['pb'] > Hp - 2) if s == 't' else (lambda o: o['pa'] < 2)
                            if lo < -0.5 and any(o['side'] == 'l' and near(o) for o in self.items): return False
                            if hi > Wp + 0.5 and any(o['side'] == 'r' and near(o) for o in self.items): return False
                        bb = tbox(it, c, w)
                        if any(not (bb[2] < q[0] or bb[0] > q[2] or bb[3] < q[1] or bb[1] > q[3]) for q in gbox): return False
                        if any(_seg_box(a_, b_, bb, 0.3) for a_, b_ in oseg): return False
                        if c < pa or c > pb:                              # 延长出去的那段尺寸线也不能穿别的数字
                            o = yx(it); e_ = (c + w / 2) if c > pb else (c - w / 2); a_ = pb if c > pb else pa
                            sg_ = ((a_, o), (e_, o)) if s in 'bt' else ((o, a_), (o, e_))
                            if any(_seg_box(sg_[0], sg_[1], q, 0.2) for q in gbox): return False
                    return True
                cands = []
                if pb - pa >= w + 4.6:
                    m = (pa + pb) / 2; cands.append(m)
                    for k in range(1, 12):
                        for sg in (1, -1):
                            c = m + sg * k * (pb - pa) / 24
                            if pa + w / 2 + 2.3 <= c <= pb - w / 2 - 2.3: cands.append(c)
                for k in range(0, 6):
                    cands += [pb + 2.4 + w / 2 + k * 3, pa - 2.4 - w / 2 - k * 3]
                c = next((c for c in cands if ok(c)), cands[0])
                taken[it['lv']].append((c - w / 2, c + w / 2)); it['tc'] = c
                if V is not None:
                    gbox.append(tbox(it, c, w))
                    if c < pa or c > pb:                                  # 数字在外：尺寸线延长到数字底下，也要让别的边避开
                        o = yx(it); e_ = (c + w / 2) if c > pb else (c - w / 2); a_ = pb if c > pb else pa
                        segs[s].append(((a_, o), (e_, o)) if s in 'bt' else ((o, a_), (o, e_)))
                it['loc'] = None if abs(c - (pa + pb) / 2) < 0.01 else 'tc'
    def render(self, sh, V, W, H, inset=None):
        inset = inset or {}
        for it in self.items:
            s = it['side']; off = LV1 + it['lv'] * LVN + inset.get(s, 0)
            if s in 'bt':
                ya = it['fa'] if it['fa'] is not None else (0 if s == 'b' else H); yb = it['fb'] if it['fb'] is not None else (0 if s == 'b' else H)
                p1 = V.M(it['a'], ya); p2 = V.M(it['b'], yb); by = V.M(0, 0)[1] - off if s == 'b' else V.M(0, H)[1] + off
                loc = (V.ox + it['tc'], by + 0.7 + TH / 2) if it['loc'] else None
                sh.dim(p1, p2, (p1[0], by), 0, it['text'], loc)
                tcx = loc[0] if loc else (p1[0] + p2[0]) / 2; sh.tocc.append((tcx - tw(it['text']) / 2, by + 0.3, tcx + tw(it['text']) / 2, by + 0.7 + TH + 0.3))
                xs_ = [p1[0], p2[0]] + ([loc[0] - tw(it['text']) / 2, loc[0] + tw(it['text']) / 2] if loc else [])
                sh.occ.add(min(xs_), by - 0.5, max(xs_), by + TH + 1.2)
            else:
                xa = it['fa'] if it['fa'] is not None else (0 if s == 'l' else W); xb = it['fb'] if it['fb'] is not None else (0 if s == 'l' else W)
                p1 = V.M(xa, it['a']); p2 = V.M(xb, it['b']); bx = V.M(0, 0)[0] - off if s == 'l' else V.M(W, 0)[0] + off
                loc = (bx - 0.7 - TH / 2, V.oy + it['tc']) if it['loc'] else None
                sh.dim(p1, p2, (bx, p1[1]), 90, it['text'], loc)
                tcy = loc[1] if loc else (p1[1] + p2[1]) / 2; sh.tocc.append((bx - 0.7 - TH - 0.3, tcy - tw(it['text']) / 2, bx - 0.3, tcy + tw(it['text']) / 2))
                ys_ = [p1[1], p2[1]] + ([loc[1] - tw(it['text']) / 2, loc[1] + tw(it['text']) / 2] if loc else [])
                sh.occ.add(bx - TH - 1.2, min(ys_), bx + 0.5, max(ys_))

# ======================= 几何识别 =======================
def hole_groups(circles):
    ds = sorted(2 * r for _, _, r in circles); cl = []
    for d in ds:
        if cl and d - cl[-1][-1] <= 0.15: cl[-1].append(d)
        else: cl.append([d])
    def key(d):
        for c in cl:
            if c[0] - 1e-9 <= d <= c[-1] + 1e-9:
                m = collections.Counter(round(x, 2) for x in c).most_common(1)[0][0]
                v = round(sorted(c)[len(c) // 2] * 20) / 20 if len(c) > 2 else round(m * 20) / 20
                return float(round(v)) if abs(v - round(v)) < 0.051 and abs(m - round(m)) < 0.04 else v
    g = collections.defaultdict(list)
    for x, y, r in circles: g[key(2 * r)].append((x, y))
    return sorted(g.items(), key=lambda kv: -len(kv[1]))

def pcd_of(pts):
    """孔在同一分布圆上(≥3 个、等半径、角度均布或不均布) → (cx, cy, R)"""
    if len(pts) < 3: return None
    cx = sum(p[0] for p in pts) / len(pts); cy = sum(p[1] for p in pts) / len(pts)
    rs = [math.hypot(p[0] - cx, p[1] - cy) for p in pts]; R = sum(rs) / len(rs)
    if R < 5 or max(abs(r - R) for r in rs) > max(0.3, 0.004 * R): return None
    an_ = sorted(math.degrees(math.atan2(p[1] - cy, p[0] - cx)) % 360 for p in pts); gp_ = [b_ - a_ for a_, b_ in zip(an_, an_[1:])] + [360 - an_[-1] + an_[0]]
    if max(gp_) > 1.6 * 360 / len(pts) or min(gp_) < 0.35 * 360 / len(pts): return None                     # 分布圆上的孔大致均布；挤在一边的(梯形 4 孔也共圆)不是 PCD(12-12：机壳误出 PCD Ø1826)
    if len(pts) == 3:                                                  # 3 个点总在一个圆上：只有均布(120°)才算 PCD(12-12：机壳 3 个散孔被误判成 PCD Ø1826)
        an = sorted(math.degrees(math.atan2(p[1] - cy, p[0] - cx)) % 360 for p in pts); gaps = [an[1] - an[0], an[2] - an[1], 360 - an[2] + an[0]]
        if max(abs(g - 120) for g in gaps) > 3: return None
    if len(pts) == 4:                                                  # 4 孔矩形阵列也在一个圆上：只有正方形才按 PCD
        xs = cluster([p[0] for p in pts], 0.5); ys = cluster([p[1] for p in pts], 0.5)
        if len(xs) == 2 and len(ys) == 2 and abs((xs[1] - xs[0]) - (ys[1] - ys[0])) > 0.5: return None
    return (snap(cx), snap(cy), snap(R))

def circ3(a, b, c):
    ax, ay = a; bx, by = b; cx, cy = c; d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9: return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)

def arcs_of(ring, maxseg=30.0):
    """多段线里的圆弧：连续 ≥4 个点落在同一个圆上(偏差 ≤0.25)、同向转、总转角 ≥25° → (点列, 中点, 半径)"""
    pts = ring; n = len(pts); out = []
    if n < 4: return out
    RR = (3, 4, 5, 6, 8, 10, 12, 15, 16, 20, 25, 30, 40, 50, 60, 80, 100)
    used = [False] * n; i = 0
    def turn(k):
        a, b, c = pts[k % n], pts[(k + 1) % n], pts[(k + 2) % n]
        return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
    while i < n:
        j = i + 2; best = None
        while j - i < n - 1:
            seq = [pts[k % n] for k in range(i, j + 1)]
            if math.dist(seq[-2], seq[-1]) > maxseg: break
            c = circ3(seq[0], seq[len(seq) // 2], seq[-1])
            if not c or c[2] > 600 or max(abs(math.dist(p, c[:2]) - c[2]) for p in seq) > 0.25: break
            sg = [turn(k) for k in range(i, j - 1)]
            if not (all(x > 0 for x in sg) or all(x < 0 for x in sg)): break
            def _ang(k):
                p0, p1, p2 = pts[k % n], pts[(k + 1) % n], pts[(k + 2) % n]
                a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0]); a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0]); return abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
            if any(_ang(k) > math.radians(50) for k in range(i, j - 1)): break      # 直角拐(矩形缺口四角共圆)不是圆弧(12-12：1.3 侧边 26×6 缺口被当成 R13.5)
            best = (j, c); j += 1
        ok3 = False
        if best and best[0] - i == 2:                                   # 3 点的小圆弧：两段都短，半径是常用值
            sq = [pts[k % n] for k in range(i, i + 3)]
            ok3 = max(math.dist(sq[0], sq[1]), math.dist(sq[1], sq[2])) < 8 and any(abs(q - best[1][2]) <= max(0.6, 0.06 * q) for q in RR)
        if best and (best[0] - i >= 3 or ok3):
            j, c = best; seq = [pts[k % n] for k in range(i, j + 1)]
            a0 = math.atan2(seq[0][1] - c[1], seq[0][0] - c[0]); a1 = math.atan2(seq[-1][1] - c[1], seq[-1][0] - c[0])
            sweep = abs((a1 - a0 + math.pi) % (2 * math.pi) - math.pi)
            if sweep >= math.radians(25) or c[2] < 40:
                R = c[2]; R = min(RR, key=lambda q: abs(q - R)) if any(abs(q - R) <= max(0.6, 0.06 * q) for q in RR) else (round(R * 2) / 2 if R < 20 else round(R))
                out.append((seq, seq[len(seq) // 2], R)); i = j; continue
        i += 1
    return out

def outline_feats(poly):
    """外形识别：圆角、倒角(C)、斜边、主要拐点"""
    ring = [(round(a, 2), round(b, 2)) for a, b in list(poly.exterior.simplify(0.3).coords)[:-1]]
    if Polygon(ring).exterior.is_ccw is False: ring = ring[::-1]
    arcs = arcs_of(ring)
    arcs = [a for a in arcs if not any(b is not a and len(set(a[0]) & set(b[0])) >= 2 and (len(b[0]), id(b)) > (len(a[0]), id(a)) for b in arcs)]   # 首尾绕回时同一段圆弧会找出两次：留点多的
    mg = True
    while mg:                                                           # 首尾相接、同 R、圆心相近的两段弧 = 一个圆角(被折弯切线等切开)
        mg = False
        for x_ in range(len(arcs)):
            for y_ in range(len(arcs)):
                a_, b_ = arcs[x_], arcs[y_]
                if x_ == y_ or a_[0][-1] != b_[0][0] or abs(a_[2] - b_[2]) > 0.15 * max(a_[2], b_[2]): continue
                ca, cb = circ3(a_[0][0], a_[0][len(a_[0]) // 2], a_[0][-1]), circ3(b_[0][0], b_[0][len(b_[0]) // 2], b_[0][-1])
                if ca and cb and math.dist(ca[:2], cb[:2]) < 0.2 * a_[2] + 1:
                    ps_ = a_[0] + b_[0][1:]; arcs[x_] = (ps_, ps_[len(ps_) // 2], a_[2]); del arcs[y_]; mg = True; break
            if mg: break
    good = [R for ps, _, R in arcs if len(ps) >= 4]                     # 3 点拟合的小圆弧半径不准：本件有点数多的相近圆弧就用它的 R(同一件圆角一般统一，工程师 12-09：4 个 R4)
    arcs = [(ps, m, (min(good, key=lambda g: abs(g - R)) if len(ps) <= 3 and good and abs(min(good, key=lambda g: abs(g - R)) - R) <= 0.3 * R else R)) for ps, m, R in arcs]
    arc_pts = set(p for ps, _, _ in arcs for p in ps)
    arc_edges = set((ps[k], ps[k + 1]) for ps, _, _ in arcs for k in range(len(ps) - 1))
    W = poly.bounds[2]; H = poly.bounds[3]
    n = len(ring); chamf = []; slopes = []; corner = set(ring); known = sorted(set(R for _, _, R in arcs)); est = []
    i = 0                                                               # 小圆角被简化成一条或几条短边：两条长直边之间的一串短边(同向转)也当圆角(工程师 12-09：带 R 的角按无倒角的尖角标两边，R 不能漏)
    while i < n:
        a = ring[i]
        if a in arc_pts or math.dist(a, ring[(i + 1) % n]) >= 8 or (a, ring[(i + 1) % n]) in arc_edges: i += 1; continue
        j = i; tot = 0.0
        while j - i < 4 and (ring[j % n], ring[(j + 1) % n]) not in arc_edges and math.dist(ring[j % n], ring[(j + 1) % n]) < 8:
            tot += math.dist(ring[j % n], ring[(j + 1) % n]); j += 1
        b = ring[j % n]; pa, pn = ring[i - 1], ring[(j + 1) % n]; k = j - i; L = math.dist(a, b)
        if b in arc_pts or tot >= 16 or L < 0.8 or math.dist(pa, a) < max(8, 3 * L) or math.dist(b, pn) < max(8, 3 * L): i += 1; continue
        u = (a[0] - pa[0], a[1] - pa[1]); v = (pn[0] - b[0], pn[1] - b[1]); nu, nv = math.hypot(*u), math.hypot(*v)
        th = math.acos(max(-1, min(1, (u[0] * v[0] + u[1] * v[1]) / (nu * nv))))
        tr = [ring[m % n] for m in range(i - 1, j + 2)]
        sg = [(tr[m + 1][0] - tr[m][0]) * (tr[m + 2][1] - tr[m + 1][1]) - (tr[m + 1][1] - tr[m][1]) * (tr[m + 2][0] - tr[m + 1][0]) for m in range(len(tr) - 2)]
        same = all(x > 0 for x in sg) or all(x < 0 for x in sg)
        okang = math.radians(15) <= th <= math.radians(165) and (k > 1 or (L < 4 or th <= math.radians(50)))   # 单条短边：<4 或缓转(≤50°)，否则是倒角 C
        if not same or not okang or (k == 1 and min(abs(b[0] - a[0]), abs(b[1] - a[1])) < 0.3 and abs(th - math.pi / 2) < 0.1 and L > 2): i += 1; continue   # 直角小台阶，不是圆角
        Rr = max(1, round(L / (2 * math.sin(th / 2)), 1))
        ps = [ring[m % n] for m in range(i, j + 1)]
        est.append(len(arcs)); arcs.append((ps, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), Rr)); arc_pts |= set(ps); arc_edges |= set((ps[m], ps[m + 1]) for m in range(len(ps) - 1))
        i = j
    if known:                                                           # 本件有圆角：两条长直边之间 2°~15° 的缓折点也是同 R 圆角(客户原图管板/端板 3° 折点标 R8；几何上看不出来，工程师 12-09 漏标)
        Rk_ = max(set(R for _, _, R in arcs), key=lambda r_: sum(1 for _, _, R in arcs if R == r_))
        for i in range(n):
            v = ring[i]; pa, pn = ring[i - 1], ring[(i + 1) % n]
            if v in arc_pts or math.dist(pa, v) < 20 or math.dist(v, pn) < 20: continue
            u = (v[0] - pa[0], v[1] - pa[1]); w = (pn[0] - v[0], pn[1] - v[1])
            th = math.degrees(math.acos(max(-1, min(1, (u[0] * w[0] + u[1] * w[1]) / (math.hypot(*u) * math.hypot(*w))))))
            if 2 <= th <= 15: arcs.append(([v], v, Rk_)); arc_pts.add(v)
    for k in est:                                                       # 估出来的小 R 不直接用：取本件已识别的圆角半径(同一件通常统一)，没有就取标准值
        ps, mid, Re = arcs[k]
        Rk = min(known, key=lambda r: abs(r - Re)) if known and min(known) <= 2.2 * Re else min((3, 5, 6, 8, 10, 12, 15, 20), key=lambda r: abs(r - Re))
        arcs[k] = (ps, mid, Rk)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        if (a, b) in arc_edges: continue
        dx, dy = b[0] - a[0], b[1] - a[1]; L = math.hypot(dx, dy)
        if L < 0.5 or min(abs(dx), abs(dy)) < 0.6: continue          # 水平/竖直边(或提取抖动)
        pa, pn = ring[i - 1], ring[(i + 2) % n]
        def axis(u, v): return min(abs(v[0] - u[0]), abs(v[1] - u[1])) < 0.6
        lx, ly = abs(dx), abs(dy)
        if L <= 30 and axis(pa, a) and axis(b, pn) and abs(lx - ly) < 0.6:
            chamf.append((a, b, snap((lx + ly) / 2)))
        elif L <= 30 and axis(pa, a) and axis(b, pn):
            chamf.append((a, b, (snap(lx), snap(ly))))
        else: slopes.append((a, b))
    # 圆角两侧直边延长线的交点 = 虚拟尖角(尺寸标到这里，和原图一样)
    virt = []
    for ps, _, _ in arcs:
        i0 = ring.index(ps[0]); i1 = ring.index(ps[-1])
        p0, p1 = ring[i0 - 1], ring[i0]; q0, q1 = ring[i1], ring[(i1 + 1) % n]
        d1 = (p1[0] - p0[0], p1[1] - p0[1]); d2 = (q1[0] - q0[0], q1[1] - q0[1]); den = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(den) < 1e-9: continue
        tt = ((q0[0] - p0[0]) * d2[1] - (q0[1] - p0[1]) * d2[0]) / den
        v = (round(p0[0] + tt * d1[0], 2), round(p0[1] + tt * d1[1], 2))
        if -0.5 <= v[0] <= W + 0.5 and -0.5 <= v[1] <= H + 0.5: virt.append((snap(v[0]), snap(v[1])))
    return ring, arcs, arc_pts, chamf, slopes, virt

# ======================= 钢板 =======================
def prep_plate(dxf_in, info):
    from asm3d import read_flat
    F = read_flat(dxf_in); exact = bool(info.get('exact'))
    if exact: poly = F['poly']                                          # 精确轮廓不往半毫米上凑
    else: poly = Polygon([(snap(x), snap(y)) for x, y in F['poly'].exterior.coords], [[(snap(x), snap(y)) for x, y in i.coords] for i in F['poly'].interiors]).buffer(0)
    if poly.geom_type == 'MultiPolygon': poly = max(poly.geoms, key=lambda g: g.area)
    def _sd(r_):                                                        # 孔径归整(矢量/DXF 有 ±0.03 误差：10.51→10.5)，不然同一孔径分成两组
        d_ = 2 * r_
        for q_ in (0.5, 0.1):
            if abs(d_ - round(d_ / q_) * q_) <= 0.031: return round(round(d_ / q_) * q_, 2) / 2
        return r_
    # 同径密集孔按轴统一精度。不能让个别孔吸附到半毫米，破坏整排节距。
    holes = [(x,y,_sd(r)) for x,y,r in F['circles']]
    grouped = collections.defaultdict(list)
    for x,y,r in holes:
        grouped[r].append((x,y))
    def axis_snap(vals):
        if exact: return lambda v: round(v, 3)
        if len(vals) < STD['tube_holes_min'] or all(2*snap(v)==round(2*snap(v)) for v in vals):
            return snap
        return lambda v: round(v,1)
    axes = {r: tuple(axis_snap(v) for v in zip(*pts)) for r,pts in grouped.items()}
    circles = [(axes[r][0](x),axes[r][1](y),r) for x,y,r in holes]
    degs = ((info.get('fold') or {}).get('deg')) or []
    bs = sorted(F['bends'], key=lambda b: b[1]); bends = [(k, snap(p), degs[i] if i < len(degs) else None) for i, (k, p) in enumerate(bs)]
    x0, y0, x1, y1 = poly.bounds; W, H = x1 - x0, y1 - y0
    rot = False
    if H > W * 1.25 and not info.get('norot'):                          # 长的方向横放(和原图一样，图面利用好)
        rot = True
        poly = srotate(poly, -90, origin=(0, 0)); a0, b0, _, _ = poly.bounds; poly = translate(poly, -a0, -b0)
        circles = [(y - y0, W - (x - x0), r) for x, y, r in circles]      # (x,y)→(y, W-x)
        bends = [('h' if k == 'v' else 'v', (W - (p - x0)) if k == 'v' else p - y0, d) for k, p, d in bends]
        W, H = H, W
    else:
        poly = translate(poly, -x0, -y0); circles = [(x - x0, y - y0, r) for x, y, r in circles]
    poly = poly.simplify(0.004) if exact else drop_bend_slivers(poly.simplify(0.05), bends)
    return poly, circles, sorted(bends, key=lambda b: b[1]), W, H, rot

def drop_bend_slivers(poly, bends):
    """展开外形在折弯线和直边相交处的细小 V 形尖刺/缺口(展开计算的假象)：去掉，恢复成直边(工程师 12-09：这两个位置就是普通直边，这两个点就是折弯点)"""
    if not bends or poly.geom_type != 'Polygon': return poly
    ring = list(poly.exterior.coords)[:-1]; n = len(ring); drop = set()
    for i in range(n):
        a = ring[i]
        for k in (2, 3, 4):                                             # a → 1~3 个中间点 → b，a、b 在同一条水平/竖直线上
            if k >= n - 2: break
            b = ring[(i + k) % n]; mids = [ring[(i + m) % n] for m in range(1, k)]
            for ax in (1, 0):                                           # ax=1：水平边(y 相同)，折弯线是竖线 'v'
                if abs(a[ax] - b[ax]) > 0.3: continue
                dev = [abs(q[ax] - a[ax]) for q in mids]; xs = [q[1 - ax] for q in [a, b] + mids]
                if max(dev) > 12 or max(dev) < 0.3 or abs(a[1 - ax] - b[1 - ax]) > 30 or max(xs) - min(xs) > 30: continue
                if all(abs(q[ax] - a[ax]) < 0.3 or abs(q[1 - ax] - mids[0][1 - ax]) < 0.3 for q in mids) and k == 3 and abs(mids[0][1 - ax] - mids[1][1 - ax]) < 0.3: continue   # 矩形小槽(两边竖直)是真特征
                kb = 'v' if ax == 1 else 'h'
                if not any(kk == kb and min(xs) - 2 <= pp <= max(xs) + 2 for kk, pp, _ in bends): continue
                drop.update((i + m) % n for m in range(1, k))
    if not drop: return poly
    keep = [q for j, q in enumerate(ring) if j not in drop]
    for _ in range(3):                                                  # 去掉留下的共线点(含多边形起点)
        m = len(keep); keep = [keep[j] for j in range(m) if abs((keep[j][0] - keep[j - 1][0]) * (keep[(j + 1) % m][1] - keep[j][1]) - (keep[j][1] - keep[j - 1][1]) * (keep[(j + 1) % m][0] - keep[j][0])) > 0.05]
    try:
        g = Polygon(keep, [list(r.coords) for r in poly.interiors]).buffer(0)
        return g if g.geom_type == 'Polygon' and abs(g.area - poly.area) < 0.02 * poly.area else poly
    except Exception: return poly

def feature_xs(poly, circles, bends, ring, arc_pts, chamf):
    """不能断开的位置区间(模型 x)：拐点、孔、开口、斜边两端"""
    keep = []
    for p in ring:
        if p in arc_pts: continue
        keep.append((p[0] - 1, p[0] + 1))
    rr = list(ring) + list(ring[:1])                                    # 斜边/圆弧整段都不能断(截断符两侧必须截面一致，工程师 12-07 第 3 轮)
    for a, b in zip(rr, rr[1:]):
        if abs(b[1] - a[1]) > 0.3: keep.append((min(a[0], b[0]) - 3, max(a[0], b[0]) + 3))
    for x, y, r in circles: keep.append((x - r - 2, x + r + 2))
    for it in poly.interiors:
        a0, _, a1, _ = Polygon(it).bounds; keep.append((a0 - 2, a1 + 2))
    for k, p, d in bends:
        if k == 'v': keep.append((p - 2, p + 2))
    return keep

def find_breaks(keep, W, minlen, S=None):
    """在没有特征的空档里断开(每处断掉中间，两边各留一点)"""
    iv = sorted(keep); free = []; cur = 0.0
    for a, b in iv:
        if a > cur: free.append((cur, a))
        cur = max(cur, b)
    if W > cur: free.append((cur, W))
    out = []
    for a, b in sorted(free, key=lambda f: f[0] - f[1]):
        if b - a >= minlen: m = min(0.18 * (b - a), 30 * S) if S else 0.18 * (b - a); out.append((a + m, b - m))
        if len(out) >= 1: break                                         # 只打一处截断符
    return sorted(out)

def short_rows(pts, xs, ys):
    """两侧有让位的齐排孔。只识别中间连续几排两端各少一孔的规则矩阵。"""
    if len(xs)<5 or len(ys)<3 or len(pts)>=len(xs)*len(ys):
        return None
    rows = collections.defaultdict(list)
    for x,y in pts:
        rows[round(y,6)].append(round(x,6))
    full = [round(x,6) for x in xs]
    short = []
    for i,y in enumerate(ys):
        row = sorted(rows[round(y,6)])
        if row==full[1:-1]:
            short.append(i)
        elif row!=full:
            return None
    if (short and 0<short[0] and short[-1]<len(ys)-1
            and short==list(range(short[0],short[-1]+1))):
        return short
    return None


def stagger(pts):
    """孔阵识别：按排(水平排，不行再试竖排)等距、排距相等、单双排错位 → dict(h1, h2, r2, R, p, py, counts, stag)"""
    def tryit(P):
        ys = cluster(sorted(p[1] for p in P), 0.6); rows = []
        for y in ys:
            r = sorted(p[0] for p in P if abs(p[1] - y) < 0.7); rows.append((y, r))
        if len(rows) < 3 or any(len(r) < 3 for _, r in rows): return None
        dys = [b[0] - a[0] for a, b in zip(rows, rows[1:])]; py = sum(dys) / len(dys)
        if max(abs(d - py) for d in dys) > 0.8: return None
        ds = [b - a for _, r in rows for a, b in zip(r, r[1:])]; p = sorted(ds)[len(ds) // 2]
        if max(abs(d - p) for d in ds) > 0.8: return None
        x0e = [r[0] for _, r in rows[0::2]]; x0o = [r[0] for _, r in rows[1::2]]
        if max(x0e) - min(x0e) > 0.8 or max(x0o) - min(x0o) > 0.8: return None
        ce = len(rows[0][1]); co = len(rows[1][1])
        return dict(h1=(rows[0][1][0], rows[0][0]), h2=(rows[0][1][1], rows[0][0]), r2=(rows[1][1][0], rows[1][0]), R=len(rows), p=round(p, 2), py=round(py, 2), counts=(ce, co), stag=abs(x0e[0] - x0o[0]) > 0.8)
    st = tryit(P=pts)
    if st: return st
    st = tryit([(y, x) for x, y in pts])
    if st:
        for k in ('h1', 'h2', 'r2'): st[k] = (st[k][1], st[k][0])
    return st

def dense_clusters(pts, S, W, H):
    """图上挤在一起的外形拐点(缺口、小台阶) → 局部放大图。返回 [(点集, cx, cy, r)]"""
    link = 8.0 * S; pts = list(set(pts)); seen = set(); out = []        # 工程师 12-09：角上细小尺寸多的出局部放大
    for p in pts:
        if p in seen: continue
        grp = [p]; seen.add(p); k = 0
        while k < len(grp):
            for q in pts:
                if q not in seen and math.dist(grp[k], q) < link: grp.append(q); seen.add(q)
            k += 1
        if len(grp) < 3: continue
        xs = sorted(set(round(q[0], 1) for q in grp)); ys = sorted(set(round(q[1], 1) for q in grp))
        tight = min([b - a for a, b in zip(xs, xs[1:])] + [b - a for a, b in zip(ys, ys[1:])] + [1e9]) / S
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        if tight > 7 or max(x1 - x0, y1 - y0) / S > 60: continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; r = max(math.hypot(x1 - x0, y1 - y0) / 2 * 1.4, 3 * S)   # 节点圈只圈住缺口本身(12-12：圈太大放大图比例上不去、主图被挤小)
        out.append((grp, cx, cy, r))
    out.sort(key=lambda c: -len(c[0]))
    res = []
    for c in out:                                                       # 左右/上下对称的只放大一处
        mir = any(len(c[0]) == len(d[0]) and (abs((W - c[1]) - d[1]) < 1 and abs(c[2] - d[2]) < 1 or abs((H - c[2]) - d[2]) < 1 and abs(c[1] - d[1]) < 1) for d in res)
        if not mir: res.append(c)
        else: res[-1] = res[-1] + ('同',) if len(res[-1]) == 4 else res[-1]
    return res[:3]

class _SubV:
    """局部尺寸用的小视图：模型坐标原点挪到孔组左下角"""
    def __init__(self, V, x0, y0):
        self.S = V.S; self.br = []; q = V.M(x0, y0); self.ox, self.oy = q[0], q[1]
    def u(self, x): return x / self.S
    def M(self, x, y): return (self.ox + x / self.S, self.oy + y / self.S)
    def width(self, W): return W / self.S


def chain_walk(pts, xs, ys, M=None):
    """矩形孔四周不等距法兰孔(工程师 12-08)：从右上角孔起顺时针，相邻两孔标水平+竖直孔距(为 0 的不标)，
    所有不同的 x、y 位置都标到就停(对称的其余孔不再重复)"""
    M = M or (lambda x, y: (x, y)); Q = {p: M(*p) for p in pts}              # 方向按图面(右上、顺时针)
    cx = (min(q[0] for q in Q.values()) + max(q[0] for q in Q.values())) / 2; cy = (min(q[1] for q in Q.values()) + max(q[1] for q in Q.values())) / 2
    hw = max(1e-3, max(q[0] for q in Q.values()) - cx); hh = max(1e-3, max(q[1] for q in Q.values()) - cy)
    st = max(pts, key=lambda p: (Q[p][0] - cx) / hw + (Q[p][1] - cy) / hh); a0 = math.atan2(Q[st][1] - cy, Q[st][0] - cx)
    order = sorted(pts, key=lambda p: (a0 - math.atan2(Q[p][1] - cy, Q[p][0] - cx)) % (2 * math.pi))
    near = lambda v, L: min(L, key=lambda u: abs(u - v))
    cxs, cys = {near(st[0], xs)}, {near(st[1], ys)}; items = []
    for a, b in zip(order, order[1:]):
        if abs(b[0] - a[0]) > 0.5: items.append(('x',) + tuple(sorted((a, b))))
        if abs(b[1] - a[1]) > 0.5: items.append(('y',) + tuple(sorted((a, b), key=lambda p: p[1])))
        cxs.add(near(b[0], xs)); cys.add(near(b[1], ys))
        if len(cxs) == len(xs) and len(cys) == len(ys): break
    return items


def ring_dims(sh, M, items, pts, pool=(), WH=None, outer=(), noflip=False):
    """法兰孔尺寸(工程师 12-08)：按所在一侧摆到孔组外面；同侧的排成一条链，重叠的往外挪一层；
    这一侧挤(要挪远)时，用对面同坐标的孔/方孔角引尺寸界线，摆到对面(对称孔组常见)"""
    P = [M(*p) for p in pts]; px0, px1 = min(p[0] for p in P), max(p[0] for p in P); py0, py1 = min(p[1] for p in P), max(p[1] for p in P)
    PP = P + [M(*q) for q in pool]
    edges = []
    if WH and WH[0] < 1e8:                                           # 板外形(矩形近似)：尺寸线不压板边
        c4 = [M(0, 0), M(WH[0], 0), M(WH[0], WH[1]), M(0, WH[1])]; edges = list(zip(c4, c4[1:] + c4[:1]))
    dsegs = []; xsegs = []                                           # 已画的尺寸线 / 尺寸界线(字不能压尺寸界线)
    for e in sh.m.query('DIMENSION'):
        try:
            d0, d2, d3 = e.dxf.defpoint, e.dxf.defpoint2, e.dxf.defpoint3
            if abs(d2[1] - d3[1]) < 1e-6 or abs(d0[1] - d2[1]) < abs(d0[0] - d2[0]) and abs(d0[1] - d3[1]) < abs(d0[0] - d3[0]):
                dsegs += [((min(d2[0], d3[0]), d0[1]), (max(d2[0], d3[0]), d0[1]))]          # 只避尺寸线；尺寸界线可以跨
                xsegs.extend([((d2[0], d2[1]), (d2[0], d0[1])), ((d3[0], d3[1]), (d3[0], d0[1]))])
            else:
                dsegs += [((d0[0], min(d2[1], d3[1])), (d0[0], max(d2[1], d3[1])))]
                xsegs.extend([((d2[0], d2[1]), (d0[0], d2[1])), ((d3[0], d3[1]), (d0[0], d3[1]))])
        except Exception: pass
    clines = [((e.dxf.start[0], e.dxf.start[1]), (e.dxf.end[0], e.dxf.end[1])) for e in sh.m.query('LINE') if e.dxf.layer == 'CENTER']
    inside = None
    if WH and WH[0] < 1e8:
        q0, q1 = M(0, 0), M(WH[0], WH[1]); inside = (min(q0[0], q1[0]) + 1, min(q0[1], q1[1]) + 1, max(q0[0], q1[0]) - 1, max(q0[1], q1[1]) - 1)
    def busy(b_):                                                    # 板内不看视图占位框，只看已放的字/尺寸、引线、板边、孔；局部尺寸不出板
        if inside and not (inside[0] < b_[0] and b_[2] < inside[2] and inside[1] < b_[1] and b_[3] < inside[3]): return True
        if any(not (b_[2] + 0.2 < q[0] or b_[0] - 0.2 > q[2] or b_[3] + 0.2 < q[1] or b_[1] - 0.2 > q[3]) for q in sh.tocc): return True
        if any(_seg_box(a, c, b_, 0.2) for a, c in list(sh.lsegs) + edges + dsegs): return True
        return any(b_[0] - 1 < q[0] < b_[2] + 1 and b_[1] - 1 < q[1] < b_[3] + 1 for q in PP)
    if len(pool) == 4:                                               # 方孔边线
        c4p = [M(*q) for q in (pool[0], pool[1], pool[3], pool[2])]; xsegs.extend(zip(c4p, c4p[1:] + c4p[:1]))
    def tbusy(b_): return busy(b_) or any(_seg_box(a, c, b_, 0.15) for a, c in xsegs)
    def mate(q, ax_, side):                                          # 同一 x(或 y)上、最靠 side 那边的点
        k, o = (0, 1) if ax_ == 'x' else (1, 0)
        c_ = [r for r in PP if abs(r[k] - q[k]) < 0.15]
        return max(c_, key=lambda r: side * r[o]) if c_ else q
    gcx, gcy = (px0 + px1) / 2, (py0 + py1) / 2; rows = {}
    for ax_, a, b in items:
        pa, pb = M(*a), M(*b); val = abs(b[0] - a[0]) if ax_ == 'x' else abs(b[1] - a[1])
        if val < 0.5: continue
        if ax_ == 'x': side = 1 if (pa[1] + pb[1]) / 2 >= gcy else -1; lo, hi = sorted((pa[0], pb[0]))
        else: side = 1 if (pa[0] + pb[0]) / 2 >= gcx else -1; lo, hi = sorted((pa[1], pb[1]))
        if any(abs(lo - q[0]) < 0.05 and abs(hi - q[1]) < 0.05 for q in rows.get((ax_, side), [])): continue
        rows.setdefault((ax_, side), []).append((lo, hi, pa, pb, fmt(val)))
    def box(ax_, off, lo, hi): return (lo - 1, off - 0.5, hi + 1, off + TH + 1.2) if ax_ == 'x' else (off - TH - 1.2, lo - 1, off + 0.5, hi + 1)
    def lanes_of(its):
        lanes = []
        for it in sorted(its, key=lambda t: -(t[1] - t[0])):
            for ln in lanes:
                if all(it[1] <= q[0] + 0.05 or it[0] >= q[1] - 0.05 for q in ln): ln.append(it); break
            else: lanes.append([it])
        return lanes
    def base_of(ax_, side): return ((py1 if side > 0 else py0) if ax_ == 'x' else (px1 if side > 0 else px0)) + side * (1.5 if side > 0 else 1.5 + TH + 1.2)
    def first_free(ax_, side, ln, k):
        for step in range(8):
            off = base_of(ax_, side) + side * (4.5 + 6 * (k + step))
            if not any(busy(box(ax_, off, it[0], it[1])) for it in ln): return step
        return 99
    merged = {}
    for (ax_, side), its in rows.items():
        st0 = first_free(ax_, side, lanes_of(its)[0], 0); st1 = first_free(ax_, -side, lanes_of(its)[0], 0)
        if st1 + 1 < st0 and not noflip:                            # 对面空：换到对面，尺寸界线从对面同坐标的孔引出
            its = [(lo, hi, mate(pa, ax_, -side), mate(pb, ax_, -side), t_) for lo, hi, pa, pb, t_ in its]; side = -side
        for it in its:
            if not any(abs(it[0] - q[0]) < 0.05 and abs(it[1] - q[1]) < 0.05 for q in merged.get((ax_, side), [])): merged.setdefault((ax_, side), []).append(it)
    outs = {}                                                        # 方孔长宽：放在同侧孔距链的外面(小尺寸在里、大尺寸在外)
    for ax_, a, b in outer:
        val = abs(b[0] - a[0]) if ax_ == 'x' else abs(b[1] - a[1])
        if val > 0.5: outs.setdefault(ax_, []).append((a, b, fmt(val)))
    groups = sorted(merged.items(), key=lambda kv: -len(kv[1]))
    for ax_ in outs:
        if not any(g[0][0] == ax_ for g in groups):                  # 只有方孔长宽：两边都试，取近的
            def cost(sd):
                ln = []
                for a, b, t_ in outs[ax_]:
                    pa, pb = mate(M(*a), ax_, sd), mate(M(*b), ax_, sd)
                    lo, hi = sorted((pa[0], pb[0]) if ax_ == 'x' else (pa[1], pb[1])); ln.append((lo, hi, pa, pb, t_))
                return first_free(ax_, sd, ln, 0)
            sd0 = 1 if ax_ == 'x' else -1
            groups.append(((ax_, sd0 if cost(sd0) <= cost(-sd0) else -sd0), []))
    done = set()
    for (ax_, side), its in groups:
        lanes = lanes_of(its)
        if ax_ in outs and ax_ not in done:
            done.add(ax_)
            for a, b, t_ in outs[ax_]:
                pa, pb = mate(M(*a), ax_, side), mate(M(*b), ax_, side)
                lo, hi = sorted((pa[0], pb[0]) if ax_ == 'x' else (pa[1], pb[1])); lanes.append([(lo, hi, pa, pb, t_)])
                for q in (pa, pb):                                       # 外层尺寸的尺寸界线先占上，里层的字避开它
                    xsegs.append((q, (q[0], q[1] + side * 80)) if ax_ == 'x' else (q, (q[0] + side * 80, q[1])))
        k = 0; pend = []; offs = []
        for ln in lanes:
            lo_min = min(it[0] for it in ln)
            def tb(off, c_, w_, flip):
                if ax_ == 'x': return (c_ - w_ / 2, off - TH - 1.9, c_ + w_ / 2, off - 0.9) if flip else (c_ - w_ / 2, off, c_ + w_ / 2, off + TH + 1)
                return (off + 0.9, c_ - w_ / 2, off + TH + 1.9, c_ + w_ / 2) if flip else (off - TH - 1, c_ - w_ / 2, off, c_ + w_ / 2)
            def plan(off):
                """每个尺寸数字的位置：长的放中间(避中心线)，短的放外端或尺寸线另一侧；None = 放不下"""
                res, tmp = [], []
                for lo, hi, pa, pb, t_ in ln:
                    w_ = tw(t_) + 1.6; longd = hi - lo >= w_ + 4.6
                    if longd: cands = [((lo + hi) / 2, False)] + [(lo + f_ * (hi - lo), False) for f_ in (0.3, 0.7, 0.2, 0.8)]
                    else:
                        ends = [(lo - 2.4 - w_ / 2, -1), (hi + 2.4 + w_ / 2, 1)]
                        if not (lo == lo_min and len(ln) > 1): ends.reverse()
                        cands = [(e, False) for e, _ in ends] + ([((lo + hi) / 2, True)] if w_ - 1.0 <= hi - lo else [])   # 翻到另一侧要夹在两条尺寸界线之间
                        cands += [(e + sg * ex, False) for ex in (4, 9, 15) for e, sg in ends]   # 外端挤：尺寸线再延长，数字写在延长线上(工程师 12-09：数字一定在尺寸线上)
                    pick = None
                    for c_, fl in cands:
                        b_ = tb(off, c_, w_, fl)
                        if tbusy(b_) or any(_seg_box(x_, y_, b_, 0.3) for x_, y_ in clines) or any(not (b_[2] < q[0] or b_[0] > q[2] or b_[3] < q[1] or b_[1] > q[3]) for q in tmp): continue
                        pick = (c_, fl, b_, longd and abs(c_ - (lo + hi) / 2) < 1e-6); break
                    res.append(pick)
                    if pick: tmp.append(pick[2])
                return res
            chosen = first = None
            for step in range(8):
                off = base_of(ax_, side) + side * (4.5 + 6 * (k + step)); bxs = [box(ax_, off, it[0], it[1]) for it in ln]
                if any(busy(b_) for b_ in bxs): continue
                pl = plan(off)
                if first is None: first = (step, off, bxs, pl)
                if all(q is not None for q in pl): chosen = (step, off, bxs, pl); break
            if chosen is None:                                           # 没有全都放得下的层：取第一个空层，放不下的数字走引线
                if first is None:
                    off = base_of(ax_, side) + side * (4.5 + 6 * k); first = (0, off, [box(ax_, off, it[0], it[1]) for it in ln], plan(off))
                chosen = first
            step, off, bxs, pl = chosen; k += step + 1; offs.append(off)
            for it, b_, pk in zip(ln, bxs, pl):
                lo, hi, pa, pb, t_ = it
                base = (pa[0], off) if ax_ == 'x' else (off, pa[1]); ang = 0 if ax_ == 'x' else 90
                if pk is None:                                           # 实在没地方：数字仍写在尺寸线(延长线)上，挑压得最少的位置；不用引线(工程师 12-09)
                    w_ = tw(t_) + 1.6; best = None
                    for e_, sg in ((lo - 2.4 - w_ / 2, -1), (hi + 2.4 + w_ / 2, 1)):
                        for ex in (0, 4, 9, 15, 22):
                            c_ = e_ + sg * ex; bb = tb(off, c_, w_, False)
                            sc_ = (3 if tbusy(bb) else 0) + sum(1 for x_, y_ in clines if _seg_box(x_, y_, bb, 0.3)) + ex * 0.01
                            if best is None or sc_ < best[0]: best = (sc_, c_, bb)
                    _, c_, tbx = best; out = (c_, off + 0.7 + TH / 2) if ax_ == 'x' else (off - 0.7 - TH / 2, c_)
                    sh.dim(pa, pb, base, ang, t_, out); sh.tocc.append(tbx)
                else:
                    c_, fl, tbx, mid = pk
                    if mid: out = None
                    elif ax_ == 'x': out = (c_, off - 1.2 - TH / 2) if fl else (c_, off + 0.7 + TH / 2)
                    else: out = (off + 1.2 + TH / 2, c_) if fl else (off - 0.7 - TH / 2, c_)
                    sh.dim(pa, pb, base, ang, t_, out); sh.tocc.append(tbx)
                sh.occ.add(*b_); sh.tocc.append(b_)
                xsegs.extend([(pa, (pa[0], off)), (pb, (pb[0], off))] if ax_ == 'x' else [(pa, (off, pa[1])), (pb, (off, pb[1]))])
        for at, t_, b_ in pend:                                          # 放不下的数字：细引线斜着拉出 + 水平折线，字在空白处(工程师 12-09：引线不能水平/竖直)
            pf = ([30, -30, 45, -45] if side > 0 else [150, -150, 135, -135]) if ax_ == 'y' else ([60, 120, 45, 135] if side > 0 else [-60, -120, -45, -135])
            if b_ in sh.tocc: sh.tocc.remove(b_)                          # 引线从自己这条尺寸线上出发，不算压字
            sh.leader(at, t_, pref=pf, arrow=False, dot=False, layer='DIM'); sh.tocc.append(b_)   # 尺寸数字引出：细实线(黑)，数字下有横线，不用蓝色引线(工程师 12-09)


def flange_dims(sh, M, S, pts, c4, WH, holes=()):
    """方孔 + 一圈法兰孔(RJ 12-09 手绘示意)：
    - 方孔画横竖中心线(伸出孔圈)；
    - 上排孔：方孔左边 → 各孔 → 方孔右边，一条链；右列孔：方孔上边 → 各孔 → 方孔下边，一条链；
    - 上排孔到方孔上边、右列孔到方孔右边，各贴着孔标一个小尺寸；
    - 方孔宽标在下面、高标在左边；孔径 n-Ød 引出；数字写不下的用引线拉出(ring_dims 里处理)"""
    ra0, rb0 = min(q[0] for q in c4), min(q[1] for q in c4); ra1, rb1 = max(q[0] for q in c4), max(q[1] for q in c4)
    cx, cy = (ra0 + ra1) / 2, (rb0 + rb1) / 2
    top = [p for p in pts if p[1] > rb1 + 0.3]; bot = [p for p in pts if p[1] < rb0 - 0.3]
    rgt = [p for p in pts if p[0] > ra1 + 0.3]; lft = [p for p in pts if p[0] < ra0 - 0.3]
    row, ey, oy = (top, rb1, rb0) if top else (bot, rb0, rb1)          # 孔链那一边 / 方孔宽标在对面
    col, ex, ox = (rgt, ra1, ra0) if rgt else (lft, ra0, ra1)
    allx = [p[0] for p in pts] + [ra0, ra1]; ally = [p[1] for p in pts] + [rb0, rb1]; e = 3 * S
    a_, b_ = M(min(allx) - e, cy), M(max(allx) + e, cy); sh.line(a_, b_, 'CENTER')            # 中心线先画：数字要避开它
    a_, b_ = M(cx, min(ally) - e), M(cx, max(ally) + e); sh.line(a_, b_, 'CENTER')
    def chain(ax_, ps, e0, e1, fix):
        key = 0 if ax_ == 'x' else 1; vs = sorted(set(round(p[key], 2) for p in ps))
        q = [((e0, fix) if ax_ == 'x' else (fix, e0))]
        for v in vs: q.append(min(ps, key=lambda p: abs(p[key] - v)))
        q.append(((e1, fix) if ax_ == 'x' else (fix, e1))); q = sorted(q, key=lambda p: p[key])
        return [(ax_, a, b) for a, b in zip(q, q[1:]) if abs(b[key] - a[key]) > 0.3]
    items = []
    if row: items += chain('x', row, ra0, ra1, ey)
    if col: items += chain('y', col, rb0, rb1, ex)
    other_r = bot if row is top else top; other_c = lft if col is rgt else rgt                # 对边孔位和这边不一样(不对称)：对边也标一条链
    if other_r and sorted(round(p[0]) for p in other_r) != sorted(round(p[0]) for p in row): items += chain('x', other_r, ra0, ra1, oy)
    if other_c and sorted(round(p[1]) for p in other_c) != sorted(round(p[1]) for p in col): items += chain('y', other_c, rb0, rb1, ox)
    outer = [('x', (ra0, oy), (ra1, oy)), ('y', (ox, rb0), (ox, rb1))]   # 方孔宽、高：标在孔链对面
    n0 = len(sh.tocc); ring_dims(sh, M, items + outer, list(pts) + [(ra0, rb0), (ra1, rb1)], pool=c4, WH=None, noflip=True)   # 法兰尺寸可以标到板外(尺寸本来就该在零件外面)；按示意图：链在上/右，宽高在下/左，不翻边
    def offset(p, ax_, edge, sd=1):                                   # 孔到方孔边的小尺寸，贴着孔标(sd：标在孔的哪一侧，朝角里面那侧挤，往里放)
        h_ = next((r for x, y, r in holes if abs(x - p[0]) < 0.3 and abs(y - p[1]) < 0.3), 0) if holes and len(holes[0]) > 2 else 0
        g = h_ / S + 2.5; t_ = fmt(abs((p[1] if ax_ == 'y' else p[0]) - edge))
        if ax_ == 'y': pa, pb = M(*p), M(p[0], edge); base = (pa[0] + sd * g, pa[1]); ang = 90; L_ = abs(pa[1] - pb[1]); at = (base[0], (pa[1] + pb[1]) / 2)
        else: pa, pb = M(*p), M(edge, p[1]); base = (pa[0], pa[1] + sd * g); ang = 0; L_ = abs(pa[0] - pb[0]); at = ((pa[0] + pb[0]) / 2, base[1])
        bx_ = (min(pa[0], pb[0], base[0]) - 0.5, min(pa[1], pb[1], base[1]) - 0.5, max(pa[0], pb[0], base[0]) + 0.5, max(pa[1], pb[1], base[1]) + 0.5)
        if L_ > tw(t_) + 3: sh.dim(pa, pb, base, ang, t_); sh.tocc.append(bx_); return
        w_ = tw(t_) + 1.6; lo_, hi_ = sorted((pa[1], pb[1]) if ax_ == 'y' else (pa[0], pb[0])); best = None
        far = 1 if (pa[1] > pb[1] if ax_ == 'y' else pa[0] > pb[0]) else -1           # 孔那一端(离方孔远的一端)优先
        dsg, _ = sh._dimgeo()
        for sg in (far, -far):
            for ex in (0, 3, 7, 12, 18):
                c_ = (hi_ + 2.4 + w_ / 2 + ex) if sg > 0 else (lo_ - 2.4 - w_ / 2 - ex)
                bb = (base[0] - 0.7 - TH - 0.4, c_ - w_ / 2, base[0] - 0.3, c_ + w_ / 2) if ax_ == 'y' else (c_ - w_ / 2, base[1] + 0.3, c_ + w_ / 2, base[1] + TH + 1.1)
                e0 = hi_ if sg > 0 else lo_; e1 = c_ + sg * w_ / 2                    # 延长线(尺寸线端 → 数字外端)
                sg_ = ((base[0], e0 + sg * 2.4), (base[0], e1)) if ax_ == 'y' else ((e0 + sg * 2.4, base[1]), (e1, base[1]))
                hit = sum(1 for q in sh.tocc if not (bb[2] < q[0] or bb[0] > q[2] or bb[3] < q[1] or bb[1] > q[3]))
                hit += sum(1 for q in sh.tocc if _seg_box(sg_[0], sg_[1], q, 0.2)) + sum(1 for a_, c2 in sh.lsegs if _seg_box(a_, c2, bb, 0.2))
                hit += 0.5 * sum(1 for a_, c2 in dsg if _seg_seg(sg_[0], sg_[1], a_, c2) or _seg_box(a_, c2, bb, 0.2))
                sc_ = hit + 0.02 * ex + (0.3 if sg != far else 0)
                if best is None or sc_ < best[0]: best = (sc_, c_, bb)
        _, c_, bb = best; loc = (base[0] - 0.7 - TH / 2, c_) if ax_ == 'y' else (c_, base[1] + 0.7 + TH / 2)
        sh.dim(pa, pb, base, ang, t_, loc); sh.tocc += [bx_, bb]            # 写不下：尺寸线延长，数字写在延长线上(工程师 12-09，不用引线)
    # 孔到方孔两边的距离：标左上角那一对孔(工程师 12-09 两次圈的都是左上角：上排最左的孔 → 方孔上边，左列最上的孔 → 方孔左边)
    rowc = top or bot; colc = lft or rgt; ry = 1 if rowc is top else -1; rx = -1 if colc is lft else 1
    if rowc: offset(min(rowc, key=lambda p: p[0] * -rx), 'y', rb1 if rowc is top else rb0, -rx)   # 尺寸线在孔朝里那侧，不压方孔边的尺寸界线
    if colc: offset(max(colc, key=lambda p: ry * p[1]), 'x', ra0 if colc is lft else ra1, -ry)
    if holes and len(holes[0]) > 2:                                   # 孔径：n-Ød(这一圈的孔数)，引线拉到空白处
        rs = [r for x, y, r in holes if any(abs(x - p[0]) < 0.3 and abs(y - p[1]) < 0.3 for p in pts)]
        if rs:
            ds = [round(2 * r, 1) for r in rs]; d = max(set(ds), key=ds.count); n = sum(1 for x in ds if abs(x - d) < 0.15); tol = STD['hole_tol']['default']   # 孔径按 0.1 归并(6.79/6.81 是同一种孔)
            lab = ('%d-Ø%s' % (n, fmt(d))) + (' ' + tol if tol else '')
            if EXACT and n < 2: return                                  # 单孔直径已在孔上引出
            hp = max(pts, key=lambda p: p[0] - p[1]); c_ = M(*hp); r_ = d / 2 / S              # 右下角的孔：45° 往右下拉到所有尺寸外面，再水平折线写孔径
            yb = min([b[1] for b in sh.tocc[n0:]] + [c_[1]]) - 3; k = c_[1] - yb
            a0 = (c_[0] + r_ * 0.71, c_[1] - r_ * 0.71); kn = (c_[0] + k, yb); w_ = tw(lab) + 1.5
            sh.m.add_leader([kn, a0], dimstyle='SX', dxfattribs={'layer': 'LEAD'}); sh.line(kn, (kn[0] + w_, kn[1]), 'LEAD')
            sh.text(lab, kn[0] + 0.6, kn[1] + 0.6, h=TH, align='BOTTOM_LEFT'); sh.tocc.append((kn[0], kn[1], kn[0] + w_, kn[1] + TH + 1))


def local_dims(sh, V, S, local, brk=(), WH=None, holes=()):
    """孔组/内矩形孔的局部尺寸：贴着这一组、朝板内侧分层摆放(小的在里大的在外)，基准孔到外边由边链给出(工程师 12-08)"""
    W_, H_ = WH or (1e9, 1e9); M = V.M
    rh_refs = [r_ for k_, r_, _ in local if k_ == 'rect_holes' and r_]
    for kind, ref, pts in sorted(local, key=lambda t: t[0] == 'rect_holes'):   # 法兰孔最后摆(要避开其它孔组的尺寸)
        if any(a < p[0] < b for p in pts for a, b in brk): continue
        if kind == 'rect' and any(r_ in pts for r_ in rh_refs): continue      # 带法兰孔的方孔：长宽随法兰孔一起摆(在孔距链外侧)
        if kind == 'rect':                                              # 单独方孔(或孔阵围着的方孔)：长宽贴着方孔外侧摆，避开孔、已有尺寸
            (ra0, rb0), (ra1, rb1) = pts[0], pts[3]; bd = max(25.0, 0.2 * max(ra1 - ra0, rb1 - rb0))
            near = [(q[0], q[1]) for q in holes if math.hypot(max(ra0 - q[0], 0, q[0] - ra1), max(rb0 - q[1], 0, q[1] - rb1)) <= bd]
            ring_dims(sh, M, [], list(pts) + near, pool=pts, WH=WH, outer=[('x', pts[0], pts[1]), ('y', pts[0], pts[2])])
            continue
        xs = cluster([p[0] for p in pts]); ys = cluster([p[1] for p in pts])
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys); w, h = x1 - x0, y1 - y0
        sx = 'b' if (y0 + y1) / 2 > H_ / 2 else 't'                         # 朝板中间那一侧
        sy = 'l' if (x0 + x1) / 2 > W_ / 2 else 'r'
        if kind == 'rect_holes':                                        # RJ 12-09 手绘：方孔法兰孔按示意图标法
            c4f = next((c4 for k4, _, c4 in local if k4 == 'rect' and ref in c4), None)
            small = c4f and WH and WH[0] < 1e8 and (max(q[0] for q in c4f) - min(q[0] for q in c4f)) < 0.6 * WH[0] and (max(q[1] for q in c4f) - min(q[1] for q in c4f)) < 0.6 * WH[1]
            if small: flange_dims(sh, M, S, pts, c4f, WH, holes); continue          # 方孔占满整块板的是「框」(如进/出风口框)：不按法兰示意图，仍用原标法
        if kind == 'rect_holes' or (kind == 'holes' and len(xs) >= 3 and len(ys) >= 2 and runs(xs) and (len(ys) < 3 or runs(ys))):
            # 法兰孔：相邻两孔的水平、竖直孔距各标一个；rect_holes 再标一个孔到矩形孔两边(ref=矩形孔角点)
            P_ = sorted(pts); h0 = min(pts, key=lambda p: math.dist(p, ref)) if ref else P_[0]
            row = sorted([p for p in pts if abs(p[1] - h0[1]) < 0.7 and p != h0], key=lambda p: abs(p[0] - h0[0]))
            col = sorted([p for p in pts if abs(p[0] - h0[0]) < 0.7 and p != h0], key=lambda p: abs(p[1] - h0[1]))
            if not row:
                for p in pts:
                    r_ = sorted([q for q in pts if abs(q[1] - p[1]) < 0.7 and q != p], key=lambda q: abs(q[0] - p[0]))
                    if r_: row = [r_[0]]; h_row = p; break
            else: h_row = h0
            if not col:
                for p in pts:
                    c_ = sorted([q for q in pts if abs(q[0] - p[0]) < 0.7 and q != p], key=lambda q: abs(q[1] - p[1]))
                    if c_: col = [c_[0]]; h_col = p; break
            else: h_col = h0
            items = []
            if row: a, b = sorted((h_row, row[0])); items.append(('x', a, b))
            if col: a, b = sorted((h_col, col[0]), key=lambda p: p[1]); items.append(('y', a, b))
            uni = (len(xs) < 3 or runs(xs)) and (len(ys) < 3 or runs(ys))
            if kind == 'rect_holes' and not uni: items = chain_walk(pts, xs, ys, M)  # 不等距：绕矩形孔顺时针逐对标(工程师 12-08)
            if kind == 'rect_holes' and ref:                            # 工程师 12-09：用同一角的两个孔(孔3、孔4)标到方孔两边——上排最左孔标到左边，左列最上孔标到上边
                c4_ = next((c4 for k4, _, c4 in local if k4 == 'rect' and ref in c4), None)
                if c4_:
                    ra0, rb0, ra1, rb1 = min(q[0] for q in c4_), min(q[1] for q in c4_), max(q[0] for q in c4_), max(q[1] for q in c4_); tl = (ra0, rb1)
                    rowh = [p for p in pts if p[1] > rb1 + 0.5 and ra0 - 0.5 < p[0] < ra1 + 0.5] or [p for p in pts if p[1] > rb1 + 0.5 or p[1] < rb0 - 0.5]
                    colh = [p for p in pts if p[0] < ra0 - 0.5 and rb0 - 0.5 < p[1] < rb1 + 0.5] or [p for p in pts if p[0] < ra0 - 0.5 or p[0] > ra1 + 0.5]
                    hx_ = min(rowh, key=lambda p: math.dist(p, tl)) if rowh else h0; hy_ = min(colh, key=lambda p: math.dist(p, tl)) if colh else h0
                    items += [('x', tl, (hx_[0], tl[1])), ('y', tl, (tl[0], hy_[1]))]
                else: items += [('x', ref, (h0[0], ref[1])), ('y', ref, (ref[0], h0[1]))]
            c4 = next((c4 for k4, _, c4 in local if k4 == 'rect' and ref in c4), ()) if kind == 'rect_holes' else ()
            ring_dims(sh, M, items, pts, pool=c4, WH=WH, outer=[('x', c4[0], c4[1]), ('y', c4[0], c4[2])] if c4 else ())
            continue
        D2 = DimSet(); SV = _SubV(V, x0, y0)
        if kind == 'rect':
            if w > 0.3: D2.add(sx, 0, w, 0 if sx == 'b' else h, 0 if sx == 'b' else h)
            if h > 0.3: D2.add(sy, 0, h, 0 if sy == 'l' else w, 0 if sy == 'l' else w)
        else:
            fx = {}; fy = {}
            for x in xs: fx[x - x0] = (min if sx == 'b' else max)(p[1] for p in pts if abs(p[0] - x) < 0.7) - y0
            for y in ys: fy[y - y0] = (min if sy == 'l' else max)(p[0] for p in pts if abs(p[1] - y) < 0.7) - x0
            if len(xs) >= 2:
                r = runs(xs) if len(xs) >= 3 else None
                if r: D2.add(sx, 0, w, fx[0.0] if 0.0 in fx else None, fx.get(w), '%d×%s=%s' % (r[2] - 1, fmt(r[1]), fmt(w)))
                else: D2.chain(sx, sorted(fx), fx, w)
            if len(ys) >= 2:
                r = runs(ys) if len(ys) >= 3 else None
                if r: D2.add(sy, 0, h, fy.get(0.0), fy.get(h), '%d×%s=%s' % (r[2] - 1, fmt(r[1]), fmt(h)))
                else: D2.chain(sy, sorted(fy), fy, h)
        if not D2.items: continue
        D2.layout(SV, w, h); D2.render(sh, SV, w, h)



def formed_proj(poly, circles, bends, t, R_in, degs):
    """折弯件成形后的正视图(工程师 12-09：先出折弯图正视+侧视，孔位在折弯图上标)：
    展开外形沿折弯法向按各段倾角投影到最大那段(腹板)所在平面 → (投影外形, 投影孔, 折弯处可见线位置, 轴)。
    各段从虚拟尖角量起(与折弯图外形尺寸一致)；陡段(|cos|<0.5)上有孔时返回 None(一个视图表达不了)"""
    if not bends or any(d is None for _, _, d in bends): return None
    ax = 0 if bends[0][0] == 'v' else 1
    if any(k != bends[0][0] for k, _, _ in bends): return None
    L = poly.bounds[2] if ax == 0 else poly.bounds[3]
    ps = [0.0] + [p for _, p, _ in bends] + [L]; n = len(ps) - 1
    th = [math.radians(abs(d)) for d in degs]; BA = [a * (R_in + K_FACTOR * t) for a in th]; OS = [(R_in + t) * math.tan(a / 2) for a in th]
    turn = [0.0]                                                        # 各段相对第一段的转角(带方向)
    for d in degs: turn.append(turn[-1] + math.radians(d))             # d = 折弯角(偏转角)，正负 = 上/下
    lens = [ps[i + 1] - ps[i] for i in range(n)]; ref = max(range(n), key=lambda i: lens[i])
    cs = [math.cos(turn[i] - turn[ref]) for i in range(n)]
    if any(c < -0.05 for c in cs): return None                          # 折回来(U 形/卷边)：投影会重叠，不用这种视图
    outer = []
    for i in range(n):
        v = lens[i] + ((OS[i - 1] - BA[i - 1] / 2) if i > 0 else 0) + ((OS[i] - BA[i] / 2) if i < n - 1 else 0); outer.append(v)
    st = [0.0]
    for i in range(n): st.append(st[-1] + outer[i] * max(cs[i], 0))
    def seg(u): return max(0, min(n - 1, next((i for i in range(n) if u <= ps[i + 1] + 1e-6), n - 1)))
    def mp(u):
        i = seg(u); d0 = (u - ps[i]) + ((OS[i - 1] - BA[i - 1] / 2) if i > 0 else 0)
        return st[i] + max(0.0, min(outer[i], d0)) * max(cs[i], 0)
    for x, y, r in circles:
        if cs[seg(x if ax == 0 else y)] < 0.5: return None
    def mpt(p): return (mp(p[0]), p[1]) if ax == 0 else (p[0], mp(p[1]))
    from shapely.ops import unary_union
    def mring(rg): return [mpt(p) for p in list(rg.coords)[:-1]]
    try:
        g = Polygon(mring(poly.exterior), [mring(r) for r in poly.interiors]).buffer(0)
        if g.geom_type == 'MultiPolygon': g = max(g.geoms, key=lambda q: q.area)
    except Exception: return None
    hs = [(*mpt((x, y)), r) for x, y, r in circles]
    lines = [st[i] for i in range(1, n) if abs(degs[i - 1]) < 179.5]   # 折弯处(两段交界的虚拟尖角)在正视图上的位置
    return g, hs, lines, ax, dict(pos=[p for _, p, _ in bends], L=L, degs=list(degs), ref=ref, cs=cs)

def plate_drawing(dxf_in, out_base, info, sel=None):
    """sel：None=一张图标全部；'A'=外形/开口/折弯尺寸；'B'=圆孔孔位(RJ 12-09：尺寸交错压字 → 分两张图，一张标一类)"""
    cad_only = info.get('_cad_only', False)
    poly, circles, bends, W, H, rot = prep_plate(dxf_in, info)
    t = info.get('t') or 0; bent = bool(bends)
    if info.get('exact'):                                               # 轮廓来自精确数据：圆弧半径、倒角照实标，不按外形拟合
        X = info['exact']; tr = (lambda p: (p[1], round(H - p[0], 2))) if rot else (lambda p: p)
        ring = [tr(p) for p in X['ring']]; arcs = [([tr(p) for p in ps], tr(m), R) for ps, m, R in X['arcs']]
        chamf = [(tr(a), tr(b), c if not rot or not isinstance(c, tuple) else c[::-1]) for a, b, c in X['chamf']]; slopes = [(tr(a), tr(b)) for a, b in X['slopes']]
        virt = [tr(p) for p in X['virt']]; arc_pts = set(p for ps, _, _ in arcs for p in ps)
    else: ring, arcs, arc_pts, chamf, slopes, virt = outline_feats(poly)
    info['_drawn'] = (poly, circles)
    if info.get('r3d'):                                                 # 有三维：圆角 R 用三维实测值(投影外形拟合会偏)
        arcs = [(ps, m, min(info['r3d'], key=lambda r_: abs(r_ - R))) if abs(min(info['r3d'], key=lambda r_: abs(r_ - R)) - R) <= 0.2 * R + 1 else (ps, m, R) for ps, m, R in arcs]
    notes = list(STD['tech_plate']); notes_extra = list(info.get('notes_extra') or [])
    chamf_pts = set(p for a, b, _ in chamf for p in (a, b))
    out_pts = [p for p in ring if p not in arc_pts and p not in chamf_pts] + virt
    for a, b in slopes: out_pts += [p for p in (a, b) if p not in arc_pts]
    for ps_, m_, R_ in arcs:                                            # 边上的半圆/圆弧缺口：标圆心位置(工程师/审查 12-09：缺口只有 R 没有位置)
        if len(ps_) >= 3 and R_ >= 3:
            cc_ = circ3(ps_[0], ps_[len(ps_) // 2], ps_[-1])
            if cc_ and poly.buffer(-0.3).contains(Point(cc_[0], cc_[1])) is False and math.dist(ps_[0], ps_[-1]) > 1.6 * R_:
                out_pts.append((snap(cc_[0]), snap(cc_[1])))
    out_pts = list(set(out_pts))
    ext_ = list(poly.exterior.coords)[:-1]; rnd = None                  # 圆形件(工程师 12-09)：外形标直径，孔按圆心标位置关系，不标横纵坐标
    if len(ext_) >= 16:
        cx_, cy_ = poly.centroid.x, poly.centroid.y; ds_ = [math.hypot(x - cx_, y - cy_) for x, y in ext_]; Rm_ = sum(ds_) / len(ds_)
        if max(abs(d_ - Rm_) for d_ in ds_) < max(0.6, 0.004 * Rm_) and abs(Polygon(ext_).area / (math.pi * Rm_ ** 2) - 1) < 0.03: rnd = (cx_, cy_, Rm_); out_pts = []   # 面积也要像圆(四角都是 R 的矩形板四角点也等距，工程师 12-09 误判)
    # ---------- 孔 ----------
    groups = hole_groups(circles); hole_lab = []; table = []; arrays = []; pcds = []; feat_pts = []; pat = []; taps = []; local = []; cand_local = []; grp_pts = {}; featA = []; flset = set()
    for d, pts in groups:
        n = len(pts); tol = STD['hole_tol']['tube'] if n >= STD['tube_holes_min'] else STD['hole_tol']['default']
        lab = ('%d-Ø%s' % (n, fmt(d)) if n > 1 else 'Ø%s' % fmt(d)) + (' ' + tol if tol else '')
        tp = info.get('tap')
        if tp and abs(TAPDRILL.get(tp, -9) - d) < 0.3:                     # 螺纹孔：标 n-M10，画 3/4 细实线大径圆
            lab = ('%d-%s' % (n, tp) if n > 1 else tp) + ' 通'; taps.append((float(tp[1:]), pts))
        pc = pcd_of(pts)
        if pc:
            cx, cy, R = pc; pcds.append((cx, cy, R, d, pts)); feat_pts.append((cx, cy))
            lab = '%d-Ø%s%s 均布' % (n, fmt(d), (' ' + tol) if tol else '')
            hole_lab.append((max(pts, key=lambda p: p[0] + p[1]), d, lab)); grp_pts[lab] = pts; continue
        xsg = cluster([p[0] for p in pts]); ysg = cluster([p[1] for p in pts])
        rx = runs(xsg) if len(xsg) >= 3 else None; ry = runs(ysg) if len(ysg) >= 3 else None
        if n >= 6 and (rx or ry) and len(xsg) * len(ysg) <= n * 1.6:
            short = short_rows(pts,xsg,ysg) if rx and ry else None
            col = xsg[-2] if short else xsg[-1]
            if short:
                # 最外列在缺口处不连续。全高取相邻实孔列，另标短排的真实跨度。
                span = xsg[-2]-xsg[1]
                pat.append(('b',xsg[1],xsg[-2],ysg[short[0]],
                            '%d×%s=%s' % (len(xsg)-3,fmt(rx[1]),fmt(span))))
                notes_extra.append('从下向上第 %d 至 %d 排各 %d 孔，两端各让一孔，其余各 %d 孔。' %
                                   (short[0]+1,short[-1]+1,len(xsg)-2,len(xsg)))
            if rx: pat.append(('t', xsg[0], xsg[-1], max(ysg), '%d×%s=%s' % (rx[2] - 1, fmt(rx[1]), fmt(xsg[-1] - xsg[0])))); feat_pts += [(xsg[0], max(ysg)), (xsg[-1], max(ysg))]
            else: feat_pts += [(x, min(ysg)) for x in xsg]
            if ry: pat.append(('r', ysg[0], ysg[-1], col, '%d×%s=%s' % (ry[2] - 1, fmt(ry[1]), fmt(ysg[-1] - ysg[0])))); feat_pts += [(col, ysg[0]), (col, ysg[-1])]
            else: feat_pts += [(min(xsg), y) for y in ysg]
        elif len(xsg) + len(ysg) > 36:
            st_ = stagger(pts)
            if st_:                                                     # 孔阵(工程师 12-09)：第一排第一个孔到外边 + 相邻孔距 + 第二排首孔相对位置 + 排数/每排个数，不出坐标表
                st_['box'] = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)); feat_pts += [st_['h1'], (st_['box'][0], st_['box'][1])]; arrays.append(st_)
                notes_extra.append('%d-Ø%s 孔阵：%s共 %d 排，%s；排内孔距 %s，排距 %s；第一排第一个孔位置见尺寸，孔距见放大图' % (
                    n, fmt(d), '交错排列，' if st_['stag'] else '', st_['R'], ('单数排 %d 个、双数排 %d 个' % st_['counts']) if st_['counts'][0] != st_['counts'][1] else ('每排 %d 个' % st_['counts'][0]), fmt(st_['p']), fmt(st_['py'])))
            else: table += [(x, y, d) for x, y in pts]
        elif n <= 24: cand_local += pts                                   # 零散孔：后面按远近成组
        else: feat_pts += pts
        hole_lab.append((max(pts, key=lambda p: p[0] + p[1]), d, lab)); grp_pts[lab] = pts
    for it in poly.interiors:
        a0, b0, a1, b1 = Polygon(it).bounds
        cs4 = [(a0, b0), (a1, b0), (a0, b1), (a1, b1)]
        local.append(('rect', None, cs4)); cand_local += [(a0, b0), (a1, b1)]       # 工程师 12-08：内矩形孔先标长宽，再就近一边到外边
    # 工程师 12-08：一组孔(就近成组，不分孔径)只标一个孔到外边的距离，其余孔标孔到孔
    Tg = max(80.0, 0.08 * max(W, H)); cl_ = []
    for p in sorted(set(cand_local)):
        hit = [c for c in cl_ if any(math.dist(p, q) <= Tg for q in c)]
        merged = [p] + [q for c in hit for q in c]
        cl_ = [c for c in cl_ if c not in hit] + [merged]
    rect_corner = {}
    for kind_, _, cs4_ in local:
        if kind_ == 'rect':
            for p in (cs4_[0], cs4_[3]): rect_corner[p] = cs4_
    for c in cl_:
        if len(c) == 1 and c[0] not in rect_corner: feat_pts += c; continue
        rc_ = [p for p in c if p in rect_corner]; hs_ = [p for p in c if p not in rect_corner]
        if rc_:
            # 工程师 12-08：矩形方孔 + 外圈法兰孔：矩形孔标长宽 + 一角到外边；法兰孔标相邻孔距(横竖各一)；再找一个孔标到矩形孔两边
            cs4_ = rect_corner[rc_[0]]; corners = cs4_
            ref = min(corners, key=lambda p: min(p[0], W - p[0]) + min(p[1], H - p[1])); feat_pts.append(ref); featA.append(ref)
            (ra0, rb0), (ra1, rb1) = cs4_[0], cs4_[3]; band = max(25.0, 0.2 * max(ra1 - ra0, rb1 - rb0))
            dr = lambda p: math.hypot(max(ra0 - p[0], 0, p[0] - ra1), max(rb0 - p[1], 0, p[1] - rb1))
            fl = [p for p in hs_ if dr(p) <= band]; rest = [p for p in hs_ if dr(p) > band]   # 只有贴着方孔一圈的才算法兰孔
            if fl: local.append(('rect_holes', ref, fl)); flset.update(fl)
            sub = []
            for p in sorted(rest):
                hit = [c2 for c2 in sub if any(math.dist(p, q) <= Tg for q in c2)]
                sub = [c2 for c2 in sub if c2 not in hit] + [[p] + [q for c2 in hit for q in c2]]
            for c2 in sub:
                r2 = min(c2, key=lambda p: min(p[0], W - p[0]) + min(p[1], H - p[1])); feat_pts.append(r2)
                if len(c2) > 1: local.append(('holes', r2, c2))
        else:
            ref = min(c, key=lambda p: min(p[0], W - p[0]) + min(p[1], H - p[1]))
            feat_pts.append(ref); local.append(('holes', ref, c))
    pj = info.get('_proj')
    if sel is None and bent and not pj and info.get('bend_sheets', True) and not (info.get('split_dims') and not info.get('solid')):   # 工程师 12-09：后期所有折弯件先出折弯图(正视+侧视，孔位在折弯图上)，再出展开图(只标外形和折弯线位置)
        R0 = info.get('bend_r') or STD['bend_r'].get(fmt(t)) or (t + 1)
        pr = None; g3 = None; r3d = None
        if info.get('solid'):
            try:
                import solid3d as S3, proj3d as PJ3
                s3 = S3.part_solid(*info['solid'])
                if s3 is not None:
                    s3, nb3 = S3.bent_frame(s3)
                    ch = S3.profile_chain(*S3.profile(s3)[1:3]) if nb3 else None
                    if ch:
                        s3 = S3.level(s3, ch); ch = S3.profile_chain(*S3.profile(s3)[1:3]) or ch   # 主面(最长段)放平(审查 12-09：1.17 歪 3°、0652 1.6 歪 6°)
                        fe_ = info.get('flange_ext')                            # 客户批准的端头翻边加长(技术问题追踪表，如 15→20)：改三维实体本身，视图/尺寸全部跟着变
                        if fe_:
                            s3x, n_ = S3.extend_end_flanges(s3, ch, fe_['from'], fe_['to'])
                            chx = S3.profile_chain(*S3.profile(s3x)[1:3]) if n_ > 0 else None
                            if chx: s3, ch = s3x, chx
                            else: print('翻边加长失败(三维)', info.get('solid'), n_)
                        vu = sum(1 if (d_ or 0) > 0 else -1 for _, _, d_ in bends)      # 展开图多数折弯写“上”：截面翻边也朝上画(两张图方向一致)
                        if ch and vu and (S3.flanges_up(ch) > 0) != (vu > 0) and S3.flanges_up(ch) != 0:
                            s3 = S3.flip_z(s3); ch = S3.profile_chain(*S3.profile(s3)[1:3]) or ch
                        U, holes3, hv3 = S3.main_view(s3); ph3 = S3.profile(s3)[0]
                        U = U.simplify(1.0)                                    # 折弯切线和 R 弧相交处的投影小台阶(≤1)不当特征
                        from shapely.geometry import Polygon as _P, Point as _Pt
                        keep_int = [r_ for r_ in U.interiors if not any(_Pt(hx, hy).within(_P(r_)) and abs(_P(r_).area - math.pi * hr * hr) < 0.15 * math.pi * hr * hr for hx, hy, hr in holes3)]
                        g = _P(U.exterior.coords, [r_.coords for r_ in keep_int])
                        segs3 = [pl_ for pl_ in hv3['smooth'] if math.dist(pl_[0], pl_[-1]) > 5]
                        # 厂里样图(工程师 12-10)：正视图折弯线水平，侧视图放右边(和正视图等高对齐)，俯视图放下边(等宽对齐)，同一比例
                        Wx = U.bounds[2]; sg3 = 1 if S3.flanges_up(ch) >= 0 else -1
                        def rot_(x_, y_): return (y_, Wx - x_)                  # 正视图：(X,Y) → (Y, Wx-X)，折弯线变水平
                        from shapely.affinity import affine_transform as _aff
                        g = _aff(g, [0, 1, -1, 0, 0, Wx]); holes3 = [(*rot_(hx, hy), hr) for hx, hy, hr in holes3]
                        segs3 = [[rot_(*q_) for q_ in pl_] for pl_ in segs3]
                        side3 = dict(chain=[(sg3 * z_, Wx - x_) for x_, z_ in ch['chain']], lines=[[(sg3 * z_, Wx - x_) for x_, z_ in pl_] for pl_ in ph3['vis']])
                        tv = PJ3.hlr(s3, (-1, 0, 0), (0, 0, 1))                 # 俯视图：从 X 小的一端(正视图上方)往下看；二维 x = -Y、y = Z
                        top3 = [[(-x_, -sg3 * y_) for x_, y_ in pl_] for pl_ in tv['vis']]
                        tholes = []                                             # 轴线沿 X 的整圆孔 = 在俯视图上看得到的翻边孔
                        for c_ in S3._cyls(s3):
                            if abs(c_['d'][0]) > 0.999 and c_['sweep'] > 2 * math.pi - 0.05:
                                k_ = (round(c_['p'][1], 1), round(-sg3 * c_['p'][2], 1), round(c_['r'], 2))
                                tholes.append(k_)  # retain independent holes on opposite flanges even when projections coincide
                        pr = (g, holes3, [], 0, dict(pos=[], L=0, degs=ch['degs'], ref=0, cs=[]))
                        g3 = dict(outer=ch['outer'], degs=ch['degs'], R=ch['rin'], t=ch['t'], chain=side3['chain'], dirs=[(sg3*z,-x) for x,z in ch['dirs']], lines=side3['lines'], segs=segs3, top=top3, tholes=tholes, ylen=g.bounds[2],
                                  zext=max(abs(q_[0]) for pl_ in side3['lines'] for q_ in pl_))
                        R0 = ch['rin']
                        r3d = sorted(set(round(c['r'], 1) for c in S3._cyls(s3) if abs(c['d'][2]) > 0.999 and c['sweep'] < 2 * math.pi - 0.05))   # 外形圆角 R：三维圆柱面实测值
            except Exception as e: print('三维投影失败，退回展开推算', info.get('solid'), repr(e)[:120])
        if pr is None: pr = formed_proj(poly, circles, bends, t, R0, [d for _, _, d in bends])
        if pr:
            import fitz
            g, hs, lines, ax_, prof = pr
            from cut_scale import new_cut_drawing
            d_ = new_cut_drawing(); ms_ = d_.modelspace(); d_.layers.add('CUT')
            for rg in [g.exterior] + list(g.interiors): ms_.add_lwpolyline([(x, y) for x, y in list(rg.coords)[:-1]], close=True, dxfattribs={'layer': 'CUT'})
            for x, y, r in hs: ms_.add_circle((x, y), r, dxfattribs={'layer': 'CUT'})
            tmp = out_base + '_成形.dxf'; d_.saveas(tmp)
            gw, gh = g.bounds[2] - g.bounds[0], g.bounds[3] - g.bounds[1]
            if g3 and len(g3['degs']) == len(bends):                     # 展开图折弯角用三维实测值(旧数据 53.2/36.8 vs 三维 52/38)
                d0s = [abs(d0 or 0) for _, _, d0 in bends]; f3 = [abs(d) for d in g3['degs']]
                o3 = f3 if sum(abs(a - b) for a, b in zip(f3, d0s)) <= sum(abs(a - b) for a, b in zip(f3[::-1], d0s)) else f3[::-1]   # 三维截面和展开图方向可能相反：按角度大小配对
                try:                                                    # 更可靠：按三维截面推算的展开折弯线位置配对(两端都是 90° 时角度配不出方向)
                    th_ = [math.radians(a) for a in f3]; R_, t_ = g3['R'], g3['t']; o_ = g3['outer']
                    OS_ = [(R_ + t_) * math.tan(a / 2) for a in th_]; BA_ = [a * (R_ + K_FACTOR * t_) for a in th_]
                    exp_ = []; c_ = 0
                    for i_ in range(len(th_)):
                        c_ += (o_[0] - OS_[0] + BA_[0] / 2) if i_ == 0 else (BA_[i_ - 1] / 2 + o_[i_] - OS_[i_ - 1] - OS_[i_] + BA_[i_] / 2)
                        exp_.append(c_)
                    bx_ = poly.bounds; lo_, ext_ = (bx_[1], bx_[3] - bx_[1]) if bends[0][0] == 'h' else (bx_[0], bx_[2] - bx_[0])
                    P_ = [p_ - lo_ for _, p_, _ in bends]
                    ef = sum(abs(a - b) for a, b in zip(exp_, P_)); er = sum(abs(a - b) for a, b in zip([ext_ - x for x in exp_][::-1], P_))
                    if min(ef, er) < 3 * len(P_) and abs(ef - er) > 2: o3 = f3 if ef < er else f3[::-1]
                except Exception as e_: print('折弯线配对按位置失败', repr(e_)[:80])
                fd_ = [a * (1 if (d0 or 1) > 0 else -1) for a, (_, _, d0) in zip(o3, bends)]
                info = dict(info, fold=dict(info.get('fold') or {}, deg=fd_))
            iA = dict(info, r3d=(r3d if g3 else None), sheets=2, sheet_no=1, _proj=dict(lines=lines, ax=ax_, prof=prof, src=dxf_in, gw=gw, gh=gh, R=R0, g3=g3), split_dims=False, norot=bool(g3))
            try:
                S_ = plate_drawing(tmp, out_base, iA)
                plate_drawing(dxf_in, out_base + '_展开', dict(info, sheets=2, sheet_no=2, min_S=S_, bend_r=(R0 if g3 else info.get('bend_r'))), sel='U')   # 展开图比例不大于折弯图(工程师 12-09)
            finally:
                if os.path.exists(tmp): os.remove(tmp)
            d1 = fitz.open(out_base + '.pdf'); d2 = fitz.open(out_base + '_展开.pdf'); d1.insert_pdf(d2); d1.save(out_base + '.tmp.pdf'); d1.close(); d2.close()
            os.replace(out_base + '.tmp.pdf', out_base + '.pdf'); os.remove(out_base + '_展开.pdf')
            info['size'] = iA.get('size'); info['split'] = True
            return S_
    if sel is None:                                                     # 尺寸多、两类交错：分两张(第1张外形/开口/折弯，第2张孔位)
        nB = sum(1 for k_ in local if k_[0] == 'holes') + len(pat) + len(pcds) + bool(table) + len(arrays)
        nA = len(poly.interiors) + len(bends) + (len(out_pts) > 10)
        nO = len(poly.interiors) + len(bends); nh_ = len(circles)
        sp = info.get('split_dims'); sp = ((nB >= 2 and nO >= 1 and nh_ >= 8) or (nB >= 4 and nh_ >= 16)) if sp is None else sp   # 只在尺寸多、两类会交错时分张
        if sp and 0 < len(circles) <= 156:
            import fitz
            iA = dict(info, sheets=3, sheet_no=1); S_ = plate_drawing(dxf_in, out_base, iA, sel='A')
            plate_drawing(dxf_in, out_base + '_孔位', dict(info, sheets=3, sheet_no=2), sel='B')
            try: coord_sheet(poly, circles, W, H, dict(info), out_base + '_坐标')     # 第3张：孔位坐标图(RJ 12-12)
            except Exception as e_: print('孔位坐标图失败', repr(e_)[:120])
            d1 = fitz.open(out_base + '.pdf'); d2 = fitz.open(out_base + '_孔位.pdf'); d1.insert_pdf(d2); d1.save(out_base + '.tmp.pdf'); d1.close(); d2.close()
            os.replace(out_base + '.tmp.pdf', out_base + '.pdf'); os.remove(out_base + '_孔位.pdf')
            info['size'] = iA.get('size'); info['split'] = True
            return S_
    elif sel == 'U':                                                    # 展开图：只标外形、开口和折弯线位置；孔照画(下料要切)，孔位见第1张折弯图
        local = [l for l in local if l[0] != 'holes']; pat = []; table = []; arrays = []; hole_lab = []; pcds_u = pcds; pcds = []; taps = []
        notes = []; notes_extra = ['本张为展开图(下料用)：只标外形和折弯线位置；孔位、孔径和技术要求见第1张折弯图']
    elif sel == 'A':
        local = [l for l in local if l[0] != 'holes']; pat = []; table = []; arrays = []
        hole_lab = [(max([p for p in grp_pts.get(l, [at]) if p in flset] or [at], key=lambda p: p[0] + p[1]), d, re.sub(r'^\d+-', '%d-' % sum(1 for p in grp_pts.get(l, []) if p in flset), l) if sum(1 for p in grp_pts.get(l, []) if p in flset) > 1 else re.sub(r'^\d+-', '', l)) for at, d, l in hole_lab if any(p in flset for p in grp_pts.get(l, []))]   # 第1张只引方孔法兰孔：数量按法兰孔数(12-12：23-Ø10.5 应为 10-Ø10.5)
        notes_extra.append('其余圆孔的位置尺寸、孔径见第2张(孔位图，链式尺寸)和第3张(孔位坐标图，坐标表)'); info['_holes_rest'] = sum(1 for x_, y_, r_ in circles if (x_, y_) not in flset)
    else:
        # 孔位图(RJ 12-12)：选一条定位边(横、竖各一)，孔先标到定位边，其余标孔到孔(链式)，减少重叠；孔径按就近成组分别引出
        local = []; pat = []
        hp_ = [(x, y, r) for x, y, r in circles if (x, y) not in flset]
        cl2 = []
        for d0 in sorted(set(round(2 * r, 2) for _, _, r in hp_)):        # 同孔径就近成组；成组距离随孔间距放大(12-12：孔距 166 的一圈孔不要每个孔单独引一次)
            hd_ = [h for h in hp_ if abs(2 * h[2] - d0) < 0.01]
            nn_ = sorted(min(math.dist(h[:2], q[:2]) for q in hd_ if q is not h) for h in hd_) if len(hd_) > 1 else [0]
            Tl = max(Tg, 2.2 * nn_[len(nn_) // 2]); cd_ = []
            for x, y, r in sorted(hd_):
                hit = [c for c in cd_ if any(math.dist((x, y), (q[0], q[1])) <= Tl for q in c)]
                cd_ = [c for c in cd_ if c not in hit] + [[(x, y, r)] + [q for c in hit for q in c]]
            cl2 += cd_
        hole_lab = []
        for c in cl2:
            byd = collections.defaultdict(list)
            for x, y, r in c: byd[round(2 * r, 2)].append((x, y))
            for d, pts in byd.items():
                tol = STD['hole_tol']['default']; n = len(pts)
                hole_lab.append((max(pts, key=lambda p: p[0] + p[1]), d, ('%d-Ø%s' % (n, fmt(d)) if n > 1 else 'Ø%s' % fmt(d)) + (' ' + tol if tol else '')))
        info['_bdatum'] = hp_
        notes = []; notes_extra = ['本张为孔位图：只标圆孔位置和孔径；孔位从定位边(%s)起标，其余为孔到孔；外形、开口、折弯尺寸及技术要求见第1张']
    keep = feature_xs(poly, circles, bends, ring, arc_pts, chamf)
    side_v = t > 0 and not bent and sel != 'B' and not pj
    R_in = info.get('bend_r') or STD['bend_r'].get(fmt(t)) or (t + 1)   # 折弯内 R 以原图/客户三维为准(工程师 12-09)，没有才按板厚表
    vx_ = [(round(a, 1), round(b, 1)) for a, b in ring]; cs_ = [(round(x, 1), round(y, 1)) for x, y, r in circles]
    def mirr(pts, f): return not pts or sum(any(abs(f(p)[0] - q[0]) < 1.5 and abs(f(p)[1] - q[1]) < 1.5 for q in pts) for p in pts) >= 0.9 * len(pts)
    symx = mirr(vx_, lambda p: (W - p[0], p[1])) and mirr(cs_, lambda p: (W - p[0], p[1]))
    symy = mirr(vx_, lambda p: (p[0], H - p[1])) and mirr(cs_, lambda p: (p[0], H - p[1]))
    rh_refs_ = [r_ for k_, r_, _ in local if k_ == 'rect_holes' and r_]
    edge_rect = [e for e in local if e[0] == 'rect' and not any(r_ in e[2] for r_ in rh_refs_)]   # 单独方孔：长宽放进外边尺寸链最里层(工程师 12-09：给 445 留出位置，外面的尺寸往外挪)
    def build(det_excl, det_dims=None):
        D = DimSet(); xs = dict(b={}, t={}); ys = dict(l={}, r={})
        for _, _, cs4 in edge_rect:
            ra0, rb0 = min(q[0] for q in cs4), min(q[1] for q in cs4); ra1, rb1 = max(q[0] for q in cs4), max(q[1] for q in cs4)
            sl = 'l' if ra0 <= W - ra1 else 'r'; sb = 'b' if rb0 <= H - rb1 else 't'
            D.add(sl, rb0, rb1, ra0 if sl == 'l' else ra1, ra0 if sl == 'l' else ra1, prio=-1); D.add(sb, ra0, ra1, rb0 if sb == 'b' else rb1, rb0 if sb == 'b' else rb1, prio=-1)
        if sel == 'B' and info.get('_bdatum'):                          # 孔位图：定位边链式(见上)
            hp_ = info['_bdatum']; mx = sorted(p[0] for p in hp_)[len(hp_) // 2]; my = sorted(p[1] for p in hp_)[len(hp_) // 2]
            sx = 'b' if my < H / 2 else 't'; sy = 'l' if mx < W / 2 else 'r'; x0 = 0.0 if mx < W / 2 else W; y0 = 0.0 if my < H / 2 else H
            kx = cluster([p[0] for p in hp_], 0.5); ky = cluster([p[1] for p in hp_], 0.5)
            fx = {k: (min if sx == 'b' else max)((p for p in hp_ if abs(p[0] - k) < 0.6), key=lambda p: p[1])[1] for k in kx}
            fy = {k: (min if sy == 'l' else max)((p for p in hp_ if abs(p[1] - k) < 0.6), key=lambda p: p[0])[0] for k in ky}
            fx[x0] = None; fy[y0] = None
            D.chain(sx, sorted(set([x0] + kx)), fx, W); D.chain(sy, sorted(set([y0] + ky)), fy, H)
            D.add('b' if sx == 't' else 't', 0, W, 0.0 if sx == 't' else H, 0.0 if sx == 't' else H, prio=3); D.add('l' if sy == 'r' else 'r', 0, H, 0.0 if sy == 'r' else W, 0.0 if sy == 'r' else W, prio=3)
            info['_bdesc'] = '%s边、%s边' % ('左' if x0 == 0 else '右', '下' if y0 == 0 else '上')
            return D
        for side, a, b, f, txt in pat: D.add(side, a, b, f, f, txt, prio=1)      # 孔阵 n×p 先占位，链式里同一段不再重复
        for st_ in (arrays if sel not in ('A', 'U') else []):          # 孔阵开孔范围(RJ 12-12：重标开孔范围)：最外孔心之间的总宽、总高(定位边到首孔见链式尺寸)
            bx0, by0, bx1, by1 = st_['box']; nx_ = max(st_['counts']) - 1
            D.add('t', bx0, bx1, by1, by1, '%d×%s=%s' % (nx_, fmt(st_['p']), fmt(round(nx_ * st_['p'], 1))) if abs(nx_ * st_['p'] - (bx1 - bx0)) < 0.6 else None, prio=2)
            D.add('r', by0, by1, bx1, bx1, '%d×%s=%s' % (st_['R'] - 1, fmt(st_['py']), fmt(round((st_['R'] - 1) * st_['py'], 1))) if abs((st_['R'] - 1) * st_['py'] - (by1 - by0)) < 0.6 else None, prio=2)
            D.add('l', 0.0, by0, None, bx0, prio=-1); D.add('b', 0.0, bx0, None, by0, prio=-1)     # 定位边(左、下)到首孔
        for c_ in (det_dims or []):                                     # 侧边缺口(放大图节点)：缺口下沿直接标到下边定位边(RJ 12-12：缺口离定位边的距离)
            g_ = c_[0]; xs_ = [p[0] for p in g_]; ys_ = [p[1] for p in g_]
            if (min(xs_) < 0.5 or max(xs_) > W - 0.5) and min(ys_) > 0.5 and max(ys_) < H - 0.5:
                sd_ = 'l' if min(xs_) < 0.5 else 'r'; D.add(sd_, 0.0, min(ys_), None, 0.0 if sd_ == 'l' else W, prio=-1)
        if sel not in ('A', 'U'):                                       # 分布圆/大孔圆心：直接标到定位边(左边、下边)(RJ 12-12：Ø850 中心离定位边的距离)
            for cx_, cy_, R_, d_, pts_ in pcds:
                D.add('l', 0.0, cy_, None, cx_, prio=-1); D.add('b', 0.0, cx_, None, cy_, prio=-1)
        FP0 = [p for p in out_pts if p not in det_excl]
        if rnd: feat_ok = lambda p: math.hypot(p[0] - rnd[0], p[1] - rnd[1]) > 0.5   # 跟圆心同心的不再标到外边
        else: feat_ok = lambda p: True
        FP = (FP0 + [p for p in feat_pts if p in featA]) if sel in ('A', 'U') else ([p for p in feat_pts if p not in featA] if sel == 'B' else FP0 + feat_pts); FP = [p for p in FP if feat_ok(p)]; hx = []; hy = []
        if symx:                                                        # 对称件：成对的特征标“中心对中心”(跨中心线)，小的在里大的在外
            for x, y in FP:
                if abs(x - W / 2) < 0.6: hx.append(x); continue
                if 0.5 < x < W / 2 and any(abs(x2 - (W - x)) < 0.6 and abs(y2 - y) < 0.6 for x2, y2 in FP):
                    D.add('t' if y > H / 2 else 'b', x, W - x, y, y, prio=0); hx += [W - x]        # 左边那个仍进边链：孔到外边距离(工程师 12-08)
        if symy:
            for x, y in FP:
                if abs(y - H / 2) < 0.6: hy.append(y); continue
                if 0.5 < y < H / 2 and any(abs(y2 - (H - y)) < 0.6 and abs(x2 - x) < 0.6 for x2, y2 in FP):
                    D.add('r' if x > W / 2 else 'l', y, H - y, x, x, prio=0); hy += [H - y]
        for x, y in FP:
            if 0.5 < x < W - 0.5 and not any(abs(x - q) < 0.6 for q in hx): xs['b' if y < H / 2 else 't'][x] = y
            if 0.5 < y < H - 0.5 and not any(abs(y - q) < 0.6 for q in hy): ys['l' if x < W / 2 else 'r'][y] = x
        for k, p, d in bends:
            if sel == 'B': break
            if k == 'v': xs['t'][p] = H
            else: ys['r'][p] = W
        for side, dct, L_ in (('b', xs['b'], W), ('t', xs['t'], W), ('l', ys['l'], H), ('r', ys['r'], H)):
            if not dct: continue
            ks = cluster(list(dct.keys()), 0.6); dd = {k: dct[min(dct, key=lambda q: abs(q - k))] for k in ks}
            vals = sorted(set([0.0] + ks + ([L_] if side in 'bl' else [])))
            dd.setdefault(0.0, None)
            D.chain(side, vals, dd, L_)
        if not rnd: D.add('b', 0, W, 0.0, 0.0, prio=3); D.add('l', 0, H, 0.0, 0.0, prio=3)
        return D
    nh = notes_h(notes + notes_extra + ['折弯内圆角xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'] * bent + ['孔位表'] * bool(table) + ['旋转'] * rot)
    bot_y = max(66, 10 + nh)
    best = None; S_a3 = None; odets_by = {}; band_by = {}
    for size, (PW_, PH_) in (('A3', (420.0, 297.0)),):                 # 图纸统一 A3(RJ 12-09)；放不下就缩比例/断开/分张
        top_y = PH_ - 13; AH = top_y - bot_y; AW = PW_ - 36
        best = None; fb = None; want_band = (bent and sel not in ('B', 'U') and all(d is not None for _, _, d in bends)) or bool(pj and not pj.get('g3'))
        g3v = (pj or {}).get('g3')                                      # 三维三视图：右侧侧视图宽、下方俯视图高(随比例)
        for S in SCALES:
            if S < info.get('min_S', 0): continue
            if fb is not None and SCALES.index(S) > SCALES.index(fb[1]) + 1: break      # 折弯图优先放整条(工程师 12-09：折弯图要比展开图清楚)：展开图最多缩一档
            if size != 'A3' and S_a3 and S < SCALES[max(SCALES.index(S_a3) - 1, 0)]: continue   # 换大图幅只放大一档，不画得过大
            if H / S > AH - 20 or W / S > 3000: continue
            V = View(S)
            if W / S > AW - 54:
                if cad_only or site_rules.rule(os.path.basename(out_base), 'full_length_cad'):
                    continue  # CAD 主视图保留实长，不用断开长度配合 DIMLFAC
                V = View(S, find_breaks(keep, W, max(80 * S, 0.12 * W), S))
                if V.width(W) > AW - 54: continue
            dets = dense_clusters(out_pts, S, W, H) if len(out_pts) > 4 and sel != 'B' else []
            if os.environ.get('SXDBG') and S == 10: print('DBG', sel, bool(pj), W, H, sorted(out_pts), [(round(c[1]), round(c[2])) for c in dets], [(round(x,1),round(y,1)) for x,y in list(poly.exterior.coords)][:40])
            for st_ in (arrays if sel != 'A' else []):                  # 孔阵：首孔、相邻孔、第二排首孔 → 放大图标孔距/错位
                g_ = [st_['h1'], st_['h2'], st_['r2']]; xs_ = [q[0] for q in g_]; ys_ = [q[1] for q in g_]
                dets.append((g_, (min(xs_) + max(xs_)) / 2, (min(ys_) + max(ys_)) / 2, max(math.hypot(max(xs_) - min(xs_), max(ys_) - min(ys_)) * 0.9, 3 * st_['p'])))
            odets = []                                                   # 方孔+法兰孔在图上太小(<45mm)：局部放大图里标(工程师 12-09：个别需要局部放大)
            for e_ in (local if sel != 'B' else []):
                k_, ref_, fl_ = e_
                if k_ != 'rect_holes': continue
                c4_ = next((c4 for k4, _, c4 in local if k4 == 'rect' and ref_ in c4), ()); ps_ = list(fl_) + list(c4_)
                ext_ = max(max(p[0] for p in ps_) - min(p[0] for p in ps_), max(p[1] for p in ps_) - min(p[1] for p in ps_))
                if ext_ / S < 45 and len(fl_) >= 4: odets.append([e for e in local if e[0] == 'rect' and ref_ in e[2]] + [e_])
            odets_by[S] = odets
            excl = set(p for c in dets for p in c[0] if p not in (min(c[0]), min(c[0], key=lambda q: (q[1], q[0])))) - set(st_['h1'] for st_ in arrays)
            for c in dets:                                               # 对称处同：另一侧那个缺口的拐点也不进主视图尺寸链(12-12：1316、514.5 这类杂尺寸)
                if len(c) > 4:
                    excl |= set(p for p in out_pts if math.dist(p, (W - c[1], c[2])) < c[3] or math.dist(p, (c[1], H - c[2])) < c[3])
            D = build(excl, dets); dep = D.layout(V, W, H)
            lab_w = max([tw(l) + 10 for _, _, l in hole_lab] or [0])
            vw = dep['l'] + V.width(W) + dep['r'] + max(lab_w * 0.6, 8) + (6 + t / S + 12 if side_v else 0)
            vh = dep['b'] + H / S + dep['t'] + 12
            if g3v: vw += g3v['zext'] / S + 48; vh += g3v['zext'] / S + 26
            bsz = [(275, 125), (180, 110), (110, 78)] if len(bends) >= 4 else [(125, 88), (110, 78)]    # 多道弯先试大框(工程师 12-08：折弯后尺寸太密)
            big = (min(AW - vw - 6, 320), min(AH * 0.42, 190))                # 折弯图用空白处放大(工程师 12-08 晚：折弯成型图比例大一点)
            if big[0] > bsz[0][0] + 10 and big[1] > 95: bsz = [big] + bsz
            if want_band: bsz = [(0, 120), (0, 90), (0, 66)] + bsz   # 折弯图放展开图上方整条(高截面给高一点)(工程师 12-09：放在展开图上方或下方，展开图适当下移)
            if fb is not None: bsz = [(0, 120), (0, 90), (0, 66)]
            for bw_, bh_ in bsz:
                ann = []
                if want_band and bw_: ann.append(('bend', bw_, bh_))
                for c in dets: ann.append(('det', 64, 62))                      # 放大图之间留空(工程师 12-09：两个放大图挨太近容易读混)
                for c in odets_by.get(S, []): ann.append(('odet', 128, 118))    # 节点放大图格子放大(RJ 12-12：放大一点看得清楚)
                if table: ann.append(('table', 46 * min(3, (len(table) + 39) // 40), min(200, 12 + 3.4 * min(40, len(table)))))
                _, col_w, col_h = pack_cols(ann, AH); vh_ = vh + (0 if bw_ else bh_); band_by[S] = 0 if bw_ else bh_
                if vw + col_w <= AW and vh_ <= AH and col_h <= AH: best = (S, V, D, dep, vw, vh_, dets, ann, 'col'); break
                row_w = sum(a[1] for a in ann); row_h = max([a[2] for a in ann] or [0])
                if vw <= AW and vh_ + row_h <= AH and row_w <= AW: best = (S, V, D, dep, vw, vh_, dets, ann, 'row'); break
            if best and want_band and not band_by.get(S) and fb is None: fb = (best, S); best = None; continue
            if best: break
        if not best and fb: best = fb[0]; band_by[fb[1]] = 0
        if not best: continue
        if size == 'A3': S_a3 = best[0]
        D_ = best[2]; nlv = max([i['lv'] for i in D_.items] or [0]) + 1; nout = sum(1 for i in D_.items if i.get('loc')); crowd = nlv > 5 or nout > max(3, 0.3 * len(D_.items))
        break
    if not best:
        size, PW_, PH_ = 'A3', 420.0, 297.0; top_y = PH_ - 13; AH = top_y - bot_y; AW = PW_ - 36
        S = SCALES[-1]; V = View(S, () if cad_only else find_breaks(keep, W, 0.1 * W)); D = build(set()); dep = D.layout(V, W, H); best = (S, V, D, dep, 300, 200, [], [], 'col')
    S, V, D, dep, vw, vh, dets, ann, mode = best
    sh = Sheet(size); sh.cad_only = cad_only; pw = V.width(W); M = V.M; info['size'] = size
    col_w = pack_cols(ann, AH)[1] if mode == 'col' else 0; cpos = pack_cols(ann, AH)[0]
    row_h = max([a[2] for a in ann] or [0]) if mode == 'row' else 0
    free_w = AW - vw - col_w; free_h = AH - vh - row_h
    V.ox = 29 + dep['l'] + max(0, free_w) * 0.4
    V.oy = bot_y + row_h + dep['b'] + max(0, free_h) * 0.5 + ((g3v['zext'] / S + 26) if g3v else 0)   # 三维三视图：下面给俯视图留位
    top_lab = any(k == 'h' and (H - p) / S < 4.5 for k, p, _ in bends)       # 折弯线贴近上边：它的字在上边外，比例字再往上让(工程师 12-08 晚：字压字看不清)
    sh.text(('孔位图  ' if sel == 'B' else '展开图  ' if sel == 'U' else '折弯图(正视)  ' if pj else '') + sc_txt(S), V.ox + pw / 2, V.oy + H / S + dep['t'] + 4 + (4.5 if top_lab else 0) + (5 if (rnd or symx) else 0), h=3.5)   # 中心线伸出上边：比例字再往上(不压中心线)
    if band_by.get(S):                                                  # 折弯图：展开图正上方，宽度同展开图
        y0b = V.oy + H / S + dep['t'] + 9 + (4.5 if top_lab else 0)
        bx_b = (V.ox - dep['l'], y0b, V.ox + pw + dep['r'], y0b + band_by[S] - 3)
        if pj: bend_view(sh, pj['prof']['pos'], pj['prof']['L'], t, pj['prof']['degs'], pj['R'], bx_b, title='侧视图(截面)', geo3d=pj.get('g3'))
        else: bend_view(sh, [p for _, p, _ in bends], W if bends[0][0] == 'v' else H, t, [d for _, _, d in bends], R_in, bx_b)
    if g3v:                                                             # 侧视图：正视图右边，和正视图同比例、上下对齐；俯视图：正视图下边，左右对齐
        xs0 = V.ox + pw + dep['r'] + 14 + max([tw(l) + 10 for _, _, l in hole_lab] or [0]) * 0.3
        bend_view(sh, [], 0, t, g3v['degs'], pj['R'], (xs0, V.oy, xs0 + g3v['zext'] / S + 40, V.oy + H / S), title='侧视图', geo3d=g3v, fixed=(S, xs0, V.oy))
        yt0 = V.oy - dep['b'] - 12
        for pl_ in g3v['top']:
            sh.pl([(V.ox + V.u(x_), yt0 + y_ / S) for x_, y_ in pl_], layer='OUT')
        th_ = g3v.get('tholes') or []
        if th_:                                                         # 翻边孔：孔心到最近端面、到主面(俯视图上边)的距离，孔径引出(工程师 12-09：翻边上的孔要有位置)
            grp_ = collections.defaultdict(list)
            for y_, z_, r_ in th_: grp_[round(2 * r_, 1)].append((y_, z_))
            for d_, pts_ in grp_.items():
                uniq = sorted(set(pts_))
                for ii,(y_, z_) in enumerate(uniq):
                    c_ = (V.ox + V.u(y_), yt0 + z_ / S)
                    prev = uniq[ii-1][0] if ii and z_ == uniq[ii-1][1] else (0 if y_ < g3v['ylen']/2 else g3v['ylen'])
                    pe = (V.ox + V.u(prev), c_[1] if ii and z_ == uniq[ii-1][1] else yt0)
                    sh.dim(pe, c_, (pe[0], yt0 + 6), 0, fmt(abs(y_-prev)))
                    if not ii or z_ != uniq[ii-1][1]:
                        sh.dim((c_[0], yt0), c_, (c_[0] + 8, yt0), 90, fmt(abs(z_)))
                    sh.circle(c_, d_ / 2 / S); sh.line((c_[0] - d_ / S - 1, c_[1]), (c_[0] + d_ / S + 1, c_[1]), 'CENTER'); sh.line((c_[0], c_[1] - d_ / S - 1), (c_[0], c_[1] + d_ / S + 1), 'CENTER')
                hy_, hz_ = uniq[-1]; tol_ = STD['hole_tol']['default']
                sh.leader((V.ox + V.u(hy_) + d_ / 2 / S * 0.7, yt0 + hz_ / S + d_ / 2 / S * 0.7), ('%d-Ø%s' % (len(pts_), fmt(d_)) if len(pts_) > 1 else 'Ø%s' % fmt(d_)) + (' ' + tol_ if tol_ else ''))
        ybot_ = min([yt0 + y_ / S for pl_ in g3v['top'] for _, y_ in pl_] + [yt0 - 2])
        sh.text('俯视图  ' + sc_txt(S), V.ox + pw / 2, ybot_ - 6, h=3.5)
        sh.occ.add(V.ox, yt0 - g3v['zext'] / S - 2, V.ox + pw, yt0 + 1)
    # ---- 轮廓(断开处画波浪线) ----
    brk = V.br; edges = [0.0] + [v for ab in brk for v in ab] + [W]
    for a, b in zip(edges[0::2], edges[1::2]):
        pc = poly.intersection(box(a, -1, b, H + 1))
        for g in getattr(pc, 'geoms', [pc]):
            if g.geom_type != 'Polygon': continue
            for rg in [g.exterior] + list(g.interiors):
                cs = list(rg.coords)
                for p, q in zip(cs, cs[1:]):
                    if abs(p[0] - q[0]) < 1e-6 and ((abs(p[0] - a) < 1e-6 and a > 0) or (abs(p[0] - b) < 1e-6 and b < W)): continue
                    sh.line(M(*p), M(*q))
    for a, b in brk:
        for x in (a, b):
            ln = LineString([(x, -1), (x, H + 1)]).intersection(poly)
            for s_ in getattr(ln, 'geoms', [ln]):
                if s_.is_empty: continue
                yy = [c[1] for c in s_.coords]; sh.wave(M(x, 0)[0], M(0, min(yy))[1] - 1.5, M(0, max(yy))[1] + 1.5)
    sh.occ.add(V.ox, V.oy, V.ox + pw, V.oy + H / S); sh.occ.soft.add(len(sh.occ.r) - 1)    # 板内空白可放引出标注(不压图形时)
    for it_ in poly.interiors:
        a0, b0, a1, b1 = Polygon(it_).bounds; q0, q1 = M(a0, b0), M(a1, b1); sh.nogo.append((min(q0[0], q1[0]), min(q0[1], q1[1]), max(q0[0], q1[0]), max(q0[1], q1[1])))
    if info.get('mesh') and sel in (None, 'A') and not brk:          # 开口焊不锈钢网(RJ 12-13)：尺寸、孔标都放好后，在开口中间空白画一块网格示意 + 引出说明
        rg_ = max(poly.interiors, key=lambda r_: Polygon(r_).area, default=None)
        if rg_ is not None and Polygon(rg_).area > 0.05 * W * H:
            a0, b0, a1, b1 = Polygon(rg_).bounds; q0, q1 = M(a0, b0), M(a1, b1)
            info['_mesh_box'] = (min(q0[0], q1[0]), min(q0[1], q1[1]), max(q0[0], q1[0]), max(q0[1], q1[1]))
    for s_, d_ in dep.items():                                          # 尺寸区整块占住，引出标注放到尺寸外面
        if s_ == 'b': sh.occ.add(V.ox, V.oy - d_, V.ox + pw, V.oy)
        if s_ == 't': sh.occ.add(V.ox, V.oy + H / S, V.ox + pw, V.oy + H / S + d_)
        if s_ == 'l': sh.occ.add(V.ox - d_, V.oy, V.ox, V.oy + H / S)
        if s_ == 'r': sh.occ.add(V.ox + pw, V.oy, V.ox + pw + d_, V.oy + H / S)
    for x, y, r in circles:
        if any(a < x < b for a, b in brk): continue
        c = M(x, y); sh.circle(c, r / S)
        e = max(r / S + 1.5, 2.0); sh.line((c[0] - e, c[1]), (c[0] + e, c[1]), 'CENTER'); sh.line((c[0], c[1] - e), (c[0], c[1] + e), 'CENTER')   # 每个孔都画中心线(RJ 12-12)
    for D_, pts in taps:
        for x, y in pts:
            if any(a < x < b for a, b in brk): continue
            c = M(x, y); sh.m.add_arc(c, D_ / 2 / S, 0, 270, dxfattribs={'layer': 'THIN'})
    pitch_labels = []
    for cx, cy, R, d, pts in pcds:
        c = M(cx, cy); sh.circle(c, R / S, 'CENTER')
        if sel not in ('A', 'U'):
            # Anchor on the pitch circle between two holes, place text in free space after dimensions.
            angles = sorted(math.atan2(y-cy, x-cx) for x,y in pts)
            gaps = list(zip(angles, angles[1:]+[angles[0]+2*math.pi]))
            mid = sum(max(gaps,key=lambda ab: ab[1]-ab[0]))/2
            pitch_labels.append(((c[0]+R/S*math.cos(mid),c[1]+R/S*math.sin(mid)), 'PCD Ø%s' % fmt(2*R)))
        e = R / S + 3; sh.line((c[0] - e, c[1]), (c[0] + e, c[1]), 'CENTER'); sh.line((c[0], c[1] - e), (c[0], c[1] + e), 'CENTER')
    if not brk:
        vx = [(round(a, 1), round(b, 1)) for a, b in ring]
        if sum(any(abs((W - a) - c) < 1.5 and abs(b - d_) < 1.5 for c, d_ in vx) for a, b in vx) >= 0.9 * len(vx):
            sh.line(M(W / 2, -3 * S), M(W / 2, H + 3 * S), 'CENTER')
    if symy and not bends: sh.line((M(0, H / 2)[0] - 3, M(0, H / 2)[1]), (M(W, H / 2)[0] + 3, M(0, H / 2)[1]), 'CENTER')
    D.render(sh, V, W, H)
    if rnd:                                                              # 圆形外形：直径 + 十字中心线
        c_ = M(rnd[0], rnd[1]); sh.m.add_diameter_dim(center=c_, radius=rnd[2] / S, angle=135, text='Ø%s' % fmt(round(2 * rnd[2], 1)), dimstyle='SX', dxfattribs={'layer': 'DIM'}).render()
        e_ = rnd[2] / S + 3; sh.line((c_[0] - e_, c_[1]), (c_[0] + e_, c_[1]), 'CENTER'); sh.line((c_[0], c_[1] - e_), (c_[0], c_[1] + e_), 'CENTER')
    odets = odets_by.get(S, []) if ann and any(a[0] == 'odet' for a in ann) else []
    local_dims(sh, V, S, [e for e in local if not any(e is x for g in odets for x in g) and not any(e is x for x in edge_rect)], brk, (W, H), holes=list(circles))
    # ---- 板厚标记(放在件内空处) ----
    s_t = '(t=%s)' % fmt(t); wt = tw(s_t, 3) * S; ht = 3 * S
    for fx, fy in (() if rnd else ((0.97, 0.04), (0.5, 0.04), (0.97, 0.9), (0.04, 0.04), (0.5, 0.5))):   # 圆形件不写(板厚见侧视图)
        x1_ = W * fx; y1_ = H * fy; bx_ = box(x1_ - wt if fx > 0.6 else x1_, y1_, (x1_ if fx > 0.6 else x1_ + wt), y1_ + ht)
        if poly.buffer(-1 * S).contains(bx_) and not any(Point(x, y).buffer(r).intersects(bx_) for x, y, r in circles) and not any(a < bx_.bounds[2] and bx_.bounds[0] < b for a, b in brk):
            q = M(bx_.bounds[0], bx_.bounds[1]); sh.text(s_t, q[0], q[1], h=3, align='BOTTOM_LEFT'); break
    if side_v:
        x0 = V.ox + pw + dep['r'] + 16; y0 = V.oy; tt = t / S if cad_only or site_rules.rule(os.path.basename(out_base), 'full_length_cad') else max(t / S, 0.6)        # 侧视图离主视图远一点(工程师 12-09)
        sh.pl([(x0, y0), (x0 + tt, y0), (x0 + tt, y0 + H / S), (x0, y0 + H / S)], True)
        if tt > t / S: sh.shortened = True
        sh.dim((x0, y0 + H / S), (x0 + tt, y0 + H / S), (x0, y0 + H / S + 5), 0, fmt(t), (x0 + tt + 2 + tw(fmt(t)) / 2, y0 + H / S + 5.7 + TH / 2) if tt < 8 else None)
        sh.occ.add(x0 - 1, y0, x0 + tt + 1 + (tw(fmt(t)) + 3 if tt < 8 else 0), y0 + H / S + 9); sh.tocc.append((x0 - 1.5, y0, x0 + tt + 1.5, y0 + H / S))   # 引线不穿侧视图
    # ---- 折弯线 ----
    for k, p, d in bends:
        lab = ('%s %s° R%s' % ('上' if d > 0 else '下', fmt(abs(d)), fmt(R_in))) if d is not None else '折弯'
        L_ = W if k == 'h' else H
        fr = next((f for f in (0.3, 0.7, 0.2, 0.8, 0.4, 0.6, 0.1, 0.9, 0.5) if not any((abs(x - f * W) < r + 25 * S) if k == 'h' else (abs(y - f * H) < r + 25 * S) for x, y, r in circles) and not (k == 'h' and any(a - 25 * S < f * W < b + 25 * S for a, b in brk))), 0.5)
        if k == 'v':
            bl_ = LineString([(p, -2 * S), (p, H + 2 * S)]).intersection(poly.buffer(2 * S, join_style=2))   # 折弯线只画在材料上(开口、边缘缺口里没有材料)
            for g_ in getattr(bl_, 'geoms', [bl_]):
                if g_.geom_type == 'LineString' and g_.length > 0.1: sh.line(M(*g_.coords[0]), M(*g_.coords[-1]), 'BEND')
            q = M(p, H * fr)
            if sel != 'B': sh.text(lab, q[0] - 0.8, q[1], h=2.5, rot=90, align='BOTTOM_CENTER')
        else:
            bl_ = LineString([(-2 * S, p), (W + 2 * S, p)]).intersection(poly.buffer(2 * S, join_style=2))
            for g_ in getattr(bl_, 'geoms', [bl_]):
                if g_.geom_type == 'LineString' and g_.length > 0.1: sh.line(M(*g_.coords[0]), M(*g_.coords[-1]), 'BEND')
            q = M(W * fr, p)
            if sel != 'B': sh.text(lab, q[0], q[1] + 0.8, h=2.5, align='BOTTOM_CENTER')
    # ---- 圆角 / 倒角 / 斜边角度 ----
    rl = collections.defaultdict(list); rn = collections.Counter()
    if sel == 'B': arcs = []; chamf = []; slopes = []
    for ps, mid, R in arcs:
        rn[R] += 1                                                       # 数量按全件统计(工程师 12-08：R8 应为 8 个)
        if not any(math.dist(mid, (c[1], c[2])) < c[3] for c in dets) and not any(a < mid[0] < b for a, b in brk): rl[R].append(mid)
    for ps, mid, R in arcs:                                             # 这种 R 全落在放大图/断开处：主视图也要标一次(自检 C2：R 漏标)
        if R not in rl and not any(a < mid[0] < b for a, b in brk): rl[R].append(mid)
    for anchor, label in pitch_labels: sh.leader(anchor, label)
    for R, mids in rl.items(): sh.leader(M(*mids[0]), ('%d-R%s' % (rn[R], fmt(R))) if rn[R] > 1 else 'R%s' % fmt(R))
    cl = collections.defaultdict(list)
    for a, b, c in chamf: cl[c].append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    for c, mids in cl.items():
        lab = ('C%s' % fmt(c)) if not isinstance(c, tuple) else '%s×%s' % (fmt(c[0]), fmt(c[1]))
        lab = ('%d-%s' % (len(mids), lab)) if len(mids) > 1 else lab
        mids = [m for m in mids if not any(a < m[0] < b for a, b in brk)]
        if not mids: continue
        at = sh.leader(M(*mids[0]), lab)
        if at:
            for m in mids[1:]:
                q = M(*m)
                if math.dist(q, at) < 90 and sh.lead_ok([q, at]): sh.line(q, at, 'LEAD'); sh.arrow(q, at, layer='LEAD'); sh.lead_commit([q, at])
    seen = set()
    for a, b in slopes:
        c, o = (a, b) if a[1] >= b[1] else (b, a); L = math.dist(a, b)
        if L / S < 12 or any(x0 < (a[0] + b[0]) / 2 < x1 for x0, x1 in brk): continue
        ang = math.degrees(math.atan2(abs(b[1] - a[1]), abs(b[0] - a[0]))); key = round(min(ang, 90 - ang), 1)
        if key in seen or key < 1: continue                             # <1° 的斜边是投影/展开误差，不标 (0°)
        seen.add(key); u = ((o[0] - c[0]) / L, (o[1] - c[1]) / L); r = min(L * 0.5, 14 * S)
        ref = (1 if o[0] > c[0] else -1, 0) if ang <= 45 else (0, -1)
        v1, v2 = (u, ref) if ((math.degrees(math.atan2(ref[1], ref[0]) - math.atan2(u[1], u[0]))) % 360) <= 180 else (ref, u)
        p1 = (c[0] + v1[0] * r, c[1] + v1[1] * r); p2 = (c[0] + v2[0] * r, c[1] + v2[1] * r)
        mm = (v1[0] + v2[0], v1[1] + v2[1]); ml = math.hypot(*mm) or 1
        sh.adim(M(*c), M(*p1), M(*p2), M(c[0] + mm[0] / ml * r * 1.1, c[1] + mm[1] / ml * r * 1.1), '(<>)')
    for at, d, lab in hole_lab:
        if any(a < at[0] < b for a, b in brk): continue
        q = M(*at); r = d / 2 / S; sh.leader((q[0] + r * 0.7, q[1] + r * 0.7), lab, pref=[40, 60, 20])
    # ---- 附图：折弯图 / 局部放大 / 孔位表 ----
    if mode == 'col': cx0 = V.ox + pw + dep['r'] + (6 + t / S + 14 if side_v else 4) + max(0, free_w) * 0.2; cy = top_y
    else: cx0 = 29; cy = bot_y + row_h
    names = iter(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'])
    cx00, cy00 = cx0, cy
    for ia_, (kind, aw, ah) in enumerate(ann):
        if mode == 'col': box_ = (cx00 + cpos[ia_][0], cy00 - cpos[ia_][1] - ah, cx00 + cpos[ia_][0] + aw, cy00 - cpos[ia_][1])
        else: box_ = (cx0, cy - ah, cx0 + aw, cy); cx0 += aw
        if kind == 'bend':
            if pj: bend_view(sh, pj['prof']['pos'], pj['prof']['L'], t, pj['prof']['degs'], pj['R'], box_, title='侧视图(截面)', geo3d=pj.get('g3'))
            else:
                Lb = W if bends[0][0] == 'v' else H
                bend_view(sh, [p for _, p, _ in bends], Lb, t, [d for _, _, d in bends], R_in, box_)
        elif kind == 'table':
            per = 40; x0 = box_[0]; y0 = box_[3] - 6
            for c_ in range((min(len(table), 120) + per - 1) // per):
                xx = x0 + c_ * 46; sh.text('孔位表(原点=左下角)' if c_ == 0 else '', xx, y0 + 3, 3, align='MIDDLE_LEFT')
                for j, hdr in enumerate(['No.', 'X', 'Y', 'Ø']): sh.text(hdr, xx + [3, 13, 25, 37][j], y0 - 2, 2.2)
                sh.line((xx, y0), (xx + 44, y0), 'THIN'); sh.line((xx, y0 - 4), (xx + 44, y0 - 4), 'THIN')
                for i, (x, y, d) in enumerate(table[c_ * per:(c_ + 1) * per]):
                    for j, v in enumerate([str(c_ * per + i + 1), fmt(x), fmt(y), fmt(d)]): sh.text(v, xx + [3, 13, 25, 37][j], y0 - 6.5 - i * 3.4, 2.0)
    # 局部放大图按顺序画到预留格
    slots = []; oslots = []; cx0b = (V.ox + pw + dep['r'] + (6 + t / S + 14 if side_v else 4) + max(0, free_w) * 0.2) if mode == 'col' else 29; cyb = top_y if mode == 'col' else bot_y + row_h
    cx0b0, cyb0 = cx0b, cyb
    for ia_, (kind, aw, ah) in enumerate(ann):
        if mode == 'col': bx_ = (cx0b0 + cpos[ia_][0], cyb0 - cpos[ia_][1] - ah, cx0b0 + cpos[ia_][0] + aw, cyb0 - cpos[ia_][1])
        else: bx_ = (cx0b, cyb - ah, cx0b + aw, cyb); cx0b += aw
        if kind == 'det': slots.append(bx_)
        if kind == 'odet': oslots.append(bx_)
    for (c, bx_) in zip(dets, slots):
        nm = next(names); detail(sh, poly, circles, c, nm, (bx_[0] + 4, bx_[1] + 4, bx_[2] - 4, bx_[3] - 4), V, S)
    for (g, bx_) in zip(odets, oslots):
        nm = next(names); opening_detail(sh, poly, circles, g, nm, bx_, V, S, (W, H))
    if len(poly.interiors) or table: pass
    if pj:
        for pl_ in (pj.get('g3') or {}).get('segs', []):                # 三维投影的折弯过渡线(切线)：细实线
            sh.pl([M(*p_) for p_ in pl_], layer='THIN')
        for X in pj['lines']:                                           # 折弯处(两面交线)：正视图上画细实线
            if pj['ax'] == 0: a_, b_ = ((X, 0), (X, pj['gh'])) if not rot else ((0, pj['gw'] - X), (W, pj['gw'] - X))
            else: a_, b_ = ((0, X), (pj['gw'], X)) if not rot else ((X, 0), (X, H))
            sh.line(M(*a_), M(*b_), 'THIN')
        notes_extra.append(('本张为折弯图(由客户三维模型投影生成)：正视图为成形后视图，孔位按成形后标注；侧视图为截面，外形尺寸、折弯角、折弯内圆角 R%s 均取自三维；展开下料尺寸见第2张' % fmt(pj['R'])) if pj.get('g3') else
                           ('本张为折弯图：正视图为折弯成形后的视图，孔位按成形后标注；侧视图为截面，标折弯角和成形外形尺寸；折弯内圆角 R%s(K=%s 推算，参考)；展开下料尺寸见第2张' % (fmt(pj['R']), K_FACTOR)))
    if bent: notes_extra.append('折弯内圆角 R%s；“上/下”为从本视图看的折弯方向；折弯图尺寸为成形后外形尺寸(K=%s 推算，参考)' % (fmt(R_in), K_FACTOR))
    if table: notes_extra.append('孔位坐标见孔位表(原点=左下角)，以下料图 DXF 为准')
    if rot: notes_extra.append('本图长边水平摆放')
    head = (['板厚 t=%s' % fmt(t)] if not bent else [])
    if sel == 'B' and info.get('_bdesc'): notes_extra = [n_.replace('定位边(%s)', '定位边(%s)' % info['_bdesc']) for n_ in notes_extra]
    if info.get('_mesh_box'):
        try: mesh_patch(sh, info.pop('_mesh_box'))
        except Exception as e_: print('网格示意失败', repr(e_)[:100])
    allnotes = head + notes + notes_extra
    try:
        if pj: fill_iso(sh, part_meshes(pj['src'], t, pj['prof']['degs']), notes_h(allnotes))
        elif sel not in ('B', 'U'): fill_iso(sh, part_meshes(dxf_in, t, [d for _, _, d in bends] if bent and all(d is not None for _, _, d in bends) else None), notes_h(allnotes))
    except Exception as e: print('轴测图失败', repr(e)[:120])
    if sel == 'A' and info.get('_holes_rest'):                         # 第1张主视图下方红字提示：其余孔见孔位图(RJ 12-12：以为只标了法兰孔)
        sh.text('其余 %d 个圆孔的位置、孔径见第2张孔位图、第3张孔位坐标图' % info['_holes_rest'], V.ox, V.oy - dep['b'] - 8, h=3.5, align='MIDDLE_LEFT', layer='NODE', occ=False)
    if sel=='U' and out_base.endswith('_展开'):sh.blank_job=(dxf_in,t)
    sh.frame(dict(info, S=S, notes=allnotes))
    replay = None
    if V.br or getattr(sh, 'shortened', False):
        replay = lambda: plate_drawing(dxf_in, out_base, dict(info, _cad_only=True), sel)
    sh.save(out_base, redraw=replay, cad_only=cad_only)
    return S

def mesh_patch(sh, ob, label='不锈钢网(示意)'):
    """开口里画一块网格(示意，RJ 12-13)：避开开口里的尺寸线/数字；说明字放网格上方空白，斜引线指到网格"""
    X0, Y0, X1, Y1 = ob; w, h = X1 - X0, Y1 - Y0; dsegs, dboxes = sh._dimgeo()
    lsegs = [((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y), e.dxf.layer) for e in sh.m.query('LINE')] + [(p, q, 'DIM') for p, q in dsegs]
    def free(bx, pad=1.0, cl=True):                                    # cl：说明字也不压中心线；网格可以盖住中心线
        if any(not (bx[2] + pad < b[0] or bx[0] - pad > b[2] or bx[3] + pad < b[1] or bx[1] - pad > b[3]) for b in list(dboxes) + list(sh.tocc)): return False
        return not any(_seg_box(p, q, bx, pad) for p, q, ly in lsegs if cl or ly != 'CENTER')
    pb = None
    for f in (0.25, 0.3, 0.35):
        for g in ((0.18, 0.6), (0.22, 0.58), (0.3, 0.62), (0.4, 0.75)):
            bx = (X0 + f * w, Y0 + g[0] * h, X1 - f * w, Y0 + g[1] * h)
            if free(bx, 0.5, cl=False): pb = bx; break
        if pb: break
    if not pb: return False
    ht = sh.m.add_hatch(dxfattribs={'layer': 'HATCHING'}); ht.set_pattern_fill('ANSI37', scale=1.0, color=256)
    ht.paths.add_polyline_path([(pb[0], pb[1]), (pb[2], pb[1]), (pb[2], pb[3]), (pb[0], pb[3])], is_closed=True)
    for a, b in (((pb[0], pb[1]), (pb[2], pb[1])), ((pb[2], pb[1]), (pb[2], pb[3])), ((pb[2], pb[3]), (pb[0], pb[3])), ((pb[0], pb[3]), (pb[0], pb[1]))):
        sh.line(a, b, 'THIN')
    tw_ = tw(label) + 1.0
    for fx in (0.58, 0.62, 0.66, 0.54, 0.7):
        for dy in (6, 9, 12, 4):
            tx, ty = X0 + fx * w, pb[3] + dy
            bx = (tx, ty, tx + tw_, ty + TH + 0.8)
            if bx[2] > X1 - 1 or bx[3] > Y1 - 1 or not free(bx): continue
            tip = (tx - (ty - 0.6 - (pb[3] - 3)), pb[3] - 3)                  # 45° 斜引线(不能接近水平/竖直)
            if not (pb[0] + 2 < tip[0] < pb[2] - 2): continue
            sh.m.add_lwpolyline([tip, (tx, ty - 0.6), (tx + tw_, ty - 0.6)], dxfattribs={'layer': 'LEAD'})
            sh.m.add_circle(tip, 0.5, dxfattribs={'layer': 'LEAD'})
            sh.text(label, tx + 0.5, ty, align='BOTTOM_LEFT', layer='DIM'); return True
    sh.text(label, (pb[0] + pb[2]) / 2, pb[3] + 3, align='BOTTOM_CENTER', layer='DIM'); return True

def coord_sheet(poly, circles, W, H, info, out_base):
    """孔位坐标图(RJ 12-12：孔多时尺寸避免不了交叉叠压，用圆心坐标定位)：
    定位边红色高亮(X=0 竖边、Y=0 横边)，每个孔编号，空白处列表：孔号、X(离 X 定位边)、Y(离 Y 定位边)、孔径"""
    if not circles or len(circles) > 156: return None
    sh = Sheet('A3')
    mx = sorted(c[0] for c in circles)[len(circles) // 2]; my = sorted(c[1] for c in circles)[len(circles) // 2]
    x0 = 0.0 if mx < W / 2 else W; y0 = 0.0 if my < H / 2 else H
    hs = sorted(circles, key=lambda c: (round(abs(c[1] - y0) / 5), abs(c[0] - x0)))      # 编号：从定位角起，一排一排
    rows = [(i + 1, abs(x - x0), abs(y - y0), 2 * r) for i, (x, y, r) in enumerate(hs)]
    per = 46; nb = (len(rows) + per - 1) // per; tw_ = 62 * nb; tx0 = 410 - tw_
    bot = 72; top = 282 - 14
    AW, AH = tx0 - 6 - 48, top - bot - 26
    S = next((s_ for s_ in SCALES if W / s_ <= AW and H / s_ <= AH), SCALES[-1])
    V = View(S); pw, ph = W / S, H / S
    V.ox = 48 + (AW - pw) / 2; V.oy = bot + 16 + (AH - ph) / 2; M = V.M
    for rg in [poly.exterior] + list(poly.interiors):
        cs = list(rg.coords)
        for p, q in zip(cs, cs[1:]): sh.line(M(*p), M(*q))
    # Contours are checked by segment, so the free space inside the plate is usable.
    sh.occ.add(tx0 - 1, bot - 5, 410, top + 10)
    for it_ in poly.interiors:
        a0, b0, a1, b1 = Polygon(it_).bounds; q0, q1 = M(a0, b0), M(a1, b1); sh.tocc.append((q0[0], q0[1], q1[0], q1[1]))
    # 定位边：红色粗线 + 文字
    ex = M(x0, 0)[0]; ey = M(0, y0)[1]
    sh.m.add_line((ex, V.oy - 3), (ex, V.oy + ph + 3), dxfattribs={'layer': 'NODE', 'lineweight': 100})
    sh.m.add_line((V.ox - 3, ey), (V.ox + pw + 3, ey), dxfattribs={'layer': 'NODE', 'lineweight': 100})
    sh.text('X 定位边', ex + (2 if x0 == 0 else -2), V.oy + ph + 4, h=3, align='BOTTOM_LEFT' if x0 == 0 else 'BOTTOM_RIGHT', layer='NODE')   # 字写在板这一侧(不碰坐标表)
    sh.text('Y 定位边', V.ox + pw + 5 if x0 == 0 else V.ox - 5, ey + (1 if y0 == 0 else -1), h=3, align=('BOTTOM_LEFT' if x0 == 0 else 'BOTTOM_RIGHT') if y0 == 0 else ('TOP_LEFT' if x0 == 0 else 'TOP_RIGHT'), layer='NODE')
    sh.circle((ex, ey), 1.2, 'NODE'); sh.text('0', ex + (-2.5 if x0 == 0 else 2.5), ey + (-2.5 if y0 == 0 else 2.5), h=2.5, layer='NODE')
    sh.dim(M(0, 0), M(W, 0), (V.ox, V.oy - 9), 0, fmt(W)); sh.dim(M(0, 0), M(0, H), (V.ox - 9, V.oy), 90, fmt(H))
    for x, y, r in circles:
        c = M(x, y); sh.circle(c, r / S); e = max(r / S + 1.5, 2.0)
        sh.line((c[0] - e, c[1]), (c[0] + e, c[1]), 'CENTER'); sh.line((c[0], c[1] - e), (c[0], c[1] + e), 'CENTER')
        sh.occ.add(c[0] - r / S, c[1] - r / S, c[0] + r / S, c[1] + r / S)
    gsg = [(M(*p), M(*q)) for rg in [poly.exterior] + list(poly.interiors) for p, q in zip(list(rg.coords), list(rg.coords)[1:])]
    gsg += [((ex, V.oy - 3), (ex, V.oy + ph + 3)), ((V.ox - 3, ey), (V.ox + pw + 3, ey))]
    for (n, X, Y, d), (x, y, r) in zip(rows, hs):                     # 孔号：蓝色小字，不压别的字/孔；近处没空位就拉远一点加细引线
        c = M(x, y); t = str(n); w = tw(t, 2.2); rr = r / S + 0.5; got = None
        # A large centre bore inside a bolt group needs an unambiguous leader.
        around = [(x2,y2,r2) for x2,y2,r2 in circles if 0 < math.hypot(x2-x,y2-y)/S < 10]
        bore = rr > 2.5 and len(around)>=3 and all(r2<r for _,_,r2 in around)
        angles = [45,135,-45,-135,0,180,90,-90,22,158,-22,-158,68,112,-68,-112]
        if around:
            # Prefer the outward quadrant and keep the label clear of neighbouring centre marks.
            angles.sort(key=lambda a:-min(math.hypot((x2-x)/S-(rr+2)*math.cos(math.radians(a)),(y2-y)/S-(rr+2)*math.sin(math.radians(a)))-r2/S for x2,y2,r2 in around))
        for R_ in ((8.0,11.0,15.0,20.0) if bore else (0.5,2.5,4.5,7.0,10.0,14.0,19.0,26.0)):
            for a_ in ([18,-18,162,-162,72,108,-72,-108] if bore else angles):
                if R_ > 1 and a_ % 90 == 0: continue
                ux, uy = math.cos(math.radians(a_)), math.sin(math.radians(a_))
                px, py = c[0] + ux * (rr + R_), c[1] + uy * (rr + R_)
                bx = px - (w if ux < -0.3 else w / 2 if abs(ux) <= 0.3 else 0); by = py - (2.2 if uy < -0.3 else 1.1 if abs(uy) <= 0.3 else 0)
                b_ = (bx - 0.5, by - 0.5, bx + w + 0.5, by + 2.7)
                if any(_seg_box((X_-E_,Y_), (X_+E_,Y_), b_,0.25) or _seg_box((X_,Y_-E_),(X_,Y_+E_),b_,0.25) for X_,Y_,E_ in [(*M(x2,y2),max(r2/S+1.5,2)) for x2,y2,r2 in around]): continue
                if bore and any(_seg_box(c,(px,py),(X_-r2/S-.3,Y_-r2/S-.3,X_+r2/S+.3,Y_+r2/S+.3),0) for X_,Y_,r2 in [(*M(x2,y2),r2) for x2,y2,r2 in around]): continue
                if sh.occ.hit(*b_, pad=0.1) or any(not (b_[2] < q[0] or b_[0] > q[2] or b_[3] < q[1] or b_[1] > q[3]) for q in sh.tocc): continue
                if any(_seg_box(p_, q_, b_, 0.2) for p_, q_ in sh.lsegs + gsg): continue           # 不压引线、轮廓线、红色定位边
                if R_ > 1 and any(_seg_box((c[0] + ux*rr,c[1] + uy*rr), (px,py), box, 0.3) for box in sh.tocc): continue
                got = (bx, by, R_, (c[0] + ux * rr, c[1] + uy * rr), (px, py)); break
            if got: break
        if not got: got = (c[0] + rr, c[1] + rr, 0.5, None, None)
        bx, by, R_, p0, p1 = got
        if R_ > 1 and p0: sh.line(p0, p1, 'LEAD'); sh.lsegs.append((p0, p1))
        sh.text(t, bx, by, h=2.2, align='BOTTOM_LEFT', layer='LEAD')
    # 坐标表
    sh.text('孔位坐标表', tx0 + tw_ / 2, top + 6, h=3.5)
    for b in range(nb):
        xx = tx0 + b * 62; yy = top
        cols = [(0, '孔号'), (11, 'X'), (29, 'Y'), (47, '孔径')]; widths = [11, 18, 18, 14]
        sh.pl([(xx, yy), (xx + 61, yy), (xx + 61, yy - 5.5), (xx, yy - 5.5)], True, layer='THIN')
        for (cx, hd), w_ in zip(cols, widths): sh.text(hd, xx + cx + w_ / 2, yy - 2.75, h=2.5, occ=False)
        part = rows[b * per:(b + 1) * per]
        for i, (n, X, Y, d) in enumerate(part):
            y1 = yy - 5.5 - i * 4.2
            sh.line((xx, y1 - 4.2), (xx + 61, y1 - 4.2), 'THIN')
            for (cx, _), w_, v in zip(cols, widths, (str(n), fmt(round(X, 1)), fmt(round(Y, 1)), 'Ø' + fmt(d))): sh.text(v, xx + cx + w_ / 2, y1 - 2.1, h=2.3, occ=False)
        yb = yy - 5.5 - len(part) * 4.2
        for cx in (0, 11, 29, 47, 61): sh.line((xx + cx, yy), (xx + cx, yb), 'THIN')
        sh.occ.add(xx, yb, xx + 61, yy + 9)
    xs_, ys_ = ('左' if x0 == 0 else '右'), ('下' if y0 == 0 else '上')
    notes = ['本张为孔位坐标图：%d 个圆孔按孔号列表，X = 孔中心到 X 定位边(%s边，红线)的距离，Y = 孔中心到 Y 定位边(%s边，红线)的距离，单位 mm' % (len(rows), xs_, ys_),
             '孔径公差 H11，孔位置度 Ø0.6；外形、开口尺寸见第1张']
    sh.frame(dict(info, S=S, notes=notes, sheets=3, sheet_no=3)); sh.save(out_base)
    return S

def opening_detail(sh, poly, circles, ents, nm, bx_, V, S, WH):
    """方孔 + 法兰孔的局部放大图(工程师 12-09)：主视图画细实线圆 + 字母；放大图里按法兰孔规则标全部孔距和方孔长宽"""
    pts = [p for _, _, ps in ents for p in ps]; xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2; ext = max(max(xs) - min(xs), max(ys) - min(ys))
    r = 0.5 * math.hypot(max(xs) - min(xs), max(ys) - min(ys)) + 0.1 * ext + 6
    q = V.M(cx, cy); sh.node(q, r / S, nm)
    aw = bx_[2] - bx_[0]; ah = bx_[3] - bx_[1]
    Sd = next((s_ for s_ in SCALES if 2 * r / s_ <= min(aw, ah) - 46), SCALES[-1])
    if Sd >= S: Sd = SCALES[max(0, SCALES.index(S) - 1)]
    while SCALES.index(Sd) > 0 and S / Sd < 2.4 and 2 * r / SCALES[SCALES.index(Sd) - 1] <= min(aw, ah) - 16: Sd = SCALES[SCALES.index(Sd) - 1]   # 节点要真放大(RJ 12-12：放大一点看得清楚)
    view_start = len(sh.m)
    Vd = View(Sd); pcx, pcy = (bx_[0] + bx_[2]) / 2, (bx_[1] + bx_[3]) / 2 - 6
    Vd.ox = pcx - cx / Sd; Vd.oy = pcy - cy / Sd
    reg = Point(cx, cy).buffer(r, 64); g = poly.intersection(reg)
    for gg in getattr(g, 'geoms', [g]):
        if gg.geom_type != 'Polygon': continue
        for rg in [gg.exterior] + list(gg.interiors):
            cs = list(rg.coords)
            for p, q2 in zip(cs, cs[1:]):
                if abs(math.dist(p, (cx, cy)) - r) < 0.05 * r and abs(math.dist(q2, (cx, cy)) - r) < 0.05 * r: continue
                sh.line(Vd.M(*p), Vd.M(*q2))
    hin = []
    for x, y, rr in circles:
        if math.dist((x, y), (cx, cy)) < r - rr:
            c_ = Vd.M(x, y); sh.circle(c_, rr / Sd); hin.append((x, y, rr))
            e = max(rr / Sd + 1.5, 2.0); sh.line((c_[0] - e, c_[1]), (c_[0] + e, c_[1]), 'CENTER'); sh.line((c_[0], c_[1] - e), (c_[0], c_[1] + e), 'CENTER')
    sh.occ.add(Vd.M(cx - r, cy - r)[0], Vd.M(cx - r, cy - r)[1], Vd.M(cx + r, cy + r)[0], Vd.M(cx + r, cy + r)[1])
    for e in ents:
        if e[0] == 'rect':
            c4 = e[2]; a = Vd.M(*c4[0]); b = Vd.M(*c4[3]); sh.nogo.append((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
    n0 = len(sh.tocc); local_dims(sh, Vd, Sd, ents, (), WH, holes=hin)
    yt = max([b[3] for b in sh.tocc[n0:]] + [Vd.M(cx, cy + r)[1]])          # 放大图名称放在所有尺寸上面
    sh.detail_ring((pcx,pcy),r/Sd,Sd)
    sh.node_title(nm, sc_txt(Sd), pcx, yt + 5)
    sh.view(view_start, Sd, (pcx,pcy))


def detail(sh, poly, circles, c, nm, bx_, V, S):
    """局部放大图：主视图上画细实线圆 + 字母，放大图里标这一处的全部尺寸(相对主视图保留的定位点)"""
    grp, cx, cy, r = c[:4]; same = len(c) > 4
    q = V.M(cx, cy); sh.node(q, r / S, nm)
    aw = bx_[2] - bx_[0]; ah = bx_[3] - bx_[1]
    Sd = next((s for s in SCALES if 2 * r / s <= min(aw, ah) - 30), SCALES[0])
    if Sd >= S: Sd = SCALES[max(0, SCALES.index(S) - 1)]
    view_start = len(sh.m)
    Vd = View(Sd); pcx, pcy = (bx_[0] + bx_[2]) / 2, (bx_[1] + bx_[3]) / 2 - 4
    Vd.ox = pcx - cx / Sd; Vd.oy = pcy - cy / Sd
    reg = Point(cx, cy).buffer(r, 64); g = poly.intersection(reg)
    for gg in getattr(g, 'geoms', [g]):
        if gg.geom_type != 'Polygon': continue
        for rg in [gg.exterior] + list(gg.interiors):
            cs = list(rg.coords)
            for p, q2 in zip(cs, cs[1:]):
                if abs(math.dist(p, (cx, cy)) - r) < 0.05 * r and abs(math.dist(q2, (cx, cy)) - r) < 0.05 * r: continue
                sh.line(Vd.M(*p), Vd.M(*q2))
    for x, y, rr in circles:
        if math.dist((x, y), (cx, cy)) < r - rr:
            c_ = Vd.M(x, y); sh.circle(c_, rr / Sd); e = max(rr / Sd + 1.5, 2.0); sh.line((c_[0] - e, c_[1]), (c_[0] + e, c_[1]), 'CENTER'); sh.line((c_[0], c_[1] - e), (c_[0], c_[1] + e), 'CENTER')
    sh.occ.add(Vd.M(cx - r, cy - r)[0], Vd.M(cx - r, cy - r)[1], Vd.M(cx + r, cy + r)[0], Vd.M(cx + r, cy + r)[1])
    # 尺寸：x/y 链，起点 = 主视图上保留的定位点
    a0 = grp[0]; xs = sorted(set(cluster([p[0] for p in grp], 0.3))); ys = sorted(set(cluster([p[1] for p in grp], 0.3)))
    def nearest(v, axis): return min(grp, key=lambda p: abs(p[axis] - v))
    D = DimSet()
    fx = {x: nearest(x, 0)[1] for x in xs}; fy = {y: nearest(y, 1)[0] for y in ys}
    D.chain('b' if cy > poly.bounds[3] / 2 else 't', xs, fx, 0)
    if len(grp) == 3 and abs(grp[0][1] - grp[1][1]) < 0.5 and len(xs) == 3:   # 孔阵放大图：相邻孔距(整距)也标(工程师 12-09)
        D.add('b' if cy > poly.bounds[3] / 2 else 't', grp[0][0], grp[1][0], grp[0][1], grp[1][1], prio=2)
    D.chain('l' if cx > poly.bounds[2] / 2 else 'r', ys, fy, 0)
    dep = D.layout(Vd, 0, 0)
    sh.detail_ring((pcx,pcy),r/Sd,Sd)
    sh.node_title(nm, sc_txt(Sd) + ('  (对称处同)' if same else ''), pcx, Vd.M(cx, cy + r)[1] + max(dep['t'] - LV1 + 3, 0) + 6)
    for it in D.items:                                                  # 尺寸线放在放大圆外侧
        s = it['side']; off = LV1 + it['lv'] * LVN
        if s in 'bt':
            p1 = Vd.M(it['a'], it['fa']); p2 = Vd.M(it['b'], it['fb']); by = Vd.M(0, cy - r)[1] - off + LV1 - 3 if s == 'b' else Vd.M(0, cy + r)[1] + off - LV1 + 3
            loc = (p2[0] + 1.5 + tw(it['text']) / 2, by + 0.7 + TH / 2) if it['loc'] else None
            sh.dim(p1, p2, (p1[0], by), 0, it['text'], loc)
        else:
            p1 = Vd.M(it['fa'], it['a']); p2 = Vd.M(it['fb'], it['b']); bx = Vd.M(cx - r, 0)[0] - off + LV1 - 3 if s == 'l' else Vd.M(cx + r, 0)[0] + off - LV1 + 3
            loc = (bx - 0.7 - TH / 2, p2[1] + 1.5 + tw(it['text']) / 2) if it['loc'] else None
            sh.dim(p1, p2, (bx, p1[1]), 90, it['text'], loc)

    sh.view(view_start, Sd, (pcx,pcy))


def bend_endpoint(a, b, direction):
    """反向折弯的相邻外尖角分居两面。尺寸沿实体板面投影，不能跨板厚量斜距。"""
    if direction is None:
        return b
    dx, dy = direction
    along = (b[0]-a[0])*dx + (b[1]-a[1])*dy
    return (a[0]+along*dx, a[1]+along*dy)


def bend_view(sh, pos, L, t, degs, R, area, marks=None, title='折弯图', overall=False, nodim=False, sub=None, cdet=False, geo3d=None, fixed=None):
    """sub：局部放大图用，直接给各边外形长度/角度/起始方向；cdet：成品图上很短的边(<14mm)圈出来，另出局部放大图(工程师 12-09)"""
    """折弯图：按展开各段 + 角度画成形截面(带板厚)，每边标外形尺寸，标折弯角"""
    ps = [0.0] + list(pos) + [L]; flat = [b - a for a, b in zip(ps, ps[1:])]
    th = [math.radians(abs(d)) for d in degs]
    BA = [a * (R + K_FACTOR * t) for a in th]; OS = [(R + t) * math.tan(a / 2) for a in th]
    outer = []
    for i, f in enumerate(flat):
        v = f
        if i > 0: v += OS[i - 1] - BA[i - 1] / 2
        if i < len(flat) - 1: v += OS[i] - BA[i] / 2
        outer.append(v)
    if sub: outer = list(sub['outer']); degs = list(sub['degs'])
    if geo3d: outer = list(geo3d['outer']); degs = list(geo3d['degs']); R = geo3d['R']; t = geo3d.get('t', t)   # 三维实体：外形长度/角度/内 R 都是实测值(RJ 12-09：图形由三维投影生成)
    ax0, ay0, ax1, ay1 = area; aw, ah = ax1 - ax0 - 30, ay1 - ay0 - (36 if sub else 28); rotd = [False]
    def lay(seg):                                                       # 各边长度 → 成形截面折线(竖长的横过来放)
        if geo3d:                                                       # 三维截面：按三维视向原样摆(和正视图投影关系一致)，不旋转不镜像；长边断开时按段缩短
            ch_ = [np.array(q_, float) for q_ in geo3d['chain']]; pts = [tuple(ch_[0])]
            for k_ in range(len(ch_) - 1):
                d_ = ch_[k_ + 1] - ch_[k_]; L_ = np.linalg.norm(d_) or 1; u_ = d_ / L_
                ln_ = L_ * (seg[k_] / geo3d['outer'][k_]) if geo3d['outer'][k_] else L_
                pts.append(tuple(np.array(pts[-1]) + u_ * ln_))
            pts = [(float(a_), float(b_)) for a_, b_ in pts]; xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            return pts, (max(xs) - min(xs) or 1), (max(ys) - min(ys) or 1)
        x = y = 0.0; a = sub['a0'] if sub else 0.0; pts = [(0.0, 0.0)]
        for i, sl in enumerate(seg):
            x += sl * math.cos(a); y += sl * math.sin(a); pts.append((x, y))
            if i < len(degs): a += math.radians(degs[i])
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        if not sub and not overall:                                     # 单独折弯图：把某条边放平(或立直)，取能放最大比例的方向(工程师 12-09：折弯图要清楚)
            best_ = None
            for k in range(len(pts) - 1):
                a_ = math.atan2(pts[k + 1][1] - pts[k][1], pts[k + 1][0] - pts[k][0])
                for r_ in (-a_, -a_ + math.pi / 2):
                    c_, s_ = math.cos(r_), math.sin(r_); q_ = [(x * c_ - y * s_, x * s_ + y * c_) for x, y in pts]
                    w_ = (max(p[0] for p in q_) - min(p[0] for p in q_)) or 1; h_ = (max(p[1] for p in q_) - min(p[1] for p in q_)) or 1
                    sc_ = max(w_ / max(aw, 1), h_ / max(ah, 1))
                    if best_ is None or sc_ < best_[0] - 1e-9: best_ = (sc_, q_)
            pts = best_[1]; xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; rotd[0] = False
        elif (sub['rot'] if sub else (max(ys) - min(ys)) > (max(xs) - min(xs)) * 1.2 and (area[2] - area[0]) > (area[3] - area[1])):
            pts = [(y, -x) for x, y in pts]; xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; rotd[0] = True
        else: rotd[0] = False
        return pts, (max(xs) - min(xs) or 1), (max(ys) - min(ys) or 1)
    pts, w, h = lay(outer)
    S2 = next((s for s in SCALES if w / s <= aw and h / s <= ah), SCALES[-1]); disp = list(outer); cut = []
    mn = min(outer)
    if fixed: S2 = fixed[0]
    if not getattr(sh,'cad_only',False) and not overall and not sub and not fixed and mn / S2 < 25 and max(outer) > 3 * mn:          # 短边太小(工程师 12-08 晚：标注挤在一起看不清)：长边断开画，比例按短边放大
        for s_ in sorted([s for s in SCALES if 1 <= s < S2], reverse=True):
            cap = max(70 * s_, 0.6 * aw * s_ - sum(o for o in outer if o <= 3 * mn), 1.6 * max([o for o in outer if o <= 3 * mn] or [mn]))   # 长边断开后撑满宽度，图面大一些(工程师 12-09)
            dd = [min(o, cap) for o in outer]; p_, w_, h_ = lay(dd)
            if w_ / s_ > aw or h_ / s_ > ah: break
            S2, disp, cut = s_, dd, [i for i, o in enumerate(outer) if o > cap]
            if mn / s_ >= 28: break
        pts, w, h = lay(disp)
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    cx, cy = (ax0 + ax1) / 2, (ay0 + ay1) / 2 - (10 if sub else 4); mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    Q = [(cx + (px - mx) / S2, cy + (py - my) / S2) for px, py in pts]
    if fixed:                                                           # 投影对齐：纵向和正视图同一坐标(y = 原点 + v/S)，横向从 fixed[1] 起
        x_min = min(xs); Q = [(fixed[1] + (px - x_min) / S2, fixed[2] + py / S2) for px, py in pts]; cx = (min(q[0] for q in Q) + max(q[0] for q in Q)) / 2
        ay1 = max(q[1] for q in Q) + 6
    tt = t / S2
    from shapely.geometry import Polygon as _Pg
    gaps = []
    for i in cut:                                                       # 断开处：缺口 + 两条细波浪线
        p, q = Q[i], Q[i + 1]; Ls = math.dist(p, q); u = ((q[0] - p[0]) / Ls, (q[1] - p[1]) / Ls); n = (-u[1], u[0])
        m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2); gaps.append((m, u, n))
    def gap_poly(m, u, n, e=1.6, wd=None):
        wd = wd or (tt + 3)
        return _Pg([(m[0] - u[0] * e - n[0] * wd, m[1] - u[1] * e - n[1] * wd), (m[0] + u[0] * e - n[0] * wd, m[1] + u[1] * e - n[1] * wd),
                    (m[0] + u[0] * e + n[0] * wd, m[1] + u[1] * e + n[1] * wd), (m[0] - u[0] * e + n[0] * wd, m[1] - u[1] * e + n[1] * wd)])
    if cut: sh.shortened = True
    section_start=len(sh.m)
    if geo3d:                                                           # 截面线条直接用三维消隐投影(真实 R 弧、板厚)，按虚拟尖角对齐到尺寸框架
        ch0 = [np.array(q_, float) for q_ in geo3d['chain']]; nseg = len(ch0) - 1
        Ls0 = [np.linalg.norm(ch0[k_ + 1] - ch0[k_]) or 1 for k_ in range(nseg)]; us0 = [(ch0[k_ + 1] - ch0[k_]) / Ls0[k_] for k_ in range(nseg)]
        cuts_ = [Ls0[k_] * (1 - disp[k_] / geo3d['outer'][k_]) if geo3d['outer'][k_] else 0 for k_ in range(nseg)]
        def warp(p_):                                                   # 断开的长边：中间一段去掉，后面整体平移(去掉段里的点返回 None)
            p_ = np.array(p_, float); best_ = None
            for k_ in range(nseg):
                t_ = (p_ - ch0[k_]) @ us0[k_]; tc = min(max(t_, 0), Ls0[k_]); dd = np.linalg.norm(p_ - (ch0[k_] + us0[k_] * tc))
                if best_ is None or dd < best_[0] - 1e-6: best_ = (dd, k_, t_)
            _, k_, t_ = best_; sh_ = sum((us0[j_] * cuts_[j_] for j_ in range(k_)), np.zeros(2))
            if cuts_[k_] > 0:
                m_ = Ls0[k_] / 2
                if abs(t_ - m_) < cuts_[k_] / 2: return None
                if t_ > m_: sh_ = sh_ + us0[k_] * cuts_[k_]
            return p_ - sh_
        A = np.array([warp(q_) if q_ is not None else None for q_ in geo3d['chain']], float); B = np.array(Q, float)
        ma, mb = A.mean(0), B.mean(0); A0, B0 = A - ma, B - mb
        Um, Sg, Vt = np.linalg.svd(B0.T @ A0); Rm = Um @ Vt                # Umeyama(允许镜像)
        sc_ = Sg.sum() / max((A0 ** 2).sum(), 1e-9)
        def T3(p_): v = sc_ * (Rm @ (np.array(p_) - ma)) + mb; return (float(v[0]), float(v[1]))
        for pl_ in geo3d['lines']:
            run_ = []
            for p_ in pl_ + [None]:
                w_ = warp(p_) if p_ is not None else None
                if w_ is None:
                    if len(run_) > 1:
                        import section_detail, bend_section
                        v = np.array([T3(q_) for q_ in run_])
                        fit = section_detail.fit(v)
                        if fit and min(abs(fit[1]*S2-z_) for z_ in (R,R+t))<.01:
                            bend_section.arc(sh,v[0],v[-1],fit[0])
                        else: sh.pl(v.tolist(),layer='OUT')
                    run_ = []
                else: run_.append(w_)
    else:
        import bend_section
        bend_section.draw(sh,Q,S2,t,R,disp,cut)
    if not nodim:
        job=(list(sh.m)[section_start:],S2,R,t,not sub and not overall)
        sh.section_jobs=getattr(sh,'section_jobs',[])+[job]
    for m, u, n in gaps:
        for sg in (-1, 1):
            e = (m[0] + u[0] * 1.6 * sg, m[1] + u[1] * 1.6 * sg); tk = max(tt, 0.5)
            zz = [(e[0] - n[0] * 1.5, e[1] - n[1] * 1.5), (e[0] + n[0] * tk * 0.3 + u[0] * 0.7, e[1] + n[1] * tk * 0.3 + u[1] * 0.7),
                  (e[0] + n[0] * tk * 0.7 - u[0] * 0.7, e[1] + n[1] * tk * 0.7 - u[1] * 0.7), (e[0] + n[0] * (tk + 1.5), e[1] + n[1] * (tk + 1.5))]
            sh.pl(zz, layer='THIN')
    sh.occ.add(min(q[0] for q in Q) - 18, min(q[1] for q in Q) - 18, max(q[0] for q in Q) + 18, max(q[1] for q in Q) + 18)   # 连同四周尺寸/角度一起占位，轴测图不压上来
    sh.occ.soft.add(len(sh.occ.r) - 1)                                  # 截面内外空白处可放引出标注(不压图形、尺寸时)
    n_ent0 = len(sh.m); ttl = (title + '  ' + sc_txt(S2), cx, ay1 - 4)    # 图名最后放：在本图所有尺寸的上面(角度标在角外后尺寸会往外挪)
    cen = (sum(q[0] for q in Q) / len(Q), sum(q[1] for q in Q) / len(Q))
    skipseg = set(sub.get('nolab', ())) if sub else set(); skipv = set(); dets = []
    if cdet and not nodim:                                              # 很短的边：圈出来，尺寸和角度到局部放大图里标
        sl = [math.dist(Q[i], Q[i + 1]) for i in range(len(Q) - 1)]; runs_ = []
        for i, l_ in enumerate(sl):
            if l_ < 18:
                if runs_ and runs_[-1][1] == i - 1: runs_[-1][1] = i
                else: runs_.append([i, i])
        names_ = iter(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H']); seen_ = []
        for i0, i1 in runs_:
            vals = [round(outer[k], 1) for k in range(i0, i1 + 1)]
            twin = next((d_ for d_ in seen_ if d_['vals'] == vals[::-1] or d_['vals'] == vals), None)
            nm = twin['nm'] if twin else next(names_)
            vs = Q[i0:i1 + 2]; c_ = (sum(q[0] for q in vs) / len(vs), sum(q[1] for q in vs) / len(vs)); rr = max(math.dist(c_, q) for q in vs) + 5
            u_ = ((c_[0] - cen[0]), (c_[1] - cen[1])); sh.node(c_, rr, nm, away=u_)
            skipseg.update(range(i0, i1 + 1)); skipv.update(k for k in range(i0, i1 + 2) if 0 < k < len(Q) - 1)
            if twin: twin['sym'] = True
            else: d_ = dict(i0=i0, i1=i1, nm=nm, vals=vals, sym=False); seen_.append(d_); dets.append(d_)
    dirs = (geo3d or {}).get('dirs') or [None]*(len(Q)-1)
    angs = {}
    for i in range(1, len(Q) - 1):                                      # 各折弯处角度标注的方向(角平分线)和半径
        c = Q[i]
        p = bend_endpoint(c, Q[i-1], dirs[i-1])
        q = bend_endpoint(c, Q[i+1], dirs[i])
        r = min(min(math.dist(c, p), math.dist(c, q)) * 0.5, 15)
        u = ((p[0] - c[0]) / math.dist(c, p), (p[1] - c[1]) / math.dist(c, p)); v = ((q[0] - c[0]) / math.dist(c, q), (q[1] - c[1]) / math.dist(c, q))
        a1, a2 = (u, v) if ((math.degrees(math.atan2(v[1], v[0]) - math.atan2(u[1], u[0]))) % 360) <= 180 else (v, u)
        mm = (a1[0] + a2[0], a1[1] + a2[1]); ml = math.hypot(*mm) or 1; angs[i] = ((mm[0] / ml, mm[1] / ml), max(r, RA_OUT))   # 角度标在角内(真实夹角，看得出折向)，弧半径放大
    pend_ = []; rlab = []
    for i in range(len(Q) - 1):
        p, q = Q[i], bend_endpoint(Q[i], Q[i+1], dirs[i]); dx, dy = q[0] - p[0], q[1] - p[1]; Ls = math.hypot(dx, dy) or 1
        nx, ny = -dy / Ls, dx / Ls; mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        if (mid[0] - cen[0]) * nx + (mid[1] - cen[1]) * ny < 0: nx, ny = -nx, -ny
        dist = 7 + (tt if tt >= 0.7 else 0)
        for v in (i, i + 1):                                           # 同侧有折弯角度：尺寸线挪到角度弧外面，字不打架
            if v in angs and angs[v][0][0] * nx + angs[v][0][1] * ny > 0.05: dist = max(dist, angs[v][1] * 1.15 + 6 + (tt if tt >= 0.7 else 0))
        if q[0] < p[0] - 1e-6: p, q = q, p; dx, dy = -dx, -dy                     # 尺寸数字不倒着写
        txt = fmt(round(outer[i], 1))
        if nodim or i in skipseg: continue
        short = Ls < tw(txt) + 5                                        # 放不下数字：数字用斜引线拉到空白处(工程师 12-09：数值不要重叠聚在一起)
        try: sh.m.add_aligned_dim(p1=p, p2=q, distance=dist if (nx * -dy / Ls + ny * dx / Ls) > 0 else -dist, text=txt, dimstyle='SX', override=({'dimtxt': 0.01, 'dimtix': 1} if short else None), dxfattribs={'layer': 'DIM'}).render()
        except Exception: pass
        if short:                                                       # 放不下：尺寸线顺着延长，数字写在延长线上(工程师 12-09：数值一定在尺寸线上，不用引线拉出)
            ux, uy = dx / Ls, dy / Ls; w_ = tw(txt) + 1.2; best = None
            P_, Q_ = (p[0] + nx * dist, p[1] + ny * dist), (q[0] + nx * dist, q[1] + ny * dist)
            for e0, sg in ((Q_, 1), (P_, -1)):
                for ex in (0, 3, 7):
                    e1 = (e0[0] + sg * ux * (2.4 + w_ + ex), e0[1] + sg * uy * (2.4 + w_ + ex))
                    cm = (e0[0] + sg * ux * (2.4 + w_ / 2 + ex), e0[1] + sg * uy * (2.4 + w_ / 2 + ex))
                    up = (-uy, ux); tcen = (cm[0] + up[0] * (0.7 + TH / 2), cm[1] + up[1] * (0.7 + TH / 2))
                    bb = (tcen[0] - w_ / 2 - 0.3, tcen[1] - w_ / 2 - 0.3, tcen[0] + w_ / 2 + 0.3, tcen[1] + w_ / 2 + 0.3) if abs(ux) < 0.5 else (tcen[0] - w_ / 2, tcen[1] - TH / 2 - 0.3, tcen[0] + w_ / 2, tcen[1] + TH / 2 + 0.3)
                    hit = sum(1 for b_ in sh.tocc if not (bb[2] < b_[0] or bb[0] > b_[2] or bb[3] < b_[1] or bb[1] > b_[3])) + sum(1 for a_, c_ in sh.lsegs if _seg_box(a_, c_, bb, 0.2)) + 0.02 * ex + (0.1 if sg < 0 else 0)
                    if best is None or hit < best[0]: best = (hit, e0, e1, tcen, bb)
            _, e0, e1, tcen, bb = best
            sh.line(e0, e1, 'DIM'); rot_ = math.degrees(math.atan2(uy, ux))
            sh.text(txt, tcen[0], tcen[1], h=TH, rot=rot_, layer='DIM', occ=False); sh.tocc.append(bb)
    for i in range(1, len(Q) - 1):
        c = Q[i]
        p = bend_endpoint(c, Q[i-1], dirs[i-1])
        q = bend_endpoint(c, Q[i+1], dirs[i])
        r = min(min(math.dist(c, p), math.dist(c, q)) * 0.5, 15)
        u = ((p[0] - c[0]) / math.dist(c, p), (p[1] - c[1]) / math.dist(c, p)); v = ((q[0] - c[0]) / math.dist(c, q), (q[1] - c[1]) / math.dist(c, q))
        a1, a2 = (u, v) if ((math.degrees(math.atan2(v[1], v[0]) - math.atan2(u[1], u[0]))) % 360) <= 180 else (v, u)
        mm = (a1[0] + a2[0], a1[1] + a2[1]); ml = math.hypot(*mm) or 1
        if nodim or i in skipv: continue
        bis = (mm[0] / ml, mm[1] / ml); d0 = (c[0] - p[0], c[1] - p[1]); l0 = math.hypot(*d0) or 1     # 折弯内圆角 R：指到弯的内侧角(工程师 12-09：所有折弯处 R 都要标)
        inner = (-d0[1] / l0 * bis[0] + d0[0] / l0 * bis[1]) > 0 and tt >= 0.7
        ha = math.acos(max(-1, min(1, a1[0] * a2[0] + a1[1] * a2[1]))) / 2
        rpt = (c[0] + bis[0] * (tt / max(math.sin(ha), 0.2) if inner else 0.15), c[1] + bis[1] * (tt / max(math.sin(ha), 0.2) if inner else 0.15))
        ab_ = math.degrees(math.atan2(bis[1], bis[0])); sd = 1 if math.degrees(ha) > 30 else 0          # 角度数字偏到一边，R 引线走另一边(不打架)
        rlab.append((rpt, ab_, sd))
        # 角度标在角外的对顶角上(两条边的延长线之间，度数相同)：R 在弯内侧，角度在外侧，两个数字不会挤在一起(工程师 12-09：90° 和 R5 交叉遮挡)
        ro = max(r, RA_OUT); tight = False
        ro = max(r, RA_OUT + tt); ba = math.atan2(mm[1], mm[0]) + math.radians(28 if math.degrees(ha) > 30 else 0); rt_ = ro + 2.6   # 角内真实夹角(审查 12-09：角外对顶角看着像反向折)；数字偏离角平分线，不压 R 字
        if geo3d and i - 1 < len(geo3d['degs']):                       # 三维：标折弯角(一条边的延长线到另一条边，和展开图“上/下 x°”同一个数；审查 12-09 夹角/折弯角混用)
            dv = abs(geo3d['degs'][i - 1]); atx = '%s°' % fmt(round(dv, 1))
            if abs(dv - 90) < 0.6: continue                              # 厂里样图：侧视图 90° 折弯不标角度，其余标夹角(150°)
            if False:
                e1 = (-a1[0], -a1[1]); bb_ = (e1[0] + a2[0], e1[1] + a2[1]); bl2 = math.hypot(*bb_) or 1; ro2 = max(ro, 10)
                sh.adim(c, (c[0] + e1[0] * ro2, c[1] + e1[1] * ro2), (c[0] + a2[0] * ro2, c[1] + a2[1] * ro2), (c[0] + bb_[0] / bl2 * ro2, c[1] + bb_[1] / bl2 * ro2), text=atx, loc=(c[0] + bb_[0] / bl2 * (ro2 + 3), c[1] + bb_[1] / bl2 * (ro2 + 3)))
            else:
                sh.adim(c, (c[0] + a1[0] * ro, c[1] + a1[1] * ro), (c[0] + a2[0] * ro, c[1] + a2[1] * ro), (c[0] + mm[0] / ml * ro * 1.05, c[1] + mm[1] / ml * ro * 1.05), text='%s°' % fmt(round(180 - dv, 1)), loc=(c[0] + math.cos(ba) * rt_, c[1] + math.sin(ba) * rt_))
        else:
            sh.adim(c, (c[0] + a1[0] * ro, c[1] + a1[1] * ro), (c[0] + a2[0] * ro, c[1] + a2[1] * ro), (c[0] + mm[0] / ml * ro * 1.05, c[1] + mm[1] / ml * ro * 1.05), loc=(c[0] + math.cos(ba) * rt_, c[1] + math.sin(ba) * rt_))
        if tight:
            ang_ = math.degrees(math.acos(max(-1, min(1, a1[0] * a2[0] + a1[1] * a2[1]))))
            pend_.append(((c[0] + mm[0] / ml * r, c[1] + mm[1] / ml * r), '%s°' % fmt(round(ang_, 1)), (mm[0] / ml, mm[1] / ml)))
    for at_, tx_, nv in pend_:
        a0 = math.degrees(math.atan2(nv[1], nv[0])); sh.leader(at_, tx_, pref=[a0, a0 + 25, a0 - 25, a0 + 50, a0 - 50], arrow=False, dot=False, layer='DIM')
    radius_start=len(sh.m)
    for at_, ab, sd in rlab:                                              # 半径标注(同原图)：从弯的内侧沿角平分线引一条细线，箭头顶在内角，R 字沿线写在内侧
        u_ = (math.cos(math.radians(ab)), math.sin(math.radians(ab))); txt = 'R%s' % fmt(R); hR = 2.5; wR = tw(txt, hR)
        if len(rlab)>=4:
            sh.leader(at_,txt,pref=[ab,ab+20,ab-20],h=hR)
            continue
        Lr = wR + 4.5; e_ = (at_[0] + u_[0] * Lr, at_[1] + u_[1] * Lr)
        sh.line(at_, e_, 'DIM'); sh.arrow(at_, e_, layer='DIM')
        rot = ab if -90 < ab <= 90 else ab - 180; nrm = (-math.sin(math.radians(rot)), math.cos(math.radians(rot)))
        m_ = (at_[0] + u_[0] * (2.6 + wR / 2) + nrm[0] * (hR * 0.5 + 0.6), at_[1] + u_[1] * (2.6 + wR / 2) + nrm[1] * (hR * 0.5 + 0.6))
        sh.text(txt, m_[0], m_[1], h=hR, rot=rot, layer='DIM', occ=False)
        sh.tocc.append((m_[0] - wR / 2 - 0.5, m_[1] - wR / 2 - 0.5, m_[0] + wR / 2 + 0.5, m_[1] + wR / 2 + 0.5)); sh.lsegs.append((at_, e_))
    if not nodim and job[-1] and rlab and not skipv:
        if not hasattr(sh,'radius_groups'):sh.radius_groups={}
        sh.radius_groups[id(job[0])]=(len(rlab),list(sh.m)[radius_start:])
    out = []
    for m in (marks or []):                                             # 展开坐标 → 成形图上的点(按各边外形长度比例)
        i = max(k for k in range(len(flat)) if ps[k] <= m + 1e-6) if m > 0 else 0; i = min(i, len(flat) - 1)
        d = (m - ps[i]) + ((OS[i - 1] - BA[i - 1] / 2) if i > 0 else 0); f = min(max(d / max(outer[i], 1e-6), 0), 1)
        p, q = Q[i], Q[i + 1]; pt = (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)
        Ls = math.dist(p, q) or 1; nrm = (-(q[1] - p[1]) / Ls, (q[0] - p[0]) / Ls)
        if (pt[0] - cen[0]) * nrm[0] + (pt[1] - cen[1]) * nrm[1] < 0: nrm = (-nrm[0], -nrm[1])
        out.append((pt, nrm))
    if overall and not nodim and not sub:                               # 成品外形总尺寸(最外层)
        xs_ = [q[0] for q in Q]; ys_ = [q[1] for q in Q]; x0_, x1_, y0_, y1_ = min(xs_), max(xs_), min(ys_), max(ys_)
        total_x, total_y = (x1_ - x0_) * S2 + t, (y1_ - y0_) * S2 + t
        pad = t / (2 * S2)
        x0_, y0_, x1_, y1_ = x0_ - pad, y0_ - pad, x1_ + pad, y1_ + pad
        sh.dim((x0_, y0_), (x1_, y0_), (x0_, y0_ - 16), 0, fmt(round(total_x, 1)))
        sh.dim((x0_, y0_), (x0_, y1_), (x0_ - 16, y0_), 90, fmt(round(total_y, 1)))
        sh.occ.add(x0_ - 20, y0_ - 20, x1_ + 2, y1_ + 2)
    ytop = ttl[2] - 2.5; xs_t = (ttl[1] - tw(ttl[0], 3.5) / 2 - 2, ttl[1] + tw(ttl[0], 3.5) / 2 + 2)
    for e in list(sh.m)[n_ent0:]:
        try:
            vs = list(e.virtual_entities()) if e.dxftype() == 'DIMENSION' else [e]
            for v in vs:
                t_ = v.dxftype()
                if t_ == 'LINE': pts_ = [v.dxf.start, v.dxf.end]
                elif t_ in ('TEXT', 'MTEXT'): pts_ = [v.dxf.insert]; pts_ = [(pts_[0][0], pts_[0][1] + 3)]
                elif t_ == 'ARC': pts_ = [(v.dxf.center[0], v.dxf.center[1] + v.dxf.radius)]
                else: continue
                for q in pts_:
                    if xs_t[0] - 20 < q[0] < xs_t[1] + 20: ytop = max(ytop, q[1])
        except Exception: pass
    if sub:
        ctr=((min(x for x,y in Q)+max(x for x,y in Q))/2,(min(y for x,y in Q)+max(y for x,y in Q))/2)
        sh.detail_ring(ctr,max(math.dist(p,ctr) for p in Q)+tt+1,S2)
    sh.text(ttl[0], ttl[1], min(max(ttl[2], ytop + 3), sh.PH - 9), h=3.5)
    view = sh.view(section_start, S2, (cx,cy))
    return dict(S=S2, view=view, Q=Q, marks=out, dets=dets, outer=outer, degs=list(degs), rot=rotd[0])


# ======================= 型材 =======================
def profile_drawing(out_base, info):
    """info: kind(flat|tube|bar), L, b,h | od,wall | d；bevel(True/'K')；ends=[左端角, 右端角](斜切，度，相对垂直端面)；notes_extra"""
    L = info['L']; k = info['kind']; sh = Sheet()
    hh = info['b'] if k == 'flat' else (info['od'] if k == 'tube' else info['d'])
    ends = info.get('ends') or [0, 0]; bevel = info.get('bevel')
    # 比例：截面高在图上 25~45mm 左右；长度放不下就断开
    S = next((s for s in SCALES if hh / s <= 45), SCALES[-1])
    while hh / S < 12 and S > 0.2: S = SCALES[SCALES.index(S) - 1]
    avail = 250
    brk = []
    if L / S > avail:
        e = min(L * 0.3, max(70 * S, hh * 2.2 + 40 * S, max(abs(math.tan(math.radians(a))) * hh for a in ends) + 50 * S))
        brk = [(e, L - e)]
    ph0 = info.get('holes') if k == 'flat' else None                     # 有孔：不断开，所有孔都画出来(RJ 12-12：断开把中间的孔藏了，看着像漏孔)
    cad_only = info.get('_cad_only', False)
    if (cad_only or ph0 or site_rules.rule(os.path.basename(out_base), 'full_length_cad')) and L / S > avail:
        while L / S > 300 and S < 50: S = SCALES[SCALES.index(S) + 1]
        brk = []
    V = View(S, brk, gap=6); pw = V.width(L)
    top = k == 'flat'                                                   # 扁钢加俯视图(看厚度/坡口)
    nh = notes_h(list(STD['tech_profile']) + (info.get('notes_extra') or []) + ['x'] * 2)
    bot = max(66, 10 + nh)
    V.ox = 30 + max(20, (300 - pw) / 2); V.oy = bot + (95 if top else 50) + max(0, (285 - bot - 150 - hh / S) / 2)
    M = V.M
    def endx(x0, a, y):                                                 # 斜切端：端线随 y 偏移
        return x0 + math.tan(math.radians(a)) * (y - hh / 2)
    xl = lambda y: endx(0, ends[0], y); xr = lambda y: endx(L, -ends[1], y) if len(ends) > 1 else L
    parallel_cut=any(ends) and len(ends)==2 and ends[0]==-ends[1] and site_rules.rule(os.path.basename(out_base), 'parallel_end_cut')
    if parallel_cut:
        dx=abs(math.tan(math.radians(ends[0])))*hh*.5
        xl=lambda y:endx(dx,ends[0],y)
        xr=lambda y:endx(L-dx,ends[0],y)
    # 前视
    segs = [(0, L)] if not brk else [(0, brk[0][0]), (brk[0][1], L)]
    for a, b in segs:
        ya, yb = 0, hh
        A = xl(0) if a == 0 else a; B = xr(0) if b == L else b; A2 = xl(hh) if a == 0 else a; B2 = xr(hh) if b == L else b
        sh.line(M(A, 0), M(B, 0)); sh.line(M(A2, hh), M(B2, hh))
        if a == 0: sh.line(M(A, 0), M(A2, hh))
        if b == L: sh.line(M(B, 0), M(B2, hh))
        if k == 'tube':
            w = info['wall']; sh.line(M(max(A, A2) + 0.5, w), M(min(B, B2) - 0.5, w), 'HIDDEN'); sh.line(M(max(A, A2) + 0.5, hh - w), M(min(B, B2) - 0.5, hh - w), 'HIDDEN')
    for a, b in brk:
        for x in (a, b): sh.wave(M(x, 0)[0], M(0, 0)[1] - 1.5, M(0, hh)[1] + 1.5)
    if k != 'flat': sh.line((M(0, hh / 2)[0] - 3, M(0, hh / 2)[1]), (M(L, hh / 2)[0] + 3, M(0, hh / 2)[1]), 'CENTER')
    sh.occ.add(V.ox, V.oy, V.ox + pw, V.oy + hh / S)
    sh.text(sc_txt(S), V.ox + pw / 2, V.oy + hh / S + 22, h=3.5)
    # 长度：最长边
    lo = min(xl(0), xl(hh)); hi = max(xr(0), xr(hh))
    yl = 0 if xl(0) <= xl(hh) else hh; yr = 0 if xr(0) >= xr(hh) else hh
    Lc = L + (STD['bevel_shrink'] if bevel else 0)
    txt = fmt(L) if not bevel else '%s(下料 %s)' % (fmt(L), fmt(Lc))
    sh.dim(M(lo, yl), M(hi, yr), (V.ox, V.oy - 10), 0, txt); sh.occ.add(V.ox, V.oy - 12, V.ox + pw, V.oy - 6)
    if any(ends):
        sl = min(xr(0), xr(hh)) - max(xl(0), xl(hh))
        if parallel_cut:
            sh.dim(M(xl(hh), hh), M(xr(hh), hh), (V.ox, V.oy + hh / S + 9), 0, fmt(round(xr(hh)-xl(hh), 1)))
        elif abs(sl - (hi - lo)) > 0.5:
            sh.dim(M(max(xl(0), xl(hh)), hh if xl(hh) >= xl(0) else 0), M(min(xr(0), xr(hh)), hh if xr(hh) <= xr(0) else 0), (V.ox, V.oy + hh / S + 9), 0, fmt(round(sl, 1)))
        for x0, a, sgn in ((0, ends[0], 1), (L, ends[1] if len(ends) > 1 else 0, -1)):
            if not a: continue
            ya, yb = (0, hh) if (xl if sgn > 0 else xr)(0) < (xl if sgn > 0 else xr)(hh) else (hh, 0)
            c = M((xl if sgn > 0 else xr)(ya), ya); o = M((xl if sgn > 0 else xr)(yb), yb)
            r = min(max(hh / S * 1.6, 12), 26); ux, uy = (o[0] - c[0]), (o[1] - c[1])      # 角度标注拉到管外(工程师 12-08); ul = math.hypot(ux, uy); ux, uy = ux / ul, uy / ul
            ul = math.hypot(ux, uy) or 1; ux, uy = ux/ul, uy/ul
            vy = 1 if o[1] > c[1] else -1
            p1 = (c[0] + ux * r, c[1] + uy * r); p2 = (c[0], c[1] + vy * r)
            v1, v2 = ((ux, uy), (0, vy)) if ((math.degrees(math.atan2(vy, 0) - math.atan2(uy, ux))) % 360) <= 180 else ((0, vy), (ux, uy))
            mm = (v1[0] + v2[0], v1[1] + v2[1]); ml = math.hypot(*mm) or 1
            if abs(a) < 10:                                                 # 小角度：角度尺寸会拉出长界线，改用引线标注
                sh.leader(((c[0] + o[0]) / 2, (c[1] + o[1]) / 2), '端面斜 %s°' % fmt(abs(a)), pref=[120 if sgn > 0 else 60, 135 if sgn > 0 else 45], h=2.5)
            else:
                sh.adim(c, (c[0] + v1[0] * r, c[1] + v1[1] * r), (c[0] + v2[0] * r, c[1] + v2[1] * r), (c[0] + mm[0] / ml * r * 1.15, c[1] + mm[1] / ml * r * 1.15))
    sh.dim(M(L, 0) if not ends[-1] else M(max(xr(0), xr(hh)), 0), M(L, hh) if not ends[-1] else M(max(xr(0), xr(hh)), hh), (V.ox + pw + 8, V.oy), 90, ('Ø' if k != 'flat' else '') + fmt(hh))
    ph = info.get('holes') if k == 'flat' else None                      # 扁钢上的螺纹盲孔(工程师 12-09：件1.11/1.12 按打压螺孔布置图加 M8↧8/10)
    hx = []
    if ph:
        n_, p_ = int(ph['n']), float(ph['pitch']); x0_ = (L - (n_ - 1) * p_) / 2; hx = [x0_ + i_ * p_ for i_ in range(n_)]
        yh = hh - float(ph['edge']); dM = float(ph['tap'][1:]); dd = float(ph.get('drill_d') or TAPDRILL.get(ph['tap'], dM * 0.85))
        vis = [x for x in hx if not any(a < x < b for a, b in brk)]
        for x in vis:
            c_ = M(x, yh); sh.circle(c_, dd / 2 / S); sh.m.add_arc(c_, dM / 2 / S, 0, 270, dxfattribs={'layer': 'THIN'})
            e_ = dM / 2 / S + 1.5; sh.line((c_[0] - e_, c_[1]), (c_[0] + e_, c_[1]), 'CENTER'); sh.line((c_[0], c_[1] - e_), (c_[0], c_[1] + e_), 'CENTER')
        by = V.oy + hh / S + 7
        sh.dim(M(0, hh), M(hx[0], yh), (V.ox, by), 0, fmt(round(hx[0], 1)))
        if n_ > 1: sh.dim(M(hx[0], yh), M(hx[-1], yh), (V.ox, by), 0, '%d×%s=%s' % (n_ - 1, fmt(p_), fmt((n_ - 1) * p_)))
        sh.dim(M(hx[-1], yh), M(L, hh), (V.ox, by), 0, fmt(round(L - hx[-1], 1)))
        sh.dim(M(hx[0], yh), M(hx[0], hh), (M(hx[0], 0)[0] - 7, V.oy), 90, fmt(ph['edge']))
        sh.occ.add(V.ox, V.oy + hh / S, V.ox + pw, by + TH + 2)
        lab = '%d-%s↧%s 孔↧%s' % (n_, ph['tap'], fmt(ph['thread_depth']), fmt(ph['drill_depth']))
        sh.leader((M(vis[0], yh)[0] + dM / 2 / S * 0.7, M(vis[0], yh)[1] - dM / 2 / S * 0.7), lab, pref=[-45, -135, -60])
        info['notes_extra'] = (info.get('notes_extra') or []) + ['%d-%s 螺纹盲孔：底孔 Ø%s 钻深 %s，螺纹深 %s；孔在 %s 宽面上，孔中心距%s %s%s' % (
            n_, ph['tap'], fmt(dd), fmt(ph['drill_depth']), fmt(ph['thread_depth']), fmt(hh), ph.get('edge_ref') or '一侧长边', fmt(ph['edge']), ('；' + ph['note']) if ph.get('note') else '')]
    # 俯视(扁钢厚度)
    if top:
        hv = info['h']; V2 = View(S, brk, gap=6); V2.ox = V.ox; V2.oy = V.oy - 30 - hv / S
        N = V2.M
        rf = (1.0 if hv <= 5 else 2.5); c = (hv - rf) / 2 if bevel else 0      # K 坡口：端头成锥形(工程师 12-08：之前画成凹槽是反的)
        vb = bevel == 'V'
        if vb: c = hv - rf                                              # V 形(单边)坡口：上面一侧 45°，下面留钝边(RJ 12-12：以原图为准，不做 K 形)
        for a, b in segs:
            if vb:
                a0 = (a if a else 0) + (c if not a else 0); b0 = b - (c if b == L else 0)
                sh.line(N(a if a else 0, 0), N(b, 0)); sh.line(N(a0, hv), N(b0, hv))
                if a == 0: sh.line(N(0, 0), N(0, rf))
                if b == L: sh.line(N(L, 0), N(L, rf))
                continue
            a0 = (a if a else 0) + (c if not a else 0); b0 = b - (c if b == L else 0)
            sh.line(N(a0, 0), N(b0, 0)); sh.line(N(a0, hv), N(b0, hv))
            if a == 0: sh.line(N(0, c), N(0, hv - c))
            if b == L: sh.line(N(L, c), N(L, hv - c))
        for a, b in brk:
            for x in (a, b): sh.wave(N(x, 0)[0], N(0, 0)[1] - 1.5, N(0, hv)[1] + 1.5)
        sh.dim(N(L, 0), N(L, hv), (V2.ox + pw + 8, V2.oy), 90, fmt(hv), (V2.ox + pw + 8 - 0.7 - TH / 2, V2.oy + hv / S + 2 + tw(fmt(hv)) / 2) if hv / S < 8 else None)
        for x in [x for x in hx if not any(a < x < b for a, b in brk)]:   # 盲孔：虚线画底孔深、螺纹深(从正面钻进)
            dr = float(ph['drill_depth']); tr = float(ph['thread_depth'])
            for sx_ in (-1, 1):
                sh.line(N(x + sx_ * dd / 2, 0), N(x + sx_ * dd / 2, dr), 'HIDDEN'); sh.line(N(x + sx_ * dM / 2, 0), N(x + sx_ * dM / 2, tr), 'HIDDEN')
                sh.line(N(x + sx_ * dd / 2, dr), N(x, dr + dd / 2 * 0.6), 'HIDDEN')
        sh.occ.add(V2.ox, V2.oy, V2.ox + pw, V2.oy + hv / S)
        if vb:                                                          # V 形(单边)坡口
            for x0, sg in ((0, 1), (L, -1)):
                sh.line(N(x0 + sg * c, hv), N(x0, rf)); sh.line(M(x0 + sg * c, 0), M(x0 + sg * c, hh))
            for x0_ in (0, L):
                q = N(x0_ + (c / 2 if x0_ == 0 else -c / 2), (hv + rf) / 2); sh.leader(q, 'V形坡口 45°', pref=[120 if x0_ == 0 else 60, 135 if x0_ == 0 else 45], h=2.5)
            q = N(L, hv / 2); vdet(sh, hv, (V.ox + pw + 30, V2.oy - 12), mark=((q[0] - 1, q[1]), max(hv / S * 1.3, 5)))
        elif bevel:                                                     # K 形坡口：两端在厚度方向两侧各开 45°，中间留钝边 2~3
            for x0, sg in ((0, 1), (L, -1)):
                sh.line(N(x0 + sg * c, 0), N(x0, c)); sh.line(N(x0 + sg * c, hv), N(x0, hv - c))
                sh.line(M(x0 + sg * c, 0), M(x0 + sg * c, hh))                  # 主视图上坡口与平面的交线
            for x0_, nm_ in ((0, '左'), (L, '右')):
                q = N(x0_ + (c / 2 if x0_ == 0 else -c / 2), hv - c / 2); sh.leader(q, '坡口 K45°', pref=[120 if x0_ == 0 else 60, 135 if x0_ == 0 else 45], h=2.5)
            q = N(L, hv / 2); kdet(sh, hv, (V.ox + pw + 30, V2.oy - 12), mark=((q[0] - 1, q[1]), max(hv / S * 1.3, 5)))
    # 截面
    cx = min(395, V.ox + pw + 45); cy = V.oy + hh / S / 2
    if top and bevel: cx = min(395, V.ox + pw + 50); cy = V.oy + hh / S + 20
    view_start = len(sh.m)
    S3 = S
    if k == 'flat':
        b, h = info['b'], info['h']; S3 = next((s for s in SCALES if b / s <= 32), S)
        sh.pl([(cx - b / S3 / 2, cy - h / S3 / 2), (cx + b / S3 / 2, cy - h / S3 / 2), (cx + b / S3 / 2, cy + h / S3 / 2), (cx - b / S3 / 2, cy + h / S3 / 2)], True)
        sh.text('截面 ' + sc_txt(S3), cx, cy + h / S3 / 2 + 7, 3)
    else:
        S3 = S if parallel_cut and site_rules.rule(os.path.basename(out_base), 'full_length_cad') else next((s for s in SCALES if hh / s <= 32), S)
        r = hh / S3 / 2; sh.circle((cx, cy), r)
        if k == 'tube':
            ri = r - info['wall'] / S3; sh.circle((cx, cy), ri)
            sh.m.add_diameter_dim(center=(cx, cy), radius=r, angle=45, text='Ø%s' % fmt(hh), dimstyle='SX', dxfattribs={'layer': 'DIM'}).render()
            sh.leader((cx, cy - ri - info['wall'] / S3 / 2), '壁厚 %s' % fmt(info['wall']), pref=[-60])
        sh.line((cx - r - 2, cy), (cx + r + 2, cy), 'CENTER'); sh.line((cx, cy - r - 2), (cx, cy + r + 2), 'CENTER')
        sh.text('截面 ' + sc_txt(S3), cx, cy + r + 7, 3)
    sh.view(view_start, S3, (cx,cy))
    if info.get('ushape'):
        view_start = len(sh.m)                                            # U 形折弯(把手)：成形图
        uw, uh, ur = info['ushape']; d = hh; Su = next((s_ for s_ in SCALES if uw / s_ <= 150 and uh / s_ <= 70), 2)
        ox_, oy_ = 60, max(bot + 8, V.oy - 40 - uh / Su - 30)
        c = d / 2; rc = ur + c; yc = uh - c - rc; xc1 = c + rc; xc2 = uw - c - rc
        def P(x, y): return (ox_ + x / Su, oy_ + y / Su)
        for o in (c, -c):                                               # 外轮廓 / 内轮廓
            pts = [(c - o, 0), (c - o, yc)]
            pts += [(xc1 + (rc + o) * math.cos(math.pi - k * math.pi / 20), yc + (rc + o) * math.sin(math.pi - k * math.pi / 20)) for k in range(1, 11)]
            pts += [(xc2 + (rc + o) * math.cos(math.pi / 2 - k * math.pi / 20), yc + (rc + o) * math.sin(math.pi / 2 - k * math.pi / 20)) for k in range(0, 11)]
            pts += [(uw - c + o, 0)]
            sh.pl([P(*q) for q in pts])
        sh.line(P(0, 0), P(d, 0)); sh.line(P(uw - d, 0), P(uw, 0))
        sh.dim(P(0, uh), P(uw, uh), (P(0, uh)[0], P(0, uh)[1] + 8), 0, fmt(uw))
        sh.dim(P(0, 0), P(0, uh), (P(0, 0)[0] - 8, P(0, 0)[1]), 90, fmt(uh))
        sh.leader(P(d + ur * 0.3, uh - d - ur * 0.3), '2-R%s' % fmt(ur), pref=[-45])          # 两个弯同一个 R
        sh.text('折弯成形图  ' + sc_txt(Su), P(uw / 2, 0)[0], P(0, uh)[1] + 16, h=3.5)
        sh.occ.add(P(0, 0)[0] - 10, P(0, 0)[1], P(uw, 0)[0] + 2, P(0, uh)[1] + 18)
        sh.view(view_start, Su, P(uw/2,uh/2))
    notes = list(STD['tech_profile']) + (info.get('notes_extra') or [])
    if info.get('ushape'): notes.append('圆钢下料长 %s(展开长)，冷弯成 U 形，内弯半径 R%s；两腿平行、等长' % (fmt(L), fmt(info['ushape'][2])))
    if any(ends): notes[1:2] = ['端头按图示角度斜切，去毛刺']
    if bevel == 'V': notes.append('两端上面开单边 V 形坡口 45°，下面留钝边 %smm(与相邻扁钢对接成 V 形坡口，见节点 A)；' % ('1' if info.get('h', 9) <= 5 else '2~3') + '下料长度加 %s(焊接收缩)，焊后总长 %s' % (fmt(STD['bevel_shrink']), fmt(L)))
    elif bevel: notes.append('两端开 K 形坡口(两面各 45°)，中间留钝边 %smm；' % ('1' if info.get('h', 9) <= 5 else '2~3') + '下料长度加 %s(焊接收缩)，焊后总长 %s' % (fmt(STD['bevel_shrink']), fmt(L)))
    try:                                                                # 斜切端的管/型材轴测图生成有问题(工程师 12-09：看不懂)，主视+截面已表达清楚，不画
        if info.get('ushape') or (k=='tube' and not any(ends) and info.get('wall')): sh.profile_job=info
        elif not any(info.get('ends') or []): fill_iso(sh, profile_mesh(info), notes_h(notes), forward=(-1.0, 1.2, -0.9))
    except Exception as e: print('轴测图失败', repr(e)[:120])
    sh.frame(dict(info, S=S, notes=notes))
    replay = (lambda: profile_drawing(out_base, dict(info, _cad_only=True))) if brk else None
    sh.save(out_base, redraw=replay, cad_only=cad_only)
    return S

def profile_mesh(info):
    """型材三维(轴测图用)：截面沿 X 拉长，端头按斜切角剪切"""
    from hlr import extrude_mesh
    L = info['L']; k = info['kind']; ends = info.get('ends') or [0, 0]
    if k == 'flat': b, h = info['b'], info['h']; prof = [[-b / 2, -h / 2], [b / 2, -h / 2], [b / 2, h / 2], [-b / 2, h / 2]]; holes = []
    else:
        d = info['od'] if k == 'tube' else info['d']; a = np.linspace(0, 2 * np.pi, 24, endpoint=False)
        prof = [[d / 2 * math.cos(t), d / 2 * math.sin(t)] for t in a]
        holes = [{'c': [0, 0], 'r': d / 2 - info['wall']}] if k == 'tube' else []
    V, F, E = extrude_mesh({'profile': prof, 'holes': holes, 'depth': L})
    y = V[:, 1]; z = V[:, 2]; z = np.where(z < L / 2, z + math.tan(math.radians(ends[0])) * y, z - math.tan(math.radians(ends[1] if len(ends) > 1 else 0)) * y)
    W = np.c_[z, V[:, 0], y]                                            # 长度 → X，截面宽 → Y，截面高 → Z
    N = np.cross(W[F[:, 1]] - W[F[:, 0]], W[F[:, 2]] - W[F[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
    return [dict(path='p', V=W, F=F, Ef=E, Es=np.zeros((0, 2), np.int64), f1=np.zeros(0, np.int64), f2=np.zeros(0, np.int64), N=N)]

def split_overview(dxf_in, out_base, info, kind, cuts, piece_names):
    """拆分总图(工程师 12-07 第 3 轮)：只标拆分位置、每块大小和总尺寸；孔位/折弯/外形细节看各块零件图"""
    from asm3d import read_flat
    F = read_flat(dxf_in); poly = F['poly']; x0, y0, x1, y1 = poly.bounds; W, H = snap(x1 - x0), snap(y1 - y0)
    poly = translate(poly, -x0, -y0); circ = [(x - x0, y - y0, r) for x, y, r in F['circles']]
    bends = [(k, p - (x0 if k == 'v' else y0)) for k, p in F['bends']]; cs = [snap(c - (x0 if kind == 'v' else y0)) for c in cuts]
    rot = H > W * 1.25
    if rot:
        poly = srotate(poly, -90, origin=(0, 0)); a0, b0, _, _ = poly.bounds; poly = translate(poly, -a0, -b0)
        circ = [(y, W - x, r) for x, y, r in circ]; bends = [('h' if k == 'v' else 'v', W - p if k == 'v' else p) for k, p in bends]
        kind, cs = ('h', [W - c for c in cs]) if kind == 'v' else ('v', cs); W, H = H, W
    t = info.get('t') or 0; notes = ['本图为拆分总图：只表示拆块位置、每块大小和总尺寸；外形、孔位、折弯尺寸见各块零件图(%s)' % '、'.join(piece_names),
                                     '拼缝 %d 处：%s，135(MAG) 两面焊透，焊后磨平；拼焊后整体复核总尺寸和对角线' % (len(cs), 'K 形坡口(两面各 45°)、钝边 %s' % ('1' if t <= 5 else '2~3')),
                                     '各块先下料、折弯(见各块零件图)，再按成品侧视图组对拼焊；成品尺寸以成品侧视图为准(外形尺寸，K=%s 推算)' % K_FACTOR] + (['本图长边水平摆放'] if rot else [])
    degs = (info.get('fold') or {}).get('deg')
    side_ok = bool(degs and len(degs) == len(F['bends']) and bends and all(b[0] == kind for b in bends))
    size = 'A3'; PW_, PH_ = 420.0, 297.0                               # 统一 A3(RJ 12-09)：成品侧视图/焊接视图放第 2 张
    WB = PW_ - 59 - 7 - 34
    nh = notes_h(notes); bot = max(66, 10 + nh); AH = PH_ - 13 - bot - 40
    S = next((s_ for s_ in SCALES if W / s_ <= WB and H / s_ <= AH), SCALES[-1])
    sh = Sheet(size); V = View(S); V.ox = 29 + 30 + (WB - W / S) / 2; V.oy = bot + 26 + (AH - H / S) / 2; M = V.M
    for rg in [poly.exterior] + list(poly.interiors): sh.pl([M(*p) for p in rg.coords], True)
    sh.paper_holes = [sh.circle(M(x, y), r / S, 'THIN') for x, y, r in circ]
    for k, p in bends:
        if k == 'v': sh.line(M(p, 0), M(p, H), 'BEND')
        else: sh.line(M(0, p), M(W, p), 'BEND')
    edges = [0.0] + sorted(cs) + [W if kind == 'v' else H]
    for c in cs:
        a_, b_ = (M(c, -4 * S), M(c, H + 4 * S)) if kind == 'v' else (M(-4 * S, c), M(W + 4 * S, c))
        sh.pl([a_, b_], layer='OUT', const_width=0.6); sh.text('拼缝', b_[0], b_[1] + 2, h=2.5, align='BOTTOM_CENTER')
    D = DimSet(); side = 'b' if kind == 'v' else 'l'
    for a_, b_ in zip(edges, edges[1:]): D.add(side, a_, b_, None, None, prio=0)
    D.add('b', 0, W, None, None, prio=3); D.add('l', 0, H, None, None, prio=3)
    depS = D.layout(V, W, H); D.render(sh, V, W, H)
    sh.occ.add(V.ox, V.oy, V.ox + W / S, V.oy + H / S)
    for i, (a_, b_) in enumerate(zip(edges, edges[1:])):
        c = M((a_ + b_) / 2, H / 2) if kind == 'v' else M(W / 2, (a_ + b_) / 2)
        p0 = M(a_, 0) if kind == 'v' else M(0, a_); p1 = M(b_, H) if kind == 'v' else M(W, b_)      # 这一块的范围(图纸坐标)
        geo_ = []
        for e in sh.m.query('CIRCLE LINE LWPOLYLINE'):
            if e.dxftype() == 'CIRCLE': cc = e.dxf.center; rr = e.dxf.radius; geo_.append((cc[0] - rr, cc[1] - rr, cc[0] + rr, cc[1] + rr))
            elif e.dxftype() == 'LINE': geo_.append((min(e.dxf.start[0], e.dxf.end[0]), min(e.dxf.start[1], e.dxf.end[1]), max(e.dxf.start[0], e.dxf.end[0]), max(e.dxf.start[1], e.dxf.end[1])))
        def free_(q):                                                   # 件号圈 + 尺寸字那一块没有孔、线(孔阵中间不放，工程师 12-09 自检)
            bx = (q[0] - 11, q[1] - 10, q[0] + 11, q[1] + 4.5)
            return not any(not (bx[2] < g[0] or bx[0] > g[2] or bx[3] < g[1] or bx[1] > g[3]) and (g[2] - g[0] < 30 or g[3] - g[1] < 30) for g in geo_)
        cands_ = sorted(((p0[0] + (p1[0] - p0[0]) * fx, p0[1] + (p1[1] - p0[1]) * fy) for fx in [k / 20 for k in range(2, 19)] for fy in [k / 20 for k in range(2, 19)]), key=lambda q: math.dist(q, c))
        c2 = next((q for q in cands_ if free_(q)), None)
        wpc = b_ - a_; sz = '%s×%s' % (fmt(wpc), fmt(H)) if kind == 'v' else '%s×%s' % (fmt(W), fmt(wpc))
        if c2 is None:                                                  # 整块都是孔：件号用引线圈拉到视图外，尺寸写在圈旁
            bp = sh.balloon(c, i + 1, pref=(40, 140, -40, -140))
            if bp: sh.text(sz, bp[0], bp[1] - 5.5, h=2.5, align='TOP_CENTER'); continue
            c2 = c
        c = c2
        sh.circle(c, 4, 'DIM'); sh.text(str(i + 1), c[0], c[1], h=3.5)
        sh.text(sz, c[0], c[1] - 6.5, h=2.5, rot=0 if (wpc / S > 22 or kind == 'h') else 90, align='TOP_CENTER' if (wpc / S > 22 or kind == 'h') else 'MIDDLE_RIGHT')
    sh.text('拆分总图  ' + sc_txt(S), V.ox + W / S / 2, V.oy + H / S + 18, h=3.5)
    sh1 = sh; sh2 = None
    if side_ok:                                                         # 成品侧视图(工程师 12-08)：拼焊折弯后的截面、成品尺寸、拼缝焊接 —— A3 第 2 张
        try:
            sh2 = sh = Sheet('A3'); notes2 = ['成品侧视图为拼焊、折弯后的外形尺寸(K=%s 推算)；拼缝 %d 处见焊接视图' % (K_FACTOR, len(cs)), '折弯内圆角 R%s(以原图为准)' % fmt(info.get('bend_r') or 0) if info.get('bend_r') else '折弯内圆角按零件图', '拼缝：K 形坡口(两面各 45°)，135(MAG) 两面焊透，焊后磨平；拼焊后复核总尺寸和对角线']
            bot2 = max(66, 10 + notes_h(notes2))
            order = sorted(range(len(bends)), key=lambda i: bends[i][1]); dd = [degs[i] for i in order]
            if rot and kind == 'h': dd = dd[::-1]
            rc = (29, bot2 + 4, 240, sh.PH - 14)
            if rc:
                Lb = W if kind == 'v' else H; R_in = info.get('bend_r') or {3: 4, 4: 5, 5: 6, 6: 8}.get(int(round(t)), max(t, 2) * 1.3)
                bv = bend_view(sh, [bends[i][1] for i in order], Lb, t, dd, R_in, (rc[0], rc[1] + 8, rc[2], rc[3]), marks=cs, title='成品侧视图(拼焊、折弯后)', overall=True, cdet=True)
                da = (245, 160, sh.PW - 8, sh.PH - 14); nd = len(bv['dets'])
                for j, d_ in enumerate(bv['dets']):                     # 局部放大图：短边 + 两侧各带一段相邻边(截断)
                    o_, g_ = bv['outer'], bv['degs']; i0, i1 = d_['i0'], d_['i1']; k0 = max(i0 - 1, 0); k1 = min(i1 + 1, len(o_) - 1)
                    nb = max(sum(o_[i0:i1 + 1]) * 0.3, 40); segs = [(min(o_[k], nb) if (k < i0 or k > i1) else o_[k]) for k in range(k0, k1 + 1)]
                    nol = [k - k0 for k in range(k0, k1 + 1) if k < i0 or k > i1]
                    h_ = (da[3] - da[1]) / max(nd, 1); ar = (da[0], da[3] - (j + 1) * h_, da[2], da[3] - j * h_)   # 上下排，每个放大图用满宽
                    if ar[3] - ar[1] < 45: break
                    bend_view(sh, [], 0, t, [], R_in, ar, title=d_['nm'] + ('(上下两处对称)' if d_['sym'] else ''), overall=True,
                              sub=dict(outer=segs, degs=g_[k0:k1], a0=sum(math.radians(x) for x in g_[:k0]), rot=bv['rot'], nolab=nol))
                for k_, (pt, nrm) in enumerate(bv['marks']):
                    a_ = (pt[0] - nrm[0] * 2.5, pt[1] - nrm[1] * 2.5); b_ = (pt[0] + nrm[0] * 2.5, pt[1] + nrm[1] * 2.5)
                    sh.pl([a_, b_], layer='OUT', const_width=0.6)
                sh.text('粗短线 = 拼缝(共 %d 处)，焊接见焊接视图' % len(cs), (rc[0] + rc[2]) / 2, min(q[1] for q in bv['Q']) - 24, h=2.5)
                # 焊接视图(RJ 12-09：尺寸和焊接符号分两个图标，不交错压字)：只画截面 + 拼缝 + 焊接符号
                wa = (245, 84, sh.PW - 8, 158)
                if wa[3] - wa[1] > 60:
                    bw = bend_view(sh, [bends[i][1] for i in order], Lb, t, dd, R_in, wa, marks=cs, title='焊接视图(拼焊、折弯后)', overall=True, nodim=True)
                    weld_start = len(sh.m)
                    for k_, (pt, nrm) in enumerate(bw['marks']):
                        a_ = (pt[0] - nrm[0] * 2.5, pt[1] - nrm[1] * 2.5); b_ = (pt[0] + nrm[0] * 2.5, pt[1] + nrm[1] * 2.5)
                        sh.pl([a_, b_], layer='OUT', const_width=0.6)
                        butt_sym(sh, (pt[0] + nrm[0] * 0.6, pt[1] + nrm[1] * 0.6), t)
                    sh.text('粗短线 = 拼缝(共 %d 处)，焊后磨平' % len(cs), (wa[0] + wa[2]) / 2, min(q[1] for q in bw['Q']) - 20, h=2.5)
                    sh.view(weld_start, bw['S'], bw['view'][1:])
                else:
                    for k_, (pt, nrm) in enumerate(bv['marks']): butt_sym(sh, (pt[0] + nrm[0] * 0.6, pt[1] + nrm[1] * 0.6), t)
        except Exception as e: print('成品侧视图失败', repr(e)[:160]); sh2 = None
    sh = sh1
    try: fill_iso(sh, part_meshes(dxf_in, t, degs if degs and len(degs) == len(F['bends']) else None), nh)
    except Exception as e: print('轴测图失败', repr(e)[:120])
    ns = 2 if sh2 else 1
    sh.frame(dict(info, S=S, notes=notes, sheets=ns, sheet_no=1)); sh.save(out_base)
    if sh2:
        import fitz
        main_scale = bv['S']
        sh2.frame(dict(info, S=main_scale, notes=notes2, sheets=2, sheet_no=2)); sh2.save(out_base + '_成品')
        d1 = fitz.open(out_base + '.pdf'); d2 = fitz.open(out_base + '_成品.pdf'); d1.insert_pdf(d2); d1.save(out_base + '.tmp.pdf'); d1.close(); d2.close()
        os.replace(out_base + '.tmp.pdf', out_base + '.pdf'); os.remove(out_base + '_成品.pdf')
    return S


def frame_weld_drawing(dxf_in, out_base, info, w, tags=(('A', '上下条料(通长)'), ('B', '左右条料(夹在 A 之间)'))):
    """条料组焊的框形厚板 —— 组焊总图(工程师 12-09)：
    - 画外形、开口、4 条对接焊缝(条料分界线)，焊缝标对接焊符号(n 处)；
    - 孔位在条料零件图上已标，这里只标跨焊缝的两孔孔距(焊缝两侧最近的两个孔)和首尾两孔总距，再加外形、开口尺寸"""
    from asm3d import read_flat
    F = read_flat(dxf_in); poly = F['poly']; t = info.get('t') or 0
    x0, y0, X1, Y1 = poly.bounds; W, H = X1 - x0, Y1 - y0
    poly = translate(poly, -x0, -y0); circles = [(x - x0, y - y0, r) for x, y, r in F['circles']]
    notes = list(STD['tech_plate']) + list(info.get('notes_extra') or []) + [
        '本件由条料 A(上下 2 根通长)、B(左右 2 根夹在 A 之间)组焊；4 处对接焊缝开 K 形坡口焊透、磨平，焊后校平',
        '孔位见条料零件图；本图只标跨焊缝孔距和首尾孔总距(焊后检查)']
    sh = Sheet('A3'); bot_y = max(66, 10 + notes_h(notes)); top_y = sh.PH - 13
    AW, AH = sh.PW - 36 - 110, top_y - bot_y - 10                          # 右边留给轴测图
    S = next((s for s in SCALES if W / s + 60 <= AW and H / s + 50 <= AH), SCALES[-1])
    V = View(S); V.ox = 29 + 34 + max(0, AW - W / S - 60) * 0.4; V.oy = bot_y + 26 + max(0, AH - H / S - 50) * 0.5; M = V.M
    for rg in [poly.exterior] + list(poly.interiors): sh.pl([M(*p) for p in list(rg.coords)[:-1]], True)
    seams = [((0, w), (w, w)), ((W - w, w), (W, w)), ((0, H - w), (w, H - w)), ((W - w, H - w), (W, H - w))]
    for a, b in seams: sh.line(M(*a), M(*b))
    sh.line(M(-6 * S, H / 2), M(W + 6 * S, H / 2), 'CENTER'); sh.line(M(W / 2, -6 * S), M(W / 2, H + 6 * S), 'CENTER')
    for x, y, r in circles:
        c_ = M(x, y); sh.circle(c_, r / S)
        if info.get('tap'):
            dM = float(info['tap'][1:]); sh.m.add_arc(c_, dM / 2 / S, 0, 270, dxfattribs={'layer': 'THIN'})
    def free(ax_, fix, lo, hi):                                         # 条料中线上离孔最远的位置放字母
        cs = [c for c in circles if abs((c[1] if ax_ == 'x' else c[0]) - fix) < w]
        return max((v for v in (lo + (hi - lo) * k / 40 for k in range(1, 40)) if abs(v - (lo + hi) / 2) > 6 * S), key=lambda v: min([abs((c[0] if ax_ == 'x' else c[1]) - v) for c in cs] + [1e9]) - 0.001 * abs(v - (lo + hi) / 2))
    for yy in (H - w / 2, w / 2): sh.text('A', *M(free('x', yy, W * 0.25, W * 0.75), yy), h=3.5)
    for xx in (w / 2, W - w / 2): sh.text('B', *M(xx, free('y', xx, H * 0.25, H * 0.75)), h=3.5)
    sh.occ.add(*M(-2, -2), *M(W + 2, H + 2))
    # 尺寸：左边 —— 跨焊缝孔距(里层)、首尾孔总距、外形高；下边 —— 外形宽；上边/右边 —— 开口
    col = sorted([c for c in circles if c[0] < w], key=lambda c: c[1]); row = sorted([c for c in circles if c[1] > H - w], key=lambda c: c[0])
    xl = M(0, 0)[0]; yb = M(0, 0)[1]
    def vdim(p, q, lane, txt=None): sh.dim(M(*p), M(*q), (xl - 8 - 6 * lane, 0), 90, txt or fmt(abs(q[1] - p[1])))
    def hdim(p, q, lane, top=False): yy = (M(0, H)[1] + 8 + 6 * lane) if top else (yb - 8 - 6 * lane); sh.dim(M(*p), M(*q), (0, yy), 0, fmt(abs(q[0] - p[0])))
    for ys in (w, H - w):                                                 # 焊缝两侧最近的两孔
        lo = [c for c in col if c[1] < ys]; hi = [c for c in col if c[1] > ys]
        if lo and hi: vdim((lo[-1][0], lo[-1][1]), (hi[0][0], hi[0][1]), 0)
    if len(col) > 1: vdim((col[0][0], col[0][1]), (col[-1][0], col[-1][1]), 1)
    vdim((0, 0), (0, H), 2)
    if len(row) > 1: hdim((row[0][0], row[0][1]), (row[-1][0], row[-1][1]), 0, top=True)
    hdim((0, 0), (W, 0), 0)
    if poly.interiors:
        ix0, iy0, ix1, iy1 = Polygon(poly.interiors[0]).bounds
        yy_ = M(0, iy0)[1] + 8; xx_ = M(ix1, 0)[0] - 8                    # 数字避开中心线(放在 30% 处)
        sh.dim(M(ix0, iy0), M(ix1, iy0), (0, yy_), 0, fmt(ix1 - ix0), (M(ix0 + 0.3 * (ix1 - ix0), 0)[0], yy_ + 0.7 + TH / 2))
        sh.dim(M(ix1, iy0), M(ix1, iy1), (xx_, 0), 90, fmt(iy1 - iy0), (xx_ - 0.7 - TH / 2, M(0, iy0 + 0.3 * (iy1 - iy0))[1]))
    n_ = len(circles)
    if n_ and info.get('tap'):
        hp = max(circles, key=lambda c: c[0] + c[1]); c_ = M(hp[0], hp[1]); r_ = hp[2] / S
        sh.leader((c_[0] + r_ * 0.7, c_[1] + r_ * 0.7), '%d-%s 通' % (n_, info['tap']), pref=[40, 60, 20])
    butt_sym(sh, M(w / 2, H - w), t, n=4)
    sh.text(sc_txt(S), M(W / 2, H)[0], M(0, H)[1] + 22, h=3.5)
    try: fill_iso(sh, part_meshes(dxf_in, t, None), notes_h(notes))
    except Exception as e: print('轴测图失败', repr(e)[:120])
    sh.frame(dict(info, S=S, notes=notes)); sh.save(out_base)
    return S

@category('SYMBOL')
def butt_sym(sh, at, t, n=1, proc='135'):
    """ISO 2553 对接焊缝：拼接板一律 K 形坡口(工程师 12-08：t≤5 钝边 1，t>5 钝边 2~3)；尾部写焊接方法"""
    Lr = 22; tail = proc + ('  %d处' % n if n > 1 else '')
    for R_ in (12, 17, 23, 30, 38, 47, 58, 70):
        for ang in (60, 120, -60, -120, 35, 145, -35, -145, 80, 100, -80, -100):
            ex = at[0] + R_ * math.cos(math.radians(ang)); ey = at[1] + R_ * math.sin(math.radians(ang)); d = 1 if math.cos(math.radians(ang)) > 0 else -1
            Lt = tw(tail, 2.5) + 3; x0, x1 = sorted((ex, ex + d * (Lr + Lt)))
            if not (28 < x0 and x1 < sh.PW - 8 and 10 < ey < sh.PH - 11) or (x1 > sh.TB[0] and ey < sh.TB[3] + 5): continue
            if not sh.lead_ok([at, (ex, ey)], (x0, ey - 4.5, x1, ey + 5)): continue
            sh.line(at, (ex, ey), 'LEAD'); sh.arrow(at, (ex, ey), layer='LEAD'); sh.line((ex, ey), (ex + d * Lr, ey), 'DIM')
            sh.lead_commit([at, (ex, ey), (ex + d * Lr, ey)], (x0 - 1, ey - 4.5, x1 + 1, ey + 4.5))
            for k in range(4): xa = ex + d * (2 + k * 5); sh.line((xa, ey - 1.6), (xa + d * 2.8, ey - 1.6), 'DIM')
            cx = ex + d * Lr * 0.5
            sh.line((cx, ey - 3.1), (cx, ey + 3.1), 'DIM'); sh.line((cx, ey), (cx + 1.8, ey + 3.1), 'DIM'); sh.line((cx, ey), (cx + 1.8, ey - 3.1), 'DIM')   # K 形(双面单边 V)坡口(工程师 12-08)
            xe = ex + d * Lr; sh.line((xe, ey), (xe + d * 2, ey + 1.6), 'DIM'); sh.line((xe, ey), (xe + d * 2, ey - 1.6), 'DIM')
            sh.text(tail, xe + d * 2.6, ey, h=2.5, align='MIDDLE_LEFT' if d > 0 else 'MIDDLE_RIGHT', layer='DIM', occ=False)
            sh.occ.add(x0 - 1, ey - 4.5, x1 + 1, ey + 4.5); return True
    return False

def vdet(sh, hv, at, mark=None, n=2):
    """单边 V 形坡口节点放大图(RJ 12-12)：端头上面 45° 斜面，下面钝边"""
    S = next((s_ for s_ in SCALES if hv / s_ <= 34), 1); x0, y0 = at; land = '1' if hv <= 5 else '2~3'; rf = 1.0 if hv <= 5 else 2.5; c = hv - rf; Lx = hv * 1.6
    view_start = len(sh.m)
    P = lambda x, y: (x0 + x / S, y0 + y / S)
    sh.pl([(P(Lx, 0)), P(0, 0), P(0, rf), P(c, hv), P(Lx, hv)], layer='OUT')
    sh.wave(P(Lx, 0)[0], P(0, 0)[1] - 1.5, P(0, hv)[1] + 1.5)
    xl = P(0, 0)[0] - 7
    sh.dim(P(0, 0), P(0, rf), (xl, P(0, 0)[1]), 90, land, (xl - 0.7 - TH / 2, P(0, rf)[1] + 2 + tw(land) / 2))
    sh.dim(P(0, hv), P(c, hv), (P(0, hv)[0], P(0, hv)[1] + 6), 0, fmt(c))
    sh.dim(P(Lx, 0), P(Lx, hv), (P(Lx, 0)[0] + 6, P(0, 0)[1]), 90, fmt(hv))
    ra = c * 0.55; s22, c22 = math.sin(math.radians(22.5)), math.cos(math.radians(22.5))
    sh.line(P(0, rf), P(0, hv + c * 0.15), 'THIN')
    sh.adim(P(0, rf), P(c, hv), P(0, hv), P(ra * s22, rf + ra * c22), '45°')
    sh.detail_ring(P(Lx/2,hv/2),math.hypot(Lx,hv)/(2*S)+1.5,S)
    sh.node_title('A', sc_txt(S), x0 + Lx / S / 2, y0+hv/(2*S)+math.hypot(Lx,hv)/(2*S)+8)
    sh.text('V 形坡口(单边)：上面 45°，钝边 %s，%s 端' % (land, '两' if n == 2 else '一'), x0 + Lx / S / 2, y0+hv/(2*S)-math.hypot(Lx,hv)/(2*S)-7, 2.5)
    sh.occ.add(xl - 8, P(0, 0)[1] - 11, P(Lx, 0)[0] + 10, P(0, hv)[1] + 18)
    sh.view(view_start, S, P(Lx/2,hv/2))
    if mark:
        (cx, cy), r = mark
        sh.node((cx, cy), r, 'A')

def kdet(sh, hv, at, mark=None, n=2):
    """K 形坡口局部放大图 I(工程师 12-08：坡口位置直接标注，侧面画出坡口形状)：
    mark=(俯视图上坡口端的中心, 圈半径) → 在视图上画细实线圆 + 引出 "I"，旁边出放大图"""
    S = next((s_ for s_ in SCALES if hv / s_ <= 34), 1); x0, y0 = at; land = '1' if hv <= 5 else '2~3'; rf = 1.0 if hv <= 5 else 2.5; c = (hv - rf) / 2; Lx = hv * 1.6
    view_start = len(sh.m)
    P = lambda x, y: (x0 + x / S, y0 + y / S)
    sh.pl([P(Lx, 0), P(c, 0), P(0, c), P(0, c + rf), P(c, hv), P(Lx, hv)], layer='OUT')
    sh.wave(P(Lx, 0)[0], P(0, 0)[1] - 1.5, P(0, hv)[1] + 1.5)
    sh.line(P(-hv * 0.25, hv / 2), P(Lx + hv * 0.1, hv / 2), 'CENTER')                 # 对称中心线
    # 尺寸：钝边、坡口深、厚度、角度
    xl = P(0, 0)[0] - 7
    sh.dim(P(0, c), P(0, c + rf), (xl, P(0, c)[1]), 90, land, (xl - 0.7 - TH / 2, P(0, c + rf)[1] + 2 + tw(land) / 2))
    sh.dim(P(0, 0), P(c, 0), (P(0, 0)[0], P(0, 0)[1] - 6), 0, fmt(c))
    sh.dim(P(Lx, 0), P(Lx, hv), (P(Lx, 0)[0] + 6, P(0, 0)[1]), 90, fmt(hv))
    # 坡口角：端面延长线(细实线)与坡口面之间的 45°(GB：角度尺寸界线沿径向引出，弧线圆心在角顶点)
    ra = c * 0.8; s22, c22 = math.sin(math.radians(22.5)), math.cos(math.radians(22.5))
    sh.line(P(0, c + rf), P(0, hv + c * 0.15), 'THIN'); sh.line(P(0, c), P(0, -c * 0.15), 'THIN')
    sh.adim(P(0, c + rf), P(c, hv), P(0, hv), P(ra * s22, c + rf + ra * c22), '45°')
    sh.adim(P(0, c), P(0, 0), P(c, 0), P(ra * s22, c - ra * c22), '45°')
    sh.detail_ring(P(Lx/2,hv/2),math.hypot(Lx,hv)/(2*S)+1.5,S)
    sh.node_title('A', sc_txt(S), x0 + Lx / S / 2, y0+hv/(2*S)+math.hypot(Lx,hv)/(2*S)+8)
    sh.text('K 形坡口：两面各 45°，钝边 %s，%s 端' % (land, '两' if n == 2 else '一'), x0 + Lx / S / 2, y0+hv/(2*S)-math.hypot(Lx,hv)/(2*S)-7, 2.5)
    sh.occ.add(xl - 8, P(0, 0)[1] - 16, P(Lx, 0)[0] + 10, P(0, hv)[1] + 10)
    sh.view(view_start, S, P(Lx/2,hv/2))
    if mark:
        (cx, cy), r = mark
        sh.node((cx, cy), r, 'A')


# ======================= 轴测图补空(工程师 12-07 第 3 轮：三视图摆好后，用节点图/轴测图把图面铺满) =======================
def part_meshes(dxf_in, t, degs):
    """下料 DXF(+折弯角) → 成形后的三维网格(给轴测图用)"""
    from asm3d import read_flat, fold
    from hlr import extrude_mesh
    F = read_flat(dxf_in); faces = fold(F, t, {'deg': degs}) if degs else [(F['poly'], F['circles'], np.eye(4))]
    out = []
    for P, cs, T in faces:
        prof = [list(p) for p in P.exterior.coords]; holes = [{'c': [x, y], 'r': r} for x, y, r in cs] + [{'pts': [list(q) for q in i.coords]} for i in P.interiors]
        V, Fc, Ef = extrude_mesh({'profile': prof, 'holes': holes, 'depth': max(t, 0.5)})
        V = V @ T[:3, :3].T + T[:3, 3]
        N = np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]]); N /= (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
        out.append(dict(path='p', V=V, F=Fc, Ef=Ef, Es=np.zeros((0, 2), np.int64), f1=np.zeros(0, np.int64), f2=np.zeros(0, np.int64), N=N))
    return out

def free_rect(sh, notes_h_, minw=60, minh=45, cell=2.0):
    """图面上最大的空白矩形(避开视图、尺寸、文字、标题栏、技术要求)"""
    x0, y0, x1, y1 = 27.0, 7.0, sh.PW - 7, sh.PH - 7
    nx, ny = int((x1 - x0) / cell), int((y1 - y0) / cell); G = np.zeros((ny, nx), bool)
    def mark(a, b, c, d, pad=3):
        i0 = max(0, int((a - pad - x0) / cell)); i1 = min(nx, int((c + pad - x0) / cell) + 1); j0 = max(0, int((b - pad - y0) / cell)); j1 = min(ny, int((d + pad - y0) / cell) + 1)
        G[j0:j1, i0:i1] = True
    for r in sh.occ.r: mark(*r)
    mark(sh.TB[0], 0, sh.PW, sh.TB[3] + 2); mark(25, 0, sh.TB[0], 10 + notes_h_)
    hgt = np.zeros(nx, int); best = (0, None)
    for j in range(ny):
        hgt = np.where(G[j], 0, hgt + 1); st = []
        for i in range(nx + 1):
            h = hgt[i] if i < nx else 0; start = i
            while st and st[-1][1] >= h:
                si, sh_ = st.pop(); w = i - si
                if w * cell >= minw and sh_ * cell >= minh and w * sh_ > best[0]: best = (w * sh_, (x0 + si * cell, y0 + (j - sh_ + 1) * cell, x0 + i * cell, y0 + (j + 1) * cell))
                start = si
            st.append((start, h))
    return best[1]

def fill_iso(sh, meshes, notes_h_, label='轴测图(示意)', forward=(-1.0, 1.0, -0.8), up=(0, 0, 1)):
    from hlr import project, make_view
    if not meshes: return False
    rc = free_rect(sh, notes_h_)
    if not rc: return False
    vw = make_view(forward, up); allv = np.vstack([m['V'] for m in meshes])
    w = np.ptp(allv @ vw[0]) or 1; h = np.ptp(allv @ vw[1]) or 1
    aw, ah = rc[2] - rc[0] - 8, rc[3] - rc[1] - 14
    k = min(aw / w, ah / h, 85 / max(w, h))                             # 示意图：小一点(≤85mm)，放在空位里离主视图最远的角(工程师 12-09：不放正右侧)
    if k * max(w, h) < 40: return False
    P = project(meshes, vw, max(w, h) / 900)
    vb = next((sh.occ.r[i] for i in sorted(sh.occ.soft)), None) if sh.occ.soft else None
    vc = ((vb[0] + vb[2]) / 2, (vb[1] + vb[3]) / 2) if vb else (sh.PW / 2, sh.PH / 2)
    cand = [(rc[0] + 4, rc[1] + 4), (rc[2] - 4 - P['w'] * k, rc[1] + 4), (rc[0] + 4, rc[3] - 10 - P['h'] * k), (rc[2] - 4 - P['w'] * k, rc[3] - 10 - P['h'] * k)]
    ox, oy = max(cand, key=lambda q: math.dist((q[0] + P['w'] * k / 2, q[1] + P['h'] * k / 2), vc))
    for sg in P['segs'].values():
        for a, b in sg: sh.line((ox + a[0] * P['pix'] * k, oy + a[1] * P['pix'] * k), (ox + b[0] * P['pix'] * k, oy + b[1] * P['pix'] * k), 'THIN')
    sh.text(label, ox + P['w'] * k / 2, oy + P['h'] * k + 5, h=3)
    sh.occ.add(ox, oy, ox + P['w'] * k, oy + P['h'] * k + 8); return True

W_CHECK = {'T1': 3, 'T3': 3, 'D1': 2, 'D2': 2, 'T2': 2, 'L1': 1}
def _sheet_score(out_base, checks=None):
    """出好的图(含第2张)跑一遍自检，按问题加权打分；越小越好"""
    import drawcheck, glob as _g
    sc = 0.0; det = []
    for f in sorted(_g.glob(out_base + '_图.dxf') + _g.glob(out_base + '_孔位_图.dxf') + _g.glob(out_base + '_展开_图.dxf') + _g.glob(out_base + '_坐标_图.dxf')):
        try: iss = checks[f] if checks and f in checks else drawcheck.check_sheet(f)[0]
        except Exception: continue
        for i in iss:
            w = W_CHECK.get(i['code'], 1)
            if i['code'] == 'T2' and ('CENTER' in i['msg'] or 'BEND' in i['msg']) and 'OUT' not in i['msg'] and 'DIM' not in i['msg']: w = 0.5
            sc += w; det.append(i)
    return sc, det

def plate_drawing_checked(dxf_in, out_base, info):
    """出图 → 自检 → 有问题就换方案重出(比例缩一档给字留空间 / 分两张 / 不用折弯两张式)，留问题最少的一版(自检闭环，工程师不再逐张找错)"""
    import shutil, glob as _g
    def files(): return [f for f in _g.glob(out_base + '*') if os.path.basename(f).startswith(os.path.basename(out_base)) and not f.endswith('.dxf') or f.endswith('_图.dxf')]
    tries = [{}]
    best = None; bak = out_base + '.__best'
    for k in range(6):
        if k >= len(tries): break
        opt = tries[k]; inf = dict(info, _paper_checks={}, **opt)
        for f in _g.glob(out_base + '_孔位_图.dxf') + _g.glob(out_base + '_展开_图.dxf') + _g.glob(out_base + '_坐标.pdf') + _g.glob(out_base + '_坐标_图.dxf'): os.remove(f)
        try: S = plate_drawing(dxf_in, out_base, inf)
        except Exception as e:
            if k == 0: raise
            continue
        if '_drawn' in inf: info['_drawn'] = inf['_drawn']
        sc, det = _sheet_score(out_base, inf.pop('_paper_checks'))
        if os.environ.get('PD_DEBUG'): print('  try', k, opt, 'S', S, 'score', sc, [(i['code'], i['msg'][:60]) for i in det][:6])
        if info.get('solid') and info.get('fold') and opt.get('bend_sheets') is False: sc += 6   # 有三维：优先三维投影的折弯两张式(旧版式折弯处画成直角)
        if best is None or sc < best[0] - 0.01:
            if os.path.isdir(bak): shutil.rmtree(bak)
            os.makedirs(bak); [shutil.copy(f, bak) for f in _g.glob(out_base + '.pdf') + _g.glob(out_base + '_图.dxf') + _g.glob(out_base + '_孔位_图.dxf') + _g.glob(out_base + '_展开_图.dxf') + _g.glob(out_base + '_坐标.pdf') + _g.glob(out_base + '_坐标_图.dxf')]
            best = (sc, dict(opt), S, det, dict(inf))
        if sc == 0: break
        if k == 0:                                                       # 候选方案
            nxt = SCALES[min(SCALES.index(S) + 1, len(SCALES) - 1)] if S in SCALES else None
            if nxt: tries.append({'min_S': nxt})
            tries.append({'split_dims': True})
            if inf.get('fold') and info.get('bend_sheets', True): tries.append({'bend_sheets': False}); nxt and tries.append({'bend_sheets': False, 'min_S': nxt})
            if nxt and nxt != SCALES[-1]: tries.append({'min_S': SCALES[min(SCALES.index(nxt) + 1, len(SCALES) - 1)]})
    if best and os.path.isdir(bak):
        for f in _g.glob(out_base + '_孔位_图.dxf') + _g.glob(out_base + '_展开_图.dxf') + _g.glob(out_base + '_坐标.pdf') + _g.glob(out_base + '_坐标_图.dxf'): os.remove(f)
        import drawing_pair
        for f in os.listdir(bak):
            target = shutil.copy(os.path.join(bak, f), os.path.dirname(out_base))
            drawing_pair.generated(target)   # 指纹以最终选中的图为准
        shutil.rmtree(bak)
        for k_ in ('size', 'split'):
            if k_ in best[4]: info[k_] = best[4][k_]
        info['check'] = dict(score=best[0], opt=best[1], issues=best[3][:30])
    return best[2] if best else None
