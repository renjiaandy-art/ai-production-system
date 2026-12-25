"""白底生产图共用图层。仅供制图版在排版结束后调用，不参与下料。"""
from functools import wraps
import re

def rgb(code):
    return tuple(bytes.fromhex(code))

PALETTE = {name: rgb(code) for code, names in (
    ('111111', 'OUT FRAME TEXT THIN'),
    ('0B4FB3', 'DIM LEAD'),
    ('C2410C', 'BALLOON'),
    ('FFF1E6', 'BALLOON_BG'),
    ('0F7A3D', 'INSPECT'),
    ('7A1FA2', 'GDT WELD SYMBOL'),
    ('C81E1E', 'CENTER NODE SECTION ALERT'),
    ('6B7280', 'HIDDEN HATCHING ISO'),
    ('BE185D', 'BEND'),
) for name in names.split()}


def category(role):
    """保留避让、视图追踪和剖切算法原有图层，最后才换成印刷图层。"""
    def decorate(fn):
        @wraps(fn)
        def call(owner, *args, **kwargs):
            layout = owner.m
            start = len(layout)
            result = fn(owner, *args, **kwargs)
            for ent in list(layout)[start:]:
                ent._drawing_role = role
            return result
        return call
    return decorate


def _balloon_fill(layout, ring):
    doc = layout.doc
    if 'BALLOON_BOLD' not in doc.styles:
        st = doc.styles.add('BALLOON_BOLD', font='arialbd.ttf')
        st.set_extended_font_data('Arial', bold=True)
    h = layout.add_hatch(color=256, dxfattribs={'layer':'BALLOON_BG'})
    h.dxf.color = 256
    h.paths.add_edge_path().add_arc(ring.dxf.center, ring.dxf.radius, 0, 360)
    # 实体仍在同一空间、同一视图，底纹排在气泡和数字之前。
    space = layout.entity_space
    space.remove(h)
    space.insert(list(layout).index(ring), h)


def apply(doc, *, roles=None, views=()):
    if 'FRAME' not in doc.layers or 'CUT' in doc.layers:
        raise ValueError('配色仅供有图框的制图 CAD 使用')
    for name, color in PALETTE.items():
        if name not in doc.layers:
            doc.layers.add(name, lineweight=25)
        doc.layers.get(name).rgb = color
    # 局部坐标通过图纸空间的配置确定，不按图名猜测零件。
    roles = dict(roles or {})
    iso = False
    ax = {v['first']: v['last'] for v in views if v.get('iso')}
    for e in doc.modelspace():
        if e.dxf.handle in ax:
            iso = ax[e.dxf.handle]
        if iso and e.dxf.layer in ('THIN','OUT'):
            roles.setdefault(e.dxf.handle, 'ISO')
        if e.dxf.handle == iso:
            iso = False
    for layout in doc.layouts:
        items = list(layout)
        add_fill = not any(e.dxf.layer == 'BALLOON_BG' for e in items)
        for e in items:
            key = e.dxf.handle
            layer = e.dxf.layer
            dest = roles.get(key, getattr(e, '_drawing_role', layer))
            if dest != layer:
                if e.dxf.lineweight == -1:
                    e.dxf.lineweight = doc.layers.get(layer).dxf.lineweight
                e.dxf.layer = dest
            if dest == 'BALLOON':
                if e.dxftype() == 'CIRCLE' and add_fill and e.dxf.radius > 1:
                    _balloon_fill(layout, e)
                elif e.dxftype() == 'TEXT':
                    e.dxf.style = 'BALLOON_BOLD'
            if dest in PALETTE:
                e.dxf.discard('true_color')
                e.dxf.discard('color')
            if e.dxftype() == 'DIMENSION':
                for part in (e.get_geometry_block() or ()):
                    if part.dxftype() != 'POINT':
                        part.dxf.layer = 'DIM'
                        part.dxf.discard('true_color')
                        part.dxf.discard('color')


def layout_roles(doc, roles=None):
    """识别检验号框、剖切箭头，排除图框坐标和明细表件号。"""
    result = dict(roles or {})
    for layout in doc.layouts:
        items = list(layout)
        for i, e in enumerate(items):
            if e.dxftype() != 'TEXT' or e.dxf.handle in result or hasattr(e, '_drawing_role'):
                continue
            label = e.dxf.text
            if layout is not doc.modelspace() and i and label.isdecimal():
                rect = items[i-1]
                if rect.dxftype() == 'LWPOLYLINE' and rect.closed and len(rect) == 4:
                    x, y = tuple(e.get_placement()[1])[:2]
                    if all(abs(abs(a-x)-3.35)<1e-5 and abs(abs(b-y)-3.35)<1e-5 for a,b in rect.get_points('xy')):
                        result[rect.dxf.handle] = result[e.dxf.handle] = 'INSPECT'
            elif layout is doc.modelspace():
                # 视图内的独立孔注、螺纹与表面光洁度。表格及技术栏仍为黑色。
                if re.search(r'Ra\s*\d', label):
                    result[e.dxf.handle] = 'GDT'
                elif re.search(r'[ΦØ±]|[MRC]\d|\d°',label):
                    result[e.dxf.handle] = 'LEAD'
                if re.match(r'^([A-Z])[-—]\1(?:\s|$)',label):
                    result[e.dxf.handle] = 'SECTION'
                if i>=2 and re.fullmatch('[A-Z]', label) and items[i-1].dxftype()=='SOLID':
                    result[e.dxf.handle] = result[items[i-1].dxf.handle] = 'SECTION'
                    if items[i-2].dxftype()=='LINE':
                        result[items[i-2].dxf.handle] = 'SECTION'
    return result
