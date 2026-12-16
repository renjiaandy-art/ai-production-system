"""原图预览：把客户原图 PDF 每一页渲染成灰度 PNG(长边 6000px)，写 web/d/<code>/dwprev/{<no>.png, <no>_p2.png…, index.json}
index.json: {图号: [[宽pt, 高pt], …每页一项]}。用法: cadenv/bin/python3 pipe/dwprev.py <代号>...
源 PDF: projects/<代号>/out/drawing/<代号>/*.pdf"""
import fitz, json, os, sys, glob
RKM = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); PX = 6000
for code in sys.argv[1:]:
    out = os.path.join(os.environ.get('RK_PREVIEW_DIR') or '%s/web/d/%s' % (RKM, code),'dwprev'); os.makedirs(out, exist_ok=True); ix = {}; n = 0
    for f in sorted(glob.glob('%s/out/drawing/%s/*.pdf' % (os.environ.get('RK_ROOT') or RKM+'/projects/'+code,code))):
        no = os.path.basename(f)[:-4]; ix[no] = []
        for k, pg in enumerate(fitz.open(f), 1):
            r = pg.rect; sc = PX / max(r.width, r.height)
            if max(r.width, r.height) < 1300: sc = max(sc, 4.0)            # A4/A3 小图保证清晰
            pg.get_pixmap(matrix=fitz.Matrix(sc, sc), colorspace=fitz.csGRAY).save('%s/%s.png' % (out, no if k == 1 else '%s_p%d' % (no, k)))
            ix[no].append([round(r.width, 2), round(r.height, 2)]); n += 1
    json.dump(ix, open(out + '/index.json', 'w'))
    print(code, len(ix), '张原图', n, '页预览')
