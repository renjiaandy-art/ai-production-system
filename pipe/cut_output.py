"""下料文件的公共写出和回读。只处理本批副本，不按外接框缩放几何。"""
from collections import Counter
from pathlib import Path
import hashlib
import json
import math
import os
import tempfile
import zipfile

from cut_scale import new_cut_drawing


class CutError(ValueError):
    pass


def require(test, reason):
    if not test:
        raise CutError(reason)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _point(v):
    xyz = tuple(v)
    require(all(math.isfinite(a) for a in xyz) and (len(xyz) < 3 or abs(xyz[2]) < 1e-7),
            '存在非平面或无效坐标')
    return tuple(round(a, 6) for a in xyz[:2])


def geometry(model):
    """拒绝块缩放、未知图元、开口和重线。保留圆弧、凸度及样条实体。"""
    from ezdxf import bbox
    ends, seen = Counter(), set()
    for e in model:
        kind = e.dxftype()
        require(kind in ('LINE','CIRCLE','ARC','LWPOLYLINE','POLYLINE','SPLINE'),
                '非切割图元或未展开的图块 ' + kind)
        require(e.dxf.layer.upper() in ('0','CUT') and e.dxf.color in (7, 256)
                and not e.dxf.get('invisible', 0), '非切割图层或颜色 ' + e.dxf.layer)
        layer = e.doc.layers.get(e.dxf.layer)
        require(layer.color == 7 and layer.is_on() and not layer.is_frozen(), '切割图层隐藏或颜色错误')
        if e.dxf.is_supported('extrusion'):
            require(tuple(e.dxf.extrusion) == (0,0,1), '非 XY 平面')
        if kind in ('ARC','CIRCLE'):
            r = e.dxf.radius
            require(math.isfinite(r) and r > 0, '半径无效')
            key = (kind, _point(e.dxf.center), round(r, 7))
            if kind == 'ARC':
                key += (e.dxf.start_angle % 360, e.dxf.end_angle % 360)
                a, b = _point(e.start_point), _point(e.end_point)
                require(a != b, '圆弧起点与终点重合')
                ends.update((a,b))
        elif kind == 'SPLINE':
            spline = e.construction_tool()
            a, b = _point(spline.point(0)), _point(spline.point(spline.max_t))
            if not e.closed and a != b:
                ends.update((a,b))
            pts = tuple(_point(p) for p in spline.control_points)
            key = (kind, min(pts, pts[::-1]), tuple(spline.knots()), tuple(spline.weights()))
        else:
            # 逐段检查多段线，圆弧段仍用真实半径，不折成短直线。
            if kind == 'LINE':
                pieces = (e,)
            else:
                require(not getattr(e, 'has_width', False), '带宽多段线需确认实际切割边界')
                pieces = list(e.virtual_entities())
                require(pieces, '空多段线')
            for seg in pieces:
                if seg.dxftype() == 'LINE':
                    a, b = _point(seg.dxf.start), _point(seg.dxf.end)
                    require(a != b, '存在零长度切割线')
                    key = ('LINE', min(a,b), max(a,b))
                else:
                    require(seg.dxftype() == 'ARC', '多段线含非平面图元')
                    a, b = _point(seg.start_point), _point(seg.end_point)
                    key = ('ARC', _point(seg.dxf.center), round(seg.dxf.radius,7),
                           seg.dxf.start_angle % 360, seg.dxf.end_angle % 360)
                require(key not in seen, '存在重复切割线')
                seen.add(key)
                ends.update((a,b))
            continue
        require(key not in seen, '存在重复切割轮廓或孔')
        seen.add(key)
    require(seen, '没有实切几何')
    # 相邻曲线的端点可能位于不同的舍入格。只合并微小数值误差，不填补缺口。
    require(all(n <= 2 for n in ends.values()), '切割线存在重复连接')
    singles = {p for p,n in ends.items() if n == 1}
    while singles:
        p = singles.pop()
        match = next((q for q in singles if math.dist(p,q) < 1e-5),None)
        require(match is not None, '轮廓未闭合或存在多余切割线，检查 '+str(p))
        singles.remove(match)
    sz = bbox.extents(model).size
    require(sz.x > 0 and sz.y > 0 and abs(sz.z) < 1e-7, '外形尺寸或平面无效')
    return sz.x, sz.y


