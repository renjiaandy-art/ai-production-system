"""BOM 零件 + 人工拆图 → 零件定义 PartDef（下料视图 1:1、孔/螺纹/位置线/折弯线、变体、型材各面）。
这是"零件真值"：三维、生产图纸、激光/切管 DXF 全部从它生成。"""
import re, math, json, os, glob, collections
from shapely.geometry import Polygon, Point, LineString, box
from shapely import affinity
import gytread as G, threads as T

LDIMS = {}; CO = {}
import site_rules
_D = site_rules.data('routes_design.json', {})            # 设计师逐图核对值，本机私有
PIPE_OVERRIDE = {k: tuple(v) for k, v in _D.get('PIPE_OVERRIDE', {}).items()}
CBORE_DEPTH = _D.get('CBORE_DEPTH', {})
BEND_SPEC = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bends_spec.json'))) if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bends_spec.json')) else {}
STD_SCALES = [1, 2, 2.5, 3, 4, 5, 10, 0.5, 0.4, 0.2, 0.1]

def section_of(node):
    """BOM 规格 → 截面 {type,a,b,t}；a=第一面宽(高)、b=第二面宽"""
    sec = node.get('sec'); sz = (node.get('sz') or '').upper().replace('*', 'X').replace('×', 'X')
    nums = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', sz)]
    if sec == 'tube':
        if len(nums) == 2: return {'type': 'tube', 'a': nums[0], 'b': nums[0], 't': nums[1]}
        if len(nums) >= 3: return {'type': 'tube', 'a': nums[0], 'b': nums[1], 't': nums[2]}
    if sec == 'angle':
        if len(nums) == 2: return {'type': 'angle', 'a': nums[0], 'b': nums[0], 't': nums[1]}
        if len(nums) >= 3: return {'type': 'angle', 'a': nums[0], 'b': nums[1], 't': nums[2]}
    if sec == 'channel':
        CH = {5: (50, 37, 4.5, 7), 6.3: (63, 40, 4.8, 7.5), 8: (80, 43, 5, 8), 10: (100, 48, 5.3, 8.5), 12.6: (126, 53, 5.5, 9), 14: (140, 58, 6, 9.5), 16: (160, 63, 6.5, 10)}
        k = nums[0] if nums else 8
        h, b, d, t = CH.get(k, CH.get(round(k / 10, 1), (80, 43, 5, 8)))
        return {'type': 'channel', 'a': h, 'b': b, 't': d, 'tf': t}
    if sec == 'pipe' and len(nums) >= 2: return {'type': 'pipe', 'a': nums[0], 'b': nums[0], 't': nums[1]}
    if sec == 'bar' and nums: return {'type': 'bar', 'a': nums[0], 'b': nums[0], 't': None}
    if sec == 'flat' and len(nums) >= 2: return {'type': 'flat', 'a': nums[0], 'b': nums[1], 't': nums[1]}
    return None

def _norm(geom, x0, y0, s=1.0, rot=False, W=None):
    """平移到原点、除比例；rot=True 时逆时针转 90°（长边变水平）"""
    g = affinity.translate(geom, -x0, -y0)
    if s != 1: g = affinity.scale(g, 1 / s, 1 / s, origin=(0, 0))
    if rot: g = affinity.translate(affinity.rotate(g, -90, origin=(0, 0)), 0, W)
    return g

def norm_view(v, s=1.0, rot=False):
    """视图 → 以左下角为原点、1:1、长边水平的纯数据"""
    x0, y0 = v['bb'][0], v['bb'][1]; W = v['w'] / s
    f = lambda g: _norm(g, x0, y0, s, rot, W)
    o = f(v['outer'])
    holes = []
    for h in v['holes']:
        if h['kind'] == 'circle':
            c = f(Point(h['c'])); d = 2 * h['r'] / s
            hh = {'kind': 'circle', 'c': [round(c.x, 3), round(c.y, 3)], 'd': round(d, 3)}
            if h.get('thread'): hh.update(thread=h['thread'], drill=h['drill'])
            if h.get('cbore'): hh['cbore'] = h['cbore']
            holes.append(hh)
        else:
            p = f(h['poly']); holes.append({'kind': 'poly', 'pts': [[round(x, 3), round(y, 3)] for x, y in list(p.exterior.coords)[:-1]], 'slot': slot_info(p)})
    marks = [[[round(x, 3), round(y, 3)] for x, y in f(m).coords] for m in v['marks']]
    hidden = [[[round(x, 3), round(y, 3)] for x, y in f(m).coords] for m in v['hidden']]
    arcs = []
    for (cx, cy, r, a0, a1) in v['arcs']:
        c = f(Point(cx, cy)); arcs.append([round(c.x, 3), round(c.y, 3), round(r / s, 3)])
    b = o.bounds
    return {'outer': [[round(x, 3), round(y, 3)] for x, y in list(o.exterior.coords)[:-1]], 'w': round(b[2] - b[0], 3), 'h': round(b[3] - b[1], 3),
            'holes': holes, 'marks': marks, 'hidden': hidden, 'arcs': arcs, 'scale': s, 'rot': rot, 'layers': v['layers'], 'rect': abs(o.area - (b[2] - b[0]) * (b[3] - b[1])) < 0.5,
            'area': round(o.area - sum(math.pi * h['d'] ** 2 / 4 if h['kind'] == 'circle' else Polygon(h['pts']).area for h in holes), 2)}

