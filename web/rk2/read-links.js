(() => {
  'use strict'
  const base='/rk2/read/'
  const valid=/\.(?:pdf|step|stp|igs|iges|brep|stl|obj|gltf|glb|dxf|dwg|zip|xlsx|txt|md|png|jpe?g|sldprt|slddrw|sldasm)$/i
  function urlFor(src){
    if(!src || src.startsWith('#'))return src
    let u,path,name
    try{u=new URL(src,location.href);path=decodeURIComponent(u.pathname)}catch{return src}
    if(u.origin!==location.origin || !(/^\/d\//.test(path)||['/api/file','/api/ag/file','/api/ag/lib/file','/训练项目复核清单.xlsx'].includes(path)))return src
    name=path==='/api/file'?u.searchParams.get('key'):path==='/api/ag/lib/file'?u.searchParams.get('f'):path==='/api/ag/file'?u.searchParams.get('name'):path
    if(!valid.test(name))return src
    return base+'#'+new URLSearchParams({src:u.pathname+u.search+u.hash})
  }
  function anchor(a){
    if(a.tagName!=='A'||a.id==='allx'||a.id==='cutExport'||a.id==='cadSetDownload'||!a.hasAttribute('href'))return
    const src=a.getAttribute('href'),url=urlFor(src)
    if(url===src)return
    a.removeAttribute('download');a.href=url;a.target='_blank';a.rel='noopener'
    if(!a.title)a.title='在新标签页查看'
  }
  const scan=el=>{
    if(el.nodeType!==1)return
    if(el.matches('a[href]'))anchor(el)
    else if(!['SVG','CANVAS','PATH'].includes(el.tagName.toUpperCase()))el.querySelectorAll('a[href]').forEach(anchor)
  }
  const observer=new MutationObserver(changes=>{
    for(const m of changes)if(m.type==='attributes')anchor(m.target);else m.addedNodes.forEach(scan)
  })
  observer.observe(document.documentElement,{childList:true,subtree:true,attributeFilter:['href']})
  scan(document.documentElement)
  function open(src){window.open(urlFor(src),'_blank','noopener')}
  // Start the new tab during the user gesture. Only send a generated file to that tab.
  function prepare(){
    const w=window.open('about:blank','_blank')
    if(!w)throw Error('请允许此站点打开新标签页。')
    w.opener=null;w.document.title='正在整理图纸';w.document.body.textContent='正在整理图纸，请稍候…'
    return {send(blob,name){
      if(w.closed)return
      const src=URL.createObjectURL(blob)
      w.location.replace(base+'#'+new URLSearchParams({src,name}))
      const timer=setInterval(()=>{if(w.closed){URL.revokeObjectURL(src);clearInterval(timer)}},2500)
    },cancel(){if(!w.closed)w.close()}}
  }
  window.RKRead={urlFor,open,prepare}
})()
