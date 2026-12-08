"""AI生产系统 · 一键导出：把一个项目的全部资料打成一个 zip（RJ 12-08）
用法: python3 export_all.py <项目代号> [--install]
内容：
  00_客户原图/      projects/_src/<含代号的目录> 里的原图(PDF/TIF/STEP/XLS)，附加图等
  01_生产图纸/      out/prod/<代号>/ 的 PDF 和 DXF(零件图、焊接图、拆分图)
  02_下料图DXF/     out/dxf/*.DXF(激光/冲床直接用)
  03_BOM/           BOM Excel(带核对栏)、黑湖层级 BOM
  04_工艺路线.xlsx  每个零件/部件的工艺路线和每道工序说明
  05_核对问题清单.xlsx  系统核对出的待确认问题
  说明.txt
输出到 projects/<代号>/mes/web/d/<代号>/<代号>_全部资料.zip；--install 同时复制到网站 web/d/<代号>/
"""
import os, sys, json, glob, zipfile, shutil, datetime
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE)


def routes_xlsx(book, path):
    import openpyxl
    from openpyxl.styles import Font, Alignment
    TR = book.get('trades') or {}
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = '工艺路线'
    ws.append(['序号', '名称', '图号', '总数量', '工艺路线', '工序说明', '备注'])
    def walk(n, depth=0):
        rt = n.get('rt') or []
        ro = n.get('ro') or {}
        ops = '\n'.join('%s：%s' % (TR.get(k, k), ro[k]) for k in rt if ro.get(k))
        ws.append([n.get('p', ''), ('  ' * depth) + (n.get('n') or ''), n.get('no') or '', n.get('tq') or n.get('q') or '',
                   ' → '.join(TR.get(k, k) for k in rt), ops, (n.get('rw') or '')[:400]])
        for k in n.get('kids', []): walk(k, depth + 1)
    walk(book['tree'])
    for c, w in zip('ABCDEFG', (8, 34, 26, 8, 60, 80, 60)): ws.column_dimensions[c].width = w
    for c in ws[1]: c.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.alignment = Alignment(wrap_text=True, vertical='top')
    wb.save(path)


def issues_xlsx(R, code, path):
    import openpyxl
    from openpyxl.styles import Font, Alignment
    f = '%s/mes/web/d/%s/issues.json' % (R, code)
    if not os.path.exists(f): return False
    data = json.load(open(f)); items = data if isinstance(data, list) else (data.get('items') or data.get('issues') or [])
    if not items: return False
    keys = []
    for it in items:
        for k in it:
            if k not in keys and not isinstance(it[k], (dict, list)): keys.append(k)
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = '核对问题'; ws.append(keys)
    for it in items: ws.append([it.get(k, '') if not isinstance(it.get(k), (dict, list)) else '' for k in keys])
    for c in ws[1]: c.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.alignment = Alignment(wrap_text=True, vertical='top')
    wb.save(path); return True


def build(code):
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code)
    book = json.load(open(D + '/book.json')); name = book.get('name') or code
    out = '%s/%s_全部资料.zip' % (D, code); tmp = out + '.part'
    tdir = '%s/work/_export' % R; os.makedirs(tdir, exist_ok=True)
    n = {}
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        def add(src, arc, key):
            z.write(src, '%s/%s' % (code, arc)); n[key] = n.get(key, 0) + 1
        srcs = [d for d in glob.glob('%s/projects/_src/*' % RKM) if os.path.isdir(d) and code in os.path.basename(d)]
        for sd in srcs:
            for f in sorted(glob.glob(sd + '/**/*', recursive=True)):
                if os.path.isfile(f): add(f, '00_客户原图/' + os.path.relpath(f, os.path.dirname(sd)), '原图')
        for f in sorted(glob.glob('%s/out/prod/%s/*' % (R, code))):
            if f.endswith(('.pdf', '.dxf')): add(f, '01_生产图纸/' + os.path.basename(f), '生产图纸')
        for f in sorted(glob.glob('%s/out/dxf/*.DXF' % R)): add(f, '02_下料图DXF/' + os.path.basename(f), '下料DXF')
        for f in sorted(glob.glob(D + '/*.xlsx')): add(f, '03_BOM/' + os.path.basename(f), 'BOM')
        try:
            routes_xlsx(book, tdir + '/工艺路线.xlsx'); add(tdir + '/工艺路线.xlsx', '04_工艺路线.xlsx', '工艺路线')
        except Exception as e: print('工艺路线表失败', repr(e)[:120])
        try:
            if issues_xlsx(R, code, tdir + '/核对问题清单.xlsx'): add(tdir + '/核对问题清单.xlsx', '05_核对问题清单.xlsx', '核对问题')
        except Exception as e: print('问题清单失败', repr(e)[:120])
        readme = ('%s  %s\n导出时间：%s\n\n' % (code, name, datetime.datetime.now().strftime('%Y-%m-%d %H:%M')) +
                  '00_客户原图      客户原图、附加图、BOM 表等原始资料（%d 个文件）\n' % n.get('原图', 0) +
                  '01_生产图纸      零件图、焊接图(含节点剖视)、拆分图，PDF 打印用，DXF 可在 CAD 里打开（%d 个）\n' % n.get('生产图纸', 0) +
                  '02_下料图DXF     激光/冲床直接导入的下料图（%d 个）\n' % n.get('下料DXF', 0) +
                  '03_BOM           BOM Excel（带核对栏）、黑湖层级 BOM（%d 个）\n' % n.get('BOM', 0) +
                  '04_工艺路线.xlsx  每个零件/部件的工艺路线和工序说明\n' +
                  ('05_核对问题清单.xlsx  系统核对出的待确认问题\n' if n.get('核对问题') else ''))
        z.writestr('%s/说明.txt' % code, readme)
    os.replace(tmp, out)
    print('导出', out, '%.1f MB' % (os.path.getsize(out) / 1e6), n)
    return out


if __name__ == '__main__':
    code = sys.argv[1]; out = build(code)
    if '--install' in sys.argv:
        dst = '%s/web/d/%s' % (RKM, code)
        if os.path.isdir(dst): shutil.copy(out, dst); print('已复制到网站', dst)
