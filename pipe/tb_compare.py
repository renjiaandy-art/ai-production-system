"""AI生产系统 · 模型投影对照原图(自检)：每个零件的三维实体投影出 主视/俯视/侧视/轴测，和客户原图并排，少线条一眼就能看出来
用法: cadenv/bin/python3 tb_compare.py <订单代号> [零件号 …]
输出: projects/<代号>/out/compare/<零件号>.png 和 <代号>_模型投影对照原图.pdf(每个零件一页)
工程师 12-12：三维建好后投影一下拿去与原图比对，少线条立刻就能发现问题"""
import os, sys, json, glob
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import tb_model as T, proj3d as PJ
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
matplotlib.rcParams['font.sans-serif'] = ['PingFang SC', 'Heiti SC', 'Arial Unicode MS']; matplotlib.rcParams['axes.unicode_minus'] = False
import fitz

VIEWS = [('主视', (0, -1, 0), (0, 0, 1)), ('俯视', (0, 0, 1), (0, 1, 0)), ('侧视', (-1, 0, 0), (0, 0, 1)), ('轴测', (1, -1.2, 0.9), (0, 0, 1))]
PLATE_VIEWS = [('主视(板面)', (0, 0, 1), (0, 1, 0)), ('侧视(板厚)', (-1, 0, 0), (0, 1, 0)), ('俯视', (0, 1, 0), (0, 0, -1)), ('轴测', (1, -1, 1.2), (0, 1, 0))]

def page(code, P, s, kind, dwg, out):
    fig = plt.figure(figsize=(22, 10)); gs = fig.add_gridspec(2, 4)
    ax0 = fig.add_subplot(gs[:, :2]); ax0.axis('off')
    if dwg and os.path.exists(dwg):
        d = fitz.open(dwg); p = d[0]; z = 1600 / p.rect.width; pix = p.get_pixmap(matrix=fitz.Matrix(z, z), colorspace=fitz.csGRAY)
        ax0.imshow(np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w), cmap='gray'); ax0.set_title('原图 ' + os.path.basename(dwg), fontsize=11)
    else: ax0.text(0.5, 0.5, '没有客户零件图', ha='center', fontsize=16)
    for i, (nm, e, u) in enumerate(PLATE_VIEWS if kind == 'plate' else VIEWS):
        a = fig.add_subplot(gs[i // 2, 2 + i % 2]); v = PJ.hlr(s, e, u)
        for pl in v['hid']: a.plot(*np.array(pl).T, color='#bbb', lw=0.5, ls='--')
        for pl in v['vis']: a.plot(*np.array(pl).T, 'k', lw=0.8)
        a.set_aspect('equal'); a.set_title('模型' + nm, fontsize=11); a.tick_params(labelsize=7)
    fig.suptitle('%s  %s  %s —— 模型投影对照原图(看线条是否一一对上)' % (P['code'], P['zh'], P['name']), fontsize=14)
    fig.tight_layout(); fig.savefig(out, dpi=70); plt.close(fig)

def main(code, only=None):
    R = '%s/projects/%s' % (T.RKM, code); root = json.load(open('%s/work/%s.json' % (R, code)))['root']
    lib = json.load(open(T.CFG + '/tb_parts.json'))
    dxfs = sorted(glob.glob(T.RKM + '/projects/_src/塔臂 */**/*.dxf', recursive=True) + glob.glob(T.RKM + '/projects/_src/塔臂 */**/*.DXF', recursive=True))
    dxfs = [f for f in dxfs if not any(k in os.path.basename(f) for k in ('验具', '检具', '工装'))]
    src = next(d for d in glob.glob(T.RKM + '/projects/_src/*') if code in os.path.basename(d)); dxfs.sort(key=lambda f: (src not in f, f))
    OD = R + '/out/compare'; os.makedirs(OD, exist_ok=True); pngs = []; seen = set()
    for S in root['kids']:
        for P in S['kids']:
            no = P['code']
            if no in seen or no not in lib or (only and no not in only): continue
            seen.add(no); g = T.order_params(R, code, no, lib[no])
            s = T.make_part(no, g, dxfs); kind = 'plate' if g['type'] in ('plate', 'box') else 'other'
            dw = '%s/out/drawing/%s/%s.pdf' % (R, code, no)
            # 工厂图(带"工厂"字样的)优先：它是车间实际用的成品图
            fac = [f for f in glob.glob(src + '/**/%s*工厂*.pdf' % no, recursive=True)]
            out = '%s/%s.png' % (OD, no); page(code, P, s, kind, fac[0] if fac else dw, out); pngs.append(out); print(' ', no, P['zh'])
    doc = fitz.open()
    for f in pngs:
        from PIL import Image; import io                                 # JPEG 压缩，整本 PDF 控制在几 MB
        im = Image.open(f).convert('L'); bio = io.BytesIO(); im.save(bio, 'JPEG', quality=70)
        pg = doc.new_page(width=im.width, height=im.height); pg.insert_image(pg.rect, stream=bio.getvalue())
    pdf = '%s/%s_模型投影对照原图.pdf' % (OD, code); doc.save(pdf); print(code, '对照页', len(pngs), pdf)
    return pngs

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:] or None)
