"""BOM Excel 导出：web/d/<项目>/BOM_<项目>.xlsx —— 层次=BOM序号，按 BOM 顺序，带分级折叠和「核对结果/问题描述」空栏，给设计师现场核对填写"""
import json, sys, datetime
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
from hh_quality import label
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
W = RKR + '/mes/web/d'
TR = {'PURCH': '外购', 'OUTS': '外协(按图)', 'SAW': '锯床', 'TUBE': '切管机', 'LASER': '激光', 'FLAME': '火焰切割', 'PLASMA': '等离子', 'BEND': '折弯', 'ROLL': '围弯', 'DRILL': '钻孔', 'TAP': '攻丝', 'TURN': '车削', 'MILL': '铣削', 'QT': '调质', 'HARD': '淬火', 'WELD': '焊接', 'GRIND': '打磨', 'BLAST': '喷砂', 'PAINT': '喷漆', 'GALV': '镀锌', 'OXID': '发黑', 'ASSY': '装配', 'QC': '检验'}
MS = {'合格': '原图DXF取外形，重量自检合格', '按下料尺寸': '按BOM下料尺寸建毛坯', '按下料尺寸(外形待核)': '按下料尺寸建，外形待核', '型材(BOM重量差)': '型材，重量与BOM有差', '车削毛坯': '按车削毛坯建'}
FX = {'rev': '版本', 'L': '长', 'W': '宽', 'H': '厚', 'size': '规格', 'uw': '单重', 'title': '明细表标题', 'drawing': '零件图'}
FXC = {'rev': 3, 'L': 11, 'W': 12, 'H': 13, 'size': 10, 'uw': 14, 'title': 4, 'drawing': 18}   # 字段 → Excel 列
def kind(o):
    if o.get('k') == 'assembly' or (not o.get('k') and o.get('kids') and o['c'] == 'drawing'): return '焊接件' if 'WELD' in (o.get('rt') or []) else '部件'
    if o.get('k') == 'standard' or o['c'] == 'std': return '标准件'
    if o.get('k') == 'purchased' or o['c'] == 'buy': return '外购件'
    if o['c'] == 'raw' and not o.get('pn'): return '原材料'
    if o.get('cat') == '机加工件' or o['c'] == 'sp': return '机加工件'
    return '零件'
def build(code):
    b = json.load(open('%s/%s/book.json' % (W, code))); wb = Workbook(); ws = wb.active; ws.title = 'BOM'
    H = ['BOM序号', '层级', '图号', '名称', '英文名称', '类别', '每台数量', '合计数量', '材料', '规格/型号', '长', '宽', '厚/高', '单重kg', '总重kg', '工艺路线', '客户工艺', '有原图', '三维建模', '系统备注', '核对结果(✓/✗)', '问题描述', '核对人']
    ws.append(['%s  BOM 明细（系统导出，%s）' % (b['name'], datetime.date.today().isoformat())]); ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(H)); ws['A1'].font = Font(size=14, bold=True)
    ws.append(H); thin = Side(style='thin', color='BBBBBB')
    for i, h in enumerate(H, 1):
        c = ws.cell(row=2, column=i); c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='1F3A5F' if i < 21 else 'C0392B'); c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    def rec(o, dep):
        k = kind(o); note = []
        if str(o.get('uom','')).upper()=='KG': note.append('用量单位 kg（公斤）')
        if o.get('up'): note.append('三维未按图装配')
        if o.get('tray'): note.append('无装配数据，三维为陈列')
        if o.get('iss'): note.append('装配有 %d 条待核说明(见系统「建模说明」)' % len(o['iss']))
        if o.get('dwr') and not o.get('dw'): note.append('见上级图 %s 件%s' % (o['dwr'], (o.get('item') or '').split('.')[-1]))
        L = o.get('dim_l') or o.get('L') or None; Wd = o.get('dim_w') or o.get('W') or None; T = o.get('thickness') or o.get('H') or None
        uw = o.get('uw'); row = [o['p'] or '总装', dep, o.get('no') or '', ('　' * max(0, dep - 1)) + o['n'], o.get('en') or '', k, o.get('q'), o.get('tq'), o.get('material') or '', o.get('sp2') or o.get('sp') or '', L, Wd, T, uw, round(uw * o['tq'], 2) if uw else (o.get('tw') or None),
               '→'.join(label(t,TR) for t in (o.get('rt') or [])), o.get('pr') or '', '有' if o.get('dw') else '', MS.get(o.get('ms'), o.get('ms') or ('有' if o.get('g') else '')), '；'.join(note), '', '', '']
        fx = o.get('fix') or []
        if fx: row[19] = '；'.join([x for x in [row[19]] if x] + ['明细表已按图纸修正：' + '；'.join('%s %s→%s' % (FX.get(f[0], f[0]), f[1], f[2]) for f in fx)])
        if any(f[0] == 'rev' for f in fx) or o.get('rv'): row[2] = '%s-%s' % (row[2], o.get('rv')) if o.get('rv') and row[2] else row[2]
        ws.append(row); r = ws.max_row
        for f in fx:                                                       # 改了的位置做标记(工程师 12-12)：黄底 + 批注写原值和原因
            c = ws.cell(row=r, column=FXC.get(f[0], 10)); c.fill = PatternFill('solid', fgColor='FFE699'); c.comment = Comment('明细表原为 %s，已改为 %s\n原因：%s' % (f[1], f[2], f[3]), 'AI生产系统')
        if fx: ws.cell(row=r, column=20).fill = PatternFill('solid', fgColor='FFE699')
        if dep > 1: ws.row_dimensions[r].outline_level = min(dep - 1, 7)
        if k in ('部件', '焊接件'):
            for c in ws[r][:20]: c.font = Font(bold=True)
            for c in ws[r][:6]: c.fill = PatternFill('solid', fgColor='E8F0FF' if k == '部件' else 'FDECEA')
        for c in ws[r]: c.border = Border(bottom=thin)
        for kk in o.get('kids', []): rec(kk, dep + 1)
    rec(b['tree'], 0)
    widths = [11, 5, 11, 30, 26, 8, 7, 7, 14, 28, 7, 7, 7, 8, 8, 18, 10, 6, 22, 30, 12, 36, 8]
    for i, w in enumerate(widths, 1): ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'E3'; ws.auto_filter.ref = 'A2:%s%d' % (get_column_letter(len(H)), ws.max_row); ws.sheet_properties.outlinePr.summaryBelow = False
    s2 = wb.create_sheet('说明'); [s2.append([t]) for t in ['BOM序号 = 客户 ERP BOM「层次」，系统里所有页面(三维/原图/工艺卡/分类/请购)都用这个序号对应。', '左侧 1/2/3… 按钮可按层级折叠展开。', '红色三列给现场核对用：核对结果填 ✓ 或 ✗，问题描述写清楚哪里不对（尺寸/数量/位置/材质…），改完把文件发回即可。', '「三维建模」「系统备注」说明该项三维是怎么建的、哪里是示意位置。', '黄底的格子 = 客户明细表和图纸不一致、已按图纸修正的位置，鼠标放上去看批注（原值和原因）。']]
    s2.column_dimensions['A'].width = 110
    f = '%s/%s/BOM_%s.xlsx' % (W, code, code); wb.save(f); print(code, ws.max_row - 2, '行 →', f)
if __name__ == '__main__':
    for c in (sys.argv[1:] or ['DEMO1', 'DEMO2']): build(c)
