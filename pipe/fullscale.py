"""图框沿用主视比例，每个正投影、截面和详图按绘制时的变换独立还原。
只用于制图文件。不得从标注文字反推几何或改动下料图。
"""
import math, os, re, sys, tempfile
from pathlib import Path
import ezdxf
from ezdxf.math import Matrix44
from cut_scale import metric_settings

def sheet_scale(doc):
    """标题栏"比例"格里的比例：'1:1.5' → 1.5；'2:1' → 0.5"""
    m = doc.modelspace()
    lab = next((e for e in m.query('TEXT') if e.dxf.text == '比例' and e.dxf.insert.y < 62), None)
    if lab is None: return None
    x, y = lab.dxf.insert.x, lab.dxf.insert.y - 7
    for e in m.query('TEXT'):
        p = e.dxf.insert
        if abs(p.x - x) < 1 and abs(p.y - y) < 1:
            g = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*', e.dxf.text)
            if g: return float(g.group(2)) / float(g.group(1))
    return None

_VIEW = 'AIPS_VIEW'


def _transforms(doc, S, views):
    """同一视图内的轮廓、孔、字、引线和原生尺寸使用同一个等比变换。"""
    from collections import defaultdict
    from ezdxf import bbox
    groups = defaultdict(list)
    for handle, view in views.items():
        k, x, y = view
        if not all(map(math.isfinite, view)) or k <= 0:
            raise ValueError('制图视图变换无效')
        e = doc.entitydb.get(handle)
        if e is None or e.dxf.owner != doc.modelspace().layout_key or e.dxf.layer == 'FRAME':
            raise ValueError('视图图元不属于当前模型空间')
        if k != S:
            groups[view].append(e)
    if not groups:
        return {}
    if _VIEW not in doc.appids:
        doc.appids.add(_VIEW)
    # PDF 中比主视图还小的视图恢复后可能覆盖相邻图，在图框右侧单独排。
    right = bbox.extents(doc.modelspace().query('*[layer=="FRAME"]')).extmax.x * S
    transforms = {}
    for (k, x, y), entities in groups.items():
        dx, dy = (S-k)*x, (S-k)*y
        if k > S:
            bounds = bbox.extents(entities, fast=True)
            dx = right + 12*S - k*bounds.extmin.x
            dy = max(dy, 8*S - k*bounds.extmin.y)
            right = dx + k*bounds.extmax.x
        for e in entities:
            transforms[e.dxf.handle] = k,dx,dy
    return transforms


def convert(path, S=None, out=None, *, views=None):
    path, target = Path(path), Path(out or path)
    if not all(f.name.lower().endswith('_图.dxf') for f in (path, target)):
        raise ValueError('仅允许转换带图框的制图 CAD，禁止缩放下料文件')
    doc = ezdxf.readfile(path)
    hv = doc.header.custom_vars
    if hv.has_tag('AIPS_SCALE'):
        done = float(hv.get('AIPS_SCALE'))
        if not math.isfinite(done) or done <= 0 or (S is not None and not math.isclose(done, S)):
            raise ValueError('制图比例与原转换记录不一致，禁止重复缩放')
        return done, 0
    title = sheet_scale(doc)
    if title is None or not doc.modelspace().query('*[layer=="FRAME"]'):
        raise ValueError('缺少制图图框或明确的主视图比例')
    if S is None:
        # 旧图只有文字无法判断几何是否已经是实尺，避免重复缩放。
        raise ValueError('请使用原始出图流程重建，禁止按标题栏猜测缩放')
    if not math.isfinite(S) or S <= 0 or not math.isclose(title, S, rel_tol=0.001):
        raise ValueError('主视图比例无效或与标题栏不符')
    transforms = _transforms(doc, S, views or {})
    main = Matrix44.scale(S, S, S)
    for entity in list(doc.modelspace()):
        transform = transforms.get(entity.dxf.handle)
        if transform:
            k,dx,dy = transform
            entity.transform(Matrix44.scale(k,k,k) @ Matrix44.translate(dx,dy,0))
            entity.set_xdata(_VIEW, [(1040,v) for v in transform])
        elif S != 1:
            entity.transform(main)
    if transforms:
        # 图签比例仍为打印比例。视图标题明确显示 CAD 实尺，纸面检查时恢复原图名。
        doc.appids.add('AIPS_PAPER_TITLE')
        for e in doc.modelspace().query('TEXT'):
            title = re.sub(r'\bM +[\d.]+:[\d.]+', 'M 1:1', e.dxf.text)
            if title != e.dxf.text:
                e.set_xdata('AIPS_PAPER_TITLE',[(1000,e.dxf.text)])
                e.dxf.text = title
    metric_settings(doc)
    doc.header['$LTSCALE'] = S
    hv.append('AIPS_SCALE', str(S))
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        f = Path(tmp) / target.name
        doc.saveas(f)
        result = ezdxf.readfile(f)
        if (result.header['$DIMLFAC'] != 1 or result.units != 4 or
                any(ds.dxf.dimlfac != 1 for ds in result.dimstyles) or
                any(e.override().get('dimlfac', 1) != 1 for e in result.modelspace().query('DIMENSION'))):
            raise ValueError('制图 CAD 回读发现异常标注倍率或单位')
        os.replace(f, target)
    return S, 0

def read_sheet(f):
    """自检/配图用：读 1:1 的 DXF 再缩回图纸坐标(自检的阈值都按图纸 mm)"""
    doc = ezdxf.readfile(f); hv = doc.header.custom_vars
    S = float(hv.get('AIPS_SCALE')) if hv.has_tag('AIPS_SCALE') else 1.0
    main = Matrix44.scale(1/S, 1/S, 1/S)
    for e in list(doc.modelspace()):
        if e.has_xdata('AIPS_PAPER_TITLE'):
            e.dxf.text = e.get_xdata('AIPS_PAPER_TITLE')[0].value
        if e.has_xdata(_VIEW):
            k,dx,dy = (tag.value for tag in e.get_xdata(_VIEW))
            e.transform(Matrix44.translate(-dx,-dy,0) @ Matrix44.scale(1/k,1/k,1/k))
        elif S != 1:
            e.transform(main)
    return doc

def fmt(v): return ('%.4f' % v).rstrip('0').rstrip('.')

if __name__ == '__main__':
    for f in sys.argv[1:]:
        try:
            S, n = convert(f)
            print('%s  已按主视图倍率 %s 转换，无需重复缩放' % (Path(f).name, fmt(S)))
        except Exception as ex: raise SystemExit('转换停止 ' + f + ' ' + str(ex))
