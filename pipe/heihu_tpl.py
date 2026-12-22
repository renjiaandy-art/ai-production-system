"""AI生产系统 · BOM 树 → 黑湖小工单填报模板(工厂样例 ENT04002587 的填法)
用法: python3 heihu_tpl.py <bom树.json> <模板.xlsx> <输出.xlsx>
填法(照样例)：每行物料号；图号 = 顶层号-层级(去掉开头的 1.)；工艺路线、产品编码 = 图号-层级；工序用中文逗号；单位“件”；外购件工序填“外购”"""
import sys, json, copy, openpyxl, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sxbom
from hh_quality import label, current
def proc(n, top=False):
    if n.get("route") and n.get("cls") not in ("std","buy"):
        return "，".join(label(k) for k in n["route"])
    if n.get('laser_strip'): return '激光下料'
    if top: return '组装，喷漆，质检'
    c, sec = n['cls'], n.get('sec')
    if c in ('std', 'buy'): return '外购'
    if c == 'drawing':
        return '焊接，打磨，喷漆，质检' if any(k['cls'] == 'raw' for k in n['kids']) else '组装，质检'
    if c == 'raw':
        if sec == 'plate': return '激光下料' if (n.get('H') or 0) <= 35 else '火焰下料'
        return '锯床下料'
    return ''
def rows(root):
    if current(root["code"]):
        raise ValueError("已有核准黑湖资料，禁止用旧模板覆盖。请使用本批复核的有层级表")
    out = []; heads = {}
    for par, k, q, name in sxbom.plate_list(root):
        try: heads[id(k)] = name.split(' - ', 1)[1].split(' ')[0]
        except Exception: pass
    top = root['code']
    def add(n, lvl, parent):
        c = n['cls']
        if c == 'skip': return
        tu = lvl == '1'
        if tu: mat = top
        elif c == 'drawing': mat = n.get('code') or '%s-%s' % (parent, n.get('find', ''))
        elif c in ('std', 'buy'): mat = n.get('mcode') or n.get('code') or ''
        else: mat = heads.get(id(n)) or n.get('mcode') or '%s-%s' % (parent, n.get('find', ''))
        tuh = top if tu else '%s-%s' % (top, lvl[2:])
        r = [lvl, n['zh'], mat, tuh, None, None if tu else n['qty'], proc(n, tu), '外购' if c in ('std', 'buy') else '自制',
             'kg' if n.get('uom') == 'KG' else '件', top if tu else '%s-%s' % (tuh, lvl), top if tu else '%s-%s' % (tuh, lvl), None]
        out.append(r)
        i = 0
        for k in n['kids']:
            if k['cls'] == 'skip': continue
            i += 1; add(k, '%s.%d' % (lvl, i), n.get('code') or parent)
    add(root, '1', top); return out
if __name__ == '__main__':
    d = json.load(open(sys.argv[1])); wb = openpyxl.load_workbook(sys.argv[2]); ws = wb.active
    st = [copy.copy(ws.cell(3, c)._style) for c in range(1, 13)]
    for r in range(2, ws.max_row + 1):
        for c in range(1, 13): ws.cell(r, c).value = None
    rs = rows(d['root'])
    for i, r in enumerate(rs):
        for c, v in enumerate(r, 1):
            cell = ws.cell(2 + i, c); cell.value = v; cell._style = copy.copy(st[c - 1])
    wb.save(sys.argv[3]); print('ok', len(rs), 'rows')
