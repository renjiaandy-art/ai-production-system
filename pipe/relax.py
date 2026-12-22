"""出图最后一步：尺寸数字自动避让(自检驱动)
对每个被压/被线穿过的尺寸数字，沿它自己的尺寸线找空位(界线之间 → 两端外侧，尺寸线延长到数字底下 → 翻到尺寸线另一侧)，
挑冲突最少的位置重画这个尺寸；不改尺寸本身，只挪数字。和出图逻辑无关，所有图通用。"""
import math
import numpy as np
import drawcheck as C
def _bbx(segs):
    if not segs: return np.zeros((0, 4))
    return np.array([(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])) for a, b, *_ in segs])
def _near(B, box, pad=0.5):
    if not len(B): return []
    return np.nonzero((B[:, 0] <= box[2] + pad) & (B[:, 2] >= box[0] - pad) & (B[:, 1] <= box[3] + pad) & (B[:, 3] >= box[1] - pad))[0]

TH = 2.5
def _u_of(e):
    p2 = e.dxf.defpoint2; p3 = e.dxf.defpoint3
    if e.dimtype == 1:
        dx, dy = p3[0] - p2[0], p3[1] - p2[1]; L = math.hypot(dx, dy) or 1; return (dx / L, dy / L)
    a = math.radians(e.dxf.get('angle', 0) or 0); return (math.cos(a), math.sin(a))

def relax(msp, frame=None, passes=2, log=None, views=None):
    dims = [e for e in msp if e.dxftype() == 'DIMENSION' and e.dimtype in (0, 1)]
    moved = 0
    for _ in range(passes):
        out = dict(texts=[], segs=[], dims=[], circles=[], solids=[])
        ents = list(msp); C.collect(ents, out)
        dent = [e for e in ents if e.dxftype() == 'DIMENSION']             # collect 里 dims 的编号顺序 = 这里的顺序
        texts = out['texts']; segs = [s for s in out['segs'] if s[2] != 'FRAME']; SB = _bbx(segs)
        PW = max([p[0] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)] or [420]); PH = max([p[1] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)] or [297])
        TB = (PW - 195, 5.0, PW - 5, 61.0)
        def score(box, did, skip_txt):
            bi = (box[0] + 0.35, box[1] + 0.35, box[2] - 0.35, box[3] - 0.35); s = 0.0; ob = box_obb.get(id(box))
            for t in texts:
                if t is skip_txt or (did is not None and t['dim'] == did): continue
                if C.ov(box, t['box']) > 0.3: s += 3
            for j in _near(SB, box):
                a, b, L, d = segs[j]
                if d is not None and d == did: continue
                if C.seg_box(a, b, bi) and (ob is None or C.seg_obb(a, b, ob)): s += 1.5 if L == 'CENTER' else 2
            if box[0] < 26 or box[1] < 6 or box[2] > PW - 6 or box[3] > PH - 6: s += 5
            if C.ov(box, TB) > 0: s += 5
            return s
        box_obb = {}
        for t in texts: box_obb[id(t['box'])] = t.get('obb')
        bad = []
        for t in texts:
            if t['dim'] is None: continue
            sc = score(t['box'], t['dim'], t)
            if sc >= 1.5: bad.append((sc, t))
        if not bad: break
        done = set()
        for sc0, t in sorted(bad, key=lambda q: -q[0]):
            k = t['dim']
            if k in done or k >= len(dent): continue
            e = dent[k]
            if e.dimtype not in (0, 1) or not e.dxf.hasattr('defpoint2'): continue
            u = _u_of(e); n = (-u[1], u[0]); p0 = e.dxf.defpoint; p2 = e.dxf.defpoint2; p3 = e.dxf.defpoint3
            def proj(p): return (p[0] - p0[0]) * u[0] + (p[1] - p0[1]) * u[1]
            lo, hi = sorted((proj(p2), proj(p3)))
            s_ = t['s']; w = C.tw(s_, TH) + 1.2
            rot = math.degrees(math.atan2(u[1], u[0]))
            if rot > 90.5: rot -= 180
            if rot <= -89.5: rot += 180
            ur = (math.cos(math.radians(rot)), math.sin(math.radians(rot))); up = (-ur[1], ur[0])
            cands = []
            if hi - lo > w + 1.5:
                for f in (0.5, 0.3, 0.7, 0.2, 0.8, 0.12, 0.88): cands.append((lo + (hi - lo) * f, 1, 0))
            for kk in range(0, 10):
                cands.append((hi + 2.4 + w / 2 + kk * 3, 1, kk * 3)); cands.append((lo - 2.4 - w / 2 - kk * 3, 1, kk * 3))
            for kk in range(0, 4):                                              # 数字翻到尺寸线另一侧的外端
                cands.append((hi + 2.4 + w / 2 + kk * 3, -1, 2 + kk * 3)); cands.append((lo - 2.4 - w / 2 - kk * 3, -1, 2 + kk * 3))
            for f in (0.5, 0.3, 0.7):
                if hi - lo > w + 1.5: cands.append((lo + (hi - lo) * f, -1, 1))
            best = None
            for tpos, side, pen in cands:
                c = (p0[0] + u[0] * tpos + up[0] * side * (0.7 + TH / 2), p0[1] + u[1] * tpos + up[1] * side * (0.7 + TH / 2))
                box = C.text_box(s_, c[0], c[1], TH, rot, 0.5, 0.5); box_obb[id(box)] = C.text_obb(s_, c[0], c[1], TH, rot, 0.5, 0.5)
                sc = score(box, k, t)
                if tpos < lo or tpos > hi:                                     # 延长出去那段尺寸线也不能穿字
                    a_ = hi if tpos > hi else lo; e_ = tpos + (w / 2 if tpos > hi else -w / 2)
                    A = (p0[0] + u[0] * a_, p0[1] + u[1] * a_); B = (p0[0] + u[0] * e_, p0[1] + u[1] * e_)
                    sc += sum(3 for t2 in texts if t2 is not t and t2['dim'] != k and C.seg_box(A, B, (t2['box'][0] + 0.3, t2['box'][1] + 0.3, t2['box'][2] - 0.3, t2['box'][3] - 0.3)))
                sc += 0.01 * pen
                if best is None or sc < best[0]: best = (sc, c, tpos, box)
            if best is None or best[0] >= sc0 - 0.5: continue
            _, c, tpos, box = best
            try:
                ov = e.override(); ov.set_location(c, leader=False); ov.render()
            except Exception:
                continue
            for ln in [x for x in msp if x.dxftype() == 'LINE' and x.dxf.layer == 'DIM']:   # 旧的延长线(原来数字在外时画的)删掉
                a1, b1 = ln.dxf.start, ln.dxf.end
                def off(q): return abs((q[0] - p0[0]) * n[0] + (q[1] - p0[1]) * n[1])
                if off(a1) < 0.05 and off(b1) < 0.05:
                    pa_, pb_ = sorted((proj(a1), proj(b1)))
                    if (abs(pa_ - hi) < 0.15 and pb_ > hi) or (abs(pb_ - lo) < 0.15 and pa_ < lo): msp.delete_entity(ln)
            if tpos < lo or tpos > hi:
                a_ = hi if tpos > hi else lo; e_ = tpos + (w / 2 if tpos > hi else -w / 2)
                line = msp.add_line((p0[0] + u[0] * a_, p0[1] + u[1] * a_), (p0[0] + u[0] * e_, p0[1] + u[1] * e_), dxfattribs={'layer': 'DIM'})
                if views and e in views: views[line] = views[e]
            t['box'] = box; done.add(k); moved += 1
            if log is not None: log.append((s_, round(sc0, 1), round(best[0], 1)))
    moved += relax_callouts(msp, log)
    moved += relax_free(msp, log)
    moved += relax(msp, frame, 1, log) if passes > 1 and moved else 0   # 引出标注挪开后，尺寸数字再找一次位置
    return moved

