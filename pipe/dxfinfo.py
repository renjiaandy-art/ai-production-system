import sys, ezdxf, collections
from ezdxf import bbox
for f in sys.argv[1:]:
    doc = ezdxf.readfile(f); ms = doc.modelspace()
    c = collections.Counter((e.dxftype(), e.dxf.layer, e.dxf.color) for e in ms)
    circ = collections.Counter(round(e.dxf.radius * 2, 1) for e in ms if e.dxftype() == 'CIRCLE')
    geo = [e for e in ms if e.dxftype() in ('LINE', 'ARC', 'CIRCLE', 'LWPOLYLINE', 'POLYLINE', 'SPLINE')]
    b = bbox.extents(geo)
    print('##', f.split(' - ')[-1], '| bbox %.1f x %.1f' % (b.size.x, b.size.y) if b.has_data else '')
    print('   ', dict(c.most_common(8)))
    print('    holes', dict(circ.most_common(6)), '| units', doc.header.get('$INSUNITS'))
