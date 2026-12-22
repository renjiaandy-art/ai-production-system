"""AI生产系统 · 一键导出：把一个项目的全部资料打成一个 zip（RJ 12-08）
用法: python3 export_all.py <项目代号> [--install]
另出 <代号>_全部图纸.pdf：全部生产图纸按 BOM 顺序合并成一个 PDF(首页目录 + 书签，RJ 12-09)
内容：
  00_客户原图/      projects/_src/<含代号的目录> 里的原图(PDF/TIF/STEP/XLS)，附加图等
  01_生产图纸/      out/prod/<代号>/ 的 PDF(零件图、焊接图、拆分图)
  02_下料图DXF/     out/dxf/*.DXF(激光/冲床直接用)
  03_BOM/           BOM Excel(带核对栏)、黑湖层级 BOM
  04_工艺路线.xlsx  每个零件/部件的工艺路线和每道工序说明
  05_核对问题清单.xlsx  系统核对出的待确认问题
  说明.txt
输出到 projects/<代号>/mes/web/d/<代号>/<代号>_全部资料.zip；--install 同时复制到网站 web/d/<代号>/
"""
import os, sys, json, glob, zipfile, shutil, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import site_rules, drawing_pair, recheck
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE)


def routes_xlsx(book, path):
    from hh_quality import label
    import openpyxl
    from openpyxl.styles import Font, Alignment
    TR = book.get('trades') or {}
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = '工艺路线'
    ws.append(['序号', '名称', '图号', '总数量', '工艺路线', '工序说明', '备注'])
    def walk(n, depth=0):
        rt = n.get('rt') or []
        ro = n.get('ro') or {}
        ops = '\n'.join('%s：%s' % (label(k,TR), ro[k]) for k in rt if ro.get(k))
        ws.append([n.get('p', ''), ('  ' * depth) + (n.get('n') or ''), n.get('no') or '', n.get('tq') or n.get('q') or '',
                   ' → '.join(label(k,TR) for k in rt), ops, (n.get('rw') or '')[:400]])
        for k in n.get('kids', []): walk(k, depth + 1)
    walk(book['tree'])
    for c, w in zip('ABCDEFG', (8, 34, 26, 8, 60, 80, 60)): ws.column_dimensions[c].width = w
    for c in ws[1]: c.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.alignment = Alignment(wrap_text=True, vertical='top')
    wb.save(path)


def _export_issues(stage, live, code, omitted):
    """只刷新本次导出的自动提示，保留原有问题及其编号。"""
    import hashlib
    source = Path(live)/'issues.json'
    data = json.loads(source.read_bytes()) if source.exists() else []
    items = data if isinstance(data,list) else data.setdefault('items' if 'issues' not in data else 'issues',[])
    rows = [item for item in items if item.get('src')!='导出登记核对']
    for name in sorted(set(omitted)):
        key = hashlib.sha256((code+'|unregistered|'+name).encode()).hexdigest()[:16]
        rows.append(dict(id=key,type='图纸/BOM待确认',title='未登记，不入包 · '+name,
                         text='已保留原文件，请核对归属和版本。文件名为 '+name,
                         no='',paths=[],src='导出登记核对'))
    if rows!=items:
        items[:]=rows
        (stage/'issues.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')))
    return rows


def issues_xlsx(R, code, path, items=None):
    import openpyxl
    from openpyxl.styles import Font, Alignment
    if items is None:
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


def _originals(root, code, book, omitted=None):
    """原图目录也可能有旧版。按本批明细所指原件的内容识别改过名的 PDF。"""
    from cut_output import digest
    from import_check import nodes
    import re
    folder = Path(root)/'out/drawing'/code
    names = {n[key] for n in nodes(book['tree']) for key in ('dw','dwr') if n.get(key)}
    approved = {digest(folder/(name+'.pdf')) for name in names
                if Path(name).name==name and (folder/(name+'.pdf')).is_file()
                and not (folder/(name+'.pdf')).is_symlink()}
    extras = {}
    for entry in book.get('sourceAttachments',[]):
        name = entry['name']
        if entry.get('owner')!=code or Path(name).name!=name or name in extras:
            raise ValueError('原始附图归属不符 '+name)
        extras[name] = entry['sha256']
    for sd in sorted((Path(RKM)/'projects/_src').glob('*')):
        if sd.is_symlink() or not sd.is_dir() or not re.search(r'(?<![A-Za-z0-9])'+re.escape(code)+r'(?![A-Za-z0-9])',sd.name):
            continue
        for f in sorted(sd.rglob('*')):
            if not f.is_file() or f.is_symlink() or f.name.startswith('.'):
                continue
            if f.name in extras:
                if digest(f)!=extras.pop(f.name):
                    raise ValueError('原始附图指纹不符 '+f.name)
            elif f.name.lower().endswith(('.pdf','_图.dxf')):
                h = digest(f)
                if f.suffix.lower()!='.pdf' or h not in approved:
                    print('未登记，不入包',f.name)
                    if omitted is not None:
                        omitted.append('客户原图/'+str(f.relative_to(sd.parent)))
                    continue
                approved.remove(h)
            yield str(f), str(f.relative_to(sd.parent))
    if extras:
        raise ValueError('缺原始附图 '+'、'.join(sorted(extras)))


