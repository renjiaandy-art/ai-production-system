"""标准件库 / 外购件库：1:1 模型存放（STEP + STL）。
- 常用国标紧固件（六角螺栓、螺母、平垫、弹垫、内六角螺钉）按国标尺寸表用脚本自动建模 → 新标准件自动入库，不花 token
- 其它标准件/外购件：先自动建"待建模"条目，帮手（或人工）上传模型后转正
- 网盘里帮手建好的模型：指定文件夹一键导入"""
import os, re, json, glob, time, shutil
from .util import DATA, WEBD, dpath, jload, jsave, log, now, safe_code

LIB = os.path.join(DATA, 'stdlib'); os.makedirs(LIB, exist_ok=True)
IDX = os.path.join(LIB, 'index.json')

# 国标尺寸表（mm）
HEX = {4: (7, 2.8, 3.2), 5: (8, 3.5, 4.7), 6: (10, 4, 5.2), 8: (13, 5.3, 6.8), 10: (16, 6.4, 8.4), 12: (18, 7.5, 10.8), 14: (21, 8.8, 12.8), 16: (24, 10, 14.8),
       18: (27, 11.5, 15.8), 20: (30, 12.5, 18), 22: (34, 14, 19.4), 24: (36, 15, 21.5), 27: (41, 17, 23.8), 30: (46, 18.7, 25.6), 36: (55, 22.5, 31)}   # s 对边, k 螺栓头高, m 螺母高
WASH = {4: (4.3, 9, 0.8), 5: (5.3, 10, 1), 6: (6.4, 12, 1.6), 8: (8.4, 16, 1.6), 10: (10.5, 20, 2), 12: (13, 24, 2.5), 14: (15, 28, 2.5), 16: (17, 30, 3),
        18: (19, 34, 3), 20: (21, 37, 3), 22: (23, 39, 3), 24: (25, 44, 4), 27: (28, 50, 4), 30: (31, 56, 4), 36: (37, 66, 5)}           # GB/T 97.1 d1 d2 h
SPRING = {4: (4.1, 1.1), 5: (5.1, 1.3), 6: (6.1, 1.6), 8: (8.1, 2.1), 10: (10.2, 2.6), 12: (12.2, 3.1), 14: (14.2, 3.6), 16: (16.2, 4.1), 18: (18.2, 4.5),
          20: (20.2, 5), 22: (22.5, 5.5), 24: (24.5, 6), 27: (27.5, 6.8), 30: (30.5, 7.5), 36: (36.5, 9)}                                  # GB/T 93 d1 s
SHCS = {4: (7, 3), 5: (8.5, 4), 6: (10, 5), 8: (13, 6), 10: (16, 8), 12: (18, 10), 14: (21, 12), 16: (24, 14), 20: (30, 17), 24: (36, 19), 30: (45, 22)}   # GB/T 70.1 dk s

TYPES = [('shcs', r'内六角.*(螺钉|螺栓)', 'GB/T 70.1'), ('spring', r'弹簧垫|弹垫', 'GB/T 93'), ('washer', r'垫圈|平垫|垫片', 'GB/T 97.1'),
         ('nut', r'螺母', 'GB/T 6170'), ('bolt', r'螺栓|外六角', 'GB/T 5782')]


def load():
    return jload(IDX, []) or []


def save(ix):
    jsave(IDX, ix)


def parse(name, spec=''):
    s = '%s %s' % (name or '', spec or '')
    t = next(((k, std) for k, pat, std in TYPES if re.search(pat, s)), None)
    m = re.search(r'M\s*(\d+)(?:\s*[×xX*]\s*(\d+))?', s)
    if not m and t and t[0] in ('washer', 'spring', 'nut'):
        m = re.search(r'(?<![\d.])(\d{1,2})\s*#|[Φφ∅Ø]\s*(\d{1,2})(?!\d)', s)          # 垫圈常写成 12# 或 Φ12
        if m:
            d = int(m.group(1) or m.group(2)); L = 0
            std = (re.search(r'GB/?T?\s*\d+(\.\d+)?', s) or [None])[0] or t[1]
            return {'type': t[0], 'd': d, 'L': L, 'std': std} if d in WASH else None
    if not t or not m:
        return None
    d = int(m.group(1)); L = int(m.group(2)) if m.group(2) else 0
    std = (re.search(r'GB/?T?\s*\d+(\.\d+)?', s) or [None])[0] or t[1]
    if t[0] == 'bolt' and re.search(r'全螺纹|5783', s):
        std = 'GB/T 5783'
    if t[0] in ('bolt', 'shcs') and not L:
        return None
    return {'type': t[0], 'd': d, 'L': L, 'std': std}


