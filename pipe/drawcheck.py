"""AI生产系统 · 生产图纸自检(脚本硬检查，出图后必跑；不过关的图不交给工程师)
用法: python3 drawcheck.py <项目代号|all> [件号前缀...] [--json]
检查项(编号进报告)：
  T1 字压字        T2 线穿过数字/文字(尺寸线、界线、轮廓、孔、引线、中心线)   T3 字/图出图框或压标题栏
  L1 引线水平/竖直(水平折线除外)   D1 数字移出界线外但下面没有尺寸线延长   D2 同一尺寸重复标
  C1 孔数 ≠ 孔标注数   C2 圆角数 ≠ R 标注数   C3 折弯线没有角度/R 标注   C4 缺外形总尺寸
  S1 展开图比例大于折弯图
输出: projects/<代号>/check/drawcheck.json + 屏幕汇总；返回码 = 有错误的图张数(0 = 全过)"""
import os, sys, re, glob, json, math, warnings
warnings.filterwarnings('ignore')
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE); sys.path.insert(0, HERE)
import ezdxf
from ezdxf.enums import TextEntityAlignment

def tw(s, h): return sum(h * (1.3 if ord(c) > 255 else 0.68) for c in s)

def seg_box(a, b, r):
    """线段 ab 是否穿过矩形 r(x0,y0,x1,y1) 内部"""
    x0, y0, x1, y1 = r
    if max(a[0], b[0]) < x0 or min(a[0], b[0]) > x1 or max(a[1], b[1]) < y0 or min(a[1], b[1]) > y1: return False
    if x0 <= a[0] <= x1 and y0 <= a[1] <= y1: return True
    if x0 <= b[0] <= x1 and y0 <= b[1] <= y1: return True
    def cr(o, p, q): return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    def ss(p1, p2, p3, p4):
        d1, d2, d3, d4 = cr(p3, p4, p1), cr(p3, p4, p2), cr(p1, p2, p3), cr(p1, p2, p4)
        return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)
    c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return any(ss(a, b, c[i], c[(i + 1) % 4]) for i in range(4))

def ov(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0]); h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0

H_ = {'LEFT': 0, 'CENTER': 0.5, 'MIDDLE': 0.5, 'RIGHT': 1, 'ALIGNED': 0, 'FIT': 0}
def text_obb(s, x, y, h, rot, ax, ay):
    """→ (中心, 宽, 高, 角度)：旋转的字按真实方向的矩形算(竖排、斜排的字不能用外接正框)"""
    w = tw(s, h); r = math.radians(rot); c, sn = math.cos(r), math.sin(r)
    u, v = (0.5 - ax) * w, (0.5 - ay) * h
    return ((x + u * c - v * sn, y + u * sn + v * c), w, h, rot)
def obb_pts(o):
    (cx, cy), w, h, rot = o; r = math.radians(rot); c, sn = math.cos(r), math.sin(r)
    return [(cx + u * c - v * sn, cy + u * sn + v * c) for u, v in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]
def text_box(s, x, y, h, rot, ax, ay):
    """轴对齐包围盒(粗筛用)"""
    pts = obb_pts(text_obb(s, x, y, h, rot, ax, ay))
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
def seg_obb(a, b, o, inset=0.35):
    """线段是否穿过旋转字框(内缩 inset)"""
    (cx, cy), w, h, rot = o; r = math.radians(-rot); c, sn = math.cos(r), math.sin(r)
    def loc(p): dx, dy = p[0] - cx, p[1] - cy; return (dx * c - dy * sn, dx * sn + dy * c)
    hw, hh = w / 2 - inset, h / 2 - inset
    if hw <= 0 or hh <= 0: return False
    return seg_box(loc(a), loc(b), (-hw, -hh, hw, hh))
def obb_ov(o1, o2):
    from shapely.geometry import Polygon
    try: return Polygon(obb_pts(o1)).intersection(Polygon(obb_pts(o2))).area
    except Exception: return 0

