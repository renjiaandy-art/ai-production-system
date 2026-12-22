"""AI生产系统 · PL 清单项目下料图（DXF）+ 生产图纸(PDF) + 零件三维(平板实体) 生成
python3 sx_dxf.py <项目代号> <历史匹配 histmatch.json> <图纸库根目录>
每块钢板按优先级取几何：
  A 同图号同序号的历史下料图 → 原样复用
  B 同序号、同厚度、同下料尺寸的同系列历史图 → 复用，标「核对孔位」
  C 同序号、同厚度、只差一个边长 → 同系列历史图沿长度方向拉伸，标「核对孔距」
  D 都没有 → 按 BOM 下料尺寸出外形，标「待补孔/折弯线(按原图)」
  S 有客户三维(STEP) → 由三维提取（sx_step.py 写入 overrides）
输出: projects/<代号>/out/dxf/*.DXF、out/prod/<代号>/<零件号>.pdf/.dxf、out/p3d/<代号>/<零件号>.json、work/<代号>_prod.json、mes/web/d/<代号>/flat.json、dxf_index.json"""
import os, sys, json, math, re, collections, shutil
import ezdxf
from shapely.geometry import LineString, Polygon, Point
from shapely.ops import polygonize, unary_union
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE)
sys.path.insert(0, HERE); import sxbom, proddraw, sx_split, sx_blank, site_rules
from cut_output import save_cut, inspect_cut, CutError, digest
def q(v): return round(float(v), 3)
# ---------- 读历史 DXF → 几何 ----------
def read_geo(path):
    doc = ezdxf.readfile(path); ms = doc.modelspace()
    if doc.units != 4 or ms.block_record.dxf.units not in (0,4):
        raise CutError('历史图单位未明确为毫米')
    # 旧图只作候选，不对块或圆弧作近似离散化后下发。
    for e in ms:
        if e.dxftype() not in ('LINE','CIRCLE','LWPOLYLINE','POLYLINE') or e.dxf.layer.upper() not in ('CUT','0','BEND'):
            raise CutError('历史图含非切割图元或待确认曲线')
        if e.dxftype() in ('POLYLINE','LWPOLYLINE') and e.has_arc:
            raise CutError('历史多段线带凸度，请按原图复核')
        if e.dxf.layer.upper()=='BEND' and e.dxftype()!='LINE':
            raise CutError('折弯图元异常')
    segs, circles, bends, arcs = [], [], [], []
    def add_seg(a, b, red):
        (bends if red else segs).append(((a[0], a[1]), (b[0], b[1])))
    for e in ms:
        t = e.dxftype(); red = e.dxf.layer.upper() == 'BEND' or e.dxf.get('color', 7) == 1
        if t == 'LINE': add_seg(e.dxf.start, e.dxf.end, red)
        elif t == 'CIRCLE': circles.append(((e.dxf.center[0], e.dxf.center[1]), e.dxf.radius))
        elif t in ('LWPOLYLINE', 'POLYLINE'):
            pts = [(p[0], p[1]) for p in (e.get_points('xy') if t == 'LWPOLYLINE' else [v.dxf.location for v in e.vertices])]
            if (e.closed if t == 'LWPOLYLINE' else e.is_closed) and pts[-1] != pts[0]: pts.append(pts[0])
            for i in range(len(pts) - 1): add_seg(pts[i], pts[i + 1], red)
    return dict(segs=segs, circles=circles, bends=bends)
def loops(g):
    """线段 → 外形(最大闭合区) + 内孔(其它闭合区)"""
    sn = lambda p: (round(p[0] * 10) / 10, round(p[1] * 10) / 10)
    lines = [LineString([sn(a), sn(b)]) for a, b in g['segs'] if sn(a) != sn(b)]
    polys = list(polygonize(unary_union([l for l in lines]))) if lines else []
    polys = sorted(polys, key=lambda p: -p.area)
    if g['circles']:
        c, r = max(g['circles'], key=lambda x: x[1]); x0, y0, x1, y1 = bbox_of(g)
        if 2 * r >= 0.97 * max(x1 - x0, y1 - y0): return Polygon(Point(c).buffer(r, 64).exterior), []
    if not polys: return None, []
    outer = polys[0]
    # 外形可能被内部线切成几块：取所有块的并集外轮廓
    U = unary_union([p for p in polys if outer.buffer(1).contains(p.representative_point())] or [outer])
    if U.geom_type != 'Polygon': U = max(U.geoms, key=lambda p: p.area)
    outer = Polygon(U.exterior)
    inner = [Polygon(i) for i in U.interiors]
    return outer, inner
def fits(g, L, W):
    """历史图仅允许长宽互换，不放宽尺寸匹配、不拉伸凑数"""
    x0, y0, x1, y1 = bbox_of(g); a, b = sorted([x1 - x0, y1 - y0]); c, d = sorted([L, W])
    ok = lambda u, v: math.isclose(u, v, abs_tol=0.0001, rel_tol=0)
    return ok(a, c) and ok(b, d)
