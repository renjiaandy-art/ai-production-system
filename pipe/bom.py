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
def read(code, file=None, name=None):
    from import_source import table, ERP, headers, text, positive, component
    if file is None:
        name, pat = SRC[code]
        file = sorted(glob.glob(os.path.join(X, pat)))[0]
    rows, h, other = table(file, ERP)
    titles = [text(v) for v in rows[h]]
    col = {k: i for i,k in enumerate(titles) if k}
    def val(row, key):
        j = col.get(key)
        return row[j] if j is not None and j < len(row) else ''
    proc = {}
    for sheet in other:
        i = headers(sheet, {'工艺'})
        if i is None:
            continue
        hdr = list(map(text,sheet[i]))
        pi, li = hdr.index('工艺'), hdr.index('层次') if '层次' in hdr else 0
        for row in sheet[i+1:]:
            if len(row) > max(li,pi) and text(row[pi]):
                lvl = text(row[li])
                if lvl in proc and proc[lvl] != text(row[pi]):
                    raise ValueError('层次 %s 对应多套工艺，请确认' % lvl)
                proc[lvl] = text(row[pi])
    roots = [(text(v)[6:],text(row[j+1]) if j+1<len(row) else '') for row in rows[:h]
             for j,v in enumerate(row) if text(v).startswith('DOTHE.')]
    if len(set(roots)) != 1:
        raise ValueError('BOM 表头上方应有唯一的 DOTHE. 总装图号，请核对原表')
    no, rn = roots[0]
    root = dict(path='', code=component(no,'总图号'), name=rn or name or code,
                zh=zh(rn or name or code), qty=1, cls='drawing', kids=[])
    stack = {'':root}
    for i,row in enumerate(rows[h+1:],h+2):
        lv = text(val(row,'层次'))
        mc = text(val(row,'物料代码'))
        if not lv and not mc:
            continue
        if not re.fullmatch(r'\d+(?:\.\d+)*',lv) or lv in stack:
            raise ValueError('第 %d 行层次非法或重复：%s' % (i,lv))
        if isinstance(val(row,'层次'),float) and not val(row,'层次').is_integer():
            raise ValueError('第 %d 行层次为小数，无法区分 1.1 与 1.10，请用文本保存层次' % i)
        nm = text(val(row,'物料名称'))
        if not mc or not nm:
            raise ValueError('第 %d 行缺物料代码或名称' % i)
        n = dict(path=lv, find=lv.split(".")[-1], mcode=mc, name=nm, zh=zh(nm), spec=text(val(row,'规格型号')),
                 qty=positive(val(row,'件数'),'第 %d 行件数'%i), proc=proc.get(lv,''), cls=cls(mc,nm), kids=[])
        for key,label in [('L','长度'),('W','宽度'),('H','高度'),('tw','总重量'),('uw','单重')]:
            n[key] = num(val(row,label))
        if 'BOM备注' in col:
            n['remark'] = text(val(row,'BOM备注'))
        if n['cls'] in ('drawing','sp'):
            n['code'] = component(mc.split('.',1)[1], '图号')
        if n['cls']=='raw':
            n.update(sec=section(mc,nm),size=spec_txt(nm))
        stack[lv] = n
    for lv,n in stack.items():
        if not lv: continue
        parent = lv.rpartition('.')[0]
        if parent not in stack:
            raise ValueError('层次 %s 缺少上级 %s，请核对 BOM' % (lv,parent))
        stack[parent]['kids'].append(n)
    if not root['kids']:
        raise ValueError('BOM 没有零件明细')
    return name or rn, root


if __name__ == '__main__':
    os.makedirs(RKR + '/work', exist_ok=True)
    for code in SRC:
        pname, root = read(code); json.dump({'project': code, 'name': pname, 'root': root}, open(RKR + '/work/%s.json' % code, 'w'), ensure_ascii=False, indent=0)
        c = collections.Counter()
        def walk(n):
            for k in n['kids']: c[k['cls']] += 1; walk(k)
        walk(root); print(code, root['code'], len(root['kids']), dict(c))