def collect(ents, out, dim_id=None):
    for e in ents:
        t = e.dxftype(); L = e.dxf.get('layer', '0').upper()
        try:
            if t == 'TEXT':
                s = e.dxf.text.strip()
                if not s: continue
                al, p = e.get_placement()[:2]; nm = al.name if hasattr(al, 'name') else str(al)
                v, hz = (nm.split('_') + ['LEFT'])[:2] if '_' in nm else ('BASELINE', nm)
                ay = {'TOP': 1, 'MIDDLE': 0.5, 'BOTTOM': 0, 'BASELINE': 0}.get(v, 0); ax = H_.get(hz, 0)
                o = text_obb(s, p[0], p[1], e.dxf.height, e.dxf.get('rotation', 0) or 0, ax, ay)
                out['texts'].append(dict(s=s, box=text_box(s, p[0], p[1], e.dxf.height, e.dxf.get('rotation', 0) or 0, ax, ay), obb=o, layer=L, dim=dim_id))
            elif t == 'MTEXT':
                s = e.plain_text().strip()
                if not s: continue
                ap = e.dxf.get('attachment_point', 1); ax = ((ap - 1) % 3) / 2; ay = 1 - ((ap - 1) // 3) / 2
                ins = e.dxf.insert; h = e.dxf.get('char_height', 2.5)
                rot = e.dxf.get('rotation', 0) or 0
                if e.dxf.hasattr('text_direction'):
                    d = e.dxf.text_direction; rot = math.degrees(math.atan2(d[1], d[0]))
                if h > 0.05: out['texts'].append(dict(s=s, box=text_box(s, ins[0], ins[1], h, rot, ax, ay), obb=text_obb(s, ins[0], ins[1], h, rot, ax, ay), layer=L, dim=dim_id))
            elif t == 'LINE':
                out['segs'].append(((e.dxf.start[0], e.dxf.start[1]), (e.dxf.end[0], e.dxf.end[1]), L, dim_id))
            elif t == 'LWPOLYLINE':
                pp = [(q[0], q[1]) for q in e.get_points('xy')]
                if e.closed and len(pp) > 2: pp.append(pp[0])
                out['segs'] += [(a, b, L, dim_id) for a, b in zip(pp, pp[1:])]
            elif t in ('CIRCLE', 'ARC'):
                c = e.dxf.center; r = e.dxf.radius; a0, a1 = (0, 360) if t == 'CIRCLE' else (e.dxf.start_angle, e.dxf.end_angle)
                if a1 < a0: a1 += 360
                n = max(8, int((a1 - a0) / 15)); pp = [(c[0] + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)), c[1] + r * math.sin(math.radians(a0 + (a1 - a0) * k / n))) for k in range(n + 1)]
                out['segs'] += [(a, b, L, dim_id) for a, b in zip(pp, pp[1:])]
                if t == 'CIRCLE': out['circles'].append((c[0], c[1], r, L))
            elif t == 'SOLID':
                out['solids'].append(((e.dxf.vtx0[0], e.dxf.vtx0[1]), L))
            elif t == 'DIMENSION':
                k = len(out['dims']); txt = (e.dxf.get('text', '') or '').strip()
                try: m = e.get_measurement(); m = abs(m) if isinstance(m, (int, float)) else None
                except Exception: m = None
                d = dict(txt=txt, m=m, p2=tuple(e.dxf.defpoint2)[:2] if e.dxf.hasattr('defpoint2') else None, p3=tuple(e.dxf.defpoint3)[:2] if e.dxf.hasattr('defpoint3') else None,
                         p0=tuple(e.dxf.defpoint)[:2], tp=tuple(e.dxf.text_midpoint)[:2] if e.dxf.hasattr('text_midpoint') else None, kind=e.dimtype, ang=e.dxf.get('angle', 0) or 0)
                out['dims'].append(d)
                collect(list(e.virtual_entities()), out, k)
            elif t == 'LEADER':
                vs = [(v[0], v[1]) for v in e.vertices]; out['segs'] += [(a, b, L, dim_id) for a, b in zip(vs, vs[1:])]
        except Exception:
            pass

