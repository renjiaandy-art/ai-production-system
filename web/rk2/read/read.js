'use strict'
const $=s=>document.querySelector(s),box=$('article'),bar=$('footer'),aside=$('aside'),title=$('#title'),toggle=$('#toggle'),tip=$('#notice')
const q=new URLSearchParams(location.hash.slice(1)),src=q.get('src')
const pdfDownload=$('#pdf-download')
// 模型没有内嵌预览时，只关联同一装配位置、文件名含同一图号的 PDF
const drawingNo=n=>(n.match(/\d{6,}/)||[])[0]
const relatedPdf=(files,ref,p)=>{const no=drawingNo(ref.n);return no&&files.find(v=>v.ext==='pdf'&&v.ps.includes(p)&&v.n.includes(no))}
const cad=/\.(?:pdf|step|stp|igs|iges|brep|stl|obj|gltf|glb|dxf|dwg)$/i
const supported=f=>cad.test(f)||/\.(?:png|jpe?g|txt|md|csv|xlsx)$/i.test(f)
let frame,opened,pg=1,timer,imgUrl,relatedModel=null
const msg=t=>{tip.textContent=t;tip.hidden=!t}
function node(parent,tag,text){const el=document.createElement(tag);el.textContent=text||'';parent.append(el);return el}
function reset(){
 if(pdfDownload.hasAttribute('href')){
  URL.revokeObjectURL(pdfDownload.href)
  pdfDownload.removeAttribute('href');pdfDownload.hidden=true
 }
 clearTimeout(timer);if(imgUrl)URL.revokeObjectURL(imgUrl)
 box.replaceChildren(tip);frame=null;opened=null;bar.textContent='只读预览 · 不会改动项目文件'
}
function fail(e){reset();msg(e.message||'文件无法打开，请核对原文件。')}
function label(name){title.textContent=name;title.title=name;document.title=name+' · 看图';$('#type').textContent=name.split('.').pop().slice(0,9).toUpperCase()}
$('#full').onclick=async()=>{
 try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}
 catch{bar.textContent='当前浏览器不支持网页全屏，请使用浏览器的全屏功能。'}
}
document.onfullscreenchange=()=>$('#full').textContent=document.fullscreenElement?'退出全屏':'全屏'
window.addEventListener('message',e=>{
 if(!frame||e.source!==frame.contentWindow||e.origin!==location.origin||e.data?.app!=='rkview')return
 const {state,msg:t}=e.data
 if(state==='ready')frame.contentWindow.postMessage({app:'rkview',file:opened,page:pg},location.origin)
 if(state==='progress')msg(t)
 if(state==='ok'){clearTimeout(timer);msg('');bar.textContent='只读预览　'+t;if(relatedModel){bar.textContent='本页是同一 BOM 位置的关联图纸，镜向装配方向需在 SolidWorks 复核。　';node(bar,'a','查看关联位置 '+relatedModel.p).href=relatedModel.url}}
 if(state==='fail')fail(Error(t))
 if(state==='drop')bar.textContent='要打开本机文件，请使用生产系统顶部的“看图”。'
})
const decode=bytes=>new TextDecoder().decode(bytes)
function zipIndex(bytes){
 const files=new Map()
 fflate.unzipSync(bytes,{filter:z=>{
   if(!z.name.endsWith('/')&&!z.name.includes('__MACOSX/')&&!z.name.startsWith('.')&&!z.name.split('/').includes('..')&&z.name!=='__proto__'){
    if(files.size>=15000)throw Error('压缩包文件数过多。')
    files.set(z.name,z.originalSize)
   }
   return false
 }})
 return {files,read(name,max=256*1024*1024){
   if(!files.has(name)||files.get(name)>max)throw Error('未找到文件或文件超过预览大小限制。')
   const items=fflate.unzipSync(bytes,{filter:z=>z.name===name&&z.originalSize<=max})
   if(!(items[name] instanceof Uint8Array))throw Error('未读取到文件')
   return items[name]
 }}
}
function directory(bytes){
 const z=zipIndex(bytes),names=[...z.files.keys()].filter(supported)
 if(!names.length)throw Error('包内未找到支持预览的图纸、模型或表格。')
 const order=n=>/\.(dxf|dwg|pdf)$/i.test(n)?0:cad.test(n)?1:2
 names.sort((a,b)=>order(a)-order(b)||a.localeCompare(b,'zh-CN',{numeric:true}))
 toggle.hidden=false;aside.hidden=false;toggle.textContent='目录 · '+names.length
 toggle.onclick=()=>aside.hidden=!aside.hidden
 const list=$('aside section'),input=$('aside input')
 let active
 for(const name of names){
  const btn=node(list,'button',name)
  btn.onclick=()=>{
   active?.classList.remove('on');active=btn;btn.classList.add('on')
   if(innerWidth<=680)aside.hidden=true
   try{show(name,z.read(name))}catch(e){fail(e)}
  }
 }
 input.oninput=()=>{for(const el of list.children)el.hidden=!el.textContent.toLowerCase().includes(input.value.trim().toLowerCase())}
 list.firstChild.click()
}
function grid(sheets){
 const tools=node(box,'nav'),search=node(tools,'input'),stats=node(tools,'small'),wrap=node(box,'section')
 search.placeholder='筛选行内容';search.type='search'
 let button
 for(const {name,rows} of sheets){
  const btn=node(tools,'button',name)
  btn.onclick=()=>{
   button?.classList.remove('on');button=btn;btn.classList.add('on')
   wrap.replaceChildren();wrap.scrollTop=wrap.scrollLeft=0;search.value=''
   try{
    const data=rows(),table=node(wrap,'table'),max=Math.max(0,...data.map(r=>r.cells.length))
    if(!data.length){node(wrap,'p','工作表为空');return}
    const draw=()=>{
     const s=search.value.trim().toLowerCase(),filtered=data.filter((r,i)=>!s||!i||r.cells.join(' ').toLowerCase().includes(s))
     stats.textContent=filtered.length+' / '+data.length+' 行'
     table.replaceChildren()
     for(const [i,row] of filtered.entries()){
      const tr=node(table,'tr'),tag=i?'td':'th'
      node(tr,tag,String(row.n))
      for(let j=0;j<max;j++)node(tr,tag,row.cells[j]??'')
     }
    }
    search.oninput=draw;draw()
   }catch(e){wrap.textContent='工作表无法预览。'+e.message}
  }
 }
 tools.querySelector('button').click()
 bar.textContent='只读表格 · 显示单元格内容和已保存的计算结果，未重新计算公式。'
 msg('')
}
function workbook(bytes){
 const z=zipIndex(bytes),read=p=>{
  const xml=decode(z.read(p,32000000))
  if(/<!DOCTYPE/i.test(xml))throw Error('不支持该表格声明。')
  const doc=new DOMParser().parseFromString(xml,'application/xml')
  if(doc.querySelector('parsererror'))throw Error('表格格式异常。')
  return doc
 }
 const all=(o,k)=>Array.from(o.getElementsByTagNameNS('*',k))
 const value=el=>all(el,'t').map(n=>n.textContent).join('')
 const shared=z.files.has('xl/sharedStrings.xml')?all(read('xl/sharedStrings.xml'),'si').map(value):[]
 const rels=new Map(all(read('xl/_rels/workbook.xml.rels'),'Relationship').map(r=>[r.getAttribute('Id'),new URL(r.getAttribute('Target'),'https://local.invalid/xl/').pathname.slice(1)]))
 const tabs=all(read('xl/workbook.xml'),'sheet').filter(el=>!['hidden','veryHidden'].includes(el.getAttribute('state'))).map(el=>({
  name:el.getAttribute('name'),rows(){
   const p=rels.get(el.getAttribute('r:id')||el.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships','id'))
   const data=[]
   for(const row of all(read(p),'row')){
    const cells=[]
    for(const c of all(row,'c')){
     const col=(c.getAttribute('r')||'').match(/^[A-Z]+/)?.[0]
     const index=col?[...col].reduce((a,v)=>a*26+v.charCodeAt(0)-64,0)-1:cells.length
     const type=c.getAttribute('t'),v=all(c,'v')[0]?.textContent,f=all(c,'f')[0]?.textContent
     let s=type==='inlineStr'?value(c):type==='s'?shared[+v]:v??(f?'='+f:'')
     if(type==='b')s=v==='1'?'是':'否'
     if(!type||type==='n'){if(s&&Number.isFinite(+s)&&s.includes('.')&&s.length>15)s=String(Number(Number(s).toPrecision(14)))}
     if(!s)continue
     if(index>399||data.length>=20000)throw Error('超过可预览行列范围。')
     cells[index]=s
    }
    if(cells.length)data.push({n:row.getAttribute('r')||data.length+1,cells})
   }
   if(data.length*Math.max(1,...data.map(r=>r.cells.length))>250000)throw Error('工作表规模过大。')
   return data
  }
 }))
 if(!tabs.length)throw Error('没有可显示的工作表。')
 grid(tabs)
}
function show(name,bytes,projectPdf=false,projectDxf=false){
 reset();label(name);msg('正在打开 '+name+'…')
 if(cad.test(name)){
  opened=new File([bytes],name.split('/').pop(),{type:projectPdf?'application/pdf':projectDxf?'image/vnd.dxf':''})
  // 直接保存本次预览的完整文件，翻页、缩放或服务器更新均不影响下载内容。
  if(projectPdf||projectDxf){
   pdfDownload.lastChild.textContent=projectDxf?'下载 DXF':'下载 PDF'
   pdfDownload.title=projectDxf?(/_图[.]dxf$/i.test(name)?'制图复核，禁止直接下料':'下载当前下料图，核对切割与轻划图层'):'下载整份图纸 PDF' 
   pdfDownload.href=URL.createObjectURL(opened)
   pdfDownload.download=opened.name
   pdfDownload.hidden=false
  }
  frame=document.createElement('iframe');frame.src='/rk2/viewer/?v=read3';frame.title=name;box.prepend(frame)
  timer=setTimeout(()=>fail(Error('加载超时，请刷新重试或核对文件大小。')),120000)
 }else if(/\.zip$/i.test(name))directory(bytes)
 else if(/\.xlsx$/i.test(name))workbook(bytes)
 else if(/\.(txt|md|csv)$/i.test(name)){node(box,'pre',decode(bytes));msg('')}
 else if(/\.(png|jpe?g)$/i.test(name)){
  const image=node(box,'img');imgUrl=URL.createObjectURL(new Blob([bytes],{type:/png$/i.test(name)?'image/png':'image/jpeg'}));image.alt=name
  image.onload=()=>msg('');image.onerror=()=>fail(Error('图片无法加载'));image.src=imgUrl
 }else throw Error('暂不支持该文件类型。')
}
async function get(u){
 const r=await fetch(u,{mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-cache'})
 if(!r.ok)throw Error(r.status===403?'当前账号无权查看此文件。':'文件读取失败，请核对资料或登录状态。')
 if(/text\/html/.test(r.headers.get('content-type')||''))throw Error('请先登录生产系统，再打开此链接。')
 if(Number(r.headers.get('content-length'))>320*1024*1024)throw Error('文件超过预览大小限制。')
 return r
}
async function start(){
 if(!src)throw Error('缺少文件地址。')
 const u=new URL(src,location.origin)
 if(u.origin!==location.origin||u.username||u.password)throw Error('只允许查看本站文件。')
 const path=decodeURIComponent(u.pathname),args=u.searchParams
 let name
 if(u.protocol==='blob:')name=q.get('name')
 else if(path.startsWith('/d/')||path==='/训练项目复核清单.xlsx')name=path
 else if(path==='/api/file')name=args.get('key')
 else if(path==='/api/ag/file')name=args.get('name')
 else if(path==='/api/ag/lib/file')name=args.get('f')
 if(!name)throw Error('该地址不提供预览。')
 pg=Number(new URLSearchParams(u.hash.slice(1)).get('page'))||1
 name=name.split('/').pop();label(name)
 const nat=path.match(/^\/d\/([\w.-]+)\/native\/\d+\.sld(asm|prt|drw)$/i)
 if(nat){
   const base='/d/'+nat[1]+'/'
   const data=await (await get(base+'data.json')).json()
   const ref=data.files.find(v=>base+v.url===path)
   if(!ref)throw Error('没有关联的 SolidWorks 资料。')
   const p=ref.ps[0],related='/#/n/'+nat[1]+'/'+encodeURIComponent(p||'')
   if(ref.img&&/^native\/\d+\.png$/i.test(ref.img)){
     show(ref.img,new Uint8Array(await (await get(base+ref.img)).arrayBuffer()))
     label(ref.n);bar.textContent='SolidWorks 保存时的预览图　'
   }else if(relatedPdf(data.files,ref,p)){
     const pdf=relatedPdf(data.files,ref,p),no=drawingNo(ref.n)
     relatedModel={p,url:related}
     show(no+'.pdf',new Uint8Array(await (await get(base+pdf.url)).arrayBuffer()))
     label('关联图纸 '+no+' · '+ref.n+' 无内嵌预览')
     return
   }else{
     label(ref.n);msg('该装配没有内嵌预览图。可查看系统内关联的装配和原图。')
     node(tip,'a','查看关联图纸').href=related+'?tab=原图'
   }
   if(p)node(bar,'a','查看关联位置 '+p).href=related
   return
 }
 if(!supported(name)&&!/\.zip$/i.test(name))throw Error('文件格式暂不支持在线查看。')
 const bytes=new Uint8Array(await (await get(u)).arrayBuffer())
 if(!bytes.length)throw Error('文件为空。')
 const projectPdf=/^\/d\/([^/]+)\/\1_(?:全部图纸|生产制图)\.pdf$/i.test(path)
 const projectDxf=path==='/api/file' && /^prod[/][^/]+[/][^/]+[.]dxf$/i.test(args.get('key')||'')
 show(name,bytes,projectPdf,projectDxf)
}
start().catch(fail)

window.addEventListener('hashchange',()=>location.reload())
