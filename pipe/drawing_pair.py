"""生产 PDF 对应同名 1:1 制图 CAD。严禁混入下料文件夹。"""
from pathlib import Path
import hashlib, zipfile, tempfile, os
FOLDER = '06_制图CAD'
def linked_files(root, code, book):
    directory = Path(root)/'out/prod'/code
    files = {}
    stems = []
    missing = []
    stack = [book['tree']]
    while stack:
        node = stack.pop()
        stack.extend(node.get('kids') or [])
        for f in (node.get('prod') or {}).get('files', []):
            stem = f['f']
            name = stem+'_图.dxf'
            path = directory/name
            if not stem or Path(stem).name!=stem or name in files:
                raise ValueError('生产图重名或名称异常 '+stem)
            if not f.get('cad') or not (directory/(stem+'.pdf')).is_file() or not path.is_file():
                missing.append(stem)
                continue
            if (node.get('blockCut') or node.get('releaseExcluded')) and not f.get('cadDigest'):
                raise ValueError('停发件的制图 CAD 没有登记指纹，不能确认是不是旧图 '+stem)
            if f.get('cadDigest') and hashlib.sha256(path.read_bytes()).hexdigest()!=f['cadDigest']:
                raise ValueError('制图 CAD 版本不符 '+stem)
            files[name] = path
            if not (node.get('blockCut') or node.get('releaseExcluded')):      # 停发件只收登记过指纹的主图
                stems.append((stem,f.get('developed') is not False))
    if missing:
        raise ValueError('%d 张生产图缺 PDF 或制图 CAD，多为只有外形、孔位待按原图补的件：%s' % (len(missing),'、'.join(sorted(missing))))
    # 附图可以同时单独列成一张（孔位图），是同一个文件，不算重名。
    for stem,developed in stems:
        for suffix in ('_展开_图.dxf','_孔位_图.dxf') if developed else ('_孔位_图.dxf',):
            extra = directory/(stem+suffix)
            if extra.is_file():
                files.setdefault(extra.name,extra)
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
            if z.testzip() or set(z.namelist())!=set(files):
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
