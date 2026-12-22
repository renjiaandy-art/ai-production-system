'use strict';
const host=document.getElementById('stage')
const report=(state,msg='')=>parent.postMessage({app:'rkview',state,msg},location.origin)
window.addEventListener('message',async function openMsg(e){
 if(e.source!==parent || e.origin!==location.origin || e.data?.app!=='rkview'||!(e.data.file instanceof File))return
 window.removeEventListener('message',openMsg)
 const f=e.data.file,ext=f.name.split('.').pop().toLowerCase()
 try{
  if(['dwg','dxf'].includes(ext)){
    if(ext==='dwg'&&!/^AC\d{4}/.test(await f.slice(0,6).text()))throw issue('DWG 文件头无法识别。请检查文件是否损坏，或另存为 DXF。')
    await (await import('./cad.js?v=cadedit1221a')).draw(host,f,e.data.view)
    report('ok',ext==='dwg'?'注意：DWG 转换的块、文字和外部参照可能不完整。另存 DXF 仅供沟通，请核对原图。':'仅修改浏览器副本 · BZ 指示批注 · Ctrl + S 下载 DXF · F1 快捷键 · 修改稿需复核后才能用于生产')
  }else if(ext==='pdf')await showPDF(f,e.data.page)
  else await showModel(f,ext)
 }catch(err){console.error(err);report('fail',err.user||(/WebGL|无法解析/.test(err.message)?err.message:'')||'文件无法打开，请检查格式或重新导出。')}
})
report('ready')

