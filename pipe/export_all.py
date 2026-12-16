"""AI生产系统 · 一键导出：把一个项目的全部资料打成一个 zip（RJ 12-08）
用法: python3 export_all.py <项目代号> [--install]
另出 <代号>_全部图纸.pdf：全部生产图纸按 BOM 顺序合并成一个 PDF(首页目录 + 书签，RJ 12-09)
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

def merge_pdf(code):
    """全部生产图纸合并成一个 PDF(RJ 12-09)：按 BOM 顺序(部件焊接图在前、零件在后，拆分件跟在母件后)，首页目录 + PDF 书签"""
    import fitz
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code); P = '%s/out/prod/%s' % (R, code)
    book = json.load(open(D + '/book.json')); name = book.get('name') or code
    items, seen = [], set()
    def walk(n):
        for fe in ((n.get('prod') or {}).get('files') or []):
            fp = '%s/%s.pdf' % (P, fe['f'])
            if fe['f'] not in seen and os.path.exists(fp):
                seen.add(fe['f']); items.append(((n.get('p') or ''), n.get('n') or '', fe['f'], fp))
        for k in n.get('kids', []): walk(k)
    walk(book['tree'])
    for fp in sorted(glob.glob(P + '/*.pdf')):                          # BOM 里没挂上的生产图纸也放进来(放最后)
        b = os.path.basename(fp)[:-4]
        if b not in seen: seen.add(b); items.append(('', '', b, fp))
    nprod = len(items)                                                  # 客户原图(RJ 12-09：图纸集要把原图也带进去)：主图(BOM 里的图号)在前，其余资料在后
    nos = []
    def wno(n):
        if n.get('no') and n['no'] not in nos: nos.append(n['no'])
        for k in n.get('kids', []): wno(k)
    wno(book['tree'])
    origs = []
    for sd in [d for d in glob.glob('%s/projects/_src/*' % RKM) if os.path.isdir(d) and code in os.path.basename(d)]:
        origs += [f_ for f_ in glob.glob(sd + '/**/*', recursive=True) if f_.lower().endswith(('.pdf', '.tif', '.tiff', '.png', '.jpg', '.jpeg'))]
    def okey(f_):
        b = os.path.basename(f_); k = next((i for i, no in enumerate(nos) if b.startswith(no[:11])), 999)
        return (k, b)
    for f_ in sorted(set(origs), key=okey):
        b = os.path.basename(f_); k = okey(f_)[0]
        items.append(('原图', (nos[k] if k < 999 else '资料'), os.path.splitext(b)[0], f_))
    PER = 2 * 38; ntoc = max(1, -(-(len(items) + 2) // PER))                  # 目录页数(每页两栏，每栏 38 行)
    out = fitz.open(); toc = []; rows = []
    for _ in range(ntoc): out.new_page(width=842, height=595)
    for i_, (p, nm, f_, fp) in enumerate(items):
        try:
            d = fitz.open(fp)
            if not d.is_pdf: d = fitz.open('pdf', d.convert_to_pdf())       # TIF/图片原图转成 PDF 页
        except Exception as e: print('跳过', fp, repr(e)[:80]); continue
        start = out.page_count + 1
        if i_ == 0: toc.append([1, '一、生产图纸', start]); rows.append(('', '一、生产图纸', '', start))
        if i_ == nprod: toc.append([1, '二、客户原图', start]); rows.append(('', '二、客户原图', '', start))
        if code.startswith('100'):
            from sxdraw import repair_form_resources
            repair_form_resources(d)
        out.insert_pdf(d); np_ = d.page_count; d.close()
        if p == '原图':
            toc.append([2, f_, start]); rows.append(('', f_[:28], ('%d 页' % np_) if np_ > 1 else '', start))
        else:
            lab = ('%s %s' % (p, nm)).strip() or f_; sub = f_.split('-')[-1]
            toc.append([2, '%s  [%s]' % (lab, sub), start]); rows.append((p, nm, sub + ('（%d 页）' % np_ if np_ > 1 else ''), start))
    FONT = HERE + '/simhei.ttf'
    for k in range(ntoc):
        pg_ = out[k]; y = 50
        pg_.insert_text((40, y), '%s  图纸集(生产图纸 + 客户原图)  目录%s' % (name if code in name else code + '  ' + name, ('（%d/%d）' % (k + 1, ntoc)) if ntoc > 1 else ''), fontname='hei', fontfile=FONT, fontsize=15); y += 22
        pg_.insert_text((40, y), '生产图纸 %d 份 + 客户原图 %d 份，共 %d 页；导出时间 %s；点左侧书签或按页码查看' % (nprod, len(items) - nprod, out.page_count - ntoc, datetime.datetime.now().strftime('%Y-%m-%d %H:%M')), fontname='hei', fontfile=FONT, fontsize=9)
        pg_.insert_text((40, y + 22), '序号    名称', fontname='hei', fontfile=FONT, fontsize=8.5); pg_.insert_text((290, y + 22), '图纸', fontname='hei', fontfile=FONT, fontsize=8.5); pg_.insert_text((400, y + 22), '页', fontname='hei', fontfile=FONT, fontsize=8.5)
        for j, (p, nm, sub, pg) in enumerate(rows[k * PER:(k + 1) * PER]):
            x = 40 + (j // 38) * 400; yy = y + 38 + (j % 38) * 12.5
            pg_.insert_text((x, yy), '%-7s %s' % (p, nm[:20]), fontname='hei', fontfile=FONT, fontsize=8.5)
            pg_.insert_text((x + 250, yy), sub[:24], fontname='hei', fontfile=FONT, fontsize=8.5); pg_.insert_text((x + 360, yy), str(pg), fontname='hei', fontfile=FONT, fontsize=8.5)
    out.set_toc([[1, '目录', 1]] + toc)
    try:
        out.subset_fonts()                                            # 目录字体只嵌用到的字
    except Exception: pass
    dst = '%s/%s_全部图纸.pdf' % (D, code); out.save(dst + '.part', garbage=3, deflate=True); out.close(); os.replace(dst + '.part', dst)
    print('合并图纸', dst, '%d 份 %.1f MB' % (len(items), os.path.getsize(dst) / 1e6))
    return dst


if __name__ == '__main__':
    code = sys.argv[1]; out = build(code)
    try: pdf = merge_pdf(code)
    except Exception as e: pdf = None; print('合并图纸失败', repr(e)[:160])
    if '--install' in sys.argv:
        dst = '%s/web/d/%s' % (RKM, code)
        if os.path.isdir(dst):
            shutil.copy(out, dst)
            if pdf: shutil.copy(pdf, dst)
            print('已复制到网站', dst)