def compare_size(size, expected):
    # 仅消除浮点读写误差，不用材料表取整值替代批准的下料实尺。
    require(expected and len(expected) == 2, '缺本件下料尺寸依据')
    nominal = sorted(float(x) for x in expected)
    require(all(b > 0 and math.isclose(a,b,abs_tol=0.0001,rel_tol=0)
                for a,b in zip(sorted(size),nominal)),
            '外形实测 %.6g × %.6g mm，与下料依据 %.6g × %.6g mm 不符' %
            (*sorted(size,reverse=True),*reversed(nominal)))


def inspect_cut(path, expected=None, *, marks=None, project=None):
    import ezdxf
    doc = ezdxf.readfile(path)
    m = doc.modelspace()
    require(doc.dxfversion == 'AC1021' and doc.units == m.block_record.dxf.units == 4
            and doc.header.get('$TILEMODE') == doc.header.get('$MEASUREMENT') == 1,
            '需要 AutoCAD 2007 毫米模型空间')
    require(doc.header.get('$DIMSTYLE') in doc.dimstyles, '标注样式不存在')
    for name, value in [('dimlfac',1),('dimalt',0),('dimscale',1),('dimrnd',0),('dimlunit',2)]:
        require(doc.header.get('$'+name.upper()) == value and
                all(getattr(ds.dxf,name) == value for ds in doc.dimstyles),
                name.upper() + ' 文件头或标注样式异常')
    require(not any(len(layout) for layout in doc.layouts if layout.name != 'Model'),
            '存在图纸空间图元')
    from hole_marks import check_marks, required
    from marked_plate import records
    stem = Path(path).stem
    rows = records(project)
    if stem in rows:
        from marked_plate import check
        require(required(stem) is None, '异形板不得覆盖钢带孔标')
        m = check(doc, stem, marks, rows[stem])
    elif marks or required(stem):
        m = check_marks(doc, stem, marks)
    size = geometry(m)
    if expected is not None:
        compare_size(size, expected)
    return size


def _bend_path(path):
    path = Path(path)
    if len(path.parents) >= 4 and path.parents[1].name == 'prod' and path.parents[2].name == 'out':
        return path.parents[3]/'work'/'cut-bends'/(path.name+'.json')


def bend_lines(path):
    side = _bend_path(path)
    if side and side.exists():
        data = json.loads(side.read_text())
        if data['hash'] == digest(path):
            return data['lines']
    return []


