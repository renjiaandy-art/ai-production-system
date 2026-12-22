/* 材料请购（按原材料排版算张数/根数，对照库存算缺口）+ 库存管理（仓管录入、出入库、盘点） */
(function () {
  const U = () => window.RKU;
  const DEN = (g) => (/不锈钢|^3[01]\d|^1\.4/.test(g || '') ? 7.93 : 7.85);
  const SHEETS = [[6000, 1500], [3000, 1500], [2500, 1250], [6000, 2000], [8000, 2200]];
  const st = { sheet: 'auto', bar: 6000, gap: 10, stock: null };
  const normSpec = (s) => String(s || '').toUpperCase().replace(/[×*]/g, 'X').replace(/\s+/g, '').replace(/MM$/, '');
  const profileKey = (g, spec) => normSpec(g) + '|' + normSpec(spec);
  const isPart = (o) => o.pn && o.k !== 'assembly';
  const has = (o, t) => (o.rt || []).includes(t);
  const secKey = (o) => (o.sp2 && !/^\d-\d+$/.test(o.sp2) ? o.sp2 : (o.sz ? (o.n.split('·').pop().replace(/\s*\d.*$/, '') + ' ' + o.sz) : o.n.split('·').pop())).replace(/\s+/g, ' ').trim();
  async function api(path, body, method) { const r = await fetch('/api' + path, body ? { method: method || 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) } : { method: method || 'GET' }); const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || r.status); return j; }
  async function stock(force) { if (!st.stock || force) { try { st.stock = await api('/stock'); } catch (e) { st.stock = { items: [], logs: [], can: false, err: e.message }; } } return st.stock; }
  // ---------- 矩形排版(MaxRects，允许旋转 90°) ----------
  function nestSheet(W, H, parts, gap) {
    let free = [{ x: gap, y: gap, w: W - 2 * gap, h: H - 2 * gap }]; const placed = [], rest = [];
    for (const p of parts) {
      let best = null;
      for (const r of free) for (const rot of [0, 1]) { const w = (rot ? p.h : p.w) + gap, h = (rot ? p.w : p.h) + gap; if (w <= r.w + gap && h <= r.h + gap) { const sc = Math.min(r.w - w, r.h - h); if (!best || sc < best.sc || (sc === best.sc && r.y < best.y)) best = { x: r.x, y: r.y, w, h, rot, sc }; } }
      if (!best) { rest.push(p); continue; }
      placed.push({ p, x: best.x, y: best.y, rot: best.rot, w: best.w - gap, h: best.h - gap });
      const nf = []; const b = best;
      for (const r of free) {
        if (b.x >= r.x + r.w || b.x + b.w <= r.x || b.y >= r.y + r.h || b.y + b.h <= r.y) { nf.push(r); continue; }
        if (b.x > r.x) nf.push({ x: r.x, y: r.y, w: b.x - r.x, h: r.h }); if (b.x + b.w < r.x + r.w) nf.push({ x: b.x + b.w, y: r.y, w: r.x + r.w - b.x - b.w, h: r.h });
        if (b.y > r.y) nf.push({ x: r.x, y: r.y, w: r.w, h: b.y - r.y }); if (b.y + b.h < r.y + r.h) nf.push({ x: r.x, y: b.y + b.h, w: r.w, h: r.y + r.h - b.y - b.h });
      }
      free = nf.filter((r, i) => r.w > 5 && r.h > 5 && !nf.some((q, j) => j !== i && q.x <= r.x && q.y <= r.y && q.x + q.w >= r.x + r.w && q.y + q.h >= r.y + r.h && (j < i || q.w * q.h > r.w * r.h)));
    }
    return { placed, rest };
  }
  // pool: [{L,W,n,src}] 按顺序用；返回 sheets 和超尺寸件
  function nest(pieces, pool, gap) {
    let todo = pieces.slice().sort((a, b) => b.w * b.h - a.w * a.h); const sheets = [], over = [];
    const maxDim = Math.max(...pool.map((s) => Math.max(s.L, s.W)));
    todo = todo.filter((p) => { const fits = pool.some((s) => (p.w <= s.L - 2 * gap && p.h <= s.W - 2 * gap) || (p.h <= s.L - 2 * gap && p.w <= s.W - 2 * gap)); if (!fits) over.push(p); return fits; });
    for (const s of pool) {
      let n = 0; while (todo.length && (s.n == null || n < s.n)) { const r = nestSheet(s.L, s.W, todo, gap); if (!r.placed.length) break; sheets.push({ L: s.L, W: s.W, src: s.src, id: s.id, placed: r.placed, util: r.placed.reduce((a, q) => a + q.p.area, 0) / (s.L * s.W) }); todo = r.rest; n++; }
      if (!todo.length) break;
    }
    return { sheets, over: over.concat(todo), maxDim };
  }
  function ffd(pieces, pool, kerf) { const bars = []; const over = []; pieces = pieces.slice().sort((a, b) => b.L - a.L); const left = pool.map((s) => ({ ...s, used: 0 }));
    for (const p of pieces) { let b = bars.find((x) => x.left >= p.L + kerf); if (!b) { const s = left.find((x) => (x.n == null || x.used < x.n) && x.L >= p.L); if (!s) { over.push(p); continue; } s.used++; b = { L: s.L, src: s.src, id: s.id, left: s.L, cuts: [] }; bars.push(b); } b.cuts.push(p); b.left -= p.L + kerf; }
    return { bars, over }; }
  // ---------- 需求 ----------
  async function demand(books, readSplits=false) {
    const notes = []; const matN = RKBatch.grade; const plates = new Map(), profs = new Map(), items = new Map(); const kgm = {};
    const shapes = await Promise.all(books.map(b => window.RK.models[b.code]?.geo ||
      fetch('/d/'+encodeURIComponent(b.code)+'/geo.json',{cache:'no-cache'}).then(r => r.ok ? r.json() : {})));
    for (const [index,b] of books.entries()) {
      const geo = shapes[index];
      for (const o of b.order.flatMap(RKBatch.sawRows)) {
        if ((b.training||b.development) && o.noDemand) continue;
        if (isPart(o) && (has(o, 'LASER') || has(o, 'FLAME') || has(o, 'PLASMA') || has(o, 'PUNCH') || o.thickness)) {
          const g = matN(o.material) || '未注材料', t = +o.thickness || 0; const k = g + '|' + t; const x = plates.get(k) || { g, t, kinds: 0, n: 0, kg: 0, pcs: [], nod: [], sources: [] }; x.sources.push(o); x.kinds++; x.n += o.tq; x.kg += (o.uw || 0) * o.tq;
          plates.set(k,x);
          if (readSplits || o.cut_pieces) {
            let blanks;
            try { blanks = await RKCutPack.splitBlanks(o); }
            catch (_) { x.nod.push({...o,splitError:true}); continue; }
            if (blanks) {
              if(o.cut_pieces)x.n+=blanks.reduce((sum,v)=>sum+v.qty,0)-o.tq;
              for (const {w,h,qty,label,bendOutside} of blanks) {
                if (bendOutside) notes.push(o.code+' / '+o.p+' '+label+' 按切割外形 '+U().fmt(w,3)+' × '+U().fmt(h,3)+' mm 计料，折弯线超出轮廓，加工前请复核。');
                RKBatch.checkSize(x.pcs.length+qty);
                for (let i=0;i<qty;i++) x.pcs.push({o,code:b.code,w:Math.max(w,h),h:Math.min(w,h),area:w*h,label});
              }
              continue;
            }
          }
          let w = 0, h = 0, prof = null; const s = geo[o.pn] && geo[o.pn][0];
          if (s?.profile?.length && geo[o.pn].length === 1) { const xs = s.profile.map((q) => q[0]), ys = s.profile.map((q) => q[1]); w = Math.max(...xs) - Math.min(...xs); h = Math.max(...ys) - Math.min(...ys); if (s.depth > Math.min(w, h) / 3) { w = 0; } else prof = s; }
          if (o.blank_l && o.blank_w && (!prof || Math.abs(w-o.blank_l)>0.01 || Math.abs(h-o.blank_w)>0.01)) {
            w = o.blank_l; h = o.blank_w; prof = null;
          }
          if (!w) { w = o.blank_l || o.dim_l || 0; h = o.blank_w || o.dim_w || 0; }
          RKBatch.checkSize(x.pcs.length + o.tq);
          if (w && h) for (let i = 0; i < Math.round(o.tq); i++) x.pcs.push({ o, code: b.code, w: Math.max(w, h), h: Math.min(w, h), sw: w < h, prof, area: w * h }); else x.nod.push(o);

        } else if (isPart(o) && (has(o, 'SAW') || has(o, 'TUBE'))) {
          const key = secKey(o); const k = profileKey(matN(o.material),key); const x = profs.get(k) || { s: key, g: matN(o.material) || '', kinds: 0, n: 0, kg: 0, pcs: [], nod: [], sources: [] }; x.sources.push(o); x.kinds++; x.n += o.tq; x.kg += (o.uw || 0) * o.tq;
          const L = o.dim_l || 0; if (L) { RKBatch.checkSize(x.pcs.length + o.tq); for (let i = 0; i < Math.round(o.tq); i++) x.pcs.push({ o, code: b.code, L }); if (o.uw) (kgm[k] = kgm[k] || []).push(o.uw / L * 1000); } else x.nod.push(o); profs.set(k, x);
        } else if (o.k === 'purchased' || o.k === 'standard' || (!o.pn && (o.c === 'buy' || o.c === 'std'))) {
          const k = normSpec(o.n + '|' + (o.sp || '')); const x = items.get(k) || { n: o.n, sp: o.sp || '', std: o.k === 'standard' || o.c === 'std', q: 0, list: [] }; x.q += o.tq; x.list.push([b.code, o]); items.set(k, x);
        }
      }
    }
    for (const [k, v] of Object.entries(kgm)) { v.sort((a, b) => a - b); kgm[k] = v[Math.floor(v.length / 2)]; }
    return { plates, profs, items, kgm, notes };
  }
  const plateMatch = (s, g, t) => s.type === 'plate' && RKBatch.grade(s.grade) === g && parseFloat(s.spec) === t;
  // ---------- 请购页 ----------
  function buy(main,b) {
    RKBatch.mount(main,'buy',b.code,(view,books,reload) => drawBuy(view,b,books,reload));
  }
  async function drawBuy(main,b,books,re) {
    const { esc,fmt } = U();
    const [D,S] = await Promise.all([demand(books,true),books.some(x=>x.training||x.development)?{items:[]}:api('/buy/available').catch(e => ({items:[],err:e.message}))]);
    const items = S.items || [];
    const source = o => esc(o.code) + ' / ' + esc(o.p);
    const links = rows => rows.map(o => `<a href="#/n/${o.code}/${o.p}">${source(o)} × ${fmt(o.tq)}</a>`).join(' ');
    function from(x) {
      const counts = new Map();
      for (const o of x.sources) counts.set(o.code,(counts.get(o.code)||0)+o.tq);
      return `<details class="batch-src"><summary>${counts.size} 项目</summary>${links(x.sources)}</details>`;
    }
    const plateRows = [], profRows = [], itemRows = []; let sid = 0;
    const PL = [...D.plates.values()].sort((a, b) => (a.g > b.g ? 1 : a.g < b.g ? -1 : a.t - b.t));
    for (const x of PL) {
      const id = 'pl' + sid++; const stk = items.filter((s) => plateMatch(s, x.g, x.t) && s.qty > 0 && s.L > 0 && s.W > 0).sort((a, b) => b.L * b.W - a.L * a.W);
      const have = stk.reduce((a, s) => a + s.qty, 0);
      if (!x.t) { plateRows.push({ x, r: { sheets: [], over: [] }, useS: 0, buyS: 0, util: 0, sheetKg: 0, have, id, mode: 'not' }); continue; }
      const spool = stk.map((s) => ({ L: Math.max(s.L, s.W), W: Math.min(s.L, s.W), n: Math.floor(s.qty), src: '库存', id: s.id }));
      const cands = st.sheet === 'auto' ? SHEETS : [st.sheet]; let best = null;
      for (const sz of cands) { const r = nest(x.pcs, spool.concat([{ L: sz[0], W: sz[1], n: null, src: '采购' }]), st.gap); const buyS = r.sheets.filter((q) => q.src === '采购').length; const area = buyS * sz[0] * sz[1]; if (!best || r.over.length < best.r.over.length || (r.over.length === best.r.over.length && area < best.area)) best = { r, sz, buyS, area }; }
      const r = best.r, useS = r.sheets.filter((q) => q.src === '库存').length, buyS = best.buyS;
      const net = x.pcs.reduce((a, p) => a + p.area, 0); const buyUtil = best.area ? r.sheets.filter((q) => q.src === '采购').reduce((a, q) => a + q.util * q.L * q.W, 0) / best.area : 1;
      const util = r.sheets.length ? r.sheets.reduce((a, q) => a + q.util, 0) / r.sheets.length : 0; const sheetKg = best.sz[0] * best.sz[1] * x.t * DEN(x.g) / 1e6;
      let mode = 'sheet', blocks = null;
      if (buyS && (x.t >= 50 || buyUtil < 0.3)) { mode = 'block'; const left = r.sheets.filter((q) => q.src === '采购').flatMap((q) => q.placed.map((pp) => pp.p)).concat(r.over); blocks = { n: left.length, kg: left.reduce((a, p) => a + (p.w + st.gap) * (p.h + st.gap) * x.t * DEN(x.g) / 1e6, 0) * 1.05, list: left }; }
      plateRows.push({ x, r, useS, buyS, util, sheetKg, have, id, mode, blocks, sz: best.sz, net });
    }
    for (const x of [...D.profs.values()].sort((a, b) => (a.s > b.s ? 1 : -1))) {
      const k = profileKey(x.g, x.s); const stk = items.filter((s) => (s.type === 'profile' || s.type === 'bar') && profileKey(RKBatch.grade(s.grade),s.spec) === k && s.qty > 0 && s.L > 0).sort((a, b) => b.L - a.L);
      const pool = stk.map((s) => ({ L: s.L, n: Math.floor(s.qty), src: '库存', id: s.id })).concat([{ L: st.bar, n: null, src: '采购' }]);
      const r = ffd(x.pcs, pool, 3); const useB = r.bars.filter((q) => q.src === '库存').length, buyB = r.bars.filter((q) => q.src === '采购').length; const tot = x.pcs.reduce((a, p) => a + p.L, 0);
      profRows.push({ x, r, useB, buyB, tot, kgm: D.kgm[k], have: stk.reduce((a, s) => a + s.qty, 0), id: 'pf' + sid++ });
    }
    for (const x of [...D.items.values()].sort((a, b) => (a.std - b.std) || (a.n > b.n ? 1 : -1))) {
      const k = normSpec(x.n + '|' + x.sp); const have = items.filter((s) => s.type === 'item' && normSpec(s.grade + '|' + s.spec) === k).reduce((a, s) => a + s.qty, 0);
      itemRows.push({ x, have, buy: Math.max(0, Math.ceil(x.q - have)) });
    }
    const sheetSel = `<option value="auto" ${st.sheet === 'auto' ? 'selected' : ''}>自动选最省</option>` + SHEETS.map((s) => `<option value="${s[0]}x${s[1]}" ${st.sheet !== 'auto' && s[0] === st.sheet[0] && s[1] === st.sheet[1] ? 'selected' : ''}>${s[0]}×${s[1]}</option>`).join('');
    const buyCell = (q) => !q.buyS && (q.x.nod.length || q.r.over.length) ? '<span class="warn">需核对</span>' : q.mode === 'not' ? '<span class="warn">缺板厚，先补 BOM</span>' : q.mode === 'block' ? `<b class="red">按块订料 ${q.blocks.n} 块</b><br><small>${x_(q)}</small>` : q.buyS ? `<b class="red">${q.buyS} 张</b> <small>${q.sz[0]}×${q.sz[1]}</small>` : '<b class="green">不用买</b>';
    const x_ = (q) => q.x.t >= 50 ? '厚板，按件火焰/锯切下料' : '用量少，整张浪费，按块买或用余料';
    const bkg = (q) => q.mode === 'block' ? q.blocks.kg : q.mode === 'sheet' ? q.buyS * q.sheetKg : 0;
    const ptab = plateRows.map((q) => `<tr class="${q.mode === 'not' ? '' : (q.buyS ? 'short' : 'ok')}"><td><b>${esc(q.x.g)}</b></td><td>${q.x.t ? 't' + fmt(q.x.t) : '<span class="warn">板厚未注</span>'}</td><td>${q.x.kinds} 种 / ${fmt(q.x.n, 0)} 件${q.x.pcs.some(p=>p.label) ? `<br>拆分后参与排版 ${q.x.pcs.length} 块` : ''}${from(q.x)}</td><td>${fmt(q.x.kg, 1)}</td><td>${q.mode === 'not' ? '—' : `${q.r.sheets.length} 张<small>（平均利用率 ${fmt(q.util * 100, 0)}%）</small>`}${q.r.over.length ? `<br><span class="warn">${q.r.over.length} 件超出板幅</span>` : ''}${q.x.nod.length ? `<br><span class="warn">${q.x.nod.length} 种尺寸待核</span>` : ''}</td><td>${fmt(q.have, 0)} 张</td><td>${q.useS} 张</td><td>${buyCell(q)}</td><td>${bkg(q) ? fmt(bkg(q), 0) : ''}</td><td>${q.r.sheets.length ? `<button class="btn sm ghost" data-nest="${q.id}">看排版</button>` : ''}</td></tr><tr class="nestrow" id="${q.id}" style="display:none"><td colspan="10"></td></tr>`).join('');
    const ftab = profRows.map((q) => `<tr class="${q.buyB ? 'short' : 'ok'}"><td><b>${esc(q.x.s)}</b></td><td>${esc(q.x.g)}</td><td>${q.x.kinds} 种 / ${fmt(q.x.n, 0)} 件${from(q.x)}</td><td>${fmt(q.tot / 1000, 2)} m</td><td>${q.r.bars.length} 根${q.r.over.length ? `<br><span class="warn">${q.r.over.length} 件超长</span>` : ''}${q.x.nod.length ? '<br><span class="warn">缺长度</span>' : ''}</td><td>${fmt(q.have, 0)} 根</td><td>${q.useB} 根</td><td><b class="${q.buyB ? 'red' : 'green'}">${q.buyB ? q.buyB + ' 根 × ' + st.bar : q.r.over.length || q.x.nod.length ? '需核对' : '不用买'}</b></td><td>${q.buyB && q.kgm ? fmt(q.buyB * st.bar / 1000 * q.kgm, 0) : ''}</td><td><button class="btn sm ghost" data-cut="${q.id}">下料方案</button></td></tr><tr class="nestrow" id="${q.id}" style="display:none"><td colspan="10">${q.r.bars.map((bb, i) => `<div class="cutbar"><span>${bb.src} ${fmt(bb.L, 0)}</span><div class="cb">${bb.cuts.map((c) => `<i style="width:${c.L / bb.L * 100}%" title="${source(c.o)} ${esc(c.o.n)} L=${c.L}">${c.L >= bb.L * 0.08 ? source(c.o) : ''}</i>`).join('')}</div><small>余 ${fmt(bb.left, 0)}</small></div>`).join('')}</td></tr>`).join('');
    const itab = itemRows.map((q) => `<tr class="${q.buy ? 'short' : 'ok'}"><td>${q.x.std ? '标准件' : '外购件'}</td><td><b>${esc(q.x.n)}</b></td><td class="sm">${esc(q.x.sp)}</td><td>${fmt(q.x.q)}</td><td>${fmt(q.have)}</td><td><b class="${q.buy ? 'red' : 'green'}">${q.buy || '不用买'}</b></td><td class="mono sm">${links(q.x.list.map(([,o]) => o))}</td></tr>`).join('');
    const nBuy = plateRows.filter((q) => q.buyS && q.mode !== 'not').length + profRows.filter((q) => q.buyB).length + itemRows.filter((q) => q.buy).length;
    const warnings = [...plateRows,...profRows].filter(q => q.mode==='not' || q.x.nod.length || (q.mode!=='block' && q.r.over.length));
    const incomplete = warnings.map(q => {
      const affected = q.mode === 'not' ? q.x.sources : q.x.nod.concat(q.mode === 'block' ? [] : q.r.over.map(p => p.o));
      const refs = [...new Set(affected.map(o => o.code + ' / ' + o.p + (o.splitError ? '（拆分图待核）' : '')))];
      return [q.x.g,q.x.s || ('t' + q.x.t),refs.join('、')].join(' ');
    });
    if (S.err) incomplete.push('库存读取失败，按零库存估算');
    main.innerHTML = `<div class="page"><h2>材料请购<small>${books.some(x=>x.development)?'工装开发估算 · 不抵扣库存 · 不作请购':books.some(x=>x.training)?'历史训练模拟，仅复核用料，不抵扣当前库存':'按所选 '+books.length+' 个项目统一排版，先用库存，再请购缺口'}</small></h2>
      <div class="mopts"><label>采购板幅 <select id="shs">${sheetSel}</select></label><label>型材定尺 <select id="bar">${[6000, 9000, 12000].map((v) => `<option ${v === st.bar ? 'selected' : ''}>${v}</option>`).join('')}</select> mm</label><label>零件间距 <input id="gap" type="number" value="${st.gap}" style="width:52px"> mm</label><span class="grow"></span>${window.RK.memberTools ? `<a class="btn sm ghost" href="#/stock/${b.code}/">库存管理</a>` : ''}<button class="btn sm" id="prq">${books.some(x=>x.development)?'打印备料估算':'打印请购单'}（${nBuy} 项）</button></div>
      ${D.notes.map(t => `<div class="warn">${esc(t)}</div>`).join('')}
      ${warnings.length ? `<details class="warn"><summary>有 ${warnings.length} 组尺寸待核或超出定尺，展开核对未计入的用量</summary>${incomplete.map(t => esc(t)).join("<br>")}</details>` : ''}
      ${S.err ? `<div class="warn" style="margin:6px 0">库存读不到（${esc(S.err)}），按零库存计算</div>` : ''}
      <section class="grp"><div class="gh"><h3>${books.some(x=>x.development)?'板料（锯切后机加工）':'钢板（激光、火焰、等离子、冲孔）'}</h3><span>按毛坯外接矩形估算，拆分件按各块下料图排版</span></div><div class="sc"><table class="grid mat"><thead><tr><th>材质</th><th>板厚</th><th>零件</th><th>净重 kg</th><th>需要板材</th><th>库存</th><th>用库存</th><th>需请购</th><th>请购重量 kg</th><th></th></tr></thead><tbody>${ptab}</tbody></table></div></section>
      <section class="grp"><div class="gh"><h3>型材与管材（锯切、切管）</h3><span>一维下料优化，锯口 3 mm</span></div><div class="sc"><table class="grid mat"><thead><tr><th>规格</th><th>材质</th><th>零件</th><th>总长</th><th>需要根数</th><th>库存</th><th>用库存</th><th>需请购</th><th>请购重量 kg</th><th></th></tr></thead><tbody>${ftab}</tbody></table></div></section>
      <section class="grp"><div class="gh"><h3>外购件 / 标准件</h3></div><div class="sc"><table class="grid mat"><thead><tr><th>类别</th><th>名称</th><th>规格</th><th>需要</th><th>库存</th><th>需请购</th><th>项目 / BOM序号 × 数量</th></tr></thead><tbody>${itab}</tbody></table></div></section></div>`;
    main.querySelector('#shs').onchange = (e) => { st.sheet = e.target.value === 'auto' ? 'auto' : e.target.value.split('x').map(Number); re(); };
    main.querySelector('#bar').onchange = (e) => { st.bar = +e.target.value; re(); };
    main.querySelector('#gap').onchange = (e) => { st.gap = Math.max(0, +e.target.value || 0); re(); };
    main.querySelector('.page').onclick = (e) => {
      const t = e.target; const id = t.dataset.nest || t.dataset.cut; if (!id) return; const tr = main.querySelector('#' + id); const show = tr.style.display === 'none'; tr.style.display = show ? '' : 'none';
      if (show && t.dataset.nest && !tr.dataset.done) { const q = plateRows.find((z) => z.id === id); tr.firstElementChild.innerHTML = q.r.sheets.map((s, i) => sheetSvg(s, i, q.x)).join('') + (q.r.over.length ? `<div class="warn">超出板幅（需特殊板或拼接）：${q.r.over.map((p) => source(p.o) + ' ' + esc(p.o.n) + ' ' + fmt(p.w, 0) + '×' + fmt(p.h, 0)).join('；')}</div>` : ''); tr.dataset.done = 1; }
    };
    main.querySelector('#prq').onclick = () => printReq(books, plateRows, profRows, itemRows, incomplete, D.notes);
  }
  function sheetSvg(s, i, x) {
    const { esc, fmt } = U(); const k = 560 / s.L; const H = s.W * k;
    const parts = s.placed.map((q) => { const p = q.p; let shape = '';
      if (p.prof) { const xs = p.prof.profile.map((a) => a[0]), ys = p.prof.profile.map((a) => a[1]); const x0 = Math.min(...xs), y0 = Math.min(...ys); const pw = Math.max(...xs) - x0, ph = Math.max(...ys) - y0; const tr = (a) => { let u = a[0] - x0, v = a[1] - y0; if (p.sw) [u, v] = [v, pw - u]; if (q.rot) [u, v] = [v, p.w - u]; return [(q.x + u) * k, (q.y + v) * k]; };
        shape = `<polygon points="${p.prof.profile.map((a) => tr(a).map((z) => z.toFixed(1)).join(',')).join(' ')}" class="pp"/>`; }
      else shape = `<rect x="${(q.x * k).toFixed(1)}" y="${(q.y * k).toFixed(1)}" width="${(q.w * k).toFixed(1)}" height="${(q.h * k).toFixed(1)}" class="pp"/>`;
      return `<g><title>${esc(p.code)} / ${esc(p.o.p)} ${esc(p.o.n)} ${esc(p.label)} ${fmt(p.w, 0)}×${fmt(p.h, 0)}</title><rect x="${(q.x * k).toFixed(1)}" y="${(q.y * k).toFixed(1)}" width="${(q.w * k).toFixed(1)}" height="${(q.h * k).toFixed(1)}" class="pb2"/>${shape}${q.w * k > 26 && q.h * k > 9 ? `<text x="${((q.x + q.w / 2) * k).toFixed(1)}" y="${((q.y + q.h / 2) * k + 3).toFixed(1)}">${esc(p.o.p)}</text>` : ''}</g>`; }).join('');
    return `<figure class="sheetfig"><figcaption>第 ${i + 1} 张 · ${s.src} ${fmt(s.L, 0)}×${fmt(s.W, 0)} t${fmt(x.t)} · ${s.placed.length} 件 · 利用率 ${fmt(s.util * 100, 0)}% · ${[...new Set(s.placed.map(r=>esc(r.p.code)))].join('、')}</figcaption><svg viewBox="-2 -2 ${564} ${H + 4}" width="564"><rect x="0" y="0" width="560" height="${H}" class="sh"/>${parts}</svg></figure>`;
  }
  function printReq(books, P, F, I, incomplete, notes) {
    const { esc, fmt } = U(); let n = 0; const rows = [];
    P.filter((q) => q.buyS && q.mode === 'sheet').forEach((q) => rows.push(`<tr><td>${++n}</td><td>钢板</td><td>${esc(q.x.g)}</td><td>t${fmt(q.x.t)} × ${q.sz[0]} × ${q.sz[1]}</td><td>张</td><td>${q.buyS}</td><td>${fmt(q.buyS * q.sheetKg, 0)}</td><td>切割下料 ${q.x.kinds} 种零件</td></tr>`));
    P.filter((q) => q.mode === 'block').forEach((q) => { const m = new Map(); q.blocks.list.forEach((p) => { const k = Math.ceil(p.w + st.gap) + '×' + Math.ceil(p.h + st.gap); m.set(k, (m.get(k) || 0) + 1); }); rows.push(`<tr><td>${++n}</td><td>钢板(按块)</td><td>${esc(q.x.g)}</td><td>t${fmt(q.x.t)}：${[...m.entries()].map(([k, c]) => k + '×' + c + '块').join('，')}</td><td>块</td><td>${q.blocks.n}</td><td>${fmt(q.blocks.kg, 1)}</td><td>${q.x.t >= 50 ? '厚板下料' : '用量少按块订'}</td></tr>`); });
    F.filter((q) => q.buyB).forEach((q) => rows.push(`<tr><td>${++n}</td><td>型材</td><td>${esc(q.x.g)}</td><td>${esc(q.x.s)} L=${st.bar}</td><td>根</td><td>${q.buyB}</td><td>${q.kgm ? fmt(q.buyB * st.bar / 1000 * q.kgm, 0) : ''}</td><td>型材下料 ${q.x.kinds} 种零件</td></tr>`));
    I.filter((q) => q.buy).forEach((q) => rows.push(`<tr><td>${++n}</td><td>${q.x.std ? '标准件' : '外购件'}</td><td></td><td>${esc(q.x.n)} ${esc(q.x.sp).slice(0, 60)}</td><td>件</td><td>${q.buy}</td><td></td><td></td></tr>`));
    const warning = incomplete.length ? `<p>请购待核　尺寸待核、超定尺或库存异常　${esc(incomplete.join('、'))}</p>` : '';
    RKDOC.printHtml(`<div class="reqform">${warning}${notes.map(t=>'<p>'+esc(t)+'</p>').join('')}<h2 style="text-align:center">${books.some(x=>x.development)?'工装开发估算 · 不抵扣库存 · 不作请购':books.some(x=>x.training)?'历史用料模拟 · 不抵扣库存 · 不作请购':'AI生产系统 · 材料请购单'}</h2><div style="overflow-wrap:anywhere;margin-bottom:8px">请购项目　${esc(RKBatch.label(books))}</div><div class="rqh"><span>日期：${new Date().toLocaleDateString('zh-CN')}</span><span>编号：QG-${new Date().toISOString().slice(0, 10).replace(/-/g, '')}</span></div><table class="grid"><thead><tr><th>序号</th><th>类别</th><th>材质</th><th>规格</th><th>单位</th><th>请购数量</th><th>估重 kg</th><th>用途</th></tr></thead><tbody>${rows.join('') || `<tr><td colspan="8">${incomplete.length ? '还有待核项目，暂不能判断库存是否足够' : '库存够用，不需要请购'}</td></tr>`}</tbody></table><table class="sg2"><tr><td>申请人：</td><td>审核：</td><td>批准：</td><td>采购：</td></tr></table><p class="sm">按本次套数合并估算，钢板按零件外接矩形排版。</p></div>`, 'portrait');
  }
  // ---------- 库存管理 ----------
  const TYPES = { plate: ['钢板', '张'], profile: ['型材', '根'], bar: ['圆钢/棒料', '根'], item: ['外购/标准件', '件'] };
  let stTab = 'plate', checkMode = false;
  async function stockPage(main, b) {
    const route=location.hash;
    main.innerHTML='<div class="page"><h2>库存管理</h2><p>正在核对库存记录和材料规格…</p></div>';
    const { esc, fmt } = U(); const S = await stock(true); const D = await demand(await Promise.all(window.RK.projects.filter(p=>!p.training&&!p.development).map((p) => U().book(p.code))));
    if (route!==location.hash) return;
    const kg = (s) => s.type === 'plate' ? s.L * s.W * (parseFloat(s.spec) || 0) * DEN(U().matN(s.grade)) / 1e6 * s.qty : (s.type === 'profile' || s.type === 'bar') && D.kgm[profileKey(RKBatch.grade(s.grade),s.spec)] ? s.L / 1000 * D.kgm[profileKey(RKBatch.grade(s.grade),s.spec)] * s.qty : null;
    const list = S.items.filter((s) => s.type === stTab); const low = S.items.filter((s) => s.safety && s.qty < s.safety).length;
    const spec = (s) => s.type === 'plate' ? 't' + s.spec : s.spec; const size = (s) => s.type === 'plate' ? `${fmt(s.L, 0)}×${fmt(s.W, 0)}` : s.L ? `L=${fmt(s.L, 0)}` : '';
    const rows = list.map((s) => `<tr data-id="${s.id}" class="${s.safety && s.qty < s.safety ? 'low' : ''}"><td><b>${esc(s.type === 'item' ? s.grade : U().matN(s.grade) || s.grade)}</b></td><td>${esc(spec(s))}</td><td>${size(s)}</td><td>${checkMode ? `<input class="cq" type="number" step="any" value="${s.qty}" data-id="${s.id}">` : `<b>${fmt(s.qty)}</b>`} ${esc(s.unit || TYPES[s.type][1])}</td><td>${kg(s) != null ? fmt(kg(s), 0) : ''}</td><td>${esc(s.loc)}</td><td>${s.safety ? fmt(s.safety) : ''}</td><td class="sm">${esc(s.note)}</td><td class="sm">${esc(s.by || '')} ${s.updated ? new Date(s.updated * 1000).toLocaleDateString('zh-CN') : ''}</td><td class="nowrap">${S.can ? `<button class="btn sm" data-mv="in">入库</button> <button class="btn sm ghost" data-mv="out">出库</button> <button class="btn sm ghost" data-ed="1">改</button>` : ''}</td></tr>`).join('');
    const logs = S.logs.slice(0, 120).map((l) => `<tr><td class="sm">${new Date(l.ts * 1000).toLocaleString('zh-CN', { hour12: false })}</td><td>${{ in: '入库', out: '出库', check: '盘点' }[l.kind] || l.kind}</td><td>${esc(TYPES[l.type] ? TYPES[l.type][0] : '')} ${esc(l.type === 'plate' ? (l.grade + ' t' + l.spec + ' ' + l.L + '×' + l.W) : (l.grade + ' ' + l.spec))}</td><td class="${l.delta < 0 ? 'red' : 'green'}">${l.delta > 0 ? '+' : ''}${fmt(l.delta)}</td><td>${fmt(l.qty_after)}</td><td>${esc(l.project || '')}</td><td>${esc(l.note || '')}</td><td>${esc(l.by || '')}</td></tr>`).join('');
    main.innerHTML = `<div class="page"><h2>库存管理<small>原材料和外购件库存；请购单会先扣库存再算缺口</small></h2>
      <div class="kpis"><div><b>${S.items.length}</b><span>物料条目</span></div><div><b>${fmt(S.items.filter((s) => s.type === 'plate').reduce((a, s) => a + (kg(s) || 0), 0) / 1000, 1)} t</b><span>钢板库存</span></div><div><b>${fmt(S.items.filter((s) => s.type !== 'plate' && s.type !== 'item').reduce((a, s) => a + s.L * s.qty, 0) / 1000, 0)} m</b><span>型材/棒料</span></div><div class="${low ? 'lowk' : ''}"><b>${low}</b><span>低于安全库存</span></div></div>
      <div class="tabs2">${Object.entries(TYPES).map(([k, v]) => `<a data-t="${k}" class="${k === stTab ? 'on' : ''}">${v[0]}（${S.items.filter((s) => s.type === k).length}）</a>`).join('')}<a data-t="log" class="${stTab === 'log' ? 'on' : ''}">出入库记录</a><span class="grow"></span>
      ${S.can && stTab !== 'log' ? `<button class="btn sm" id="ocrin">📷 拍照导入</button><button class="btn sm" id="add">＋ 新增${TYPES[stTab][0]}</button><button class="btn sm ghost" id="seed">按项目需求建档</button><button class="btn sm ${checkMode ? '' : 'ghost'}" id="chk">${checkMode ? '保存盘点' : '盘点录入'}</button>${checkMode ? '<button class="btn sm ghost" id="chkx">取消</button>' : ''}` : ''}</div>
      ${S.err ? `<div class="warn">库存服务读不到：${esc(S.err)}</div>` : ''}
      ${stTab === 'log' ? `<table class="grid"><thead><tr><th>时间</th><th>类型</th><th>物料</th><th>变动</th><th>结存</th><th>项目</th><th>备注</th><th>操作人</th></tr></thead><tbody>${logs || '<tr><td colspan="8" class="em">还没有记录</td></tr>'}</tbody></table>`
      : `<table class="grid stk"><thead><tr><th>${stTab === 'item' ? '名称' : '材质'}</th><th>${stTab === 'plate' ? '板厚' : '规格'}</th><th>${stTab === 'plate' ? '板幅' : stTab === 'item' ? '' : '长度'}</th><th>数量</th><th>理论重量 kg</th><th>库位</th><th>安全库存</th><th>备注</th><th>更新</th><th></th></tr></thead><tbody>${rows || `<tr><td colspan="10" class="em">还没有${TYPES[stTab][0]}库存。点「按项目需求建档」可一键把两个项目要用的${TYPES[stTab][0]}规格都列出来，仓管只要填数量。</td></tr>`}</tbody></table>`}
      <div id="dlg"></div></div>`;
    const re = () => stockPage(main, b); const pg = main.querySelector('.page');
    pg.querySelector('.tabs2').onclick = (e) => { const t = e.target.dataset.t; if (t) { stTab = t; checkMode = false; re(); } };
    const q = (s) => pg.querySelector(s);
    if (q('#add')) q('#add').onclick = () => form({ type: stTab });
    if (q('#ocrin')) q('#ocrin').onclick = () => window.RKAUX && RKAUX.stockPhoto(main, re, S);
    if (q('#chk')) q('#chk').onclick = async () => { if (!checkMode) { checkMode = true; return re(); } const its = [...pg.querySelectorAll('.cq')].map((i) => { const s = S.items.find((z) => z.id === +i.dataset.id); return +i.value !== s.qty ? { ...s, qty: +i.value, log_note: '盘点' } : null; }).filter(Boolean); if (its.length) await api('/stock/batch', { items: its }); checkMode = false; re(); };
    if (q('#chkx')) q('#chkx').onclick = () => { checkMode = false; re(); };
    if (q('#seed')) q('#seed').onclick = async () => {
      const ex = S.items; const add = [];
      if (stTab === 'plate') for (const x of D.plates.values()) { if (x.t && !ex.some((s) => plateMatch(s, x.g, x.t))) add.push({ type: 'plate', grade: x.g, spec: String(x.t), L: 6000, W: 1500, qty: 0, unit: '张' }); }
      if (stTab === 'profile') for (const x of D.profs.values()) { if (!ex.some((s) => s.type === 'profile' && profileKey(RKBatch.grade(s.grade),s.spec) === profileKey(x.g,x.s))) add.push({ type: 'profile', grade: x.g, spec: x.s, L: st.bar, qty: 0, unit: '根' }); }
      if (stTab === 'item') for (const x of D.items.values()) { if (!ex.some((s) => s.type === 'item' && normSpec(s.grade + '|' + s.spec) === normSpec(x.n + '|' + x.sp))) add.push({ type: 'item', grade: x.n, spec: x.sp, qty: 0, unit: '件' }); }
      if (!add.length) return alert('需要的规格都已经建档了'); if (!confirm(`将新建 ${add.length} 条${TYPES[stTab][0]}档案（数量为 0，之后点「盘点录入」填数量），继续？`)) return;
      await api('/stock/batch', { items: add }); checkMode = true; re();
    };
    pg.querySelector('.grid').onclick = (e) => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; const s = S.items.find((z) => z.id === +tr.dataset.id); if (e.target.dataset.mv) move(s, e.target.dataset.mv); else if (e.target.dataset.ed) form(s); };
    function dlg(html, onok) { const d = q('#dlg'); d.innerHTML = `<div class="mask"><div class="box">${html}<div class="row"><span class="grow"></span><button class="btn sm ghost" id="dx">取消</button><button class="btn sm" id="dok">确定</button></div></div></div>`; d.querySelector('#dx').onclick = () => (d.innerHTML = ''); d.querySelector('#dok').onclick = async () => { try { await onok(d); d.innerHTML = ''; re(); } catch (e) { alert(e.message); } }; }
    function form(s) {
      const t = s.type; const grades = [...new Set([...D.plates.values()].map((x) => x.g).concat([...D.profs.values()].map((x) => x.g)).filter(Boolean))];
      const specs = t === 'plate' ? [...new Set([...D.plates.values()].map((x) => String(x.t)))] : t === 'item' ? [...new Set([...D.items.values()].map((x) => x.sp))] : [...new Set([...D.profs.values()].map((x) => x.s))];
      const names = [...new Set([...D.items.values()].map((x) => x.n))];
      dlg(`<h3>${s.id ? '修改' : '新增'}${TYPES[t][0]}</h3><datalist id="dg">${(t === 'item' ? names : grades).map((g) => `<option value="${esc(g)}">`).join('')}</datalist><datalist id="ds">${specs.map((g) => `<option value="${esc(g)}">`).join('')}</datalist>
        <label>${t === 'item' ? '名称' : '材质'}<input name="grade" list="dg" value="${esc(s.grade || '')}" placeholder="${t === 'item' ? '如 六角头螺栓' : '如 Q235B / 304'}"></label>
        <label>${t === 'plate' ? '板厚 t (mm)' : t === 'bar' ? '直径/规格' : '规格'}<input name="spec" list="ds" value="${esc(s.spec || '')}" placeholder="${t === 'plate' ? '如 10' : t === 'profile' ? '如 方矩管 80X4' : ''}"></label>
        ${t === 'plate' ? `<label>板长 L<input name="L" type="number" value="${s.L || 6000}"></label><label>板宽 W<input name="W" type="number" value="${s.W || 1500}"></label>` : t !== 'item' ? `<label>长度 L (mm)<input name="L" type="number" value="${s.L || st.bar}"></label>` : ''}
        <label>数量（${TYPES[t][1]}）<input name="qty" type="number" step="any" value="${s.qty || 0}"></label><label>库位<input name="loc" value="${esc(s.loc || '')}" placeholder="如 A区-3排"></label><label>安全库存<input name="safety" type="number" step="any" value="${s.safety || ''}"></label><label>备注<input name="note" value="${esc(s.note || '')}" placeholder="如 余料 / 供应商 / 炉批号"></label>
        ${s.id ? `<a class="red" id="del" style="cursor:pointer">删除这条库存</a>` : ''}`, async (d) => {
        const v = Object.fromEntries([...d.querySelectorAll('input[name]')].map((i) => [i.name, i.value])); await api('/stock', { ...s, ...v, type: t, unit: TYPES[t][1] });
      });
      const del = q('#del'); if (del) del.onclick = async () => { if (confirm('确定删除这条库存？')) { await api('/stock?id=' + s.id, null, 'DELETE'); q('#dlg').innerHTML = ''; re(); } };
    }
    function move(s, kind) {
      dlg(`<h3>${kind === 'in' ? '入库' : '出库'}：${esc(s.type === 'plate' ? `${s.grade} t${s.spec} ${s.L}×${s.W}` : s.grade + ' ' + s.spec)}</h3><p class="sm">当前库存 ${fmt(s.qty)} ${esc(s.unit || '')}</p><label>数量<input name="qty" type="number" step="any" value="1"></label><label>项目<select name="project"><option value="">—</option>${window.RK.projects.map((p) => `<option>${p.code}</option>`).join('')}</select></label><label>备注<input name="note" placeholder="${kind === 'in' ? '如 采购到货 / 供应商' : '如 领料下料 / 领料人'}"></label>`,
        async (d) => { const v = Object.fromEntries([...d.querySelectorAll('[name]')].map((i) => [i.name, i.value])); await api('/stock/move', { id: s.id, kind, qty: +v.qty, project: v.project, note: v.note }); });
    }
  }
  window.RKMAT = { buy, stockPage, nest, ffd };
})();
