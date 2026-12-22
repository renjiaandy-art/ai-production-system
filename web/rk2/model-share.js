// The reader gets only transformed triangle positions, indices, and display colours.
// Never serialize Object3D, userData, storage paths, CAD files or the project tree.
(() => {
  'use strict';
  const host='https://model.yamaxun.ccwu.cc';
  const maxSize=128*1024*1024, chunk=4*1024*1024;
  function pack(V) {
    const bounds=new THREE.Box3(), mesh=[], v=new THREE.Vector3();
    let size=8;
    for(const item of V.items()){
      const root=item.obj;
      if(!root?.visible)continue;
      root.updateWorldMatrix(true,true);
      root.traverseVisible(m=>{
        if (!m.isMesh || m.userData?.ghost) return;
        const g=m.geometry, ix=g?.index, p=g?.attributes.position;
        if(!p) return;
        if(m.isInstancedMesh||m.isSkinnedMesh||m.isBatchedMesh)throw Error('当前模型包含暂不支持的动态网格。');
        const range=g.drawRange, total=ix?ix.count:p.count, drawn=Math.min(total,range.start+range.count);
        for(const group of (Array.isArray(m.material)?g.groups:[{start:0,count:total}])){
          const material=Array.isArray(m.material)?m.material[group.materialIndex]:m.material;
          if(!material?.visible || material.opacity<.01)continue;
          const start=Math.max(group.start,range.start), count=Math.min(group.start+group.count,drawn)-start;
          if(count<=0)continue;
          if(count%3!==0 || count*4+size>maxSize)throw Error('网格过大或不完整，请选中部件后分享。');
          // Only copy vertices referenced by this visible draw range, even for a shared geometry buffer.
          const used=new Int32Array(p.count), indices=new Uint32Array(count);let num=0;
          const matrix=m.matrixWorld.clone();
          for(let i=0;i<count;i++){
            const j=ix?ix.getX(i+start):i+start;
            if(j>=p.count)throw Error('模型索引异常。');
            if(!used[j]){
              used[j]=++num;
              v.fromBufferAttribute(p,j).applyMatrix4(matrix);
              if(!Number.isFinite(v.x+v.y+v.z))throw Error('模型存在无效坐标。');
              bounds.expandByPoint(v);
            }
            indices[i]=used[j]-1;
          }
          const color=material.color?.getHex()??0xa9b8cd;
          const alpha=Math.round(255*Math.min(1,material.opacity??1));
          size+=12+Math.ceil(num*6/4)*4+count*4;
          if(size>maxSize||mesh.length>50000)throw Error('当前视图过大，请选中部件后分享。');
          mesh.push({used,indices,p,matrix,num,color,alpha});
        }
      });
    }
    if(!mesh.length||bounds.isEmpty())throw Error('请先显示需要分享的三维模型。');
    const center=bounds.getCenter(new THREE.Vector3()),span=bounds.getSize(new THREE.Vector3()).length();
    if(!(span>0))throw Error('当前模型没有可用外形。');
    const buf=new ArrayBuffer(size),word=new Uint32Array(buf);
    word[0]=0x31565853;word[1]=mesh.length;let cursor=2;
    for(const {used,indices,p,matrix,num,color,alpha} of mesh){
      word[cursor++]=num;word[cursor++]=indices.length;word[cursor++]=(alpha<<24)|color;
      const pts=new Int16Array(buf,cursor*4,num*3);
      for(let j=0;j<used.length;j++)if(used[j]){
        v.fromBufferAttribute(p,j).applyMatrix4(matrix).sub(center).multiplyScalar(65532/span);
        let dest=(used[j]-1)*3;
        pts[dest]=Math.round(v.x);pts[dest+1]=Math.round(v.y);pts[dest+2]=Math.round(v.z);
      }
      cursor+=Math.ceil(num*6/4);word.set(indices,cursor);cursor+=indices.length;
    }
    return new Blob([buf]);
  }
  async function send(blob,progress,signal) {
    const useZip=typeof CompressionStream==='function';
    if(useZip)blob=await new Response(blob.stream().pipeThrough(new CompressionStream('gzip'))).blob();
    const n=Math.ceil(blob.size/chunk);
    if(!n||n>32)throw Error('模型太大，请选中部件再试。');
    const keys=[];let exp=Infinity;
    for(let i=0;i<n;i++){
      progress(n===1?'正在加密并生成链接…':'正在加密并上传 '+(i+1)+' / '+n);
      const r=await fetch('/api/model-share',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream','X-Model-View':'1'},body:blob.slice(i*chunk,(i+1)*chunk),signal});
      const t=await r.json().catch(()=>({}));
      if(!r.ok||!/^[\w-]{43}$/.test(t.key)||!Number.isSafeInteger(t.exp))throw Error(t.error||'分享失败，请稍后重试。');
      keys.push(t.key);exp=Math.min(exp,t.exp);
    }
    return {link:host+'/v#'+(useZip?'z':'r')+'.'+keys.join('.'),exp};
  }
  async function start(btn,ws) {
    if(!ws?.V||!ws.node||btn.disabled)return;
    const snap=ws.node,seq=ws.occ,first=ws.V.items(),pred=ws.selPred;
    const dlg=document.createElement('dialog');dlg.className='modelShare';dlg.setAttribute('aria-labelledby','viewHeading');
    dlg.innerHTML='<form method="dialog"><button class="end" aria-label="关闭">×</button></form><h3 id="viewHeading">分享三维模型</h3><b class="selection"></b><p class="desc">任何拿到链接的人都能旋转、缩放当前可见模型。隐藏件、图纸、物料清单和工单不会随链接发送。</p><p role="status" class="msg">正在准备只读视图…</p><div class="result" hidden><input readonly aria-label="三维模型链接" spellcheck="false"><button type="button" class="copy">复制链接</button></div><small>链接 7 天后失效。对方可截图，请只发给需要查看的人。</small>';
    const get=x=>dlg.querySelector(x),ctl=new AbortController(),status=t=>get('.msg').textContent=t;
    btn.disabled=true;get('.selection').textContent=(pred?'仅分享高亮部件　':snap.p?'件 '+snap.p+'　':'')+(snap.n||'当前总装');
    const parent=document.fullscreenElement||document.body;
    parent.append(dlg);dlg.showModal();
    dlg.onclose=()=>{ctl.abort();dlg.remove();if(btn.isConnected)btn.disabled=!ws.V.items().length};
    try {
      const who=await fetch('/api/me',{cache:'no-store',signal:ctl.signal}).then(r=>r.json());
      if(who.user?.role!=='admin')throw Error('仅管理员可对外分享，请在本机或登录管理员账号后操作。');
      if(ws.node!==snap||seq!==ws.occ||first!==ws.V.items()||pred!==ws.selPred||!btn.isConnected)throw Error('当前视图已切换，请重新点击分享。');
      const scope=first.filter(it=>!pred||pred(it));
      if(!scope.length)throw Error('当前视图没有可分享的部件。');
      const data=pack({items:()=>scope});
      const {link,exp}=await send(data,status,ctl.signal);
      const input=get('input');input.value=link;get('.result').hidden=false;
      const date=new Date(exp*1000).toLocaleString('zh-CN',{hour12:false});
      input.onclick=()=>input.select();
      const copy=async()=>{
        try {
          if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(link);
          else {input.focus();input.select();if(!document.execCommand('copy'))throw Error();}
          status('链接已复制，可直接发送。有效期至 '+date);
        }catch{input.focus();input.select();status('链接已生成，可点“复制链接”或手动复制。有效期至 '+date);}
      };
      get('.copy').onclick=copy;await copy();
    } catch(err){if(!ctl.signal.aborted){status(err.message||'暂时无法分享');get('.msg').classList.add('warn');}}
  }
  window.RKModelShare={start};
})();
