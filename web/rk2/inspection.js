/* 项目检验气泡表。坐标使用每页归一化位置，原图文件保持只读。 */
(() => {
  'use strict';
  let live;
  const esc = s => window.RKU.esc(s);
  const clamp = (n,lo,hi) => Math.max(lo,Math.min(hi,n));
  const today = () => {
    const d = new Date();
    return new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,10);
  };
  const blank = () => ({date:today(),inspector:'',next:1,items:[]});
  const decimal = /^[+-]?(?:\d{1,12}(?:\.\d{0,6})?|\.\d{1,6})$/;
  // 按十进制定点计算。上下偏差均相对标准值，允许同向偏差和零公差。
  function fixed(s) {
    const [whole,frac=''] = s.replace(/^[+-]/,'').split('.');
    return (s[0]==='-'?-1n:1n)*BigInt((whole||'0')+frac.padEnd(6,'0'));
  }
  function display(value) {
    const str = (value<0n?-value:value).toString().padStart(7,'0');
    return (value<0n?'-':'')+(str.slice(0,-6)+'.'+str.slice(-6)).replace(/\.?0+$/,'');
  }
  function judge(r) {
    const state = (label,kind='wait',limits='') => ({label,kind,limits});
    if (r.type==='符合性') {
      if (!r.name.trim() || !r.requirement.trim()) return state('待补充');
      return r.manual ? state(r.manual,r.manual==='合格'?'pass':'fail') : state('待检');
    }
    const values = [r.nominal,r.lower,r.upper,r.actual];
    if (values.some(v => v && !decimal.test(v))) return state('数字有误','error');
    if (!r.nominal) return state('待补充');
    if (!r.upper || !r.lower) return state('待核公差');
    const [base,low,high] = values.slice(0,3).map(fixed);
    if (low>high) return state('偏差颠倒','error');
    const limits = display(base+low)+' ～ '+display(base+high)+' '+r.unit;
    if (!r.name.trim()) return state('待补充','wait',limits);
    if (!r.actual) return state('待检','wait',limits);
    const v = fixed(r.actual)-base;
    return v>=low && v<=high ? state('合格','pass',limits) : state('超差','fail',limits);
  }
  function sources(code,o) {
    const list = (o.prod?.files||[]).filter(f=>f.f).map((f,i) => ({
      key:'prod/'+code+'/'+f.f+'.pdf', label:'生产图'+(f.label?' · '+f.label:o.prod.files.length>1?' '+(i+1):''),
      ref:f.f
    }));
    const dw = o.dw || o.dwr;
    if (dw) list.push({key:'drawing/'+code+'/'+dw+'.pdf',label:(o.dw?'客户原图':o.dwm?'主要部件图':'上级图')+' · '+dw,ref:dw});
    return list;
  }
  // 模板是只读的检验要求，不生成虚构批次，不写入任何实测数据。
  function asSheet(rows) {
    const items=rows.map((row,index)=>({
      page:1,x:0,y:0,bx:0,by:0,unit:'mm',type:'尺寸',tool:'',name:'',nominal:'',upper:'',lower:'',requirement:'',
      ...row,no:index+1,actual:'',manual:'',note:''
    }));
    return {...blank(),next:items.length+1,items};
  }
  function listed(o) {
    const rows=[];
    function check(name,requirement) {
      if(requirement)rows.push({type:'符合性',name,requirement:String(requirement).slice(0,150),sourceKind:'物料清单',unplaced:true});
    }
    check('零部件核对',[o.no,o.n].filter(Boolean).join(' · '));
    check('材质核对',o.material);check('规格核对',o.sp);
    if(o.q)check('单件用量核对','每上级件用量 '+o.q);
    for(const c of (o.kids||[]).filter(c=>!c.releaseExcluded).slice(0,12)){
      check('件 '+c.p+' 装配核对',[c.no,c.n,c.q?'数量 '+c.q:''].filter(Boolean).join('　'));
    }
    return asSheet(rows);
  }
  // 新图或换版未收录时，只提取带明确符号的标注。任何缺失的上下偏差都保持为空。
  async function autoSheet(index,source,part,digest,doc) {
    const entry=index?.version===1 && index.files?.[source.key];
    const spec=entry && entry.digest===digest && entry.parts?.[part.o.p];
    if(spec) {
      const rows=[...(spec.marked?entry.marks:[]),...spec.extra];
      if(rows.length && rows.length<=500 && rows.every(r=>r.page<=doc.numPages))return asSheet(rows);
    }
    if(source.key.startsWith('drawing/') && part.o.p && !part.o.dw && !part.o.dwm)return listed(part.o);
    const rows=[];
    for(let page=1;page<=doc.numPages && rows.length<500;page++){
      const pg=await doc.getPage(page),vp=pg.getViewport({scale:1});
      const {items}=await pg.getTextContent();
      for(const t of items) {
        if(!t.str || rows.length>=500)continue;
        const value=t.str.normalize('NFKC').replace(/\s+/g,'').replace(/[φΦ⌀∅]/g,'Ø');
        const m=/^(Ø|R|M)?(\d{1,4}(?:\.\d{1,5})?)(°)?(?:±(\d{1,3}(?:\.\d{1,5})?))?$/.exec(value);
        if(!m || (!m[1]&&!m[3]&&!m[4]) || +m[2]===0)continue;
        const [a,b,,,tx,ty]=pdfjsLib.Util.transform(vp.transform,t.transform),size=Math.hypot(a,b)||1;
        const x=(tx+(t.width*a-t.height*b)/size/2)/vp.width;
        const y=(ty+(t.width*b-t.height*a)/size/2)/vp.height;
        if(x<.05||x>.95||y<.065||y>.8||x>.65&&y>.65)continue;
        if(rows.some(r=>r.page===page && r.sourceText===value && Math.hypot(x-r.x,y-r.y)<.007))continue;
        const pt={page,x,y,sourceText:value,sourceKind:'图纸文字'};
        for(let j=0;j<32;j++){
          const rad=Math.PI*(j%8+.5)/4,d=.046+.024*Math.floor(j/8);
          pt.bx=clamp(x+d*Math.cos(rad),.03,.97);pt.by=clamp(y+d*Math.sin(rad)*vp.width/vp.height,.035,.965);
          if(!rows.some(r=>r.page===page && Math.hypot(r.bx-pt.bx,(r.by-pt.by)*vp.height/vp.width)<.038))break;
        }
        if(m[1]==='M')rows.push({...pt,type:'符合性',name:'螺纹',requirement:value+' 螺纹',tool:'螺纹量规'});
        else rows.push({...pt,name:m[3]?'角度':m[1]==='Ø'?'直径':m[1]==='R'?'半径':'线性尺寸',
          nominal:m[2],unit:m[3]?'°':'mm',upper:m[4]?'+'+m[4]:'',lower:m[4]?'-'+m[4]:''});
      }
    }
    return rows.length?asSheet(rows):listed(part.o);
  }

  async function request(url,body) {
    const res = await fetch(url,body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {cache:'no-store'});
    const result = await res.json().catch(()=>null);
    if (!res.ok || !result) throw Error(result?.error||'读取检验记录失败，请检查网络');
    return result;
  }
  function leave(hash) {
    if (!live) return true;
    if (hash===live.hash) return false;
    if (!live.allow()) { location.replace(live.hash); return false; }
    live.destroy(); live=null;
    return true;
  }
  function mount(host,book,initial) {
    const code = book.code, parts = book.order.map(o=>({o,docs:sources(code,o)})).filter(x=>x.docs.length);
    if (!parts.length) { host.innerHTML='<div class="em">本项目还没有可标注的生产图或客户原图。</div>'; return; }
    const templates=fetch('/d/'+encodeURIComponent(code)+'/inspection-auto.json',{cache:'no-cache'})
      .then(r=>r.ok?r.json():null).catch(()=>null);
    const hash=location.hash, ctrl=new AbortController(), signal=ctrl.signal;
    const on=(target,event,fn)=>target.addEventListener(event,fn,{signal});
    const root = document.createElement('div');
    root.className='iq'; host.replaceChildren(root);
    const $ = s => root.querySelector(s);
    const el = key => $('[data-ui="'+key+'"]');
    const partLabel = p => [p.o.p||'总装',p.o.n,p.o.no||p.o.dw||p.o.dwr].filter(Boolean).join(' · ');
    const choiceKey='inspection-part-'+code;
    let remembered={};
    try { remembered=JSON.parse(sessionStorage.getItem(choiceKey)||'{}'); } catch {}
    let part = parts.find(p=>p.o.p===(initial??remembered.part)) || parts[0];
    let source = part.docs.find(d=>part.o.p===remembered.part && d.key===remembered.file)||part.docs[0];
    let sheet=blank(), batch='', rev=0, batches=[], digest='', endpoint='', dirty=false, editable=false, saving=false;
    let pdf=null, loader=null, task=null, page=1, zoom=1, serial=0, renderId=0, timer, selected=0, mode='mark', drag=null;
    let ready=false, showing=false, printing=false, printJob;
    const active=()=>sheet.items.find(r=>r.no===selected);
    const changed=()=>{dirty=true; status();};
    const allow=()=>!saving && !printing && (!dirty || confirm('检验表尚未保存，确定放弃本次修改并离开吗？'));
    const destroyPdf=()=>{
      renderId++; clearTimeout(timer); task?.cancel(); task=null;
      loader?.destroy().catch(()=>{}); loader=pdf=null;
    };
    const destroy=()=>{ serial++; observer.disconnect(); ctrl.abort(); root.remove(); destroyPdf(); printJob?.remove(); };
    live={hash,allow,destroy};
    on(window,'beforeunload',e=>{if (dirty || saving) {e.preventDefault();e.returnValue='';}});
    root.innerHTML=`
      <div class="iq-top">
        <h1><svg width="25" height="25" viewBox="0 0 26 26" fill="none" aria-hidden="true"><circle cx="16" cy="10" r="8" stroke="currentColor" stroke-width="2"/><path d="m12 10 3 3 5-6M10 16l-7 7" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="3" cy="23" r="2" fill="currentColor"/></svg>检验气泡表</h1>
        <div class="iq-picker">
          <button data-ui="pick" aria-expanded="false"></button>
          <div data-ui="menu" hidden><input type="search" placeholder="搜索件号、名称或图号" aria-label="搜索零部件" data-ui="find"><div data-ui="options"></div></div>
        </div>
        <select data-ui="files" aria-label="图纸来源"></select>
        <span data-ui="status" role="status"></span>
        <div class="iq-actions"><button data-ui="csv" title="导出可用 Excel 打开的 CSV 表格">导出表格</button><button data-ui="print">打印 / 存 PDF</button><button data-ui="save" class="iq-blue">保存</button></div>
      </div>
      <div data-ui="origin" class="iq-origin" hidden></div>
      <div data-ui="notice" hidden role="alert"></div>
      <div class="iq-content">
        <section class="iq-drawing">
          <div class="iq-tools">
            <button data-ui="mark" class="iq-blue">＋ 标气泡</button>
            <button data-ui="move">平移</button>
            <span class="iq-spacer"></span>
            <button data-ui="minus" aria-label="缩小">−</button><button data-ui="fit" title="恢复整页">适应</button><button data-ui="plus" aria-label="放大">＋</button>
            <span class="iq-pages"><button data-ui="prev" aria-label="上一页">‹</button><span data-ui="page"></span><button data-ui="next" aria-label="下一页">›</button></span>
          </div>
          <div data-ui="unplaced" class="iq-strip" hidden></div>
          <div class="iq-view" data-ui="view">
            <div class="iq-mat"><div data-ui="paper"><canvas></canvas><div data-ui="pins"></div></div></div>
            <div data-ui="load" role="status"></div>
          </div>
          <div class="iq-caption"><span data-ui="tip"></span><a data-ui="open" target="_blank" rel="noopener">打开原文件 ↗</a></div>
        </section>
        <section class="iq-panel">
          <div class="iq-meta">
            <div class="iq-line"><strong>检验记录</strong><select data-ui="history" aria-label="已保存批次"></select><button data-ui="new">＋ 新批次</button></div>
            <div class="iq-fields">
              <label>检验批次<input data-ui="batch" maxlength="60" placeholder="批次或工单号"></label>
              <label>检验员<input data-ui="inspector" maxlength="50" placeholder="填写姓名"></label>
              <label>检验日期<input data-ui="date" type="date"></label>
            </div>
          </div>
          <div class="iq-summary" data-ui="summary"></div>
          <div class="iq-list" data-ui="list"></div>
          <div class="iq-edit" data-ui="edit" hidden></div>
        </section>
      </div>`;
    const view=el('view'), paper=el('paper'), pins=el('pins');
    const observer=new ResizeObserver(()=>{ if (ready) {clearTimeout(timer);timer=setTimeout(()=>render(),100);} });
    observer.observe(view);
    function notice(msg='') { el('notice').hidden=!msg; el('notice').textContent=msg; }
    function status() {
      const s=el('status');
      s.textContent=!ready?'':saving?'保存中…':!editable?'只读':dirty?'未保存':rev?'已保存 · 第 '+rev+' 版':sheet.items.length?'已预填':'新建记录';
      s.className=dirty?'pending':'';
      el('save').disabled=!ready || !editable || saving || !dirty || (!sheet.items.length && !rev);
      for (const key of ['csv','print']) el(key).disabled=!ready || !sheet.items.length || printing;
      el('new').disabled=!ready || !editable || !rev || saving || !sheet.items.length;
    }
    function picker() {
      el('pick').textContent=partLabel(part);
      el('pick').title=partLabel(part);
      el('files').innerHTML=part.docs.map((d,i)=>`<option value="${i}" ${d===source?'selected':''}>${esc(d.label)}</option>`).join('');
      el('files').title=source.ref;
      el('open').href='/api/file?key='+encodeURIComponent(source.key);
    }
    function options(){
      const q=el('find').value.trim().toLowerCase();
      el('options').innerHTML=parts.map((p,i)=> (partLabel(p)+' '+p.docs.map(d=>d.ref).join(' ')).toLowerCase().includes(q) ?
        `<button data-index="${i}" class="${part===p?'current':''}"><b>${esc(p.o.p||'总装')}</b><span>${esc(p.o.n)}<small>${esc(p.o.no||p.o.dw||p.o.dwr||p.docs[0].ref)}</small></span></button>`:'').join('') || '<p>没有匹配的图纸</p>';
    }
    function menu(open) {
      el('menu').hidden=!open; el('pick').setAttribute('aria-expanded',String(open));
      if(open) {el('find').value='';options();el('find').focus();el('options').querySelector('.current')?.scrollIntoView({block:'nearest'});}
    }
    el('pick').onclick=()=>menu(el('menu').hidden);
    el('find').oninput=options;
    el('find').onkeydown=e=>{if(e.key==='Escape')menu(false);if(e.key==='Enter')el('options').querySelector('button')?.click();};
    on(document,'pointerdown',e=>{if(!el('menu').hidden && !e.target.closest('.iq-picker')) menu(false);});
    el('options').onclick=e=>{
      const b=e.target.closest('button'); if(!b)return;
      menu(false);const next=parts[+b.dataset.index];
      if(part===next || !allow())return;
      part=next;source=part.docs[0];load();
    };
    el('files').onchange=()=>{if(!allow())return picker();source=part.docs[+el('files').value];load();};
    el('history').onchange=()=>{if(!allow()){el('history').value=rev?batch:'';return;}load(el('history').value);};
    el('new').onclick=()=>{
      if(!allow())return;
      sheet={...blank(),next:sheet.next,items:sheet.items.map(r=>({...r,actual:'',manual:'',note:''}))};
      batch=''; rev=0; dirty=false; selected=sheet.items[0]?.no||0;
      notice('已沿用气泡和检验要求。请填写新批次，实测值、手动判定和备注已清空。');
      refresh();el('batch').focus();
    };
    for(const key of ['batch','inspector','date']) el(key).oninput=e=>{
      if(key==='batch')batch=e.target.value;else sheet[key]=e.target.value;
      changed();
    };
    function origin(){
      const auto=sheet.items.filter(r=>r.sourceKind);
      const fromOutline=auto.some(r=>String(r.sourceKind).startsWith('清单尺寸'));
      const fromList=fromOutline || auto.every(r=>r.unplaced);
      el('origin').hidden=!auto.length;
      const hint=fromOutline?'此图为轮廓预览，尺寸来自物料清单。气泡仅指示对应方向，请按正式图纸复核。':
        fromList?'此图未可靠定位本件尺寸，按物料清单列项。清单编号不指向图上位置。':
        '请按原图复核标注和公差。未给齐偏差的项目只记录实测值，不自动判定。';
      el('origin').innerHTML=auto.length?`<b>${fromList?'清单预填':'图纸预填'} · ${auto.length} 项</b><span>${hint}</span>`:'';
    }
    function refresh(){
      el('batch').value=batch; el('batch').disabled=!!rev || !editable;
      for(const k of ['inspector','date']) {el(k).value=sheet[k];el(k).disabled=!editable;}
      el('history').innerHTML=(!rev?'<option value="">预填检验表</option>':'')+batches.map(b=>`<option value="${esc(b.batch)}">${esc(b.batch)}</option>`).join('');
      el('history').value=rev?batch:'';
      el('history').disabled=!ready || !batches.length;
      el('mark').disabled=!editable || !ready;
      status();setMode(editable && !sheet.items.length?'mark':'move');list();edit();markers();
    }
    el('save').onclick=async()=>{
      if (!editable || !ready || saving || !dirty)return;
      if (!batch.trim()) {notice('请填写检验批次。');el('batch').focus();return;}
      if (!rev && batches.some(b=>b.batch===batch.trim())) {notice('批次已存在，请换一个批次名称。');return;}
      const bad=sheet.items.find(r=>judge(r).kind==='error');
      if (bad) {select(bad.no);notice('请核对气泡 '+bad.no+' 的数字和上下偏差。最多支持六位小数。');return;}
      saving=true;root.inert=true;status();
      try {
        const result=await request(endpoint,{batch:batch.trim(),revision:rev,sheet});
        batch=batch.trim();rev=result.revision;dirty=false;
        batches=[{batch},...batches.filter(b=>b.batch!==batch)];
        notice();refresh();
      } catch(e) {notice('保存失败。'+e.message);}
      finally {saving=false;root.inert=false;status();}
    };
    async function load(wanted) {
      const id=++serial;
      destroyPdf();picker();drag=null;ready=editable=showing=dirty=false;selected=0;page=zoom=1;
      batch='';rev=0;batches=[];sheet=blank();
      notice();refresh();paper.hidden=true;el('load').hidden=false;el('load').textContent='正在读取图纸和检验记录…';pages();
      try {
        const res=await fetch('/api/file?inspection=1&key='+encodeURIComponent(source.key),{cache:'no-store',signal});
        const bytes=await res.arrayBuffer();
        if(id!==serial)return;
        digest=res.headers.get('X-Drawing-Digest');
        if(!res.ok || !digest)throw Error('无法读取该版本图纸，请检查原文件或切换图纸来源。');
        const params=new URLSearchParams({code,part:part.o.p,file:source.key,digest});
        endpoint='/api/inspection?'+params;
        if(wanted)params.set('batch',wanted);
        loader=pdfjsLib.getDocument({data:bytes,cMapUrl:'/lib/pdfjs/cmaps/',cMapPacked:true,isEvalSupported:false});
        const [doc,result]=await Promise.all([loader.promise,request('/api/inspection?'+params)]);
        if(id!==serial)return;
        pdf=doc;editable=result.editable;batches=result.batches;
        if(wanted && !result.record) throw Error('找不到此批次，请刷新。');
        if(result.record)({sheet,batch,revision:rev}=result.record);
        else {
          const prepared=await autoSheet(await templates,source,part,digest,doc);
          if(id!==serial)return;
          sheet=prepared;
        }
        if(sheet.items.some(r=>r.page>pdf.numPages))throw Error('气泡页码与图纸不符，请先核对版次。');
        if(result.prior && !rev)notice('此文件有其他版本的检验记录，已隔离旧版气泡。请按当前图纸重新核对。');
        try {sessionStorage.setItem(choiceKey,JSON.stringify({part:part.o.p,file:source.key}));}catch{}
        selected=sheet.items[0]?.no||0;page=active()?.page||1;ready=true;
        refresh();render();
      } catch(e) {
        if(id!==serial)return;
        editable=ready=false;destroyPdf();refresh();el('load').textContent=e.message;
        const retry=document.createElement('button');retry.textContent='重试';retry.onclick=()=>load(wanted);el('load').append(retry);
      }
    }
    function pages(){
      el('page').textContent=pdf?(page+' / '+pdf.numPages):'—';
      el('prev').disabled=!ready || page<=1;el('next').disabled=!ready || page>=pdf?.numPages;
      for(const k of ['fit','minus','plus','move'])el(k).disabled=!ready;
      el('fit').textContent=zoom===1?'适应':Math.round(zoom*100)+'%';
    }
    function setMode(m) {
      mode=m;
      for(const k of ['mark','move']) {el(k).classList.toggle('iq-blue',m===k);el(k).setAttribute('aria-pressed',String(m===k));}
      paper.classList.toggle('marking',m==='mark');
      el('tip').textContent=!ready?'':m==='mark'?'点击尺寸标注添加气泡，拖动圆圈调整位置。':'拖动图纸平移，点击气泡查看对应记录。';
    }
    el('mark').onclick=()=>setMode('mark');el('move').onclick=()=>setMode('move');
    function turn(n){
      if(!ready || n<1 || n>pdf.numPages)return;
      page=n;zoom=1;
      if(active()?.page!==page){
        selected=sheet.items.find(r=>r.page===page)?.no||0;
        list();edit();
      }
      render();
    }
    el('prev').onclick=()=>turn(page-1);el('next').onclick=()=>turn(page+1);
    function scale(factor) {
      if(!showing)return;
      const rect=paper.getBoundingClientRect(),v=view.getBoundingClientRect();
      const focus=[(v.left+view.clientWidth/2-rect.left)/rect.width,(v.top+view.clientHeight/2-rect.top)/rect.height];
      zoom=factor?clamp(zoom*factor,1,8):1;render(focus);
    }
    el('fit').onclick=()=>scale(0);el('minus').onclick=()=>scale(1/1.45);el('plus').onclick=()=>scale(1.45);
    function canvasFor(pg,w,ratio){
      const raw=pg.getViewport({scale:1});
      const resolution=Math.min(w*ratio/raw.width,Math.sqrt(11000000/(raw.width*raw.height)),7500/Math.max(raw.width,raw.height));
      const viewport=pg.getViewport({scale:resolution});
      const cv=document.createElement('canvas');cv.width=Math.ceil(viewport.width);cv.height=Math.ceil(viewport.height);
      return {cv, job:pg.render({canvasContext:cv.getContext('2d'),viewport})};
    }
    async function render(focus) {
      if(!ready || signal.aborted)return;
      const id=++renderId;
      drag=null;task?.cancel();pages();showing=false;paper.hidden=true;
      el('load').hidden=false;el('load').textContent='正在绘制第 '+page+' 页…';
      try {
        const pg=await pdf.getPage(page);if(id!==renderId)return;
        const vp=pg.getViewport({scale:1});
        const fit=Math.min(Math.max(view.clientWidth-32,100)/vp.width,Math.max(view.clientHeight-32,90)/vp.height);
        const w=vp.width*fit*zoom,h=vp.height*fit*zoom;
        const {cv,job}=canvasFor(pg,w,Math.max(devicePixelRatio,1.8));task=job;
        await job.promise;if(id!==renderId)return;
        paper.querySelector('canvas').replaceWith(cv);paper.style.width=w+'px';paper.style.height=h+'px';
        paper.hidden=false;el('load').hidden=true;showing=true;markers();
        view.scrollTo(focus?focus[0]*w+16-view.clientWidth/2:0,focus?focus[1]*h+16-view.clientHeight/2:0);
      } catch(e) { if(id===renderId)el('load').textContent='此页显示失败，请点击「适应」重试。'; }
    }
    const color=r=>({pass:'#08794d',wait:'#195ac2',fail:'#bf2f29',error:'#bf2f29'})[judge(r).kind];
    function markers(){
      const rows=sheet.items.filter(r=>r.page===page && !r.unplaced);
      const free=sheet.items.filter(r=>r.unplaced);
      el('unplaced').hidden=!free.length;
      if(free.length)el('unplaced').innerHTML='<span>清单项</span>'+free.map(r=>`<button data-no="${r.no}" class="${r.no===selected?'current':''}" title="${esc(r.name)}">${r.no}</button>`).join('');
      const pinSize=clamp(Math.round(Math.max(paper.clientWidth,paper.clientHeight)/38),rows.length>20?14:17,26);
      pins.style.setProperty('--iq-pin-size',pinSize+'px');
      pins.innerHTML=`<svg aria-hidden="true">${rows.map(r=>`<line x1="${100*r.x}%" y1="${100*r.y}%" x2="${100*r.bx}%" y2="${100*r.by}%" stroke="${color(r)}" stroke-width="1.6"/><circle cx="${100*r.x}%" cy="${100*r.y}%" r="3" fill="${color(r)}"/>`).join('')}</svg>`+
        rows.map(r=>`<button class="iq-pin ${r.no===selected?'current':''}" style="left:${100*r.bx}%;top:${100*r.by}%;--pin:${color(r)}" data-no="${r.no}" aria-label="气泡 ${r.no}" title="${esc(r.name||'气泡 '+r.no)}">${r.no}</button>`).join('');
    }
    function select(no,locate=true) {
      selected=no;const r=active();if(!r)return;
      if(r.page!==page) turn(r.page);
      else if(!r.unplaced && locate && zoom>1) view.scrollTo(paper.clientWidth*r.bx+16-view.clientWidth/2,paper.clientHeight*r.by+16-view.clientHeight/2);
      list();edit();markers();
      el('list').querySelector('.current')?.scrollIntoView({block:'nearest'});
    }
    function point(e) {
      const r=paper.getBoundingClientRect();
      return {x:clamp((e.clientX-r.left)/r.width,0,1),y:clamp((e.clientY-r.top)/r.height,0,1)};
    }
    function add(p){
      if(!editable || sheet.items.length>=500){notice('一张检验表最多添加 500 个气泡。');return;}
      const r={...p,page,no:sheet.next++,type:'尺寸',name:'',tool:'',note:'',unit:'mm',
        nominal:'',lower:'',upper:'',actual:'',requirement:'',manual:'',
        bx:clamp(p.x+(p.x>.8?-1:1)*42/paper.clientWidth,.04,.96),
        by:clamp(p.y+(p.y<.2?1:-1)*35/paper.clientHeight,.06,.94)};
      sheet.items.push(r);changed();select(r.no,false);
      if (matchMedia('(max-width:980px)').matches) el('edit').scrollIntoView({block:'nearest'});
      else el('edit').querySelector('[data-field="name"]').focus({preventScroll:true});
    }
    paper.onpointerdown=e=>{
      if(!showing || e.button!==0 || !e.isPrimary)return;
      const pin=e.target.closest('.iq-pin');
      drag={id:e.pointerId,sx:e.clientX,sy:e.clientY,left:view.scrollLeft,top:view.scrollTop,no:pin?+pin.dataset.no:0,mode,moved:false};
      paper.setPointerCapture(e.pointerId);
    };
    paper.onpointermove=e=>{
      if(drag?.id!==e.pointerId)return;
      const dx=e.clientX-drag.sx,dy=e.clientY-drag.sy;
      if(!drag.moved && Math.hypot(dx,dy)<4)return;
      drag.moved=true;
      if(drag.no) {
        if(!editable)return;
        const r=sheet.items.find(x=>x.no===drag.no),p=point(e);
        r.bx=clamp(p.x,.025,.975);r.by=clamp(p.y,.035,.965);markers();changed();
      } else view.scrollTo(drag.left-dx,drag.top-dy);
    };
    paper.onpointercancel=()=>{drag=null;};
    paper.onpointerup=e=>{
      if(drag?.id!==e.pointerId)return;
      const d=drag;drag=null;
      if(d.no) {
        select(d.no,false);
        if(!d.moved && matchMedia('(max-width:980px)').matches)el('edit').scrollIntoView({block:'nearest'});
      }
      else if(!d.moved && d.mode==='mark' && showing && editable) add(point(e));
    };
    el('unplaced').onclick=e=>{const b=e.target.closest('[data-no]');if(b)select(+b.dataset.no,false);};
    pins.onclick=e=>{const b=e.target.closest('[data-no]');if(b && e.detail===0)select(+b.dataset.no,false);};
    function list(){
      const rows=sheet.items;
      origin();
      const counts={pass:0,fail:0,wait:0};
      const records=rows.map(r=>{
        const j=judge(r);counts[j.kind==='error'?'wait':j.kind]++;
        const text=r.type==='尺寸'?(r.nominal?r.nominal+' '+r.unit:'—'):(r.requirement||'—');
        const tol=r.type==='尺寸' && j.limits ? (r.upper.startsWith('+') && r.lower==='-'+r.upper.slice(1)?'±'+r.upper.slice(1):r.upper+' / '+r.lower):'';
        return `<button data-no="${r.no}" class="${selected===r.no?'current':''}"><b>${r.no}</b><span>${esc(r.name||'未命名')}<small>${r.unplaced?'清单核对':'第 '+r.page+' 页'}</small></span><span title="${esc(j.limits||text)}">${esc(text)}${tol?`<small>${esc(tol)}</small>`:""}</span><span>${esc((r.type==='尺寸'?r.actual:r.manual)||'—')}</span><i class="${j.kind}">${j.label}</i></button>`;
      }).join('');
      el('summary').innerHTML=`<strong>共 ${rows.length} 项</strong><span>待检 / 待核 ${counts.wait}</span><span class="pass">合格 ${counts.pass}</span><span class="fail">不合格 ${counts.fail}</span>`;
      el('list').innerHTML=`<div class="iq-cols"><span>气泡</span><span>检验项目</span><span>标准 / 要求</span><span>实测</span><span>判定</span></div>`+(records||`<div class="iq-empty"><svg width="76" height="68" viewBox="0 0 76 68" fill="none" aria-hidden="true"><rect x="6" y="19" width="49" height="40" rx="4" fill="#f4f8ff" stroke="#a7c0de" stroke-width="2"/><path d="M6 30h49M6 40h49M6 50h49M20 19v40" stroke="#b5cbe5" stroke-width="1.5"/><path d="m36 39 16-16" stroke="#2f6fe4" stroke-width="2"/><circle cx="35" cy="40" r="3" fill="#2f6fe4"/><circle cx="56" cy="17" r="13" fill="white" stroke="#2f6fe4" stroke-width="2"/><path d="m52 15 5-4v12" stroke="#2f6fe4" stroke-width="2"/></svg><strong>${ready?'暂无检验点':'正在读取检验表'}</strong><p>${!ready?'':editable?'点击图纸上的尺寸或特征，添加第一个气泡。':'当前为只读模式，请联系质检或技术人员建立检验表。'}</p></div>`);
    }
    el('list').onclick=e=>{const b=e.target.closest('[data-no]');if(b){
      select(+b.dataset.no);
      if(matchMedia('(max-width:980px)').matches)el('edit').scrollIntoView({block:'nearest'});
    }};
    function result(r){
      const j=judge(r),target=el('edit').querySelector('output');if(!target)return;
      target.className=j.kind;
      target.textContent=(j.limits?'允许范围 '+j.limits+'　':'')+j.label;
    }
    function edit(){
      const box=el('edit'),r=active();box.hidden=!r;
      if(!r){box.innerHTML='';return;}
      const field=(key,label,placeholder='',extra='')=>`<label>${label}<input data-field="${key}" value="${esc(r[key])}" placeholder="${placeholder}" ${extra}></label>`;
      const num=(key,label,hint)=>field(key,label,hint,'inputmode="decimal" maxlength="22"');
      const selectField=(key,label,choices)=>`<label>${label}<select data-field="${key}">${choices.map(v=>`<option value="${v}" ${v===r[key]?'selected':''}>${v||'待检'}</option>`).join('')}</select></label>`;
      box.innerHTML=`<div class="iq-line"><strong>气泡 ${r.no}</strong><button data-ui="locate">回到图纸</button><output></output><button data-ui="remove" ${editable?'':'hidden'}>移除</button></div>
        ${r.sourceKind?`<div class="iq-source">${esc(r.sourceKind)}${!r.unplaced && r.sourceText?' · '+esc(r.sourceText):''}</div>`:''}
        <fieldset ${editable?'':'disabled'}>
          <div class="iq-editrow">${field('name','检验项目','例如孔径、孔距','maxlength="80"')}${selectField('type','类型',['尺寸','符合性'])}${r.type==='尺寸'?selectField('unit','单位',['mm','°','μm']):''}</div>
          ${r.type==='尺寸'?`<div class="iq-editrow numeric">${num('nominal','标准值','20')}${num('upper','上偏差',r.sourceKind?'待核':'+0.1')}${num('lower','下偏差',r.sourceKind?'待核':'-0.1')}${num('actual','实测值','待测')}</div>`:
          `<div class="iq-editrow">${field('requirement','图纸要求','填写检验依据','maxlength="150"')}${selectField('manual','人工判定',['','合格','不合格'])}</div>`}
          <div class="iq-editrow note">${field('tool','量具 / 方法','量具或检查方法','maxlength="60"')}${field('note','备注','选填','maxlength="250"')}</div>
        </fieldset>`;
      result(r);
      el('locate').onclick=()=>{select(r.no);view.scrollIntoView({block:'center'});};
      el('remove').onclick=()=>{
        if(!editable || !confirm('从本批次移除气泡 '+r.no+' 和对应检验项？其他编号保持不变。'))return;
        sheet.items=sheet.items.filter(x=>x!==r);selected=sheet.items[0]?.no||0;
        changed();if(selected)select(selected);else {list();edit();markers();}
      };
    }
    el('edit').oninput=e=>{
      const k=e.target.dataset.field,r=active();if(!k || !r || !editable || e.isComposing)return;
      if(['nominal','lower','upper','actual'].includes(k))e.target.value=e.target.value.normalize('NFKC').replace(/[−－]/g,'-').replace(/＋/g,'+').replace(/。/g,'.').trim();
      if(k==='type' && e.target.value!==r.type){
        if((r.manual||r.requirement||r.nominal||r.actual||r.lower||r.upper) && !confirm('切换类型将清空本项的数值、要求和判定，是否继续？')) {e.target.value=r.type;return;}
        Object.assign(r,{manual:'',requirement:'',nominal:'',actual:'',lower:'',upper:''});
      }
      r[k]=e.target.value;
      if(k==='type')edit();
      changed();const scroll=el('list').scrollTop;list();el('list').scrollTop=scroll;result(r);markers();
    };
    el('edit').onkeydown=e=>{
      if(e.key!=='Enter'||e.isComposing||e.target.dataset.field!=='actual')return;
      const next=sheet.items.slice(sheet.items.indexOf(active())+1).find(r=>r.type==='尺寸');
      if(next){select(next.no);el('edit').querySelector('[data-field="actual"]').focus();}
    };
    el('edit').oncompositionend=e=>e.target.dispatchEvent(new Event('input',{bubbles:true}));
    function report(){
      const info=[code,part.o.p||'总装',part.o.n,source.ref,batch,sheet.inspector,sheet.date];
      const columns=['气泡','页码','检验项目','单位','标准值 / 要求','上偏差','下偏差','允许范围','量具 / 方法','实测值','判定','备注'];
      const rows=sheet.items.map(r=>{
        const j=judge(r),dim=r.type==='尺寸';
        return [r.no,r.unplaced?'清单':r.page,r.name,dim?r.unit:'',dim?r.nominal:r.requirement,dim?r.upper:'',dim?r.lower:'',j.limits,r.tool,dim?r.actual:'',j.label,[r.note,r.sourceKind?'来源 '+r.sourceKind:''].filter(Boolean).join(' · ')];
      });
      return {info,columns,rows};
    }
    el('csv').onclick=()=>{
      const {info,columns,rows}=report();
      const data=[['项目','件号','名称','图纸','批次','检验员','日期',...columns],...rows.map(r=>[...info,...r])];
      const quote=v=>{
        let s=String(v??'');
        if(/^[\s]*[=+@-]/.test(s) && !decimal.test(s))s="'"+s;
        return '"'+s.replace(/"/g,'""')+'"';
      };
      const csv='\ufeff'+data.map(r=>r.map(quote).join(',')).join('\r\n');
      const a=document.createElement('a');
      a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
      a.download=[code,part.o.p||'总装',batch||'未命名','检验气泡表.csv'].join('_').replace(/[\\/:*?"<>|]/g,'_');
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
    };
    el('print').onclick=async()=>{
      if(!ready||printing)return;
      const {info,columns,rows}=report();
      printing=true;status();root.inert=true;
      const job=document.createElement('div');job.className='iq-print';printJob=job;
      const header=`<h2>检验气泡表 ${dirty?'· 未保存草稿':!rev?'· 预填待复核':''}</h2><p>${esc(info.slice(0,4).join('　'))}　批次 ${esc(batch||'____')}　检验员 ${esc(sheet.inspector||'____')}　日期 ${esc(sheet.date||'____')}</p>`;
      try {
        for(const n of [...new Set(sheet.items.map(r=>r.page))].sort((a,b)=>a-b)) {
          const pg=await pdf.getPage(n),vp=pg.getViewport({scale:1});
          const {cv,job:renderJob}=canvasFor(pg,Math.min(2700,1680*vp.width/vp.height),1);
          await renderJob.promise;
          const c=cv.getContext('2d'),radius=Math.max(cv.width/108,cv.height/68);
          for(const r of sheet.items.filter(r=>r.page===n && !r.unplaced)){
            const x=r.x*cv.width,y=r.y*cv.height,bx=clamp(r.bx*cv.width,radius+3,cv.width-radius-3),by=clamp(r.by*cv.height,radius+3,cv.height-radius-3);
            c.strokeStyle=c.fillStyle=color(r);c.lineWidth=radius*.11;
            c.beginPath();c.moveTo(x,y);c.lineTo(bx,by);c.stroke();
            c.beginPath();c.arc(x,y,radius*.18,0,2*Math.PI);c.fill();
            c.beginPath();c.arc(bx,by,radius,0,2*Math.PI);c.fillStyle='white';c.fill();c.stroke();
            c.fillStyle=color(r);c.textAlign='center';c.textBaseline='middle';c.font='bold '+radius+'px sans-serif';c.fillText(r.no,bx,by,radius*1.7);
          }
          const section=document.createElement('section');
          section.innerHTML=header+`<p>图纸第 ${n} 页　仅供检验标注，尺寸以图纸标注为准</p>`;
          const img=document.createElement('img');img.src=cv.toDataURL('image/jpeg',.95);await img.decode();
          section.append(img);job.append(section);cv.width=1;
        }
        job.insertAdjacentHTML('beforeend',header+`<table><thead><tr>${columns.map(k=>'<th>'+k+'</th>').join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>').join('')}</tbody></table>`);
        document.body.append(job);
        window.print();
      }catch(e){notice('打印准备失败。'+e.message);}
      finally {job.remove();printJob=null;printing=false;root.inert=false;status();}
    };
    load();
  }
  window.RKInspection={mount,leave,judge};
})();
