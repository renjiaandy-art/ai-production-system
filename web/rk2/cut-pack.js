// Preserve the actual cutting files, including splits, variants and true arcs.
// STORE-only ZIP, UTF-8 names. No conversion of the drawing geometry.
(function () {
  const encoder = new TextEncoder();
  const crc = Uint32Array.from({length:256}, (_, value) => {
    for (let i=0; i<8; i++) value = (value >>> 1) ^ ((value & 1) ? 0xedb88320 : 0);
    return value;
  });
  function zip(files) {
    const data = [], central = [];
    let offset = 0, size = 0;
    for (const file of files) {
      const name = encoder.encode(file.name), bytes = file.data;
      if (offset + bytes.length > 0xffffffff || files.length > 65535) throw Error('文件过多，请分批导出。');
      let hash = -1;
      for (const value of bytes) hash = (hash >>> 8) ^ crc[(hash ^ value) & 255];
      const h = new DataView(new ArrayBuffer(30)), c = new DataView(new ArrayBuffer(46));
      h.setUint32(0,0x04034b50,true); h.setUint16(4,20,true); h.setUint16(6,0x800,true);
      h.setUint16(12,33,true); h.setUint32(14,~hash,true);
      h.setUint32(18,bytes.length,true); h.setUint32(22,bytes.length,true); h.setUint16(26,name.length,true);
      c.setUint32(0,0x02014b50,true); c.setUint16(4,20,true);
      new Uint8Array(c.buffer,6,26).set(new Uint8Array(h.buffer,4));
      c.setUint32(42,offset,true);
      data.push(h,name,bytes); central.push(c,name);
      offset += 30 + name.length + bytes.length; size += 46 + name.length;
    }
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0,0x06054b50,true); end.setUint16(8,files.length,true); end.setUint16(10,files.length,true);
    end.setUint32(12,size,true); end.setUint32(16,offset,true);
    return new Blob([...data,...central,end], {type:'application/zip'});
  }
  function safe(s) { return String(s).replace(/[^一-鿿a-zA-Z0-9_.-]/g,'_').replace(/\.\.+/g,'_'); }
  // 只读本系统导出的毫米 DXF。拆分料取 CUT 闭合直线轮廓的外接矩形。
  // 缺轮廓、含圆弧或与整张毛坯不符时，留给工艺复核。
  function bounds(text) {
    const lines = text.split(/\r?\n/).map(x => x.trim());
    let entity, inSection = false, outer;
    const bends = [];
    const fail = () => { throw Error('拆分图外形需复核'); };
    function finish() {
      if (!entity || !inSection) return;
      const {type,fields} = entity, layer = fields[8]?.[0];
      if (layer === 'BEND' && type === 'LINE') {
        bends.push([+fields[10],+fields[20]],[+fields[11],+fields[21]]);
      }
      if (layer !== 'CUT' || type === 'CIRCLE') return;
      if (type !== 'LWPOLYLINE' || !(+fields[70] & 1) || fields[42]?.some(x => +x)) fail();
      const xs = fields[10].map(Number), ys = fields[20].map(Number);
      if (xs.length < 3 || xs.length !== ys.length || xs.length !== +fields[90]) fail();
      const left = Math.min(...xs), top = Math.min(...ys);
      const w = Math.max(...xs)-left, h = Math.max(...ys)-top;
      if (!(w>0 && h>0)) fail();
      const box = {left, top, w, h};
      const inside = (a,b) => a.left >= b.left && a.top >= b.top && a.left+a.w <= b.left+b.w+0.001 && a.top+a.h <= b.top+b.h+0.001;
      if (!outer || inside(outer,box)) outer=box;
      else if (!inside(box,outer)) fail();
    }
    for (let i=0; i+1<lines.length; i+=2) {
      const k=lines[i], v=lines[i+1];
      if (k==='0') {
        finish();
        if (v==='ENDSEC') inSection=false;
        entity={type:v,fields:{}};
      } else if (entity) {
        if (entity.type==='SECTION' && k==='2') inSection=v==='ENTITIES';
        (entity.fields[k] ||= []).push(v);
      }
    }
    if (!outer || inSection) fail();
    const {left,top,w,h}=outer;
    // BEND 为辅助标记，不扩大切割毛坯。将越界标记单列提示。
    const bendOutside = bends.some(([x,y])=>!(x>=left-0.01 && y>=top-0.01 && x<=left+w+0.01 && y<=top+h+0.01));
    return {w,h,bendOutside};
  }
  async function splitBlanks(o) {
    const parts=(o.prod?.files || []).filter(f=>f.cut);
    if (parts.length && parts.every(f=>f.cutHash && f.cutSize)) {
      return parts.map(f=>({w:f.cutSize[0], h:f.cutSize[1], qty:f.qty*o.batchSets,
        label:f.label || f.releaseName, bendOutside:false}));
    }
    if (!o.cut_pieces && !parts.some(f=>/拆分/.test(f.label))) return null;
    const pieces=await Promise.all(parts.map(async f=>{
      if (f.nodxf || !f.f || !(f.qty>0)) throw Error('缺拆分图');
      const r=await fetch('/api/file?key='+encodeURIComponent('prod/'+o.code+'/'+f.f+'.dxf'),{cache:'no-cache'});
      if (!r.ok) throw Error('拆分图读取失败');
      return {...bounds(await r.text()),qty:f.qty*o.batchSets,label:f.label};
    }));
    if(o.cut_pieces) {
      const cuts=o.cut_pieces;
      if(cuts.length!==pieces.length || !pieces.length || pieces.some((piece,i)=>{
        const cut=cuts[i];
        return !(piece.qty>0 && Number.isSafeInteger(piece.qty)) || piece.qty!==cut.qty*o.tq ||
          Math.abs(Math.max(piece.w,piece.h)-cut.l)>0.01 || Math.abs(Math.min(piece.w,piece.h)-cut.w)>0.01;
      })) throw Error('框条尺寸或数量不符');
      return pieces;
    }
    const expected=+(parts[0].label.match(/\d+\s*\/\s*(\d+)/)?.[1]);
    const matches=(a,b)=>Math.abs(a-b)<=1;
    // BOM 毛坯尺寸取整到毫米。拼回后须与长宽分别相符。
    const fits=(x,y)=>{
      const sum=pieces.reduce((n,p)=>n+p[x]*p.qty/o.tq,0);
      const span=Math.max(...pieces.map(p=>p[y]));
      return (matches(sum,o.blank_l) && matches(span,o.blank_w)) ||
             (matches(sum,o.blank_w) && matches(span,o.blank_l));
    };
    if (pieces.length!==expected || !pieces.every(p=>Number.isSafeInteger(p.qty)) ||
        !(fits('w','h') || fits('h','w'))) throw Error('拆分尺寸或数量不符');
    return pieces;
  }
  async function preview(button, rows, title) {
    const jobs = [], missing = [];
    for (const o of rows) {
      const files = (o.prod?.files || []).filter(f => f.cut && !f.nodxf && f.f);
      if (o.blockCut) missing.push(o.code + ' 件 ' + o.p + ' 暂停下料');
      else if (!files.length || files.length !== o.prod.files.filter(f=>f.cut).length) missing.push(o.code + ' 件 ' + o.p);
      for (const f of files) {
        const qty = !f.cutHash && files.length === 1 ? o.tq : Number(f.qty) * o.batchSets;
        if (!(qty > 0)) missing.push(o.code + ' 件 ' + o.p + ' 数量');
        jobs.push({o, f, qty});
      }
    }
    if (missing.length) return alert('以下零件暂停下料、缺独立下料文件或数量，本组暂不能查看。请到生产图纸页核对。\n' + missing.join('、'));
    const orig = button.textContent;let tab,sent=false;
    button.disabled = true;
    try {
      tab=RKRead.prepare();
      const entries = [], lines = [['项目','本次套数','BOM序号','名称','图样','组别','本次合计件数','下料文件']];
      const seen = new Set();
      for (const [i, {o,f,qty}] of jobs.entries()) {
        if (!button.isConnected) return;
        button.textContent = '读取 ' + (i+1) + '/' + jobs.length;
        const path = safe(o.code) + '/' + (f.cutHash ? f.releaseName : safe(f.f) + '.dxf');
        if (f.cutHash && (!f.releaseName || /[\\/]/.test(f.releaseName))) throw Error('下料文件名异常');
        if (seen.has(path)) throw Error('下料文件重名，请核对 ' + path);
        seen.add(path);
        const expected = f.cutHash || f.cutDigest;
        const revision = expected ? '&cutDigest=' + encodeURIComponent(expected) : '';
        const r = await fetch('/api/file?key=' + encodeURIComponent('prod/' + o.code + '/' + f.f + '.dxf') + revision, {cache:'no-store'});
        const bytes = new Uint8Array(await r.arrayBuffer());
        if (!r.ok || !/SECTION|AutoCAD Binary DXF/.test(new TextDecoder().decode(bytes.slice(0,4096)))) throw Error('无法读取 ' + path);
        {
          const head = new TextDecoder().decode(bytes.slice(0,32768));
          if (!/\$ACADVER\s+1\s+AC1021\b/.test(head) || !/\$INSUNITS\s+70\s+4\b/.test(head)) throw Error('版本或单位有误 ' + path);
          if (!/\$DIMLFAC\s+40\s+1(?:\.0+)?\s/.test(head) || !/\$TILEMODE\s+70\s+1\s/.test(head))
            throw Error('下料图标注倍率或模型空间异常 '+path);
          if (expected && globalThis.crypto?.subtle) {
            const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)), x=>x.toString(16).padStart(2,'0')).join('');
            if (hash!==expected) throw Error('图纸版本已变化，请刷新后核对 ' + path);
          }
        }
        if (!f.cutHash && /拆分/.test(f.label) && bounds(new TextDecoder().decode(bytes)).bendOutside)
          throw Error(o.code+' / '+o.p+' '+f.label+' 的折弯线超出切割轮廓，请先复核。');
        entries.push({name:path,data:bytes});
        lines.push([o.code,o.batchSets,o.p,o.n,f.label || '',title,qty,path]);
      }
      const cell = v => '"' + String(v).replace(/^[=+@-]/,"'$&").replace(/"/g,'""') + '"';
      entries.unshift({name:'加工数量清单.csv', data:encoder.encode('\uFEFF' + lines.map(r => r.map(cell).join(',')).join('\r\n'))});
      if (!button.isConnected) return;
      tab.send(zip(entries),safe(title)+'_分项目下料.zip');sent=true;
    } catch (e) { alert('本组未打开。' + e.message); }
    finally { if(!sent)tab?.cancel();button.disabled = false; button.textContent = orig; }
  }
  window.RKCutPack = { preview, splitBlanks };
})();
