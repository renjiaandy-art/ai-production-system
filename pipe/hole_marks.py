"""空冷器钢带的钻孔面轻划白名单。坐标取自本件图，不套用到新项目。"""
from collections import Counter
from pathlib import Path
import json

LAYER = 'MARK_钻孔面轻划勿切穿'

def plans():
    import site_rules
    return site_rules.data('hole_marks.json', {})


def required(stem):
    plan = plans().get(stem)
    if plan is not None:
        if not plan.get('centers') or plan.get('face') not in ('生产图钻孔面','历史训练图，仅复核') or plan.get('source') != stem+'.pdf':
            raise ValueError(stem+' 孔标缺钻孔面或对应图纸，停发待核')
        if len(set(map(tuple, plan['centers']))) != len(plan['centers']):
            raise ValueError(stem+' 孔标中心重复')
    return plan


def marked_strip(path, expected):
    """使用本件钻孔面坐标系，含原点偏置。禁止仅按长宽排序翻面。"""
    from cut_scale import new_cut_drawing
    from cut_output import save_cut
    stem = Path(path).stem
    plan = required(stem)
    if not plan or plan['face'] != '生产图钻孔面' or list(expected) != plan['rect'][2:]:
        raise ValueError(stem+' 缺钻孔十字计划或切割尺寸与钻孔面不一致')
    x, y, w, h = plan['rect']
    doc = new_cut_drawing()
    pts = [(x,y), (x+w,y), (x+w,y+h), (x,y+h)]
    for a, b in zip(pts, pts[1:]+pts[:1]):
        doc.modelspace().add_line(a,b,dxfattribs={'layer':'0'})
    save_cut(doc, path, expected, marks=plan['centers'])
    return plan['centers']


def rebuild(root, code, stem, qty, signed, prod, index):
    """钢带按签审图原点重建下料，不让普通型材逻辑覆盖对应钻孔面。"""
    import shutil
    from cut_output import digest
    base = Path(root)/'out/prod'/code
    plan = required(stem)
    name = signed['name']
    if bool(plan)==('rect' in signed) or qty != signed['qty'] or Path(name).name != name:
        raise ValueError(stem+' 钢带孔标或用量待复核')
    for suffix, field in [('.pdf','pdf'), ('_图.dxf','cad')]:
        if digest(base/(stem+suffix)) != signed[field]:
            raise ValueError(stem+' 钻孔面图纸版本待复核')
    dest = base/(stem+'.dxf')
    w, h = signed['size']
    if plan:
        marks = marked_strip(dest, (w,h))
    else:
        from cut_output import save_cut, new_cut_drawing
        x,y,width,height = signed['rect']
        if (width,height)!=(w,h):
            raise ValueError(stem+' 直条尺寸与签认图不符')
        doc = new_cut_drawing()
        doc.layers.add('CUT', color=7)
        doc.modelspace().add_lwpolyline([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],close=True,dxfattribs={'layer':'CUT'})
        save_cut(doc,dest,(w,h))
        marks = None
    shutil.copyfile(dest, Path(root)/'out/dxf'/name)
    item = dict(signed['file'], cutSize=[w,h], cutName=name, cutDigest=digest(dest))
    if marks: item['marks'] = marks
    prod[stem] = dict(signed['group'], files=[item])
    index[:] = [r for r in index if r['pn']!=stem]
    entry = dict(signed['index'], pn=stem, dxf=name, L=w, W=h, qty=qty)
    if marks: entry['marks'] = marks
    index.append(entry)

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

