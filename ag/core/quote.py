"""报价：算账全部脚本完成（重量×材料单价 + 重量×工序费率 + 标准件/外购件），模型只负责对照公司 Excel 模板的表头。
来源两种：① 已导入的项目（book.json）；② 只报价不确定做不做 → 只解析 BOM（不建模、不出图，几十秒出结果）。"""
import os, re, io, json, time, glob, sys
from . import config
from .util import RKM, WEBD, dpath, jload, log

GR_SS = re.compile(r'(?<!\d)(30[1-4]L?|31[06][LS]?|321|2205)(?!\d)|S3\d{4}|1\.4\d{3}|不锈|SUS', re.I)
GR_AL = re.compile(r'(?<!\d)(6061|6063|5052|5083|7075|1060|3003)(?!\d)|铝', re.I)
GR_CU = re.compile(r'\b(H6[2-8]|T[12]|QSn)\b|铜', re.I)
SKIP_RT = {'ASSY', 'QC', 'PURCH', 'GRIND'}


def mat_class(s):
    s = str(s or '')
    if GR_SS.search(s): return '不锈钢'
    if GR_AL.search(s): return '铝'
    if GR_CU.search(s): return '铜'
    if re.search(r'Q\d{3}|\d{2}#|\d{2}Mn|Cr|钢|S\d{3}J|SPCC|ST\d', s, re.I): return '碳钢'
    return '碳钢' if s else '其它'


PROC_KW = [('激光', 'LASER'), ('火焰', 'FLAME'), ('等离子', 'PLASMA'), ('锯', 'SAW'), ('切管', 'TUBE'), ('折弯', 'BEND'), ('焊', 'WELD'),
           ('车', 'TURN'), ('铣', 'MILL'), ('钻', 'DRILL'), ('攻', 'TAP'), ('喷漆', 'PAINT'), ('油漆', 'PAINT'), ('镀', 'OUTS'), ('热处理', 'HEAT'), ('调质', 'HEAT')]


def rows_from_book(code):
    b = jload(os.path.join(WEBD, code, 'book.json'))
    if not b:
        raise RuntimeError('没有项目 %s' % code)
    out = []

    def walk(o):
        c = o.get('c'); k = o.get('k'); kids = o.get('kids') or []
        kind = 'std' if c == 'std' or k == 'standard' else 'buy' if c == 'buy' or k == 'purchased' else 'asm' if kids else 'part'
        if o.get('p'):
            out.append({'p': o['p'], 'name': o.get('n', ''), 'no': o.get('no') or '', 'spec': o.get('sp') or '', 'mat': o.get('material') or o.get('sp2') or o.get('sp') or '',
                        'qty': o.get('tq') or o.get('q') or 0, 'uw': o.get('uw') or 0, 'rt': o.get('rt') or [], 'kind': kind,
                        'leaf_buy': kind == 'buy' and not kids})
        if kind == 'buy' and k == 'purchased' and kids:
            return                                          # 整组外购：下面的件不再单独算
        for x in kids:
            walk(x)
    walk(b['tree'])
    return b.get('name') or code, out


def rows_from_bom(root):
    """只报价：客户 BOM 解析结果（pipe/bom.py 的树）"""
    out = []

    def walk(o, mult, par):
        kids = o.get('kids') or []; tq = (o.get('qty') or 0) * mult
        cl = o.get('cls'); kind = {'std': 'std', 'buy': 'buy', 'raw': 'raw', 'skip': 'skip'}.get(cl, 'asm' if kids else 'part')
        rt = sorted({t for kw, t in PROC_KW if kw in (o.get('proc') or '')})
        if o.get('path'):
            out.append({'p': o['path'], 'name': o.get('zh') or o.get('name', ''), 'no': o.get('code', ''), 'spec': o.get('spec', ''), 'mat': o.get('name', '') + ' ' + o.get('spec', ''),
                        'qty': tq, 'uw': o.get('uw') or 0, 'rt': rt, 'kind': kind, 'raw_of': par})
        for x in kids:
            walk(x, tq if o.get('path') else 1, o.get('path'))
    walk(root, 1, '')
    return out


