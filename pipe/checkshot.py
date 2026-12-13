"""自检报告配图：把 drawcheck.json 里的问题位置用红圈标在 PDF 上(像工程师批注那样)
用法: python3 checkshot.py <代号> <图名(不含 _图.dxf)>... [--codes T1,T2] [--out dir] [--crop]"""
import os, sys, json, fitz, glob
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE)
def page_of(code, sheet):
    b = sheet[:-len('_图.dxf')]; pg = 0
    for suf in ('_孔位', '_展开'):
        if b.endswith(suf): b = b[:-len(suf)]; pg = 1
    return '%s/projects/%s/out/prod/%s/%s.pdf' % (RKM, code, code, b), pg
def shot(code, sheet, iss, out, crop=False, dpi=110):
    """直接从这一张的 DXF 渲染(和 PDF 同一套渲染)，问题位置画红圈 + 编号"""
    import ezdxf, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration
    f = '%s/projects/%s/out/prod/%s/%s' % (RKM, code, code, sheet)
    if not os.path.exists(f): return None
    sys.path.insert(0, HERE); from fullscale import read_sheet; d = read_sheet(f); m = d.modelspace()
    xs = [p for e in m.query('LWPOLYLINE') if e.dxf.layer == 'FRAME' for p in e.get_points('xy')]
    PW = max([p[0] for p in xs] or [420]); PH = max([p[1] for p in xs] or [297])
    fig = plt.figure(figsize=(PW / 25.4, PH / 25.4)); ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, LineweightPolicy
    for ly in d.layers: ly.color = 5 if ly.dxf.name == 'LEAD' else 7
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, lineweight_policy=LineweightPolicy.ABSOLUTE, lineweight_scaling=72 / 25.4, min_lineweight=0.3)
    Frontend(RenderContext(d), MatplotlibBackend(ax), config=cfg).draw_layout(m, finalize=False)
    for i in iss:
        x, y = i['at']
        if x == 0 and y == 0: continue
        ax.add_patch(plt.Circle((x + 2, y + 1.5), 4.5, fill=False, color='red', lw=1.5)); ax.text(x + 7, y + 4, i['code'], color='red', fontsize=7)
    gl = [i for i in iss if i['at'] == [0, 0]]
    for n, i in enumerate(gl): ax.text(30, PH - 12 - 5 * n, '%s %s' % (i['code'], i['msg']), color='red', fontsize=8, fontname='Arial Unicode MS')
    ax.set_xlim(0, PW); ax.set_ylim(0, PH); ax.set_aspect('equal'); fig.patch.set_facecolor('white')
    fig.savefig(out, dpi=dpi, facecolor='white'); plt.close(fig); return out

if __name__ == '__main__':
    code = sys.argv[1]; names = [a for a in sys.argv[2:] if not a.startswith('--')]
    codes = None; outd = '/tmp/r10d/shots'
    for a in sys.argv:
        if a.startswith('--codes='): codes = a.split('=')[1].split(',')
        if a.startswith('--out='): outd = a.split('=')[1]
    os.makedirs(outd, exist_ok=True)
    rep = json.load(open('%s/projects/%s/check/drawcheck.json' % (RKM, code)))
    if '--all' in sys.argv:                                              # 全部图张(给视觉审查)：没问题的也出图
        for f in sorted(glob.glob('%s/projects/%s/out/prod/%s/*_图.dxf' % (RKM, code, code))):
            rep.setdefault(os.path.basename(f), [])
    for sh, iss in rep.items():
        if names and not any(n in sh for n in names): continue
        if codes: iss = [i for i in iss if i['code'] in codes]
        if not iss and '--all' not in sys.argv: continue
        o = shot(code, sh, iss, '%s/%s.png' % (outd, sh[:-len('_图.dxf')]))
        if o: print(o)