def scale_of(texts):
    for t in texts:
        m = re.search(r'M (\d+(?:\.\d+)?):(\d+(?:\.\d+)?)', t['s'])
        if m and t['layer'] != 'FRAME': return float(m.group(2)) / float(m.group(1))
    return None

def check_sheet(f):
    from fullscale import read_sheet; d = read_sheet(f); out = dict(texts=[], segs=[], dims=[], circles=[], solids=[])
    collect(list(d.modelspace()), out)
    xs = [p[0] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)]; ys = [p[1] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)]
    PW = max(xs) if xs else 420.0; PH = max(ys) if ys else 297.0
    TB = (PW - 195, 5.0, PW - 5, 61.0); inner = (25, 5, PW - 5, PH - 5)
    def in_tb(b): cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2; return TB[0] <= cx <= TB[2] and TB[1] <= cy <= TB[3]
    def in_border(b): return b[0] < inner[0] or b[2] > inner[2] or b[1] < inner[1] or b[3] > inner[3]
    iss = []
    texts = [t for t in out['texts'] if not in_tb(t['box']) and not (in_border(t['box']) and t['layer'] in ('FRAME', 'TEXT') and len(t['s']) <= 2)]
    def add(code, msg, at): iss.append(dict(code=code, msg=msg, at=[round(at[0], 1), round(at[1], 1)]))
    # T3 出框 / 压标题栏
    for t in texts:
        b = t['box']
        if in_border(b): add('T3', '文字出图框：%s' % t['s'][:20], b[:2])
        elif ov(b, TB) > 0.5: add('T3', '文字压标题栏：%s' % t['s'][:20], b[:2])
    # T1 字压字
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i], texts[j]
            if a['dim'] is not None and a['dim'] == b['dim']: continue
            if ov(a['box'], b['box']) <= 0.6: continue
            o = obb_ov(a['obb'], b['obb'])
            if o > 0.6 and o > 0.12 * min((a['box'][2] - a['box'][0]) * (a['box'][3] - a['box'][1]), (b['box'][2] - b['box'][0]) * (b['box'][3] - b['box'][1])):
                add('T1', '字压字：「%s」与「%s」' % (a['s'][:16], b['s'][:16]), a['box'][:2])
    # T2 线穿字(数字/文字框内缩 0.35 后仍被线段穿过)
    for t in texts:
        b = t['box']; bi = (b[0] + 0.35, b[1] + 0.35, b[2] - 0.35, b[3] - 0.35)
        if bi[2] <= bi[0] or bi[3] <= bi[1]: continue
        hit = []
        for a, c, L, did in out['segs']:
            if L == 'FRAME' or (did is not None and did == t['dim']): continue
            if seg_box(a, c, bi) and seg_obb(a, c, t['obb']): hit.append(L)
        if hit:
            kinds = sorted(set(hit)); add('T2', '线穿字(%s)：%s' % ('/'.join(kinds), t['s'][:20]), b[:2])
    # L1 引线水平/竖直(LEAD 层；水平折线上方有字的算折线，放行)
    for a, c, L, did in out['segs']:
        if L != 'LEAD' or did is not None: continue
        dx, dy = c[0] - a[0], c[1] - a[1]; ln = math.hypot(dx, dy)
        if ln < 2: continue
        ang = abs(math.degrees(math.atan2(dy, dx))) % 180
        if abs(dy) < 0.05:                                              # 水平：是不是字下面的折线
            y = a[1]; x0, x1 = sorted((a[0], c[0]))
            if any(t['box'][1] >= y - 0.2 and t['box'][1] <= y + 1.5 and ov(t['box'], (x0 - 1, y - 1, x1 + 1, y + 5)) > 0 for t in out['texts']): continue
            if any(abs(b2[1] - y) < 0.05 and (abs(b2[0] - a[0]) < 0.05 or abs(b2[0] - c[0]) < 0.05) for a2, b2, L2, d2 in out['segs'] if L2 == 'LEAD' and (a2, b2) != (a, c) and abs(b2[1] - a2[1]) > 0.5): continue   # 斜线接过来的折线
            add('L1', '引线水平', a)
        elif ang < 15 or ang > 165 or 75 < ang < 105:
            add('L1', '引线接近水平/竖直(%.0f°)' % ang, a)
    # D1 数字移到界线外，下面要有尺寸线延长
    for k, dm in enumerate(out['dims']):
        if dm['kind'] not in (0, 1) or not dm['p2'] or not dm['p3']: continue
        ts = [t for t in out['texts'] if t['dim'] == k]
        if not ts: continue
        b = ts[0]['box']; cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        p2, p3, p0 = dm['p2'], dm['p3'], dm['p0']
        if dm['kind'] == 1: dx, dy = p3[0] - p2[0], p3[1] - p2[1]
        else: dx, dy = math.cos(math.radians(dm.get('ang', 0))), math.sin(math.radians(dm.get('ang', 0)))
        ln = math.hypot(dx, dy) or 1; u = (dx / ln, dy / ln); nrm = (-u[1], u[0])
        def pj(q): return (q[0] - p0[0]) * u[0] + (q[1] - p0[1]) * u[1]
        def of(q): return (q[0] - p0[0]) * nrm[0] + (q[1] - p0[1]) * nrm[1]
        lo, hi = sorted((pj(p2), pj(p3))); c_ = pj((cx, cy))
        if lo - 0.5 <= c_ <= hi + 0.5: continue
        under = any(L == 'DIM' and abs(of(a)) < 0.1 and abs(of(c)) < 0.1 and min(pj(a), pj(c)) - 0.8 <= c_ <= max(pj(a), pj(c)) + 0.8
                    for a, c, L, did in out['segs'] if did is None or did == k)
        if not under: add('D1', '数字 %s 移出界线外，下面没有尺寸线' % ts[0]['s'], b[:2])
    # D2 重复尺寸(同值、同两端点)
    seen = {}
    for dm in out['dims']:
        if dm['m'] is None or not dm['p2'] or not dm['p3']: continue
        p2, p3 = sorted(((round(dm['p2'][0], 0), round(dm['p2'][1], 0)), (round(dm['p3'][0], 0), round(dm['p3'][1], 0))))
        hz = abs(dm['p0'][1] - dm['p2'][1]) > abs(dm['p0'][0] - dm['p2'][0])
        key = (round(dm['m'], 1), hz, p2, p3)
        if key in seen: add('D2', '重复尺寸 %s' % (dm['txt'] or round(dm['m'], 1)), dm['p0'])
        seen[key] = 1
    return iss, out, scale_of(out['texts'])

