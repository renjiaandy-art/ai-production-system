"""AI生产系统 · 制图 DXF 改成 1:1(RJ 12-13：CAD 图纸要 1:1)
出图引擎在 A3/A2… 图纸坐标里按比例缩小画零件(PDF 直接用)。CAD 用户要在模型空间量出真实尺寸，所以存 DXF 时整张放大 S 倍：
  · 主视图(标题栏"比例"那个比例)的零件线条 = 真实尺寸，图框/文字/箭头跟着放大 S 倍(CAD 常规做法：零件 1:1，图框按比例放大)
  · 比例不同的视图(局部放大、折弯截面等)每个尺寸设 DIMLFAC，量出来、重新生成尺寸时也显示真实值
  · $DIMSCALE/$LTSCALE 也设成 S，在 CAD 里新加尺寸、点画线大小和图上一致
  · 头变量 AIPS_SCALE 记下已转换的比例，避免重复转换
用法: cadenv/bin/python3 fullscale.py <_图.dxf …>    (出图 Sheet.save 里自动调用)"""
import re, sys
import ezdxf
from ezdxf.math import Matrix44

NUM = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)')

def sheet_scale(doc):
    """标题栏"比例"格里的比例：'1:1.5' → 1.5；'2:1' → 0.5"""
    m = doc.modelspace(); pw = max((e.dxf.insert.x for e in m.query('TEXT')), default=420)
    lab = next((e for e in m.query('TEXT') if e.dxf.text == '比例' and e.dxf.insert.y < 62), None)
    if lab is None: return None
    x, y = lab.dxf.insert.x, lab.dxf.insert.y - 7
    for e in m.query('TEXT'):
        p = e.dxf.insert
        if abs(p.x - x) < 1 and abs(p.y - y) < 1:
            g = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*', e.dxf.text)
            if g: return float(g.group(2)) / float(g.group(1))
    return None

def _meas(e):
    try: return float(e.get_measurement())
    except Exception: return None

def view_scale(e, S, known):
    """这个尺寸所在视图的比例：尺寸文字里的数 ÷ 图纸上量的长度"""
    t = e.dxf.get('text') or ''; v = _meas(e)
    if not v or v < 1e-6 or t in ('', '<>'): return S
    if e.dimtype in (3,): pass                                        # 直径：measurement 就是直径
    nums = [float(n) for n in NUM.findall(t.replace('×', ' ').replace('x', ' '))]
    best = None
    for s in [S] + sorted(known, key=lambda k: abs(k - S)):
        for n in nums:
            for mul in ((1, 2, 0.5) if e.dimtype in (3, 4) else (1,)):
                if abs(n - v * mul * s) <= max(0.02 * n, 0.06): return s
        if best is None: best = s
    r = [n / v for n in nums if n > 0]
    return min(r, key=lambda k: abs(k - S)) if r and len(nums) == 1 and abs(nums[0] / v - S) > 0.05 * S else S

def convert(path, S=None, out=None):
    doc = ezdxf.readfile(path); hv = doc.header.custom_vars
    if hv.has_tag('AIPS_SCALE'): return float(hv.get('AIPS_SCALE')), 0
    S = S or sheet_scale(doc)
    if not S: return None, 0                                           # 没有标题栏比例：不动
    m = doc.modelspace()
    dims = list(m.query('DIMENSION'))
    known = set()
    for e in dims:                                                     # 纯数字尺寸 → 各视图比例
        t = (e.dxf.get('text') or '').strip(); v = _meas(e)
        if v and re.fullmatch(r'\d+(\.\d+)?', t) and float(t) > 0:
            k = float(t) / v
            if not any(abs(k - q) < 0.01 * q for q in known): known.add(round(k, 4))
    vs = {id(e): view_scale(e, S, known) for e in dims}
    if abs(S - 1) > 1e-9:
        M = Matrix44.scale(S, S, S)
        for e in list(m):
            try: e.transform(M)
            except Exception as ex: print('  不能缩放', e.dxftype(), repr(ex)[:60])
    nfix = 0
    for e in dims:
        if e.dimtype in (2, 5): continue                               # 角度尺寸不受比例影响
        f = vs[id(e)] / S
        if abs(f - 1) > 1e-3:
            ov = e.override(); ov['dimlfac'] = round(f, 6); ov.commit(); nfix += 1
    for ds in doc.dimstyles: ds.dxf.dimscale = S
    doc.header['$DIMSCALE'] = S; doc.header['$LTSCALE'] = S
    hv.append('AIPS_SCALE', fmt(S))
    doc.saveas(out or path)
    return S, nfix

def read_sheet(f):
    """自检/配图用：读 1:1 的 DXF 再缩回图纸坐标(自检的阈值都按图纸 mm)"""
    doc = ezdxf.readfile(f); hv = doc.header.custom_vars
    S = float(hv.get('AIPS_SCALE')) if hv.has_tag('AIPS_SCALE') else 1.0
    if abs(S - 1) > 1e-9:
        M = Matrix44.scale(1 / S, 1 / S, 1 / S)
        for e in list(doc.modelspace()):
            try: e.transform(M)
            except Exception: pass
    return doc

def fmt(v): return ('%.4f' % v).rstrip('0').rstrip('.')

if __name__ == '__main__':
    for f in sys.argv[1:]:
        try:
            S, n = convert(f)
            if S is None: print('%s  没有标题栏比例，跳过' % f.split('/')[-1]); continue
            print('%s  1:%s  局部比例尺寸 %d' % (f.split('/')[-1], fmt(S), n))
        except Exception as ex: print('失败', f, repr(ex)[:120])
