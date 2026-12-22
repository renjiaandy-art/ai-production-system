"""Continuous swept round bars located in the local coordinates of their host plate."""
from pathlib import Path
import json, math, numpy as np
import cadquery as cq
from OCP.gp import gp_Trsf
from asm3d import rot_from_euler

def write(f,a):
    f.write_text(json.dumps(a,ensure_ascii=False,separators=(',',':')))

def shape(item,thickness=0):
    w,h,r,d=item['width'],item['height'],item['inside'],item['diameter']
    x,y=item['center']
    a=d/2; b=r+a; stem=h-b-a; span=w-2*(a+b)
    if min(r,a,span,stem)<=0: raise ValueError('Invalid bend dimensions')
    pt=(x,y-w/2,thickness)
    path=(cq.Workplane('YZ',origin=pt).moveTo(a,0).lineTo(a,stem)
          .radiusArc((a+b,h-a),b).lineTo(w-a-b,h-a)
          .radiusArc((w-a,stem),b).lineTo(w-a,0))
    s=cq.Workplane('XY',origin=(x,y-w/2+a,thickness)).circle(a).sweep(path).val()
    bb=s.BoundingBox()
    if not (s.isValid() and len(s.Solids())==1 and sorted(f.geomType() for f in s.Faces())==['CYLINDER']*3+['PLANE']*2+['TORUS']*2
            and np.allclose([bb.xlen,bb.ylen,bb.zlen],[d,w,h],rtol=0,atol=.0001)
            and abs(s.Volume()-math.pi*a*a*(2*stem+span+math.pi*b))<.001):
        raise ValueError('Expected one continuous U-bend')
    return s.Solids()[0]

def place(s,plate):
    m=np.column_stack([rot_from_euler(plate['rot']),plate['pos']])
    t=gp_Trsf();t.SetValues(*m.ravel())
    return s.moved(cq.Location(t))

def apply(code,directory,spec):
    d=Path(directory)
    stp=d/'stp';stp.mkdir(exist_ok=True)
    geo=json.loads((d/'geo.json').read_text())
    inst=json.loads((d/'inst.json').read_text());rows=inst['inst']
    mj=json.loads((d/'mesh.json').read_text())
    buf=(d/'mesh.bin').read_bytes()
    pp,tt=buf[:mj['posBytes']],buf[mj['posBytes']:]
    new={};discard=set()
    for path,sp in spec['parts'].items():
        if 'round_handle' not in sp: continue
        ref=sp['round_handle']['plate']
        (host,)=[i[0] for i in rows if i[1]==ref]
        (plate,)=geo[host]
        old=[i for i in rows if i[1]==path]; n=len(sp['inst'])
        if not old or not n or plate['type']!='extrude':raise ValueError('Check handle plate')
        name=old[0][0].split('~')[0]
        # The old model used one assembly instance per straight segment.
        for i in old:
            for v in geo.pop(i[0],[]):
                if 'm' in v:discard.add(v['m'])
        for key in list(geo):
            if key.startswith(name+'~a'):geo.pop(key)
        for fn in stp.glob(name+'_a*.step'):
            if fn.stem.split('_a')[-1].isdigit() and int(fn.stem.split('_a')[-1])>=n:fn.unlink()
        discard.update(k for k in mj['parts'] if k.startswith(('pr:'+path+':','handle:'+path+':')))
        at=rows.index(old[0]);rows[:]=[i for i in rows if i[1]!=path]
        for k,it in enumerate(sp['inst']):
            args=dict(sp['round_handle'],**it)
            s=place(shape(args,plate['depth']),plate)
            fn='stp/'+name+'_a%d.step'%k
            s.exportStep(str(d/fn))
            v,t=s.tessellate(.008,.12)
            mk='handle:%s:%d'%(path,k);key=name+'~a%d'%k
            new[mk]=(np.array([p.toTuple() for p in v],np.float32),np.array(t,np.uint32))
            geo[key]=[dict(type='mesh',m=mk,step=code+'/'+fn,mat='steel',pos=[0,0,0],rot=[0,0,0])]
            if k==0:geo[name]=geo[key]
            occ=old[0][2].rsplit('#',1)[0]+'#'+str(k)
            rows.insert(at+k,[key,path,occ,[0,0,0],[0,0,0]])
    if not new:return
    parts={};p=bytearray();t=bytearray()
    for k,(a,n,b,m) in mj['parts'].items():
        if k in discard:continue
        parts[k]=[len(p)//4,n,len(t)//4,m]
        p.extend(pp[a*4:(a+n*3)*4]);t.extend(tt[b*4:(b+3*m)*4])
    for k,(v,i) in new.items():
        parts[k]=[len(p)//4,len(v),len(t)//4,len(i)]
        p.extend(v.tobytes());t.extend(i.tobytes())
    mj.update(parts=parts,posBytes=len(p))
    (d/'mesh.bin').write_bytes(p+t)
    write(d/'mesh.json',mj);write(d/'inst.json',inst);write(d/'geo.json',geo)
