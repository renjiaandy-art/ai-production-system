"""空冷器钢带的钻孔面轻划白名单。坐标取自本件图，不套用到新项目。"""
from collections import Counter
from pathlib import Path
import json

LAYER = 'MARK_钻孔面轻划勿切穿'

def plans():
    import site_rules
    return site_rules.data('hole_marks.json', {})

def lines(points):
    for x, y in points:
        yield (x-3, y), (x+3, y)
        yield (x, y-3), (x, y+3)

def check_marks(doc, stem, marks):
    """只允许登记的单矩形、原图方向及成对 6 mm 十字。返回独立切割轮廓。"""
    import ezdxf.bbox
    def require(value):
        if not value:
            raise ValueError(str(stem)+' 孔标、钻孔面或外形不符')
    plan = plans().get(stem)
    require(plan and marks and plan['centers']==marks and LAYER in doc.layers)
    layer = doc.layers.get(LAYER)
    require(layer.is_on() and not layer.is_frozen() and layer.color == 1)
    cut, found = [], Counter()
    for e in doc.modelspace():
        if e.dxf.layer != LAYER:
            cut.append(e)
            continue
        require(e.dxftype()=='LINE' and e.dxf.color==1 and not e.dxf.invisible and
                e.dxf.start.z==e.dxf.end.z==e.dxf.thickness==0 and tuple(e.dxf.extrusion)==(0,0,1))
        found[tuple(sorted((tuple(e.dxf.start)[:2],tuple(e.dxf.end)[:2])))] += 1
    require(found == Counter(tuple(sorted(pair)) for pair in lines(marks)))
    bounds = ezdxf.bbox.extents(cut)
    x, y, w, h = plan['rect']
    require([bounds.extmin.x,bounds.extmin.y,bounds.size.x,bounds.size.y] == [x,y,w,h])
    require(all(x+3<a<x+w-3 and y+3<b<y+h-3 for a,b in marks))
    rect = [(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
    def edges(points):
        return Counter(tuple(sorted((a,b))) for a,b in zip(points,points[1:]+points[:1]))
    if len(cut)==1:
        e = cut[0]
        require(e.dxftype()=='LWPOLYLINE' and e.closed and not e.has_arc and
                edges(list(e.get_points('xy')))==edges(rect))
    else:
        require(len(cut)==4 and all(e.dxftype()=='LINE' for e in cut))
        require(Counter(tuple(sorted((tuple(e.dxf.start)[:2],tuple(e.dxf.end)[:2]))) for e in cut)==edges(rect))
    return cut

