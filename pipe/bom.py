"""AI生产系统：把客户 ERP 导出的树状 BOM(xls) 解析成车间系统零件清单。用法: python3 bom.py  → work/<项目>.json"""
import xlrd, glob, json, re, os, collections
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
SRC = {'CAB210': ('3826-CAB/210 网带输送·主驱动装配', '3826*/*/*.xls'), 'CAB360': ('3899-CAB/360 后室(Out tunnel)', '3899*/*/*.xls')}
X = RKR + '/inbox/x'
def num(v):
    try: return float(v)
    except Exception: return 0.0
def cls(code, name):
    """物料代码 → 类别"""
    if code.startswith('DOTHE.'): return 'drawing'
    if code.startswith('SP.'): return 'sp'          # 有专用图纸的机加工/外协件
    if code.startswith('S.60.26.Z'): return 'skip'
    if code.startswith('S.27.'): return 'raw'
    if code.startswith('S.28.74'): return 'std'
    return 'buy'
def section(code, name):
    """原材料类型：plate/tube/angle/flat/bar/pipe/channel/cast"""
    k = code[:9]; t = code.split('.')[4] if code.count('.') >= 4 else ''
    if k in ('S.27.11.A', 'S.27.15.A'): return 'plate'
    if k in ('S.27.11.C', 'S.27.15.C'): return 'pipe'
    if k == 'S.27.11.F': return 'cast'
    if k == 'S.27.15.D': return 'wire'
    if k == 'S.27.11.B': return {'O': 'tube', 'P': 'tube', 'A': 'flat', 'E': 'angle', 'F': 'angle', 'B': 'bar', 'C': 'bar', 'G': 'channel'}.get(t[:1], 'profile')
    return 'other'
CN = {'plate': '钢板', 'tube': '方矩管', 'angle': '角钢', 'flat': '扁钢', 'bar': '圆/方钢', 'pipe': '无缝管', 'channel': '槽钢', 'cast': '铸件', 'wire': '钢丝'}
def zh(name):
    """取中文名(客户名称是 英文+中文)"""
    m = re.search(r'[一-鿿].*$', name); return (m.group(0) if m else name).strip()
def spec_txt(name):
    m = re.search(r'(\d+(?:\.\d+)?\s*mm thick|[φΦ]?\d+(?:\.\d+)?[Xx×]\d+(?:\.\d+)?(?:[Xx×]\d+(?:\.\d+)?)?|φ\d+(?:\.\d+)?mm|\d+(?:\.\d+)?\s*槽钢)', name)
    return m.group(0).replace(' mm thick', '').replace('mm thick', '') if m else ''
def read(code):
    pname, pat = SRC[code]; f = glob.glob(os.path.join(X, pat))[0]; b = xlrd.open_workbook(f); s = b.sheet_by_index(0)
    hdr = [str(c.value).strip() for c in s.row(6)]; col = {h: i for i, h in enumerate(hdr) if h}
    proc = {}
    if b.nsheets > 1 and '工艺' in [str(c.value) for c in b.sheet_by_index(1).row(6)]:
        s2 = b.sheet_by_index(1); pi = [str(c.value) for c in s2.row(6)].index('工艺')
        for r in range(7, s2.nrows): proc[str(s2.cell_value(r, 0)).strip()] = str(s2.cell_value(r, pi)).strip()
    r1 = [str(c.value).strip() for c in s.row(1)]; rc = next(v for v in r1 if v.startswith('DOTHE.')); rn = r1[r1.index(rc) + 1]
    root = {'path': '', 'code': rc.split('.', 1)[1], 'name': rn, 'zh': zh(rn), 'qty': 1, 'cls': 'drawing', 'kids': []}
    stack = {'': root}
    for r in range(7, s.nrows):
        lv = str(s.cell_value(r, col['层次'])).strip()
        if not lv: continue
        mc = str(s.cell_value(r, col['物料代码'])).strip(); nm = str(s.cell_value(r, col['物料名称'])).strip()
        n = {'path': lv, 'mcode': mc, 'name': nm, 'zh': zh(nm), 'spec': str(s.cell_value(r, col['规格型号'])).strip(), 'qty': num(s.cell_value(r, col['件数'])),
             'L': num(s.cell_value(r, col['长度'])), 'W': num(s.cell_value(r, col['宽度'])), 'H': num(s.cell_value(r, col['高度'])),
             'tw': num(s.cell_value(r, col['总重量'])), 'uw': num(s.cell_value(r, col['单重'])), 'proc': proc.get(lv, ''), 'cls': cls(mc, nm), 'kids': []}
        if 'BOM备注' in col: n['remark'] = str(s.cell_value(r, col['BOM备注'])).strip()
        if n['cls'] == 'drawing': n['code'] = mc.split('.', 1)[1]
        if n['cls'] == 'sp': n['code'] = mc.split('.', 1)[1]
        if n['cls'] == 'raw': n['sec'] = section(mc, nm); n['size'] = spec_txt(nm)
        par = lv.rsplit('.', 1)[0] if '.' in lv else ''
        stack.get(par, root)['kids'].append(n); stack[lv] = n
    return pname, root
if __name__ == '__main__':
    os.makedirs(RKR + '/work', exist_ok=True)
    for code in SRC:
        pname, root = read(code); json.dump({'project': code, 'name': pname, 'root': root}, open(RKR + '/work/%s.json' % code, 'w'), ensure_ascii=False, indent=0)
        c = collections.Counter()
        def walk(n):
            for k in n['kids']: c[k['cls']] += 1; walk(k)
        walk(root); print(code, root['code'], len(root['kids']), dict(c))