def key_of(p):
    return '%s_M%d%s' % (p['type'], p['d'], ('x%d' % p['L']) if p['L'] else '')


def gen(p, out):
    """按国标尺寸用 CadQuery 建模，导出 STEP + STL"""
    import cadquery as cq
    d, L = p['d'], p['L']; t = p['type']
    if t in ('bolt', 'nut') and d not in HEX or t == 'washer' and d not in WASH or t == 'spring' and d not in SPRING or t == 'shcs' and d not in SHCS:
        raise ValueError('尺寸表里没有 M%d' % d)
    if t == 'bolt':
        s, k, _ = HEX[d]
        head = cq.Workplane('XY').polygon(6, s / 0.866).extrude(k).edges('>Z').chamfer(min(1.0, k * 0.15))
        body = cq.Workplane('XY').circle(d / 2).extrude(-L)
        shp = head.union(body)
    elif t == 'nut':
        s, _, m = HEX[d]
        shp = cq.Workplane('XY').polygon(6, s / 0.866).extrude(m).faces('>Z').workplane().hole(d * 0.85)
    elif t == 'washer':
        d1, d2, h = WASH[d]; shp = cq.Workplane('XY').circle(d2 / 2).circle(d1 / 2).extrude(h)
    elif t == 'spring':
        d1, s = SPRING[d]; shp = cq.Workplane('XY').circle(d1 / 2 + s).circle(d1 / 2).extrude(s).cut(cq.Workplane('XY').center(d1 / 2 + s / 2, 0).rect(s * 1.4, 0.8).extrude(s))
    else:
        dk, s = SHCS[d]
        head = cq.Workplane('XY').circle(dk / 2).extrude(d).faces('>Z').workplane().polygon(6, s / 0.866).cutBlind(-d * 0.6)
        shp = head.union(cq.Workplane('XY').circle(d / 2).extrude(-L))
    os.makedirs(out, exist_ok=True)
    cq.exporters.export(shp, os.path.join(out, 'model.step'))
    cq.exporters.export(shp, os.path.join(out, 'mesh.stl'), tolerance=0.05, angularTolerance=0.2)


def scan_book(code, job=None):
    """扫项目 BOM 里的标准件/外购件：能参数化的自动建模入库，其它建"待建模"条目"""
    b = jload(os.path.join(WEBD, safe_code(code), 'book.json'))
    if not b:
        raise RuntimeError('没有项目 %s' % code)
    items = []

    def walk(o):
        if o.get('c') in ('std', 'buy') or o.get('k') in ('standard', 'purchased'):
            items.append(o)
        for k in o.get('kids') or []:
            walk(k)
    walk(b['tree'])
    from .partrefs import resolve
    ix = load(); by = {e['id']: e for e in ix}; made = todo = 0
    for i, o in enumerate(items):
        kind = 'std' if (o.get('c') == 'std' or o.get('k') == 'standard') else 'buy'
        ref = resolve(o, ix, LIB)
        # A coded variant must not silently fall back to another grade or standard.
        known = any(x.get('partNo') and x['partNo'] in (o.get('mc'), o.get('no'), o.get('material_code')) for x in ix)
        p = None if ref or known else parse(o.get('n'), o.get('sp'))
        if ref:
            eid = ref['id']
        elif p:
            eid = key_of(p)
        else:
            eid = kind + '_' + re.sub(r'[^\w一-鿿×*.-]+', '_', ('%s_%s' % (o.get('n', ''), o.get('sp', '')))).strip('_')[:60]
        e = by.get(eid)
        if not e:
            e = {'id': eid, 'kind': kind, 'name': o.get('n', ''), 'spec': o.get('sp', ''), 'std': p and p['std'] or '', 'status': 'todo', 'src': '', 'ts': now(), 'used': []}
            by[eid] = e; ix.append(e)
        u = '%s:%s' % (code, o.get('p'))
        if u not in e['used']:
            e['used'].append(u)
        if p and e['status'] != 'ok':
            try:
                gen(p, os.path.join(LIB, eid)); e.update(status='ok', src='脚本按%s自动建模' % p['std'], fmt='step', ts=now()); made += 1
            except Exception as ex:
                e['err'] = str(ex)[:200]; log('标准件建模失败 %s %s' % (eid, ex))
        if e['status'] != 'ok':
            todo += 1
        if job:
            job.sub(i + 1, len(items), '标准件/外购件 %d/%d' % (i + 1, len(items)))
    save(ix)
    return {'msg': '扫描 %d 项：自动建模入库 %d 个，待建模 %d 个' % (len(items), made, todo), 'made': made, 'todo': todo}


