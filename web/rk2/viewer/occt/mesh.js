importScripts('occt-import-js.js')
onmessage=async ({data:{ext,bytes}})=>{
 try{
  const oc=await occtimportjs()
  const method=ext==='brep'?'ReadBrepFile':ext==='iges'||ext==='igs'?'ReadIgesFile':'ReadStepFile'
  const model=oc[method](new Uint8Array(bytes),{linearUnit:'millimeter',linearDeflectionType:'bounding_box_ratio',linearDeflection:0.00045,angularDeflection:0.32})
  if(!model.success||!model.meshes.length)throw Error()
  const transfers=[],meshes=[]
  for(const v of model.meshes){
   const position=new Float32Array(v.attributes.position.array),normal=v.attributes.normal?new Float32Array(v.attributes.normal.array):null,index=new Uint32Array(v.index.array)
   transfers.push(position.buffer,index.buffer);if(normal)transfers.push(normal.buffer)
   meshes.push({position,normal,index,color:v.color,name:v.name})
  }
  postMessage({meshes},transfers)
 }catch(e){postMessage({error:true})}
}