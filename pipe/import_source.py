"""导入端共用的只读识别和输入校验。拒绝按目录顺序猜版本。"""
import math
import re
import shutil
import stat
import zipfile
from collections import Counter
from pathlib import Path

import site_rules

ERP = {'层次', '物料代码', '物料名称', '件数'}
PL = {'Level', 'Find No.', 'Item Id', 'Quantity'}
FAMILIES = ('空冷器', '冷却器', '进风罩')
# 见 knowledge/products/groups-zh.md。同为 Cooling unit，实际分组不同。
GROUPS = {c: site_rules.rule(c, 'family') for f in FAMILIES for c in site_rules.codes('family', f)}
DRAWING = re.compile(r'^([A-Z0-9]+?)A_(\d+)_([A-Z]{2})\.(pdf|tiff?)$', re.I)
PL_FILE = re.compile(r'^([A-Z0-9]+)-PL-[^.]+\.xlsx?$', re.I)
BOOM_FILE = re.compile(r'物料(?:明细表|BOM).*\.(?:pdf|xlsx)$', re.I)


def text(x):
    if x is None:
        return ''
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x).strip()


def component(value, label):
    value = text(value)
    if not value or len(value) > 125 or value in ('.', '..') or re.search(r'[\\/\x00-\x1f]', value):
        raise ValueError('%s为空或含非法路径字符' % label)
    return value


def positive(x, label):
    try:
        n = float(x)
        if math.isfinite(n) and n > 0:
            return n
    except (TypeError, ValueError):
        pass
    raise ValueError('%s必须是正数，实际为「%s」' % (label, text(x)[:40] or '空白'))


def files(folder):
    for p in sorted(Path(folder).rglob('*')):
        if p.is_symlink() or any(x.startswith(('.', '~$', '__MACOSX')) for x in p.relative_to(folder).parts):
            continue
        if p.is_file() and p.name.lower() != 'thumbs.db':
            yield p


def unzip(src):
    """只展开到这个任务的资料区。保留原包，不覆盖同名资料。"""
    total = count = 0
    for z in list(files(src)):
        if z.suffix.lower() != '.zip':
            continue
        dest = z.with_suffix('')
        try:
            with zipfile.ZipFile(z) as archive:
                for entry in archive.infolist():
                    name = entry.filename
                    if not entry.flag_bits & 0x800:
                        try:
                            name = name.encode('cp437').decode('gbk')
                        except UnicodeError:
                            pass
                    name = name.replace('\\', '/')
                    parts = name.split('/')
                    if '..' in parts or name.startswith('/') or re.match('^[A-Za-z]:', name) or stat.S_ISLNK(entry.external_attr >> 16):
                        raise ValueError('压缩包包含不安全的路径或链接，请重新打包')
                    if entry.is_dir() or any(x.startswith(('.', '__MACOSX', '~$')) for x in parts):
                        continue
                    target = dest/name
                    if not target.resolve().is_relative_to(Path(src).resolve()):
                        raise ValueError('压缩包路径越界')
                    count += 1
                    total += entry.file_size
                    if count > 20000 or total > 4 * 1024**3:
                        raise ValueError('单批解压超过 2 万份文件或 4 GB，请拆分资料')
                    if entry.flag_bits & 1:
                        raise ValueError('加密 ZIP 无法识别，请先解压')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists():
                        # 工厂常同时提供解压目录和对应 ZIP。只合并内容一致的文件。
                        with archive.open(entry) as a, target.open('rb') as b:
                            if any(x != y for x,y in _chunks(a,b)):
                                raise ValueError('同名文件内容不同：'+target.name+'，请只保留本批版本')
                        continue
                    with archive.open(entry) as a, target.open('xb') as b:
                        shutil.copyfileobj(a, b)
        except zipfile.BadZipFile as exc:
            raise ValueError(z.name+' 损坏，无法解压') from exc
    return count


def _chunks(a, b):
    while True:
        x, y = a.read(1024*1024), b.read(1024*1024)
        if not x and not y:
            break
        yield x, y