function issue(user){return Object.assign(new Error(user),{user})}
function loadScript(url){return new Promise((resolve,reject)=>{const s=document.createElement('script');s.src=url;s.onload=resolve;s.onerror=()=>reject(issue('看图组件加载失败，请刷新后再试。'));document.head.append(s)})}
for(const type of ['dragover','drop'])window.addEventListener(type,e=>{
 e.preventDefault()
 if(type==='drop'&&e.dataTransfer.files.length)parent.postMessage({app:'rkview',state:'drop',files:[...e.dataTransfer.files]},location.origin)
},true)
function button(row,label,run,title=''){
 const b=document.createElement('button');b.textContent=label;b.title=title||label;b.onclick=run;row.appendChild(b);return b
}
function panel(cls='tools'){const div=document.createElement('div');div.className=cls;host.appendChild(div);return div}
async function parseCAD(f,ext){
 const worker=new Worker('occt/mesh.js')
 try{
  const bytes=await f.arrayBuffer()
  return await new Promise((resolve,reject)=>{
   const fail=()=>reject(issue('没有读到三维几何体。请确认文件完整，或另存为 STEP 后重试。'))
   worker.onmessage=e=>e.data.error?fail():resolve(e.data.meshes)
   worker.onerror=fail;worker.postMessage({ext,bytes},[bytes])
  })
 }finally{worker.terminate()}
}
async function showModel(file,ext){
 await loadScript('/lib/three.min.js');await loadScript('/lib/OrbitControls.js')
 const T=THREE, group=new T.Group(),scaleUnits=['step','stp','igs','iges'].includes(ext)?' mm':ext.startsWith('gl')?' m':'（模型单位）'
 const material=c=>new T.MeshStandardMaterial({color:c||0x729dcc,roughness:.68,metalness:.12,side:T.DoubleSide})
 report('progress','正在解析三维模型…')
 if(['step','stp','igs','iges','brep'].includes(ext)){
  const meshes=await parseCAD(file,ext)
  for(const v of meshes){
   const g=new T.BufferGeometry();g.setIndex(new T.BufferAttribute(v.index,1));g.setAttribute('position',new T.BufferAttribute(v.position,3))
   if(v.normal)g.setAttribute('normal',new T.BufferAttribute(v.normal,3));else g.computeVertexNormals()
   const obj=new T.Mesh(g,material(v.color?new T.Color().fromArray(v.color).multiplyScalar(.74):null))
   obj.name=v.name||'实体 '+(group.children.length+1);group.add(obj)
  }
 }else{
  const bytes=await file.arrayBuffer()
  if(ext==='stl'){
   await loadScript('/lib/STLLoader.js')
   if(bytes.byteLength>=84){const count=new DataView(bytes).getUint32(80,true);if(count*50+84>bytes.byteLength&&!/^\s*solid/i.test(new TextDecoder().decode(bytes.slice(0,80))))throw issue('STL 数据不完整。')}
   group.add(new T.Mesh(new T.STLLoader().parse(bytes),material()))
  }else if(ext==='obj'){
   await loadScript('/lib/OBJLoader.js');group.add(new T.OBJLoader().parse(new TextDecoder().decode(bytes)))
  }else{
   await loadScript('/lib/GLTFLoader.js')
   const mgr=new T.LoadingManager()
   mgr.setURLModifier(s=>{if(!/^(data:|blob:)/i.test(s))throw issue('模型引用了外部贴图或数据，请导出为单文件 GLB。');return s})
   const model=await new T.GLTFLoader(mgr).parseAsync(bytes,'')
   group.add(model.scene);group.rotation.x=Math.PI/2
  }
 }
 const objects=[]
 group.traverse(o=>{if(o.isMesh&&o.geometry.attributes.position?.count){objects.push(o);if(!o.name)o.name='网格 '+objects.length;o.userData.rvMaterial=o.material}})
 if(!objects.length)throw issue('没有找到可显示的三角面。请导出实体或曲面模型。')
 const bounds=new T.Box3().setFromObject(group),size=bounds.getSize(new T.Vector3()),radius=size.length()/2
 if(!(radius>0)||!isFinite(radius))throw issue('模型没有有效的几何范围。')
 group.position.sub(bounds.getCenter(new T.Vector3()))
 const scene=new T.Scene();scene.add(group)
 const camera=new T.OrthographicCamera(-1,1,1,-1,radius*.001,100*radius)
 const renderer=new T.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:false})
 renderer.setPixelRatio(Math.min(devicePixelRatio||1,2));renderer.outputEncoding=T.sRGBEncoding
 host.className='solid';host.append(renderer.domElement)
 camera.up.set(0,0,1);camera.position.set(radius,-radius,radius);const ctrl=new T.OrbitControls(camera,renderer.domElement);ctrl.screenSpacePanning=true;ctrl.maxZoom=5000;ctrl.minZoom=.01
 camera.up.set(0,0,1)
 const light=new T.DirectionalLight(0xffffff,.68);light.position.set(.5,.6,1)
 const rim=new T.DirectionalLight(0xc5e3ff,.25);rim.position.set(-1,-1,.3)
 camera.add(light,rim);scene.add(camera,new T.HemisphereLight(0xf6f9ff,0x99aac4,.43))
 let pending=0
 const paint=()=>{if(!pending)pending=requestAnimationFrame(()=>{pending=0;renderer.render(scene,camera)})}
 ctrl.addEventListener('change',paint)
 function resize(){
  const w=host.clientWidth||1,h=host.clientHeight||1,hh=radius*1.12*Math.max(1,h/w)
  camera.left=-hh*w/h;camera.right=-camera.left;camera.bottom=-hh;camera.top=hh;camera.updateProjectionMatrix()
  renderer.setSize(w,h);paint()
 }
 const obs=new ResizeObserver(resize);obs.observe(host);resize()
 function view(x,y,z){
  const dir=new T.Vector3(x,y,z).normalize()
  camera.up.set(0,0,1)
  camera.position.copy(dir.multiplyScalar(radius*5))
  ctrl.target.set(0,0,0);camera.lookAt(ctrl.target);camera.zoom=1;camera.updateProjectionMatrix();ctrl.update()
  const world= camera.matrixWorldInverse
  let mx=0,my=0;for(const i of [-1,1])for(const j of [-1,1])for(const k of [-1,1]){
   const pt=new T.Vector3(size.x*i/2,size.y*j/2,size.z*k/2).applyMatrix4(world)
   mx=Math.max(mx,Math.abs(pt.x));my=Math.max(my,Math.abs(pt.y))
  }
  camera.zoom=Math.min(camera.right/mx,camera.top/my)*.8;camera.updateProjectionMatrix();paint()
 }
 const tools=panel(),info=panel('modelinfo'),dim=panel('dims'),selected=material(0xffb23d)
 const fmt=v=>Number(v.toPrecision(5)).toLocaleString('zh-CN',{maximumFractionDigits:5,useGrouping:false})
 dim.textContent=objects.length+' 个网格　 外形参考　'+size.toArray().map(fmt).join(' × ')+scaleUnits
 let current=null,line=false
 function choose(obj){
  if(current)current.material=current.userData.rvMaterial
  current=obj;if(obj)obj.material=selected
  info.textContent=obj?'已选　'+obj.name:'';hide.disabled=solo.disabled=!obj;paint()
 }
 for(const [lab,...v] of [['轴测',1,-1.45,1],['主视',0,-1,0],['俯视',0,0,1],['右视',1,0,0],['后视',0,1,0]])button(tools,lab,()=>view(...v))
 const ed=button(tools,'轮廓线',()=>{
  line=!line;ed.classList.toggle('pressed',line)
  for(const o of objects){
   if(!o.userData.rvEdge&&line){
    const l=new T.LineSegments(new T.EdgesGeometry(o.geometry,27),new T.LineBasicMaterial({color:0x182537,transparent:true,opacity:.74}))
    o.add(l);o.userData.rvEdge=l
   }
   if(o.userData.rvEdge)o.userData.rvEdge.visible=line
  }paint()
 })
 const hide=button(tools,'隐藏选中',()=>{if(current){current.visible=false;choose(null)}})
 const solo=button(tools,'仅看选中',()=>{if(current){objects.forEach(o=>o.visible=o===current||o.getObjectById(current.id)!=null);choose(null)}})
 button(tools,'全部显示',()=>{objects.forEach(o=>o.visible=true);choose(null)})
 button(tools,'切换底色',()=>host.classList.toggle('light'))
 button(tools,'复位',()=>{objects.forEach(o=>o.visible=true);choose(null);view(1,-1.45,1)})
 const canvas=renderer.domElement;canvas.ondblclick=()=>view(1,-1.45,1);let start
 canvas.onpointerdown=e=>{start=[e.clientX,e.clientY]}
 canvas.onpointerup=e=>{
  if(!start||e.button!==0||Math.hypot(e.clientX-start[0],e.clientY-start[1])>4)return
  const ray=new T.Raycaster();ray.setFromCamera({x:e.clientX/host.clientWidth*2-1,y:1-e.clientY/host.clientHeight*2},camera)
  const hit=ray.intersectObjects(objects.filter(o=>{for(let p=o;p;p=p.parent)if(!p.visible)return false;return true}),false)[0];choose(hit?.object||null)
 }
 choose(null);view(1,-1.45,1)
 if(objects.length<450 && objects.reduce((a,o)=>a+(o.geometry.index?.count||o.geometry.attributes.position.count),0)<900000)ed.click()
 report('ok','左键旋转 · 右键平移 · 滚轮缩放 · 单击选择网格')
}