def scale_view(v, s):
    """原始坐标里的视图按比例缩回 1:1（以包围盒左下角为基点）"""
    if s == 1: return v
    x0, y0 = v['bb'][0], v['bb'][1]; f = lambda g: affinity.scale(g, 1 / s, 1 / s, origin=(x0, y0))
    nv = dict(v); nv['outer'] = f(v['outer']); b = nv['outer'].bounds; nv['bb'] = b; nv['w'] = b[2] - b[0]; nv['h'] = b[3] - b[1]
    nh = []
    for h in v['holes']:
        h = dict(h)
        if h['kind'] == 'circle': p = f(Point(h['c'])); h['c'] = (p.x, p.y); h['r'] = h['r'] / s
        else: h['poly'] = f(h['poly'])
        nh.append(h)
    nv['holes'] = nh; nv['marks'] = [f(m) for m in v['marks']]; nv['hidden'] = [f(m) for m in v['hidden']]
    nv['arcs'] = [((a[0] - x0) / s + x0, (a[1] - y0) / s + y0, a[2] / s, a[3], a[4]) for a in v['arcs']]
    nv['_scaled'] = s
    return nv

def slot_info(p):
    """腰孔/长圆孔识别：最小外接矩形 + 两端半圆 → (长, 宽)"""
    mr = p.minimum_rotated_rectangle; c = list(mr.exterior.coords)
    a = math.dist(c[0], c[1]); b = math.dist(c[1], c[2]); L, W = max(a, b), min(a, b)
    if W <= 0: return None
    full = L * W; stad = (L - W) * W + math.pi * W * W / 4
    if abs(p.area - stad) / stad < 0.04 and L / W > 1.15: return {'type': 'slot', 'L': round(L, 2), 'W': round(W, 2)}
    if abs(p.area - full) / full < 0.02: return {'type': 'rect', 'L': round(L, 2), 'W': round(W, 2)}
    return None

def _match(v, A, B, tol=0.015):
    """视图尺寸(w,h) 与期望(A,B) 比 → (比例, 是否旋转) 或 None；B 可为 None(只比长边)"""
    w, h = v['w'], v['h']
    res = []
    for (x, y, rot) in ((w, h, False), (h, w, True)):
        if B:
            s1, s2 = x / A, y / B
            if abs(s1 - s2) / max(s1, 1e-9) < 0.03: res.append(((s1 + s2) / 2, rot))
        else: res.append((x / A, rot))
    out = []
    for s, rot in res:
        ss = min(STD_SCALES, key=lambda k: abs(s - k) / k)
        if abs(s - ss) / ss < tol * (1 if ss == 1 else 2): out.append((ss, rot, abs(s - ss) / ss))
    return min(out, key=lambda x: x[2]) if out else None

def layer_pref(v):
    L = v['layers']; s = 0
    if '粗实线层' in L: s += 3
    if '粗实线' in L or '0' in L: s += 1
    if any(x.startswith('1-KONTUR') or x.startswith('AM_') for x in L): s -= 1
    return s

def kind_of(node, nm, labs):
    sec = node.get('sec'); pr = node.get('pr') or ''; rt = node.get('rt') or []
    lab = ' '.join(l['spec'] + ' ' + l['text'] for l in labs)
    if nm and nm.get('prof'):
        p = nm['prof']
        if '角钢' in p: return 'angle'
        if '槽钢' in p: return 'channel'
        if '方管' in p or '矩管' in p: return 'tube'
    if re.search(r'方管|矩形管|矩管', lab): return 'tube'
    if '角钢' in lab: return 'angle'
    if '槽钢' in lab: return 'channel'
    if sec in ('tube', 'angle', 'channel', 'pipe', 'bar') and not (nm and nm.get('thk')): return sec
    bent = '折弯' in pr or 'BEND' in rt
    return 'bent' if bent else 'plate'

