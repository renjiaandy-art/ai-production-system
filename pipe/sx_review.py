"""汇总核对清单：python3 sx_review.py <输出.xlsx>  —— 所有项目每块钢板的来源、待核点，给人逐项核对"""
import os, sys, json, glob, openpyxl
from openpyxl.styles import PatternFill, Font, Alignment
HERE = os.path.dirname(os.path.abspath(__file__)); WEB = os.path.dirname(HERE) + '/web/d'
CLS = {'A': '历史图原样复用(同图号同序号)', 'B': '同系列同尺寸历史图', 'C': '同系列历史图拉伸', 'S': '客户三维提取', 'R': '读原图生成', 'V': '原图矢量精确提取(尺寸=原图)', 'D': '只有外形(BOM下料尺寸)'}
LEVEL = {'A': '低', 'S': '低', 'V': '低', 'B': '中', 'C': '中', 'R': '高', 'D': '高'}
COL = {'低': 'E2EFDA', '中': 'FFF2CC', '高': 'F8CBAD'}
wb = openpyxl.Workbook(); ws = wb.active; ws.title = '核对清单'
H = ['项目', '产品', '零件号', '下料图文件', '板厚', '下料尺寸', '件数/台', '孔数', '折弯线', '几何来源', '来源说明', '待核点', '核对优先级', '核对结果(填)', '备注(填)']
ws.append(H); [setattr(c, 'font', Font(bold=True)) for c in ws[1]]
ix = {p['code']: p['name'] for p in json.load(open(WEB + '/index.json'))}
tot = {}
for code in sorted(ix):
    f = '%s/%s/dxf_index.json' % (WEB, code)
    if not os.path.exists(f): continue
    for i in json.load(open(f)):
        lv = LEVEL[i['cls']]; tot[lv] = tot.get(lv, 0) + 1
        ws.append([code, ix[code].split('（')[0], i['pn'], i['dxf'], i['t'], '%d×%d' % (i['L'], i['W']), i['qty'], i['holes'], i['bends'], CLS[i['cls']], i['src'], i['flag'], lv, '', ''])
        ws.cell(ws.max_row, 13).fill = PatternFill('solid', fgColor=COL[lv])
for c, w in zip('ABCDEFGHIJKLMNO', [13, 18, 30, 48, 6, 12, 8, 6, 7, 22, 34, 60, 10, 14, 20]): ws.column_dimensions[c].width = w
ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
s = wb.create_sheet('说明'); s.append(['核对优先级']); [s.append([k, v]) for k, v in (('高', '读原图生成 / 只有外形：孔位、折弯线、缺口要对原图逐项核'), ('中', '同系列历史图：核对孔位、孔距是否与本产品一致'), ('低', '同图号历史图 / 客户三维：抽查即可'))]
s.append([]); s.append(['统计'] + ['%s %d' % (k, v) for k, v in tot.items()])
wb.save(sys.argv[1]); print('ok', tot)
