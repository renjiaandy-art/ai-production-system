"""本厂专用规则的唯一入口。公开代码不写任何客户、项目代号或审定数值。

私有内容放在 projects/_cfg（不入库）：
  site.json              {"projects": {"代号": {"family": "空冷器", "drawing_grade": true, ...}}}
  patches/site_hooks.py  可选。按名字提供函数，处理个别项目已签审的特例
登记索引在 projects/site-requirements.json。登记项目缺配置停在复核区。
"""
import importlib
import hashlib
import json
import os
import sys
from pathlib import Path

CFG = Path(os.environ.get('RK_SITE_CFG') or Path(__file__).resolve().parents[1]/'projects/_cfg')


def _projects():
    f = CFG/'site.json'
    return json.loads(f.read_text(encoding='utf8')).get('projects', {}) if f.is_file() else {}


def rule(code, key, default=None):
    """项目级开关。code 可以是项目代号，也可以是以“代号-”开头的零件编号或文件名。"""
    rows = _projects()
    name = str(code or '')
    row = rows.get(name) or rows.get(name.split('-', 1)[0]) or {}
    return row.get(key, default)


def setting(key, default=None):
    """本机设置，写在 site.json 顶层，例如历史图库位置。"""
    f = CFG/'site.json'
    return json.loads(f.read_text(encoding='utf8')).get(key, default) if f.is_file() else default


def library():
    """历史图库目录：环境变量 SX_LIB 优先，其次本机设置。"""
    return os.environ.get('SX_LIB') or os.path.expanduser(setting('drawing_library', '~/drawing-library'))


def codes(key, value=True):
    return tuple(c for c, row in _projects().items() if row.get(key) == value)


def _hooks():
    folder = CFG/'patches'
    if not (folder/'site_hooks.py').is_file():
        return None
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    return importlib.import_module('site_hooks')


def hook(name, *args, default=None, **kw):
    """调用私有特例。没有对应函数时返回 default，特例自身出错照常抛出，不得静默跳过。"""
    module = _hooks()
    fn = getattr(module, name, None) if module else None
    return default if fn is None else fn(*args, **kw)


def data(name, default=None):
    f = CFG/name
    return json.loads(f.read_text(encoding='utf8')) if f.is_file() else default


class ReviewRequired(ValueError):
    """签审资料失配，须留在复核区。"""


def verify(code, root=None, tree=None, *, inputs_only=False):
    """独立于配置目录的项目索引。核定清单、脚本和当前批次的签审输入。"""
    index = CFG.parent/'site-requirements.json'
    label = str(code)+' 专用规则待复核：'
    try:
        registry = json.loads(index.read_text(encoding='utf8')) if index.exists() else {}
        expected = registry.get(code)
        config = _projects().get(code, {})
        manifest = CFG/'approved'/(code+'.json')
        if not expected and not config.get('requires_manifest') and not manifest.exists():
            return {}
        def check(ok, field):
            if not ok:
                raise ReviewRequired(label+field)
        def match(folder, rel, h):
            path = folder/rel
            check(path.is_file() and path.resolve().is_relative_to(folder.resolve()), '缺少 '+rel)
            check(hashlib.sha256(path.read_bytes()).hexdigest()==h, '文件指纹不符 '+rel)
        check(expected and config.get('requires_manifest'), '缺项目登记或项目配置')
        match(CFG, 'approved/'+code+'.json', expected)
        spec = json.loads(manifest.read_bytes())
        check(spec['code']==code and config==spec['options'], '项目或开关不符')
        for rel, h in spec['rules'].items():
            match(CFG, rel, h)
        if root is None:
            return spec
        root = Path(root)
        for rel, h in spec['approved'].items():
            match(root, rel, h)
        if not inputs_only:
            for rel, h in spec.get('drawings',{}).items():
                match(root,rel,h)
        if spec.get('process'):
            process = json.loads((root/'process.json').read_bytes())
            check(hashlib.sha256(json.dumps(process,sort_keys=True).encode()).hexdigest()
                  in spec['process'], '工艺修订文件不符')
        if spec['parts'] and not inputs_only:
            if tree is None:
                tree = json.loads((root/'work'/(code+'.json')).read_bytes())['root']
            todo, seen = [tree], set()
            while todo:
                node = todo.pop()
                todo.extend(node.get('kids', []))
                key = node.get('path')
                if key in spec['parts']:
                    check(key not in seen and all(node.get(f)==v for f,v in spec['parts'][key].items()),
                          '件 '+key+' 图号、版次、数量或规格不符')
                    seen.add(key)
            check(seen==set(spec['parts']), '缺签审件 '+','.join(sorted(set(spec['parts'])-seen)))
        return spec
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        if isinstance(exc, ReviewRequired):
            raise
        raise ReviewRequired(label+str(exc)) from exc