async function showPDF(file,initial){
 await loadScript('/lib/pdfjs/pdf.min.js')
 pdfjsLib.GlobalWorkerOptions.workerSrc='/lib/pdfjs/pdf.worker.min.js'
 const task=pdfjsLib.getDocument({data:await file.arrayBuffer(),isEvalSupported:false,cMapUrl:'/lib/pdfjs/cmaps/',cMapPacked:true})
 const pdf=await task.promise.catch(e=>{throw issue(e.name==='PasswordException'?'PDF 受密码保护，请先解锁。':'无法读取这个 PDF，请检查文件是否完整。')})
 let n=Math.min(pdf.numPages,Math.max(1,Math.trunc(+initial)||1)),z=1,mode='fit',version=0
 const box=panel('paper'),tools=panel(),prev=button(tools,'上一页',()=>go(n-1)),input=document.createElement('input')
 input.type='number';input.min=1;input.max=pdf.numPages;input.title='输入页码';input.value=n
 tools.append(input,document.createTextNode('/ '+pdf.numPages))
 const next=button(tools,'下一页',()=>go(n+1))
 const label=document.createElement('span')
 button(tools,'−',()=>zoom(.8));tools.append(label);button(tools,'＋',()=>zoom(1.25))
 button(tools,'适应窗口',()=>{mode='fit';z=1;render()})
 button(tools,'适应宽度',()=>{mode='width';z=1;render()})
 function go(i){n=Math.round(Math.min(pdf.numPages,Math.max(1,+i||1)));input.value=n;render()}
 function zoom(f){z=Math.min(15,Math.max(.3,z*f));render(true)}
 input.onchange=()=>go(input.value);input.onkeydown=e=>{if(e.key==='Enter')input.blur()}
 const update=async keep=>{
  const serial=++version,pg=await pdf.getPage(n)
  if(serial!==version)return
  const v=pg.getViewport({scale:1}),w=box.clientWidth-28,h=box.clientHeight-26
  if(w<=0||h<=0)return
  const s=z*Math.min(w/v.width,mode==='width'?Infinity:h/v.height),vp=pg.getViewport({scale:s})
  const d=Math.min(devicePixelRatio||1.5,2,Math.sqrt(11000000/(vp.width*vp.height)),7900/Math.max(vp.width,vp.height))
  const c=document.createElement('canvas');c.width=Math.ceil(vp.width*d);c.height=Math.ceil(vp.height*d)
  c.style.width=vp.width+'px';c.style.height=vp.height+'px'
  await pg.render({canvasContext:c.getContext('2d'),viewport:vp,transform:[d,0,0,d,0,0]}).promise
  if(serial!==version)return
  const x=(box.scrollLeft+box.clientWidth/2)/box.scrollWidth,y=(box.scrollTop+box.clientHeight/2)/box.scrollHeight
  box.replaceChildren(c);box.scrollLeft=keep?x*box.scrollWidth-box.clientWidth/2:0;box.scrollTop=keep?y*box.scrollHeight-box.clientHeight/2:0
  prev.disabled=n===1;next.disabled=n===pdf.numPages;label.textContent=Math.round(s*100)+'%'
 }
 const render=keep=>update(keep).catch(()=>report('fail','此页无法显示，请检查 PDF 文件。'))
 let pointer=null
 box.onpointerdown=e=>{box.setPointerCapture(e.pointerId);pointer=[e.clientX,e.clientY,box.scrollLeft,box.scrollTop]}
 box.onpointermove=e=>{if(pointer){box.scrollLeft=pointer[2]+pointer[0]-e.clientX;box.scrollTop=pointer[3]+pointer[1]-e.clientY}}
 box.onlostpointercapture=()=>pointer=null
 let timer
 box.addEventListener('wheel',e=>{if(e.ctrlKey||e.metaKey){e.preventDefault();z=Math.min(15,Math.max(.3,z*(e.deltaY<0?1.12:.9)));clearTimeout(timer);timer=setTimeout(()=>render(true),120)}},{passive:false})
 await update();new ResizeObserver(()=>{clearTimeout(timer);timer=setTimeout(()=>render(true),140)}).observe(box)
 report('ok',pdf.numPages+' 页 · 可输入页码跳转 · 拖动平移 · ⌘ / Ctrl 加滚轮缩放')
}