def build(node, gyt):
    """→ PartDef dict"""
    nm = gyt['name']; labs = gyt['labels']; kind = kind_of(node, nm, labs)
    pd = {'pn': node.get('pn'), 'p': node['p'], 'no': node.get('dwr') or node.get('no'), 'item': node.get('item'), 'name': node['n'], 'kind': kind,
          'qty': node.get('tq'), 'mat': node.get('material') or '', 'src': os.path.basename(gyt['file']), 'src_path': gyt['file'], 'notes': [], 'warn': [], 'variants': []}
    t = (nm or {}).get('thk') or next((l['t'] for l in labs if l['t']), None) or node.get('thickness')
    if (nm or {}).get('mat') == '201': pd['mat'] = '06Cr19Ni10' if False else '201不锈钢'
    elif (nm or {}).get('mat') == '304': pd['mat'] = '304不锈钢'
    pd['t'] = t
    if node.get('thickness') and t and abs(node['thickness'] - t) > 0.01: pd['warn'].append('板厚：拆图 %g，BOM %g，按拆图' % (t, node['thickness']))
    views = gyt['views']; LDIMS['cur'] = gyt.get('ldims', []); CO['cur'] = gyt['callouts']
    assign_hole_dims(views, gyt.get('hdims', []), pd)
    if not views: pd['warn'].append('拆图里没有读到封闭轮廓'); return pd
    if kind in ('plate', 'bent'): _plate(pd, node, views, labs)
    elif kind in ('tube', 'angle', 'channel'): _profile(pd, node, views, labs, section_of(node) or _sec_from_label(labs, kind))
    elif kind in ('bar', 'pipe'): _turned(pd, node, gyt)
    else: pd['warn'].append('类型 %s 暂按原图建（不走拆图）' % kind)
    # 螺纹：拆图的圆若是底孔直径，且原图/拆图有 M 标注 → 标螺纹
    co = gyt['callouts']
    for var in pd['variants']:
        for v in var['views']:
            for h in v['holes']:
                if h['kind'] != 'circle' or h.get('thread'): continue
                g = T.thread_guess(h['d'], tol=0.035)
                if g and g[0] in co['threads']: h['thread'], h['drill'] = g
    # 变体去重：视图一模一样(尺寸、孔数)的合并（拆图里同一零件画了两遍）
    if len(pd['variants']) > 1:
        sig = lambda var: tuple((round(v['w']), round(v['h']), len(v['holes'])) for v in var['views']) if var['views'] else ('copy', var.get('src_path'))
        seen = {}; keep = []
        for var in pd['variants']:
            k = sig(var)
            if k in seen and not var.get('label', '').startswith('第'):
                continue
            seen[k] = var; keep.append(var)
        pd['variants'] = keep
    pd['callouts'] = co
    if '%s-%s' % (pd['no'], pd['item']) in PIPE_OVERRIDE:
        D, tw, Lp = PIPE_OVERRIDE['%s-%s' % (pd['no'], pd['item'])]
        pd['kind'] = 'pipe'; pd['revolve'] = [(0.0, Lp, D / 2, D / 2 - tw)]; pd['section'] = {'type': 'pipe', 'a': D, 'b': D, 't': tw}
        pd['notes'].append('设计师核对：原材料改为 Ø%g×%g 管料，切管 L=%g' % (D, tw, Lp))
        for var in pd['variants']: var['copy'] = True; var['L'] = Lp; var['views'] = []
    # 设计师核对给出的沉孔深度（原图没标的）
    dep = CBORE_DEPTH.get('%s-%s' % (pd['no'], pd['item'])) or CBORE_DEPTH.get(pd['no'])
    for var in pd['variants']:
        for v in var['views']:
            for h in v['holes']:
                if h.get('cbore') and dep: h['cdepth'] = dep
    return pd

def _sec_from_label(labs, kind):
    for l in labs:
        m = re.search(r'(\d+(?:\.\d+)?)[*Xx×](\d+(?:\.\d+)?)(?:[*Xx×](\d+(?:\.\d+)?))?', l['spec'] + ' ' + l['text'])
        if m:
            a, b, c = m.group(1), m.group(2), m.group(3)
            if c: return {'type': kind, 'a': float(a), 'b': float(b), 't': float(c)}
            return {'type': kind, 'a': float(a), 'b': float(a), 't': float(b)}
    return None

def _variants(views, labs):
    by = collections.defaultdict(list)
    for v in views: by[v.get('label', 0)].append(v)
    out = []
    for k in sorted(by):
        lab = labs[k] if k < len(labs) else {}
        out.append((lab, by[k]))
    return out

