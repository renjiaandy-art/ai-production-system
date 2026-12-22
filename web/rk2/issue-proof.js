/* Issue evidence uses source references and an independent display layer. */
(() => {
  const esc = v => RKU.esc(v);
  const base = code => '/d/'+encodeURIComponent(code)+'/issue-v8/';
  const preview = new Map();
  const uri = (code,p) => '#/n/'+encodeURIComponent(code)+'/'+encodeURIComponent(p)+'?tab='+encodeURIComponent('建模说明');
  const ext = (url,label,style='') => '<a class="'+style+'" href="'+esc(RKRead.urlFor(url))+'" target="_blank" rel="noopener">'+esc(label)+' ↗</a>';
  async function load(b,items) {
    const index=await fetch(base(b.code)+'index.json?v=8b',{cache:'no-cache'}).then(r=>r.ok?r.json():{}).catch(()=>({}));
    for(const it of items){
      const x=index[it.id];
      if(x && x.title===it.title && x.question===it.text && it.paths.every(p=>x.rows.some(r=>r.p===p))){
        it.proof=x;
        continue;
      }
      const paths=it.paths.length ? it.paths : [b.order.find(o=>it.no&&[o.no,o.dwr,o.dw].includes(it.no))?.p??''];
      const rows=paths.map(p=>{
        const o=b.by[p],links=[];
        if(!o)return {p,n:'未匹配到 BOM，请核对序号',links};
        const dw=o.dw||o.dwr;
        if(dw)links.push([(o.dw?'原图 ':'上级图 ')+dw,RKDOC.fileUrl(b.code,dw)]);
        for (const f of o.prod?.files||[]){
          const key='prod/'+b.code+'/'+f.f;
          links.push([f.label||f.f,RKDOC.fileUrl(b.code,key)]);
          if(f.cut&&!f.nodxf&&!o.blockCut) links.push(['DXF '+f.f,'/api/file?key='+encodeURIComponent(key+'.dxf')]);
          if(f.step)links.push(['STEP','/d/'+b.code+'/'+f.step]);
        }
        return {p,n:o.n,links};
      });
      it.proof={rows,refs:[],views:[],dynamic:true,action:it.paths.length?'请核对下方零件和相应图纸。红圈标出相关部件范围。':'这条问题未指定零件，先查看总装和项目资料。'};
    }
  }
  function figure(code,a) {
    const url=a.url||uri(code,a.p);
    const [x,y,rx,ry]=a.ring;
    const img=a.img||base(code)+encodeURIComponent(a.file)+'?v=8b';
    const frame='<span class="evFrame"><img loading="lazy" src="'+esc(img)+'" alt="'+esc(a.label)+'"><span class="evRing" style="left:'+x+'%;top:'+y+'%;width:'+2*rx+'%;height:'+2*ry+'%"></span></span>';
    return '<figure class="evView"><button type="button" class="evZoom" aria-label="放大 '+esc(a.label)+'">'+frame+'<span class="evPlus" aria-hidden="true">＋</span></button><figcaption><b>'+esc(a.label)+'</b>'+ext(url,a.kind==='paper'?(a.page?'图纸 P'+a.page:'DXF'):'三维')+'</figcaption></figure>';
  }
  function row(code,r){
    const links=r.links.map(([name,u])=>ext(u,name)).join('');
    return '<div class="evRow">'+ext(uri(code,r.p),'三维 · '+(r.p||'总装')+' '+r.n,'evPart')+'<span class="evLinks">'+(links||ext('#/n/'+code+'/'+encodeURIComponent(r.p)+'?tab='+encodeURIComponent('原图'),'查看 BOM 资料'))+'</span></div>';
  }
  function card(code,it){
    const data=it.proof;if(!data)return '';
    const {views,refs,rows}=data;
    const files=rows.map(r=>row(code,r));
    const ref=refs.map(([label,url,t])=>ext(url,t?label+'　'+t:label,t?'evCell':'evRef')).join('');
    const more=files.length>3 ? '<details><summary>再看 '+(files.length-3)+' 个相关位置</summary>'+files.slice(3).join('')+'</details>':'';
    return '<section class="ev">'+
      '<div class="evTask"><strong>请核对</strong><span>'+esc(data.action)+'</span></div>'+
      '<div class="evMedia">'+(views.length?views.map(a=>figure(code,a)).join(''):'<span class="evAuto">正在生成部件预览…</span>')+'</div>'+
      '<div class="evAssets"><strong>相关文件与模型</strong>'+ref+'</div>'+files.slice(0,3).join('')+more+'</section>';
  }
  function bind(root,code,items){
    const byId=new Map(items.map(i=>[String(i.id),i]));
    const tasks=[];
    for(const e of root.querySelectorAll('.evAuto')){
      const it=byId.get(e.closest('.iss').dataset.id);
      for(const {p,n} of it.proof.rows)tasks.push({it,e,p,n});
    }
    if(!tasks.length)return;
    (async()=>{
      let worker;
      try{
        for(const {it,e,p,n} of tasks){
          if(!e.isConnected)continue;
          const key=code+'/'+p;
          if(!preview.has(key)){
            worker=worker||await projector(code);
            try{
              const info=worker.render({p});
              if(preview.size>=40)preview.delete(preview.keys().next().value);
              preview.set(key,{...info,p,label:(p||'总装')+' · '+n,kind:'model'});
            }catch{continue}
          }
          const view=preview.get(key);
          it.proof.views.push(view);
          e.insertAdjacentHTML('beforebegin',figure(code,view));
          await new Promise(r=>setTimeout(r,20));
        }
      }catch(e){console.warn('问题预览读取失败',e)}
      finally{
        worker?.dispose();
        for(const el of root.querySelectorAll('.evAuto')){
          if(el.parentNode.querySelector('.evView'))el.remove();
          else el.textContent='此处暂无可显示的三维预览，请打开下方资料核对。';
        }
      }
    })();
  }
  function zoom(btn){
    const all=[...btn.closest('.evMedia').querySelectorAll('figure')];
    let i=all.indexOf(btn.closest('figure'));
    const box=document.createElement('dialog');box.className='evDialog';
    box.innerHTML='<header><b></b><button type="button" aria-label="关闭">关闭 ×</button></header><div class="evStage"></div><footer><button>‹ 上一张</button><span></span><button>下一张 ›</button></footer>';
    const [close,prev,next]=box.querySelectorAll('button');
    function show(){
      const f=all[i],frame=f.querySelector('.evFrame').cloneNode(true);
      frame.querySelector('img').loading='eager';
      box.querySelector('.evStage').replaceChildren(frame);
      box.querySelector('header b').textContent=f.querySelector('b').textContent;
      box.querySelector('footer span').replaceChildren((i+1)+' / '+all.length+'　',f.querySelector('a').cloneNode(true));
      next.disabled=i===all.length-1;prev.disabled=!i;
    }
    prev.onclick=()=>{if(i){i--;show()}};next.onclick=()=>{if(i+1<all.length){i++;show()}};
    close.onclick=()=>box.close();
    box.onclick=e=>{if(e.target===box)box.close()};
    box.onkeydown=e=>{if(e.key==='ArrowLeft')prev.click();if(e.key==='ArrowRight')next.click()};
    box.onclose=()=>{box.remove();btn.focus({preventScroll:true})};
    document.body.appendChild(box);show();box.showModal();
  }
  document.addEventListener('click',e=>{
    const z=e.target.closest('.evZoom');
    if(z)zoom(z);
  });
  function print(root,title){
    const list=root.cloneNode(true);
    list.querySelectorAll('details').forEach(el=>el.open=true);
    list.querySelectorAll('img').forEach(el=>el.loading='eager');
    list.querySelectorAll('summary,.ih button,.evPlus,.evAuto').forEach(el=>el.remove());
    list.querySelectorAll('.evZoom').forEach(el=>el.replaceWith(el.firstElementChild));
    const w=window.open('','_blank');
    if(!w)return alert('请允许打开打印窗口');
    w.document.write('<!doctype html><html lang="zh"><meta charset="utf-8"><title>问题清单</title><link rel="stylesheet" href="/rk2/style.css"><link rel="stylesheet" href="/rk2/issue-proof.css?v=8b"><body class="evPrint"><h2>'+esc(title)+'</h2>'+list.innerHTML+'</body></html>');
    w.document.close();
    Promise.all([...w.document.images].map(im=>im.decode().catch(()=>{}))).then(()=>{if(!w.closed)w.print()});
  }
  window.RKProof={load,card,bind,print};
// Orthographic projection of the same mesh and occurrence transforms used by the BOM viewer.
async function projector(code) {
  const T=THREE, V3=T.Vector3, b=await RKU.book(code), m=await RKU.model(code);
  const host=document.createElement('div'), v=RK3D(host);
  v.setGeo(m.geo,m.mesh,m.ins.frontAxis);
  const r=new T.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
  r.setSize(960,560);r.setClearColor(0x192c41);
  const scene=new T.Scene(), root=new T.Group();
  scene.add(root,new T.HemisphereLight(0xffffff,0x778ba1,1.18));
  const light=new T.DirectionalLight(0xfff9ea,0.84);scene.add(light);
  const frame=new T.OrthographicCamera(-1,1,1,-1,.1,1e7);
  const bounds=objs=>objs.reduce((a,x)=>a.expandByObject(x.obj),new T.Box3());
  const prefix=(p,it)=>!p||it.p===p||it.p.startsWith(p+'.');
  const render=({p,keys,hit,context,all,axis})=>{
    const loc=m.ins.loc||{}, acc=m.ins.accessories?.find(a=>a.parent===p);
    let list=m.ins.list.filter(x=>prefix(p,x));
    if(keys) list=keys.map(k=>m.ins.list.find(x=>x.k===k)).filter(Boolean);
    else if(acc)list=m.ins.list.filter(x=>[acc.mesh,acc.support].includes(x.k));
    else {
      if(!list.length)list=loc[p]||Object.values(loc).flat().filter(x=>prefix(p,x));
      if(!list.length&&m.geo[b.by[p]?.pn])list=[{k:b.by[p].pn,p,t:[0,0,0],r:[0,0,0]}];
      if(!all&&p&&list[0]?.o){
        const seg=list[0].o.split('|'),i=seg.findIndex(s=>s.split('#')[0]===p);
        if(i>=0){const pre=seg.slice(0,i+1).join('|');list=list.filter(x=>x.o===pre||x.o.startsWith(pre+'|'))}
      }
      if(context)list=list.concat(m.ins.list.filter(x=>prefix(context,x)&&!prefix(p,x)));
    }
    root.clear();
    v.show(list.map(x=>({k:x.k,p:x.p,o:x.o,t:x.t,r:x.r})));
    const items=v.items();if(!items.length)throw Error('no geometry '+p);
    const main=items.filter(x=>acc?x.k===acc.mesh:prefix(p,x));
    v.paint(x=>main.includes(x)?0xffb443:0x669dc7);
    items.forEach(x=>root.add(x.obj));root.updateMatrixWorld(true);
    const focus=bounds(main.length?main:items),size=focus.getSize(new V3()),center=focus.getCenter(new V3());
    if(hit){center.fromArray(hit[0]);size.fromArray(hit[1]);}
    const dir=new V3(...(axis||(acc?[.86,.51,1]:[.82,.64,1]))).normalize();
    let up=new V3(0,1,0);
    if(!axis&&!acc&&!hit){
      const l=size.toArray(),small=l.indexOf(Math.min(...l)),big=l.indexOf(Math.max(...l));
      if(l[big]>l[small]*2){
        const a=[.38,.38,.38];a[small]=1;a[big]=.24;dir.fromArray(a).normalize();
        up=new V3().setComponent([0,1,2].find(i=>i!==small&&i!==big)??1,1);
      }
    }
    const right=up.clone().cross(dir).normalize();up=dir.clone().cross(right).normalize();
    const span=u=>Math.abs(u.x*size.x)+Math.abs(u.y*size.y)+Math.abs(u.z*size.z);
    const sx=Math.max(1,span(right)),sy=Math.max(1,span(up));
    const height=Math.max(sy,sx*560/960)*(hit?2.2:acc?1.68:1.48);
    frame.left=-(frame.right=height*960/1120);frame.bottom=-(frame.top=height/2);
    frame.position.copy(center).addScaledVector(dir,120000);frame.up.copy(up);frame.lookAt(center);
    frame.updateProjectionMatrix();light.position.copy(dir).addScaledVector(up,.76).addScaledVector(right,-.45);
    r.render(scene,frame);
    const rx=Math.min(47,Math.max(10,100*sx/height*560/960*.63)),ry=Math.min(47,Math.max(15,100*sy/height*.64));
    return {img:r.domElement.toDataURL('image/jpeg',.91), ring:[50,50,rx,ry]};
  };
  return {render,dispose(){root.clear();v.dispose();r.dispose();r.forceContextLoss()}};
}
})();
