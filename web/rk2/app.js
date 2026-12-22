/* AI生产系统 生产管理系统 v2 —— 以客户 BOM 为主线：总装模型 → 部件 → 零件，原图/生产图纸/工艺卡/分类全部按 BOM 序号对应 */
(function () {
  const $ = (s, r) => (r || document).querySelector(s), $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const fmt = (v, d) => v == null || v === '' ? '' : (+v).toLocaleString('zh-CN', { maximumFractionDigits: d == null ? 2 : d });
  const S = { projects: [], books: {}, models: {}, prog: {}, code: null, ws: null };
  window.RK = S;
  // 个别项目的专用界面放在 web/d/site-ui.js（随项目数据保存在本机，不入库）。没有该文件时全部按通用界面。
  const site = (code) => (window.RKSITE || {})[code] || {};
  const rev = (code) => site(code).v ? '?v=' + site(code).v : '';
  async function loadSite() {
    try {
      const r = await fetch('/d/site-ui.js', { cache: 'no-cache' });
      if (r.status === 404 || (r.ok && /html/.test(r.headers.get('content-type') || ''))) return;      // 本机没有专用界面
      if (!r.ok || !/javascript/.test(r.headers.get('content-type') || '')) throw new Error('HTTP ' + r.status);
      const text = await r.text(), url = URL.createObjectURL(new Blob([text], { type: 'text/javascript' }));
      await new Promise((ok, no) => { const e = document.createElement('script'); e.src = url; e.onload = ok; e.onerror = no; document.head.append(e); });
      URL.revokeObjectURL(url);
    } catch (e) { console.warn('专用界面未载入', e); S.siteFailed = true; }
  }
  const PAL = [0x4f8ff7, 0xf0a33a, 0x4cc38a, 0xd05ad8, 0xe0564f, 0x3fc2c9, 0xc9b23f, 0x8a7cf0, 0x7fbf4a, 0xef7fb0, 0x5aa0b8, 0xb88a5a];
  const TRC = { FLAME: 0xd2541e, PLASMA: 0x7a5ad8, LASER: 0xf0a33a, SAW: 0x4f8ff7, TUBE: 0x2fb5a0, TURN: 0xb06ce0, MILL: 0x9a7be8, DRILL: 0x3fc2c9, TAP: 0x3fc2c9, BEND: 0xe0c040, WELD: 0xe0564f, PURCH: 0x8a93a3, OUTS: 0x6f7a8c, PAINT: 0x4cc38a };
  // ---------- 数据 ----------
  async function J(u) { const r = await fetch(u, { cache: u.includes('/book.json') ? 'no-store' : 'no-cache' }); if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); }
  async function book(code) {
    if (S.books[code]) return S.books[code];
    const b = await J('/d/' + code + '/book.json' + rev(code)); b.by = {}; b.order = []; b.sets = +((S.projects.find((x) => x.code === code) || {}).sets) || 1;
    (function walk(o, par, dep) { o.par = par; o.dep = dep; o.code = code; o.i = b.order.length; o.tq1 = o.tq; if (b.sets > 1 && o.tq != null) o.tq = o.tq * b.sets; b.by[o.p] = o; b.order.push(o); (o.kids || []).forEach((k) => walk(k, o, dep + 1)); })(b.tree, null, 0);
    return (S.books[code] = b);
  }
  async function model(code) {
    if (S.models[code]) return S.models[code];
    const ver=rev(code);const [geo, ins] = await Promise.all([J('/d/' + code + '/geo.json' + ver), J('/d/' + code + '/inst.json' + ver)]);
    let mesh = null;
    if (Object.values(geo).some((g) => g.some((s) => s.type === 'mesh' || s.m))) {
      try { const [mj, mb] = await Promise.all([J('/d/' + code + '/mesh.json' + ver), fetch('/d/' + code + '/mesh.bin' + ver, { cache: 'no-cache' }).then((r) => r.arrayBuffer())]); mesh = { ...mj, buf: mb }; } catch (e) { console.warn('mesh', e); }
    }
    ins.list = ins.inst.map((a) => ({ k: a[0], p: a[1], o: a[2], t: a[3], r: a[4] }));
    ins.loc = Object.fromEntries(Object.entries(ins.loc || {}).map(([q, arr]) => [q, arr.map((a) => ({ k: a[0], p: a[1], o: a[2], t: a[3], r: a[4] }))]));
    return (S.models[code] = { geo, ins, mesh });
  }
  async function progress(code, force) {
    const c = S.prog[code]; if (c && !force && Date.now() - c.t < 30000) return c;
    try { const j = await J((force ? '/api/progress' : '/api/model-status') + '?project=' + encodeURIComponent(code)); const by = {}; j.parts.forEach((x) => (by[x.part_no] = x)); return (S.prog[code] = { t: Date.now(), pct: j.pct, by, ok: true }); }
    catch (e) { return (S.prog[code] = { t: Date.now(), by: {}, ok: false }); }
  }
  // ---------- 显示用 ----------
  const KIND = (o) => {
    if (o.k === 'assembly' || (!o.k && o.kids && o.c === 'drawing')) return (o.rt || []).includes('WELD') ? ['焊接件', 'kw'] : ['部件', 'ka'];
    if (o.k === 'standard' || o.c === 'std') return ['标准件', 'ks'];
    if (o.k === 'purchased' || o.c === 'buy') return ['外购件', 'kb'];
    if (o.c === 'raw' && !o.pn) return ['原材料', 'kr'];
    if (o.cat === '机加工件' || o.c === 'sp') return ['机加工件', 'km'];
    if (o.c === 'drawing' && !o.kids && !o.pn) return ['零件', 'kp'];
    return ['零件', 'kp'];
  };
  const dno = (o) => o.no || (o.dwr ? o.dwr + ' 件' + (o.item || '').split('.').pop() : '');
  const title = (o) => (o.no ? o.no + '　' : '') + o.n;
  const trn = (c) => (S.books[S.code]?.trades?.[c]) || c;
  const chips = (rt, code=S.code) => (rt || []).map((c) => `<span class="chip t-${esc(c)}">${esc(S.books[code]?.trades?.[c] || trn(c))}</span>`).join('');
  const sizeTxt = (o) => {
    if ((o.cut_pieces || o.saw_pieces) && o.cut) return o.cut; if (S.books[o.code]?.training && o.cut) return o.cut; if (o.cutZip && o.cut) return o.cut; if (o.thickness && o.dim_l) return `${fmt(o.dim_l, 1)}×${fmt(o.dim_w, 1)}×t${fmt(o.thickness, 1)}`;
    if (o.dim_l) return `L=${fmt(o.dim_l, 1)}`; if (o.cut) return o.cut; return '';
  };
  const GR = /Q\d{3}[A-E]?|S\d{3}J\w*|31[06][LS]?|30[1-4]L?|1\.4\d{3}|45#|40Cr|42CrMo|65Mn|50CrVA?|20#|Cr12\w*|H62|6061|5052/;
  const matN = (s) => { s = String(s || ''); if (s.includes('待核') || s.includes('（车间）')) return s; const m = s.match(GR); if (!m) return s.length > 14 ? s.slice(0, 14) + '…' : s; const g = m[0]; return /^3[01]\d/.test(g) || /^1\.4/.test(g) ? g + ' 不锈钢' : g; };
  const matTxt = (o) => o.material ? matN(o.material) : (o.sp && GR.test(o.sp) ? matN(o.sp) : '');
  const cmpPath = (a, b) => { const x = a.split('.'), y = b.split('.'); for (let i = 0; i < Math.max(x.length, y.length); i++) { const d = (+x[i] || 0) - (+y[i] || 0); if (d || x[i] == null || y[i] == null) return d || (x[i] == null ? -1 : 1); } return 0; };
  Object.assign(window, { RKU: { matN, $, $$, esc, fmt, KIND, dno, title, chips, sizeTxt, matTxt, cmpPath, trn, book, model, progress, PAL, TRC } });
  // ---------- 外框 ----------
  const memberTabs = [['stock','库存管理','equip'],['prog','生产进度','lib'],['ship','运输','lib']];
  function showMemberTabs(enabled) {
    S.memberTools = enabled === true;
    for (const [route, name, before] of memberTabs) {
      const old = $('#nv [data-r="'+route+'"]');
      if (!S.memberTools) { old?.remove(); continue; }
      if (!old) {
        const a = document.createElement('a');
        a.dataset.r = route;
        a.textContent = name;
        $('#nv [data-r="'+before+'"]').before(a);
      }
    }
  }
  function shell() {
    document.body.innerHTML = `<header id="hd"><a class="brand" href="#/home/"><i>AI</i><b>AI生产系统</b><small>v1.0</small></a>
      <nav id="pj"></nav><nav id="nv"><a data-r="home">AG 助手</a><a data-r="n">总装·BOM</a><a data-r="viewer">看图</a><a data-r="inspection">检验气泡表</a><a data-r="cls">加工分类</a><a data-r="buy">材料请购</a><a data-r="equip">加工设备</a><a data-r="iss">问题清单<em id="issn"></em></a><a data-r="lib">标准件库</a><a data-r="set">设置</a><a href="/phone.html" target="_blank">车间大屏↗</a></nav>
      <div id="sch"><input id="q" placeholder="搜索 图号 / 名称 / BOM序号（如 1.66.3）" autocomplete="off"><div id="sr"></div></div></header><main id="mn"></main><div id="ov"></div>`;
    $('#pj').innerHTML = `<button id="pjb"><small>项目</small><b id="pjc"></b><span id="pjn"></span><i>▾</i></button><div id="pjm"><input id="pjq" placeholder="查找项目…"><div id="pjl"></div><div class="pjf">共 ${S.projects.length} 个项目　<a href="/training.html" target="_blank" style="color:#00736c;font-weight:bold">训练对照 ↗</a> <a id="pjnew" style="float:right;cursor:pointer;color:var(--ac,#2563eb)">＋ 新建项目</a></div></div>`;
    setTimeout(() => { const a = document.getElementById('pjnew'); if (a) a.onclick = (e) => { e.stopPropagation(); window.RKAUX && RKAUX.newProject(); }; }, 0);
    const pl = (q) => { const ci = (p) => window.RKAG && RKAG.can(p); $('#pjl').innerHTML = S.projects.filter((p) => !q || (p.code + p.name).toLowerCase().includes(q.toLowerCase())).map((p) => `<a data-c="${p.code}" class="${p.code === S.code ? 'on' : ''}"><b>${p.code}</b><span>${esc(p.name)}</span><span class="pjx"><label title="这个项目要做几套（材料请购、报价自动按套数算）">套数<input class="pjs" type="number" min="1" value="${p.sets || 1}" ${!p.training && ci('import_project') ? '' : 'disabled'}></label>${!p.training && ci('delete_project') ? '<i class="pjd" title="删除项目（挪到备份，可找回）">删除</i>' : ''}</span></a>`).join('') || '<div class="em">没有匹配的项目</div>'; };
    $('#pjb').onclick = (e) => { e.stopPropagation(); const m = $('#pjm'); const show = m.style.display !== 'block'; m.style.display = show ? 'block' : 'none'; if (show) { $('#pjq').value = ''; pl(''); $('#pjq').focus(); } };
    $('#pjq').oninput = (e) => pl(e.target.value.trim()); $('#pjm').onclick = (e) => e.stopPropagation();
    $('#pjl').onchange = async (e) => { if (!e.target.classList.contains('pjs')) return; const c = e.target.closest('[data-c]').dataset.c; try { const { sets } = await RKAG.api('/projects/sets', { code: c, sets: +e.target.value }); RKAG.setSets(c, sets); RKAG.toast(`${c} 改为 ${sets} 套`); if (c === S.code || /^#\/(cls|buy)\//.test(location.hash)) route(); } catch (er) { alert(er.message); } };
    $('#pjl').onclick = (e) => { if (e.target.closest('.pjx')) { e.preventDefault(); if (e.target.classList.contains('pjd')) RKAG.delProject(e.target.closest('[data-c]').dataset.c); return; } const a = e.target.closest('[data-c]'); if (!a) return; $('#pjm').style.display = 'none'; const r = (location.hash.split('/')[1] || 'n'); location.hash = `#/${r === 's' ? 'n' : r}/${a.dataset.c}/`; };
    document.addEventListener('click', () => { const m = $('#pjm'); if (m) m.style.display = 'none'; });
    $('#nv').onclick = (e) => { const a = e.target.closest('[data-r]'); if (!a) return; location.hash = `#/${a.dataset.r}/${S.code || ''}/`; };
    const q = $('#q'); let tm;
    q.oninput = () => { clearTimeout(tm); tm = setTimeout(() => suggest(q.value.trim()), 120); };
    q.onkeydown = (e) => { if (e.key === 'Enter' && q.value.trim()) { $('#sr').style.display = 'none'; location.hash = '#/s/' + encodeURIComponent(q.value.trim()); } if (e.key === 'Escape') $('#sr').style.display = 'none'; };
    document.addEventListener('click', (e) => { if (!e.target.closest('#sch')) $('#sr').style.display = 'none'; });
  }
  // ---------- 搜索 ----------
  async function search(q) {
    const out = []; const ql = q.toLowerCase(); const isPath = /^\d+(\.\d+)*$/.test(q);
    for (const p of S.projects) {
      const b = await book(p.code);
      for (const o of b.order) {
        if (!o.p) continue; let sc = 0;
        if (isPath && o.p === q) sc = 100; else if (isPath && o.p.startsWith(q + '.')) sc = 40 - o.dep;
        if ((o.no || '').toLowerCase() === ql) sc = Math.max(sc, 95); else if ((o.no || '').toLowerCase().includes(ql) || (o.dwr || '').toLowerCase().includes(ql) && ql.length >= 3) sc = Math.max(sc, (o.no || '').toLowerCase().includes(ql) ? 80 : 30);
        if (o.n.toLowerCase().includes(ql)) sc = Math.max(sc, o.n.toLowerCase() === ql ? 90 : 60);
        if ((o.en || '').toLowerCase().includes(ql) && ql.length > 2) sc = Math.max(sc, 45);
        if (((o.mc || '') + ' ' + (o.sp || '') + ' ' + (o.sp2 || '')).toLowerCase().includes(ql) && ql.length > 1) sc = Math.max(sc, 35);
        if (!sc && ql.trim().length>1 && site(p.code).search?.(o,ql)) sc=55;
        if (sc) out.push({ o, sc, code: p.code });
      }
    }
    return out.sort((a, b) => b.sc - a.sc || (a.code > b.code ? 1 : a.code < b.code ? -1 : a.o.i - b.o.i));
  }
  const resRow = (r) => { const o = r.o, [kn, kc] = KIND(o); return `<a class="res" href="#/n/${r.code}/${o.p}"><span class="sn">${r.code}·${o.p}</span><span class="kd ${kc}">${kn}</span><b ${site(r.code).longNames?'style="white-space:normal;overflow-wrap:anywhere"':""}>${esc(o.n)}</b><span class="no">${esc(dno(o))}</span><span class="qt">×${fmt(o.q)}</span></a>`; };
  async function suggest(q) {
    const box = $('#sr'); if (!q) { box.style.display = 'none'; return; }
    const r = await search(q); box.innerHTML = r.length ? r.slice(0, 12).map(resRow).join('') + (r.length > 12 ? `<a class="more" href="#/s/${encodeURIComponent(q)}">全部 ${r.length} 条结果 →</a>` : '') : '<div class="em">没有找到</div>';
    box.style.display = 'block'; box.onclick = () => (box.style.display = 'none');
  }
  async function searchPage(q) {
    S.ws = null; const r = await search(q); $('#q').value = q;
    $('#mn').innerHTML = `<div class="page"><h2>搜索「${esc(q)}」<small>共 ${r.length} 条，按匹配度排序</small></h2><div class="reslist">${r.map(resRow).join('') || '<div class="em">没有找到。可以输入：图号（如 1-10001）、名称（如 张紧辊）、BOM 序号（如 1.66.3）、物料代码。</div>'}</div></div>`;
  }
  // ---------- 工作台：BOM 树 + 三维 + 文档 ----------
  async function workspace(code, path, occ, tab) {
    const b = await book(code); const o = b.by[path] || b.tree;
    if (!S.ws || S.ws.code !== code) await buildWs(code);
    const ws = S.ws; if ($('#share3')) $('#share3').disabled = true; ws.node = o; ws.occ = occ || ''; if (tab) ws.tab = tab;
    // 树
    if (site(code).openPath===o.p) ws.open.add(o.p);
    let q = o.par; while (q) { ws.open.add(q.p); q = q.par; }
    drawTree(); const row = $(`.tr[data-p="${o.p}"]`, ws.el.tree); if (row) { row.classList.add('on'); row.scrollIntoView({ block: 'nearest' }); }
    // 标题
    const [kn, kc] = KIND(o); const crumbs = []; for (let a = o; a; a = a.par) crumbs.unshift(a);
    $('.crumb', ws.el.main).innerHTML = '<button class="tbtn" onclick="document.querySelector(\'.ws\').classList.toggle(\'topen\')">☰ BOM</button>' + crumbs.map((a, i) => i === crumbs.length - 1 ? `<b>${a.p ? a.p + ' ' : ''}${esc(a.n)}</b>` : `<a href="#/n/${code}/${a.p}${occCut(a.p)}">${a.p ? a.p + ' ' : '总装 '}${esc(a.n)}</a>`).join('<i>›</i>');
    const tw = o.uw ? o.uw * o.tq : o.tw;
    $('.head', ws.el.main).innerHTML = `<div class="t1"><span class="kd ${kc}">${kn}</span><h1>${esc(o.no || dno(o) || '')}<span>${esc(o.n)}</span></h1><small>${esc(o.en || '')}</small></div>
      <div class="facts"><span><em>BOM序号</em>${o.p || '总装'}</span><span><em>每台数量</em>${fmt(o.q)}</span><span><em>合计数量${b.sets > 1 ? '（' + b.sets + '套）' : ''}</em>${fmt(o.tq)}</span>${matTxt(o) ? `<span><em>材料</em>${esc(matTxt(o))}</span>` : ''}${sizeTxt(o) ? `<span><em>尺寸</em>${esc(sizeTxt(o))}</span>` : ''}${o.uw ? `<span><em>单重</em>${fmt(o.uw)} kg</span>` : ''}${tw ? `<span><em>总重</em>${fmt(tw, 1)} kg</span>` : ''}${o.rt && o.rt.length ? `<span class="rt"><em>工艺路线</em>${chips(o.rt)}</span>` : ''}<span id="pgf"></span></div>`;
    progress(code).then((pg) => { const x = o.pn && pg.by[o.pn]; if (x) $('#pgf').innerHTML = `<em>进度</em><b>${Math.round(x.frac * 100)}%</b> ${esc(x.stage || '')}`; });
    // 三维
    site(code).header?.({ b, o, ws, $ });
    await show3d(); docs();
  }
  function occCut(p) { const ws = S.ws; if (!ws || !ws.occ) return ''; const e = ws.occ.split('|'); const i = e.findIndex((x) => x.split('#')[0] === p); return i >= 0 ? '?o=' + encodeURIComponent(e.slice(0, i + 1).join('|')) : ''; }
  async function buildWs(code) {
    const b = await book(code);
    $('#mn').innerHTML = `<div class="ws"><aside class="tree"><div class="th"><b>BOM 明细</b><small>${esc(b.name)}</small><label><input type="checkbox" id="hstd">隐藏标准件</label><button id="xall" title="全部展开/收起">⇕</button><a class="btn sm ghost" id="bomx" href="/d/${code}/BOM_${code}.xlsx${rev(code)}" target="_blank" title="浏览 BOM 表格">查看 BOM ↗</a><a class="btn sm" id="allx" href="/d/${code}/${code}_全部资料.zip" download="${code}_全部资料.zip" title="一键导出整个项目全部资料：客户原图、生产图纸 PDF、下料图 DXF、BOM、工艺路线、核对问题清单">一键导出</a><a class="btn sm" id="pdfx" href="/d/${code}/${code}_全部图纸.pdf" target="_blank" title="全部生产图纸合并成一个 PDF：按 BOM 顺序，首页目录 + 书签，直接打印">图纸 PDF ↗</a></div>
      <div class="tcol"><span>序号</span><span>名称</span><span>图号</span><span>数量</span></div><div class="tb"></div></aside>
      <section class="main"><div class="crumb"></div><div class="head"></div><div class="split">
        <div class="v3"><div class="cv"></div><div class="tb3"><button data-v="iso">轴测</button><button data-v="front">主视</button><button data-v="top">俯视</button><button data-v="side">侧视</button><span class="sep"></span><span>爆炸</span><select id="exm" title="分层：先按总成炸开，再在各自的移动线上炸开下一层，最后到单个零件"><option value="tree">分层</option><option value="all">整体</option></select><input type="range" id="ex" min="0" max="100" value="0"><span class="sep"></span><select id="clr"><option value="part">按部件着色</option><option value="trade">按工艺着色</option><option value="prog">按进度着色</option><option value="raw">材质原色</option></select><button id="standardStep" hidden title="下载单件参考实体，不含安装变换，非加工依据">标准件 STEP</button><button id="transportParts" hidden>显示运输件</button><select id="bstd" title="标准件、外购件（轴承、电机、链条、螺栓等）的显示方式"><option value="semi">标准件和外购件半透明</option><option value="solid">标准件和外购件实体</option><option value="hide">隐藏标准件和外购件</option></select><button id="fs3" title="放大三维">⛶</button><span class="sep"></span><button id="share3" title="生成当前模型的只读外链，有效期 7 天" disabled>分享</button><button type="button" id="exp3" class="hot" aria-expanded="false" disabled title="选择格式导出当前总装、部件或零件">模型导出 ▾</button><button id="imp3">导入替换</button><input type="file" id="impf" accept=".step,.stp,.igs,.iges,.stl,.obj,.glb" style="display:none"></div><div class="ovbar"></div>
          <div class="msg3"></div><div class="tip"></div><div class="card3"></div><div class="lg3"></div><div class="hint">单击选中 · <b>双击进入该部件</b> · 左键旋转 · 中键(或右键)拖动平移 · 滚轮缩放 · <b>H</b> 隐藏选中 · <b>V</b> 全部显示<span class="hidn"></span></div></div>
        <div class="doc"><div class="tabs"></div><div class="dbody"></div></div></div></section></div>`;
    const ws = (S.ws = { code, el: { tree: $('.tree'), main: $('.main') }, open: new Set(['', ...b.tree.kids.map((k) => k.p)]), tab: '原图' });
    if (!b.cutRelease && b.order.some(o => o.prod?.files?.some(f => f.cutDigest))) {
      const all = $('#allx');
      all.title = '整包下料图按单件核对，标注和折弯线见 PDF。下发仍需工艺签审。';
      all.href += '?v=' + Date.now();
    }
    if (b.cutRelease) {
      const rev = '?v=' + encodeURIComponent(b.cutRelease.revision);
      const all = $('#allx'), pdf = $('#pdfx'), cut = document.createElement('a');
      all.href += rev; pdf.href += rev;
      all.title='生产 PDF 和 1:1 标注图配套，切割时只用下料图目录';
      pdf.title='本批图纸 PDF，尺寸按标注，禁止从图纸比例取数';
      cut.id = 'cutExport'; cut.className = 'btn sm ghost'; cut.download = code + '_下料图DXF.zip';
      cut.href = '/d/' + encodeURIComponent(code) + '/' + encodeURIComponent(cut.download) + rev;
      cut.textContent = '下料 DXF'; cut.title = '下载本批 ' + b.cutRelease.count + ' 张 1:1 下料图';
      all.parentElement.style.flexWrap = 'wrap';
      all.parentElement.querySelector('small').style.minWidth = '96px';
      all.before(cut);
    }
    if (b.cadSet) {
      const all = $('#allx'), a = document.createElement('a');
      const rev = '?v=' + encodeURIComponent(b.cadSet.revision);
      a.id='cadSetDownload'; a.className='btn sm ghost'; a.download=code+'_制图CAD.zip';
      a.href='/d/'+encodeURIComponent(code)+'/'+encodeURIComponent(a.download)+rev;
      a.textContent='标注 DXF'; a.title='生产 PDF 对应的 '+b.cadSet.count+' 张 1:1 制图 CAD，严禁用于切割';
      if (!b.cutRelease) all.href=all.href.split('?')[0]+rev;
      all.parentElement.style.flexWrap='wrap';
      all.before(a);
      if (b.cadSet.archiveParts) {
        all.removeAttribute('download');
        all.href = '#';
        all.onclick = async ev => {
          ev.preventDefault();
          try {
            const {downloadArchive} = await import('/rk2/archive.js');
            await downloadArchive(all,code);
          } catch (err) { alert('下载未完成，请重试。' + err.message); }
        };
      }
    }
    { const tb = $('.tb3'), v3 = $('.v3'); if (tb && v3) new ResizeObserver(() => v3.style.setProperty('--tbh', tb.offsetHeight + 'px')).observe(tb); }   // 工具栏折行时提示文字跟着下移，不压按钮
    if (window.RKC3D) RKC3D.has(code).then((h) => { ws.c3d = h; if (h && S.ws === ws && ws.node) docs(); });   // 有客户三维 → 多一个标签页
    site(code).toolbar?.({ b, code, ws, $, select });
    if (b.mountedTraining) {
      const button=document.createElement('a');button.id='nativeFiles';button.className='btn sm';button.target='_blank';button.textContent='工厂资料与原生模型 ↗';button.href='/d/'+code+'/records';
      $('.tb3').prepend(button);
      site(code).mountTools?.({ b, code, ws, S, $, button });
      const pack=$('#allx');pack.href='/d/'+code+'/records';pack.removeAttribute('download');pack.title='客户资料、工厂原档、合订图及训练对照清单';
      pack.onclick = async ev => {
        ev.preventDefault();
        try {
          const {downloadArchive} = await import('/rk2/archive.js');
          await downloadArchive(pack, code);
        } catch (e) { alert('下载未完成，请重试。' + e.message); }
      };
      $('#pdfx').title='客户及工厂图纸合订本 · A3 缩放阅读，不按纸面量取尺寸';
    }
    if (b.a3Print) {
      const a=$('#pdfx'); a.href='/d/'+encodeURIComponent(code)+'/'+encodeURIComponent(code+'_生产制图.pdf')+'?rev='+encodeURIComponent(b.fabRev);
      a.target='_blank';a.textContent='A3 图纸';a.title='生产图合订本（A3），客户原图在原图页与一键导出包内';
    }
    ws.V = RK3D($('.cv')); const m = await model(code); ws.V.setGeo(m.geo, m.mesh, m.ins.frontAxis);
    if (m.ins.bottomView) {
      const bt=document.createElement('button');bt.dataset.v='bottom';bt.textContent='底视';bt.title='查看底座紧固件';
      $('.tb3 [data-v="side"]').after(bt);
    } ws.m = m; await RKOV.list(code);
    ws.prov = {}; ws.fixes = []; try { const [pv, fx] = await Promise.all([RKAG.api('/prov?code=' + code), RKAG.api('/fixes?code=' + code)]); ws.prov = pv.prov || {}; ws.fixes = fx.fixes || []; } catch (e) { console.warn('AG 服务', e); }
    $('.tb', ws.el.tree).onclick = (e) => { const r = e.target.closest('.tr'); if (!r) return; if (e.target.classList.contains('cx')) { const p = r.dataset.p; ws.open.has(p) ? ws.open.delete(p) : ws.open.add(p); drawTree(); return; } $('.ws').classList.remove('topen'); location.hash = `#/n/${code}/${r.dataset.p}`; };
    if (window.RKAG && RKAG.can('import_project') && window.RKAUX && RKAUX.checkProject) {
      const check = document.createElement('button');
      check.className = 'btn sm ghost'; check.id = 'checkProject'; check.textContent = '检查项目资料';
      check.style.cssText = 'margin:4px 10px;flex-shrink:0';
      check.onclick = () => RKAUX.checkProject(code);
      $('.th', ws.el.tree).after(check);
    }
    $('#hstd').onchange = drawTree; $('#xall').onclick = () => { if (ws.open.size > 30) ws.open = new Set(['']); else b.order.forEach((o) => o.kids && ws.open.add(o.p)); drawTree(); };
    $('.tb3').onclick = (e) => { const v = e.target.dataset.v; if (v) ws.V.view(v); };
    $('#ex').oninput = (e) => ws.V.explode(e.target.value / 100, $('#exm').value, ws.node.p ? ws.node.p.split('.').length : 0);
    $('#exm').onchange = () => $('#ex').oninput({ target: $('#ex') });
    $('#clr').onchange = () => paint(); $('#bstd').onchange = () => paint(); $('#fs3').onclick = () => $('.split').classList.toggle('big3');
    $('#share3').onclick = (e) => window.RKModelShare.start(e.currentTarget, ws);
    $('#exp3').onclick = (e) => RKEXP.menu(e.currentTarget, () => ({ V: ws.V, book: b, node: ws.node, code, occ: ws.occ }));
    $('#imp3').onclick = () => { const o = ws.node; if (!o.g || o.kids && o.kids.some((k) => k.g)) return alert('「导入替换」是给单个零件用的：请先在左边 BOM 里点选要替换的零件（三维里能看到它的那种），再点这个按钮。\n\n支持 STEP / IGES / STL / OBJ / GLB，单位 mm。'); $('#impf').value = ''; $('#impf').click(); };
    $('#impf').onchange = async (e) => { const f = e.target.files[0]; if (!f) return; const o = ws.node; const t = toast('正在上传并转换「' + f.name + '」…'); try { await RKOV.upload(code, o.p, f); t.remove(); adjust(); } catch (er) { t.remove(); alert('导入失败：' + er.message); } };

    const cv = $('.cv'); let down = null;
    cv.addEventListener('pointerdown', (e) => (down = [e.clientX, e.clientY]));
    cv.addEventListener('pointerup', (e) => { if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4) select(ws.V.pick(e)); });
    cv.addEventListener('dblclick', (e) => { const it = ws.V.pick(e); if (it) enter(it); });
    cv.addEventListener('pointermove', (e) => { if (e.buttons) { $('.tip').style.display = 'none'; return; } const it = ws.V.pick(e); const t = $('.tip'); if (!it) { t.style.display = 'none'; return; } const c = childOf(it); const r = cv.getBoundingClientRect(); t.innerHTML = `<b>${c.p}</b> ${esc(c.no || dno(c))} ${esc(c.n)}${c.q > 1 ? ' ×' + fmt(c.q) : ''}`; t.style.left = e.clientX - r.left + 14 + 'px'; t.style.top = e.clientY - r.top + 10 + 'px'; t.style.display = 'block'; });
    cv.addEventListener('pointerleave', () => ($('.tip').style.display = 'none'));
    if (!S.hvKey) { S.hvKey = 1; document.addEventListener('keydown', hvKey); }
  }
  // H：隐藏当前选中的件（可连按，一件件隐藏）；V：全部重新显示
  function hvKey(e) {
    const ws = S.ws; if (!ws || !ws.V || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
    const k = e.key.toLowerCase(); if (k !== 'h' && k !== 'v') return;
    let n = 0;
    if (k === 'h') { if (!ws.selPred) return; n = ws.V.hide(ws.V.items().filter(ws.selPred)); select(null); }
    else { ws.V.unhideAll(); select(null); }
    const h = $('.hidn'); if (h) h.textContent = n ? `　（已隐藏 ${n} 件，按 V 全部显示）` : '';
    e.preventDefault();
  }
  // 零件是谁建的（帮手/模型）：方便对比不同模型的建模质量
  function byTag(o) { const v = S.ws && S.ws.prov && S.ws.prov[o.p]; if (!v || o.kids) return ''; return `<i class="hby" title="${esc((v.model ? v.model + ' · ' : '') + (v.src || '') + ' ' + (v.ts || ''))}">${esc(v.by)}</i>`; }
  function drawTree() {
    const ws = S.ws, b = S.books[ws.code], hs = $('#hstd').checked; const out = [];
    (function rec(o) {
      if (hs && (o.k === 'standard' || o.c === 'std')) return;
      const [kn, kc] = KIND(o); const has = o.kids && o.kids.length; const op = ws.open.has(o.p);
      const located = site(ws.code).longNames && o.base519 && o.n.includes(' · ');
      const label = located ? esc(o.n.split(' · ')[0])+'<span class="location">'+esc(o.n.split(' · ')[1])+'</span>' : esc(o.n);
      out.push(`<div class="tr ${kc}${o.p === (ws.node && ws.node.p) ? ' on' : ''}" data-p="${o.p}" style="--d:${o.dep}"><span class="sn"><i class="cx">${has ? (op ? '▾' : '▸') : ''}</i>${o.p || '总'}</span><span class="nm" ${(o.plateLabel || site(ws.code).longNames)?'style="padding-left:2px;white-space:normal;overflow-wrap:anywhere;font-size:12px;line-height:1.5"':''} title="${esc(o.n + ' ' + (o.en || ''))}"><i class="dot"></i>${label}${o.dw ? '<i class="hdw" title="有原图">图</i>' : ''}${RKOV.active(ws.code, o.p) ? '<i class="hov" title="三维已换成人工模型">人工</i>' : ''}${o.fix ? `<i class="hfx" title="${esc('明细表已按图纸修正：' + o.fix.map((f) => f[1] + ' → ' + f[2] + '（' + f[3] + '）').join('；'))}">改</i>` : ''}${byTag(o)}</span><span class="no">${esc(o.no || '')}</span><span class="qt">${fmt(o.q)}</span></div>`);
      if (has && op) o.kids.forEach(rec);
    })(b.tree);
    $('.tb', ws.el.tree).innerHTML = out.join('');
  }
  // 当前节点下：实例属于哪个直接子项
  function childOf(it) {
    const ws = S.ws, o = ws.node, b = S.books[ws.code]; const seg = it.p.split('.'); const n = o.p ? o.p.split('.').length : 0;
    if (o.p && !(it.p === o.p || it.p.startsWith(o.p + '.'))) return b.by[it.p] || o;
    return b.by[seg.slice(0, n + 1).join('.')] || b.by[it.p] || o;
  }
  function occOf(it, p) { const e = it.o ? it.o.split('|') : []; const i = e.findIndex((x) => x.split('#')[0] === p); return i >= 0 ? e.slice(0, i + 1).join('|') : ''; }
  async function show3d() {
    const ws = S.ws, o = ws.node, m = ws.m, V = ws.V; let list = [], note = ''; ws.frame = 'inst'; edEnd(true);
    $('.card3').style.display = 'none'; $('#ex').value = 0;
    if (!o.p) list = m.ins.list;
    else {
      const has = m.ins.list.filter((it) => it.p === o.p || it.p.startsWith(o.p + '.'));
      const lq = !has.length && (m.ins.loc?.[o.p]?.length ? o.p : Object.keys(m.ins.loc || {}).find((q) => o.p === q || o.p.startsWith(q + '.')));
      if (lq) { list = m.ins.loc[lq].filter((it) => it.p === o.p || it.p.startsWith(o.p + '.')); note = '整机装配里还没摆这个部件，这里按它自己的装配图显示'; ws.frame = 'loc:' + lq; }
      else if (has.length) {
        let pre = ws.occ; if (!pre || !has.some((it) => it.o.startsWith(pre))) pre = occOf(has[0], o.p) || '';
        list = pre ? has.filter((it) => it.o === pre || it.o.startsWith(pre + '|')) : has;
        if (!list.length) list = has;
        ws.occ = pre;
      } else if (o.g) list = [{ k: o.pn, p: o.p, o: '', t: [0, 0, 0], r: [0, 0, 0] }];
      else if (o.kids) { let x = 0; for (const k of S.books[ws.code].order.filter((q) => q.g && q.p.startsWith(o.p + '.'))) { list.push({ k: k.pn, p: k.p, o: '', t: [x, 0, 0], r: [0, 0, 0] }); x += geoW(m.geo[k.pn]) + 150; } if (list.length) note = '该部件还没有按图装配，零件先平铺展示'; }
    }
    const picked = site(ws.code).pick?.({ o, list, m, ws, $ }) || {};
    if (picked.list) list = picked.list;
    const reference = $('#standardStep');
    reference.hidden = !(o.libId && list.length && m.geo[list[0].k]?.[0]?.referenceOnly);
    reference.onclick = () => RKEXP.run('step', {
      V, book: S.books[ws.code], node: o, code: ws.code, occ: ws.occ
    }).catch(e => alert('标准件下载失败，' + e.message));
    const transit = $('#transportParts');
    const temporary = (m.ins.transport || []).filter(a => !o.p || a[1].startsWith(o.p + '.'));
    transit.hidden = !temporary.length;
    if (transit.dataset.path !== o.p) {
      transit.dataset.path = o.p;
      transit.dataset.active = '';
    }
    const includeTemporary = temporary.length && transit.dataset.active === '1';
    transit.textContent = includeTemporary ? '隐藏运输件' : '显示运输件';
    transit.setAttribute('aria-pressed', String(!!includeTemporary));
    transit.onclick = () => { transit.dataset.active = includeTemporary ? '' : '1'; show3d(); };
    if (includeTemporary) {
      list = list.concat(temporary.map(([k, p, o, t, r]) => ({ k, p, o, t, r })));
    }
    $('#share3').disabled = true;
    $('#share3').textContent = '分享';
    const n = V.show(list);
    $('#exp3').disabled = !n;
    ws.selPred = null; if ($('.hidn')) $('.hidn').textContent = ''; applyFixes();
    for (const it of V.items()) if (RKOV.active(ws.code, it.p)) { try { V.setOv(it, await RKOV.mesh(ws.code, it.p), new THREE.Matrix4().fromArray((await RKOV.list(ws.code)).by[it.p].xf)); } catch (e) { console.warn('人工模型读取失败', it.p, e); } }
    if (S.ws===ws && ws.node===o && $('#share3')) $('#share3').disabled=!n;
    const showFocus=()=>{V.view(site(ws.code).viewpoint?.(o,picked)||'iso');if(picked.focus)V.focus(V.items().filter(x=>x.k===picked.focus).map(x=>x.obj))};
    showFocus(); paint(); ovBar();
    if(S.books[ws.code].mountedTraining)requestAnimationFrame(()=>{if(S.ws===ws&&ws.node===o)showFocus()});
    const msg = $('.msg3');
    if (S.books[ws.code].mountedTraining) {
      $('#nativeFiles').href='/d/'+ws.code+'/records?p='+encodeURIComponent(o.p);
      const own=site(ws.code).note?.({ o, ws, picked, $, $$ }); if(own!=null)note=own;
    }
    if(!n && o.nonModel){msg.textContent=o.nonModel;msg.style.display='flex'} else if (!n) { msg.innerHTML = o.k === 'standard' || o.c === 'std' ? '标准件：这一项还没配外形模型' : o.k === 'purchased' || o.c === 'buy' ? '外购件：这一项还没建外形模型' : '这一项还没有三维实体'; msg.style.display = 'flex'; }
    else if (includeTemporary || (o.localNote && ws.frame.startsWith('loc:'))) {
      msg.textContent = includeTemporary ? '运输状态 · 含 ' + temporary.length + ' 件运输固定件，运行前拆除' : o.localNote;
      msg.style.display = 'block'; msg.className = 'msg3 warn';
    }
    else if (note || o.tray || o.up) { msg.innerHTML = `<span>${esc(note || (o.tray ? '该部件没有装配图数据，子部件按顺序陈列' : '部分零件未按图装配：' + 'BOM 中可查'))}</span>`; msg.style.display = 'block'; msg.className = 'msg3 warn'; }
    else msg.style.display = 'none';
    if (!n && !o.nonModel && S.books[ws.code].mountedTraining) msg.textContent='该位置缺少已核实的装配实例，请查工厂资料';
    if (n) msg.className = msg.className.includes('warn') ? 'msg3 warn' : 'msg3'; else msg.className = 'msg3';
  }
  const geoW = (g) => { let a = 1e9, b = -1e9; (g || []).forEach((s) => (s.profile || []).forEach((q) => { a = Math.min(a, q[0] + (s.pos || [0])[0]); b = Math.max(b, q[0] + (s.pos || [0])[0]); })); return b > a ? b - a : 100; };
  async function paint(sel) {
    const ws = S.ws, b = S.books[ws.code], mode = $('#clr').value; const lg = $('.lg3'); let fn = null, legend = '';
    if (mode === 'part') { const idx = {}; ws.node.kids && ws.node.kids.forEach((k, i) => (idx[k.p] = PAL[i % PAL.length])); fn = (it) => { const o0 = b.by[it.p]; const own=site(ws.code).color?.(it); if(own!=null) return own; if (o0 && o0.col != null) return o0.col; const c = childOf(it); return idx[c.p] != null ? idx[c.p] : null; }; }
    else if (mode === 'trade') { fn = (it) => { const o = b.by[it.p]; const rt = (o && o.rt) || []; const t = ['WELD', 'LASER', 'FLAME', 'PLASMA', 'TUBE', 'SAW', 'TURN', 'MILL', 'BEND', 'DRILL', 'TAP', 'OUTS', 'PURCH'].find((c) => rt.includes(c)); return t ? TRC[t] : 0x9aa3b0; }; legend = ['LASER', 'FLAME', 'SAW', 'TURN', 'DRILL', 'BEND', 'WELD', 'PURCH'].map((c) => `<i style="background:#${TRC[c].toString(16).padStart(6, '0')}"></i>${trn(c)}`).join(''); }
    else if (mode === 'prog') { const pg = await progress(ws.code); const col = (f) => f == null ? 0x6b7480 : f <= 0 ? 0x8a2d2d : f >= 0.999 ? 0x3fbf5a : f < 0.5 ? 0x2d6a9f : 0xd9b21f; fn = (it) => { const o = b.by[it.p]; const x = o && o.pn && pg.by[o.pn]; return col(x ? x.frac : null); }; legend = pg.ok ? '<i style="background:#8a2d2d"></i>未开始<i style="background:#2d6a9f"></i>进行中<i style="background:#d9b21f"></i>过半<i style="background:#3fbf5a"></i>完成' : '读不到进度数据'; }
    if (mode === 'part' && b.mountedTraining) legend=''; else if (mode === 'part' && b.legend) legend = b.legend.map((x) => `<i style="background:#${(+x[0]).toString(16).padStart(6, '0')}"></i>${esc(x[1])}`).join('');
    else if (mode === 'part' && ws.node.kids) { const ks = ws.node.kids.filter((k) => ws.V.items().some((it) => childOf(it) === k)); legend = ks.slice(0, 8).map((k) => `<i style="background:#${(PAL[ws.node.kids.indexOf(k) % PAL.length]).toString(16).padStart(6, '0')}"></i>${k.p} ${esc(k.n)}`).join('') + (ks.length > 8 ? `　… 共 ${ks.length} 项` : ''); }
    lg.innerHTML = legend; lg.style.display = legend ? 'block' : 'none';
    if ($('#bstd') && $('#bstd').dataset.pj !== ws.code) { $('#bstd').dataset.pj = ws.code; $('#bstd').value = b.bstd || 'semi'; [...$('#bstd').options].forEach((op, i) => (op.textContent = (b.bstdL || ['标准件和外购件半透明', '标准件和外购件实体', '隐藏标准件和外购件'])[i])); }   // 项目可设默认显示方式（book.bstd，如给客户展示的 HT778 用实体）
    const bs = $('#bstd') ? $('#bstd').value : 'semi', isB = (it) => { const o = b.by[it.p]; return !!o && (o.c === 'buy' || o.c === 'std' || o.k === 'purchased' || o.k === 'standard'); };
    ws.V.paint((it) => sel && sel(it) ? 'hl' : fn ? fn(it) : null, (it) => { const o = b.by[it.p]; if (isB(it) && b.bstd === 'semi') return bs === 'solid' ? null : bs; if (o && o.op != null) return bs === 'solid' ? null : bs === 'hide' ? (o.op < 1 ? 'hide' : null) : o.op; return bs !== 'solid' && isB(it) ? bs : null; });   // 节点 op：项目自定透明度（MQ1600 外壳/参考设备）
  }
  const toast = (t) => { const d = document.createElement('div'); d.className = 'toast'; d.textContent = t; document.body.appendChild(d); return d; };
  function ovBar() {
    const ws = S.ws, o = ws.node, bar = $('.ovbar');
    RKOV.list(ws.code).then((L) => { const x = L.by[o.p]; if (!x || !x.xf) { bar.style.display = 'none'; return; }
      bar.innerHTML = `<span>三维已换成人工模型：<b>${esc(x.name)}</b>（${esc(x.by || '')} ${new Date(x.ts * 1000).toLocaleDateString('zh-CN')}）</span><button data-a="adj">调整方向</button><button data-a="del">恢复 AI 模型</button>`; bar.style.display = 'flex';
      bar.onclick = async (e) => { const a = e.target.dataset.a; if (a === 'adj') adjust(); if (a === 'del' && confirm('确定删除人工模型、恢复系统自动生成的模型？')) { await RKOV.remove(ws.code, o.p); drawTree(); show3d(); } }; });
  }
  async function adjust() {
    const ws = S.ws, o = ws.node, V = ws.V, L = await RKOV.list(ws.code); const x = L.by[o.p]; if (!x) return;
    const g = await RKOV.mesh(ws.code, o.p); V.show([{ k: o.pn, p: o.p, o: '', t: [0, 0, 0], r: [0, 0, 0] }]); const it = V.items()[0]; const ai = V.partBox(o.pn);
    let f = x.xf ? { M: new THREE.Matrix4().fromArray(x.xf) } : RKOV.fit(g, ai); let rot = f.rot || new THREE.Matrix4().extractRotation(f.M);
    const apply = () => { V.setOv(it, g, f.M, true); V.view('iso'); }; apply();
    const bar = $('.ovbar'); const so = g.boundingBox.getSize(new THREE.Vector3()), sa = ai.getSize(new THREE.Vector3());
    bar.innerHTML = `<span>对齐人工模型（橙色）和原模型（灰色半透明）：导入件外形 ${Math.round(so.x)}×${Math.round(so.y)}×${Math.round(so.z)}，原模型 ${Math.round(sa.x)}×${Math.round(sa.y)}×${Math.round(sa.z)} mm</span><button data-r="x">绕X转90°</button><button data-r="y">绕Y转90°</button><button data-r="z">绕Z转90°</button><button data-a="ok" class="hot">确认替换</button><button data-a="no">放弃</button>`; bar.style.display = 'flex';
    bar.onclick = async (e) => {
      const r = e.target.dataset.r, a = e.target.dataset.a;
      if (r) { const d = new THREE.Matrix4()[{ x: 'makeRotationX', y: 'makeRotationY', z: 'makeRotationZ' }[r]](Math.PI / 2); rot = d.multiply(rot); f = RKOV.fit(g, ai, rot); apply(); }
      if (a === 'ok') { await RKOV.saveXf(ws.code, o.p, f.M); drawTree(); show3d(); }
      if (a === 'no') { if (!x.xf) await RKOV.remove(ws.code, o.p); show3d(); }
    };
  }
  function select(it) {
    const ws = S.ws, card = $('.card3'); $$('.tr.pk', ws.el.tree).forEach((r) => r.classList.remove('pk'));
    if ($('#share3')) $('#share3').textContent=it?'分享选中':'分享';
    if (!it) { ws.selPred = null; card.style.display = 'none'; paint(); return; }
    const c = childOf(it); const pre = occOf(it, c.p);
    ws.selPred = (x) => childOf(x) === c && (!pre || x.o === pre || x.o.startsWith(pre + '|'));
    paint(ws.selPred);
    const [kn, kc] = KIND(c);
    card.innerHTML = `<div><span class="kd ${kc}">${kn}</span> <b>${c.p}</b> ${esc(c.no || dno(c))}</div><div class="cn">${esc(c.n)}</div><div class="cm">每台 ${fmt(c.q)} ${c.material ? '· ' + esc(c.material) : ''} ${c.uw ? '· ' + fmt(c.uw) + 'kg' : ''}</div>${c !== ws.node ? `<a class="btn sm" href="#/n/${ws.code}/${c.p}${pre ? '?o=' + encodeURIComponent(pre) : ''}">进入详情 ›</a>` : ''}${window.RKAG && RKAG.can('edit_model') ? ' <button class="btn sm ghost" id="edgo" title="在总成里移动/旋转/镜像这个件，修正装配位置；修正会记进知识库让 AI 学习">✎ 调整位置</button>' : ''}`;
    const eg = $('#edgo'); if (eg) eg.onclick = () => edStart(c, pre);
    card.style.display = 'block'; const r = $(`.tr[data-p="${c.p}"]`, ws.el.tree); if (r) { r.classList.add('pk'); r.scrollIntoView({ block: 'nearest' }); }
  }
  function enter(it) { const ws = S.ws; const c = childOf(it); if (c === ws.node) return; const pre = occOf(it, c.p); location.hash = `#/n/${ws.code}/${c.p}${pre ? '?o=' + encodeURIComponent(pre) : ''}`; }
  // ---------- 三维人工微调：在总成里移动/旋转/镜像，修正装配位置；保存后每次显示都套上，并记进知识库让 AI 学 ----------
  const fixHit = (fx, it) => (it.p === fx.target || it.p.startsWith(fx.target + '.')) && (!fx.occ || it.o === fx.occ || (it.o || '').startsWith(fx.occ + '|'));
  function applyFixes() {
    const ws = S.ws; let n = 0, na = 0, nag = 0;
    for (const fx of ws.fixes || []) {
      if ((fx.frame || 'inst') !== ws.frame) continue; const sel = ws.V.items().filter((it) => fixHit(fx, it)); if (!sel.length) continue;
      if (fx.by === 'AG') { nag++; if (S.hideAG) continue; na++; } else n++;
      ws.V.xform(sel, new THREE.Matrix4().fromArray(fx.M));
    }
    if (n + na) ws.V.rebase();
    let fb = $('.fxinfo'); if (!fb) { fb = document.createElement('div'); fb.className = 'fxinfo'; $('.v3').appendChild(fb); }
    fb.style.display = n + nag ? 'block' : 'none';
    fb.innerHTML = (n ? `已套用 ${n} 处人工修正 ` : '') + (nag ? `AG 装配核对 ${nag} 处：<b class="agtg">${S.hideAG ? '原样' : 'AG 修正'}</b> <button class="btn sm ghost agsw">${S.hideAG ? '看 AG 修正' : '看原样'}</button> ` : '') + '<a>查看</a>';
    fb.querySelector('a').onclick = fixList;
    const sw = fb.querySelector('.agsw'); if (sw) sw.onclick = () => { S.hideAG = !S.hideAG; show3d(); };
  }
  function fixList() {
    const ws = S.ws; const L = (ws.fixes || []).filter((fx) => (fx.frame || 'inst') === ws.frame);
    const d = document.createElement('div'); d.className = 'mask'; d.innerHTML = `<div class="box wide"><h3>人工修正记录（${L.length}）</h3><table class="agt">${L.map((fx) => `<tr><td><b>${esc(fx.target)}</b> ${esc(fx.name || '')}<div class="sm">${esc(fx.desc || '')}${fx.note ? ' · ' + esc(fx.note) : ''}</div></td><td class="sm">${esc(fx.by || '')}<br>${new Date(fx.ts * 1000).toLocaleString('zh-CN')}</td><td>${RKAG.can('edit_model') ? `<a data-id="${fx.id}">撤销这条</a>` : ''}</td></tr>`).join('')}</table><div class="row"><span class="grow"></span><button class="btn sm" data-x>关闭</button></div></div>`;
    document.body.appendChild(d); d.querySelector('[data-x]').onclick = () => d.remove();
    d.onclick = async (e) => { const a = e.target.closest('[data-id]'); if (!a || !confirm('撤销这条修正？')) return; await RKAG.api('/fixes/del', { code: ws.code, id: a.dataset.id }); ws.fixes = ws.fixes.filter((x) => x.id !== a.dataset.id); d.remove(); show3d(); };
  }
  function edStart(c, pre) {
    const ws = S.ws; edEnd(true); const sel = ws.V.items().filter(ws.selPred); if (!sel.length) return;
    $('#ex').value = 0; ws.V.explode(0, 'all', 0);
    $('.card3').style.display = 'none';
    const ed = (ws.ed = { c, pre, sel, D: new THREE.Matrix4(), hist: [] });
    const bar = document.createElement('div'); bar.className = 'edbar'; $('.v3').appendChild(bar);
    bar.innerHTML = `<b>调整 ${esc(c.p)} ${esc(c.n)}${sel.length > 1 ? `（${sel.length} 件一起动）` : ''}</b>
      <span>移动 <input id="eds" type="number" value="10" min="0.1" step="any">mm <button data-m="x,-1">←左</button><button data-m="x,1">右→</button><button data-m="y,1">↑上</button><button data-m="y,-1">下↓</button><button data-m="z,1">前</button><button data-m="z,-1">后</button></span>
      <span>旋转 <input id="eda" type="number" value="90" step="any">° <button data-r="y">绕竖轴</button><button data-r="x">绕左右轴</button><button data-r="z">绕前后轴</button></span>
      <span>镜像 <button data-f="x">左右</button><button data-f="y">上下</button><button data-f="z">前后</button></span>
      <span><button data-a="undo">撤销</button><button data-a="reset">复位</button></span>
      <input id="edn" placeholder="为什么这样改（写给 AI 学，可不填）" style="flex:1;min-width:160px"><button data-a="save" class="hot">保存修正</button><button data-a="cancel">取消</button>`;
    const step = (M) => { ws.V.xform(sel, M); ed.D.premultiply(M); ed.hist.push(M); };
    const piv = () => ws.V.boxOf(sel).getCenter(new THREE.Vector3());
    const about = (M) => { const c0 = piv(); return new THREE.Matrix4().makeTranslation(c0.x, c0.y, c0.z).multiply(M).multiply(new THREE.Matrix4().makeTranslation(-c0.x, -c0.y, -c0.z)); };
    bar.onclick = async (e) => {
      const b = e.target.closest('button'); if (!b) return; const ds = b.dataset;
      if (ds.m) { const [ax, sg] = ds.m.split(','); const v = (+$('#eds').value || 10) * +sg; step(new THREE.Matrix4().makeTranslation(ax === 'x' ? v : 0, ax === 'y' ? v : 0, ax === 'z' ? v : 0)); }
      if (ds.r) { const a = (+$('#eda').value || 90) * Math.PI / 180; step(about(new THREE.Matrix4()[{ x: 'makeRotationX', y: 'makeRotationY', z: 'makeRotationZ' }[ds.r]](a))); }
      if (ds.f) step(about(new THREE.Matrix4().makeScale(ds.f === 'x' ? -1 : 1, ds.f === 'y' ? -1 : 1, ds.f === 'z' ? -1 : 1)));
      if (ds.a === 'undo' && ed.hist.length) { const M = ed.hist.pop(); const I = M.clone().invert(); ws.V.xform(sel, I); ed.D.premultiply(I); }
      if (ds.a === 'reset') { ws.V.xform(sel, ed.D.clone().invert()); ed.D.identity(); ed.hist = []; }
      if (ds.a === 'cancel') edEnd();
      if (ds.a === 'save') {
        if (!ed.hist.length) return edEnd();
        try {
          const { fix } = await RKAG.api('/fixes', { code: ws.code, target: c.p, occ: pre || '', frame: ws.frame, view: ws.node.p, M: ed.D.elements, name: c.n, no: c.no || dno(c), note: $('#edn').value, n: sel.length });
          ws.fixes.push(fix); ws.ed = null; bar.remove(); ws.V.rebase(); applyFixes(); RKAG.toast('已保存：' + fix.desc + '（已记进知识库学习素材）', 4000);
        } catch (er) { alert('保存失败：' + er.message); }
      }
    };
  }
  function edEnd(silent) {
    const ws = S.ws; if (!ws) return; const b = $('.edbar'); if (b) b.remove();
    if (ws.ed) { if (ws.ed.hist.length && ws.V) { ws.V.xform(ws.ed.sel, ws.ed.D.clone().invert()); } ws.ed = null; }
  }
  // ---------- 文档区 ----------
  function docs() {
    const ws = S.ws, o = ws.node; const tabs = ['原图', '生产图纸', '工艺卡']; if (o.kids) tabs.push('明细'); tabs.push('建模说明'); if (ws.c3d) tabs.push('客户三维模型');
    if (!tabs.includes(ws.tab)) ws.tab = '原图';
    $('.tabs', ws.el.main).innerHTML = tabs.map((t) => `<a class="${t === ws.tab ? 'on' : ''}">${t}</a>`).join('') + `<span class="grow"></span><button class="btn sm ghost" id="dfull">全屏</button>`;
    $('.tabs', ws.el.main).onclick = (e) => { const a = e.target.closest('a'); if (a) { ws.tab = a.textContent; docs(); } };
    if (ws.tab === '客户三维模型') { $('#dfull').style.display = 'none'; return RKC3D.render($('.dbody', ws.el.main), o, ctx()); }
    $('#dfull').onclick = () => RKDOC.overlay(ws.tab, o, ctx());
    RKDOC.render($('.dbody', ws.el.main), ws.tab, o, ctx());
  }
  const ctx = () => ({ code: S.ws.code, book: S.books[S.ws.code], V: S.ws.V, ws: S.ws, show3d });
  // ---------- 路由 ----------
  async function route() {
    const routeHash = location.hash; const [h, qs] = routeHash.slice(1).split('?'); const seg = h.split('/').filter((x, i) => i > 0); const prm = new URLSearchParams(qs || '');
    let [r, code, ...rest] = seg; if (!r) { r = 'home'; }
    if (window.RKInspection && !RKInspection.leave(routeHash)) return;
    const inspectionPart = r === 'inspection' && S.ws?.code === code ? S.ws.node?.p : undefined;
    if (window.RKViewer?.close() === false) return;
    if (r === 's') return searchPage(decodeURIComponent(code || ''));
    if (!S.projects.some((p) => p.code === code)) code = S.code || S.projects[0].code;
    if (memberTabs.some(([key]) => key === r)) {
      let enabled = false;
      try { enabled = (await J('/api/me')).user?.member_tools === true; } catch (_) {}
      if (location.hash !== routeHash) return;
      showMemberTabs(enabled);
      if (!enabled) {
        location.replace('#/' + (r === 'stock' ? 'buy' : 'cls') + '/' + code + '/');
        return;
      }
    }
    RKISS.badge(code); S.code = code; { const p = S.projects.find((x) => x.code === code); $('#pjc').textContent = code; $('#pjn').textContent = p.short || p.name; } $$('#nv a[data-r]').forEach((a) => a.classList.toggle('on', a.dataset.r === r));
    try {
      if (r === 'n') return await workspace(code, rest.join('/'), prm.get('o'), prm.get('tab'));
      S.ws && S.ws.V && S.ws.V.dispose(); S.ws = null; const b = ['home', 'set', 'lib', 'viewer'].includes(r) ? null : ['cls','buy'].includes(r) ? { code } : await book(code);
      if (location.hash !== routeHash) return;
      if (r === 'viewer') return RKViewer.mount($('#mn'));
      if (r === 'inspection') return RKInspection.mount($('#mn'),b,prm.get('part') ?? inspectionPart);
      if (r === 'cls') return RKCLS.cls($('#mn'), b, rest[0] ? decodeURIComponent(rest[0]) : '');
      if (r === 'buy') return RKMAT.buy($('#mn'), b);
      if (r === 'stock') return RKMAT.stockPage($('#mn'), b);
      if (r === 'equip') return RKAUX.equipPage($('#mn'), b);
      if (r === 'iss') return RKISS.page($('#mn'), b);
      if (r === 'ship') {
        if (!window.RKSHIP) await import('/rk2/ship.js?v=4205p01');
        if (location.hash === routeHash) return RKSHIP.page($('#mn'), code, rest[0]);
        return;
      }
      if (r === 'prog') return RKCLS.prog($('#mn'), b, await progress(code, true));
      if (r === 'home') return RKAG.home($('#mn'), code);
      if (r === 'set') return RKAG.settings($('#mn'), rest[0]);
      if (r === 'lib') return RKAG.lib($('#mn'), rest[0]);
    } catch (e) { console.error(e); $('#mn').innerHTML = `<div class="page"><div class="em">出错了：${esc(e.message)}</div></div>`; }
  }
  addEventListener('hashchange', route);
  (async function start() {
    [S.projects] = await Promise.all([J('/d/index.json'), loadSite()]); shell(); if (S.siteFailed) document.body.insertAdjacentHTML('afterbegin', '<div class="pwarn">专用工艺提示没有载入，请刷新页面。刷新前不要导出下料图。</div>'); if (window.RKAG) await RKAG.init();
    showMemberTabs(window.RKAG?.me?.()?.member_tools); route();
    // 局域网/外网访问 = 只读访客：右上角给登录入口
    try { const me = await (await fetch('/api/me', { cache: 'no-store' })).json(); const u = me.user || {};
      const sb = document.querySelector('#hd input, header input'); const box = document.createElement('a'); box.style.cssText = 'margin-left:10px;color:#cbd5e1;cursor:pointer;font-size:13px;white-space:nowrap';
      box.textContent = u.username === 'lan' ? '只读访客 · 登录' : (u.name || u.username || ''); if (sb && sb.parentNode) sb.parentNode.appendChild(box);
      if (u.username === 'lan') box.onclick = async () => { const un = prompt('账号'); if (!un) return; const pw = prompt('密码'); if (!pw) return;
        const r = await fetch('/api/login', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ username: un, password: pw }) }); const j = await r.json().catch(() => ({}));
        if (!r.ok) return alert(j.error || '登录失败'); location.reload(); };
    } catch (e) {}
  })();
})();