def _plate(pd, node, views, labs):
    A, B = node.get('dim_l'), node.get('dim_w')
    if A and not B and node.get('sec') == 'flat':
        nums = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', node.get('sz') or '')]
        if nums: B = nums[0]
    if A and B and B > A: A, B = B, A
    for lab, vs in _variants(views, labs):
        cands = []
        for v in vs:
            m = _match(v, A, B) if A else None
            if not m and A:
                # 长条件画成示意长度：有一个标注文字=A、量出来=视图长边
                lw = max(v['w'], v['h'])
                if any(_num(d['text']) is not None and abs(_num(d['text']) - A) < 0.6 and abs(d['meas'] - lw) < 1.0 for d in LDIMS.get('cur', [])):
                    m = (1, v['h'] > v['w'], 0.5)
            if m: cands.append((m, v))
        sel = None
        if cands:
            # 1:1 优先，其次是工人画的(粗实线层)、孔多的、面积大的(展开图)
            cands.sort(key=lambda mv: (mv[0][0] != 1, -layer_pref(mv[1]), -len(mv[1]['holes']), -mv[1]['outer'].area))
            (s, rot, err), sel = cands[0]
            if s != 1: pd['notes'].append('拆图下料视图按 %g:1 画，已换算成 1:1' % s)
        else:
            # 组合件：BOM 给的是总长（如护板框 4 根扁钢 2×1085.5+2×835=3841），拆图分成几根画
            if A and B:
                strips = [v for v in vs if abs(min(v['w'], v['h']) - B) < 1.0]
                if len(strips) >= 2 and abs(sum(max(v['w'], v['h']) for v in strips) - A) <= max(3, 0.01 * A):
                    for k, v in enumerate(strips):
                        nv = norm_view(v, 1, v['h'] > v['w']); nv['role'] = 'flat'; nv['hidden'] = []
                        pd['variants'].append({'label': '第%d根 L=%g' % (k + 1, round(nv['w'], 1)), 'qty': 1, 'views': [nv]})
                    pd['notes'].append('BOM 总长 %g = 拆图 %d 根之和，按 %d 根分别下料' % (A, len(strips), len(strips))); continue
            vs2 = sorted(vs, key=lambda v: (-layer_pref(v), -v['outer'].area)); sel = vs2[0]; s = 1; rot = sel['h'] > sel['w']
            if A:
                lw_, sw_ = max(sel['w'], sel['h']), min(sel['w'], sel['h'])
                bad = B and (abs(lw_ - A) / A > 0.2 or abs(sw_ - B) / B > 0.2) and not (abs(lw_ - A) < 3 and abs(sw_ - B) < 3)
                if bad and pd['kind'] == 'plate':
                    pd['warn'].append('自动识别的外形 %.1f×%.1f 和 BOM 下料 %s×%s 差太多：生产图按人工拆图原样出，三维沿用原模型【待确认】' % (lw_, sw_, A, B))
                    pd['variants'].append({'label': lab.get('text', ''), 'qty': lab.get('qty'), 'views': [], 'copy': True}); continue
                pd['warn'].append('拆图外形 %.1f×%.1f 与 BOM 下料 %s×%s 对不上，按拆图' % (lw_, sw_, A, B))
        # 圆心小点(直径<1.5)不是孔
        sel = dict(sel); sel['holes'] = [h for h in sel['holes'] if not (h['kind'] == 'circle' and 2 * h['r'] < 1.5)]
        # 1:1 下料图里没画的孔：从同一零件的放大视图里按比例搬过来
        for (m2, v2) in cands:
            s2, rot2 = m2[0], m2[1]
            if v2 is sel or s2 == s or rot2 != (m[1] if False else rot2): pass
            if v2 is sel or s2 == s: continue
            for h in v2['holes']:
                if h['kind'] != 'circle' or 2 * h['r'] / s2 < 1.5: continue
                rx = (h['c'][0] - v2['bb'][0]) / s2; ry = (h['c'][1] - v2['bb'][1]) / s2
                # 两视图同方向才搬（尺寸比例一致）
                if abs(v2['w'] / s2 - sel['w']) > 1 or abs(v2['h'] / s2 - sel['h']) > 1: continue
                c = (sel['bb'][0] + rx, sel['bb'][1] + ry)
                if any(hh['kind'] == 'circle' and math.hypot(hh['c'][0] - c[0], hh['c'][1] - c[1]) < max(1.0, hh['r']) for hh in sel['holes']): continue
                nh = dict(h); nh['c'] = c; nh['r'] = h['r'] / s2
                if h.get('thread'): nh['thread'], nh['drill'] = h['thread'], h['drill']
                else:
                    g = T.thread_guess(2 * nh['r'] * 1.0, tol=0.04)
                sel['holes'] = sel['holes'] + [nh]; pd['notes'].append('1:1 下料图没画的孔 Ø%g 从 %g:1 视图搬过来' % (round(2 * nh['r'], 2), s2))
        t_ = pd.get('t') or 0
        if s == 1 and A and (node.get('sec') in ('plate', 'flat') or A > 3 * t_):
            sel2, rp = remap_long(sel, A, LDIMS.get('cur', []))
            if rp and (rp['ok'] or not B):
                pd['notes'].append('拆图长度按示意画(图上 %.0f)，按标注还原成 %g（%s）' % (rp['drawn'], rp['true'], rp['method'])); sel = sel2
                if rp['bad']: pd['warn'].append('长度方向有 %d 个标注和还原后的几何对不上：%s' % (len(rp['bad']), rp['bad'][:4]))
        pd['notes'] += snap_holes(sel, CO.get('cur', {}))
        nv = norm_view(sel, s, False)
        if nv['h'] > nv['w'] * 1.0001: nv = norm_view(sel, s, True)
        nv['role'] = 'flat'
        if pd['kind'] == 'plate': nv['hidden'] = []
        if pd['kind'] == 'bent':
            import bend as BD
            t = pd.get('t') or 1
            strips = [v['outer'] for v in vs if v is not sel and v['outer'].length > 0 and abs(v['outer'].area / (v['outer'].length / 2) - t) < 0.35 * t]
            spec = BEND_SPEC.get('%s-%s' % (pd['no'], pd['item'])) or BEND_SPEC.get(pd['no'])
            # 折弯线在展开图规范化后的坐标里求
            fl = Polygon(nv['outer'])
            bs, why = BD.find_bends(fl, [_norm(P, P.bounds[0], P.bounds[1]) for P in strips], t, spec)
            nv['bends'] = [{'p': [round(b['p'][0], 2), round(b['p'][1], 2)], 'q': [round(b['q'][0], 2), round(b['q'][1], 2)], 'angle': b['angle'], 'dir': b['dir'], 'R': b.get('R'),
                            'label': '%s%g°%s' % ('上折' if b['dir'] == 'up' else '下折', b['angle'], (' 内R%g' % (round(b['R'] * 2) / 2)) if b.get('R') else '')} for b in bs]
            if why: pd['notes'].append(why + ('：' + spec['src'] if spec and spec.get('src') else ''))
            else: pd['warn'].append('折弯线没识别出来：需要人工补折弯规格(位置/角度/方向)')
        others = [norm_view(v, 1, v['h'] > v['w']) for v in vs if v is not sel]
        # 侧视里的孔（厚板侧面钻孔）
        t = pd.get('t') or 0
        if t and pd['kind'] == 'plate':
            for v in vs:
                if v is sel: continue
                lw, sw = max(v['w'], v['h']), min(v['w'], v['h'])
                if abs(sw - t) < 0.6 and (abs(lw - nv['w']) < 1 or abs(lw - nv['h']) < 1) and any(h['kind'] == 'circle' for h in v['holes']):
                    sv = norm_view(v, 1, v['h'] > v['w']); sv['role'] = 'side'; sv['marks'] = []; sv['hidden'] = []
                    pd['variants_side'] = pd.get('variants_side', 0) + 1; pd['notes'].append('侧面有孔(见侧视)：%s' % ', '.join('Ø%g' % h['d'] for h in sv['holes'] if h['kind'] == 'circle'))
                    pd.setdefault('_side', []).append(sv); break
        pd['variants'].append({'label': lab.get('text', ''), 'qty': lab.get('qty'), 'views': [nv] + pd.pop('_side', []), 'ref': others})

