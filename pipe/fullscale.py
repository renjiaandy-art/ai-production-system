"""只处理带图框的制图 CAD 主视图，严禁对下料图执行整页缩放。
PDF 的局部放大和断开视图不可作为切割依据。不得由尺寸文字反推倍率。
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

def convert(path, S=None, out=None):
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
    if not math.isclose(S, 1):
        matrix = Matrix44.scale(S, S, S)
        for entity in list(doc.modelspace()):
            entity.transform(matrix)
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
    if abs(S - 1) > 1e-9:
        M = Matrix44.scale(1 / S, 1 / S, 1 / S)
        for e in list(doc.modelspace()):
            e.transform(M)
    return doc

def fmt(v): return ('%.4f' % v).rstrip('0').rstrip('.')

if __name__ == '__main__':
    for f in sys.argv[1:]:
        try:
            S, n = convert(f)
            print('%s  已按主视图倍率 %s 转换，无需重复缩放' % (Path(f).name, fmt(S)))
        except Exception as ex: raise SystemExit('转换停止 ' + f + ' ' + str(ex))