def compute(rows, sets=1):
    pr = config.load()['prices']; mp, rp = pr['material'], pr['route']
    has_raw = any(r['kind'] == 'raw' for r in rows)
    lines = []; tot = {'mat': 0.0, 'proc': 0.0, 'std': 0.0, 'buy': 0.0, 'kg': 0.0}
    for r in rows:
        q = (r['qty'] or 0) * sets; w = (r['uw'] or 0) * q; mc = mat_class(r['mat']); m_cost = p_cost = other = 0.0; note = ''
        if r['kind'] == 'std':
            other = q * pr['std_unit']; tot['std'] += other; note = '标准件按 %.1f 元/件估' % pr['std_unit']
        elif r['kind'] == 'buy' and r.get('leaf_buy', True):
            other = q * pr['buy_unit']; tot['buy'] += other; note = '外购件需询价（暂按 %.0f 元/件估）' % pr['buy_unit']
        elif r['kind'] == 'raw' or (r['kind'] == 'part' and not has_raw):
            m_cost = w * mp.get(mc, mp['其它']); tot['mat'] += m_cost; tot['kg'] += w
        if r['kind'] in ('part', 'asm') and r['rt']:
            rate = sum(rp.get(t, 0) for t in r['rt'] if t not in SKIP_RT)
            if r['kind'] == 'asm':
                rate = sum(rp.get(t, 0) for t in r['rt'] if t in ('WELD', 'PAINT', 'OUTS'))     # 部件只算焊接/喷漆/外协
            p_cost = w * rate; tot['proc'] += p_cost
        if m_cost or p_cost or other or r['kind'] in ('part', 'asm'):
            lines.append(dict(r, qty_all=q, kg=round(w, 2), mclass=mc, m_cost=round(m_cost, 2), p_cost=round(p_cost, 2), other=round(other, 2),
                              amount=round(m_cost + p_cost + other, 2), note=note))
    sub = tot['mat'] + tot['proc'] + tot['std'] + tot['buy']
    manage = sub * pr['manage_pct'] / 100; profit = (sub + manage) * pr['profit_pct'] / 100
    tax = (sub + manage + profit) * pr['tax_pct'] / 100; total = sub + manage + profit + tax
    summ = {'sets': sets, 'kg': round(tot['kg'], 1), '材料费': round(tot['mat'], 2), '加工费': round(tot['proc'], 2), '标准件': round(tot['std'], 2),
            '外购件(估)': round(tot['buy'], 2), '小计': round(sub, 2), '管理费': round(manage, 2), '利润': round(profit, 2), '税金': round(tax, 2),
            '合计(含税)': round(total, 2), '每套': round(total / max(sets, 1), 2)}
    return lines, summ


HDR = {'序号': ['序号', 'no.', '项次', '行号'], 'name': ['名称', '品名', '零件名称', '物料名称', '描述'], 'no': ['图号', '代号', '物料代码', '编号', '零件号'],
       'spec': ['规格', '型号', '规格型号'], 'mat': ['材料', '材质'], 'qty': ['数量', '件数', '用量'], 'unit': ['单位'], 'uw': ['单重'], 'kg': ['总重', '重量', '合计重量'],
       'price': ['单价'], 'amount': ['金额', '合价', '总价', '小计', '价格'], 'note': ['备注', '说明']}


def _hdr_map(cells, ai=True):
    m = {}
    for i, v in enumerate(cells):
        s = str(v or '').strip().lower().replace(' ', '')
        if not s:
            continue
        for k, kws in HDR.items():
            if k not in m and any(kw.lower() in s for kw in kws):
                m[k] = i; break
    unknown = [str(v) for i, v in enumerate(cells) if v and i not in m.values()]
    if ai and unknown:
        try:
            from . import roster
            txt, _, _ = roster.ask('quoter', [{'role': 'user', 'content': '报价模板的表头：%s\n可用字段：序号,name(名称),no(图号),spec(规格),mat(材料),qty(数量),unit(单位),uw(单重),kg(总重),price(单价),amount(金额),note(备注)。'
                                              '只输出 JSON：{"表头原文":"字段名"}，对不上的不要写。' % json.dumps([str(c) for c in cells], ensure_ascii=False)}], max_tokens=400, json_mode=True)
            from .llm import parse_json
            j = parse_json(txt) or {}
            for i, v in enumerate(cells):
                f = j.get(str(v))
                if f in HDR and f not in m:
                    m[f] = i
        except Exception as e:
            log('模板表头 AI 对照失败：%s' % e)
    return m


