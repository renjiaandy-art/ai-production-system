"""原图预览：把 web/d/<code> 用到的客户原图 PDF 渲染成 6000px 灰度 PNG，写 web/d/<code>/dwprev/{<no>.png, index.json}
用法: cadenv/bin/python3 pipe/dwprev.py <代号>...   (源 PDF: projects/<代号>/out/drawing/<代号>/*.pdf)"""
import fitz, json, os, sys, glob
RKM = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); PX = 6000
for code in sys.argv[1:]:
    out = '%s/web/d/%s/dwprev' % (RKM, code); os.makedirs(out, exist_ok=True); ix = {}
    for f in sorted(glob.glob('%s/projects/%s/out/drawing/%s/*.pdf' % (RKM, code, code))):
        no = os.path.basename(f)[:-4]; pg = fitz.open(f)[0]; r = pg.rect
        sc = PX / max(r.width, r.height)
        if max(r.width, r.height) < 1300: sc = max(sc, 4.0)            # A4/A3 小图保证清晰
        pg.get_pixmap(matrix=fitz.Matrix(sc, sc), colorspace=fitz.csGRAY).save('%s/%s.png' % (out, no))
        ix[no] = [round(r.width, 2), round(r.height, 2)]
    json.dump(ix, open(out + '/index.json', 'w'))
    print(code, len(ix), '张原图预览')
