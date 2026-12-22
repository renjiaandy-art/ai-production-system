"""问题清单：web/d/<项目>/issues.json —— 图纸/BOM 待确认(整理的) + 建模待完善(自动检查) ；状态存在系统数据库，设计师点「已解决」即时生效"""
import json, hashlib, re, glob, os, sys, collections
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
W = RKR + '/mes/web/d'; SEED = json.load(open(RKR + '/issues/seed.json'))
def hid(*a): return hashlib.md5('|'.join(map(str, a)).encode()).hexdigest()[:10]
def build(code):
    b = json.load(open('%s/%s/book.json' % (W, code))); nodes = []
    def walk(o, par): o['_par'] = par; nodes.append(o); [walk(k, o) for k in o.get('kids', [])]
    walk(b['tree'], None); by_no = collections.defaultdict(list)
    pf_ = RKR + '/work/%s_prod.json' % code; PROD = json.load(open(pf_)) if os.path.exists(pf_) else {}; alias = 0
    for o in nodes:                                                     # 单板零件的生产图按钢板行(…-3.1)存的 → 挂到零件行
        if o.get('k') == 'part' and not o.get('prod') and o.get('pn') and len(o.get('kids') or []) == 1 and o['pn'] + o['kids'][0]['p'][len(o['p']):] in PROD: o['prod'] = PROD[o['pn'] + o['kids'][0]['p'][len(o['p']):]]; alias += 1
    inf = '%s/%s/inst.json' % (W, code)                                   # 有三维实例的件(含下一层原材料行、型材/管束补充件)补标 g，避免误报“没有三维”
    if os.path.exists(inf):
        ips = {x[1] for x in json.load(open(inf)).get('inst', [])}; fixed = 0
        for o in nodes:
            if o.get('k') == 'part' and not o.get('g') and any(q == o['p'] or q.startswith(o['p'] + '.') for q in ips): o['g'] = 1; fixed += 1
        if fixed or alias:
            def strip(o): o.pop('_par', None); [strip(k) for k in o.get('kids', [])]
            import copy; bb = copy.deepcopy({k: v for k, v in b.items() if k != 'tree'}); t = b['tree']
            par = {id(o): o.pop('_par', None) for o in nodes}
            json.dump(b, open('%s/%s/book.json' % (W, code), 'w'), ensure_ascii=False, separators=(',', ':'))
            for o in nodes: o['_par'] = par[id(o)]
    for o in nodes:
        if o.get('no'): by_no[o['no']].append(o['p'])
    out = []
    for no, title, text in SEED.get(code, []):
        out.append({'id': hid(code, 'seed', no, title), 'type': '图纸/BOM待确认', 'title': title, 'text': text, 'no': no, 'paths': by_no.get(no, [])[:4], 'src': '建模时发现'})
    GY = json.load(open(RKR + '/issues/gyt.json')) if os.path.exists(RKR + '/issues/gyt.json') else {}
    TT = {'数量不同': '数量与人工拆图不同', '板厚不同': '板厚与人工拆图不同', '材质不同': '材质与人工拆图不同', '图号不在 BOM': '人工拆图图号在 BOM 里找不到', '文件名看不懂': '人工拆图文件名不规范', '外形与拆图不同(未自动改)': '三维外形与人工拆图不同', '件号对不上': '人工拆图件号在 BOM 里找不到'}
    for kind, a1, a2, txt in GY.get(code, []):
        path = a2 if kind in ('数量不同', '板厚不同', '材质不同') else a1 if kind == '外形与拆图不同(未自动改)' else ''
        no = a1 if kind in ('数量不同', '板厚不同', '材质不同') else a2
        out.append({'id': hid(code, 'gyt', kind, a1, a2), 'type': '建模待完善' if kind == '外形与拆图不同(未自动改)' else '图纸/BOM待确认', 'title': '%s：%s' % (TT.get(kind, kind), a1 if kind != '外形与拆图不同(未自动改)' else a2 + ' ' + a1), 'text': (txt or a1) + ('（已按人工拆图修正系统数据，请确认）' if kind in ('板厚不同', '材质不同') else ''), 'no': no.split('-')[0] + '-' + no.split('-')[1] if no.count('-') >= 1 and no[0].isdigit() else no, 'paths': [path] if path else [], 'src': '人工拆图对照'})
    # 自动：没有三维、只建了毛坯/外形待核
    groups = collections.defaultdict(list)
    for o in nodes:
        if o.get('k') == 'part' and not o.get('g'):
            out.append({'id': hid(code, 'nomodel', o['p']), 'type': '建模待完善', 'title': '没有三维模型：%s %s' % (o.get('no') or o.get('dwr') or '', o['n']), 'text': '这个零件还没有三维实体。', 'no': o.get('no') or o.get('dwr'), 'paths': [o['p']], 'src': '自动检查'})
        ms = o.get('ms') or ''
        if ms in ('按下料尺寸', '按下料尺寸(外形待核)', '车削毛坯') or '截面' in ms: groups[(o.get('dwr') or o.get('no') or '', ms)].append(o)
        if o.get('mkg') and o.get('uw') and o['uw'] > 0.5 and ms == '合格' and abs(o['mkg'] - o['uw']) / o['uw'] > 0.25:
            out.append({'id': hid(code, 'kg', o['p']), 'type': '建模待完善', 'title': '重量差异：%s %s' % (o.get('dwr') or o.get('no') or '', o['n']), 'text': '模型算重 %.2f kg，BOM 单重 %.2f kg（差 %d%%）。可能是孔/折弯/外形没读全，或 BOM 重量有误。' % (o['mkg'], o['uw'], round(abs(o['mkg'] - o['uw']) / o['uw'] * 100)), 'no': o.get('dwr') or o.get('no'), 'paths': [o['p']], 'src': '自动检查'})
        note = o.get('mnote') or ''
        for m in re.findall(r'【待确认】[^【]{4,200}', note):
            out.append({'id': hid(code, 'pend', o['p'], m[:40]), 'type': '图纸/BOM待确认', 'title': '%s %s' % (o.get('no') or o.get('dwr') or '', o['n']), 'text': m.replace('【待确认】', '').strip(), 'no': o.get('no') or o.get('dwr'), 'paths': [o['p']], 'src': '建模时发现'})
    geo = json.load(open('%s/%s/geo.json' % (W, code)))
    ROT = re.compile(r'链轮|齿轮|带轮|滚轮|辊|轴(?!承座)|圆盘|法兰|套管|轴套|销|螺杆|丝杠|圆钢')
    for o in nodes:
        g = geo.get(o.get('pn') or '')
        par = o.get('_par') or {}
        if not g or o.get('k') != 'part' or not (ROT.search(o['n']) or (re.search(r'(链轮|齿轮|带轮)(部分)?[IVX\d ]*$', par.get('n') or '') and o['n'].split('·')[-1].startswith('钢板'))): continue
        # 网格和解析实体没有拉伸轮廓，不能用方截面毛坯规则判断。
        if not g[0].get('profile') or 'depth' not in g[0]: continue
        s = g[0]; xs = [p[0] for p in s['profile']]; ys = [p[1] for p in s['profile']]
        if len(s['profile']) <= 8 and len(g) == 1:
            out.append({'id': hid(code, 'rotsq', o['p']), 'type': '建模待完善', 'title': '回转件建成了方块：%s %s' % (o.get('no') or o.get('dwr') or '', o['n']), 'text': '名称/所属部件是回转件(%s)，三维却是 %.0f×%.0f×%.0f 的方截面棱柱；要按零件图参数表+剖视图回转建模。' % ((ROT.search(o['n']) or ROT.search((o.get('_par') or {}).get('n') or '')).group(0), max(xs) - min(xs), max(ys) - min(ys), s.get('depth') or 0), 'no': o.get('no') or o.get('dwr'), 'paths': [o['p']], 'src': '自动检查'})
    MSN = {'按下料尺寸': '只按 BOM 下料尺寸建了矩形毛坯（原图里没找到对应外形/孔）', '按下料尺寸(外形待核)': '按下料尺寸建，外形待核', '车削毛坯': '只建了车削毛坯（圆钢），没按零件图建台阶/孔'}
    for (no, ms), os_ in groups.items():
        out.append({'id': hid(code, 'ms', no, ms), 'type': '建模待完善', 'title': '%s：%d 个零件%s' % (no or '无图号', len(os_), '外形不准' if '下料' in ms else '形状未细化'), 'text': MSN.get(ms, ms) + '：' + '、'.join('%s %s' % (o['p'], o['n']) for o in os_[:12]) + ('…' if len(os_) > 12 else ''), 'no': no, 'paths': [o['p'] for o in os_][:30], 'src': '自动检查'})
    for o in nodes:
        if o.get('tray'): out.append({'id': hid(code, 'tray', o['p']), 'type': '建模待完善', 'title': '部件没有装配位置：%s %s' % (o.get('no') or '', o['n']), 'text': '三维里子部件只是按顺序陈列，还没按装配图放到真实位置。', 'no': o.get('no'), 'paths': [o['p']], 'src': '自动检查'})
    up = [o for o in nodes if o.get('up')]
    if up: out.append({'id': hid(code, 'up'), 'type': '建模待完善', 'title': '%d 个零件没放进三维装配' % len(up), 'text': '这些零件有实体，但装配图上没找到位置：' + '、'.join('%s %s' % (o['p'], o['n']) for o in up[:20]), 'no': '', 'paths': [o['p'] for o in up][:30], 'src': '自动检查'})
    bf = RKR + '/bom_fix.json'
    for path, fx in (json.load(open(bf)) if os.path.exists(bf) else {}).items():
        out.append({'id': hid(code, 'bomfix', path), 'type': '图纸/BOM待确认', 'title': '客户BOM错误：%s' % path, 'text': fx.get('note', '') + '（已按正确值生产，需通知客户改 BOM）', 'no': '', 'paths': [path], 'src': '工程师确认'})
    review_file = os.path.join(RKR, 'issues', 'review.json')
    if os.path.isfile(review_file):
        present = {item['id'] for item in out}
        with open(review_file) as rf:
            out.extend(item for item in json.load(rf) if item['id'] not in present)
    json.dump(out, open('%s/%s/issues.json' % (W, code), 'w'), ensure_ascii=False, separators=(',', ':'))
    c = collections.Counter(x['type'] for x in out); print(code, len(out), dict(c))
if __name__ == '__main__':
    for c in (sys.argv[1:] or ['DEMO1', 'DEMO2']): build(c)
