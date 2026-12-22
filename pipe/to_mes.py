"""BOM 树 → 车间系统导入数据(每个总成一份 payload)。python3 to_mes.py → work/<项目>_payloads.json"""
import json, re, sys, os
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
from bom import CN
def mat(spec):
    m = re.search(r'(S\d{3}J[R0-2]\w*|EN AW-\d{4}|Q\d{3}[A-E]?|304L?|316L?|QT\d+-\d+|20|45#?|65Mn|Q345[A-E]?)\s*$', spec.replace('，', ',').split(',')[-1].strip())
    return m.group(1) if m else spec
LASER_MAX_CS, LASER_MAX_SS = 35, 12      # 激光切割上限(mm)：碳钢 35(客户人工拆图证实)、不锈钢 12；更厚的碳钢用火焰切割，不锈钢用等离子(按客户设备可改)
def cut_of(proc, t, stainless):
    if '火焰' in proc: return 'FLAME'
    if '等离子' in proc: return 'PLASMA'
    t = t or 0
    if stainless: return 'LASER' if t <= LASER_MAX_SS else 'PLASMA'
    return 'LASER' if t <= LASER_MAX_CS else 'FLAME'
def steps(proc, sec, t, stainless):
    r = []
    if '切管' in proc or (not proc and sec in ('tube', 'angle', 'flat', 'bar', 'pipe', 'channel', 'profile', 'wire')): r.append('SAW')
    if sec == 'plate' or '激光' in proc or '火焰' in proc or '等离子' in proc: r.append(cut_of(proc, t, stainless))
    if '折弯' in proc: r.append('BEND')
    if '机加' in proc: r.append('DRILL')
    if '车' in proc: r.append('TURN')
    if sec == 'cast': r += ['PURCH', 'TURN']
    return r or ['SAW']
