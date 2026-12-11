"""AI生产系统 · BOM 树 → 黑湖小工单「有层级」BOM 导入表（按 2026-12-04 会议定的第一种填法 + 黑湖BOM填报模板列）
用法: python3 heihu_bom.py <bom树.json> <输出.xlsx>"""
import sys, json, openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
sys.path.insert(0, __import__('os').path.dirname(__file__)); import sxbom
COLS = ['层级', '产品名称', '物料号', '图号', '子件图号', '单位用量', '工序', '产品属性', '单位', '工艺路线', '产品编码', '规格/材质', '下料尺寸', '下料图', '备注']
TRN = {'SAW': '锯切下料', 'LASER': '激光切割', 'TUBE': '激光切管', 'TAP': '攻丝', 'TURN': '车削', 'DRILL': '钻孔', 'WELD': '电焊', 'GRIND': '打磨', 'BLAST': '抛丸', 'BORE': '焊后镗孔', 'PAINT': '喷漆', 'ASSY': '组装', 'QC': '质检', 'BEND': '折弯'}
def proc(n, top=False):
    if top: return '组装、喷漆、质检'
    if n.get('route'): return '、'.join(TRN.get(c, c) for c in n['route'])
    c, sec = n['cls'], n.get('sec')
    if c == 'drawing':
        ks = n['kids']; raws = [k for k in ks if k['cls'] == 'raw']
        return '电焊、打磨、喷漆、质检' if raws else '组装、质检'
    if c == 'raw':
        if sec == 'plate': return '下料(激光)' if n['H'] <= 35 else '下料(火焰)'
        return '下料(锯切)'
    return ''
def rows(root):
    out = []
    plates = {id(k): name for par, k, q, name in sxbom.plate_list(root)}
    def add(n, lvl, parent_code, top=False):
        c = n['cls']
        if c == 'skip': return
        own = n.get('code', '') if c == 'drawing' else ''
        attr = '外购' if c in ('std', 'buy') else '自制'
        spec = ''
        if c == 'raw':
            sec = n.get('sec')
            m_ = n['spec'].split(',')[-1].strip(); m_ = 'Q235B' if not m_ or m_.startswith('S235') else m_     # 三鑫 S235JR 按 Q235B；其它按实际材质
            spec = ('钢板 t%g %s' % (n['H'], m_)) if sec == 'plate' else ('%s %s %s' % ({'flat': '扁钢', 'pipe': '钢管', 'bar': '圆钢', 'tube': '矩形管'}.get(sec, ''), n.get('size', ''), m_))
            name_extra = ' ' + n.get('size', '') if sec != 'plate' else ''
        elif c in ('std', 'buy'): spec = n['name']
        size = ('%d×%d' % (n['L'], n['W']) if n.get('sec') == 'plate' and n.get('L') else ('L=%d' % n['L'] if n.get('L') else ''))
        name = n['zh']
        if c in ('raw',) and n.get('find'): name += ' (序%s)' % n['find']
        d = dict(zip(COLS, [lvl, name, n.get('code', '') if top else (n['mcode'] if c in ('std', 'buy') else ''), parent_code if not top else n['code'],
                            own if not top else '', n['qty'] if not top else 1, proc(n, top), attr, {'KG': 'kg', '根': '根'}.get(n.get('uom'), '个'), '', '', spec, size,
                            plates.get(id(n), ''), n['name']]))
        if top: d['产品编码'] = n['code']
        d['工艺路线'] = '%s-%s' % (d['图号'] or parent_code, lvl)
        out.append(d)
        i = 0
        for k in n['kids']:
            if k['cls'] == 'skip': continue
            i += 1; add(k, '%s.%d' % (lvl, i), n.get('code', parent_code))
    add(root, '1', root['code'], top=True)
    return out
def write(root, f):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'BOM(有层级)'
    ws.append(COLS); yellow = PatternFill('solid', fgColor='FFF2CC'); thin = Side(style='thin', color='999999')
    for c in ws[1]: c.font = Font(bold=True); c.fill = PatternFill('solid', fgColor='D9D9D9')
    for d in rows(root):
        ws.append([d[c] for c in COLS])
        if d['产品属性'] == '自制' and d['子件图号']: [setattr(c, 'fill', yellow) for c in ws[ws.max_row][:9]]
    for row in ws.iter_rows():
        for c in row: c.border = Border(top=thin, bottom=thin, left=thin, right=thin); c.alignment = Alignment(vertical='center')
    for col, w in zip('ABCDEFGHIJKLMNO', [9, 26, 14, 14, 14, 9, 22, 9, 6, 18, 14, 26, 12, 52, 44]): ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'; wb.save(f)
if __name__ == '__main__':
    d = json.load(open(sys.argv[1])); write(d['root'], sys.argv[2]); print('ok', len(rows(d['root'])), 'rows')
