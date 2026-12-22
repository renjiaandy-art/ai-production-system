/* 加工分类（激光/折弯/锯切/车削/钻孔/焊接/喷漆/外购/标准件）、生产进度 —— 全部按 BOM 序号排序、可点回零件详情 */
(function () {
  const site = (code) => (window.RKSITE || {})[code] || {};
  const U = () => window.RKU;
  const isPart = (o) => o.pn && o.k !== 'assembly';
  const has = (o, t) => (o.rt || []).includes(t);
  const lvl1 = (o) => { let a = o; while (a.par && a.par.par) a = a.par; return a; };
  const num = (s) => parseFloat(String(s || '').replace(/[^\d.]/g, '')) || 0;
  const secKey = (o) => (o.sp2 && !/^\d-\d+$/.test(o.sp2) ? o.sp2 : (o.sz ? (o.n.split('·').pop().replace(/\s*\d.*$/, '') + ' ' + o.sz) : o.n.split('·').pop())).replace(/\s+/g, ' ').trim();
  const CATS = [
    { k: 'dwg', n: '图纸目录', d: '客户全部原图，按 BOM 顺序排列，点项目号打开该图和三维', f: (o) => !!o.dw, g: (o) => o.dep <= 1 ? '总装 / 大部件' : (() => { let a = o; while (a.par && a.par.par) a = a.par; return (a.no ? a.no + ' ' : '') + a.n; })(), keep: 1 },
    { k: 'laser', n: '激光切割', d: '板材激光下料（碳钢 ≤35mm、不锈钢 ≤12mm），按材质 + 板厚分组，可预览 DXF（红色位置线单独图层，激光轻划）', f: (o) => isPart(o) && has(o, 'LASER'), g: (o) => `${RKBatch.grade(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => (a.split(' · ')[0] > b.split(' · ')[0] ? 1 : a.split(' · ')[0] < b.split(' · ')[0] ? -1 : num(a.split(' · t')[1]) - num(b.split(' · t')[1])), dxf: 1, thumb: 1 },
    { k: 'flame', n: '火焰切割', d: '厚碳钢板（激光切不了的）火焰/数控切割下料，按材质 + 板厚分组，可预览 DXF', f: (o) => isPart(o) && has(o, 'FLAME'), g: (o) => `${RKBatch.grade(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => num(a.split(' · t')[1]) - num(b.split(' · t')[1]), dxf: 1, thumb: 1 },
    { k: 'plasma', n: '等离子切割', d: '厚不锈钢板等离子切割下料', f: (o) => isPart(o) && has(o, 'PLASMA'), g: (o) => `${RKBatch.grade(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => num(a.split(' · t')[1]) - num(b.split(' · t')[1]), dxf: 1, thumb: 1 },
    { k: 'punch', n: '冲孔', d: '按材质和板厚汇总冲孔件', f: (o) => isPart(o) && has(o, 'PUNCH'), g: (o) => `${RKBatch.grade(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, thumb: 1 },
    { k: 'bend', n: '折弯', d: '需要折弯的板件，按材质 + 板厚分组', f: (o) => isPart(o) && has(o, 'BEND'), g: (o) => `${RKBatch.grade(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => num(a.split(' · t')[1]) - num(b.split(' · t')[1]), thumb: 1 },
    { k: 'tube', n: '切管机', d: '方矩管/角钢/槽钢/圆管：按生产图纸由切管机直接切出长度、孔和端口异形，按截面规格分组，附 6 米定尺下料优化', f: (o) => isPart(o) && has(o, 'TUBE'), g: o => (RKBatch.grade(o.material) || '未注材料') + ' · ' + secKey(o), cut: 1 },
    { k: 'saw', n: '锯床下料', d: '圆钢/方钢等实心棒料锯床下料（多为车削件毛坯），按规格分组，附定尺下料优化', f: (o) => isPart(o) && has(o, 'SAW'), g: o => (RKBatch.grade(o.material) || '未注材料') + ' · ' + secKey(o), cut: 1 },
    { k: 'turn', n: '车削', d: '轴、辊、轮类车削件，按材质分组', f: (o) => isPart(o) && has(o, 'TURN'), g: (o) => RKBatch.grade(o.material) || (o.cat === '机加工件' ? '专用图机加工件' : '未注材料'), thumb: 1 },
    { k: 'drill', n: '钻孔/攻丝', d: '需要钻孔、镗孔、锪孔、攻丝的零件，底孔加工时点以工艺卡为准', f: (o) => (isPart(o) || o.pairDrill) && (has(o, 'DRILL') || has(o, 'TAP') || has(o, 'BORE')), g: (o) => o.pairDrill ? '总成对接配钻 · 两框夹紧后一次钻穿两层' : has(o, 'BORE') ? '焊后镗孔' : has(o, 'TAP') ? '攻丝' : '钻孔/锪孔' },
    { k: 'mill', n: '铣削', d: '键槽、平面、方头等铣削', f: (o) => isPart(o) && has(o, 'MILL'), g: (o) => RKBatch.grade(o.material) || '未注材料', thumb: 1 },
    { k: 'heat', n: '热处理', d: '调质 / 淬火（按原图技术要求，可外协）', f: (o) => o.pn && (has(o, 'QT') || has(o, 'HARD')), g: (o) => has(o, 'HARD') ? '淬火' : '调质' },
    { k: 'surf', n: '表面处理', d: '喷砂、镀锌、发黑/氧化（按原图技术要求，可外协）', f: (o) => o.pn && (has(o, 'GALV') || has(o, 'OXID') || has(o, 'PLATE') || has(o, 'BLAST')), g: (o) => has(o, 'PLATE') ? '镀层' : has(o, 'GALV') ? '镀锌' : has(o, 'OXID') ? '发黑/氧化' : '喷砂' },
    { k: 'outs', n: '外协/外购(按图)', d: '辊子、链轮等可按客户原图整件外协或外购的部件（子零件不再单独排产）', f: (o) => o.pn && has(o, 'OUTS'), g: () => '按图外协/外购' },
    { k: 'weld', n: '焊接组件', d: '焊接件（组对→焊接→打磨→喷漆），按所属大部件分组', f: (o) => o.k === 'assembly' && has(o, 'WELD'), g: (o) => { const own=site(o.code);if(own.groups)return own.groups[o.p.split('.').slice(0,2).join('.')]||own.groupElse; const a = lvl1(o); return (a.no ? a.no + ' ' : '') + a.n; } },
    { k: 'paint', n: '喷漆', d: '需要喷漆的零部件，按所属大部件分组', f: (o) => o.pn && has(o, 'PAINT'), g: (o) => { const a = lvl1(o); return (a.no ? a.no + ' ' : '') + a.n; } },
    { k: 'buy', n: '外购件', d: '按规格采购，同名同规格合并数量', f: (o) => o.k === 'purchased' || (!o.pn && o.c === 'buy'), g: () => '外购件', merge: 1 },
    { k: 'std', n: '标准件', d: '螺栓/螺母/垫圈等，按品种分组、同规格合并', f: (o) => o.k === 'standard' || (!o.pn && o.c === 'std'), g: (o) => o.n.replace(/\s*M?\d.*$/, '').replace(/\s.*$/, '') || o.n, merge: 1 },
  ];
  const listOf = (b, c) => b.order.filter(o => c.f(o) && !((c.dxf || c.k === "punch") && o.releaseExcluded)).flatMap(o=>c.k==='saw' ? RKBatch.sawRows(o) : [o]).map(o=>{
    const v=o.processQty?.[c.k];
    return v ? {...o, q:v.qty, tq:v.qty*o.batchSets, uw:v.kg, n:v.title} : o;
  });
  function groups(b, c) { const m = new Map(); for (const o of listOf(b, c)) { const k = c.g(o); if (!m.has(k)) m.set(k, []); m.get(k).push(o); } const ks = [...m.keys()]; if (c.gs) ks.sort(c.gs); return ks.map((k) => [k, m.get(k)]); }
  function merged(rows) { const m = new Map(); for (const o of rows) { const k = JSON.stringify([o.n, o.sp || '', o.material || '', o.uom || '']); const x = m.get(k) || { n: o.n, sp: o.sp || '', tq: 0, list: [], o }; x.tq += o.tq; x.list.push(o); m.set(k, x); } return [...m.values()]; }
  // 1D 下料优化(首次适应递减)
  function ffd(pieces, stock, kerf) { const bars = []; pieces.sort((a, b) => b.L - a.L); for (const p of pieces) { if (p.L > stock) { bars.push({ left: 0, cuts: [p], over: 1 }); continue; } let bb = bars.find((x) => !x.over && x.left >= p.L + kerf); if (!bb) { bb = { left: stock, cuts: [] }; bars.push(bb); } bb.cuts.push(p); bb.left -= p.L + kerf; } return bars; }
  function thumb(g) {
    if (!g || !g[0] || !g[0].profile?.length) return ''; const s = g[0]; const xs = s.profile.map((q) => q[0]), ys = s.profile.map((q) => q[1]); const x0 = Math.min(...xs), y0 = Math.min(...ys), w = Math.max(...xs) - x0 || 1, h = Math.max(...ys) - y0 || 1; const k = 46 / Math.max(w, h);
    const P = (q) => `${((q[0] - x0) * k + 2).toFixed(1)},${(48 - (q[1] - y0) * k).toFixed(1)}`;
    return `<svg viewBox="0 0 50 50" class="thm"><polygon points="${s.profile.map(P).join(' ')}"/>${(s.holes || []).map((hh) => hh.r ? `<circle cx="${((hh.c[0] - x0) * k + 2).toFixed(1)}" cy="${(48 - (hh.c[1] - y0) * k).toFixed(1)}" r="${Math.max(0.6, hh.r * k).toFixed(1)}"/>` : hh.pts ? `<polygon class="ho" points="${hh.pts.map(P).join(' ')}"/>` : '').join('')}</svg>`;
  }
  function cls(main, b, key) {
    RKBatch.mount(main, 'cls', b.code, (view,books) => renderClass(view, b.code, books, key));
  }
  async function renderClass(main, current, books, key) {
    const { esc, fmt, chips, dno, sizeTxt } = U();
    const c = CATS.find(x => x.k === key) || CATS[1];
    const multi = books.length > 1;
    const b = {code:current, order:books.flatMap(x => x.order), name:RKBatch.label(books), fabRev:books.some(x => x.fabRev)};
    const drawings = new Map();
    async function read(code, file) {
      const res = await fetch('/d/' + encodeURIComponent(code) + '/' + file + '.json', {cache:'no-cache'});
      if (!res.ok) throw Error(code + ' 图形数据加载失败');
      return res.json();
    }
    if (c.thumb || c.dxf) await Promise.all(books.map(async ({code}) => {
      const [geo,flat] = await Promise.all([
        RK.models[code]?.geo || read(code,'geo').catch(() => ({})),
        read(code,'flat').catch(() => ({}))
      ]);
      drawings.set(code,{geo,flat});
    }));
    const preview = o => {
      const pieces = (o.prod?.files || []).filter(f=>f.cutHash && f.cutSize);
      if (pieces.length && (c.dxf || c.k==='punch')) {
        return pieces.map(f=>'<span style="white-space:nowrap" title="'+esc(f.releaseName)+'">'+
          f.cutSize.slice().sort((a,b)=>b-a).map(v=>fmt(v,3)).join(' × ')+' mm</span>'+(f.marks?.length ? '<br><strong style="color:#c85621" title="'+esc(f.markNote)+'">钻孔面轻划 '+f.marks.length+' 处，勿切穿</strong>' : '')).join('<br>');
      }
      const {geo,flat} = drawings.get(o.code);
      const f = flat[o.pn];
      return thumb(f?.outer ? [{profile:f.outer,holes:f.holes}] : geo[o.pn]);
    };
    const source = o => esc(o.code) + ' / ' + esc(o.p || '总装');
    const docs = books.filter(x => x.cutRelease && ['laser','punch'].includes(c.k)).map(x =>
      `<div class="batch-docs">${esc(x.code)} · 本批 ${x.cutRelease.count} 张
        <a class="btn sm" href="/d/${encodeURIComponent(x.code)}/${encodeURIComponent(x.code)}_下料图DXF.zip?v=${encodeURIComponent(x.cutRelease.revision)}" target="_blank">查看全部下料 DXF ↗</a></div>`).join('') + books.filter(x => x.fabRev).map(x => {
      const dir = '/d/'+encodeURIComponent(x.code)+'/'+encodeURIComponent(x.code);
      return `<div class="batch-docs">${esc(x.code)} 工艺复核版 · 未下发
        <a class="btn sm" href="${dir}_生产制图.pdf" target="_blank">生产合订图</a>
        <a class="btn sm" href="${dir}_下料图DXF.zip" target="_blank">下料 DXF ↗</a>
        <a class="btn sm" href="${dir}_制图CAD.zip" target="_blank">制图 CAD ↗</a></div>`;
    }).join('');
    const side = CATS.map((x) => { const l = listOf(b, x); return `<a class="${x === c ? 'on' : ''}" href="#/cls/${b.code}/${x.k}"><b>${x.n}</b><span>${x.merge ? merged(l).length : l.length} 种 · ${fmt(l.reduce((s, o) => s + o.tq, 0), 0)} 件</span></a>`; }).join('');
    const G = groups(b, c); let body = '';
    G.forEach(([gk, rows], gi) => {
      const tq = rows.reduce((s, o) => s + o.tq, 0), tw = rows.reduce((s, o) => s + (o.uw || 0) * o.tq, 0);
      let extra = '';
      if (c.cut && !rows.some(o=>site(o.code).noStockPlan && o.thickness)) { const pcs = []; rows.forEach((o) => { const L = o.dim_l || num(o.cut); if (!L) return; RKBatch.checkSize(pcs.length + o.tq); for (let i = 0; i < Math.round(o.tq); i++) if (L) pcs.push({ L, o }); }); if (pcs.length) { const bars = ffd(pcs, 6000, 3); const tot = pcs.reduce((s, p) => s + p.L, 0); extra = `<div class="opt">6 米定尺：需 <b>${bars.length}</b> 根，总长 ${fmt(tot / 1000, 2)} m，利用率 ${fmt(tot / (bars.length * 6000) * 100, 1)}%${bars.some((x) => x.over) ? '　<span class="warn">有超过 6 米的件需要拼接或定尺采购</span>' : ''}<details><summary>下料方案</summary>${bars.map((x, i) => `<div class="bar">第${i + 1}根：${x.cuts.map((p) => `${fmt(p.L, 0)}<sub>${source(p.o)}</sub>`).join(' + ')}${x.over ? '' : ` 　余 ${fmt(x.left, 0)}`}</div>`).join('')}</details></div>`; } }
      const rws = c.merge ? merged(rows).map((x) => `<tr><td class="mono">${x.list.map((o) => `<a href="#/n/${o.code}/${o.p}">${source(o)} × ${fmt(o.tq)}</a>`).join('<br>')}</td><td></td><td><b>${esc(x.n)}</b></td><td class="sm">${esc(x.sp)}</td><td></td><td><b>${fmt(x.tq)}</b></td><td></td><td></td><td></td></tr>`).join('')
        : rows.map((o) => `<tr data-code="${o.code}" data-p="${o.p}">${c.thumb ? `<td>${preview(o)}</td>` : ''}<td class="mono batch-id"><a href="#/n/${o.code}/${o.p}">${source(o)}</a>${o.blockCut ? '<br><span class="warn">暂停下料</span>' : ''}</td><td>${esc(dno(o))}</td><td><b>${esc(o.n)}</b>${o.pairTag?'<br><a href="#/n/'+o.code+'/'+o.p+'?tab=工艺卡" style="color:#a33911">'+esc(o.pairTag)+' ↗</a>':''}</td><td>${esc(sizeTxt(o) || o.sp2 || '')}</td><td>${fmt(o.tq / o.batchSets)}</td><td><b>${fmt(o.tq)}</b></td><td>${o.uw ? fmt(o.uw) : ''}</td><td>${o.uw ? fmt(o.uw * o.tq, 1) : ''}</td><td>${chips(o.rt, o.code)}</td></tr>`).join('');
      body += `<section class="grp" data-g="${gi}"><div class="gh"><h3>${esc(gk)}</h3><span>${c.merge ? merged(rows).length : rows.length} 种 · 合计 ${fmt(tq, 0)} 件${tw ? ' · ' + fmt(tw, 1) + ' kg' : ''}</span><span class="grow"></span>${c.dxf || (c.k==='punch' && rows.every(o=>(o.prod?.files||[]).some(f=>f.cutHash))) ? `<button class="btn sm" data-dxf="${gi}">${multi ? '分项目查看 DXF' : '查看本组 DXF'}</button>` : ''}<button class="btn sm ghost" data-pr="${gi}">打印本组</button></div>${extra}
        <table class="grid"><thead><tr>${c.thumb && !c.merge ? '<th>外形</th>' : ''}<th>项目 / BOM序号</th><th>图号</th><th>名称</th><th>${c.merge ? '规格' : '尺寸/规格'}</th><th>每套</th><th>合计</th><th>单重kg</th><th>总重kg</th><th>工艺</th></tr></thead><tbody>${rws}</tbody></table></section>`;
    });
    main.innerHTML = `<div class="clsv"><aside class="cside"><div class="ct">${esc(b.name)}</div>${side}</aside><div class="cmain"><h2>${c.n}<small>${books.some(x=>x.cutRelease) && ['laser','punch'].includes(c.k) ? '只用本批 1:1 下料图。钢带红十字仅轻划钻孔面，禁止切穿。折弯和钻攻见 PDF。' : b.fabRev && c.k==='drill' ? '工艺复核版的 MARK 仅划中心，按工艺卡配钻后攻丝' : books.some(x=>site(x.code).notes?.hole) && ['drill','laser','weld'].includes(c.k) ? books.map(x=>site(x.code).notes?.hole).filter(Boolean).join('') : c.d}</small></h2>
       ${books.map(x=>{const own=site(x.code),t=['saw','laser','drill'].includes(c.k)?own.notes?.cut:c.k==='weld'?own.notes?.weld:'';return t?`<div class="pwarn">${esc(t)}${own.matchDrill&&c.k!=='weld'?`<a href="${own.matchDrill}" target="_blank"> 查看配钻卡 ↗</a>`:''}</div>`:''}).join('')}${docs}${body || '<div class="em">所选项目没有这一类加工。</div>'}</div></div>`;
    main.querySelector('.cmain').onclick = (e) => {
      const t = e.target; if (t.dataset.dxf != null) { const [gk, rows] = G[+t.dataset.dxf];
        if (rows.some(o => o.blockCut)) return alert('本组有暂停下料的零件，请先核对。\n' + rows.filter(o=>o.blockCut).map(o=>o.code+' / '+o.p).join('、'));
        // 缩略图和三维投影可能已抽稀或变换单位。只打包原始下料文件。
        return RKCutPack.preview(t,rows,(books.some(x=>x.training)?'历史训练_':'')+c.n+'_'+gk);
      }
      if (t.dataset.pr != null) { const sec = main.querySelector(`.grp[data-g="${t.dataset.pr}"]`).cloneNode(true); sec.querySelectorAll('button').forEach((x) => x.remove()); return RKDOC.printHtml(`<h2>${esc(b.name)} · ${c.n}</h2>` + sec.outerHTML, 'landscape'); }
      const r = t.closest('tr[data-p]'); if (r && !t.closest('a')) location.hash = `#/n/${r.dataset.code}/${r.dataset.p}`;
    };
  }
  // ---------- 生产进度 ----------
  function prog(main, b, pg) {
    const { esc, fmt, trn } = U();
    if (!pg.ok) { main.innerHTML = '<div class="page"><h2>生产进度</h2><div class="em">读不到进度数据（服务器没有连上）。</div></div>'; return; }
    if (!Object.values(pg.by).some(x => x.trades?.length) && b.order.some(o => o.rt?.length)) {
      const rows=b.order.filter(o=>o.rt?.length);
      main.innerHTML=`<div class="page"><h2>生产进度<small>${esc(b.name)} · 工艺计划待审，尚无报工任务</small></h2><table class="grid"><thead><tr><th>序号</th><th>名称</th><th>数量</th><th>计划工序</th><th>状态</th></tr></thead><tbody>${rows.map(o=>`<tr><td><a href="#/n/${b.code}/${o.p}?tab=工艺卡">${o.p||'总装'}</a></td><td>${esc(o.n)}</td><td>${fmt(o.tq)}</td><td>${U().chips(o.rt)}</td><td>未下发</td></tr>`).join('')}</tbody></table></div>`;return;
    }
    const agg = new Map(); const tradeT = {};
    (function rec(o) { let w = 0, d = 0; const x = o.pn && pg.by[o.pn]; if (x && o.k !== 'assembly') { const ww = (o.uw || 1) * o.tq; w += ww; d += ww * x.frac; x.trades.forEach((t) => { const y = tradeT[t.trade] || (tradeT[t.trade] = { n: t.name, req: 0, done: 0 }); y.req += t.req; y.done += t.done; }); } (o.kids || []).forEach((k) => { const r = rec(k); w += r[0]; d += r[1]; }); agg.set(o.p, [w, d]); return [w, d]; })(b.tree);
    const pct = (p) => { const a = agg.get(p); return a && a[0] ? a[1] / a[0] * 100 : 0; };
    const rows = b.order.filter((o) => o.kids && o.k !== 'standard' && agg.get(o.p)[0] > 0 && o.dep <= 3).map((o) => `<tr data-p="${o.p}" style="--d:${o.dep}"><td class="mono">${o.p || '总'}</td><td>${esc(o.no || '')}</td><td class="ind"><b>${esc(o.n)}</b></td><td style="width:40%"><div class="pb"><i style="width:${pct(o.p)}%"></i></div></td><td>${fmt(pct(o.p), 1)}%</td></tr>`).join('');
    main.innerHTML = `<div class="page"><h2>生产进度<small>${esc(b.name)} · 按重量加权</small></h2>
      <div class="kpis"><div><b>${fmt(pct(''), 1)}%</b><span>整机进度</span></div>${Object.entries(tradeT).map(([k, t]) => `<div><b>${fmt(t.done, 0)}/${fmt(t.req, 0)}</b><span>${esc(t.n)}</span></div>`).join('')}</div>
      <table class="grid prog"><thead><tr><th>项目 / BOM序号</th><th>图号</th><th>名称</th><th>进度</th><th></th></tr></thead><tbody>${rows}</tbody></table>
      <p class="em">工人在车间扫码报工后，这里和三维「按进度着色」会实时更新。</p></div>`;
    main.querySelector('tbody').onclick = (e) => { const r = e.target.closest('tr'); if (r) location.hash = `#/n/${b.code}/${r.dataset.p}`; };
  }
  window.RKCLS = { cls, prog, CATS };
})();