def tables(path):
    """两种表格统一为行数组。限制空白格式区，数值单元格不转科学计数法。"""
    if Path(path).suffix.lower() == '.xls':
        import xlrd
        book = xlrd.open_workbook(str(path), on_demand=True)
        try:
            for s in book.sheets():
                if s.nrows * s.ncols > 2000000:
                    raise ValueError('工作表过大，请清除多余的空行列')
                yield s.name, [s.row_values(i) for i in range(s.nrows)]
        finally:
            book.release_resources()
    else:
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in book.worksheets:
                if (sheet.max_row or 1)*(sheet.max_column or 1) > 2000000:
                    raise ValueError('工作表过大，请清除多余的空行列')
                rows = []
                for row in sheet.iter_rows(values_only=True):
                    if (len(rows)+1)*max(1,len(row)) > 2000000:
                        raise ValueError('工作表过大，请拆分')
                    rows.append(list(row))
                yield sheet.title, rows
        finally:
            book.close()


def headers(rows, keys):
    return next((i for i, row in enumerate(rows[:40]) if keys <= set(map(text, row))), None)


def table(path, keys):
    try:
        sheets = list(tables(path))
    except Exception as exc:
        raise ValueError('无法读取 '+Path(path).name+'，请检查格式、加密和空白行列') from exc
    found = [(sheet, rows, headers(rows, keys)) for sheet,rows in sheets if headers(rows, keys) is not None]
    if not found:
        raise ValueError(Path(path).name+' 未找到表头：'+'、'.join(sorted(keys)))
    if len(found) > 1:
        raise ValueError('存在多张候选 BOM，请只保留本批工作表：'+'、'.join(f[0] for f in found))
    title, rows, h = found[0]
    names = [text(x) for x in rows[h]]
    if any(names.count(k) > 1 for k in keys):
        raise ValueError(title+' 表头重复，请核对列名')
    return rows, h, [r for t,r in sheets if t != title]


def erp_boms(folder):
    candidates = []
    failed = []
    for f in files(folder):
        if f.suffix.lower() not in ('.xls', '.xlsx'):
            continue
        try:
            for name, rows in tables(f):
                h = headers(rows, {'层次','物料代码'})
                if h is not None:
                    candidates.append((str(f), h))
                    break
        except Exception:
            failed.append(f.name)
    if failed:
        raise ValueError('无法读取表格，请检查文件格式或加密：'+'、'.join(failed[:4]))
    return candidates


def family(code, name, requested=''):
    known = GROUPS.get(code) or ('进风罩' if re.match('Air inlet cowl',name,re.I) else '')
    if requested and (requested not in FAMILIES or known and requested != known):
        raise ValueError('产品分组与已确认的项目不一致，请核对项目代号和产品组')
    if not known and not requested and re.match('Cooling unit', name, re.I):
        raise ValueError('Cooling unit 可指空冷器或冷却器，请在产品分组中选定，避免套错工艺')
    return known or requested


def choose_pl(src, code=None):
    options = [p for p in files(src) if PL_FILE.match(p.name)]
    if len(options) != 1:
        raise ValueError('请保留一份本批次的 -PL- 物料表，找到 %d 份：%s' %
                         (len(options), '、'.join(p.name for p in options[:4])))
    p = options[0]
    found = PL_FILE.match(p.name)[1].upper()
    if code and found != code:
        raise ValueError('项目代号 %s 与 PL 文件 %s 不一致' % (code, p.name))
    return p, found


def select_drawings(src):
    by_no = {}
    for path in files(src):
        m = DRAWING.match(path.name)
        if not m:
            continue
        no = m[1].upper()
        if no in by_no and path.read_bytes() != by_no[no].read_bytes():
            raise ValueError('同一图号有多份图纸：%s、%s，请核定版次或合并分页' % (by_no[no].name,path.name))
        by_no[no] = path
    return by_no


def choose_step(src, code):
    models = [p for p in files(src) if p.suffix.lower() in ('.stp','.step')]
    main = [p for p in models if re.match(re.escape(code)+r'(?:$|[-_ .]|A_)',p.stem,re.I)]
    if len(models)>1 and len(main) != 1:
        raise ValueError('发现多份 STEP，无法唯一定位总装。请将本批整机命名为 '+code+'.step，旧版移出本批')
    return (main or models or [None])[0]


def describe(src):
    names = list(files(src))
    types = Counter(p.suffix.lower() for p in names)
    return {'表格': types['.xls']+types['.xlsx'], 'PDF/TIF': sum(types[e] for e in ('.pdf','.tif','.tiff')),
            'DWG':types['.dwg'], 'DXF':types['.dxf'], 'STEP':types['.step']+types['.stp']}
