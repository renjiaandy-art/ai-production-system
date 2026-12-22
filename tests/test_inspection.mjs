// 用 node --test tests/test_inspection.mjs 运行。仅使用内存数据库和模拟图纸，不写现场数据。
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import assert from 'node:assert/strict';
import test from 'node:test';
import vm from 'node:vm';

const read = file => readFileSync(new URL('../'+file,import.meta.url),'utf8');
const { inspectionApi, drawingDigest } = await import('data:text/javascript;base64,'+
  Buffer.from(read('web/_worker.js')+'\nexport {inspectionApi, drawingDigest}').toString('base64'));
const scope={window:{}};
vm.runInNewContext(read('web/rk2/inspection.js'),scope);
const judge=scope.window.RKInspection.judge;
const item = {page:1,no:1,x:.2,y:.3,bx:.25,by:.35,name:'孔径',type:'尺寸',tool:'卡尺',note:'',unit:'mm',
  nominal:'0.1',upper:'+0.2',lower:'-0.1',actual:'0.3',requirement:'',manual:''};
const sheet={date:'2026-12-21',inspector:'测试',next:2,items:[item]};
const admin={id:1,role:'admin'};
export function fixture(bytes) {
  const storage=new DatabaseSync(':memory:');
  const db={prepare(sql){
    const stmt=storage.prepare(sql);let values=[];
    return {bind(...a){values=a;return this;},first(){return stmt.get(...values);},
      all(){return {results:stmt.all(...values)};},run(){return {meta:stmt.run(...values)};}};
  }};
  const env={DB:db,FILES:{async get(key){return {arrayBuffer:async()=>bytes(key)};}}};
  return (url,body,user=admin)=>{
    const req=new Request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    return inspectionApi(req,env,user,new URL(url),req.method);
  };
}
if (process.argv[1]?.endsWith('test_inspection.mjs')) {
  test('按有符号偏差进行十进制边界判断，未填值不能代入零',()=>{
    const label=v=>judge({...item,...v}).label;
    assert.equal(label({}),'合格');
    assert.equal(judge(item).limits,'0 ～ 0.3 mm');
    assert.equal(label({actual:'0'}),'合格');
    assert.equal(label({actual:'0.300001'}),'超差');
    assert.equal(label({lower:'0.2',upper:'0.1'}),'偏差颠倒');
    assert.equal(label({nominal:'10',lower:'0.1',upper:'0.2',actual:'10.1'}),'合格');
    assert.equal(label({lower:'0',upper:'0',actual:'0.099999'}),'超差');
    assert.equal(label({lower:'0',upper:'0',actual:'0.1'}),'合格');
    for(const k of ['nominal','lower','upper','actual','name']) assert.notEqual(label({[k]:''}),'合格');
    assert.equal(label({actual:'0x01'}),'数字有误');
    assert.equal(label({type:'符合性',manual:'合格'}),'待补充');
    assert.equal(label({type:'符合性',manual:'不合格',requirement:'无毛刺'}),'不合格');
  });
  test('独立批次、只读权限、换版隔离及并发冲突',async()=>{
    const bytes=new Uint8Array([1,2,3]).buffer;
    const api=fixture(()=>bytes);
    const url=new URL('http://localhost/api/inspection?code=TEST&part=1.2&file=prod/TEST/1.pdf&digest='+await drawingDigest(bytes));
    const body={revision:0,sheet,batch:'一批'};
    const get=async u=>(await api(u)).json();
    assert.equal((await get(url)).record,null);
    for(const user of [{role:'screen',lan:1},{role:'worker'},{role:'buyer'},{role:'tech',perms:'[]'}])
      assert.equal((await api(url,body,user)).status,403);
    assert.equal((await api(url,{...body,sheet:{...sheet,items:[item,item]}})).status,400);
    assert.equal((await api(url,{...body,sheet:{...sheet,items:[{...item,x:10}]}})).status,400);
    assert.equal((await api(url,body,{id:3,role:'qc'})).status,200);
    assert.deepEqual((await get(url)).record.sheet,sheet);
    assert.equal((await api(url,body)).status,409);
    assert.equal((await api(url,{...body,revision:2})).status,409);
    assert.equal((await api(url,{...body,revision:1})).status,200);
    assert.equal((await api(url,{...body,batch:'二批'})).status,200);
    assert.equal((await get(url)).batches.length,2);
    assert.equal((await get(url+'&batch=一批')).record.revision,2);
    const fresh=new URL(url);fresh.searchParams.set('part','1.3');
    assert.equal((await get(fresh)).record,null);
    url.searchParams.set('digest','b'.repeat(64));
    assert.equal((await get(url)).prior,true);
    assert.equal((await get(url)).record,null);
    assert.equal((await api(url,body)).status,409);
    url.searchParams.set('file','prod/OTHER/1.pdf');
    assert.equal((await api(url,body)).status,400);
  });
}
