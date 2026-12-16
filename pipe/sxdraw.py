"""AI生产系统 · 车间生产图(A3)：沿用工厂车间图的图框和标注习惯出图
- 图框/标题栏取自工厂现有车间图(projects/_cfg/sx_frame_A3.pdf，客户资料，不进 git)，清掉图面后重填：图号、材质、台件、比例、"XX子件用"、备注
- 标注规则(从工厂车间图学来的)：每张图只标这道工序要用的尺寸
  · 激光下料图：外形总长/总宽(排版用)、孔径(n-Øx通孔)、孔位(从外形左边/下边起)、圆角(n-Rx)、板厚视图；外形以 DXF 为准
  · 型材下料图：截面(宽/高/壁厚)、下料长度、孔位孔径；右上角轴测图帮工人认件
- 尺寸蓝绿色细线、数字 2 位以内小数；参考尺寸加括号
用法(被 tb_import / tb_model 调用)：plate_sheet(dxf, out, meta) / tube_sheet(params, solid, out, meta)
meta: {dno, name, mat, qty, used, note, scale(可选)}"""
import os, math, json, re
import numpy as np
import fitz
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE)
FRAME = RKM + '/projects/_cfg/sx_frame_A3.pdf'
FONT = next((f for f in ['/Library/Fonts/Arial Unicode.ttf', '/System/Library/Fonts/Supplemental/Arial Unicode.ttf'] if os.path.exists(f)), None)
MM = 72 / 25.4                                   # 1 mm 图纸 = 2.835 pt
AREA = fitz.Rect(40, 60, 1140, 690)              # 图面可用区(标题栏上方)
GRAY = (0, 111 / 255, 136 / 255)
SCALES = [5, 4, 2.5, 2, 1.5, 1, 1 / 1.5, 1 / 2, 1 / 2.5, 1 / 4, 1 / 5, 1 / 10]

def available(): return os.path.exists(FRAME) and FONT is not None

def sc_txt(k): return '%g:1' % k if k >= 1 else '1:%g' % round(1 / k, 2)

def fmt(v):
    v = round(v, 2)
    return ('%d' % v) if abs(v - round(v)) < 1e-6 else ('%.2f' % v).rstrip('0').rstrip('.')