def put_file(eid, data, fmt, name='', spec='', kind='std', by='', src='上传'):
    """上传/导入模型（STEP/IGES 自动转 STL 供网页预览）"""
    fmt = fmt.lower().lstrip('.')
    if fmt not in ('step', 'stp', 'igs', 'iges', 'stl'):
        raise ValueError('只支持 STEP/IGES/STL')
    ix = load(); byid = {e['id']: e for e in ix}
    eid = eid or kind + '_' + re.sub(r'[^\w一-鿿×*.-]+', '_', name or 'part')[:60]
    d = os.path.join(LIB, eid); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, 'orig.' + fmt), 'wb').write(data)
    if fmt == 'stl':
        shutil.copy(os.path.join(d, 'orig.stl'), os.path.join(d, 'mesh.stl'))
    else:
        _to_stl(os.path.join(d, 'orig.' + fmt), fmt, os.path.join(d, 'mesh.stl'))
        shutil.copy(os.path.join(d, 'orig.' + fmt), os.path.join(d, 'model.step' if fmt in ('step', 'stp') else 'model.' + fmt))
    e = byid.get(eid) or {'id': eid, 'kind': kind, 'name': name, 'spec': spec, 'std': '', 'used': []}
    e.update(status='ok', src=src, by=by, fmt=fmt, ts=now())
    if name:
        e['name'] = name
    if spec:
        e['spec'] = spec
    if eid not in [x['id'] for x in ix]:
        ix.append(e)
    save(ix)
    return e


def _to_stl(src, fmt, dst):
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IGESControl import IGESControl_Reader
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StlAPI import StlAPI_Writer
    r = STEPControl_Reader() if fmt in ('step', 'stp') else IGESControl_Reader(); r.ReadFile(src); r.TransferRoots(); sh = r.OneShape()
    BRepMesh_IncrementalMesh(sh, 0.2, False, 0.3, True); w = StlAPI_Writer(); w.ASCIIMode = False; w.Write(sh, dst)


def import_dir(path, kind='std', by='网盘'):
    """把网盘同步文件夹里帮手建好的模型批量入库（文件名当名称）"""
    n = 0
    for f in sorted(glob.glob(os.path.join(os.path.expanduser(path), '**', '*'), recursive=True)):
        ext = f.rsplit('.', 1)[-1].lower()
        if ext not in ('step', 'stp', 'igs', 'iges', 'stl'):
            continue
        name = os.path.splitext(os.path.basename(f))[0]
        p = parse(name)
        put_file(key_of(p) if p else '', open(f, 'rb').read(), ext, name=name, kind=kind, by=by, src='网盘导入：' + os.path.basename(f)); n += 1
    return {'msg': '从 %s 导入 %d 个模型' % (path, n)}


def remove(eid):
    ix = [e for e in load() if e['id'] != eid]; save(ix)
    d = os.path.join(LIB, os.path.basename(eid))
    if os.path.isdir(d):
        shutil.move(d, dpath('stdlib_deleted', '%s_%d' % (os.path.basename(eid), now())))