def build(code):
    d = json.load(open(RKR + '/work/%s.json' % code)); root = d['root']; out = {}
    ixf = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web/d/index.json')   # 订单台数(项目列表里的“套数”)
    SETS = next((int(p.get('sets') or 1) for p in (json.load(open(ixf)) if os.path.exists(ixf) else []) if p['code'] == code), 1)
    def asm_payload(acode, aname, sets=SETS):
        return out.setdefault(acode, {'project': {'code': code, 'name': d['name']}, 'assembly': {'code': acode, 'name': aname}, 'sets': sets, 'parts': [], 'prune': True})
    def add(P, n, tq, parent, pzh=''):
        pn = '%s-%s-%s' % (code, P['assembly']['code'], n['path']); c = n['cls']; zh = n['zh'] or n['name']
        row = {'part_no': pn, 'name': zh, 'qty': tq if str(n.get('uom','')).upper() == 'KG' else max(1, round(tq)), 'qty_is_total': False, 'parent_no': parent, 'unit_weight': n['uw'] or None,
               'note': (n['name'] + (' · ' + n['spec'] if n['spec'] and n['spec'] not in ('X',) else '') + (' · 工艺:' + n['proc'] if n['proc'] else '') + (' · ' + n['remark'] if n.get('remark') and n['remark'] != '0.0' else ''))[:300]}
        if c == 'skip': return
        if n.get('uom'): row['uom'] = n['uom']
        if c in ('std', 'buy'):
            row.update(kind='standard' if c == 'std' else 'purchased', category='标准件' if c == 'std' else '外购件', route=['PURCH'], spec=n['spec'], drawing_no=None,
                       name=zh + (' ' + spec_of(n) if spec_of(n) else ''))
            P['parts'].append(row); return
        if c == 'sp':
            row.update(kind='part', category='机加工件', drawing_no=n['code'], route=['TURN', 'DRILL', 'QC'], spec=n['spec']); P['parts'].append(row); return
        if c == 'raw':
            sec = n.get('sec'); st = n['mcode'].startswith('S.27.15'); t = n['H'] if sec == 'plate' else None
            row.update(kind='part', category='自制件', drawing_no=parent, material=mat(n['spec']) + ('(不锈钢)' if st else ''), thickness=t,
                       spec='%s %s' % (CN.get(sec, ''), ('t%g' % t) if sec == 'plate' else n.get('size', '')),
                       route=steps(n['proc'], sec, t, st) + ['QC'])
            sfx = ('t%g' % t) if sec == 'plate' else n.get('size', '')
            row['name'] = ('' if n.get('role') or not pzh else pzh + '·') + zh + ((' ' + sfx) if sfx and sfx not in zh else '')   # 有部位名时不再加上级名(工程师 12-07)
            if sec == 'plate' and n['L']: row.update(dim_l=max(n['L'], n['W']), dim_w=min(n['L'], n['W']), dim_h=(t or 0), blank_l=max(n['L'], n['W']), blank_w=min(n['L'], n['W']))
            elif n['L']: row.update(dim_l=n['L'])
            if n.get('strip_cut'):
                import site_rules
                site_rules.hook('strip_row', row, n['path'])
            P['parts'].append(row); return
        # 有图号的节点
        kids = [k for k in n['kids'] if k['cls'] != 'skip']; raws = [k for k in kids if k['cls'] == 'raw']
        if (len(kids) == 1 and raws) or (n.get('one_piece_frame') and len(raws) == 1):          # 单件零件图：图号=零件，材料取唯一的原材料行
            k = raws[0]; sec = k.get('sec'); t = k['H'] if sec == 'plate' else None; st = k['mcode'].startswith('S.27.15')
            row.update(kind='part', category='自制件', drawing_no=n['code'], material=mat(k['spec']) + ('(不锈钢)' if st else ''), thickness=t,
                       spec='%s %s' % (CN.get(sec, ''), ('t%g' % t) if sec == 'plate' else k.get('size', '')),
                       route=steps(k['proc'], sec, t, st) + (['TURN'] if re.search(r'轴|链轮|齿轮|轮|辊|螺杆|螺栓|螺母|套', zh) and sec in ('bar', 'pipe', 'cast', 'plate') and 'TURN' not in steps(k['proc'], sec, t, st) else []) + (['PAINT'] if not st else []) + ['QC'],
                       note=row['note'] + ' · 下料:%s %s×%s%s 共%g件/件' % (k['zh'], k['L'], k['W'], (' t%g' % t) if t else '', k['qty']))
            if n.get('route'): row['route'] = list(n['route'])                 # 导入时已按工厂流程定好的工艺路线(塔臂等)
            if sec == 'plate' and k['L']: row.update(dim_l=max(k['L'], k['W']), dim_w=min(k['L'], k['W']), dim_h=(t or 0), blank_l=max(k['L'], k['W']), blank_w=min(k['L'], k['W']))
            elif k['L']: row.update(dim_l=k['L'])
            P['parts'].append(row)
            if n.get('one_piece_frame'):
                import site_rules
                site_rules.hook('one_piece_row', row)
                for child in kids:
                    if child['cls'] == 'buy':
                        add(P, child, tq * child['qty'], n['code'])
            return
        nd = len([k for k in kids if k['cls'] in ('drawing', 'sp')]); welded = bool(raws) and len(raws) >= nd; allst = raws and all(k['mcode'].startswith('S.27.15') for k in raws)
        row.update(kind='assembly', category='部件', drawing_no=n['code'], route=list(n['route']) if n.get('route') else (['WELD', 'GRIND'] + ([] if allst else ['PAINT']) + ['QC']) if welded else ['ASSY', 'QC'])
        P['parts'].append(row)
        for k in kids: add(P, k, tq * k['qty'], n['code'], zh)
    loose = None
    for k in root['kids']:
        if k['cls'] == 'drawing' and k['kids']:
            P = asm_payload(k['code'], k['zh']); add(P, k, k['qty'], root['code'])
        else:
            if loose is None: loose = asm_payload(root['code'], root['zh'] + '·总装件')
            add(loose, k, k['qty'], root['code'])
    import product_rules
    product_rules.update(root,list(out.values()))
    import site_rules
    site_rules.hook('shop_routes',code,list(out.values()))
    return list(out.values())
def spec_of(n):
    m = re.search(r'(M\d+[Xx×]?\d*|\d+(?:\.\d+)?)(?=\s*[一-鿿])', n['name']); return (m.group(1) if m else '')
if __name__ == '__main__':
    for code in (sys.argv[1:] or ['DEMO1', 'DEMO2']):
        ps = build(code); json.dump(ps, open(RKR + '/work/%s_payloads.json' % code, 'w'), ensure_ascii=False, indent=0)
        print(code, [(p['assembly']['code'], p['assembly']['name'], len(p['parts'])) for p in ps])