class Sheet:
    def __init__(self):
        self.doc = fitz.open(FRAME); self.p = self.doc[0]; p = self.p
        for r in [fitz.Rect(21, 44, 1153, 713), fitz.Rect(21, 715, 637, 827)]: p.add_redact_annot(r, fill=(1, 1, 1))
        p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)
        for r in [fitz.Rect(840, 750, 1004, 776), fitz.Rect(840, 793, 1004, 812), fitz.Rect(1046, 764, 1092, 789)]: p.add_redact_annot(r, fill=(1, 1, 1))
        p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        p.insert_font(fontname='au', fontfile=FONT); self.F = fitz.Font(fontfile=FONT)
        self.sh = p.new_shape()
    # ---- 基本图元 ----
    def line(self, a, b, w=0.8, c=(0, 0, 0), dash=None):
        self.sh.draw_line(a, b); self.sh.finish(color=c, width=w, dashes=dash, closePath=False)
    def poly(self, pts, w=0.8, c=(0, 0, 0), dash=None, close=False):
        if len(pts) < 2: return
        self.sh.draw_polyline(pts + ([pts[0]] if close else [])); self.sh.finish(color=c, width=w, dashes=dash, closePath=False)
    def text(self, x, y, s, size=10.6, c=(0, 0, 0), rot=0, ha='c', va='c'):
        w = self.F.text_length(s, size)
        if rot == 0:
            dx = {'l': 0, 'c': -w / 2, 'r': -w}[ha]; dy = {'b': 0, 'c': size * 0.35, 't': size * 0.8}[va]
            self.p.insert_text((x + dx, y + dy), s, fontname='au', fontsize=size, color=c)
        else:                                                           # 竖排(逆时针 90°)：文字沿 -y 方向
            dy = {'l': 0, 'c': w / 2, 'r': w}[ha]; dx = {'b': 0, 'c': size * 0.35, 't': size * 0.8}[va]
            self.p.insert_text((x + dx, y + dy), s, fontname='au', fontsize=size, color=c, rotate=90)
    def arrow(self, tip, frm, c=GRAY):
        v = np.array(tip, float) - np.array(frm, float); n = np.linalg.norm(v)
        if n < 1e-6: return
        v /= n; q = np.array([-v[1], v[0]]); L, W = 7, 1.6; b = np.array(tip) - v * L
        self.sh.draw_polyline([tuple(tip), tuple(b + q * W), tuple(b - q * W), tuple(tip)]); self.sh.finish(color=c, fill=c, width=0.3)
    # ---- 尺寸 ----
    def hdim(self, x1, x2, yref1, yref2, y, txt, c=GRAY):
        """水平尺寸：两条竖直引出线(从 yref 到尺寸线 y)"""
        g = 3 if y > max(yref1, yref2) else -3
        self.line((x1, yref1 + g), (x1, y + g * 1.5), 0.45, c); self.line((x2, yref2 + g), (x2, y + g * 1.5), 0.45, c)
        self.line((x1, y), (x2, y), 0.45, c); self.arrow((x1, y), (x2, y), c); self.arrow((x2, y), (x1, y), c)
        self.text((x1 + x2) / 2, y - 6, txt, 10, GRAY)
    def vdim(self, y1, y2, xref1, xref2, x, txt, c=GRAY):
        g = 3 if x > max(xref1, xref2) else -3
        self.line((xref1 + g, y1), (x + g * 1.5, y1), 0.45, c); self.line((xref2 + g, y2), (x + g * 1.5, y2), 0.45, c)
        self.line((x, y1), (x, y2), 0.45, c); self.arrow((x, y1), (x, y2), c); self.arrow((x, y2), (x, y1), c)
        self.text(x - 6, (y1 + y2) / 2, txt, 10, GRAY, rot=90)
    def leader(self, tip, ang, L, txt, size=10.6):
        a = math.radians(ang); e = (tip[0] + L * math.cos(a), tip[1] - L * math.sin(a))
        w = self.F.text_length(txt, size) + 4; s = 1 if math.cos(a) >= 0 else -1
        self.line(tip, e, 0.45, GRAY); self.line(e, (e[0] + s * w, e[1]), 0.45, GRAY); self.arrow(tip, e)
        self.text(e[0] + s * w / 2, e[1] - 6, txt, size, GRAY)
    # ---- 标题栏 ----
    def title(self, dno, mat, qty, scale, used, note=None):
        self.text(920, 763, dno, 9.5, ha='c'); self.text(920, 803, mat, 10.6, ha='c'); self.text(1069, 771, fmt(qty), 10.6)
        self.text(1155, 771, scale, 9, ha='c')
        self.text(1150, 699, used, 16, ha='r')
        if note:                                                        # 备注区在标题栏左边(宽约 520pt)，长了自动换行
            lines, cur = [], '备注：'
            for ch in note:
                if self.F.text_length(cur + ch, 13) > 500: lines.append(cur); cur = '　　　'
                cur += ch
            lines.append(cur)
            for i, ln in enumerate(lines[:4]): self.text(60, 735 + 18 * i, ln, 13, ha='l')
    def save(self, out):
        self.sh.commit(); self.doc.save(out, garbage=3, deflate=True)

def pick_scale(w_mm, h_mm, box):
    for k in SCALES:
        if w_mm * k * MM <= box.width and h_mm * k * MM <= box.height: return k
    return SCALES[-1]

# ================= 激光下料图(切割 DXF) =================
def dxf_geom(f):
    """DXF → 线段/圆弧/圆(原坐标)"""
    from ezdxf import recover
    doc, _ = recover.readfile(f); G = {'line': [], 'arc': [], 'circle': []}
    for e in doc.modelspace():
        T = e.dxftype()
        if T == 'LINE': G['line'].append(((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)))
        elif T == 'ARC': G['arc'].append(((e.dxf.center.x, e.dxf.center.y), e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle))
        elif T == 'CIRCLE': G['circle'].append(((e.dxf.center.x, e.dxf.center.y), e.dxf.radius))
        elif T in ('LWPOLYLINE', 'POLYLINE'):
            pts = [(q[0], q[1]) for q in (e.get_points('xy') if T == 'LWPOLYLINE' else [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices])]
            if e.closed: pts.append(pts[0])
            G['line'] += list(zip(pts, pts[1:]))
    return G

