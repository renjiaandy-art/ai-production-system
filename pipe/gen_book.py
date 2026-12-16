"""AI生产系统 v2 数据底座：按客户 BOM 树(层次=序号)生成 web/d/<项目>/book.json(树+每件信息) 与 geo.json(零件实体) + inst.json(整机实例，带 BOM 路径)。
用法: python3 gen_book.py [项目...]"""
import json, os, re, sys, glob, math, hashlib, collections
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
import numpy as np
sys.argv_bak = sys.argv; from asm_to_spec import R, euler
RK = RKR + ''; OUT = RK + '/mes/web/d'
TR = {'LEAK': '气密性试验', 'SEAL': '打密封胶', 'PURCH': '外购/到货', 'OUTS': '外协/外购(按图)', 'PUNCH': '数控转塔冲', 'BEVEL': '开坡口', 'EXPAND': '穿管胀管', 'PREP': '去漆打磨', 'WELD2': '补焊(后焊件)', 'GRIND2': '补焊打磨', 'PAINT2': '补漆', 'SAW': '锯床下料', 'TUBE': '切管机', 'LASER': '激光切割', 'FLAME': '火焰切割', 'PLASMA': '等离子切割', 'BEND': '折弯', 'ROLL': '围弯/卷圆',
      'DRILL': '钻孔/锪孔', 'TAP': '攻丝', 'TURN': '车削', 'BORE': '焊后镗孔', 'CLEAN': '清洗/孔口防护', 'MILL': '铣削', 'QT': '调质', 'HARD': '淬火', 'WELD': '焊接', 'GRIND': '打磨', 'BLAST': '喷砂', 'PAINT': '喷漆', 'GALV': '镀锌', 'OXID': '发黑/氧化', 'ASSY': '装配', 'QC': '检验'}
