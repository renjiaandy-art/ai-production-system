"""仅对项目签审清单逐件登记的异形板生效。矩形钢带继续用原检查。"""
from collections import Counter
from pathlib import Path
import math

from cut_output import require, _point
from hole_marks import LAYER, lines


def records(project):
    import site_rules
    if not project:
        return {}
    require(isinstance(project, str) and project == Path(project).name
            and '/' not in project and '\\' not in project, '孔标项目代号无效')
    spec = site_rules.verify(project)
    rows = spec.get('marked_plates', {})
    require(isinstance(rows, dict), '签审异形板清单无效')
    return rows


def edge(a, b):
    return tuple(sorted((_point(a), _point(b))))


def signature(cut):
    """坐标以图纸原点为基准，保留圆弧方向；采用与切割闭合检查相同的点精度。"""
    outline, holes = [], []
    for e in cut:
        t, d = e.dxftype(), e.dxf
        require(t in ('LINE', 'ARC', 'CIRCLE') and d.thickness == 0, '异形板仅允许平面线、圆弧与圆')
        if t == 'LINE':
            a, b = edge(d.start, d.end)
            outline.append([t, *a, *b])
        elif t == 'ARC':
            outline.append([t, *_point(d.center), round(d.radius, 7),
                            round(d.start_angle % 360, 7) % 360,
                            round(d.end_angle % 360, 7) % 360])
        else:
            holes.append([*_point(d.center), round(d.radius * 2, 7)])
    return sorted(outline), sorted(holes)


def check(doc, stem, marks, row):
    import ezdxf.path
    from shapely.geometry import LineString, Point
    from shapely.ops import polygonize
    require(isinstance(row, dict) and row.get('source') == stem+'.pdf'
            and row.get('face') == '生产图钻孔面', '异形板来源或钻孔面未登记')
    require(marks and marks == row.get('centers') and row.get('outline') and row.get('holes'),
            '异形板缺外形、切孔或十字登记，或中心与登记不符')
    require(all(isinstance(p, list) and len(p) == 2 and all(math.isfinite(v) for v in p)
                for p in marks) and len(set(map(tuple, marks))) == len(marks), '异形板十字中心无效或重复')
    require(LAYER in doc.layers, '缺少钻孔面轻划图层')
    layer = doc.layers.get(LAYER)
    require(layer.is_on() and not layer.is_frozen() and layer.color == 1
            and not layer.dxf.hasattr('true_color') and layer.dxf.linetype.upper() == 'CONTINUOUS',
            '异形板轻划层颜色、线型或可见性不符')
    cut, found = [], Counter()
    for e in doc.modelspace():
        d = e.dxf
        if d.layer != LAYER:
            cut.append(e)
            continue
        require(e.dxftype() == 'LINE' and d.color == 1 and not d.invisible
                and d.start.z == d.end.z == d.thickness == 0 and tuple(d.extrusion) == (0, 0, 1)
                and not d.hasattr('true_color') and d.linetype.upper() in ('CONTINUOUS','BYLAYER'),
                '异形板轻划图元不符')
        found[edge(d.start, d.end)] += 1
    require(found == Counter(edge(a,b) for a,b in lines(marks)), '异形板必须逐点匹配 6 mm 十字')
    outline, holes = signature(cut)
    require(outline == sorted(row['outline']) and holes == sorted(row['holes']),
            '异形板外形、切孔圆心或直径与登记不符')
    segments = [LineString([_point(p) for p in ezdxf.path.make_path(e).flattening(.001, segments=8)])
                for e in cut if e.dxftype() != 'CIRCLE']
    rings = list(polygonize(segments))
    require(len(rings) == 1 and rings[0].is_valid and not rings[0].interiors
            and rings[0].area < rings[0].minimum_rotated_rectangle.area - 1e-6,
            '异形板须有一个非矩形外轮廓')
    body = rings[0]
    for x, y, dia in holes:
        p = Point(x, y)
        require(dia > 0 and body.contains(p) and body.boundary.distance(p) > dia/2,
                '异形板切孔超出板面')
        require(all(math.hypot(x-u,y-v) > (dia+other)/2 for u,v,other in holes if (x,y)!=(u,v)),
                '异形板切孔相交')
    require(len({(x,y) for x,y,_ in holes}) == len(holes), '异形板切孔同心重复')
    for a, b in lines(marks):
        mark = LineString([a,b])
        require(body.contains(mark) and body.boundary.disjoint(mark)
                and all(mark.distance(Point(x,y)) > dia/2 for x,y,dia in holes), '十字越界或落入切孔')
    return cut


def check_book(root, code, book, rows):
    from cut_output import _files, inspect_cut
    for stem, row in rows.items():
        hits = [(n,f) for n,f in _files(book['tree']) if f.get('f') == stem]
        require(Path(stem).name == stem and len(hits) == 1 and code == book['code'],
                '异形板清单缺件、重件或项目不符')
        node, f = hits[0]
        require(node.get('p') == row.get('part') and f.get('qty') == row.get('qty')
                and not node.get('blockCut') and not node.get('releaseExcluded'),
                '异形板归属、数量或状态不符')
        inspect_cut(Path(root)/'out/prod'/code/(stem+'.dxf'), f.get('cutSize'),
                    marks=f.get('marks'), project=code)