# ---------- 拉伸 ----------
def stretch(g, axis, at, d):
    f = lambda p: ((p[0] + d, p[1]) if p[0] > at else p) if axis == 0 else ((p[0], p[1] + d) if p[1] > at else p)
    return dict(segs=[(f(a), f(b)) for a, b in g['segs']], bends=[(f(a), f(b)) for a, b in g['bends']], circles=[(f(c), r) for c, r in g['circles']])
def flange_ext_flat(g, frm, to, end=None, add_bend_at=None):
    """展开图端头翻边加长 to-frm：折弯线定方向；端头条带(外边到最近折弯线)最窄的那一/两端，在离外边 3mm 处拉长。
    end='lo'/'hi' 指定端头；add_bend_at：客户展开图漏了这道折弯线(三维有)时，在离加长后外边这个距离补上折弯线"""
    d = to - frm; b = g['bends']
    hz = sum(abs(q[1] - p[1]) < abs(q[0] - p[0]) for p, q in b) >= len(b) / 2; ax = 1 if hz else 0
    cs = sorted((p[ax] + q[ax]) / 2 for p, q in b); x0, y0, x1, y1 = bbox_of(g); lo, hi = (y0, y1) if ax else (x0, x1)
    w_lo, w_hi = cs[0] - lo, hi - cs[-1]; m = min(w_lo, w_hi); ends = []
    if end: ends = [end]
    else:
        if w_hi < frm and w_hi - m < 3: ends.append('hi')
        if w_lo < frm and w_lo - m < 3: ends.append('lo')
    for e in ends:
        near = min(b, key=lambda s_: abs((s_[0][ax] + s_[1][ax]) / 2 - (hi if e == 'hi' else lo)))
        if e == 'hi': g = stretch(g, ax, hi - 3, d); hi += d
        else: g = stretch(g, ax, lo + 3, d); hi += d
        if add_bend_at:                                               # 补折弯线：横向范围照最近那道折弯线
            v = hi - add_bend_at if e == 'hi' else lo + add_bend_at
            o0, o1 = sorted((near[0][1 - ax], near[1][1 - ax]))
            seg = ((o0, v), (o1, v)) if ax else ((v, o0), (v, o1))
            g = dict(g, bends=list(g['bends']) + [seg])
    return g, ends
def bbox_of(g):
    xs = [p[0] for s in g['segs'] for p in s] + [c[0] + s * r for c, r in g['circles'] for s in (-1, 1)] or [0]
    ys = [p[1] for s in g['segs'] for p in s] + [c[1] + s * r for c, r in g['circles'] for s in (-1, 1)] or [0]
    return min(xs), min(ys), max(xs), max(ys)
def rect_geo(L, W):
    P = [(0, 0), (L, 0), (L, W), (0, W)]
    return dict(segs=[(P[i], P[(i + 1) % 4]) for i in range(4)], circles=[], bends=[])
# ---------- 写 DXF / PDF ----------
def write_dxf(g, f, title, expected=None):
    from cut_scale import new_cut_drawing
    doc = new_cut_drawing(); ms = doc.modelspace()
    for n, c in (('CUT', 7), ('BEND', 1), ('TEXT', 3)): doc.layers.add(n, color=c)
    x0, y0, x1, y1 = bbox_of(g); m = lambda p: (p[0] - x0, p[1] - y0)
    for a, b in g['segs']:
        if math.dist(a, b) > 1e-6: ms.add_line(m(a), m(b), dxfattribs={'layer': 'CUT'})      # 矢量提取偶有重合端点，零长度不是切割边
    for c, r in g['circles']: ms.add_circle(m(c), r, dxfattribs={'layer': 'CUT'})
    for a, b in g['bends']: ms.add_line(m(a), m(b), dxfattribs={'layer': 'BEND', 'color': 1})
    return save_cut(doc, f, expected)

def write_pdf(g, f, info):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for fp in ('/System/Library/Fonts/STHeiti Medium.ttc', '/System/Library/Fonts/PingFang.ttc', HERE + '/simhei.ttf'):
        if os.path.exists(fp): font_manager.fontManager.addfont(fp); plt.rcParams['font.family'] = font_manager.FontProperties(fname=fp).get_name(); break
    x0, y0, x1, y1 = bbox_of(g); W, H = x1 - x0, y1 - y0
    fig = plt.figure(figsize=(16.54, 11.69)); ax = fig.add_axes([0.05, 0.2, 0.9, 0.72]); ax.set_aspect('equal'); ax.axis('off')
    for a, b in g['segs']: ax.plot([a[0] - x0, b[0] - x0], [a[1] - y0, b[1] - y0], 'k-', lw=0.8)
    for a, b in g['bends']: ax.plot([a[0] - x0, b[0] - x0], [a[1] - y0, b[1] - y0], 'r--', lw=0.8)
    for c, r in g['circles']: ax.add_patch(plt.Circle((c[0] - x0, c[1] - y0), r, fill=False, lw=0.5))
    ax.annotate('', (0, -H * 0.04), (W, -H * 0.04), arrowprops=dict(arrowstyle='<->', lw=0.6)); ax.text(W / 2, -H * 0.07, '%g' % round(W, 1), ha='center', fontsize=9)
    ax.annotate('', (-W * 0.03, 0), (-W * 0.03, H), arrowprops=dict(arrowstyle='<->', lw=0.6)); ax.text(-W * 0.05, H / 2, '%g' % round(H, 1), va='center', rotation=90, fontsize=9)
    hc = collections.Counter(round(r * 2, 1) for c, r in g['circles'])
    ax.set_xlim(-W * 0.08, W * 1.02); ax.set_ylim(-H * 0.1, H * 1.02)
    tb = fig.add_axes([0.05, 0.03, 0.9, 0.13]); tb.axis('off')
    rows = [['零件', info['name'], '图号', info['dno'], '序号', info['find']], ['材质', 'Q235B', '板厚', 't%g' % info['t'], '件数', '%g 件/台' % info['qty']],
            ['下料尺寸', '%d×%d' % (info['L'], info['W']), '孔', ('  '.join('Ø%g×%d' % (d, n) for d, n in hc.most_common(5)) or '无'), '来源', info['src_txt']],
            ['下料图', info['dxf'][:60], '状态', (info['flag'][:28] + '…') if len(info['flag']) > 28 else (info['flag'] or '可直接用'), '出图', 'AI生产系统']]
    t = tb.table(cellText=rows, loc='center', cellLoc='left', colWidths=[0.07, 0.33, 0.06, 0.24, 0.06, 0.24]); t.auto_set_font_size(False); t.set_fontsize(8); t.scale(1, 1.5)
    if info['flag']: fig.text(0.05, 0.94, '★ ' + (info['flag'][:70] + ('…（详见核对清单）' if len(info['flag']) > 70 else '')), color='red', fontsize=12)
    fig.savefig(f); plt.close(fig)