def r3(v): return [round(float(x), 2) for x in v]
def build(code):
    T = json.load(open('%s/work/%s.json' % (RK, code))); root = T['root']
    # Reuse a verified, prebuilt solid assembly only for the identical import.
    import shutil
    snapshot = os.path.join(RK,'knowledge','fabrication',code,'verified')
    stamp = os.path.join(snapshot,'inputs.json')
    if os.path.isfile(stamp):
        with open(stamp) as f: signatures = json.load(f)
        if all(os.path.isfile(os.path.join(RK,k)) and hashlib.sha256(open(os.path.join(RK,k),'rb').read()).hexdigest()==v for k,v in signatures.items()):
            dest=os.path.join(OUT,code)
            os.makedirs(dest,exist_ok=True)
            shutil.copytree(os.path.join(snapshot,'d'),dest,dirs_exist_ok=True)
            print(code,'使用同批已校验实体、展开图和工艺数据')
            return
    rows = {}
    for p in json.load(open('%s/work/%s_payloads.json' % (RK, code))):
        for r in p['parts']:
            m = re.match(r'^%s-(\d-\d+)-(.+)$' % code, r['part_no']) or re.match(r'^%s-(.+)-(\d+(?:\.\d+)*)$' % code, r['part_no'])          # 图号不是 1-xxxxx 格式的项目（F300 等）
            if m: rows[m.group(2)] = dict(r, mes=p['assembly']['code'])
    xf = '%s/work/%s_extra.json' % (RK, code)          # BOM 补充件：原图画了、客户 BOM 漏掉的件（RJ 确认后登记，11-01）
    if os.path.exists(xf):
        ix_ = {}
        def _ix(n): ix_[n['path']] = n; [_ix(k) for k in n.get('kids', [])]
        _ix(root)
        for e in json.load(open(xf)):
            par_ = ix_.get(e['parent'])
            if par_ is None or e['node']['path'] in ix_: continue
            par_.setdefault('kids', []).append(dict(e['node'], extra=1)); ix_[e['node']['path']] = par_['kids'][-1]
            rows[e['node']['path']] = dict(e['row'], mes=e['asm'])
    stat = {r['part_no']: r for r in json.load(open('%s/out/p3d/%s/index.json' % (RK, code)))['rows']} if os.path.exists('%s/out/p3d/%s/index.json' % (RK, code)) else {}
    dwg = {os.path.basename(f)[:-4] for f in glob.glob('%s/out/drawing/%s/*.pdf' % (RK, code))}
    nodes = {}
    pf = '%s/work/%s_prod.json' % (RK, code); PROD = json.load(open(pf)) if os.path.exists(pf) else {}
    # ---- 零件实体：统一换算到第 1 段坐标系 ----
    geo = {}; notes = {}; V3 = {}
    def load_geo(pn):
        if pn in geo: return True
        f = '%s/out/p3d/%s/%s.json' % (RK, code, pn)
        if not os.path.exists(f): return False
        ob = json.load(open(f))['object']; shs = ob['shapes']; R0 = R(shs[0].get('rot'))
        p0 = np.array(shs[0].get('pos') or [0, 0, 0], float); out = []
        if ob.get('frame') == 'abs': R0 = np.eye(3); p0 = np.zeros(3)          # v3 实体已经放在老零件坐标系里，不再按第 1 段归一
        if ob.get('v3'): V3[pn] = ob.get('note') or ''
        if '【待确认】' in (ob.get('note') or ''): notes[pn] = ob['note']
        for k, s in enumerate(shs):
            s2 = {kk: vv for kk, vv in s.items() if kk in ('type', 'profile', 'depth', 'holes', 'mat', 'm', 'step')}
            if k == 0 and ob.get('frame') != 'abs': s2['pos'], s2['rot'] = [0, 0, 0], [0, 0, 0]
            else: s2['pos'] = r3(R0.T @ (np.array(s.get('pos') or [0, 0, 0], float) - p0)); s2['rot'] = euler(R0.T @ R(s.get('rot')))
            if s.get('profile'): s2['profile'] = [r3(q) for q in s['profile']]
            out.append(s2)
        geo[pn] = out; return True
    # ---- BOM 树 ----
    FOLD = bool(root.get('fold_raw'))
    def walk(n, par, mult):
        p = n['path']; r = rows.get(p); tq = mult * (n.get('qty') or 1)
        o = {'p': p, 'n': n.get('zh') or n['name'], 'en': re.sub(r'\s*[一-鿿].*$', '', n['name']).strip(), 'c': n['cls'], 'q': n.get('qty') or 1, 'tq': round(tq, 9)}
        if n.get('code'): o['no'] = n['code']
        for k, kk in (('uom','uom'), ('mcode', 'mc'), ('spec', 'sp'), ('proc', 'pr'), ('remark', 'rm'), ('sec', 'sec'), ('size', 'sz')):
            if n.get(k): o[kk] = n[k]
        for k in ('L', 'W', 'H', 'uw', 'tw'):
            if n.get(k): o[k] = n[k]
        if r:
            o.update({'pn': r['part_no'], 'k': r['kind'], 'cat': r.get('category'), 'rt': r.get('route') or r.get('draft_route') or [], 'mes': r['mes']})
            for k in ('material', 'thickness', 'dim_l', 'dim_w', 'dim_h', 'blank_l', 'blank_w'):
                if r.get(k) is not None: o[k] = r[k]
            if r.get('spec') and r['spec'] != n.get('spec'): o['sp2'] = r['spec']
            if '下料:' in (r.get('note') or ''): o['cut'] = r['note'].split('下料:')[1].strip()
            if load_geo(r['part_no']): o['g'] = 1; s = stat.get(r['part_no'])
            else: s = None
            if s: o['ms'] = s.get('status'); o['mkg'] = s.get('kg')
            if r['part_no'] in V3: o['ms'] = 'v3'; o['mnote'] = V3[r['part_no']]
            if r['part_no'] in notes: o['mnote'] = notes[r['part_no']]
            if r.get('route_why'): o['rw'] = r['route_why']
            if r.get('op_notes'): o['ro'] = r['op_notes']
            if r.get('excluded'): o['x'] = 1
            if r['part_no'] in PROD: o['prod'] = PROD[r['part_no']]
            elif len(n.get('kids') or []) == 1 and r['part_no'] + n['kids'][0]['path'][len(p):] in PROD: o['prod'] = PROD[r['part_no'] + n['kids'][0]['path'][len(p):]]   # 单板零件：生产图按它那块钢板(…-3.1)存的
        if o.get('no') and o['no'] in dwg: o['dw'] = o['no']
        af = '%s/asm/%s_%s.json' % (RK, code, o.get('no'))
        if o.get('no') and os.path.exists(af): o['iss'] = json.load(open(af)).get('issues') or []
        if n.get('extra'): o['add'] = 1          # BOM 补充件
        if n.get('fix'): o['fix'] = n['fix']     # 明细表按图纸修正过的项：[字段, 原值, 新值, 原因]，BOM 和 Excel 里做标记
        if n.get('rev'): o['rv'] = n['rev']
        o['par'] = par['p'] if par else None
        ks = n.get('kids', [])
        if FOLD and n.get('cls') == 'drawing' and len(ks) == 1 and ks[0].get('cls') == 'raw':   # 原材料不单独成行：规格、下料尺寸、修正标记并到零件行(工程师 12-12)
            rw = ks[0]; ks = []
            if rw.get('size'): o['sz'] = rw['size']
            o['sp'] = rw.get('zh') or rw.get('name') or ''                     # 规格栏写具体的料(圆管Ø90×15 / 钢板 t10 / 矩形管…)
            if not o.get('material') and ',' in (rw.get('spec') or ''): o['material'] = rw['spec'].split(',')[-1]
            for k in ('L', 'W', 'H'):
                if rw.get(k): o[k] = rw[k]
            o['stock'] = rw.get('zh') or rw.get('name'); o['cut'] = o.get('cut') or ('下料 %s' % '×'.join('%g' % rw[k] for k in ('L', 'W') if rw.get(k)))
            if rw.get('fix'): o['fix'] = (o.get('fix') or []) + rw['fix']
        nodes[p] = o; o['kids'] = [walk(k, o, tq) for k in ks]
        if not o['kids']: del o['kids']
        return o
    tree = walk(root, None, 1)
    # 没有自己图纸的 → 指向最近有图的上级
    for o in nodes.values():
        if 'dw' not in o:
            q = o['par']
            while q is not None and 'dw' not in nodes[q]: q = nodes[q]['par']
            if q is not None: o['dwr'] = nodes[q]['dw']; o['item'] = o['p'][len(q) + 1:] if q else o['p']
    # 整机没有单独总图 → 显示最重的那张一级部件图（通常是机壳焊接图）
    r0 = nodes.get('')
    if r0 is not None and 'dw' not in r0:
        cand = [o for o in nodes.values() if o.get('dw')]
        if cand: r0['dwr'] = max(cand, key=lambda o: (o['p'].count('.') == 0, o.get('tw') or o.get('uw') or 0))['dw']; r0['dwm'] = 1
    # ---- 整机实例(带 BOM 路径和出现序号) ----
    bycode = collections.defaultdict(list)
    for o in nodes.values():
        if o.get('no'): bycode[o['no']].append(o)
    def desc(o):
        for k in o.get('kids', []): yield k; yield from desc(k)
    def pn_path(pn): m = re.match(r'^%s-\d-\d+-(.+)$' % code, pn) or re.match(r'^%s-.+-(\d+(?:\.\d+)*(?:~M)?)$' % code, pn); return m.group(1) if m else None
    unplaced = set()
    def inst(o, M, Tv, occ):
        f = '%s/asm/%s_%s.json' % (RK, code, o.get('no'))
        out = []
        if o.get('no') and os.path.exists(f):
            d = json.load(open(f)); cnt = collections.Counter(); used = collections.Counter()
            for it in d['placed']:
                m2 = M @ R(it.get('rot')); t2 = M @ np.array(it.get('pos', [0, 0, 0]), float) + Tv
                if it.get('sub'):
                    cands = [k for k in o.get('kids', []) if k.get('no') == it['sub']] or [k for k in desc(o) if k.get('no') == it['sub']] or bycode.get(it['sub'], [])
                    if not cands: continue
                    seq = [k for k in cands for _ in range(max(1, int(round(k['q']))))]; i = cnt[it['sub']]; cnt[it['sub']] += 1
                    ch = seq[min(i, len(seq) - 1)]; j = used[ch['p']]; used[ch['p']] += 1
                    out += inst(ch, m2, t2, occ + ['%s#%d' % (ch['p'], j)])
                else:
                    pn = it['part_no']; pth = pn_path(pn)
                    if not load_geo(pn) and not it.get('shapes'): continue
                    if pth not in nodes or not (pth == o['p'] or pth.startswith(o['p'] + '.') or o['p'] == ''):
                        ref = nodes.get(pth); alt = [k for k in desc(o) if ref and k['n'] == ref['n'] and k.get('pn')]
                        if alt: pth = alt[0]['p']
                    key = pn
                    if it.get('shapes'):
                        key = pn + '@' + hashlib.md5(json.dumps(it['shapes'], sort_keys=True).encode()).hexdigest()[:8]
                        if key not in geo: geo[key] = [dict({k: v for k, v in s.items() if k in ('type', 'profile', 'depth', 'holes', 'mat', 'm', 'step')}, pos=r3(s.get('pos') or [0, 0, 0]), rot=list(s.get('rot') or [0, 0, 0]), profile=[r3(q) for q in s['profile']]) for s in it['shapes']]
                    j = used[pth]; used[pth] += 1
                    out.append({'k': key, 'p': pth, 'o': occ + ['%s#%d' % (pth, j)], 'm': m2, 't': t2})
            placed = {x['p'] for x in out}
            for k in desc(o):
                if k.get('g') and not any(x == k['p'] or x.startswith(k['p'] + '.') for x in placed) and k['p'] not in placed: unplaced.add(k['p'])
            return out
        # 没有装配图数据：子项依次排开(陈列)
        x0 = 0.0
        for k in o.get('kids', []):
            if k.get('kids') and k['c'] in ('drawing', 'sp') and any(d.get('g') for d in desc(k)):
                sub = inst(k, np.eye(3), np.zeros(3), occ + ['%s#0' % k['p']])
            elif k.get('g'): sub = [{'k': k['pn'], 'p': k['p'], 'o': occ + ['%s#0' % k['p']], 'm': np.eye(3), 't': np.zeros(3)}]
            else: continue
            lo, hi = bbox(sub)
            if lo is None: continue
            sh = np.array([x0 - lo[0], -lo[1], -(lo[2] + hi[2]) / 2])
            for s in sub: s['t'] = M @ (s['t'] + sh) + Tv; s['m'] = M @ s['m']
            out += sub; x0 += (hi[0] - lo[0]) + 300
            k['lay'] = 1
        o['tray'] = 1
        return out
    def pts_of(key):
        P = []
        for s in geo[key]:
            pr = np.array(s['profile'], float); d = s.get('depth') or 0; Rr = R(s.get('rot')); t = np.array(s.get('pos') or [0, 0, 0], float)
            for z in (0, d): P.append((Rr @ np.c_[pr, np.full(len(pr), z)].T).T + t)
        return np.vstack(P)
    def bbox(lst):
        lo = hi = None
        for s in lst:
            w = (s['m'] @ pts_of(s['k']).T).T + s['t']; a, b = w.min(0), w.max(0)
            lo = a if lo is None else np.minimum(lo, a); hi = b if hi is None else np.maximum(hi, b)
        return lo, hi
    I = inst(tree, np.eye(3), np.zeros(3), [])
    # 上级装配图里没摆、但自己有装配图的部件（如 1.56 网带导向）：按它自己的装配图另出一份局部装配，点进该部件时显示
    loc = {}
    placed_all = {s['p'] for s in I}
    for o in sorted(nodes.values(), key=lambda o: len(o['p'])):
        if not o.get('kids') or not o.get('no') or not os.path.exists('%s/asm/%s_%s.json' % (RK, code, o['no'])): continue
        if any(o['p'].startswith(q + '.') for q in loc): continue
        ds = [k['p'] for k in desc(o) if k.get('g')]
        if not ds or any(p_ in placed_all for p_ in ds): continue
        L_ = inst(o, np.eye(3), np.zeros(3), ['%s#0' % o['p']])
        if L_: loc[o['p']] = [[s_['k'], s_['p'], '|'.join(s_['o']), r3(s_['t']), euler(s_['m'])] for s_ in L_]
    lo, hi = bbox(I)
    if lo is None: lo = hi = np.zeros(3)                 # 新项目还没有三维实体
    for o in nodes.values():
        if o['p'] in unplaced: o['up'] = 1
    root_mode = 'asm' if os.path.exists('%s/asm/%s_%s.json' % (RK, code, tree.get('no'))) else 'tray'
    insts = [[s['k'], s['p'], '|'.join(s['o']), r3(s['t']), euler(s['m'])] for s in I]
    os.makedirs('%s/%s' % (OUT, code), exist_ok=True)
    json.dump({'v': 1, 'mode': root_mode, 'bbox': [r3(lo), r3(hi)], 'inst': insts, 'loc': loc}, open('%s/%s/inst.json' % (OUT, code), 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump(geo, open('%s/%s/geo.json' % (OUT, code), 'w'), ensure_ascii=False, separators=(',', ':'))
    book = {'code': code, 'name': T['name'], 'root_no': tree.get('no'), 'trades': TR, 'tree': tree}
    if code+'-ALL' in PROD: tree['prod']=PROD[code+'-ALL']
    if any(t.get('draft_route') and not t.get('route') for t in rows.values()): book['draft']=True
    def strip(o): o.pop('par', None); [strip(k) for k in o.get('kids', [])]
    strip(tree)
    json.dump(book, open('%s/%s/book.json' % (OUT, code), 'w'), ensure_ascii=False, separators=(',', ':'))
    print(code, '节点', len(nodes), '实例', len(insts), '实体种类', len(geo), '未装配', len(unplaced), '整机', root_mode, '外形', r3(hi - lo))
if __name__ == '__main__':
    import import_check
    import_check.start()
    print('若单独更新目录，完成资料上传后运行 pipe/import_check.py 项目代号。')
    for c in (sys.argv[1:] or ['CAB210', 'CAB360']): build(c)