def build(code):
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code)
    site_rules.verify(code, R)
    # 新生成的图先登记配套 CAD，再核对打包。已发布版本由 link_drawings 自行跳过。
    from import_check import link_drawings
    link_drawings(R, code)
    with open(D + '/book.json') as stream:
        book = json.load(stream)
    name = book.get('name') or code
    from hh_quality import check_export
    if book.get("cutRelease") or glob.glob(D + "/*BOM*.xlsx"):
        check_export(D,code,archive=bool(book.get("cutRelease")))
    from cut_release import checked_export
    site_rules.verify_book(code, R, book)
    omitted = []
    registered = drawing_pair.registered(R,code,book,omitted)
    released = checked_export(R, code, D, book, '_全部资料.zip')
    prod = Path(R)/'out/prod'/code
    if released:
        recheck.validate(released,book,prod,registered)
        return released
    # 三个包全部核对完才替换，回读失败不影响上一版。
    with TemporaryDirectory(dir=R) as td:
        stage = Path(td)
        out = _assemble(code, R, D, book, name, registered, stage, omitted)
        recheck.validate(out,book,prod,registered)
        for suffix in ('_下料图DXF.zip','_制图CAD.zip'):
            if (Path(D)/(code+suffix)).exists() and not (stage/(code+suffix)).exists():
                raise ValueError('发现旧包，须复核 '+code+suffix)
        for f in sorted(stage.glob('*.zip'),key=lambda f:f==out):
            os.replace(f, Path(D)/f.name)
        if (stage/'issues.json').exists():
            os.replace(stage/'issues.json',Path(D)/'issues.json')
        out = str(Path(D)/out.name)
    if (book.get('cadSet') or {}).get('archiveParts'):
        drawing_pair.web_archive_parts(out,Path(D))
    print("回读通过，导出", out)
    return out


def _assemble(code, R, D, book, name, registered, stage, omitted):
    from cut_output import pack_cuts, _check_zip
    pdfs, pairs = registered
    cuts = pack_cuts(R,code,stage,book)
    drawing_pair.package(pairs,stage/(code+'_制图CAD.zip'))
    out = stage/(code+'_全部资料.zip')
    tdir = str(stage/'tables')
    os.makedirs(tdir)
    n = {}
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        def add(src, arc, key):
            dest = '%s/%s' % (code, arc)
            if src.lower().endswith('.dxf') and key == '原图':
                from dxf2007 import copy_dxf
                with TemporaryDirectory(dir=tdir) as tmpdir:
                    output = os.path.join(tmpdir, os.path.basename(src))
                    copy_dxf(src, output)
                    z.write(output, dest)
            else:
                z.write(src, dest)
            n[key] = n.get(key, 0) + 1
        for f,relative in _originals(R,code,book,omitted):
            add(f, '00_客户原图/'+relative, '原图')
        for filename,path in sorted(pdfs.items()):
            add(str(path),'01_生产图纸/'+filename,'生产图纸')
        for filename,path in sorted(pairs.items()):
            add(str(path), drawing_pair.FOLDER+'/'+filename, '制图CAD')
        for filename in sorted(cuts):
            add(os.path.join(R,'out','dxf',filename), '02_下料图DXF/' + filename, '下料DXF')
        for f in sorted(glob.glob(D + '/*.xlsx')): add(f, '03_BOM/' + os.path.basename(f), 'BOM')
        try:
            routes_xlsx(book, tdir + '/工艺路线.xlsx'); add(tdir + '/工艺路线.xlsx', '04_工艺路线.xlsx', '工艺路线')
        except Exception as e: raise ValueError('工艺路线表未通过，整包未发布') from e
        issues = _export_issues(stage,D,code,omitted)
        if issues_xlsx(R, code, tdir + '/核对问题清单.xlsx',issues):
            add(tdir + '/核对问题清单.xlsx', '05_核对问题清单.xlsx', '核对问题')
        readme = ('%s  %s\n导出时间：%s\n\n' % (code, name, datetime.datetime.now().strftime('%Y-%m-%d %H:%M')) +
                  '00_客户原图      客户原图、附加图、BOM 表等原始资料（%d 个文件）\n' % n.get('原图', 0) +
                  '01_生产图纸      零件图、焊接图(含节点剖视)、拆分图，标注、放大详图和折弯说明见 PDF（%d 个）\n' % n.get('生产图纸', 0) +
                  '02_下料图DXF     按毫米 1:1 复核，未经工艺签审不得下发（%d 个）\n' % n.get('下料DXF', 0) +
                  '06_制图CAD        生产 PDF 配套 1:1 标注图，严禁导入切割\n' +
                  '03_BOM           BOM Excel（带核对栏）、黑湖层级 BOM（%d 个）\n' % n.get('BOM', 0) +
                  '04_工艺路线.xlsx  每个零件/部件的工艺路线和工序说明\n' +
                  ('05_核对问题清单.xlsx  系统核对出的待确认问题\n' if n.get('核对问题') else ''))
        if omitted:
            readme += '\n以下文件未登记，不入包，原件保留待核。\n'+'\n'.join(sorted(set(omitted)))+'\n'
        z.writestr('%s/说明.txt' % code, readme)
    _check_zip(out,cuts,code+'/02_下料图DXF/')
    return out