# ---------- 主流程 ----------
def fmt_n(v): return ('%.2f' % v).rstrip('0').rstrip('.')


def main(code, hm_file, libroot):
    import drawing_pair, shop_cut
    R = '%s/projects/%s' % (RKM, code); T = json.load(open('%s/work/%s.json' % (R, code))); root = T['root']
    hm = {(r['par'], r['find']): r for r in json.load(open(hm_file)).get(code, [])}
    ov_dir = R + '/overrides'                       # S 类：三维提取结果（sx_step.py）
    pays = json.load(open('%s/work/%s_payloads.json' % (R, code)))
    pn_of = {}
    for p in pays:
        for r in p['parts']: pn_of[r['part_no'].split('-', 2)[-1]] = r['part_no']
    for d in ('out/dxf', 'out/prod/' + code, 'out/p3d/' + code): os.makedirs('%s/%s' % (R, d), exist_ok=True)
    prod, flat, index = {}, {}, []
    ONLY = [x for x in os.environ.get('SX_ONLY', '').split(',') if x]   # 局部重出图(redraw.py)：只重画这些件，其余沿用上次结果
    want = lambda path: not ONLY or path in ONLY
    if ONLY:
        md0 = '%s/mes/web/d/%s' % (R, code)
        prod = json.load(open('%s/work/%s_prod.json' % (R, code))); flat = json.load(open(md0 + '/flat.json')); index = json.load(open(md0 + '/dxf_index.json'))
    PROC = json.load(open(R + '/process.json')) if os.path.exists(R + '/process.json') else {}
    def asm_parts(c):
        f = '%s/projects/%s/asm.json' % (RKM, c)
        return json.load(open(f)).get('parts', {}) if os.path.exists(f) else {}
    AP = asm_parts(code); AP2 = asm_parts(PROC['fold_from']) if PROC.get('fold_from') else {}
    def fold_of(path):
        if (PROC.get('fold') or {}).get(path): return {'deg': PROC['fold'][path]}          # 人工给的折弯角(三维来自客户 STEP 时)
        for src in (AP, AP2):
            v = src.get(path) or {}
            f = v.get('fold') or next((i.get('fold') for i in v.get('inst', []) if i.get('fold')), None)
            if f: return f
        return None
    approved = site_rules.verify(code, R, root)
    strips = site_rules.strip_rows(approved)
    def marked(k, qty):
        import hole_marks
        pn = pn_of.get(k['path'])
        signed = strips.get(pn)
        if not signed:
            if pn and hole_marks.required(pn):
                raise site_rules.ReviewRequired('专用规则待复核：未核准的钢带 '+pn)
            return False
        if want(k['path']):
            hole_marks.rebuild(R, code, pn, qty, signed, prod, index)
            if 'rect' in signed:
                x,y,w,h = signed['rect']
                flat[pn] = dict(outer=[[x,y],[x+w,y],[x+w,y+h],[x,y+h],[x,y]], holes=[],inner=[])
        return True
    for par, k, qty, name in sxbom.plate_list(root):
        if marked(k,qty): continue
        # 个别项目已签审的整件图（私有）。返回 True 表示本件已处理。
        if site_rules.hook('plate', code, R, par, k, qty, name, prod, flat, index, want, default=False): continue
        dno = par.get('dno') or par['code']; r = hm.get((dno, k['find']), {})
        path = k['path']; pn = pn_of.get(path) or '%s-%s-%s' % (code, par['code'], path)
        if not want(path): continue
        index = [i for i in index if i.get('pn') != pn]
        L, W, t = k['L'], k['W'], k['H']; flag = ''; src_txt = ''
        blank0 = (L, W); signed = (PROC.get('cut_size') or {}).get(path)
        ovf = '%s/%s.json' % (ov_dir, pn)
        if os.path.exists(ovf):
            g = json.load(open(ovf)); src = g.get('src', '')
            if src.startswith('原图矢量'):                     # V 类：从原图 PDF 矢量精确提取(pipe/vex.py)
                cls = 'V'; src_txt = src[:60]; flag = g.get('flag', '')
            elif src.startswith('原图'):
                cls = 'R'; src_txt = src[:60]; cf = {'high': '高', 'medium': '中', 'low': '低'}.get(g.get('confidence', ''), '?')
                flag = '读原图生成(把握%s)：%s' % (cf, g.get('flag', '')) if g.get('confidence') != 'high' or g.get('flag') else ''
            else: cls = 'S'; src_txt = '客户三维 ' + src; flag = g.get('flag', '')
            if g.get('pending_flat') or '展开尺寸和折弯线待核' in flag:
                cls = 'D'
            g = dict(segs=[tuple(map(tuple, s)) for s in g['segs']], circles=[(tuple(c), rr) for c, rr in g['circles']], bends=[tuple(map(tuple, s)) for s in g.get('bends', [])])
        else:
            cls = None
            # 禁止由其他件的相近尺寸或拉伸生成新的切割图。
            for sp in r.get('same_part', []):
                sp = sp[0] if isinstance(sp, list) else sp
                try:
                    candidate = read_geo(os.path.join(libroot, sp))
                except Exception as err:
                    print('历史图不能复用', pn, str(err)[:140])
                    continue
                if fits(candidate, *(signed if sx_blank.valid(signed) else (L, W))):
                    cls, g = 'A', candidate
                    src_txt = '历史图 ' + os.path.basename(sp)[:40]
                    break
            if cls is None:
                cls = 'D'; g = rect_geo(L, W); src_txt = 'BOM 下料尺寸'; flag = '只有外形：孔、缺口、折弯线待按原图补'
        fe = (PROC.get('flange_ext') or {}).get(path)
        if fe and g.get('bends'):                                        # 客户批准端头翻边加长：展开图在端头条带外 3mm 处拉长(和三维改法一致)
            g, fe_ends = flange_ext_flat(g, fe['from'], fe['to'], fe.get('end'), fe.get('add_bend_at'))
            if fe_ends:
                x0_, y0_, x1_, y1_ = bbox_of(g); ext_ = (x1_ - x0_, y1_ - y0_)
                L, W = (max(ext_), min(ext_)) if L >= W else (min(ext_), max(ext_))
        xh = (PROC.get('extra_holes') or {}).get(path); xnote = []
        if xh:                                                          # 附加图加工孔(客户附加图，process.json extra_holes)：与原有孔重叠的不加，进核对清单
            add, skip = [], []
            for x_, y_ in xh['pts']:
                hit = next(((c, rr) for c, rr in g['circles'] if math.hypot(c[0] - x_, c[1] - y_) < rr + xh['d'] / 2), None)
                if hit and xh.get('clash_shift'):                       # 客户批复：和原有孔重合的那个往里(朝零件中部)移 clash_shift
                    x0_, _, x1_, _ = bbox_of(g); dx_ = xh['clash_shift'] * (1 if x_ < (x0_ + x1_) / 2 else -1)
                    if not any(math.hypot(c[0] - x_ - dx_, c[1] - y_) < rr + xh['d'] / 2 for c, rr in g['circles']):
                        flag = (flag + '；' if flag else '') + '附加图孔(%g,%g)与原有Ø%g孔重合，按客户批复移%gmm' % (x_, y_, round(hit[1] * 2, 1), xh['clash_shift']); x_ += dx_; hit = None   # 逐孔明细只进核对清单，生产图上只写一条总说明
                (skip if hit else add).append((x_, y_, hit))
            g['circles'] = list(g['circles']) + [((x_, y_), xh['d'] / 2) for x_, y_, _ in add]
            xnote.append('%d×Ø%s%s 孔按%s' % (len(add), fmt_n(xh['d']), (' ' + xh['tol']) if xh.get('tol') else '', xh.get('src', '附加图')))
            if skip: flag = (flag + '；' if flag else '') + '附加图 Ø%s 孔 %d 处与原有孔重叠未加：%s' % (fmt_n(xh['d']), len(skip), '、'.join('(%g,%g)碰Ø%g' % (x_, y_, round(h[1] * 2, 1)) for x_, y_, h in skip))
        hd = (PROC.get('hole_d') or {}).get(path)
        if hd:                                                          # 孔径更改(审图/客户批复，process.json hole_d)：from→to，三维、下料图、生产图都跟着变
            nh_ = sum(1 for c, rr in g['circles'] if abs(2 * rr - hd['from']) < 0.05)
            g['circles'] = [(c, hd['to'] / 2 if abs(2 * rr - hd['from']) < 0.05 else rr) for c, rr in g['circles']]
            if nh_: xnote.append('%d-Ø%s 孔改为 Ø%s(%s)' % (nh_, fmt_n(hd['from']), fmt_n(hd['to']), hd.get('src', '审图意见')))
        # 毛坯只作合理性检查，下料依据取图纸或三维的真实展开。不能解释的差值只扣住本件，见 sx_blank。
        plan = shop_cut.plan(approved, pn, qty)
        single = plan.get(pn)
        if plan:
            # 该源图只作成形/拼接基准。实切必须逐张按工艺坐标及独立签认指纹重新生成。
            if cls == 'D' or 'overrides/'+pn+'.json' not in approved['approved']:
                raise site_rules.ReviewRequired('缺少成形基准 '+pn)
            x0_, y0_, x1_, y1_ = bbox_of(g)
            L, W = x1_ - x0_, y1_ - y0_
            src_txt = '本批实切图，成形尺寸按原图'
            if single and single.get('note'): xnote.append(single['note'])
        elif cls != 'D':
            x0_, y0_, x1_, y1_ = bbox_of(g); real = (x1_ - x0_, y1_ - y0_)
            if signed is not None: ref, exact = signed, (True, True)                    # 人工核准的实切长宽优先
            elif any(k.get('size_signed') or ()): ref, exact = blank0, k['size_signed']      # 翻边加长也不能盖过批准值
            else: ref, exact = (L, W), (False, False)
            size, gap = sx_blank.settle(real, ref, exact)
            if size is None:
                cls = 'D'; flag = (flag + '；' if flag else '') + '外形实测 %s，与下料依据 %s 不符，停发待核' % (sx_blank.text(real), sx_blank.text(ref))
                L, W = blank0; g = rect_geo(L, W)
            else:
                L, W = size
                gap0 = sx_blank.settle(real, blank0)[1]
                if gap0 > sx_blank.EXACT: flag = (flag + '；' if flag else '') + '下料实测 %s，BOM 毛坯 %s' % (sx_blank.text(size), sx_blank.text(blank0))
        info = dict(name=k['zh'], dno=dno, find=k['find'], t=t, qty=qty, L=L, W=W, dxf=name, flag=flag, src_txt=src_txt)
        title = [name.replace('.DXF', ''), '%s  %s' % (src_txt, flag)]
        base = '%s/out/prod/%s/%s' % (R, code, pn)
        drill = PROC.get('shop_cut_diameters',{}).get(path) if approved.get('process') else None
        source = shop_cut.formed(base+'.dxf') if single or drill else base+'.dxf'
        os.makedirs(os.path.dirname(source),exist_ok=True)
        write_dxf(g, source, title, [L, W])
        if drill and not single:
            if cls == 'D':
                raise site_rules.ReviewRequired('缺工艺孔基准 '+pn)
            write_dxf(shop_cut.drill_cut(g,drill),base+'.dxf',title,[L,W])
            xnote.append("名义 Ø%g，实切 %d×Ø%g。" % (drill['nominal'],drill['count'],drill['cut']))
        if single:
            L,W = shop_cut.render(approved,pn,base+'.dxf',qty,PROC,path)
            info.update(L=L,W=W)
        if cls != 'D' and not (plan and not single):
            shutil.copy(base + '.dxf', '%s/out/dxf/%s' % (R, name))
        files = [{'f': pn, 'label': '', 'qty': qty, 'scale': '', 'size': 'A3', 'cut': True, 'cutSize': [L, W], 'cutName': name}]; nsplit = 0
        try:
            from asm3d import read_flat
            F = read_flat(base + '.dxf'); kg = round((F['poly'].area - sum(math.pi * r * r for _, _, r in F['circles'])) * t * 7.85e-6, 2)
            head = name.rsplit(' - ', 1)[-1].split(' ')[0]; fd = fold_of(path)
            pinfo = dict(solid=(code, path), name=k['zh'], dno=head, mat=(k.get('spec') or 'EN,S235JR').split(',')[-1].strip('_ '), t=t, qty=qty, kg=kg, fold=fd, tap=(PROC.get('tap') or {}).get(path), bend_r=(PROC.get('bend_r') or {}).get(path), flange_ext=fe, mesh=(PROC.get('mesh') or {}).get(path),
                         notes_extra=xnote + ([PROC['mesh'][path]['note']] if path in (PROC.get('mesh') or {}) else []))              # 待核信息只进核对清单，不上生产图(工程师 12-08：零件图不能出现待核/见原图)
            bx0, by0, bx1, by1 = F['poly'].bounds; kd = None; cuts = None; flat_split = False
            if F['bends']:                                                # 折弯板：跨折弯方向展开超 2m 就在折弯线上拆(工程师 12-07，进风罩 U 形围板也要拆)
                kd = F['bends'][0][0]; Lf = bx1 if kd == 'v' else by1
                cuts = (PROC.get('split') or {}).get(path) or sx_split.split_cuts([b for _, b in F['bends']], Lf)
            elif not F['bends'] and cls != 'D':                                          # 超 2m 平板(管板)：拼缝避开孔区
                r_ = sx_split.flat_cuts(F, frm=(PROC.get('split_from') or {}).get(path, 'bottom'))
                if r_: kd, cuts = r_; flat_split = True
            fs_ = (PROC.get('frame_split') or {}).get(path)
            if plan:
                if single:
                    cuts = None
                    fs_ = None
                    if single.get('reverse') and fd:
                        fd = dict(fd,deg=list(reversed(fd['deg'])))
                    pinfo.update(fold=fd)
                elif not cuts or len(cuts)+1 != sum(len(v['pieces']) for v in plan.values()) + sum(key.startswith(pn+'_') for key in approved.get('pending_cuts',{})):
                    raise site_rules.ReviewRequired('拆分方案与签审不符 '+pn)
            if cls == 'D':
                write_pdf(g, base + '.pdf', info)
            elif not cuts and not (fs_ and F['poly'].interiors):
                proddraw.plate_drawing_checked(base + '.dxf', base, pinfo)
                if pinfo.get('size'): files[0]['size'] = pinfo['size']
            if fs_ and not cuts and F['poly'].interiors:                   # 框形厚板：4 根条料组焊(上下通长 + 左右夹中间)，省料
                from shapely.geometry import box as _box
                w_ = fs_['w']; P_ = F['poly']; X1, Y1 = bx1, by1
                strips = [('A', _box(0, 0, X1, w_), 2, '上下条料(通长)'), ('B', _box(0, w_, w_, Y1 - w_), 2, '左右条料(夹在 A 之间)')]
                os.remove('%s/out/dxf/%s' % (R, name)); files = [{'f': pn, 'label': '组焊总图', 'qty': qty, 'scale': '', 'size': 'A3', 'cut': False}]
                for tag, bb, nq, lab in strips:
                    pc = P_.intersection(bb); x0_, y0_ = pc.bounds[0], pc.bounds[1]
                    from cut_scale import new_cut_drawing
                    d_ = new_cut_drawing(); ms_ = d_.modelspace(); d_.layers.add('CUT', color=7)
                    ms_.add_lwpolyline([(x - x0_, y - y0_) for x, y in pc.exterior.coords], close=True, dxfattribs={'layer': 'CUT'})
                    for cx, cy, rr in F['circles']:
                        if pc.buffer(-0.1).contains(Point(cx, cy)): ms_.add_circle((cx - x0_, cy - y0_), rr, dxfattribs={'layer': 'CUT'})
                    fo = '%s_%s.dxf' % (base, tag); piece_size = save_cut(d_, fo, [pc.bounds[2]-pc.bounds[0], pc.bounds[3]-pc.bounds[1]])
                    h2 = '%s.%s' % (head, tag); n2 = name.replace(head, h2).replace(',%g件' % qty, ',%g件' % (qty * nq)) if (',%g件' % qty) in name else name.replace(head, h2)
                    shutil.copy(fo, '%s/out/dxf/%s' % (R, n2))
                    F2 = read_flat(fo); kg2 = round((F2['poly'].area - sum(math.pi * r * r for _, _, r in F2['circles'])) * t * 7.85e-6, 2)
                    proddraw.plate_drawing_checked(fo, fo[:-4], dict(pinfo, solid=None, name='%s %s' % (k['zh'], lab), dno=h2, kg=kg2, qty=qty * nq,
                                           notes_extra=pinfo['notes_extra'] + ['本件为 %s 的组焊条料 %s(每件 %d 根)：A 上下通长、B 左右夹在 A 之间；对接处开坡口焊透、磨平，焊后钻底孔攻丝' % (head, tag, nq)]))
                    files.append({'f': '%s_%s' % (pn, tag), 'label': '条料 %s ×%d' % (tag, nq), 'qty': qty * nq, 'scale': '', 'size': 'A3', 'cut': True, 'cutName': n2, 'cutSize': piece_size})
                proddraw.frame_weld_drawing(base + '.dxf', base, pinfo, w_)   # 组焊总图：焊缝符号 + 跨焊缝孔距(工程师 12-09)
                nsplit = 2
            if cuts:
                if True:
                    outs = ['%s_%d.dxf' % (base, i + 1) for i in range(len(cuts) + 1)]
                    if plan:
                        refs = [shop_cut.formed(fo) for fo in outs]
                        os.makedirs(os.path.dirname(refs[0]),exist_ok=True)
                        pcs = [(fo,w,idx) for fo,(_,w,idx) in zip(outs,sx_split.split_dxf(F,cuts,kd,refs))]
                    else:
                        pcs = sx_split.split_dxf(F, cuts, kd, outs)
                        os.remove('%s/out/dxf/%s' % (R, name))
                    nsplit = len(pcs)
                    files = [{'f': pn, 'label': '拆分总图(不下料)', 'qty': qty, 'scale': '', 'size': 'A3', 'cut': False}]
                    proddraw.split_overview(base + '.dxf', base, dict(pinfo, solid=None, name=k['zh'] + ' 拆分总图'), kd, cuts, ['%s.%d' % (head, j + 1) for j in range(len(pcs))])
                    degs = (fd or {}).get('deg') or []
                    for i, (fo, wpc, idx) in enumerate(pcs):
                        h2 = '%s.%d' % (head, i + 1); n2 = name.replace(head, h2)
                        piece = '%s_%d' % (pn, i + 1)
                        nq = qty
                        if plan:
                            if piece not in plan: continue  # 同图多片已合并计量
                            row = plan[piece]
                            nq = qty*len(row['pieces'])
                            n2 = site_rules.cut_name(approved,piece,n2,nq)
                            shop_cut.render(approved,piece,fo,nq,PROC,path+'_'+str(i+1))
                            if row.get('reverse'): idx=idx[::-1]
                            if len(row.get('bends',[])) != len(idx):
                                raise site_rules.ReviewRequired('分片折弯数不符 '+piece)
                        shutil.copy(fo, '%s/out/dxf/%s' % (R, n2))
                        F2 = read_flat(fo); kg2 = round((F2['poly'].area - sum(math.pi * r * r for _, _, r in F2['circles'])) * t * 7.85e-6, 2)
                        proddraw.plate_drawing_checked(fo, fo[:-4], dict(pinfo, solid=None, split_dims=True if 8 <= len(F2['circles']) <= 156 else None, name='%s 第%d块' % (k['zh'], i + 1), dno=h2, kg=kg2, qty=nq,
                                               fold={'deg': [degs[j] for j in idx]} if degs else None,
                                               notes_extra=[n_ for n_ in pinfo['notes_extra'] if not (xh and ('Ø%s' % fmt_n(xh['d'])) in n_ and not any(abs(2 * r_ - xh['d']) < 0.05 for _, _, r_ in F2['circles']))] + [('超 2m 拆分：从下边往上 2000 处一条拼缝(本图坐标 %s=%s；碰孔时落在两排孔正中)，共 %d 块，开坡口对接焊，焊后磨平、校平' % ('y' if kd == 'h' else 'x', '/'.join('%g' % c for c in cuts), len(pcs))) if flat_split else ('超 2m 拆分：共 %d 块，在折弯线处拼接，拼接处按原折弯角度坡口焊接' % len(pcs))]))
                        files.append({'f': '%s_%d' % (pn, i + 1), 'label': '拆分 %d/%d' % (i + 1, len(pcs)), 'qty': nq, 'scale': '', 'size': 'A3', 'cut': True, 'cutName': n2, 'cutSize': inspect_cut(fo)})
            files2 = []                                                   # 孔位图单独列一张(RJ 12-12：孔位藏在第 2 页看不到，像漏标)
            for fe_ in files:
                files2.append(fe_); fb_ = '%s/out/prod/%s/%s' % (R, code, fe_['f'])
                if fe_.get('cut') and drawing_pair.current(fb_ + '_孔位_图.dxf') and os.path.exists(fb_ + '.pdf'):
                    import fitz
                    d_ = fitz.open(fb_ + '.pdf')
                    if d_.page_count >= 2:
                        d2_ = fitz.open(); d2_.insert_pdf(d_, from_page=d_.page_count - 1, to_page=d_.page_count - 1); d2_.save(fb_ + '_孔位.pdf'); d2_.close()
                        d1_ = fitz.open(); d1_.insert_pdf(d_, from_page=0, to_page=d_.page_count - 2); d_.close(); d1_.save(fb_ + '.tmp.pdf'); d1_.close(); os.replace(fb_ + '.tmp.pdf', fb_ + '.pdf')
                        fe_['label'] = ((fe_['label'] + ' ') if fe_['label'] else '') + '外形'
                        files2.append(dict(fe_, f=fe_['f'] + '_孔位', label=fe_['label'][:-2] + '孔位图(全部圆孔位置、孔径)', cut=False))
                        if drawing_pair.current(fb_ + '_坐标_图.dxf') and os.path.exists(fb_ + '_坐标.pdf'): files2.append(dict(fe_, f=fe_['f'] + '_坐标', label=fe_['label'][:-2] + '孔位坐标图(定位边 + 孔号 + 坐标表)', cut=False))
                    else: d_.close()
            files = files2
        except CutError:
            raise
        except Exception as e:
            if approved: raise
            print('生产图纸失败(退回简图)', pn, repr(e)[:200]); write_pdf(g, base + '.pdf', info)
        if cls == 'D':
            # 只有包络的占位图只能做预览，不能出现在下料单张或合集。
            for item in files:
                if item.get('cut'):
                    item.update(cut=False,nodxf=True,cad=False,developed=False)     # 占位图不得登记旧的同名 CAD
        sx_blank.check_split(PROC, path, pn, files)
        for item in files:
            if item.get('cut'):
                item['cutDigest'] = digest('%s/out/prod/%s/%s.dxf' % (R,code,item['f']))
        outer, inner = loops(g); x0, y0, x1, y1 = bbox_of(g)
        if outer is None: outer = Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        prof = [[q(x - x0), q(y - y0)] for x, y in list(outer.exterior.coords)[:-1]]
        holes = [{'c': [q(c[0] - x0), q(c[1] - y0)], 'r': q(rr)} for c, rr in g['circles'] if outer.contains(Point(c)) and rr * 2 < 0.98 * min(x1 - x0, y1 - y0)]
        holes += [{'pts': [[q(x - x0), q(y - y0)] for x, y in list(p.exterior.coords)[:-1]]} for p in inner]
        flat[pn] = {'outer': prof, 'holes': [h for h in holes if 'c' in h][:3000]}
        json.dump({'object': {'shapes': [{'type': 'extrude', 'profile': prof, 'depth': t, 'holes': holes, 'mat': 'steel', 'pos': [0, 0, 0], 'rot': [0, 0, 0]}],
                              'note': ('【待确认】' + flag) if flag else ''}}, open('%s/out/p3d/%s/%s.json' % (R, code, pn), 'w'))
        prod[pn] = {'files': files, 'kind': 'plate', 'notes': [src_txt], 'warn': [flag] if flag else [], 'src': name, 'v': 5}
        index.append(dict(pn=pn, dxf=name, cls=cls, src=src_txt, flag=flag, t=t, L=L, W=W, qty=qty, holes=single['holes'] if single else len(g['circles']), bends=len(g['bends']), split=nsplit))
    def prof(n, mult):                                                  # 扁钢/铝管/圆钢：生产图(工程师 12-07：生产图要体现)
        for kd in n['kids']:
            if kd['cls'] == 'raw' and kd.get('sec') in ('flat', 'alu', 'pipe', 'bar') and pn_of.get(kd['path']) and want(kd['path']):
                pn = pn_of[kd['path']]; sz = (kd.get('size') or '').replace('OD', '').replace('Ø', ''); q2 = kd['qty'] * mult
                if marked(kd,q2): continue
                head = sxbom.dxf_name(n, dict(kd, H=0), kd['qty']).split(' - ', 1)[1].split(' ')[0]
                m = re.match(r'(\d+(?:\.\d+)?)[xX×](\d+(?:\.\d+)?)', sz)
                inf = dict(L=kd['L'], name=kd['zh'], dno=head, mat=(kd.get('spec') or '').split(',')[-1].strip('_ '), qty=q2, kg=kd.get('uw') or 0,
                           bevel=(((PROC['bevel'][kd['path']] or {}).get('type', 'K') if isinstance(PROC['bevel'][kd['path']], dict) else 'K') if kd['path'] in (PROC.get('bevel') or {}) else None), ends=(PROC.get('profile_ends') or {}).get(kd['path']), notes_extra=[x for x in [(PROC.get('profile_notes') or {}).get(kd['path'])] if x])
                if kd['sec'] == 'flat' and m: inf.update(kind='flat', b=float(m.group(1)), h=float(m.group(2)), holes=(PROC.get('profile_holes') or {}).get(kd['path']))
                elif kd['sec'] in ('alu', 'pipe') and m: inf.update(kind='tube', od=float(m.group(1)), wall=float(m.group(2)))
                elif kd['sec'] == 'bar' and re.match(r'^[\d.]+$', sz): inf.update(kind='bar', d=float(sz), ushape=((PROC.get('profile_shape') or {}).get(kd['path']) or {}).get('u'))
                else: continue
                if not kd['L']: continue
                try:
                    if not site_rules.hook('profile', pn, '%s/out/prod/%s/%s' % (R, code, pn), inf, default=False):
                        proddraw.profile_drawing('%s/out/prod/%s/%s' % (R, code, pn), inf)
                    prod[pn] = {'files': [{'f': pn, 'label': '', 'qty': q2, 'scale': '', 'size': 'A3', 'cut': False}], 'kind': 'profile', 'notes': ['型材生产图'], 'warn': [], 'src': 'BOM', 'v': 5}
                except Exception as e:
                    if approved: raise
                    print('型材生产图失败', pn, repr(e)[:200])
            elif kd['cls'] == 'drawing': prof(kd, mult * kd['qty'])
    prof(root, 1)
    from hole_marks import required
    for stem in strips:
        matches = [v for v in prod.get(stem,{}).get('files',[]) if v['f']==stem and v.get('cut')]
        if len(matches)!=1 or matches[0].get('marks')!=(required(stem)['centers'] if stem in approved.get('strips',{}) else None):
            raise site_rules.ReviewRequired('专用规则待复核：缺钢带孔标 '+stem)
    # 不再批量改写全项目 DXF 单位。专用修订件也须附上下料依据和版本。
    ix_by_pn = {row['pn']: row for row in index}
    for group in prod.values():
        for f in group.get('files',[]):
            if not f.get('cut') or f.get('nodxf') or not want(f['f'].split('-')[-1].split('_')[0]):
                continue
            ix = ix_by_pn.get(f['f'])
            if ix and ix.get('L') and ix.get('W'):
                f.setdefault('cutSize', [ix['L'],ix['W']])
                f.setdefault('cutName', ix.get('dxf'))
            if 'cutDigest' not in f and ix and want(f['f'].split('-')[-1]):
                f['cutDigest'] = digest('%s/out/prod/%s/%s.dxf' % (R,code,f['f']))
    site_rules.hook('shop_views',code,R,prod,want)
    drawing_pair.bind(os.path.join(R,'out/prod',code), prod)
    json.dump(prod, open('%s/work/%s_prod.json' % (R, code), 'w'), ensure_ascii=False)
    md = '%s/mes/web/d/%s' % (R, code); os.makedirs(md, exist_ok=True)
    if not ONLY or json.load(open(md+'/flat.json')) != flat:
        json.dump(flat, open(md + '/flat.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump(index, open(md + '/dxf_index.json', 'w'), ensure_ascii=False, indent=0)
    print(code, dict(collections.Counter(i['cls'] for i in index)), '下料图', len(index))
if __name__ == '__main__': main(*sys.argv[1:4])