def _profile(pd, node, views, labs, sec):
    if not sec: pd['warn'].append('截面规格读不出'); return
    pd['section'] = sec; L = node.get('dim_l')
    t0 = sec['t'] or 0
    faces_w = sorted({sec['a'], sec['b'], sec['a'] - t0, sec['b'] - t0})
    for lab, vs in _variants(views, labs):
        faces, ends = [], []
        for v in vs:
            lw, sw = max(v['w'], v['h']), min(v['w'], v['h']); sc = None
            def near_scale(r):
                ss = min(STD_SCALES, key=lambda k: abs(r - k) / k); return ss if abs(r - ss) / ss < 0.02 else None
            # 1) 一边≈长度×比例、另一边≈面宽×比例 → 面视图（含短件）
            lax = None
            for ax_, (x, y) in enumerate(((v['w'], v['h']), (v['h'], v['w']))):
                for fw in faces_w:
                    if fw <= 0 or not L: continue
                    k1, k2 = near_scale(x / L), near_scale(y / fw)
                    if k1 and k1 == k2: sc = k1; lax = ax_; break
                if sc: break
            if sc is None:
                # 2) 两边≈截面 → 端面
                for (p, q) in ((sec['a'], sec['b']), (sec['b'], sec['a'])):
                    k1, k2 = near_scale(lw / max(p, q)), near_scale(sw / min(p, q))
                    if k1 and k1 == k2: ends.append(scale_view(v, k1)); sc = 'end'; break
            if sc is None:
                # 3) 一边≈面宽、长边远大于它 → 长度按示意画的面视图
                for want1 in (True, False):
                    for fw in faces_w:
                        k2 = near_scale(sw / fw) if fw > 0 else None
                        if k2 and (k2 == 1) == want1 and lw / k2 >= 3 * fw: sc = k2; lax = 0 if v['w'] >= v['h'] else 1; break
                    if sc: break
            if sc in (None, 'end'): continue
            v2 = dict(scale_view(v, sc) if sc != 1 else v); v2['_lax'] = lax
            if sc != 1: pd['notes'].append('拆图视图按 %g:1 画，已换算成 1:1' % sc)
            faces.append(v2)
        if not faces:
            big = max(vs, key=lambda v: max(v['w'], v['h']))
            pd['warn'].append('没找到长度=%s 的型材面视图，按最长视图 %.0f' % (L, max(big['w'], big['h']))); faces = [big]
        # 同一面画了两遍(原图+工人图)的去重：尺寸和孔数都相同的只留工人画的
        fs = []
        for v in sorted(faces, key=lambda v: -layer_pref(v)):
            if any(abs(v['w'] - u['w']) < 1 and abs(v['h'] - u['h']) < 1 and len(v['holes']) == len(u['holes']) and abs(v['outer'].area - u['outer'].area) < 5 for u in fs) and not v['holes']: continue
            fs.append(v)
        nf = []
        for v in fs:
            v2, rp = remap_long(v, L, LDIMS.get('cur', []))
            if rp:
                pd['notes'].append('拆图长度按示意画(图上 %.0f)，按标注还原成 %g（%s）' % (rp['drawn'], rp['true'], rp['method']))
                if rp['bad']: pd['warn'].append('长度方向有 %d 个标注和还原后的几何对不上：%s' % (len(rp['bad']), rp['bad'][:4]))
            pd['notes'] += snap_holes(v2, CO.get('cur', {}))
            lax2 = v2.get('_lax'); n = norm_view(v2, 1, (lax2 == 1) if lax2 is not None else v2['h'] > v2['w']); n['role'] = 'face'; n['fw'] = n['h']; nf.append(n)
        ne = []
        ends = [e for e in ends if not any(abs(e['w'] - f['w']) < 1 and abs(e['h'] - f['h']) < 1 for f in faces)]
        for v in ends[:1]:
            n = norm_view(v, 1, False); n['role'] = 'end'; ne.append(n)
        pd['variants'].append({'label': lab.get('text', ''), 'qty': lab.get('qty'), 'views': nf + ne, 'L': max(n['w'] for n in nf)})

