"""核对已下发项目的下料图、生产 PDF、单张入口、标注图与独立下料包。"""
import hashlib
import json
from pathlib import Path
import zipfile


def digest(path):
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
        return h.hexdigest()


def require(ok, name):
    if not ok:
        raise ValueError('与本批下发清单不符，请先核对并重新出包 ' + str(name))


def checked_release(root, code, live, book):
    root, live = Path(root), Path(live)
    manifest = live / 'cut-release.json'
    if not manifest.exists() and 'cutRelease' not in book:
        return None
    data = json.loads(manifest.read_text(encoding='utf8'))
    revision = data.pop('revision')
    require(hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16] == revision, manifest)
    require(data['code'] == book['code'] == code and data['version'] == 'AC1021' and
            data['units'] == 'mm' and data['scale'] == 1 and data['files'], code)
    require(book.get('cutRelease') == dict(revision=revision, count=len(data['files']), units='mm', scale=1), 'book.json')
    cad = data.get('cad', {})
    reference = data.get('reference', {})
    require(not reference or (cad and all(Path(n).name==n and n.endswith('_图.dxf') for n in reference)), '外购参考')
    cuts, singles, links = {}, {}, {}
    for row in data['files']:
        name, stem = row['name'], row['stem']
        require(Path(name).name == name and Path(stem).name == stem and name.lower().endswith('.dxf'), name)
        require(name not in cuts and stem not in links and row['qty'] > 0, name)
        cuts[name] = singles[stem + '.dxf'] = row['hash']
        links[stem] = (row['hash'], name, row['qty'], [row['w'], row['l']])
    marked = {row['stem']:row['marks'] for row in data['files'] if row.get('marks')}
    linked, pdfs, stack = {}, set(), [book['tree']]
    while stack:
        node = stack.pop()
        stack.extend(node.get('kids') or [])
        for f in (node.get('prod') or {}).get('files', []):
            stem = f['f']
            require(bool(f.get('cad')) == (stem+'_图.dxf' in cad) and
                    (not cad or f.get('cadDigest') == cad.get(stem+'_图.dxf')) and
                    marked.get(stem)==f.get('marks') and not f.get('developed') and bool(f.get('cut')) != bool(f.get('nodxf')), stem)
            pdfs.add(stem + '.pdf')
            if f.get('cut'):
                require(not node.get('releaseExcluded') and stem not in linked, stem)
                linked[stem] = (f['cutHash'], f['releaseName'], f['qty'], f['cutSize'])
    require(links == linked and set(data['pdf']) == pdfs, 'BOM 关联')
    if cad:
        require(set(cad) == {n[:-4]+'_图.dxf' for n in pdfs} and not set(cad)&set(singles), '标注图覆盖')
    for folder, expected in [(root/'out/dxf', cuts), (root/'out/prod'/code, {**singles,**cad})]:
        actual = {str(f.relative_to(folder)):digest(f) for f in folder.rglob('*')
                  if f.is_file() and f.suffix.lower() in ('.dxf', '.dwg', '.bak')}
        require(actual == expected, folder)
    from cut_scale import check_cut_scale
    for row in data['files']:
        check_cut_scale(root/'out/dxf'/row['name'], row)
    for name, value in data['pdf'].items():
        require(Path(name).name == name and digest(root/'out/prod'/code/name) == value, name)
    products = {code + s for s in ('_全部图纸.pdf','_下料图DXF.zip','_全部资料.zip')}
    if cad:
        products.add(code+'_制图CAD.zip')
    require(set(data['exports']) == products, '导出文件')
    for name, value in data['exports'].items():
        path = live / name
        require(digest(path) == value, name)
        if name.endswith('.zip'):
            prefix = code + '/02_下料图DXF/' if name.endswith('_全部资料.zip') else ''
            with zipfile.ZipFile(path) as z:
                members = [item for item in z.namelist() if item.lower().endswith(('.dxf','.dwg','.bak','.zip'))]
                if prefix:
                    expected = {prefix+n:h for n,h in cuts.items()}
                    expected.update({code+'/06_制图CAD/'+n:h for n,h in cad.items()})
                    expected.update({code+'/00_外购参考/'+n:h for n,h in reference.items()})
                    if cad:
                        for n,h in data['pdf'].items():
                            require(hashlib.sha256(z.read(code+'/01_生产图纸/'+n)).hexdigest()==h, n)
                else:
                    expected = cad if name.endswith('_制图CAD.zip') else cuts
                    require({x.filename for x in z.infolist() if not x.is_dir()}==set(expected), name)
                require(len(members) == len(expected) and set(members) == set(expected), name)
                for n, sha in expected.items():
                    require(hashlib.sha256(z.read(n)).hexdigest() == sha, n)
    return revision


def checked_export(root, code, live, book, suffix):
    if checked_release(root, code, live, book):
        return str(Path(live) / (code + suffix))
    return None