def strip_rows(spec):
    return {**spec.get('strips',{}), **spec.get('rectangles',{})}


def sheet_rows(spec):
    return {**strip_rows(spec), **spec.get('plates',{})}


def cut_name(spec, stem, default, qty):
    """按本批下料登记命名，保留原图号。独立于图形的选取。"""
    row = spec.get('cut_names', {}).get(stem)
    if row is None:
        return default
    name = row['name']
    if (not row.get('basis') or row['qty'] != qty or not name.lower().endswith('.dxf')
            or Path(name).name != name or '\\' in name):
        raise ReviewRequired('下料文件名或数量未核准 '+stem)
    return name


def verify_book(code, root, book):
    """最终生产目录也要有全部签审孔标，防止删掉登记行后漏检。"""
    spec = verify(code, root)
    if not spec:
        return
    from cut_output import _files
    from hole_marks import required
    if spec.get('marked_plates'):
        from marked_plate import check_book
        check_book(root, code, book, spec['marked_plates'])
    if book.get('cutRelease') and book['cutRelease'].get('revision') != spec.get('revision'):
        raise ReviewRequired('专用规则待复核：下发版次变化 '+code)
    if spec.get('process'):
        import sx_blank
        process = json.loads((Path(root)/'process.json').read_bytes())
        sx_blank.check_book(process,book)
    if spec.get('pending_cuts') and not book.get('cutRelease'):
        raise ReviewRequired('待签认工艺及孔位 '+', '.join(spec['pending_cuts']))
    for stem, row in spec.get('cut_names', {}).items():
        hits = [(n,f) for n,f in _files(book['tree']) if f['f']==stem
                and not (n.get('blockCut') or n.get('releaseExcluded'))]
        if len(hits) != 1:
            raise ReviewRequired('缺少或重复登记工艺下料图 '+stem)
        n,f = hits[0]
        if ((f.get('releaseName') or f.get('cutName')) != cut_name(spec,stem,None,f['qty'])
                or (row.get('route') and (n.get('rt') or [])[:1]!=[row['route']])):
            raise ReviewRequired('下料文件名或工艺不符 '+stem)
    for stem, row in sheet_rows(spec).items():
        if row.get('cut'):
            cut = Path(root)/'out/prod'/code/(stem+'.dxf')
            if not cut.is_file() or hashlib.sha256(cut.read_bytes()).hexdigest()!=row['cut']:
                raise ReviewRequired('专用规则待复核：签审轮廓或孔位不符 '+stem)
        for suffix, field in (('.pdf','pdf'),('_图.dxf','cad')):
            target = Path(root)/'out/prod'/code/(stem+suffix)
            if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=row[field]:
                raise ReviewRequired('专用规则待复核：签审钻孔面图纸失配 '+target.name)
        matches = [f for n,f in _files(book['tree']) if f['f']==stem
                   and not (n.get('blockCut') or n.get('releaseExcluded'))]
        if row.get('noCut'):
            from import_check import nodes
            entries = [f for n in nodes(book['tree']) for f in (n.get('prod') or {}).get('files',[])
                       if f['f']==stem]
            if (matches or len(entries)!=1 or entries[0].get('cut') or not entries[0].get('nodxf')
                    or entries[0].get('qty')!=row['qty']):
                raise ReviewRequired('专用规则待复核：本批不下料件登记不符 '+stem)
            continue
        plan = required(stem)
        marked = stem in spec.get('strips',{})
        if (bool(plan)!=marked or len(matches)!=1 or matches[0].get('marks')!=(plan['centers'] if marked else None)
                or matches[0].get('qty')!=row['qty'] or matches[0].get('cutSize')!=row['size']):
            raise ReviewRequired('专用规则待复核：钢带孔标、尺寸或用量不符 '+stem)
