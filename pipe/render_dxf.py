"""原图 DXF → PDF（原图标签页用）：python render_dxf.py <DXF目录> <PDF目录>；文件名取第一个空格前的图号"""
import sys, os, glob, traceback, matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from ezdxf import recover, bbox
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
matplotlib.rcParams['pdf.fonttype'] = 42
src, dst = sys.argv[1], sys.argv[2]; os.makedirs(dst, exist_ok=True); ok = bad = 0
def good(e, doc):
    t = e.dxftype()
    if t == 'INSERT': return e.dxf.name in doc.blocks
    if t == 'DIMENSION': return (e.dxf.get('geometry') or '') in doc.blocks
    return True
for f in sorted(glob.glob(src + '/*.dxf')):
    no = os.path.basename(f).split(' ')[0].rsplit('.', 1)[0]; out = '%s/%s.pdf' % (dst, no)
    if os.path.exists(out): continue
    try:
        doc, _ = recover.readfile(f); msp = doc.modelspace()
        for st in doc.styles:
            st.dxf.font = 'simhei.ttf'
            if st.dxf.hasattr('bigfont'): st.dxf.discard('bigfont')
        ents = [e for e in msp if good(e, doc)]
        ext = bbox.extents(ents, fast=True); w, h = max(ext.size.x, 1), max(ext.size.y, 1)
        W = 16.54; H = min(max(W * h / w, 4), 40)
        fig = plt.figure(figsize=(W, H)); ax = fig.add_axes([0, 0, 1, 1])
        Frontend(RenderContext(doc), MatplotlibBackend(ax), config=Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)).draw_entities(ents)
        ax.set_aspect('equal'); ax.axis('off'); fig.savefig(out); plt.close(fig); ok += 1; print('ok', no, flush=True)
    except Exception as e:
        bad += 1; print('ERR', f, str(e)[:200], flush=True)
print('done', ok, 'fail', bad)
