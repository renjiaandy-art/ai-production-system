"""原图 PDF 有效内容范围(去掉大片空白)：写进 web/d/<项目>/dwbox.json，查看器按此裁切显示（不改 PDF 文件本身）"""
import pymupdf, json, glob, os, numpy as np
import os as _os; RKR = _os.environ.get('RK_ROOT', '/root/rk')
import sys
for code in (sys.argv[1:] or ['CAB210', 'CAB360']):
    out = {}
    for f in sorted(glob.glob(RKR + '/out/drawing/%s/*.pdf' % code)):
        d = pymupdf.open(f); p = d[0]; z = 0.25; pm = p.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csGRAY)
        a = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.width); ink = a < 235
        if not ink.any(): continue
        B = 6; H, Wd = ink.shape; g = ink[:H // B * B, :Wd // B * B].reshape(H // B, B, Wd // B, B).sum(axis=(1, 3))   # 粗网格
        lab = np.zeros(g.shape, int); n = 0; sizes = {}
        for (i, j) in zip(*np.nonzero(g)):
            if lab[i, j]: continue
            n += 1; st = [(i, j)]; lab[i, j] = n; tot = 0
            while st:
                y, x = st.pop(); tot += g[y, x]
                for dy in (-2, -1, 0, 1, 2):
                    for dx in (-2, -1, 0, 1, 2):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < g.shape[0] and 0 <= xx < g.shape[1] and g[yy, xx] and not lab[yy, xx]: lab[yy, xx] = n; st.append((yy, xx))
            sizes[n] = tot
        if not sizes: continue
        big = max(sizes.values()); keep = [k for k, v in sizes.items() if v >= max(big * 0.02, 30)]   # 去掉离群的零星图元
        if not keep: continue
        m = np.isin(lab, keep); ys, xs = np.nonzero(m); ys = np.concatenate([ys * B, ys * B + B - 1]); xs = np.concatenate([xs * B, xs * B + B - 1])
        W, H = p.rect.width, p.rect.height; m = 6
        box = [max(0, xs.min() / z - m), max(0, ys.min() / z - m), min(W, (xs.max() + 1) / z + m), min(H, (ys.max() + 1) / z + m)]
        out[os.path.basename(f)[:-4]] = [round(v, 1) for v in box] + [round(W, 1), round(H, 1), p.rotation]
    json.dump(out, open(RKR + '/mes/web/d/%s/dwbox.json' % code, 'w'))
    fr = [ (b[2]-b[0])*(b[3]-b[1])/(b[4]*b[5]) for b in out.values()]
    if not fr: print(code, '本批无可识别的原图页面'); continue
    print(code, len(out), '平均有效面积占比 %.0f%%' % (100 * sum(fr) / len(fr)), '最小 %.0f%%' % (100*min(fr)))