def save_cut(doc, path, expected=None, *, external=False, marks=None, project=None):
    """不对坐标作乘除。隔离工作图中的折弯线。未知外来单位、图层、块或曲线需复核。"""
    import ezdxf
    from dxf2007 import fingerprint
    path = Path(path)
    require(doc.units == 4 and doc.modelspace().block_record.dxf.units in (0,4),
            path.name+' 来图单位未确认是毫米，禁止重贴单位或自动换算')
    target = new_cut_drawing()
    target.layers.add('CUT', color=7)
    m, bends = target.modelspace(), []
    for e in doc.modelspace():
        layer, kind = e.dxf.layer.upper(), e.dxftype()
        if layer == 'BEND' and kind == 'LINE' and not external:
            bends.append([list(e.dxf.start.xy),list(e.dxf.end.xy)])
            continue
        require(kind in ('LINE','CIRCLE','ARC','LWPOLYLINE','POLYLINE','SPLINE')
                and layer in ('0','CUT') and e.dxf.color in (7,256)
                and e.dxf.linetype.upper() in ('CONTINUOUS','BYLAYER','BYBLOCK'),
                path.name+' 包含未确认图元 '+layer+'/'+kind)
        layer_def = doc.layers.get(e.dxf.layer)
        require(layer_def.is_on() and not layer_def.is_frozen() and layer_def.color==7 and
                layer_def.dxf.linetype.upper()=='CONTINUOUS' and not e.dxf.hasattr('true_color'),
                path.name+' 含隐藏图层、未知颜色或线型')
        if kind == 'LWPOLYLINE' and e.closed and len(e) > 1 and tuple(e[0][:2]) == tuple(e[-1][:2]):
            # 闭合标记已回到起点，不再多切一条零长度边。
            e = e.copy()
            e.set_points(e.get_points()[:-1])
        m.add_foreign_entity(e,copy=True)
        # DXF 写出省略默认方向与零高程。去掉冗余属性，保留所有非默认值。
        clean = m[-1]
        if clean.dxf.hasattr('extrusion') and tuple(clean.dxf.extrusion)==(0,0,1):
            clean.dxf.discard('extrusion')
        if clean.dxftype()=='LWPOLYLINE' and clean.dxf.elevation == 0:
            clean.dxf.discard('elevation')
    if marks:
        from hole_marks import LAYER, lines
        require(not external and not bends, '钻孔面轻划禁用外来图和折弯线')
        target.layers.add(LAYER, color=1)
        for a, b in lines(marks):
            m.add_line(a, b, dxfattribs={'layer': LAYER, 'color': 1})
    before = fingerprint(target)
    with tempfile.TemporaryDirectory(dir=path.parent) as td:
        tmp = Path(td)/path.name
        target.saveas(tmp)
        dims = inspect_cut(tmp, expected, marks=marks, project=project)
        require(fingerprint(ezdxf.readfile(tmp)) == before, path.name+' 写出后切割图元变化')
        side = _bend_path(path)
        if side and (bends or side.exists()):
            side.parent.mkdir(parents=True,exist_ok=True)
            stage = Path(td)/'bends.json'
            stage.write_text(json.dumps(dict(hash=digest(tmp),lines=bends)))
            os.replace(stage,side)
        os.replace(tmp,path)
    return list(dims)


def _files(tree):
    for item in (tree.get('prod') or {}).get('files', []):
        if item.get('cut') and not item.get('nodxf'):
            yield tree, item
    for node in tree.get('kids', []):
        yield from _files(node)


def uploadable(book, file):
    """只上传有明确下料关联的裸 DXF；独立制图 CAD 由各自页签读取。"""
    p = Path(file)
    if p.suffix.lower() == '.pdf' or p.name.lower().endswith('_图.dxf'):
        from import_check import nodes
        from drawing_pair import EXTRA
        for node in nodes(book['tree']):
            for f in (node.get('prod') or {}).get('files',[]):
                stem = f['f']
                if p.name in (stem+'.pdf',stem+'_图.dxf'):
                    return True
                if not (node.get('blockCut') or node.get('releaseExcluded')) and p.name in [stem+s for s in EXTRA]:
                    if any(a.get('owner')==stem and a.get('name')==p.name and a.get('sha256')==digest(p)
                           for a in f.get('attachments',[])):
                        return True
        return False
    return p.suffix.lower() == '.dxf' and any(
        f['f'] == p.stem and not (node.get('blockCut') or node.get('releaseExcluded'))
        for node,f in _files(book['tree']))


def _sources(root, code, book):
    """仅从零件关联取下料图，核对与分组目录的对应关系。不能按扩展名猜下料资格。"""
    prod = root/'out/prod'/code
    directory = root/'out/dxf'
    cuts = {}
    for p in directory.glob('*'):
        if not p.is_file() or p.suffix.lower() not in ('.dxf','.dwg','.bak'):
            continue
        require(p.suffix.lower()=='.dxf' and p.name.casefold() not in cuts, '下料目录含重名或非 DXF 文件 '+p.name)
        cuts[p.name.casefold()] = (p,digest(p))
    selected = {}
    for node, f in _files(book['tree']):
        stem = f.get('f','')
        require(stem and Path(stem).name==stem and not stem.endswith('_图'), '下料文件名或类型异常 '+stem)
        p = prod/(stem+'.dxf')
        require(p.is_file(), '缺下料 DXF '+p.name)
        require(not (node.get('releaseExcluded') or node.get('blockCut')), stem+' 本批停发')
        expected = f.get('cutSize')
        if not expected and node.get('blank_l') and node.get('blank_w'):
            expected = [node['blank_l'],node['blank_w']]
        h = digest(p)
        try:
            require(expected, '缺下料尺寸依据，需核对本件展开长宽')
            inspect_cut(p,expected,marks=f.get("marks"),project=code)
            if f.get('cutDigest'):
                require(f['cutDigest']==h, '下料文件在生成后变化，需重新实测')
        except Exception as exc:
            raise CutError(p.name+' '+str(exc)) from exc
        name = f.get('cutName')
        matches = [key for key,(file,value) in cuts.items() if h==value and
                   (not name or key==name.casefold())]
        if not name and len(matches)>1 and p.name.casefold() in matches:
            matches = [p.name.casefold()]
        require(len(matches)==1, '单张与下料目录缺失、不一致或有歧义 '+p.name)
        key = matches[0]
        selected[key] = cuts[key]
    extra = set(cuts)-set(selected)
    require(not extra, '下料目录有未关联旧图或停发图 '+', '.join(sorted(extra)[:5]))
    return {p.name:h for p,h in selected.values()}