def relax_free(msp, log=None):
    """单独的字(剖切/节点字母、(t=4)、视图名、角度数字)：在附近小范围找不压字、不被线穿的位置(视图名优先往上)；带引线横线的标注不动"""
    import math as _m
    out = dict(texts=[], segs=[], dims=[], circles=[], solids=[]); ents = list(msp); C.collect(ents, out)
    texts = out['texts']; segs = [q for q in out['segs'] if q[2] != 'FRAME']; SB = _bbx(segs)
    dent = [e for e in ents if e.dxftype() == 'DIMENSION']
    PW = max([p[0] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)] or [420]); PH = max([p[1] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)] or [297])
    TB = (PW - 195, 5.0, PW - 5, 61.0)
    tents = [e for e in ents if e.dxftype() == 'TEXT']
    tmap = {}
    for e in tents:
        try:
            al, p = e.get_placement()[:2]
            tmap[(e.dxf.text.strip(), round(p[0], 3), round(p[1], 3))] = e
        except Exception: pass
    def score(obb, box, me, did):
        s_ = 0.0; bi = (box[0] + 0.35, box[1] + 0.35, box[2] - 0.35, box[3] - 0.35)
        for t in texts:
            if t is me or (did is not None and t['dim'] == did): continue
            if C.ov(box, t['box']) > 0.3 and C.obb_ov(obb, t['obb']) > 0.3: s_ += 3
        for j in _near(SB, box):
            a, b, L, d = segs[j]
            if did is not None and d == did: continue
            if C.seg_box(a, b, bi) and C.seg_obb(a, b, obb): s_ += 1.5 if L == 'CENTER' else 2
        if box[0] < 26 or box[1] < 6 or box[2] > PW - 6 or box[3] > PH - 6: s_ += 5
        if C.ov(box, TB) > 0: s_ += 5
        return s_
    n = 0
    circ = [(c[0], c[1], c[2]) for c in out['circles']]
    def fixed_text(t):                                                  # 图框分区号(边框外圈)、件号圈里的数字：不挪
        b = t['box']
        import re as _re2
        if (b[0] < 25 or b[2] > PW - 5 or b[1] < 5 or b[3] > PH - 5) and _re2.fullmatch(r'[1-9A-K]', t['s']): return True   # 只锁图框分区号(单个数字/字母)；其它出框的字要挪回框内
        cx_, cy_ = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return len(t['s']) <= 3 and any(abs(cx_ - x_) < 1.2 and abs(cy_ - y_) < 1.2 and 2.5 < r_ < 6 for x_, y_, r_ in circ)
    for t in list(texts):
        if C.ov(t['box'], TB) > 0 or len(t['s']) > 40 or fixed_text(t): continue
        did = t['dim']
        if did is not None:
            if did >= len(dent) or dent[did].dimtype not in (2, 3, 4, 5): continue   # 角度、直径(PCD)、半径尺寸的数字
        else:
            b = t['box']
            if any(L == 'LEAD' and abs(a[1] - c[1]) < 0.05 and b[1] - 1.2 <= a[1] <= b[1] + 0.8 and min(a[0], c[0]) <= b[2] and max(a[0], c[0]) >= b[0] for a, c, L, _ in segs): continue   # 引线标注
        s0 = score(t['obb'], t['box'], t, did)
        if s0 < 1.5: continue
        (cx, cy), w, h, rot = t['obb']; title = ' M ' in t['s'] or t['s'].startswith('M ')
        import re as _re
        bendlab = bool(_re.match(r'^[上下] ?[\d.]+° ?R', t['s']))         # 折弯标注：只能沿自己的折弯线挪，或翻到线的另一侧(不能跑到两条线中间)
        ur = (_m.cos(_m.radians(rot)), _m.sin(_m.radians(rot))); up = (-ur[1], ur[0])
        if bendlab: offs = [(ur[0] * dl + up[0] * fl, ur[1] * dl + up[1] * fl, abs(dl) / 40 + (0.3 if fl else 0)) for fl in (0, -(h + 1.8)) for dl in (0, 6, -6, 12, -12, 20, -20, 30, -30, 45, -45, 60, -60, 80, -80)]
        else: offs = [(r * _m.cos(_m.radians(90 + k * 22.5)), r * _m.sin(_m.radians(90 + k * 22.5)), 0.04 * r) for r in (1.5, 3, 4.5, 6, 8, 10, 13, 17, 22, 28, 35) for k in range(16)]   # 孔阵中间的字：可以挪远一点到空白处
        best = None
        for dx, dy, pen in offs:
            if True:
                r = pen
                ob = ((cx + dx, cy + dy), w, h, rot); pts = C.obb_pts(ob)
                bx = (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts))
                sc = score(ob, bx, t, did) + pen + (0 if not title or dy >= 0 else 0.5)
                if best is None or sc < best[0]: best = (sc, dx, dy, ob, bx)
        if not best or best[0] >= s0 - 0.5: continue
        _, dx, dy, ob, bx = best
        try:
            if did is not None:
                ov = dent[did].override(); ov.set_location((cx + dx, cy + dy), leader=False); ov.render()
            else:
                e = None
                for (s_, x_, y_), ee in tmap.items():
                    if s_ == t['s'] and C.ov(t['box'], C.text_box(s_, x_, y_, ee.dxf.height, ee.dxf.get('rotation', 0) or 0, 0, 0)) > 0 or (s_ == t['s'] and abs(x_ - t['box'][0]) < w + 2 and abs(y_ - t['box'][1]) < w + 2):
                        e = ee; break
                if e is None: continue
                al, p = e.get_placement()[:2]; e.set_placement((p[0] + dx, p[1] + dy), align=al)
        except Exception: continue
        t['obb'] = ob; t['box'] = bx; n += 1
        if log is not None: log.append(('free', t['s'], round(s0, 1), round(best[0], 1)))
    return n