def arc_pts(c, r, a0, a1, n=None):
    if a1 <= a0: a1 += 360
    n = n or max(6, int((a1 - a0) / 4))
    return [(c[0] + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)), c[1] + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]

def plate_sheet(dxf, out, meta):
    G = dxf_geom(dxf); P = []
    for a, b in G['line']: P += [a, b]
    for c, r, a0, a1 in G['arc']:
        P += arc_pts(c, r, a0, a1); e = a1 + 360 if a1 <= a0 else a1
        P += [(c[0] + r * math.cos(math.radians(q)), c[1] + r * math.sin(math.radians(q))) for q in range(0, 721, 90) if a0 <= q <= e]   # 圆弧的象限点(外形极值)
    for c, r in G['circle']: P += [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
    P = np.array(P); x0, y0 = P.min(0); x1, y1 = P.max(0); W, H = x1 - x0, y1 - y0; t = meta.get('t', 0)
    box = fitz.Rect(AREA.x0 + 90, AREA.y0 + 40, AREA.x1 - 260, AREA.y1 - 120)
    k = meta.get('scale') or pick_scale(W, H, box); s = k * MM
    ox = box.x0 + (box.width - W * s) / 2; oy = box.y1 - (box.height - H * s) / 2       # 左下角
    T = lambda q: (ox + (q[0] - x0) * s, oy - (q[1] - y0) * s)
    S = Sheet()
    for a, b in G['line']: S.line(T(a), T(b), 1.0)
    for c, r, a0, a1 in G['arc']: S.poly([T(q) for q in arc_pts(c, r, a0, a1)], 1.0)
    for c, r in G['circle']:
        S.poly([T(q) for q in arc_pts(c, r, 0, 360, 72)], 1.0)
        cc = T(c); e = r * s + 6; S.line((cc[0] - e, cc[1]), (cc[0] + e, cc[1]), 0.4, GRAY, '[6 2 1 2] 0'); S.line((cc[0], cc[1] - e), (cc[0], cc[1] + e), 0.4, GRAY, '[6 2 1 2] 0')
    L0, B0, R0, T0 = T((x0, y0))[0], T((x0, y0))[1], T((x1, y1))[0], T((x1, y1))[1]
    # 外形总尺寸(排版用)
    nb = 0; S.hdim(L0, R0, B0, B0, B0 + 34, fmt(W)); nb += 1
    S.vdim(B0, T0, L0, L0, L0 - 34, fmt(H))
    # 孔：孔径分组 + 孔位(从外形左边、下边量)
    holes = sorted(G['circle'], key=lambda q: (q[0][0], q[0][1]))
    xs = sorted({round(c[0] - x0, 1) for c, r in holes}); ys = sorted({round(c[1] - y0, 1) for c, r in holes})
    for i, xv in enumerate(xs[:6]):
        if 0.5 < xv < W - 0.5: S.hdim(L0, L0 + xv * s, B0, T((x0 + xv, y0))[1] + 0, B0 + 34 + 22 * (i + 1), fmt(xv)); nb += 1
    for i, yv in enumerate(ys[:6]):
        if 0.5 < yv < H - 0.5: S.vdim(B0, B0 - yv * s, L0, L0, L0 - 34 - 22 * (i + 1), fmt(yv))
    grp = {}
    for c, r in holes: grp.setdefault(round(2 * r, 2), []).append(c)
    for i, (d, cs) in enumerate(sorted(grp.items())):
        c = max(cs, key=lambda q: (q[1], q[0])); cc = T(c); r = d / 2 * s
        S.leader((cc[0] + r * 0.707, cc[1] - r * 0.707), 45, 40 + 14 * i, '%sØ%s通孔' % ('%d-' % len(cs) if len(cs) > 1 else '', fmt(d)))
    # 圆角/圆弧：按半径分组，引线指到一段弧的中点
    agrp = {}
    for c, r, a0, a1 in G['arc']:
        if any(abs(r * 2 - d) < 0.05 for d in grp): continue          # 与孔同径的(如腰形孔)跟孔一起
        agrp.setdefault(round(r, 2), []).append((c, r, a0, a1))
    for i, (r, arcs) in enumerate(sorted(agrp.items(), key=lambda q: -q[0])[:6]):
        c, r_, a0, a1 = arcs[0]; a1 = a1 + 360 if a1 <= a0 else a1; am = math.radians((a0 + a1) / 2)
        tip = T((c[0] + r * math.cos(am), c[1] + r * math.sin(am)))
        ang = 135 if math.cos(am) < 0 else 45
        if math.sin(am) < -0.3: ang = -135 if math.cos(am) < 0 else -45
        S.leader(tip, ang, 30 + 10 * (i % 3), ('%d-R%s' % (len(arcs), fmt(r))) if len(arcs) > 1 else 'R%s' % fmt(r))
    # 板厚视图(右侧)
    if t:
        tx = R0 + 70; tw = max(t * s, 2)
        S.poly([(tx, T0), (tx + tw, T0), (tx + tw, B0), (tx, B0)], 1.0, close=True)
        S.hdim(tx, tx + tw, B0, B0, B0 + 34, fmt(t))
    S.text((L0 + R0) / 2, AREA.y0 + 6, '%s  %s' % (meta['dno'], meta.get('name', '')), 14)
    S.title('%s(激光下料)' % meta['dno'], meta.get('mat', ''), meta.get('qty', 1), sc_txt(k), meta.get('used', ''),
            meta.get('note') or ('激光切割，导入 DXF 按 1:1 下料，板厚 %s；外形以 DXF 为准' % fmt(t) if t else '激光切割，导入 DXF 按 1:1 下料'))
    S.save(out); return k

# ================= 型材下料图(矩形管等，无客户零件图时) =================
def hlr_lines(solid, eye, up):
    import proj3d as PJ
    v = PJ.hlr(solid, eye, up); return v['vis'], v['hid']

def tube_sheet(P, solid, out, meta):
    """矩形管：左 截面视图(a×b×t)，中 侧视(长度 L、孔位)，右上 轴测；P = 零件库参数(a,b,t,L,holes)"""
    a, b, t, L = P['a'], P['b'], P['t'], P['L']
    box = fitz.Rect(AREA.x0 + 60, AREA.y0 + 150, AREA.x1 - 80, AREA.y1 - 90)
    k = meta.get('scale') or pick_scale(a + L + 120, b + 40, box); s = k * MM
    S = Sheet()
    # 侧视：局部 x 向右、z 向上(看 -y 面)
    gx = box.x0 + a * s + 110; gy = box.y1 - (box.height - b * s) / 2
    vis, hid = hlr_lines(solid, (0, -1, 0), (0, 0, 1))
    allp = np.array([q for pl in vis + hid for q in pl]); px0, pz0 = allp.min(0)
    TF = lambda q: (gx + (q[0] - px0) * s, gy - (q[1] - pz0) * s)
    for pl in hid: S.poly([TF(q) for q in pl], 0.5, GRAY, '[3 2] 0')
    for pl in vis: S.poly([TF(q) for q in pl], 1.0)
    L0, R0, B0, T0 = gx, gx + L * s, gy, gy - b * s
    S.hdim(L0, R0, B0, B0, B0 + 40, fmt(L))
    for i, h in enumerate(P.get('holes') or []):
        cx = gx + h['x'] * s; S.hdim(L0, cx, B0, B0, B0 + 40 + 24 * (i + 1), fmt(h['x']))
        S.leader((cx + h['d'] / 2 * s * 0.7, gy - h.get('z', b / 2) * s - h['d'] / 2 * s * 0.7), 45, 40, 'Ø%s通孔' % fmt(h['d']))
    # 截面视图(左)：管口实形 a×b，壁厚 t
    vis2, hid2 = hlr_lines(solid, (-1, 0, 0), (0, 0, 1))
    allq = np.array([q for pl in vis2 for q in pl]); qx0, qz0 = allq.min(0); qx1, qz1 = allq.max(0)
    ex = box.x0 + 20; TE = lambda q: (ex + (q[0] - qx0) * s, gy - (q[1] - qz0) * s)
    for pl in vis2: S.poly([TE(q) for q in pl], 1.0)
    e0, e1 = ex, ex + (qx1 - qx0) * s
    S.hdim(e0, e1, T0, T0, T0 - 30, fmt(a)); S.vdim(B0, T0, e0, e0, e0 - 30, fmt(b))
    S.leader((e1 - t * s / 2, (B0 + T0) / 2), 20, 60, '壁厚 %s' % fmt(t))
    # 轴测(右上，缩小)
    vis3, _ = hlr_lines(solid, (1, -1.3, 0.9), (0, 0, 1))
    allr = np.array([q for pl in vis3 for q in pl]); r0 = allr.min(0); r1 = allr.max(0)
    iso = fitz.Rect(AREA.x1 - 330, AREA.y0 + 10, AREA.x1 - 20, AREA.y0 + 150); ks = min(iso.width / (r1[0] - r0[0]), iso.height / (r1[1] - r0[1]))
    for pl in vis3: S.poly([(iso.x0 + (q[0] - r0[0]) * ks, iso.y1 - (q[1] - r0[1]) * ks) for q in pl], 0.6)
    S.text((L0 + R0) / 2, AREA.y0 + 6, '%s  %s' % (meta['dno'], meta.get('name', '')), 14, ha='c')
    S.title('%s(下料)' % meta['dno'], meta.get('mat', ''), meta.get('qty', 1), sc_txt(k), meta.get('used', ''), meta.get('note'))
    S.save(out); return k

# ================= 锯床下料图(管料/棒料毛坯：零件图上用文字写的“用 Ø90*15 原材料，下料长度 86”画成图) =================
def stock_sheet(kind, d, solid, out, meta):
    """kind='pipe' d={od, wall, L} / kind='bar' d={d, L}：左 端面(外径/内径)，中 长度视图(下料长度)，右上 轴测"""
    od = d['od'] if kind == 'pipe' else d['d']; L = d['L']
    box = fitz.Rect(AREA.x0 + 60, AREA.y0 + 150, AREA.x1 - 80, AREA.y1 - 90)
    k = meta.get('scale') or pick_scale(od + L + 120, od + 40, box); s = k * MM
    S = Sheet()
    gx = box.x0 + od * s + 120; gy = box.y1 - (box.height - od * s) / 2
    vis, hid = hlr_lines(solid, (0, -1, 0), (0, 0, 1))
    allp = np.array([q for pl in vis + hid for q in pl]); px0, pz0 = allp.min(0)
    TF = lambda q: (gx + (q[0] - px0) * s, gy - (q[1] - pz0) * s)
    for pl in hid: S.poly([TF(q) for q in pl], 0.5, GRAY, '[3 2] 0')
    for pl in vis: S.poly([TF(q) for q in pl], 1.0)
    L0, R0, B0, T0 = gx, gx + L * s, gy, gy - od * s
    S.line((L0 - 8, (B0 + T0) / 2), (R0 + 8, (B0 + T0) / 2), 0.4, GRAY, '[8 2 1 2] 0')
    S.hdim(L0, R0, B0, B0, B0 + 40, fmt(L))
    cx, cy = box.x0 + 20 + od * s / 2, (B0 + T0) / 2                     # 端面
    S.poly([(cx + od / 2 * s * math.cos(a), cy + od / 2 * s * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 97)], 1.0)
    if kind == 'pipe':
        ri = od / 2 - d['wall']; S.poly([(cx + ri * s * math.cos(a), cy + ri * s * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 97)], 1.0)
        S.leader((cx + ri * s * 0.707, cy + ri * s * 0.707), -45, 45, 'Ø%s(内)' % fmt(2 * ri))
    e = od / 2 * s + 8; S.line((cx - e, cy), (cx + e, cy), 0.4, GRAY, '[8 2 1 2] 0'); S.line((cx, cy - e), (cx, cy + e), 0.4, GRAY, '[8 2 1 2] 0')
    S.vdim(cy + od / 2 * s, cy - od / 2 * s, cx, cx, cx - od / 2 * s - 28, 'Ø' + fmt(od))
    vis3, _ = hlr_lines(solid, (1, -1.3, 0.9), (0, 0, 1))
    allr = np.array([q for pl in vis3 for q in pl]); r0 = allr.min(0); r1 = allr.max(0)
    iso = fitz.Rect(AREA.x1 - 330, AREA.y0 + 10, AREA.x1 - 20, AREA.y0 + 150); ks = min(iso.width / max(r1[0] - r0[0], 1), iso.height / max(r1[1] - r0[1], 1))
    for pl in vis3: S.poly([(iso.x0 + (q[0] - r0[0]) * ks, iso.y1 - (q[1] - r0[1]) * ks) for q in pl], 0.6)
    S.text((L0 + R0) / 2, AREA.y0 + 6, '%s  %s' % (meta['dno'], meta.get('name', '')), 14, ha='c')
    S.title('%s(锯床下料)' % meta['dno'], meta.get('mat', ''), meta.get('qty', 1), sc_txt(k), meta.get('used', ''), meta.get('note'))
    S.save(out); return k

# ================= 客户零件图做生产图纸：一项目一号(工程师 12-12) =================
USE_RE = re.compile(r'^\s*(100\d{7})\s*(组件|塔臂|中)')
def repair_form_resources(doc):
    # Some source drawings use the page graphics state in a Form with a private resource dictionary.
    changed=False
    for page in doc:
        kind,ref=doc.xref_get_key(page.xref,'Resources/ExtGState/GS1')
        if kind!='xref' or doc.xref_get_key(int(ref.split()[0]),'Type')[1]!='/ExtGState': continue
        for x,_,parent,_ in page.get_xobjects():
            if parent or b'/GS1 gs' not in (doc.xref_stream(x) or b''): continue
            typ,res=doc.xref_get_key(x,'Resources')
            if typ!='xref':continue
            rx=int(res.split()[0])
            if doc.xref_get_key(rx,'ExtGState')[0]=='null':
                doc.xref_set_key(rx,'ExtGState','<</GS1 '+ref+'>>')
                changed=True
    return changed

def own_copy(src, dst, code, weld, qty):
    """客户/工厂零件图上写了几个项目的用量(“1001256099组件1001256100用2件 / 1001227993组件…”)：
    生产图纸只留本项目本部件一行“<订单>塔臂<部件>子件用 N件”，台件栏也改成本部件用量；没有这类文字的图原样复制"""
    doc = fitz.open(src); changed = False
    for pg in doc:
        sp = [(x, l) for b in pg.get_text('dict')['blocks'] for l in b.get('lines', []) for x in l['spans'] if x['text'].strip()]
        use = [x for x, l in sp if USE_RE.match(x['text'])]
        if not use: continue
        changed = True; first = min(use, key=lambda x: (x['bbox'][1], x['bbox'][0])); size = first['size']; org = first['origin']
        for x in use: pg.add_redact_annot(fitz.Rect(x['bbox']), fill=(1, 1, 1))
        lab = next((x for x, l in sp if re.search(r'QTY|台件', x['text'])), None); qv = None
        if lab:                                                          # 台件栏：标签右下方最近的纯数字
            lb = fitz.Rect(lab['bbox'])
            cands = [x for x, l in sp if re.fullmatch(r'\d+', x['text'].strip()) and -5 < x['bbox'][0] - lb.x0 < 90 and -5 < x['bbox'][1] - lb.y0 < 45]
            qv = min(cands, key=lambda x: (x['bbox'][1] - lb.y0) ** 2 + (x['bbox'][0] - lb.x0) ** 2, default=None)
            if qv: pg.add_redact_annot(fitz.Rect(qv['bbox']), fill=(1, 1, 1))
        pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        pg.insert_font(fontname='au', fontfile=FONT)
        txt = '%s塔臂%s子件用%s件' % (code, weld, fmt(qty)); wmax = max(x['bbox'][2] - x['bbox'][0] for x in use)   # 不超过原来那行的宽度
        fsz = min(size, size * wmax / max(fitz.Font(fontfile=FONT).text_length(txt, size), 1))
        pg.insert_text(org, txt, fontname='au', fontsize=fsz)
        if qv: pg.insert_text(qv['origin'], fmt(qty), fontname='au', fontsize=qv['size'])
    repair_form_resources(doc)
    doc.save(dst, garbage=3, deflate=True) if changed else doc.save(dst)
    return changed
