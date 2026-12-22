// 只读前端代码，不调用现场接口。使用 node --test tests/test_inspection_prefill.mjs
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
const text=readFileSync(new URL('../web/rk2/inspection.js',import.meta.url),'utf8');
const ctx={window:{},pdfjsLib:{Util:{transform:(_,b)=>b}}};
vm.runInNewContext(text.replace('={mount,leave,judge}','={mount,leave,judge,autoSheet}'),ctx);
const {autoSheet,judge}=ctx.window.RKInspection;
const src={key:'prod/test/a.pdf'},part={o:{p:'1',n:'轴套',material:'钢'}};
const doc={numPages:1,async getPage(){return {getViewport:()=>({width:500,height:500}),
  async getTextContent(){return {items:['2026','Ø42','120±0.3'].map((str,i)=>({str,width:30,height:10,transform:[10,0,0,-10,100+i*80,150]}))}}}}};
const index={version:1,files:{[src.key]:{digest:'exact',marks:[
  {name:'内孔直径',nominal:'59',upper:'+0.30',lower:'+0.10',page:1,x:.4,y:.3,bx:.42,by:.33,actual:'123',manual:'合格',note:'旧记录'}
],parts:{'1':{marked:true,extra:[]},'2':{marked:false,extra:[{page:1,unplaced:true,type:'符合性',name:'材质核对',requirement:'铝'}]}}}}};
test('预填编号与要求，保持不同批次的实测结果隔离',async()=>{
  const generate=()=>autoSheet(index,src,part,'exact',doc);
  const s=await generate(),r=s.items[0];
  assert.equal(s.next,2);assert.equal(r.no,1);assert.equal(r.x,.4);assert.equal(s.inspector,'');
  assert.equal(r.actual+r.manual+r.note,'');assert.equal(judge(r).kind,'wait');
  r.actual='59.20';assert.equal(judge(r).kind,'pass');assert.equal((await generate()).items[0].actual,'');
});
test('换版文件不继承旧标注，普通数字不能自动充当尺寸，公差不齐不判定',async()=>{
  const {items}=await autoSheet(index,src,part,'changed',doc);
  assert.equal(items.length,2);assert.equal(items[0].nominal,'42');assert.equal(items[1].upper,'+0.3');
  items[0].actual='42';assert.equal(judge(items[0]).kind,'wait');
});
test('共享图纸分件预填，无法定位的清单项不画假坐标',async()=>{
  const {items}=await autoSheet(index,src,{o:{p:'2'}},'exact',doc);
  assert.equal(items[0].unplaced,true);assert.equal(items[0].requirement,'铝');
  const fallback=await autoSheet(null,{key:'drawing/test/base.pdf'},part,'new',doc);
  assert.equal(fallback.items.length,2);assert.ok(fallback.items.every(r=>r.unplaced && r.type==='符合性'));
});
