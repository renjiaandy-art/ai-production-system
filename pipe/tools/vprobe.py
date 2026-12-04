# vprobe.py pdf page x0 y0 x1 y1  (page fractions) -> stats of vector paths in region: widths, colors, counts
import sys, fitz, collections
d = fitz.open(sys.argv[1]); pg = d[int(sys.argv[2]) - 1]; W, H = pg.rect.width, pg.rect.height
x0, y0, x1, y1 = [float(v) for v in sys.argv[3:7]]; R = fitz.Rect(x0 * W, y0 * H, x1 * W, y1 * H)
st = collections.Counter(); ex = {}
for p in pg.get_drawings():
    if not R.contains(p['rect']): continue
    k = (round(p.get('width') or 0, 2), p.get('color') and tuple(round(c, 2) for c in p['color']), p.get('fill') is not None, p.get('dashes') not in (None, '[] 0'))
    kinds = ''.join(sorted(set(i[0] for i in p['items'])))
    st[(k, kinds)] += 1; ex.setdefault((k, kinds), p['rect'])
for (k, kinds), n in st.most_common(25): print(n, 'w=%s col=%s fill=%s dash=%s' % k, kinds, ex[(k, kinds)])
print('page pt', W, H, 'mm/pt', 25.4 / 72)