def write_xlsx(title, lines, summ, template=None):
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill
    from copy import copy as cp
    if template:
        wb = openpyxl.load_workbook(io.BytesIO(template)); ws = wb.worksheets[0]; hr = None; hm = {}
        for r in range(1, min(ws.max_row, 40) + 1):
            cells = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
            m = _hdr_map(cells, ai=False)
            if len(m) >= 3:
                hr = r; hm = _hdr_map(cells, ai=True); break
        if hr:
            r0 = hr + 1; style = [ws.cell(r0, c) for c in range(1, ws.max_column + 1)]
            for i, ln in enumerate(lines):
                r = r0 + i
                val = {'序号': i + 1, 'name': ln['name'], 'no': ln['no'], 'spec': ln['spec'], 'mat': ln['mclass'] if not ln['mat'] else ln['mat'][:30], 'qty': ln['qty_all'],
                       'unit': '件', 'uw': ln['uw'], 'kg': ln['kg'], 'price': round(ln['amount'] / ln['qty_all'], 2) if ln['qty_all'] else '', 'amount': ln['amount'], 'note': ln['note']}
                for k, c in hm.items():
                    cell = ws.cell(r, c + 1); cell.value = val.get(k)
                    st = style[c] if c < len(style) else None
                    if st is not None and st.has_style:
                        cell.font = cp(st.font); cell.border = cp(st.border); cell.alignment = cp(st.alignment); cell.number_format = st.number_format
            r = r0 + len(lines) + 1; nc = hm.get('name', 1) + 1; ac = hm.get('amount', nc) + 1
            for k, v in summ.items():
                ws.cell(r, nc).value = k; ws.cell(r, ac).value = v; r += 1
            _detail_sheet(wb, lines, summ, title)
            bio = io.BytesIO(); wb.save(bio); return bio.getvalue()
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = '报价汇总'
    ws['A1'] = title + ' 报价单'; ws['A1'].font = Font(size=15, bold=True)
    ws['A2'] = '生成：%s　套数：%s　（AG 生产系统自动报价，单价表可在「设置 → 报价单价」修改）' % (time.strftime('%Y-%m-%d %H:%M'), summ['sets'])
    r = 4
    for k, v in summ.items():
        ws.cell(r, 1, k).font = Font(bold=k in ('合计(含税)', '每套')); ws.cell(r, 2, v); r += 1
    ws.column_dimensions['A'].width = 16; ws.column_dimensions['B'].width = 16
    _detail_sheet(wb, lines, summ, title)
    bio = io.BytesIO(); wb.save(bio); return bio.getvalue()


def _detail_sheet(wb, lines, summ, title):
    from openpyxl.styles import Font, PatternFill
    ws = wb.create_sheet('报价明细')
    H = ['BOM序号', '名称', '图号', '规格', '材料类别', '类型', '数量', '单重kg', '总重kg', '材料费', '加工费', '标准件/外购', '金额', '工序', '备注']
    ws.append(H)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='1F4E79')
    KN = {'part': '零件', 'asm': '部件', 'std': '标准件', 'buy': '外购件', 'raw': '原材料'}
    for ln in lines:
        ws.append([ln['p'], ln['name'], ln['no'], ln['spec'][:40], ln['mclass'], KN.get(ln['kind'], ln['kind']), ln['qty_all'], ln['uw'], ln['kg'],
                   ln['m_cost'], ln['p_cost'], ln['other'], ln['amount'], ' '.join(ln['rt']), ln['note']])
    for col, w in zip('ABCDEFGHIJKLMNO', (10, 22, 22, 24, 9, 8, 7, 8, 9, 10, 10, 11, 11, 22, 30)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'


def quote_project(code, sets=1, template=None):
    title, rows = rows_from_book(code)
    lines, summ = compute(rows, sets)
    data = write_xlsx('%s %s' % (code, title), lines, summ, template)
    name = 'quote_%s_%s.xlsx' % (code, time.strftime('%m%d_%H%M%S'))
    open(dpath('out', name), 'wb').write(data)
    return {'file': name, 'summary': summ, 'n': len(lines), 'msg': '报价完成：合计 %.2f 元（%d 套，每套 %.2f 元）' % (summ['合计(含税)'], sets, summ['每套'])}


def quote_files(job, srcdir, code, sets=1, template=None):
    """只报价：上传的资料里只解析 BOM（不建模）"""
    sys.path.insert(0, os.path.join(RKM, 'pipe'))
    import rkpipe, bom
    job.step(0, '解压资料'); rkpipe.unzip_all(srcdir)
    job.step(1, '找 BOM 表'); boms = rkpipe.find_bom(srcdir)
    if not boms:
        raise RuntimeError('资料里没找到客户 BOM 表（xls，要有「层次」「物料代码」两列）。只有图纸没有 BOM 的，要走「全自动导入」先识图建模再报价。')
    bf, hdr = boms[0]
    job.step(2, 'BOM 解析')
    bom.X = os.path.dirname(bf); bom.SRC = {code: (code, os.path.basename(bf))}
    pname, root = bom.read(code)
    job.step(3, '计算报价')
    rows = rows_from_bom(root); lines, summ = compute(rows, sets)
    data = write_xlsx('%s %s' % (code, pname), lines, summ, template)
    name = 'quote_%s_%s.xlsx' % (code, time.strftime('%m%d_%H%M%S'))
    open(dpath('out', name), 'wb').write(data)
    return {'file': name, 'summary': summ, 'n': len(lines), 'msg': '报价完成：合计 %.2f 元（%d 套）' % (summ['合计(含税)'], sets)}