# ---------------- 长件(型材/长条板)的"示意长度"还原 ----------------
from shapely.ops import transform as _tf
def _num(t):
    t = (t or '').strip()
    return float(t) if re.fullmatch(r'\d+(?:\.\d+)?', t) else None

def remap_long(v, L, ldims, tol=0.6):
    """工人常把长件画短/画长，只改标注数字。按标注把视图沿长度方向还原成真实长度。
    返回 (新视图, 报告)；新视图里坐标已是真实长度。"""
    ax = v.get('_lax'); ax = (0 if v['w'] >= v['h'] else 1) if ax is None else ax
    b = v['bb']; x0, x1 = b[ax], b[ax + 2]; Ld = x1 - x0
    rep = {'drawn': round(Ld, 2), 'true': L, 'ok': [], 'bad': []}
    if not L or abs(Ld - L) < 0.5: return v, None
    cross0, cross1 = b[1 - ax] - 3, b[3 - ax] + 3
    dd = []; sc = v.get('_scaled', 1); ox_, oy_ = v['bb'][0], v['bb'][1]
    for d in ldims:
        (p, q) = d['dp']; val = _num(d['text'])
        if sc != 1: p = ((p[0] - ox_) / sc + ox_, (p[1] - oy_) / sc + oy_); q = ((q[0] - ox_) / sc + ox_, (q[1] - oy_) / sc + oy_)
        if val is None: continue
        if not (x0 - 3 <= p[ax] <= x1 + 3 and x0 - 3 <= q[ax] <= x1 + 3): continue
        if not (cross0 - 60 <= p[1 - ax] <= cross1 + 60): continue
        ang = (d['ang'] or 0) % 180
        if (ax == 0 and min(ang, 180 - ang) > 2) or (ax == 1 and abs(ang - 90) > 2): continue
        dd.append((p[ax], q[ax], val))
    # ---- 按尺寸链求每个关键坐标的真实位置 ----
    feats = sorted({round(c, 2) for c in [x0, x1] + [pt[ax] for pt in v['outer'].exterior.coords] + [h['c'][ax] for h in v['holes'] if h['kind'] == 'circle']
                    + [c for h in v['holes'] if h['kind'] == 'poly' for c in (h['poly'].bounds[ax], h['poly'].bounds[ax + 2], h['poly'].centroid.coords[0][ax])]})
    def snap(x):
        c = min(feats, key=lambda f: abs(f - x)); return c if abs(c - x) < 1.2 else round(x, 2)
    known = {snap(x0): 0.0, snap(x1): float(L)}
    cons = [(snap(min(p, q)), snap(max(p, q)), val) for (p, q, val) in dd]
    conflict = []
    def prop():
        ch = True
        while ch:
            ch = False
            for (p, q, val) in cons:
                if p in known and q not in known: known[q] = known[p] + val; ch = True
                elif q in known and p not in known: known[p] = known[q] - val; ch = True
    prop()
    # 两头都没定的标注：离端头近的那一点按 1:1 保持到端头的距离（工人一般只拉长/缩短中间段），再继续推
    for _ in range(len(cons)):
        free = [c for c in cons if c[0] not in known and c[1] not in known]
        if not free: break
        p, q, val = min(free, key=lambda c: min(c[0] - x0, x1 - c[1]))
        if p - x0 <= x1 - q: known[p] = p - x0
        else: known[q] = L - (x1 - q)
        prop()
    for (p, q, val) in cons:
        if p in known and q in known and abs(known[q] - known[p] - val) > tol: conflict.append((val, round(known[q] - known[p], 1)))
    pts = sorted(known.items())
    mono = all(pts[i][1] <= pts[i + 1][1] + 1e-6 for i in range(len(pts) - 1))
    if mono and not conflict:
        xs_, ys_ = [p[0] for p in pts], [p[1] for p in pts]
        def f(x):
            if x <= xs_[0]: return ys_[0] + (x - xs_[0])
            if x >= xs_[-1]: return ys_[-1] + (x - xs_[-1])
            for i in range(len(xs_) - 1):
                if xs_[i] <= x <= xs_[i + 1]:
                    a0, a1 = xs_[i], xs_[i + 1]; b0, b1 = ys_[i], ys_[i + 1]
                    # 段内：长度没变就平移(局部 1:1)，变了就线性插值
                    if abs((a1 - a0) - (b1 - b0)) < 0.05: return b0 + (x - a0)
                    # 离端头近的特征保持到端头的距离（工人一般只拉长中间段）
                    return b0 + (x - a0) * (b1 - b0) / (a1 - a0) if a1 > a0 else b0
            return x
        nm = '尺寸链'; ok = [d[2] for d in dd]; bad = []
    else:
        # 尺寸链解不出来：退回 均匀/断开 两种假设里吻合标注最多的
        cands = [('均匀', lambda x: x0 + (x - x0) * L / Ld), ('断开@中间', lambda x: x if x <= x0 + Ld / 2 else x + (L - Ld))]
        best = None
        for nm_, g in cands:
            okk = [d for d in dd if abs(abs(g(d[1]) - g(d[0])) - d[2]) < tol]
            if best is None or len(okk) > len(best[2]): best = (nm_, g, okk)
        nm, f, okd = best; ok = [d[2] for d in okd]; bad = [(d[2], round(abs(f(d[1]) - f(d[0])), 1)) for d in dd if d not in okd] + conflict
    rep['method'] = nm; rep['ok'] = ok; rep['bad'] = bad
    def T(x, y, z=None):
        import numpy as np
        if ax == 0: return (np.vectorize(f)(x) if hasattr(x, '__len__') else f(x)), y
        return x, (np.vectorize(f)(y) if hasattr(y, '__len__') else f(y))
    nv = dict(v); nv['outer'] = _tf(T, v['outer']); bb = nv['outer'].bounds; nv['bb'] = bb; nv['w'] = bb[2] - bb[0]; nv['h'] = bb[3] - bb[1]
    nh = []
    for h in v['holes']:
        h = dict(h)
        if h['kind'] == 'circle': h['c'] = T(*h['c'])
        else: h['poly'] = _tf(T, h['poly'])
        nh.append(h)
    nv['holes'] = nh; nv['marks'] = [_tf(T, m) for m in v['marks']]; nv['hidden'] = [_tf(T, m) for m in v['hidden']]
    nv['arcs'] = [(*T(a[0], a[1]), a[2], a[3], a[4]) for a in v['arcs']]
    return nv, rep

