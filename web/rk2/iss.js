/* 问题清单：图纸/BOM 待确认 + 建模待完善 + 设计师提出；点「已解决」立即保存、立即刷新 */
(function () {
  const U = () => window.RKU; const C = {};
  async function load(code, force) {
    if (C[code] && !force) return C[code];
    const [stat, srv] = await Promise.all([fetch('/d/' + code + '/issues.json', { cache: 'no-cache' }).then((r) => r.ok ? r.json() : []).catch(() => []), fetch('/api/issues?code=' + code, { cache: 'no-store' }).then((r) => r.ok ? r.json() : { state: {}, custom: [] }).catch(() => ({ state: {}, custom: [], err: 1 }))]);
    const items = stat.concat(srv.custom.map((x) => ({ id: 'c' + x.id, type: '设计师提出', title: x.title, text: x.text, no: x.no, paths: x.path ? [x.path] : [], src: (x.by || '') + ' ' + new Date(x.ts * 1000).toLocaleDateString('zh-CN') })));
    items.forEach((it) => {it.st = srv.state[it.id] || { status: 'open' };it.paths=Array.isArray(it.paths)?it.paths:[];it.type=it.type||'待确认';});
    return (C[code] = { items, err: srv.err });
  }
  const openN = (c) => c.items.filter((x) => x.st.status !== 'done').length;
  async function badge(code) { const c = await load(code); const e = document.getElementById('issn'); if (e) e.textContent = openN(c) || ''; }
  async function setStatus(code, it, status, note) {
    const r = await fetch('/api/issues', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ code, id: it.id, status, note }) });
    const j = await r.json(); if (!r.ok) throw new Error(j.error || r.status); it.st = { status, note, by: j.by, ts: j.ts }; badge(code);
  }
  const TYPES = ['图纸/BOM待确认', '建模待完善', '设计师提出'];
  function card(code, it) {
    const { esc } = U(); const done = it.st.status === 'done';
    return `<div class="iss ${done ? 'done' : ''}" data-id="${esc(it.id)}"><div class="ih"><span class="ity t${TYPES.indexOf(it.type)}">${esc(it.type)}</span><b>${esc(it.title)}</b>${it.no ? `<span class="ino">${esc(it.no)}</span>` : ''}<span class="grow"></span>${done ? `<span class="ok">✓ 已解决 ${esc(it.st.by || '')} ${it.st.ts ? new Date(it.st.ts * 1000).toLocaleDateString('zh-CN') : ''}</span><button class="btn sm ghost" data-a="open">重新打开</button>` : `<button class="btn sm" data-a="done">已解决</button>`}</div>
      <div class="it">${esc(it.text)}</div>${it.st.note ? `<div class="inote">处理意见：${esc(it.st.note)}</div>` : ''}
      ${RKProof.card(code,it)}${done ? '' : RKTalk.card(it)}<div class="ip"><span class="isrc">${esc(it.src || '')}</span></div></div>`;
  }
  async function act(code, root, e, c, re) {
    const b = e.target.closest('[data-a]'); if (!b) return; const id = b.closest('.iss').dataset.id; const it = c.items.find((x) => x.id === id);
    try {
      if (b.dataset.a === 'done') { const note = prompt('处理意见（可不填，例如：按图纸为准 / 已改 BOM / 正确值是…）', '') ; if (note === null) return; await setStatus(code, it, 'done', note); }
      if (b.dataset.a === 'open') await setStatus(code, it, 'open', '');
      re();
    } catch (er) { alert('保存失败：' + er.message); }
  }
  let filt = { s: 'open', t: '' };
  async function page(main, b) {
    const { esc } = U(); const code = b.code; const c = await load(code, true);
    if(!location.hash.startsWith('#/iss/'+code))return;
    await RKProof.load(b,c.items);
    if(!location.hash.startsWith('#/iss/'+code))return;
    const types=[...new Set([...TYPES,...c.items.map(x=>x.type)])];
    if(!types.includes(filt.t))filt.t='';
    const sorted=L=>types.flatMap(t=>L.filter(x=>x.type===t));
    const draw = () => {
      const L = sorted(c.items.filter((x) => (filt.s === 'all' || (filt.s === 'open') === (x.st.status !== 'done')) && (!filt.t || x.type === filt.t)));
      const cnt = (t, s) => c.items.filter((x) => (!t || x.type === t) && (s === 'all' || (s === 'open') === (x.st.status !== 'done'))).length;
      main.innerHTML = `<div class="page evPage"><h2>问题清单<small>${esc(b.name)} · 点红圈图放大对照，点文件或三维查看原件。点问题标题连续审图。</small></h2>
        ${c.err ? '<div class="warn">状态服务读不到，只能看不能改</div>' : ''}
        <div class="kpis"><div><b class="red">${cnt('', 'open')}</b><span>未解决</span></div><div><b class="green">${cnt('', 'done')}</b><span>已解决</span></div>${types.map((t) => `<div><b>${cnt(t, 'open')}</b><span>${esc(t)}（未解决）</span></div>`).join('')}</div>
        <div class="tabs2"><a data-s="open" class="${filt.s === 'open' ? 'on' : ''}">未解决</a><a data-s="done" class="${filt.s === 'done' ? 'on' : ''}">已解决</a><a data-s="all" class="${filt.s === 'all' ? 'on' : ''}">全部</a><span style="width:14px"></span>${['', ...types].map((t) => `<a data-t="${esc(t)}" class="${filt.t === t ? 'on' : ''}">${esc(t || '全部类型')}</a>`).join('')}<span class="grow"></span><button class="btn sm" id="iadd">＋ 新增问题</button><button class="btn sm ghost" id="iprn">打印</button></div>
        <div id="ilist">${types.filter((t) => L.some((x) => x.type === t)).map((t) => `<h3 class="ig">${esc(t)}（${L.filter((x) => x.type === t).length}）</h3>` + L.filter((x) => x.type === t).map((x) => card(code, x)).join('')).join('') || '<div class="em">没有符合条件的问题。</div>'}</div><div id="dlg"></div></div>`;
      RKProof.bind(main,code,L); RKTalk.mount(main, code);
      main.querySelector('.tabs2').onclick = (e) => { const a = e.target.closest('a'); if (!a) return; if (a.dataset.s) filt.s = a.dataset.s; if (a.dataset.t != null) filt.t = a.dataset.t; draw(); };
      main.querySelector('#ilist').onclick = (e) => {
        if(e.target.closest('.ev,.tk'))return;
        if (e.target.closest('[data-a]')) return act(code, main, e, c, draw);
        const cd = e.target.closest('.iss'); if (!cd || e.target.closest('a')) { if (cd) review(b, L, cd.dataset.id, e.target.closest('a').textContent); return; }
        e.preventDefault(); review(b, L, cd.dataset.id);
      };
      main.querySelector('#iprn').onclick = () => RKProof.print(main.querySelector('#ilist'),b.name+' · 问题清单 · '+L.length+' 条');
      main.querySelector('#iadd').onclick = () => {
        const d = main.querySelector('#dlg'); d.innerHTML = `<div class="mask"><div class="box"><h3>新增问题</h3><label>BOM序号<input id="ap" placeholder="如 1.1.1.12（可不填）"></label><label>标题<input id="at" placeholder="一句话说清是什么问题"></label><label>说明<input id="ax" placeholder="哪里不对、正确应该是什么"></label><div class="row"><span class="grow"></span><button class="btn sm ghost" id="dx">取消</button><button class="btn sm" id="dok">保存</button></div></div></div>`;
        d.querySelector('#dx').onclick = () => (d.innerHTML = '');
        d.querySelector('#dok').onclick = async () => { const path = d.querySelector('#ap').value.trim(), title = d.querySelector('#at').value.trim(); if (!title) return alert('标题要填'); if (path && !b.by[path]) return alert('BOM 里没有序号 ' + path); const o = b.by[path]; const r = await fetch('/api/issues/add', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ code, path, no: o ? (o.no || o.dwr || '') : '', title, text: d.querySelector('#ax').value.trim() }) }); if (!r.ok) return alert('保存失败'); d.innerHTML = ''; Object.assign(c, await load(code, true)); await RKProof.load(b,c.items);filt={s:'open',t:''}; badge(code); draw(); };
      };
    };
    draw(); badge(code);
  }
  async function nodeList(el, code, p) {
    const c = await load(code); const L = c.items.filter((x) => x.paths.some((q) => q === p || q.startsWith(p ? p + '.' : '') || (p && p.startsWith(q + '.') && x.type !== '建模待完善')));
    if (!L.length) { el.innerHTML = ''; return; }
    if(L.some(it=>!it.proof))await RKProof.load(await RKU.book(code),L);
    const re = () => { el.innerHTML = `<h4 class="ig">相关问题（未解决 ${L.filter((x) => x.st.status !== 'done').length} / 共 ${L.length}）</h4>` + L.slice(0, 40).map((x) => card(code, x)).join(''); RKProof.bind(el,code,L); RKTalk.mount(el, code); };
    re(); el.onclick = (e) => act(code, el, e, c, re);
  }
  // ---------- 审图跳转：点问题 → BOM 对应位置；底部浮条 上一个/下一个/已解决/返回清单 ----------
  const tabFor = (it) => (it.type === '建模待完善' ? '建模说明' : '原图');
  function target(b, it, p) {                                           // 问题 → BOM 序号：优先问题里记的序号，其次按图号在 BOM 里找
    if (p != null) return p;
    if (it.paths && it.paths.length) return it.paths[0];
    const o = it.no && b.order.find((x) => x.no === it.no || x.dwr === it.no); return o ? o.p : null;
  }
  const RK = 'rkrev';
  const getRev = () => { try { return JSON.parse(sessionStorage.getItem(RK) || 'null'); } catch (e) { return null; } };
  const setRev = (v) => { try { v ? sessionStorage.setItem(RK, JSON.stringify(v)) : sessionStorage.removeItem(RK); } catch (e) {} };
  function review(b, L, id, p) {
    const list = L.map((x) => ({ id: x.id, p: target(b, x, x.id === id ? p : null), tab: tabFor(x), type: x.type, title: x.title, no: x.no || '' }));
    const i = list.findIndex((x) => x.id === id); if (i < 0) return;
    if (list[i].p == null) return alert('这个问题没有对应的 BOM 位置（整单性的问题），请在清单里直接处理。');
    setRev({ code: b.code, list, i }); go();
  }
  function go() {
    const r = getRev(); if (!r) return; const x = r.list[r.i];
    location.hash = `#/n/${r.code}/${x.p}?tab=${encodeURIComponent(x.tab)}`; bar();
  }
  function step(d) {
    const r = getRev(); if (!r) return; let i = r.i;
    do { i += d; } while (i >= 0 && i < r.list.length && r.list[i].p == null);
    if (i < 0 || i >= r.list.length) return; r.i = i; setRev(r); go();
  }
  async function bar() {
    let el = document.getElementById('revbar'); const r = getRev();
    const on = r && location.hash.startsWith('#/n/' + r.code + '/');
    if (!on) { if (el) el.remove(); return; }
    if (!el) { el = document.createElement('div'); el.id = 'revbar'; document.body.appendChild(el); el.onclick = onBar; }
    const { esc } = U(); const x = r.list[r.i]; const c = await load(r.code); const it = c.items.find((q) => q.id === x.id); const done = it && it.st.status === 'done';
    el.innerHTML = `<span class="rn">审图 ${r.i + 1}/${r.list.length}</span><span class="rt t${TYPES.indexOf(x.type)}">${esc(x.type)}</span><b title="${esc(it ? it.text : '')}">${esc(x.title)}</b>${x.no ? `<i>${esc(x.no)}</i>` : ''}<i>BOM ${esc(x.p || '总装')}</i>
      <button data-b="prev" ${r.i ? '' : 'disabled'}>‹ 上一个</button><button data-b="next" ${r.i < r.list.length - 1 ? '' : 'disabled'}>下一个 ›</button>
      ${done ? '<span class="ok">✓ 已解决</span>' : '<button data-b="done" class="g">✓ 已解决</button>'}<button data-b="list">返回清单</button><button data-b="x" title="关闭审图条">×</button>
      ${it && it.text ? `<div class="rx">${esc(it.text)}</div>` : ''}`;
  }
  async function onBar(e) {
    const b = e.target.closest('[data-b]'); if (!b) return; const r = getRev(); if (!r) return; const a = b.dataset.b;
    if (a === 'prev') step(-1); else if (a === 'next') step(1);
    else if (a === 'list') { location.hash = `#/iss/${r.code}/`; }
    else if (a === 'x') { setRev(null); bar(); }
    else if (a === 'done') {
      const c = await load(r.code); const it = c.items.find((q) => q.id === r.list[r.i].id); if (!it) return;
      const note = prompt('处理意见（可不填，例如：按图纸为准 / 已改 BOM / 正确值是…）', ''); if (note === null) return;
      try { await setStatus(r.code, it, 'done', note); } catch (er) { return alert('保存失败：' + er.message); }
      if (r.i < r.list.length - 1) step(1); else bar();
    }
  }
  addEventListener('hashchange', bar); setTimeout(bar, 800);
  addEventListener('keydown', (e) => { if (!getRev() || !document.getElementById('revbar') || /INPUT|TEXTAREA|SELECT/.test((e.target.tagName || ''))) return; if (e.altKey && e.key === 'ArrowRight') step(1); if (e.altKey && e.key === 'ArrowLeft') step(-1); });
  window.RKISS = { load, page, badge, nodeList };
})();
