"""读一张客户人工拆图(工艺图) DXF → 结构化：文件名信息 + 标签(图号/规格/件数) + 视图几何(1:1 原坐标) + 螺纹孔识别。
不依赖 BOM；选哪张视图当下料图、比例多少，由 model.py 结合 BOM 判断。"""
import os, re, math, collections
from shapely.geometry import Point, Polygon, LineString
import dxfsem as S, threads as T

def parse_name(stem):
    """'1-49722-11号-12MM铁板-2件' / '2-49723件2-6mm-2件' / '3-49916-1号-1MM铁板-2件' / '4-49728-5MM铁板-40件' / '3-20376-1、2号-2MM铁板-1件'"""
    s = stem.replace('、', '-').replace('，', '-').replace(' ', '')
    m = re.match(r'^(\d-\d{5})(.*)$', s)
    if not m: return None
    no, rest = m.group(1), m.group(2); items = []; sub = None
    a = re.match(r'^-((?:\d+-)*\d+)号(?:-(\d+)(?=-|$))?(.*)$', rest)
    if a:
        items = [int(x) for x in a.group(1).split('-')]; sub = a.group(2); rest = a.group(3)
    else:
        b = re.match(r'^件(\d+)(.*)$', rest)
        if b:
            items = [int(b.group(1))]; rest = b.group(2)
            # '件1-2' 这种列表：后面的数字不跟 mm/件/. 才算件号
            while True:
                c = re.match(r'^-(\d+)(?![\d.]*\s*(?:mm|MM|Mm|件))(?=-|$)(.*)$', rest)
                if not c: break
                items.append(int(c.group(1))); rest = c.group(2)
    q = re.search(r'-?各?(\d+)件', rest); qty = int(q.group(1)) if q else None
    t = re.search(r'(\d+(?:\.\d+)?)\s*(?:MM|mm|Mm)', rest)
    prof = re.search(r'(\d+(?:\.\d+)?(?:[Xx×*]\d+(?:\.\d+)?){1,2})\s*(方管|矩管|角钢|槽钢|扁钢|圆管|无缝管)', rest)
    mat = '201' if '201' in rest else '304' if ('304' in rest or '不锈钢' in rest) else ''
    return {'no': no, 'items': items, 'sub': sub, 'qty': qty, 'thk': float(t.group(1)) if t and not prof else None, 'mat': mat,
            'prof': prof.group(0) if prof else '', 'machined': '机加' in rest, 'perf': '孔板' in rest, 'raw': rest}

LABEL_RE = re.compile(r'(?<![\d.-])(\d-\d{5})(?![\d])')
def labels(ents):
    """拆图里每组视图旁边的文字标签：'1-49722-4号 / 矩形管80*40*4 / 5件' → [{pos, qty, spec, text}]"""
    out = []
    for e in ents:
        if e.t not in ('MTEXT', 'TEXT') or not e.text or not e.pts: continue
        tx = e.text.replace('\n', ' / ')
        if not LABEL_RE.search(tx) and not re.search(r'\d+\s*件', tx): continue
        q = re.search(r'(?<![\d-])(\d+)\s*件', re.sub(r'\d-\d{5}(?:件\d+|-\d+号)?', '', tx))
        sp = re.search(r'(方管|矩形管|矩管|角钢|槽钢|扁钢|圆钢|圆管|无缝管|钢板|铁板|不锈钢)[^/]*', tx)
        th = re.search(r'[tT]\s*=\s*(\d+(?:\.\d+)?)', tx)
        out.append({'pos': e.pts[0], 'qty': int(q.group(1)) if q else None, 'spec': sp.group(0).strip() if sp else '', 't': float(th.group(1)) if th else None, 'text': tx})
    # 同一位置的多行 TEXT 合并
    merged = []
    for l in sorted(out, key=lambda l: (-l['pos'][1], l['pos'][0])):
        for m in merged:
            if abs(m['pos'][0] - l['pos'][0]) < 60 and abs(m['pos'][1] - l['pos'][1]) < 60:
                m['text'] += ' / ' + l['text']; m['qty'] = m['qty'] or l['qty']; m['spec'] = m['spec'] or l['spec']; m['t'] = m['t'] or l['t']; break
        else: merged.append(dict(l))
    return [m for m in merged if m['qty'] or LABEL_RE.search(m['text'])]