def snap_holes(v, co):
    """孔径以标注文字为准：图上圆 33.7、标注写 Ø35 → 35"""
    hs = co.get('holes') or {}; notes = []
    for h in v['holes']:
        if h['kind'] != 'circle' or h.get('thread') or h.get('txt'): continue
        d = 2 * h['r']
        if any(abs(d - D) < 0.06 for D in hs): continue
        near = [D for D in hs if abs(d - D) / D < 0.08]
        if near:
            D = min(near, key=lambda D: abs(D - d)); notes.append('孔 Ø%.2f 按标注改为 Ø%g' % (d, D)); h['r'] = D / 2
    return notes


# ---------------- 车削件/棒料/管件 ----------------
def _turned(pd, node, gyt):
    import revolve as RV
    from shapely.ops import unary_union
    vs = [v for v in gyt['views'] if not v.get('outer_circle')] or gyt['views']
    if not vs: pd['warn'].append('车削件拆图没读到视图'); return
    v = max(vs, key=lambda v: v['outer'].area)
    rot = v['h'] > v['w']
    # 比例：长度对 BOM
    L = node.get('dim_l'); lw = max(v['w'], v['h']); s = 1
    if L:
        r = lw / L; ss = min(STD_SCALES, key=lambda k: abs(r - k) / k)
        if abs(r - ss) / ss < 0.02: s = ss
    P = v['outer']
    if rot: P = affinity.rotate(P, -90, origin=(P.bounds[0], P.bounds[1]))
    hs = [Polygon(q) for q in gyt.get('hatches', []) if len(q) >= 3]
    hs = [h.buffer(0) for h in hs if h.is_valid or h.buffer(0).is_valid]
    if rot: hs = [affinity.rotate(h, -90, origin=(v['outer'].bounds[0], v['outer'].bounds[1])) for h in hs]
    hs = [h for h in hs if P.buffer(1).contains(h.representative_point())]
    mat = unary_union(hs).buffer(0.05).intersection(P) if hs else P
    if s != 1: P = affinity.scale(P, 1 / s, 1 / s, origin=(P.bounds[0], P.bounds[1])); mat = affinity.scale(mat, 1 / s, 1 / s, origin=(v['outer'].bounds[0] if not rot else P.bounds[0], P.bounds[1]))
    b = P.bounds
    cs = gyt.get('centers', [])
    ya = None
    for c in cs:
        (x0, y0), (x1, y1) = c[0], c[-1]
        if not rot and abs(y1 - y0) < 0.05 and b[1] < y0 < b[3]: ya = y0; break
    if ya is None: ya = (b[1] + b[3]) / 2
    rs = RV.rings(mat, ya, b[0], b[2])
    copy_var = {'label': '', 'qty': None, 'views': [], 'copy': True}
    if not rs: pd['warn'].append('回转外形没求出来，三维沿用原模型'); pd['variants'].append(copy_var); return
    # 合理性：段数、长度、直径都要和 BOM 对得上，否则不替换三维
    Lr = rs[-1][1] - rs[0][0]; Dr = 2 * max(r[2] for r in rs)
    nums = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', node.get('sz') or '')]; Db = nums[0] if nums else None
    okL = (not L) or abs(Lr - L) / L < 0.05
    okD = (not Db) or abs(Dr - Db) / Db < 0.12 or Dr < Db
    if len(rs) > 40 or not okL or not okD:
        if pd['kind'] == 'bar' and L and Db and not re.search(r'围弯|折弯', node.get('pr') or ''):
            ch = 0
            for t_ in gyt['texts'] + [d[0] for d in gyt['dims']]:
                m = re.search(r'(\d+(?:\.\d+)?)\s*[xX×]\s*45', t_ or '')
                if m: ch = float(m.group(1)); break
            rs = [(0, ch, Db / 2 - ch, 0)] if ch else []
            rs = ([(0.0, ch, Db / 2 - ch / 2, 0.0)] if ch else []) + [(ch, L - ch, Db / 2, 0.0)] + ([(L - ch, L, Db / 2 - ch / 2, 0.0)] if ch else [])
            pd['revolve'] = rs; pd['notes'].append('圆钢按 Ø%g×%g%s 建（拆图侧视不规则，取 BOM 规格）' % (Db, L, '、两端倒角 %g×45°' % ch if ch else ''))
            copy_var.update(L=L, D=Db); pd['variants'].append(copy_var); return
        pd['warn'].append('回转建模结果不可信(段数 %d、长 %.1f/BOM %s、径 %.1f/BOM %s)，三维沿用原模型，生产图按拆图原样' % (len(rs), Lr, L, Dr, Db))
        pd['variants'].append(copy_var); return
    pd['revolve'] = rs; pd['notes'].append('车削件：按拆图侧视%s回转建模，%d 段%s' % ('(剖视)' if hs else '', len(rs), '；视图 %g:1 已换算' % s if s != 1 else ''))
    copy_var.update(L=round(Lr, 2), D=round(Dr, 2)); pd['variants'].append(copy_var)