def relax_callouts(msp, log=None):
    """引出标注(字 + 水平折线 + 斜引线)被压/被线穿：字和折线一起挪，斜线的折点跟着挪，箭头仍指原处；斜线不能水平/竖直"""
    import math as _m
    out = dict(texts=[], segs=[], dims=[], circles=[], solids=[]); ents = list(msp); C.collect(ents, out)
    texts = out['texts']; segs = [q for q in out['segs'] if q[2] != 'FRAME']
    PW = max([p[0] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)] or [420]); PH = max([p[1] for a, b, L, _ in out['segs'] if L == 'FRAME' for p in (a, b)] or [297])
    TB = (PW - 195, 5.0, PW - 5, 61.0)
    lead_lines = [e for e in ents if e.dxftype() == 'LINE' and e.dxf.layer == 'LEAD']
    tents = [e for e in ents if e.dxftype() == 'TEXT']
    n = 0
    for t in list(texts):
        if t['dim'] is not None or C.ov(t['box'], TB) > 0: continue
        b = t['box']
        sh_ = next((e for e in lead_lines if abs(e.dxf.start[1] - e.dxf.end[1]) < 0.05 and b[1] - 1.2 <= e.dxf.start[1] <= b[1] + 0.8 and min(e.dxf.start[0], e.dxf.end[0]) <= b[0] + 1 and max(e.dxf.start[0], e.dxf.end[0]) >= b[2] - 1), None)
        if sh_ is None: continue
        y0 = sh_.dxf.start[1]; xa, xb = sorted((sh_.dxf.start[0], sh_.dxf.end[0]))
        sl = next((e for e in lead_lines if e is not sh_ and any(abs(p[1] - y0) < 0.05 and (abs(p[0] - xa) < 0.05 or abs(p[0] - xb) < 0.05) for p in (e.dxf.start, e.dxf.end)) and abs(e.dxf.start[1] - e.dxf.end[1]) > 0.3), None)
        if sl is None: continue
        knee_is_end = abs(sl.dxf.end[1] - y0) < 0.05
        knee = (sl.dxf.end if knee_is_end else sl.dxf.start); tip = (sl.dxf.start if knee_is_end else sl.dxf.end)
        knee = (knee[0], knee[1]); tip = (tip[0], tip[1])
        mine = {id(sh_), id(sl)}
        def score(dx, dy):
            bx = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy); bi = (bx[0] + 0.35, bx[1] + 0.35, bx[2] - 0.35, bx[3] - 0.35)
            k2 = (knee[0] + dx, knee[1] + dy); s_ = 0.0
            ang = abs(_m.degrees(_m.atan2(k2[1] - tip[1], k2[0] - tip[0]))) % 180
            if ang < 15 or ang > 165 or 75 < ang < 105: return 99
            for t2 in texts:
                if t2 is t: continue
                if C.ov(bx, t2['box']) > 0.3: s_ += 3
                if C.seg_box(tip, k2, (t2['box'][0] + 0.3, t2['box'][1] + 0.3, t2['box'][2] - 0.3, t2['box'][3] - 0.3)): s_ += 2
            for a, c, L, d in segs:
                if L == 'LEAD' and (abs(a[1] - y0) < 0.05 or (abs(a[0] - tip[0]) < 0.05 and abs(a[1] - tip[1]) < 0.05) or (abs(c[0] - tip[0]) < 0.05 and abs(c[1] - tip[1]) < 0.05)): continue
                if C.seg_box(a, c, bi): s_ += 1.5 if L == 'CENTER' else 2
            if bx[0] < 26 or bx[1] < 6 or bx[2] > PW - 6 or bx[3] > PH - 6 or C.ov(bx, TB) > 0: s_ += 5
            return s_ + 0.03 * _m.hypot(dx, dy)
        s0 = score(0, 0)
        if s0 < 1.5: continue
        best = min(((score(dx, dy), dx, dy) for r in (3, 6, 9, 13, 18, 24) for k in range(16) for dx, dy in [(r * _m.cos(_m.radians(k * 22.5)), r * _m.sin(_m.radians(k * 22.5)))]), key=lambda q: q[0])
        if best[0] >= s0 - 0.5: continue
        _, dx, dy = best
        te = next((e for e in tents if e.dxf.text.strip() == t['s'] and abs(e.get_placement()[1][1] - (y0 + 0.6)) < 1.5), None)
        if te is None: continue
        al, p = te.get_placement()[:2]; te.set_placement((p[0] + dx, p[1] + dy), align=al)
        sh_.dxf.start = (sh_.dxf.start[0] + dx, sh_.dxf.start[1] + dy); sh_.dxf.end = (sh_.dxf.end[0] + dx, sh_.dxf.end[1] + dy)
        if knee_is_end: sl.dxf.end = (knee[0] + dx, knee[1] + dy)
        else: sl.dxf.start = (knee[0] + dx, knee[1] + dy)
        t['box'] = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy); n += 1
        if log is not None: log.append(('callout', t['s'], round(s0, 1), round(best[0], 1)))
    return n