def _major_arcs(ents):
    """3/4 圆弧(任何图层)：螺纹大径的画法。→ [(cx, cy, d)]"""
    out = []
    for e in ents:
        if e.arc:
            cx, cy, r, a0, a1 = e.arc; span = (a1 - a0) % 360
            if 200 <= span <= 330: out.append((cx, cy, 2 * r))
    return out

def read(path):
    stem = os.path.basename(path)[:-4]
    ents = S.load(path)
    geo = [e for e in ents if e.role in ('cut', 'mark', 'hidden', 'center', 'thin')]
    # 先在整张图上补漏画的半圆（腰孔/U 口底），不然外形断开、视图会被拆散
    cutl = S._close_gaps(S._snap_lines([e for e in geo if e.role == 'cut']))
    for ln in S._bridge_slots(cutl):
        geo.append(S.Ent(t='LINE', role='cut', layer='_补线', color=7, lt='Continuous', pts=list(ln.coords)))
    groups = S.cluster([e for e in geo if e.role != 'center'], gap=1.0)
    arcs = _major_arcs(ents)
    views = []
    for g in groups:
        vg = S.view_geom(g)
        if vg['outer'] is None: continue
        o = vg['outer']; b = o.bounds
        for h in vg['holes']:
            if h['kind'] != 'circle': continue
            d = 2 * h['r']; maj = [a[2] for a in arcs if math.hypot(a[0] - h['c'][0], a[1] - h['c'][1]) < 0.05 * max(d, 1)]
            th = T.thread_from_circle(d, maj)
            if th: h['thread'], h['drill'] = th
        views.append({'outer': o, 'bb': b, 'w': b[2] - b[0], 'h': b[3] - b[1], 'holes': vg['holes'], 'marks': vg['marks'], 'hidden': vg['hidden'],
                      'arcs': vg['arcs'], 'layers': sorted(set(e.layer for e in g)), 'n': len(g), 'outer_circle': vg.get('outer_circle')})
    labs = labels(ents)
    hatches = [q for e in ents if e.t == 'HATCH' and e.hpolys for q in e.hpolys]
    centers = [e.pts for e in ents if e.role == 'center' and e.t == 'LINE']
    dims = [(T.norm_dim_text(e.text, e.meas), e.meas, e.pts[0] if e.pts else None) for e in ents if e.t == 'DIMENSION']
    ldims = [{'text': T.norm_dim_text(e.text, e.meas), 'raw': e.text or '', 'meas': e.meas, 'dp': e.dp, 'ang': e.dang or 0.0} for e in ents if e.t == 'DIMENSION' and e.dp and e.meas]
    # 孔径/螺纹标注（直径、半径标注，或写着 Ø/M 的引线标注）：带定义点，用来对到具体的孔
    hdims = []
    for e in ents:
        if e.t != 'DIMENSION': continue
        tx = T.norm_dim_text(e.text, e.meas)
        if not re.search(r'Ø|M\d|%%C', tx or '') and e.dtype not in (3, 4): continue
        hdims.append({'text': tx, 'pts': e.dpts or [], 'type': e.dtype, 'meas': e.meas})
    txt = [e.text for e in ents if e.t in ('TEXT', 'MTEXT') and e.text]
    # 视图 → 最近的标签（变体）
    if len(labs) > 1:
        for v in views:
            c = Point((v['bb'][0] + v['bb'][2]) / 2, (v['bb'][1] + v['bb'][3]) / 2); box = v['outer'].envelope
            v['label'] = min(range(len(labs)), key=lambda i: box.distance(Point(labs[i]['pos'])) + 0.05 * c.distance(Point(labs[i]['pos'])))
    else:
        for v in views: v['label'] = 0
    return {'file': path, 'stem': stem, 'name': parse_name(stem), 'labels': labs, 'views': views, 'hatches': hatches, 'centers': centers, 'dims': dims, 'ldims': ldims, 'hdims': hdims, 'texts': txt,
            'callouts': T.parse_callouts(txt + [d[0] for d in dims])}
