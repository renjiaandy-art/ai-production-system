"""Install verified one-piece folded parts from customer BREP, after assembly placement."""
from pathlib import Path
import json
import numpy as np

def apply(root, code, directory, spec):
    use={p:s['formed_brep'] for p,s in spec['parts'].items() if 'formed_brep' in s}
    if not use:return
    import cadquery as cq
    d=Path(directory)
    geo=json.loads((d/'geo.json').read_text())
    rows=json.loads((d/'inst.json').read_text())['inst']
    # 整套都是可拉伸平板时还没有网格文件，从空索引开始
    has_mesh=(d/'mesh.json').is_file()
    index=json.loads((d/'mesh.json').read_text()) if has_mesh else dict(parts={},posBytes=0)
    buf=(d/'mesh.bin').read_bytes() if has_mesh else b''
    positions=buf[:index['posBytes']]
    triangles=buf[index['posBytes']:]
    for path,part in spec['parts'].items():
        if 'seating_points' not in part:continue
        (key,)=[row[0] for row in rows if row[1]==path]
        shape=geo[key][0]
        for old,nominal in part['seating_points']:
            pts=[pt for pt in shape['profile'] if np.linalg.norm(np.subtract(pt,old))<.001]
            if not pts and nominal in shape['profile']:continue
            if len(pts)!=1:raise ValueError('Recheck support clearance '+path)
            pts[0][:]=nominal
            if shape.get('m') in index['parts']:
                offset,n,_,_=index['parts'][shape['m']]
                vec=np.frombuffer(positions,np.float32).copy()
                sub=vec[offset:offset+3*n].reshape(n,3)
                use_pt=np.all(np.isclose(sub[:,:2],old,atol=.0002,rtol=0),axis=1)
                if not use_pt.any():raise ValueError('Recheck seating mesh '+path)
                sub[use_pt,:2]=nominal
                positions=vec.tobytes()
    for path,v in use.items():
        (key,)=[row[0] for row in rows if row[1]==path]
        name=key.split('~')[0]
        import hashlib
        src=Path(root)/'cust3d'/'parts'/(path+'.brep')
        if 'sha256' in v and hashlib.sha256(src.read_bytes()).hexdigest()!=v['sha256']:
            raise ValueError('Changed customer reference '+path)
        if 'override_sha256' in v:
            src=Path(root)/'overrides'/'formed'/(path+'.brep')
            if hashlib.sha256(src.read_bytes()).hexdigest()!=v['override_sha256']:
                raise ValueError('Changed formed revision '+path)
        s=cq.Shape.importBrep(str(src)).translate(tuple(v['translation']))
        b=s.BoundingBox()
        if not (len(s.Solids())==1 and s.isValid() and abs(s.Volume()-v['volume'])<.001 and np.allclose([b.xmin,b.ymin,b.zmin,b.xmax,b.ymax,b.zmax],v['bounds'],atol=.001,rtol=0)):
            raise ValueError('Recheck customer solid before publishing '+path)
        web=s.rotate((0,0,0),(1,0,0),-90)
        fn='stp/'+name+'_a0.step'
        (d/'stp').mkdir(exist_ok=True)
        web.exportStep(str(d/fn))
        V,T=web.tessellate(.03,.24) if len(s.Faces()) > 500 else web.tessellate(.008,.075)
        p=np.array([a.toTuple() for a in V],np.float32)
        t=np.asarray(T,np.uint32)
        mk='formed:'+path
        parts=index['parts']
        if mk in parts:
            # Rebuild the position and triangle streams without the previous version.
            po=io=0; pp=[]; tt=[]
            del parts[mk]
            for k,(a,n,j,m) in parts.items():
                pp.append(positions[a*4:(a+3*n)*4]);tt.append(triangles[j*4:(j+3*m)*4])
                parts[k]=[po,n,io,m];po+=3*n;io+=3*m
            positions=b''.join(pp);triangles=b''.join(tt)
        parts[mk]=[len(positions)//4,len(p),len(triangles)//4,len(t)]
        positions+=p.tobytes();triangles+=t.tobytes()
        item=dict(type='mesh',m=mk,step=code+'/'+fn,mat='steel',pos=[0,0,0],rot=[0,0,0])
        geo[key]=[item]
        geo[name]=[item]
    index['posBytes']=len(positions)
    (d/'mesh.bin').write_bytes(positions+triangles)
    (d/'mesh.json').write_text(json.dumps(index))
    (d/'geo.json').write_text(json.dumps(geo,ensure_ascii=False,separators=(',',':')))
