"""生产 PDF 对应同名 1:1 制图 CAD。严禁混入下料文件夹。"""
from pathlib import Path
import hashlib, zipfile, tempfile, os
FOLDER = '06_制图CAD'
EXTRA = ('_展开_图.dxf','_孔位_图.dxf','_坐标_图.dxf')
_written = {}

def signed_copies(directory, group, hashes):
    """只登记签审清单中的直接复制件，先核归属和实际落盘指纹。"""
    rows = {f['f']:f for f in group['files']}
    for name,h in hashes.items():
        if not name.endswith('_图.dxf'): continue
        owner = next(name[:-len(s)] for s in EXTRA+('_图.dxf',) if name.endswith(s))
        file = Path(directory)/name
        if (owner not in rows or file.name!=name or file.is_symlink()
                or not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest()!=h):
            raise ValueError('签审附图归属或指纹不符 '+name)
        import dxf2007, ezdxf
        dxf2007.normalize_output(file)
        doc = ezdxf.readfile(file)
        # 仅清理签审毫米图的旧默认值，使用了倍率的实际标注继续拦截。
        if doc.units==4 and doc.header.get('$DIMLFAC')==100:
            if any(e.override().get('dimlfac',1)!=1 for e in doc.query('DIMENSION')):
                raise ValueError('签审图有非实长标注 '+name)
            before = dxf2007.fingerprint(doc)
            doc.header['$DIMLFAC'] = 1
            for style in doc.dimstyles:
                if style.dxf.dimlfac==100:
                    style.dxf.dimlfac = 1
            with tempfile.TemporaryDirectory(dir=file.parent) as td:
                tmp = Path(td)/name
                doc.saveas(tmp)
                if dxf2007.fingerprint(ezdxf.readfile(tmp))!=before:
                    raise ValueError('签审图转换后图元有变化 '+name)
                os.replace(tmp,file)
        row = rows[owner]
        actual = hashlib.sha256(file.read_bytes()).hexdigest()
        if not name.endswith(EXTRA):
            row['cadDigest'] = actual
            continue
        row['attachments'] = [a for a in row.get('attachments',[]) if a['name']!=name]
        row['attachments'].append(dict(owner=owner,name=name,sha256=actual,sourceDigest=h))

def generated(target):
    """制图成功时登记本次生成的附图，不能从旧目录反推归属。"""
    p = Path(target).absolute()
    if p.name.endswith(EXTRA):
        _written[p] = hashlib.sha256(p.read_bytes()).hexdigest()

def current(target):
    p = Path(target).absolute()
    return p in _written and p.is_file() and _written[p]==hashlib.sha256(p.read_bytes()).hexdigest()

def bind(directory, prod):
    directory = Path(directory).absolute()
    rows = {f['f']:f for g in prod.values() for f in g.get('files',[])}
    for p in list(_written):
        if p.parent != directory:
            continue
        digest = _written.pop(p)
        stem = next(p.name[:-len(s)] for s in EXTRA if p.name.endswith(s))
        if stem in rows and p.name[:-len('_图.dxf')] not in rows and p.is_file():
            f = rows[stem]
            f['attachments'] = [a for a in f.get('attachments',[]) if a['name']!=p.name]
            f['attachments'].append(dict(owner=stem,name=p.name,sha256=digest))

def registered(root, code, book, omitted=None):
    folder = Path(root)/'out/prod'/code
    pairs = linked_files(root, code, book)
    from import_check import nodes
    pdfs = {f['f']+'.pdf': folder/(f['f']+'.pdf') for n in nodes(book['tree'])
            for f in (n.get('prod') or {}).get('files',[])}
    for p in sorted(folder.iterdir() if folder.is_dir() else []):
        if p.name.lower().endswith(('.pdf','_图.dxf')) and p.name not in pairs and p.name not in pdfs:
            print('未登记，不入包', p.name)
            if omitted is not None:
                omitted.append('生产图纸/'+p.name)
    return pdfs, pairs

def linked_files(root, code, book):
    directory = Path(root)/'out/prod'/code
    files = {}
    extras = {}
    missing = []
    stack = [book['tree']]
    while stack:
        node = stack.pop()
        stack.extend(node.get('kids') or [])
        for f in (node.get('prod') or {}).get('files', []):
            stem = f['f']
            name = stem+'_图.dxf'
            path = directory/name
            if not stem or Path(stem).name!=stem or '\\' in stem or name in files:
                raise ValueError('生产图重名或名称异常 '+stem)
            if not f.get('cad') or not (directory/(stem+'.pdf')).is_file() or not path.is_file():
                missing.append(stem)
                continue
            if (node.get('blockCut') or node.get('releaseExcluded')) and not f.get('cadDigest'):
                raise ValueError('停发件的制图 CAD 没有登记指纹，不能确认是不是旧图 '+stem)
            if f.get('cadDigest') and hashlib.sha256(path.read_bytes()).hexdigest()!=f['cadDigest']:
                raise ValueError('制图 CAD 版本不符 '+stem)
            pdf = directory/(stem+'.pdf')
            if path.is_symlink() or pdf.is_symlink() or (f.get('pdfDigest') and hashlib.sha256(pdf.read_bytes()).hexdigest()!=f['pdfDigest']):
                raise ValueError('生产图归属或指纹不符 '+stem)
            files[name] = path
            if node.get('blockCut') or node.get('releaseExcluded'):
                continue
            for entry in f.get('attachments',[]):
                extra = entry.get('name')
                if entry.get('owner')!=stem or extra not in [stem+s for s in EXTRA] or extra in extras:
                    raise ValueError('附图归属不符或重复 '+stem)
                target = directory/extra
                if target.is_symlink() or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=entry.get('sha256'):
                    raise ValueError('附图缺失或指纹不符 '+extra)
                extras[extra] = target
    if missing:
        raise ValueError('%d 张生产图缺 PDF 或制图 CAD，多为只有外形、孔位待按原图补的件：%s' % (len(missing),'、'.join(sorted(missing))))
    files.update(extras)
    return files

def package(files, destination):
    if not files:
        return
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        target = Path(tmp)/destination.name
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
            for n, p in sorted(files.items()):
                z.write(p,n)
        with zipfile.ZipFile(target) as z:
            if (z.testzip() or len(z.namelist())!=len(files) or set(z.namelist())!=set(files)
                    or any(hashlib.sha256(z.read(n)).digest()!=hashlib.sha256(f.read_bytes()).digest()
                           for n,f in files.items())):
                raise ValueError('制图包异常')
        os.replace(target,destination)




def web_archive_parts(archive, dest):
    # Reuse the site's sequential verified downloader for large archives.
    import json
    archive, dest = Path(archive), Path(dest)
    h = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        files = []
        with archive.open('rb') as src:
            while True:
                block = src.read(8*1024*1024)
                if not block:
                    break
                h.update(block)
                path = Path(tmp)/('archive%d.bin'%len(files))
                path.write_bytes(block)
                files.append(path)
        manifest = Path(tmp)/'archives.json'
        manifest.write_text(json.dumps(dict(n=len(files),size=archive.stat().st_size,sha=h.hexdigest())),encoding='utf-8')
        for f in files+[manifest]:
            os.replace(f,dest/f.name)