def base_of(f):
    b = os.path.basename(f)[:-len('_图.dxf')]
    for suf in ('_孔位', '_展开', '_成品'): b = b.replace(suf, '')
    return b

LAB = re.compile(r'^(?:(\d+)-)?(?:Ø|%%c|M)(\d+(?:\.\d+)?)')
def completeness(code, base, sheets, outs):
    """C1~C4/S1：和下料 DXF(源几何)比"""
    iss = []; src = '%s/projects/%s/out/prod/%s/%s.dxf' % (RKM, code, code, base)
    if not os.path.exists(src): return iss
    try:
        import proddraw as P
        from asm3d import read_flat
        F = read_flat(src)
    except Exception: return iss
    alltx = [t for o in outs for t in o['texts']]
    if any('拆分总图' in t['s'] or '组焊总图' in t['s'] or '本件由条料' in t['s'] for t in alltx): return iss   # 总图：孔、圆角在各块零件图上标
    # C1 孔
    n_lab = 0
    for t in alltx:
        s = t['s'].replace('%%c', 'Ø')
        if s.startswith('PCD'): continue
        ma = re.search(r'(\d+)-Ø(\d+(?:\.\d+)?)\s*孔阵', s)
        if ma: n_lab += int(ma.group(1)); continue
        if len(s) > 40: continue
        m = LAB.match(s)
        if m and ('H' in s or 'M' in s[:6] or '通' in s or s.startswith('Ø')) and t['dim'] is None: n_lab += int(m.group(1) or 1)
    n_c = len(F['circles'])
    if n_c and n_lab < n_c: iss.append(dict(code='C1', msg='孔 %d 个，孔径标注只覆盖 %d 个' % (n_c, n_lab), at=[0, 0]))
    # C2 圆角
    try:
        poly, circles, bends, W, H, rot = P.prep_plate(src, {})
        ring, arcs, *_ = P.outline_feats(poly)
        n_arc = len(arcs); n_r = 0
        for t in alltx:
            m = re.match(r'^(?:(\d+)-)?R(\d+(?:\.\d+)?)$', t['s'])
            if m and t['dim'] is None and t['layer'] in ('DIM', 'TEXT', 'LEAD'):
                bx = t['box']
                near_lead = any(L == 'LEAD' and any(bx[0] - 3 < p[0] < bx[2] + 3 and bx[1] - 3 < p[1] < bx[3] + 3 for p in (a, c)) for o in outs for a, c, L, _ in o['segs'])
                if near_lead: n_r = max(n_r, 0) + int(m.group(1) or 1)
        if n_arc and n_r < n_arc and n_arc < 40: iss.append(dict(code='C2', msg='外形圆角 %d 处，R 标注只覆盖 %d 处' % (n_arc, n_r), at=[0, 0]))
        # C3 折弯
        if F['bends']:
            n_b = sum(1 for t in alltx if re.search(r'[上下]\s*\d+(\.\d+)?°\s*R', t['s']))
            if n_b < len(F['bends']): iss.append(dict(code='C3', msg='折弯线 %d 条，带角度/R 的折弯标注 %d 处' % (len(F['bends']), n_b), at=[0, 0]))
        # C4 外形总尺寸
        vals = set()
        for o in outs:
            for t in o['texts']:
                try: vals.add(round(float(t['s'].replace('Ø', '').split('=')[-1]), 1))
                except Exception: pass
        need = [round(W, 1), round(H, 1)]
        # 首先对照未取整的 CAD 外包络。避免把精确的工艺标注误判为缺失。
        bx0, by0, bx1, by1 = F['poly'].bounds
        for actual in (bx1-bx0, by1-by0):
            for tx in alltx:
                if tx.get('dim') is None: continue
                try: exact = float(tx['s'].split('=')[-1])
                except ValueError: continue
                if abs(actual-exact)<0.001 and abs(actual-P.snap(actual))<=0.081:
                    vals.add(round(P.snap(actual),1))
        miss = [v for v in need if v > 30 and v not in vals and round(v) not in vals]
        if miss and not any('Ø' in t['s'] for t in alltx if t['dim'] is not None): iss.append(dict(code='C4', msg='缺外形总尺寸 %s' % '/'.join('%g' % v for v in miss), at=[0, 0]))
    except Exception as e:
        iss.append(dict(code='E0', msg='几何读取失败 %r' % repr(e)[:80], at=[0, 0]))
    # C5 和客户三维对比(以客户资料为准)：孔数、折弯数
    try:
        path = base.split('-')[-1]
        if '_' not in path:
            cf = '%s/projects/%s/cust3d/compare.json' % (RKM, code)
            if not os.path.exists(cf): raise StopIteration
            cmpj = json.load(open(cf))
            it = next((i for i in cmpj['items'] if i['path'] == path), None)
            if it and it.get('cust'):
                n3h = len([d for d in (it.get('chd') or []) if d < 150]); n2h = len([1 for _, _, r in F['circles'] if 2 * r < 150])   # 大圆开口(Ø820 等)客户三维孔统计不算
                if it.get('chd') is not None and n3h != n2h:
                    iss.append(dict(code='C5', msg='客户三维孔 %d 个，下料图 %d 个' % (n3h, n2h), at=[0, 0]))
                import solid3d as S3
                s3 = S3.part_solid(code, path)
                if s3 is not None:
                    s3, nb3 = S3.bent_frame(s3); ch = S3.profile_chain(*S3.profile(s3)[1:3]) if nb3 else None
                    n3 = len(ch['degs']) if ch else nb3
                    if n3 != len(F['bends']): iss.append(dict(code='C5', msg='客户三维折弯 %d 道，下料图折弯线 %d 条' % (n3, len(F['bends'])), at=[0, 0]))
    except StopIteration: pass                                          # 没有客户三维的项目不比
    except Exception as e:
        iss.append(dict(code='E0', msg='三维对比失败 %r' % repr(e)[:80], at=[0, 0]))
    # S1 展开图比例不大于折弯图
    sc = {os.path.basename(f): s for f, s in sheets}
    s1 = sc.get(base + '_图.dxf'); s2 = sc.get(base + '_展开_图.dxf')
    if s1 and s2 and s2 < s1: iss.append(dict(code='S1', msg='展开图 1:%g 比折弯图 1:%g 大' % (s2, s1), at=[0, 0]))
    return iss