# ---------------- 孔径以"标注到这个孔上"的文字为准 ----------------
def _parse_hole_text(tx):
    s = (tx or '').replace('%%C', 'Ø').replace('φ', 'Ø').replace('Φ', 'Ø').replace('×', 'X').replace('x', 'X').replace('*', 'X')
    n = re.match(r'^\s*(\d+)\s*[-X]\s*(?=[ØM])', s); cnt = int(n.group(1)) if n else 1
    m = re.search(r'M(\d{1,2})(?![\d.])', s)
    if m and int(m.group(1)) in T.COARSE: return {'thread': int(m.group(1)), 'n': cnt}
    d = re.search(r'Ø\s*(\d+(?:\.\d+)?)', s)
    if d: return {'d': float(d.group(1)), 'n': cnt, 'thru': '通' in s}
    return None

def assign_hole_dims(views, hdims, pd):
    notes = []
    for v in views:
        cs = [h for h in v['holes'] if h['kind'] == 'circle']
        if not cs: continue
        for dm in hdims:
            info = _parse_hole_text(dm['text'])
            if not info: continue
            hit = None
            for h in cs:
                r = h['r']; cx, cy = h['c']
                if any(abs(math.hypot(px - cx, py - cy) - r) < max(0.8, 0.08 * r) for (px, py) in dm['pts'][:2]): hit = h; break
            if not hit: continue
            group = [hit] + [h for h in cs if h is not hit and abs(h['r'] - hit['r']) < 0.02][:max(0, info['n'] - 1)]
            for h in group:
                if 'thread' in info:
                    D = info['thread']; h['thread'] = D; h['drill'] = T.COARSE[D][2]; h['txt'] = True
                else:
                    if abs(2 * h['r'] - info['d']) > 0.05: notes.append('孔 Ø%s 按标注为 Ø%g' % (round(2 * h['r'], 2), info['d']))
                    h['r'] = info['d'] / 2; h['txt'] = True
        # 同心圆 = 沉孔：小圆切通，大圆沉孔（不切）
        cs = [h for h in v['holes'] if h['kind'] == 'circle']
        drop = set()
        for a in cs:
            for b in cs:
                if a is b or id(b) in drop or id(a) in drop: continue
                if math.hypot(a['c'][0] - b['c'][0], a['c'][1] - b['c'][1]) < 0.05 and b['r'] > a['r'] + 0.3 and not a.get('thread'):
                    a['cbore'] = round(2 * b['r'], 2); drop.add(id(b))
        if drop: v['holes'] = [h for h in v['holes'] if id(h) not in drop]
    if notes: pd['notes'].append('；'.join(sorted(set(notes)))[:300])
    # 工人下料图里只画了通孔：从别的同尺寸视图里按相对位置把沉孔信息搬过来
    for v in views:
        for u in views:
            if u is v or abs(u['w'] - v['w']) > 0.6 or abs(u['h'] - v['h']) > 0.6: continue
            for h in v['holes']:
                if h['kind'] != 'circle' or h.get('cbore'): continue
                rx, ry = h['c'][0] - v['bb'][0], h['c'][1] - v['bb'][1]
                for g in u['holes']:
                    if g['kind'] == 'circle' and g.get('cbore') and abs(g['c'][0] - u['bb'][0] - rx) < 0.6 and abs(g['c'][1] - u['bb'][1] - ry) < 0.6 and abs(g['r'] - h['r']) < 0.6:
                        h['cbore'] = g['cbore']