def _check_zip(path, expected, prefix=''):
    with zipfile.ZipFile(path) as z:
        files = [e for e in z.infolist() if not e.is_dir() and
                 (not prefix or e.filename.startswith(prefix))]
        require(len(files)==len(expected) and {e.filename for e in files}=={prefix+n for n in expected},
                path.name+' 存在缺失、重复或多余下料图')
        for e in files:
            require(hashlib.sha256(z.read(e)).hexdigest()==expected[e.filename[len(prefix):]],
                    path.name+' 版本不符 '+e.filename)
        if prefix:
            for e in z.infolist():
                if e.filename.startswith(prefix.split('/')[0]+'/01_生产图纸/') and e.filename.lower().endswith(('.dxf','.dwg','.bak')):
                    raise CutError('带标注的工作图不得随生产图下发 '+e.filename)


def verify_exports(root,code,live,book):
    cut_zip = Path(live)/(code+'_下料图DXF.zip')
    files = _sources(Path(root),code,book)
    if files or cut_zip.exists():
        _check_zip(cut_zip, files)
    all_zip = Path(live)/(code+'_全部资料.zip')
    if files or all_zip.exists():
        _check_zip(all_zip, files, code+'/02_下料图DXF/')


def pack_cuts(root,code,live,book):
    root,live = Path(root),Path(live)
    require(book.get('code')==code,'项目与清单不符')
    require(not book.get('cutRelease') and not (live/'cut-release.json').exists(),
            '已下发项目须按原清单换版')
    files = _sources(root,code,book)
    dest = live/(code+'_下料图DXF.zip')
    if files:
        with tempfile.TemporaryDirectory(dir=live) as tmp:
            f = Path(tmp)/dest.name
            with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
                for name in sorted(files):
                    z.write(root/'out/dxf'/name,name)
            _check_zip(f, files)
            os.replace(f,dest)
    else:
        require(not dest.exists(), '无下料件，发现旧的下料包，请复核')
    return files


def export_variant(view, path, source, blank):
    """ERP 只从单件展开数据出下料图，禁止把排版后的生产图交给激光机。"""
    import ezdxf
    require(source and Path(source).is_file(), '缺原始拆图')
    doc = ezdxf.readfile(source)
    require(doc.units == 4 and doc.modelspace().block_record.dxf.units in (0,4), '原始拆图单位未确认为毫米')
    require(not doc.modelspace().query('INSERT'), '原始拆图含图块，需复核插入比例')
    require(view.get('role') in ('flat',None) and view.get('outer'), '缺单件展开轮廓')
    require(all(blank), '缺本件独立下料尺寸')
    compare_size((view['w'],view['h']),blank)
    require(not view.get('arcs'), '轮廓含圆弧，需核对原始切割路径')
    d = new_cut_drawing()
    m = d.modelspace()
    m.add_lwpolyline(view['outer'],close=True)
    for hole in view.get('holes',[]):
        require(not (hole.get('blind') or hole.get('thread') or hole.get('cbore') or hole.get('drill')),
                '钻孔、盲孔或螺纹孔需核对是否实切')
        if hole['kind']=='circle':
            m.add_circle(hole['c'],hole['d']/2)
        else:
            m.add_lwpolyline(hole['pts'],close=True)
    return save_cut(d, path, blank)