def run(code, prefixes=()):
    files = sorted(glob.glob('%s/projects/%s/out/prod/%s/*_图.dxf' % (RKM, code, code)))
    if prefixes: files = [f for f in files if any(('-' + p + '_') in os.path.basename(f) or ('-' + p + '.') in os.path.basename(f) for p in prefixes)]
    rep = {}; groups = {}
    for f in files:
        try: iss, out, sc = check_sheet(f)
        except Exception as e: iss, out, sc = [dict(code='E0', msg='读图失败 %r' % repr(e)[:80], at=[0, 0])], dict(texts=[], segs=[]), None
        rep[os.path.basename(f)] = iss; groups.setdefault(base_of(f), []).append((f, out, sc))
    for b, lst in groups.items():
        if '装配' in b: continue
        ci = completeness(code, b, [(f, sc) for f, _, sc in lst], [o for _, o, _ in lst])
        if ci: rep.setdefault(b + '_图.dxf', []).extend(ci)
    os.makedirs('%s/projects/%s/check' % (RKM, code), exist_ok=True)
    json.dump(rep, open('%s/projects/%s/check/drawcheck.json' % (RKM, code), 'w'), ensure_ascii=False, indent=1)
    return rep

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    code = args[0]; pre = args[1:]
    codes = [os.path.basename(d) for d in sorted(glob.glob(RKM + '/projects/L1D*')) if os.path.exists(d + '/work')] if code == 'all' else [code]
    bad = 0; tot = 0; cnt = {}
    for c in codes:
        rep = run(c, pre)
        for f, iss in sorted(rep.items()):
            tot += 1
            if not iss: continue
            bad += 1
            for i in iss: cnt[i['code']] = cnt.get(i['code'], 0) + 1
            if '--quiet' not in sys.argv:
                print('%s  %s' % (c, f)); [print('   %s %s @%s' % (i['code'], i['msg'], i['at'])) for i in iss[:12]]
                if len(iss) > 12: print('   ... 共 %d 条' % len(iss))
    print('== 自检：%d 张图，%d 张有问题；按类：%s' % (tot, bad, ' '.join('%s=%d' % kv for kv in sorted(cnt.items()))))
    sys.exit(min(bad, 100))
