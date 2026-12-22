"""依据已签认的分片或整件工艺坐标出图。成形基准、折弯记录和机床轮廓分开。"""
import json
from pathlib import Path

from cut_output import save_cut, digest
from cut_scale import new_cut_drawing
from site_rules import CFG, ReviewRequired


def require(ok, stem):
    if not ok:
        raise ReviewRequired('实切依据、图形或用量不符 '+stem)


def plan(spec, stem, qty):
    rows = spec.get('shop_cuts', {})
    cuts = {k:v for k,v in rows.items() if k == stem or k.startswith(stem+'_')}
    if not cuts:
        return {}
    signed = spec['cut_profiles']
    for k,r in cuts.items():
        require(r['basis'] and r['source'] in spec['rules'] and k in signed and
                signed[k]['qty'] == qty*len(r.get('pieces',[1])) and
                spec['cut_names'][k]['qty'] == signed[k]['qty'], k)
    if stem in cuts:
        require(len(cuts)==1 and 'pieces' not in cuts[stem], stem)
    else:
        ids = []
        for k,r in cuts.items():
            require(k == stem+'_'+str(r['pieces'][0]), k)
            ids.extend(r['pieces'])
        ids.extend(int(k[len(stem)+1:]) for k in spec.get('pending_cuts',{}) if k.startswith(stem+'_'))
        require(sorted(ids)==list(range(1,len(ids)+1)), stem)
    return cuts


def render(spec, stem, target, qty, process, key):
    """按原始直线、真圆弧和圆重建，既不缩放也不读上次输出。"""
    from recheck import profile_digest
    from sx_blank import valid
    row = spec['shop_cuts'][stem]
    signed = spec['cut_profiles'][stem]
    path = CFG/row['source']
    require(row['basis'] and signed['qty']==qty and digest(path)==spec['rules'][row['source']],stem)
    data = json.loads(path.read_bytes())
    require(data['stem']==stem and valid(row['size']),stem)
    doc = new_cut_drawing()
    ms = doc.modelspace()
    for kind,*v in data['entities']:
        if kind=='L':
            ms.add_line(v[:2], v[2:])
        elif kind=='C':
            ms.add_circle(v[:2],v[2])
        elif kind=='A':
            ms.add_arc(v[:2],*v[2:])
        else:
            raise ReviewRequired('未签认图元 '+stem)
    if row.get('layer') == 'CUT':
        doc.layers.add('CUT',color=7)
        for entity in ms:
            entity.dxf.layer = 'CUT'
    holes = list(ms.query('CIRCLE'))
    require(len(holes)==row['holes'],stem)
    drill = process.get('shop_cut_diameters',{}).get(key)
    if drill:
        require(sum(abs(2*e.dxf.radius-drill['cut'])<1e-6 for e in holes)==drill['count']
                and not any(abs(2*e.dxf.radius-drill['nominal'])<1e-6 for e in holes),stem)
    for a,b in row.get('bends',[]):
        ms.add_line(a,b,dxfattribs={'layer':'BEND'})
    size = save_cut(doc,target,row['size'])
    require(profile_digest(target)==signed['geometry'],stem)
    for ref in [row['size'],process.get('cut_size',{}).get(key,row['size'])]:
        require(valid(ref) and all(abs(x-y)<.0001 for x,y in zip(size,ref)),stem)
    return size


def formed(path):
    """客户装配坐标使用成形基准，避免将旋转排料、工艺孔和补偿带到装配模型。"""
    p = Path(path)
    return str(p.parents[3]/'work'/'formed'/'out'/'prod'/p.parent.name/p.name)


def drill_cut(g, drill):
    # 只在加工图中使用实切孔径，保留客户的名义实体。
    circles = [(p,drill['cut']/2 if abs(2*r-drill['nominal'])<.05 else r)
               for p,r in g['circles']]
    if sum(abs(2*r-drill['nominal'])<.05 for p,r in g['circles']) != drill['count']:
        raise ReviewRequired('工艺孔数量与批准值不符')
    return dict(g,circles=circles)