def merge_pdf(code):
    """全部生产图纸合并成一个 PDF(RJ 12-09)：按 BOM 顺序(部件焊接图在前、零件在后，拆分件跟在母件后)，首页目录 + PDF 书签"""
    import fitz
    R = '%s/projects/%s' % (RKM, code); D = '%s/mes/web/d/%s' % (R, code); P = '%s/out/prod/%s' % (R, code)
    with open(D + '/book.json') as stream:
        book = json.load(stream)
    name = book.get('name') or code
    from cut_release import checked_export
    site_rules.verify_book(code, R, book)
    drawing_pair.registered(R,code,book)
    released = checked_export(R, code, D, book, '_全部图纸.pdf')
    if released: return released
    items, seen = [], set()
    def walk(n):
        for fe in ((n.get('prod') or {}).get('files') or []):
            fp = '%s/%s.pdf' % (P, fe['f'])
            if fe['f'] not in seen and os.path.exists(fp):
                seen.add(fe['f']); items.append(((n.get('p') or ''), n.get('n') or '', fe['f'], fp))
        for k in n.get('kids', []): walk(k)
    walk(book['tree'])
    nprod = len(items)                                                  # 客户原图(RJ 12-09：图纸集要把原图也带进去)：主图(BOM 里的图号)在前，其余资料在后
    nos = []
    def wno(n):
        if n.get('no') and n['no'] not in nos: nos.append(n['no'])
        for k in n.get('kids', []): wno(k)
    wno(book['tree'])
    origs = [f for f,_ in _originals(R,code,book) if f.lower().endswith(('.pdf','.tif','.tiff','.png','.jpg','.jpeg'))]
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
    FONT = next((f for f in (HERE + '/simhei.ttf', '/System/Library/Fonts/STHeiti Medium.ttc') if os.path.isfile(f)), None)
    if not FONT: raise ValueError('缺中文字体，请把黑体字体文件放到 pipe/simhei.ttf')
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
            release = os.path.join(os.path.dirname(out), 'cut-release.json')
            if os.path.exists(os.path.join(dst, 'cut-release.json')) or os.path.exists(release):
                from cut_release import checked_release
                deployed = json.load(open(os.path.join(dst, 'book.json')))
                if checked_release(os.path.join(RKM,'projects',code), code, dst, deployed) != json.load(open(release))['revision']:
                    raise ValueError('生产版次已变，请同步更新单张图和导出包')
                print('本批导出包与网站一致，已核对')
                sys.exit(0)
            from pathlib import Path
            from cut_output import verify_exports
            staging = Path(out).parent
            verify_exports(Path(RKM)/'projects'/code, code, staging, json.loads((staging/'book.json').read_text()))
            cut = staging/(code+'_下料图DXF.zip')
            if not cut.exists() and (Path(dst)/cut.name).exists():
                raise ValueError('网站仍有原下料包，需核对本批下料范围')
            import tempfile
            with tempfile.TemporaryDirectory(dir=dst) as td:
                cad = staging/(code+'_制图CAD.zip')
                files=[Path(out)]+([cad] if cad.exists() else [])+([cut] if cut.exists() else [])+([Path(pdf)] if pdf else [])
                for src in files:
                    shutil.copy(src,td)
                for src in files:
                    os.replace(Path(td)/src.name, Path(dst)/src.name)
            if (json.loads((staging/'book.json').read_text()).get('cadSet') or {}).get('archiveParts'):
                from drawing_pair import web_archive_parts
                web_archive_parts(Path(dst)/Path(out).name,Path(dst))
            print('已复制到网站', dst)
