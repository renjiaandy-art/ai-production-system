"""裁图看图：python pdfcrop.py <pdf> <页码从1起> <x0> <y0> <x1> <y1> <dpi> <out.png>
x0..y1 是页面比例(0~1)，左上为 0,0。整页概览用 0 0 1 1 25；看细节把区域缩小、dpi 提高(100~200)。
另：python pdfcrop.py <pdf> info  → 页数和每页尺寸(mm)"""
import sys, pymupdf as fitz
d = fitz.open(sys.argv[1])
if sys.argv[2] == 'info':
    for i, p in enumerate(d): print(i + 1, round(p.rect.width / 72 * 25.4), 'x', round(p.rect.height / 72 * 25.4), 'mm')
    raise SystemExit
pg = d[int(sys.argv[2]) - 1]; x0, y0, x1, y1 = map(float, sys.argv[3:7]); W, H = pg.rect.width, pg.rect.height
pg.get_pixmap(dpi=int(sys.argv[7]), clip=fitz.Rect(x0 * W, y0 * H, x1 * W, y1 * H)).save(sys.argv[8]); print('ok', sys.argv[8])
