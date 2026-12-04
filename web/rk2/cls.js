/* 加工分类（激光/折弯/锯切/车削/钻孔/焊接/喷漆/外购/标准件）、材料请购汇总、生产进度 —— 全部按 BOM 序号排序、可点回零件详情 */
(function () {
  const U = () => window.RKU;
  const isPart = (o) => o.pn && o.k !== 'assembly';
  const has = (o, t) => (o.rt || []).includes(t);
  const lvl1 = (o) => { let a = o; while (a.par && a.par.par) a = a.par; return a; };
  const num = (s) => parseFloat(String(s || '').replace(/[^\d.]/g, '')) || 0;
  const secKey = (o) => (o.sp2 && !/^\d-\d+$/.test(o.sp2) ? o.sp2 : (o.sz ? (o.n.split('·').pop().replace(/\s*\d.*$/, '') + ' ' + o.sz) : o.n.split('·').pop())).replace(/\s+/g, ' ').trim();
  const CATS = [
    { k: 'dwg', n: '图纸目录', d: '客户全部原图，按 BOM 顺序排列；点一行打开该图和三维', f: (o) => !!o.dw, g: (o) => o.dep <= 1 ? '总装 / 大部件' : (() => { let a = o; while (a.par && a.par.par) a = a.par; return (a.no ? a.no + ' ' : '') + a.n; })(), keep: 1 },
    { k: 'laser', n: '激光切割', d: '板材激光下料（碳钢 ≤35mm、不锈钢 ≤12mm），按材质 + 板厚分组，可导出 DXF（红色位置线单独图层，激光轻划）', f: (o) => isPart(o) && has(o, 'LASER'), g: (o) => `${U().matN(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => (a.split(' · ')[0] > b.split(' · ')[0] ? 1 : a.split(' · ')[0] < b.split(' · ')[0] ? -1 : num(a.split(' · t')[1]) - num(b.split(' · t')[1])), dxf: 1, thumb: 1 },
    { k: 'flame', n: '火焰切割', d: '厚碳钢板（激光切不了的）火焰/数控切割下料，按材质 + 板厚分组，可导出 DXF', f: (o) => isPart(o) && has(o, 'FLAME'), g: (o) => `${U().matN(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => num(a.split(' · t')[1]) - num(b.split(' · t')[1]), dxf: 1, thumb: 1 },
    { k: 'plasma', n: '等离子切割', d: '厚不锈钢板等离子切割下料', f: (o) => isPart(o) && has(o, 'PLASMA'), g: (o) => `${U().matN(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => num(a.split(' · t')[1]) - num(b.split(' · t')[1]), dxf: 1, thumb: 1 },
    { k: 'bend', n: '折弯', d: '需要折弯的板件，按材质 + 板厚分组', f: (o) => isPart(o) && has(o, 'BEND'), g: (o) => `${U().matN(o.material) || '未注材料'} · ${o.thickness ? 't' + o.thickness : '板厚未注'}`, gs: (a, b) => num(a.split(' · t')[1]) - num(b.split(' · t')[1]), thumb: 1 },
    { k: 'tube', n: '切管机', d: '方矩管/角钢/槽钢/圆管：按生产图纸由切管机直接切出长度、孔和端口异形，按截面规格分组，附 6 米定尺下料优化', f: (o) => isPart(o) && has(o, 'TUBE'), g: secKey, cut: 1 },
    { k: 'saw', n: '锯床下料', d: '圆钢/方钢等实心棒料锯床下料（多为车削件毛坯），按规格分组，附定尺下料优化', f: (o) => isPart(o) && has(o, 'SAW'), g: secKey, cut: 1 },
    { k: 'turn', n: '车削', d: '轴、辊、轮类车削件，按材质分组', f: (o) => isPart(o) && has(o, 'TURN'), g: (o) => U().matN(o.material) || (o.cat === '机加工件' ? '专用图机加工件' : '未注材料'), thumb: 1 },
    { k: 'drill', n: '钻孔/攻丝', d: '需要钻孔、锪孔、攻丝的零件（螺纹底孔已在下料时切出）', f: (o) => isPart(o) && (has(o, 'DRILL') || has(o, 'TAP')), g: (o) => has(o, 'TAP') ? '攻丝' : '钻孔/锪孔' },
    { k: 'mill', n: '铣削', d: '键槽、平面、方头等铣削', f: (o) => isPart(o) && has(o, 'MILL'), g: (o) => U().matN(o.material) || '未注材料', thumb: 1 },
    { k: 'heat', n: '热处理', d: '调质 / 淬火（按原图技术要求，可外协）', f: (o) => o.pn && (has(o, 'QT') || has(o, 'HARD')), g: (o) => has(o, 'HARD') ? '淬火' : '调质' },
    { k: 'surf', n: '表面处理', d: '喷砂、镀锌、发黑/氧化（按原图技术要求，可外协）', f: (o) => o.pn && (has(o, 'GALV') || has(o, 'OXID') || has(o, 'BLAST')), g: (o) => has(o, 'GALV') ? '镀锌' : has(o, 'OXID') ? '发黑/氧化' : '喷砂' },
    { k: 'outs', n: '外协/外购(按图)', d: '辊子、链轮等可按客户原图整件外协或外购的部件（子零件不再单独排产）', f: (o) => o.pn && has(o, 'OUTS'), g: () => '按图外协/外购' },
    { k: 'weld', n: '焊接组件', d: '焊接件（组对→焊接→打磨→喷漆），按所属大部件分组', f: (o) => o.k === 'assembly' && has(o, 'WELD'), g: (o) => { const a = lvl1(o); return (a.no ? a.no + ' ' : '') + a.n; } },
    { k: 'paint', n: '喷漆', d: '需要喷漆的零部件，按所属大部件分组', f: (o) => o.pn && has(o, 'PAINT'), g: (o) => { const a = lvl1(o); return (a.no ? a.no + ' ' : '') + a.n; } },
    { k: 'buy', n: '外购件', d: '按规格采购，同名同规格合并数量', f: (o) => o.k === 'purchased' || (!o.pn && o.c === 'buy'), g: () => '外购件', merge: 1 },
    { k: 'std', n: '标准件', d: '螺栓/螺母/垫圈等，按品种分组、同规格合并', f: (o) => o.k === 'standard' || (!o.pn && o.c === 'std'), g: (o) => o.n.replace(/\s*M?\d.*$/, '').replace(/\s.*$/, '') || o.n, merge: 1 },
  ];
  const listOf = (b, c) => b.order.filter(c.f);
  function groups(b, c) { const m = new Map(); for (const o of listOf(b, c)) { const k = c.g(o); if (!m.has(k)) m.set(k, []); m.get(k).push(o); } const ks = [...m.keys()]; if (c.gs) ks.sort(c.gs); return ks.map((k) => [k, m.get(k)]); }
  function merged(rows) { const m = new Map(); for (const o of rows) { const k = o.n + '|' + (o.sp || ''); const x = m.get(k) || { n: o.n, sp: o.sp || '', tq: 0, list: [], o }; x.tq += o.tq; x.list.push(o); m.set(k, x); } return [...m.values()]; }
  // 1D 下料优化(首次适应递减)
  function ffd(pieces, stock, kerf) { const bars = []; pieces.sort((a, b) => b.L - a.L); for (const p of pieces) { if (p.L > stock) { bars.push({ left: 0, cuts: [p], over: 1 }); continue; } let bb = bars.find((x) => !x.over && x.left >= p.L + kerf); if (!bb) { bb = { left: stock, cuts: [] }; bars.push(bb); } bb.cuts.push(p); bb.left -= p.L + kerf; } return bars; }
  function thumb(g) {
    if (!g || !g[0]) return ''; const s = g[0]; const xs = s.profile.map((q) => q[0]), ys = s.profile.map((q) => q[1]); const x0 = Math.min(...xs), y0 = Math.min(...ys), w = Math.max(...xs) - x0 || 1, h = Math.max(...ys) - y0 || 1; const k = 46 / Math.max(w, h);
    const P = (q) => `${((q[0] - x0) * k + 2).toFixed(1)},${(48 - (q[1] - y0) * k).toFixed(1)}`;
    return `<svg viewBox="0 0 50 50" class="thm"><polygon points="${s.profile.map(P).join(' ')}"/>${(s.holes || []).map((hh) => hh.r ? `<circle cx="${((hh.c[0] - x0) * k + 2).toFixed(1)}" cy="${(48 - (hh.c[1] - y0) * k).toFixed(1)}" r="${Math.max(0.6, hh.r * k).toFixed(1)}"/>` : hh.pts ? `<polygon class="ho" points="${hh.pts.map(P).join(' ')}"/>` : '').join('')}</svg>`;
  }
  function dxf(rows, geo, name) {
    const E = []; let x = 0, y = 0, rowH = 0; const W = 6000;
    const L = (a, b) => E.push(`0\nLINE\n8\nCUT\n10\n${a[0].toFixed(3)}\n20\n${a[1].toFixed(3)}\n30\n0\n11\n${b[0].toFixed(3)}\n21\n${b[1].toFixed(3)}\n31\n0`);
    for (const o of rows) {
      const fl = (window.RKFLAT || {})[o.pn]; const g = geo[o.pn]; if (!g && !fl) continue; const s = fl ? { profile: fl.outer, holes: fl.holes } : g[0]; const xs = s.profile.map((q) => q[0]), ys = s.profile.map((q) => q[1]); const x0 = Math.min(...xs), y0 = Math.min(...ys), w = Math.max(...xs) - x0, h = Math.max(...ys) - y0;
      if (x + w > W && x > 0) { x = 0; y += rowH + 80; rowH = 0; }
      const T = (q) => [q[0] - x0 + x, q[1] - y0 + y]; const pr = s.profile;
      pr.forEach((q, i) => L(T(q), T(pr[(i + 1) % pr.length])));
      (s.holes || []).forEach((hh) => { if (hh.r) { const c = T(hh.c); E.push(`0\nCIRCLE\n8\nCUT\n10\n${c[0].toFixed(3)}\n20\n${c[1].toFixed(3)}\n30\n0\n40\n${hh.r}`); } else if (hh.pts) hh.pts.forEach((q, i) => L(T(q), T(hh.pts[(i + 1) % hh.pts.length]))); else if (hh.w) { const a = T([hh.x, hh.y]); const b = [a[0] + hh.w, a[1] + hh.h]; L(a, [b[0], a[1]]); L([b[0], a[1]], b); L(b, [a[0], b[1]]); L([a[0], b[1]], a); } });
      if (fl && fl.marks) fl.marks.forEach((m) => { for (let i = 0; i + 1 < m.length; i++) { const a = T(m[i]), b = T(m[i + 1]); E.push(`0\nLINE\n8\nMARK\n62\n1\n10\n${a[0].toFixed(3)}\n20\n${a[1].toFixed(3)}\n30\n0\n11\n${b[0].toFixed(3)}\n21\n${b[1].toFixed(3)}\n31\n0`); } });
      E.push(`0\nTEXT\n8\nLABEL\n10\n${x.toFixed(1)}\n20\n${(y - 30).toFixed(1)}\n30\n0\n40\n20\n1\nNo.${o.p} ${o.dw || o.dwr || ''} x${o.tq}`);
      x += w + 80; rowH = Math.max(rowH, h);
    }
    const txt = `0\nSECTION\n2\nENTITIES\n${E.join('\n')}\n0\nENDSEC\n0\nEOF\n`;
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([txt], { type: 'application/dxf' })); a.download = name + '.dxf'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  }
  async function cls(main, b, key) {
    if (!window.RKFLAT || window.RKFLAT._code !== b.code) { try { window.RKFLAT = await (await fetch('/d/' + b.code + '/flat.json', { cache: 'no-store' })).json(); window.RKFLAT._code = b.code; } catch (e) { window.RKFLAT = { _code: b.code }; } }
    const { esc, fmt, chips, dno, sizeTxt, model } = U(); const c = CATS.find((x) => x.k === key) || CATS[1];
    const m = await model(b.code); const geo = m.geo;
    const side = CATS.map((x) => { const l = listOf(b, x); return `<a class="${x === c ? 'on' : ''}" href="#/cls/${b.code}/${x.k}"><b>${x.n}</b><span>${l.length} 种 · ${fmt(l.reduce((s, o) => s + o.tq, 0), 0)} 件</span></a>`; }).join('');
    const G = groups(b, c); let body = '';
    G.forEach(([gk, rows], gi) => {
      const tq = rows.reduce((s, o) => s + o.tq, 0), tw = rows.reduce((s, o) => s + (o.uw || 0) * o.tq, 0);
      let extra = '';
      if (c.cut) { const pcs = []; rows.forEach((o) => { const L = o.dim_l || num(o.cut); for (let i = 0; i < Math.round(o.tq); i++) if (L) pcs.push({ L, o }); }); if (pcs.length) { const bars = ffd(pcs, 6000, 3); const tot = pcs.reduce((s, p) => s + p.L, 0); extra = `<div class="opt">6 米定尺：需 <b>${bars.length}</b> 根，总长 ${fmt(tot / 1000, 2)} m，利用率 ${fmt(tot / (bars.length * 6000) * 100, 1)}%${bars.some((x) => x.over) ? '　<span class="warn">有超过 6 米的件需要拼接或定尺采购</span>' : ''}<details><summary>下料方案</summary>${bars.map((x, i) => `<div class="bar">第${i + 1}根：${x.cuts.map((p) => `${fmt(p.L, 0)}<sub>${p.o.p}</sub>`).join(' + ')}${x.over ? '' : ` 　余 ${fmt(x.left, 0)}`}</div>`).join('')}</details></div>`; } }
      const rws = c.merge ? merged(rows).map((x) => `<tr><td class="mono">${x.list.map((o) => `<a href="#/n/${b.code}/${o.p}">${o.p}</a>`).slice(0, 6).join(' ')}${x.list.length > 6 ? ' …' : ''}</td><td></td><td><b>${esc(x.n)}</b></td><td class="sm">${esc(x.sp)}</td><td></td><td><b>${fmt(x.tq)}</b></td><td></td><td></td><td></td></tr>`).join('')
        : rows.map((o) => `<tr data-p="${o.p}">${c.thumb ? `<td>${thumb(geo[o.pn])}</td>` : ''}<td class="mono">${o.p}</td><td>${esc(dno(o))}</td><td><b>${esc(o.n)}</b></td><td>${esc(sizeTxt(o) || o.sp2 || '')}</td><td>${fmt(o.q)}</td><td><b>${fmt(o.tq)}</b></td><td>${o.uw ? fmt(o.uw) : ''}</td><td>${o.uw ? fmt(o.uw * o.tq, 1) : ''}</td><td>${chips(o.rt)}</td></tr>`).join('');
      body += `<section class="grp" data-g="${gi}"><div class="gh"><h3>${esc(gk)}</h3><span>${rows.length} 种 · 合计 ${fmt(tq, 0)} 件${tw ? ' · ' + fmt(tw, 1) + ' kg' : ''}</span><span class="grow"></span>${c.dxf ? `<button class="btn sm" data-dxf="${gi}">导出本组 DXF</button>` : ''}<button class="btn sm ghost" data-pr="${gi}">打印本组</button></div>${extra}
        <table class="grid"><thead><tr>${c.thumb && !c.merge ? '<th>外形</th>' : ''}<th>BOM序号</th><th>图号</th><th>名称</th><th>${c.merge ? '规格' : '尺寸/规格'}</th><th>每台</th><th>合计</th><th>单重kg</th><th>总重kg</th><th>工艺</th></tr></thead><tbody>${rws}</tbody></table></section>`;
    });
    main.innerHTML = `<div class="clsv"><aside class="cside"><div class="ct">${esc(b.name)}</div>${side}</aside><div class="cmain"><h2>${c.n}<small>${c.d}</small></h2>${body || '<div class="em">这个项目没有这一类加工。</div>'}</div></div>`;
    main.querySelector('.cmain').onclick = (e) => {
      const t = e.target; if (t.dataset.dxf != null) { const [gk, rows] = G[+t.dataset.dxf]; return dxf(rows, geo, `${b.code}_${c.n}_${gk.replace(/[^\w.-]+/g, '_')}`); }
      if (t.dataset.pr != null) { const sec = main.querySelector(`.grp[data-g="${t.dataset.pr}"]`).cloneNode(true); sec.querySelectorAll('button').forEach((x) => x.remove()); return RKDOC.printHtml(`<h2>${esc(b.name)} · ${c.n}</h2>` + sec.outerHTML, 'landscape'); }
      const r = t.closest('tr[data-p]'); if (r && !t.closest('a')) location.hash = `#/n/${b.code}/${r.dataset.p}`;
    };
  }
  // ---------- 材料请购 ----------
  async function buy(main, b) {
    const { esc, fmt } = U(); const parts = b.order.filter(isPart);
    const plate = new Map(), prof = new Map();
    for (const o of parts) {
      if (has(o, 'LASER') || o.thickness) { const k = `${U().matN(o.material) || '未注'}|${o.thickness || '?'}`; const x = plate.get(k) || { m: U().matN(o.material) || '未注', t: o.thickness, n: 0, kg: 0, a: 0 }; x.n += o.tq; x.kg += (o.uw || 0) * o.tq; x.a += ((o.blank_l || o.dim_l || 0) * (o.blank_w || o.dim_w || 0)) * o.tq / 1e6; plate.set(k, x); }
      else if (has(o, 'SAW')) { const k = secKey(o); const x = prof.get(k) || { s: k, m: U().matN(o.material) || '', n: 0, kg: 0, pcs: [] }; x.n += o.tq; x.kg += (o.uw || 0) * o.tq; for (let i = 0; i < Math.round(o.tq); i++) if (o.dim_l) x.pcs.push({ L: o.dim_l, o }); prof.set(k, x); }
    }
    const loss = 1.1;
    const pT = [...plate.values()].sort((a, b) => (a.m > b.m ? 1 : a.m < b.m ? -1 : (a.t || 0) - (b.t || 0))).map((x) => `<tr><td>${esc(x.m)}</td><td>t${fmt(x.t)}</td><td>${fmt(x.n, 0)}</td><td>${fmt(x.a, 2)}</td><td>${fmt(x.kg, 1)}</td><td><b>${fmt(x.kg * loss, 0)}</b></td></tr>`).join('');
    const rT = [...prof.values()].sort((a, b) => (a.s > b.s ? 1 : -1)).map((x) => { const bars = ffd(x.pcs.slice(), 6000, 3); const L = x.pcs.reduce((s, p) => s + p.L, 0); return `<tr><td>${esc(x.s)}</td><td>${esc(x.m)}</td><td>${fmt(x.n, 0)}</td><td>${fmt(L / 1000, 2)}</td><td><b>${bars.length}</b></td><td>${fmt(x.kg, 1)}</td></tr>`; }).join('');
    const mg = (f) => merged(b.order.filter(f)).sort((a, b) => (a.n > b.n ? 1 : -1)).map((x) => `<tr><td><b>${esc(x.n)}</b></td><td class="sm">${esc(x.sp)}</td><td><b>${fmt(x.tq)}</b></td><td class="mono sm">${x.list.map((o) => `<a href="#/n/${b.code}/${o.p}">${o.p}</a>`).slice(0, 8).join(' ')}${x.list.length > 8 ? ' …' : ''}</td></tr>`).join('');
    main.innerHTML = `<div class="page"><h2>材料请购汇总<small>${esc(b.name)} · 按 1 台计算 · 板材损耗按 10% 估</small><span class="grow"></span><button class="btn sm" id="prb">打印</button></h2><div id="buyb">
      <section class="grp"><div class="gh"><h3>钢板（激光下料用）</h3></div><table class="grid"><thead><tr><th>材质</th><th>板厚</th><th>零件数</th><th>下料面积 m²</th><th>净重 kg</th><th>建议采购 kg</th></tr></thead><tbody>${pT}</tbody></table></section>
      <section class="grp"><div class="gh"><h3>型材（锯切下料用）</h3></div><table class="grid"><thead><tr><th>规格</th><th>材质</th><th>件数</th><th>总长 m</th><th>6 米定尺根数</th><th>净重 kg</th></tr></thead><tbody>${rT}</tbody></table></section>
      <section class="grp"><div class="gh"><h3>外购件</h3></div><table class="grid"><thead><tr><th>名称</th><th>规格/技术要求</th><th>数量</th><th>BOM序号</th></tr></thead><tbody>${mg((o) => o.k === 'purchased' || (!o.pn && o.c === 'buy'))}</tbody></table></section>
      <section class="grp"><div class="gh"><h3>标准件</h3></div><table class="grid"><thead><tr><th>名称</th><th>标准/规格</th><th>数量</th><th>BOM序号</th></tr></thead><tbody>${mg((o) => o.k === 'standard' || (!o.pn && o.c === 'std'))}</tbody></table></section></div></div>`;
    main.querySelector('#prb').onclick = () => RKDOC.printHtml(`<h2>${esc(b.name)} · 材料请购汇总</h2>` + main.querySelector('#buyb').innerHTML, 'portrait');
  }
  // ---------- 生产进度 ----------
  function prog(main, b, pg) {
    const { esc, fmt, trn } = U();
    if (!pg.ok) { main.innerHTML = '<div class="page"><h2>生产进度</h2><div class="em">读不到进度数据（服务器没有连上）。</div></div>'; return; }
    const agg = new Map(); const tradeT = {};
    (function rec(o) { let w = 0, d = 0; const x = o.pn && pg.by[o.pn]; if (x && o.k !== 'assembly') { const ww = (o.uw || 1) * o.tq; w += ww; d += ww * x.frac; x.trades.forEach((t) => { const y = tradeT[t.trade] || (tradeT[t.trade] = { n: t.name, req: 0, done: 0 }); y.req += t.req; y.done += t.done; }); } (o.kids || []).forEach((k) => { const r = rec(k); w += r[0]; d += r[1]; }); agg.set(o.p, [w, d]); return [w, d]; })(b.tree);
    const pct = (p) => { const a = agg.get(p); return a && a[0] ? a[1] / a[0] * 100 : 0; };
    const rows = b.order.filter((o) => o.kids && o.k !== 'standard' && agg.get(o.p)[0] > 0 && o.dep <= 3).map((o) => `<tr data-p="${o.p}" style="--d:${o.dep}"><td class="mono">${o.p || '总'}</td><td>${esc(o.no || '')}</td><td class="ind"><b>${esc(o.n)}</b></td><td style="width:40%"><div class="pb"><i style="width:${pct(o.p)}%"></i></div></td><td>${fmt(pct(o.p), 1)}%</td></tr>`).join('');
    main.innerHTML = `<div class="page"><h2>生产进度<small>${esc(b.name)} · 按重量加权</small></h2>
      <div class="kpis"><div><b>${fmt(pct(''), 1)}%</b><span>整机进度</span></div>${Object.entries(tradeT).map(([k, t]) => `<div><b>${fmt(t.done, 0)}/${fmt(t.req, 0)}</b><span>${esc(t.n)}</span></div>`).join('')}</div>
      <table class="grid prog"><thead><tr><th>BOM序号</th><th>图号</th><th>名称</th><th>进度</th><th></th></tr></thead><tbody>${rows}</tbody></table>
      <p class="em">工人在车间扫码报工后，这里和三维「按进度着色」会实时更新。</p></div>`;
    main.querySelector('tbody').onclick = (e) => { const r = e.target.closest('tr'); if (r) location.hash = `#/n/${b.code}/${r.dataset.p}`; };
  }
  window.RKCLS = { cls, buy, prog, CATS };
})();
