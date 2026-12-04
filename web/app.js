// 容凯机械生产系统 v0.1 前端（原生 JS，无需构建）
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const k in attrs || {}) {
      const v = attrs[k];
      if (k === 'class') e.className = v; else if (k === 'html') e.innerHTML = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat(3)) { if (c == null || c === false) continue; e.append(c.nodeType ? c : document.createTextNode(c)); }
    return e;
  }
  let me = null, TRADES = [], timer = null;
  const app = $('#app');
  const ROLE = { admin: '管理员', manager: '厂长', boss: '老板', tech: '技术员', worker: '工人', screen: '大屏' };
  const fmtT = (ts) => { const d = new Date(ts * 1000 + 8 * 3600e3); return d.toISOString().slice(5, 16).replace('T', ' '); };
  const money = (n) => '¥' + (Math.round(n * 100) / 100).toFixed(2);

  async function api(path, o = {}) {
    const r = await fetch('/api' + path, { method: o.method || (o.body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json' }, body: o.body ? JSON.stringify(o.body) : undefined, credentials: 'same-origin' });
    const j = await r.json().catch(() => ({}));
    if (r.status === 401 && path !== '/login') { me = null; go('#/login'); throw new Error('请先登录'); }
    if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status);
    return j;
  }
  let toastT;
  function toast(msg, act) {
    const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
    if (act) t.append(h('button', { onclick: () => { t.style.display = 'none'; act.fn(); } }, act.label));
    clearTimeout(toastT); toastT = setTimeout(() => (t.style.display = 'none'), act ? 12000 : 3500);
  }
  const fail = (e) => toast('⚠ ' + (e.message || e));
  const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash; };
  function csv(headers, rows) { const q = (v) => '"' + String(v ?? '').replace(/"/g, '""') + '"'; return '﻿' + [headers, ...rows].map((r) => r.map(q).join(',')).join('\r\n'); }
  function download(name, text) { const a = h('a', { href: URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' })), download: name }); document.body.append(a); a.click(); a.remove(); }
  const tname = (c) => (TRADES.find((t) => t.code === c) || {}).name || c;
  const myTrades = () => (me.role === 'worker' ? me.trades : TRADES.map((t) => t.code));

  // ---------- 外框 ----------
  function shell(active, ...body) {
    const nav = [], more = [];
    const link = (hash, label, on) => h('a', { href: hash, class: on ? 'on' : '' }, label);
    const add = (hash, label) => nav.push(link(hash, label, location.hash.startsWith(hash)));
    const addMore = (hash, label) => more.push(link(hash, label, location.hash.startsWith(hash)));
    if (me.role === 'worker') { add('#/lists', '我的加工单'); if (me.trades.includes('LASER')) add('#/nest/LASER', '排版建议'); add('#/stats', '我的统计'); }
    else {
      // 常用的放顶栏，其余收进「更多」，按角色只给各自需要的
      const R = me.role; add('#/home', '首页');
      if (R === 'boss') { add('#/proj/CAB210', '请购/发货'); add('#/mz/CAB210', '生产对账'); add('#/drawings', '图纸'); add('#/stats', '月统计'); addMore('#/dash', '车间总览'); addMore('#/orig/CAB210', '原图'); addMore('#/projects', '项目'); }
      else if (R === 'tech') { add('#/drawings', '图纸'); add('#/orig/CAB210', '原图'); add('#/split/CAB210', '拆图状态'); add('#/jobs', '图纸/任务'); addMore('#/cls/CAB210', '分类/黑件'); addMore('#/mz/CAB210', '生产对账'); addMore('#/bom/GN', 'BOM'); addMore('#/laser', '激光'); addMore('#/dash', '车间总览'); addMore('#/projects', '项目'); }
      else { add('#/dash', '总览'); add('#/lists', '加工清单'); add('#/drawings', '图纸'); add('#/mz/CAB210', '生产对账'); add('#/cls/CAB210', '分类/外协'); addMore('#/list/PURCH', '采购件清单'); addMore('#/orig/CAB210', '原图'); addMore('#/bom/GN', 'BOM'); addMore('#/split/CAB210', '拆图状态'); addMore('#/laser', '激光'); addMore('#/stats', '月统计'); addMore('#/projects', '项目'); addMore('#/jobs', '图纸/任务'); addMore('#/users', '用户'); addMore('#/trades', '工种单价'); if (R === 'admin') { addMore('#/nodes', '后端'); addMore('#/settings', '设置'); } }
    }
    if (more.length) nav.push(h('details', { class: 'more' }, h('summary', null, '更多 ▾'), h('div', { class: 'moreList' }, more)));
    return h('div', null,
      h('div', { class: 'top' }, h('b', null, '容凯机械'), nav, h('span', { class: 'sp' }), h('span', { class: 'sm' }, me.name + '·' + ROLE[me.role]),
        h('button', { onclick: async () => { await api('/logout', { method: 'POST' }).catch(() => {}); me = null; go('#/login'); } }, '退出')),
      h('div', { class: 'wrap' }, body));
  }
  function mount(node) { app.replaceChildren(node); window.scrollTo(0, 0); }

  // ---------- 登录 ----------
  function viewLogin() {
    const u = h('input', { placeholder: '账号（工号）', autocomplete: 'username', autocapitalize: 'none' });
    const p = h('input', { type: 'password', placeholder: '密码', autocomplete: 'current-password' });
    const go1 = async () => { try { const r = await api('/login', { body: { username: u.value, password: p.value } }); me = r.user; await boot(); } catch (e) { fail(e); } };
    p.addEventListener('keydown', (e) => e.key === 'Enter' && go1());
    mount(h('div', { class: 'login' }, h('h2', null, '容凯机械生产系统'), h('p', { class: 'mute' }, '请用自己的账号登录。不同工种只能操作自己工种的清单。'), u, p, h('button', { class: 'btn', style: 'width:100%;margin-top:8px', onclick: go1 }, '登录')));
  }
  function viewChangePw() {
    const o = h('input', { type: 'password', placeholder: '旧密码（管理员发给你的）' }), n = h('input', { type: 'password', placeholder: '新密码（至少 4 位）' });
    mount(h('div', { class: 'login' }, h('h2', null, '首次登录：请改密码'), o, n, h('button', { class: 'btn', style: 'width:100%;margin-top:8px', onclick: async () => { try { await api('/password', { body: { old: o.value, new: n.value } }); me.must_change = false; await boot(); } catch (e) { fail(e); } } }, '保存')));
  }

  // ---------- 清单 ----------
  function viewLists() {
    const ts = myTrades();
    if (me.role === 'worker' && ts.length === 1) return go('#/list/' + ts[0]);
    mount(shell('#/lists', h('h2', null, '选择工种清单'), h('div', { class: 'grid2' }, ts.map((c) => h('a', { class: 'card', href: '#/list/' + c, style: 'text-decoration:none;color:inherit;font-size:20px' }, tname(c))))));
  }
  async function viewList(code, qs) {
    const st = { show: qs.get('show') || 'open', project: qs.get('project') || '', q: qs.get('q') || '' };
    const box = h('div');
    const canTick = ['admin', 'manager'].includes(me.role) || (me.role === 'worker' && me.trades.includes(code));
    async function load() {
      const j = await api(`/list?trade=${code}&show=${st.show}&project=${encodeURIComponent(st.project)}&q=${encodeURIComponent(st.q)}`);
      const items = j.items; const open = items.filter((i) => i.remaining > 0);
      const projs = [...new Map(items.map((i) => [i.project_code, i.project_name])).entries()];
      const filt = h('div', { class: 'row' },
        h('select', { onchange: (e) => { st.show = e.target.value; load().catch(fail); } }, h('option', { value: 'open', selected: st.show === 'open' }, '只看没做完的'), h('option', { value: 'all', selected: st.show === 'all' }, '全部（含已完成）')),
        h('select', { onchange: (e) => { st.project = e.target.value; load().catch(fail); } }, h('option', { value: '' }, '全部项目'), projs.map(([c, n]) => h('option', { value: c, selected: st.project === c }, c + ' ' + n))),
        h('input', { class: 'grow', placeholder: '搜图号/名称', value: st.q, onchange: (e) => { st.q = e.target.value; load().catch(fail); } }),
        h('a', { class: 'btn ghost sm', href: '#/print/' + code, style: 'text-decoration:none' }, '打印纸质清单'), j.trade && j.trade.is_laser ? h('a', { class: 'btn sm', href: '#/nest/' + code, style: 'text-decoration:none' }, '排版建议图') : null, h('button', { class: 'btn ghost sm', onclick: () => download(`${tname(code)}清单.csv`, csv(['项目', '图号', '名称', '规格', '材料', '单重kg', '需要', '已完成', '还差', '备注'], items.map((i) => [i.project_code, i.drawing_no || i.part_no, i.name, i.spec, i.material, i.unit_weight, i.qty_required, i.qty_done, i.remaining, i.note]))) }, '导出'));
      const tabs = h('div', { class: 'tabs' }, myTrades().map((c) => h('a', { href: '#/list/' + c, class: c === code ? 'on' : '' }, tname(c))));
      const list = h('div');
      let lastP = null;
      for (const it of items) {
        if (it.project_code !== lastP) { lastP = it.project_code; list.append(h('h3', { style: 'margin-top:14px' }, it.project_code + ' ' + it.project_name, it.due ? h('span', { class: 'mute' }, '　交期 ' + it.due) : '')); }
        list.append(card(it, j));
      }
      if (!items.length) list.append(h('div', { class: 'card mute' }, '这个工种目前没有待做的零件。'));
      box.replaceChildren(tabs, h('h2', null, tname(code) + '清单', h('span', { class: 'mute' }, `　待做 ${open.length} 项，共差 ${open.reduce((s, i) => s + i.remaining, 0)} 件`)), filt, list);
    }
    function card(it, j) {
      const wrap = h('div');
      function draw() {
        const pct = it.qty_required ? Math.round(100 * it.qty_done / it.qty_required) : 0;
        const cap = j.strict && it.prev_trade ? Math.min(it.remaining, it.ready) : it.remaining;
        const q = h('input', { type: 'number', inputmode: 'numeric', min: 1, max: cap, value: Math.max(cap, 0) });
        const clamp = () => { q.value = Math.min(Math.max(1, +q.value || 1), Math.max(cap, 1)); };
        const doIt = async (b) => {
          clamp(); b.disabled = true;
          try {
            const r = await api(`/tasks/${it.task_id}/done`, { body: { qty: +q.value, op_id: (crypto.randomUUID && crypto.randomUUID()) || String(Date.now()) + Math.random() } });
            const n = +q.value; it.qty_done += n; it.remaining -= n; it.ready = Math.max(0, it.ready - n);
            toast(`已登记 ${it.name} ${n} 件`, { label: '撤销', fn: () => undo(r.log_id, it, n) }); draw();
          } catch (e) { fail(e); b.disabled = false; }
        };
        const btn = h('button', { class: 'btn ok', onclick: (e) => doIt(e.target) }, '已加工');
        const tick = canTick && cap > 0 ? h('div', { class: 'row' }, h('div', { class: 'stepper' }, h('button', { onclick: () => { q.value = Math.max(1, +q.value - 1); } }, '−'), q, h('button', { onclick: () => { q.value = Math.min(cap, +q.value + 1); } }, '+')), h('button', { class: 'btn ghost sm', onclick: () => { q.value = cap; } }, '全部 ' + cap), btn) : null;
        const prevNote = it.prev_trade ? h('span', { class: 'mute sm' }, `上道「${tname(it.prev_trade)}」已完成 ${it.prev_done}`) : null;
        const el = h('div', { class: 'card item ' + (it.remaining <= 0 ? 'done' : it.qty_done > 0 ? 'part' : '') },
          h('div', { class: 'row' }, h('span', { class: 'ttl grow' }, it.name), it.remaining <= 0 ? h('span', { class: 'tag ok' }, '✔ 已完成') : null),
          h('div', { class: 'mute' }, [it.drawing_no, it.spec, it.material, it.unit_weight ? it.unit_weight + 'kg/件' : null].filter(Boolean).join(' · ')),
          h('div', { class: 'nums' }, h('span', null, '需要 ', h('b', null, it.qty_required)), h('span', null, '已完成 ', h('b', { style: 'color:var(--ok)' }, it.qty_done)), h('span', null, '还差 ', h('b', { style: 'color:var(--bad)' }, Math.max(it.remaining, 0))), prevNote),
          h('div', { class: 'bar' }, h('i', { style: `width:${pct}%` })),
          it.note ? h('div', { class: 'mute sm' }, '备注：' + it.note) : null,
          tick,
          h('div', { class: 'row' },
            it.drawing_key ? h('a', { class: 'btn ghost sm', target: '_blank', href: '/api/file?key=' + encodeURIComponent(it.drawing_key), style: 'text-decoration:none' }, '📐 看图纸') : h('span', { class: 'mute sm' }, '（图纸待上传）'),
            it.assembly_id && it.model_type ? h('a', { class: 'btn ghost sm', href: '#/pd/' + it.part_id, style: 'text-decoration:none' }, '📄 安装施工图') : null,
            it.assembly_id && it.model_type ? h('a', { class: 'btn ghost sm', target: '_blank', href: `/viewer.html?asm=${it.assembly_id}&part=${it.part_id}`, style: 'text-decoration:none' }, '🧊 看模型') : h('span', { class: 'mute sm' }, '（暂无模型）'),
            it.dxf_key && (['admin', 'manager', 'tech'].includes(me.role) || (me.trades || []).includes('LASER')) ? h('a', { class: 'btn ghost sm', target: '_blank', href: '/api/file?key=' + encodeURIComponent(it.dxf_key), style: 'text-decoration:none' }, '下料图DXF') : null));
        wrap.replaceChildren(el);
      }
      draw(); return wrap;
    }
    async function undo(logId, it, n) { try { await api(`/logs/${logId}/undo`, { method: 'POST' }); toast('已撤销'); await load(); } catch (e) { fail(e); } }
    mount(shell('#/lists', box, me.role === 'worker' ? h('div', { id: 'mine' }) : null));
    await load();
    if (me.role === 'worker') myPanel(code);
    timer = setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000);
  }
  async function myPanel() {
    const j = await api('/mylogs?days=1'); const box = $('#mine'); if (!box) return;
    box.append(h('div', { class: 'card' }, h('h3', null, '我今天登记的（点撤销可改正）'),
      j.logs.length ? h('table', null, j.logs.map((l) => h('tr', null, h('td', null, fmtT(l.ts)), h('td', null, tname(l.trade) + ' ' + l.name), h('td', { class: 'n' }, '+' + l.delta), h('td', null, l.undone ? h('span', { class: 'tag' }, '已撤销') : h('button', { class: 'btn sm bad', onclick: async () => { try { await api(`/logs/${l.id}/undo`, { method: 'POST' }); toast('已撤销'); route(); } catch (e) { fail(e); } } }, '撤销'))))) : h('div', { class: 'mute' }, '今天还没有登记')));
  }


  // ---------- 激光排版建议图 ----------
  async function viewNest(code) {
    const j = await api('/nesting?trade=' + code); const S = 0.14;
    const svg = (sh) => { const W = j.sheet.l * S, H = j.sheet.w * S; return `<svg width="${W}" height="${H}" viewBox="0 0 ${j.sheet.l} ${j.sheet.w}" style="background:#eef1f5;border:1px solid #8795a8;max-width:100%;height:auto">` + sh.parts.map((p, i) => `<g><rect x="${p.x}" y="${p.y}" width="${p.l}" height="${p.w}" fill="hsl(${(i * 47) % 360} 60% 78%)" stroke="#1f3a5f" stroke-width="6"/><text x="${p.x + p.l / 2}" y="${p.y + p.w / 2}" font-size="${Math.max(60, Math.min(110, p.w / 3))}" text-anchor="middle" dominant-baseline="middle">${p.name} ${Math.round(p.l)}×${Math.round(p.w)}</text></g>`).join('') + '</svg>'; };
    mount(shell('#/lists', h('div', { class: 'noprint row' }, h('a', { href: '#/list/' + code }, '← 返回清单'), h('span', { class: 'grow' }), h('button', { class: 'btn sm', onclick: () => print() }, '打印')),
      h('h2', null, tname(code) + ' 排版建议图'), h('div', { class: 'mute sm' }, `整板 ${j.sheet.w}×${j.sheet.l}，件间距 ${j.sheet.gap}mm。只排还没加工的零件；加工完在清单里点"已加工"后这里自动减少。${j.note}`),
      j.groups.map((g) => h('div', { class: 'card' }, h('h3', null, g.key, h('span', { class: 'mute' }, `　${g.count} 件 → ${g.sheets.length} 张板`)), g.sheets.map((sh) => h('div', { style: 'margin:8px 0' }, h('div', { class: 'sm' }, `第 ${sh.idx} 张　用到长度 ${sh.used_len}mm　利用率 ${sh.util}%`), h('div', { html: svg(sh) }))), g.over.length ? h('div', { class: 'tag warn' }, '超出整板放不下：' + g.over.join('；')) : null)),
      j.missing.length ? h('div', { class: 'card' }, h('h3', null, `缺外形尺寸、暂时没排的（${j.missing.length} 种）`), h('div', { class: 'mute sm' }, j.missing.join('；'))) : null,
      !j.groups.length && !j.missing.length ? h('div', { class: 'card mute' }, '没有待加工的零件。') : null));
  }

  // ---------- 打印纸质清单 ----------
  async function viewPrint(code) {
    const j = await api(`/list?trade=${code}&show=open`);
    const q = qrcode(0, 'M'); q.addData(location.origin + '/#/list/' + code); q.make();
    const today = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);
    mount(h('div', { class: 'wrap' },
      h('div', { class: 'noprint row' }, h('a', { href: '#/list/' + code }, '← 返回'), h('button', { class: 'btn', onclick: () => print() }, '打印')),
      h('div', { class: 'row' }, h('div', { class: 'grow' }, h('h2', null, `${tname(code)}清单（纸质联）`), h('div', { class: 'mute' }, `打印日期 ${today}　共 ${j.items.length} 项　电子清单为准，完工请在电子清单登记 →`)), h('div', { html: q.createSvgTag(3, 0) })),
      h('table', null, h('tr', null, ['序', '项目', '图号', '名称', '规格/材料', '单重', '需要', '已完成', '本次实做', '签字'].map((x) => h('th', null, x))),
        j.items.map((it, i) => h('tr', null, h('td', null, i + 1), h('td', null, it.project_code), h('td', null, it.drawing_no || it.part_no), h('td', null, it.name), h('td', null, [it.spec, it.material].filter(Boolean).join(' ')), h('td', null, it.unit_weight || ''), h('td', { class: 'n' }, it.qty_required), h('td', { class: 'n' }, it.qty_done), h('td', { style: 'width:60px' }), h('td', { style: 'width:60px' })))))
    );
  }

  // ---------- 月统计（计件）----------
  async function viewStats(qs) {
    const month = qs.get('month') || new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const user = qs.get('user') || '';
    const j = await api(`/stats/monthly?month=${month}${user ? '&user=' + user : ''}`);
    const all = ['admin', 'manager', 'boss', 'tech', 'screen'].includes(me.role);
    const zero = j.detail.some((d) => !d.price);
    const mi = h('input', { type: 'month', value: month, onchange: (e) => go(`#/stats?month=${e.target.value}${user ? '&user=' + user : ''}`) });
    const tot = j.users.reduce((s, u) => ({ qty: s.qty + u.qty, kg: s.kg + u.kg, amount: s.amount + u.amount }), { qty: 0, kg: 0, amount: 0 });
    const sum = h('table', null, h('tr', null, ['姓名', '完成件数', '重量kg', '计件金额', ''].map((x, i) => h('th', { class: i && i < 4 ? 'n' : '' }, x))),
      j.users.map((u) => h('tr', null, h('td', null, u.name), h('td', { class: 'n' }, u.qty), h('td', { class: 'n' }, u.kg.toFixed(1)), h('td', { class: 'n' }, money(u.amount)), h('td', null, all ? h('a', { href: `#/stats?month=${month}&user=${u.uid}` }, '看明细') : '')),
        ), h('tr', { style: 'font-weight:700' }, h('td', null, '合计'), h('td', { class: 'n' }, tot.qty), h('td', { class: 'n' }, tot.kg.toFixed(1)), h('td', { class: 'n' }, money(tot.amount)), h('td')));
    const byTrade = j.users.flatMap((u) => Object.values(u.byTrade).map((t) => ({ u: u.name, ...t })));
    mount(shell('#/stats',
      h('div', { class: 'row' }, h('h2', { class: 'grow' }, all ? '计件月统计' : '我的月统计'), mi),
      zero ? h('div', { class: 'card mute sm' }, '提示：有工种单价还没设置（按 0 元计）。管理员在「工种单价」里设置后，新登记的才会按新单价算；已登记的保留当时的单价。') : null,
      j.users.length ? h('div', { class: 'card' }, sum) : h('div', { class: 'card mute' }, '这个月还没有完成记录。'),
      byTrade.length ? h('div', { class: 'card' }, h('h3', null, '分工种汇总'), h('table', null, h('tr', null, ['姓名', '工种', '件数', '重量kg', '金额'].map((x, i) => h('th', { class: i > 1 ? 'n' : '' }, x))), byTrade.map((t) => h('tr', null, h('td', null, t.u), h('td', null, t.name), h('td', { class: 'n' }, t.qty), h('td', { class: 'n' }, t.kg.toFixed(1)), h('td', { class: 'n' }, money(t.amount)))))) : null,
      j.detail.length ? h('div', { class: 'card' }, h('div', { class: 'row' }, h('h3', { class: 'grow' }, '明细（' + j.detail.length + ' 条）'),
        h('button', { class: 'btn sm ghost', onclick: () => download(`计件明细_${month}.csv`, csv(['日期', '姓名', '工种', '项目', '图号', '名称', '数量', '单重kg', '单价', '计价方式', '重量kg', '金额'], j.detail.map((d) => [d.date, d.user, d.trade, d.project, d.drawing_no || d.part_no, d.name, d.qty, d.unit_weight, d.price, d.price_type === 'kg' ? '元/kg' : '元/件', d.kg, d.amount]))) }, '导出明细表(Excel可开)'),
        h('button', { class: 'btn sm ghost noprint', onclick: () => print() }, '打印')),
        h('table', null, h('tr', null, ['日期', '姓名', '工种', '图号/名称', '数量', '金额'].map((x, i) => h('th', { class: i > 3 ? 'n' : '' }, x))), j.detail.map((d) => h('tr', null, h('td', null, d.date), h('td', null, d.user), h('td', null, d.trade), h('td', null, (d.drawing_no || d.part_no) + ' ' + d.name), h('td', { class: 'n' }, d.qty), h('td', { class: 'n' }, d.amount ? money(d.amount) : '—'))))) : null));
  }

  // ---------- 总览 ----------
  async function viewDash() {
    const j = await api('/dashboard');
    const name = (c) => (j.trades.find((t) => t.code === c) || {}).name || c;
    mount(shell('#/dash',
      h('div', { class: 'row' }, h('h2', { class: 'grow' }, '生产总览'), h('a', { class: 'btn ghost sm', href: '/viewer.html?mode=screen', target: '_blank', style: 'text-decoration:none' }, '打开车间大屏')),
      h('div', { class: 'grid2' }, j.projects.map((p) => h('div', { class: 'card' }, h('div', { class: 'mute' }, p.code), h('h3', null, h('a', { href: '#/proj/' + p.code }, p.name + ' →')), h('div', { class: 'kpi' }, p.pct + '%'), h('div', { class: 'bar' }, h('i', { style: `width:${p.pct}%` })), h('div', { id: 'ss_' + p.code, class: 'sm', style: 'margin:6px 0;padding:6px;background:#f6f8fb;border-radius:6px' }, '拆图状态加载中…'), p.due ? h('div', { class: 'mute sm' }, '交期 ' + p.due) : null,
        h('div', { style: 'margin-top:8px' }, p.trades.sort((a, b) => (j.trades.findIndex((t) => t.code === a.trade)) - (j.trades.findIndex((t) => t.code === b.trade))).map((t) => h('div', { class: 'row sm' }, h('span', { style: 'width:110px' }, name(t.trade)), h('div', { class: 'bar grow' }, h('i', { style: `width:${t.req ? 100 * t.done / t.req : 0}%` })), h('span', null, `${t.done}/${t.req}`))))))),
      h('div', { class: 'card' }, h('h3', null, '今天各工种完成量'), j.today.length ? j.today.map((t) => h('span', { class: 'tag', style: 'margin-right:8px' }, `${name(t.trade)} ${t.n}`)) : h('span', { class: 'mute' }, '今天还没有登记')),
      h('div', { class: 'card' }, h('h3', null, '后端电脑'), j.nodes.length ? j.nodes.map((n) => h('div', null, h('span', { class: 'tag ' + (n.online ? 'ok' : 'bad') }, n.online ? '在线' : '离线'), ' ' + n.name)) : h('span', { class: 'mute' }, '还没有注册后端'), h('div', { class: 'mute sm' }, '任务：' + (j.jobs.map((x) => x.status + ' ' + x.n).join('，') || '无'))),
      h('div', { class: 'card' }, h('h3', null, '最近登记'), h('table', null, j.feed.map((f) => h('tr', null, h('td', null, fmtT(f.ts)), h('td', null, f.uname), h('td', null, name(f.trade) + ' ' + f.name), h('td', { class: 'n' }, (f.delta > 0 ? '+' : '') + f.delta)))))));
    j.projects.forEach(async (p) => { try { const sj = await api('/splitstatus?project=' + encodeURIComponent(p.code)); const el = document.getElementById('ss_' + p.code); if (!el) return; const np = sj.asms.reduce((s, a) => s + a.parts, 0), nm = sj.asms.reduce((s, a) => s + a.modeled, 0);
      el.replaceChildren(h('a', { href: '#/split/' + p.code, style: 'text-decoration:none' }, h('b', null, `拆图状态：建模 ${nm}/${np}　问题 ${sj.total} 条，严重 ${sj.severe}`)), h('div', null, Object.entries(sj.by_type).filter(([t]) => t !== '没建模(有原因)').slice(0, 6).map(([t, v]) => h('span', { class: 'tag', style: 'margin:2px 4px 0 0' + (v.严重 ? ';background:#ffd9d9' : '') }, `${t} ${v.n}`)))); } catch (e) { /* 忽略 */ } });
    timer = setInterval(() => { if (!document.hidden) viewDash().catch(() => {}); }, 60000);
  }

  // ---------- 项目总览：类型统计 + 请购单(主材/标准件分开) + 整个项目发货估算 ----------
  async function viewProj(pcode) {
    const [st, rq] = await Promise.all([api('/projstats?project=' + encodeURIComponent(pcode)), api('/requisition?project=' + encodeURIComponent(pcode))]);
    const tbl = (head, rows) => h('table', null, h('tr', null, head.map((x, i) => h('th', { class: i ? 'n' : '' }, x))), rows.map((r) => h('tr', null, r.map((c, i) => h('td', { class: i ? 'n' : '' }, c)))));
    const stat = (title, arr) => h('div', { class: 'card' }, h('h3', null, title), tbl(['类别', '种数', '件数', '重量kg'], arr.map((x) => [x.name, x.kinds, x.qty, x.kg || '—'])));
    const main = rq.items.filter((i) => !['标准件', '外购件'].includes(i.cat)), std = rq.items.filter((i) => ['标准件', '外购件'].includes(i.cat));
    const barSvg = (cut) => { const W = 620, rh = 16, sc = W / Math.max(...cut.bars.map((b) => b.stock)); let y = 0; const parts = [];
      cut.bars.slice(0, 60).forEach((b, i) => { let x = 0; b.cuts.forEach((c, k) => { const w = c[1] * sc; parts.push(`<rect x="${x}" y="${y}" width="${w - 1}" height="${rh - 3}" fill="hsl(${(k * 67) % 360},55%,60%)"/><text x="${x + 3}" y="${y + 11}" font-size="9">${c[1]}</text>`); x += (c[1] + cut.kerf) * sc; }); parts.push(`<rect x="${x}" y="${y}" width="${Math.max(0, b.waste * sc)}" height="${rh - 3}" fill="#ccc"/><text x="${W + 4}" y="${y + 11}" font-size="9">${b.stock / 1000}m 余${b.waste}</text>`); y += rh; });
      const el = h('div'); el.innerHTML = `<svg width="${W + 80}" height="${y}" style="max-width:100%">${parts.join('')}</svg>`; return el; };
    const buyTxt = (i) => i.cut ? Object.entries(i.cut.buy).map(([L, n]) => `${L / 1000}米 × ${n} 根`).join('，') : i.sheets ? `${i.sheets.size.join('×')} 板 × ${i.sheets.buy} 张` : '';
    const mainRows = main.map((i) => { const det = i.cut ? h('details', null, h('summary', { class: 'sm' }, `排料图（总长 ${i.cut.total_len}mm，利用率 ${i.cut.use_rate}%）`), barSvg(i.cut)) : i.sheets ? h('div', { class: 'sm mute' }, `净面积 ${i.sheets.net_m2}㎡；${i.sheets.note}`) : null;
      return h('tr', null, h('td', null, i.cat), h('td', null, i.name, det), h('td', { class: 'n' }, i.qty), h('td', { class: 'n' }, i.net || '—'), h('td', { class: 'n' }, i.order_kg ?? ''), h('td', null, h('b', null, buyTxt(i)), (i.nolen || i.noarea) ? h('div', { class: 'sm', style: 'color:#c0392b' }, `${i.nolen || i.noarea} 件缺尺寸，未计入`) : null)); });
    const ship = h('div', { class: 'mute' }, '计算中…');
    mount(shell('#/dash', h('div', { class: 'row noprint' }, h('a', { href: '#/dash' }, '← 总览'), h('span', { class: 'grow' }), h('a', { class: 'btn ghost sm', href: '#/drawings/' + pcode, style: 'text-decoration:none' }, '图纸'), h('a', { class: 'btn ghost sm', href: '#/issues/' + pcode, style: 'text-decoration:none' }, '图纸疑问'), h('button', { class: 'btn sm ghost', onclick: () => print() }, '打印')),
      h('h2', null, (rq.project_name || pcode) + '　项目总览'), h('div', { class: 'mute' }, `自制件总重约 ${st.total_kg} kg`),
      h('div', { class: 'grid2' }, stat('按类型', st.by_kind), stat('按工序（自制件）', st.by_route)), stat('按材料/板厚（自制件）', st.by_material),
      h('div', { class: 'card' }, h('div', { class: 'row' }, h('h3', { class: 'grow' }, '项目请购单 · 主材'), h('a', { class: 'btn ghost sm', href: '#/req/' + pcode, style: 'text-decoration:none' }, '明细/导出')),
        h('div', { class: 'mute sm' }, `型材按市场定尺（优先 6 米，超长用 9/12 米）排料，锯缝 ${rq.items.find((i) => i.cut)?.cut.kerf ?? 3}mm，再加损耗余量取整；板材按标准板估张数。余量比例在「设置」里改。`),
        h('table', null, h('tr', null, ['类别', '规格', '件数', '净重kg', '含损耗kg', '建议请购'].map((x) => h('th', null, x))), mainRows)),
      h('div', { class: 'card' }, h('h3', null, '项目请购单 · 标准件 / 外购件'), tbl(['名称/规格', '数量', '类别'], std.map((i) => [i.name, i.qty, i.cat]))),
      h('div', { class: 'card' }, h('h3', null, '整个项目发货估算'), ship)));
    try { const r = await api('/shipping?project=' + encodeURIComponent(pcode)); const b = r.plans.find((p) => p.type === r.best);
      ship.replaceChildren(b ? h('div', null, h('b', { class: 'kpi' }, `${b.type} × ${b.n} 辆`), `　预估运费 ¥${b.cost.toLocaleString()}（总重 ${b.total_weight} kg，按 ${r.km} 公里）`) : h('span', null, '没有可行方案'), ...r.warnings.map((w) => h('div', { class: 'sm mute' }, '· ' + w)));
    } catch (e) { ship.textContent = '发货估算失败：' + e.message; }
  }

  // ---------- 分类清单 / 黑件生产（报价分类：镀锌件、焊接件(黑件)、网格架(线槽)、铝合金不锈钢件；紧固件不算我们的） ----------
  async function viewCls(pcode, cat) {
    const pj = await api('/projects'); pcode = pcode || 'CAB210'; cat = decodeURIComponent(cat || '焊接件');
    const fk = (k) => '/api/file?key=' + encodeURIComponent(k);
    let d = null; try { const r = await fetch(fk(`cls/${pcode}.json`), { credentials: 'same-origin' }); if (r.ok) d = await r.json(); } catch (e) { /* 还没有 */ }
    const dw = await api('/drawings?project=' + encodeURIComponent(pcode)); const byNo = {}; dw.assemblies.forEach((a) => a.items.forEach((x) => { if (x.drawing_no && !byNo[x.drawing_no]) byNo[x.drawing_no] = { ...x, asm: a.id }; }));
    const prod = (await api('/files?prefix=' + encodeURIComponent(`prod/${pcode}/`))).files;
    const CATS = ['焊接件', '机加工件', '板件(激光下料)', '不锈钢件'];
    let bc = null; try { const r = await fetch(fk(`prod/${pcode}/classes.json`), { credentials: 'same-origin' }); if (r.ok) bc = await r.json(); } catch (e) { /* 没有 */ }
    const sel = h('select', { onchange: (e) => go(`#/cls/${e.target.value}/${encodeURIComponent(cat)}`) }, pj.projects.map((p) => h('option', { value: p.code, selected: p.code === pcode }, p.name)));
    if (!d) return mount(shell('#/cls', h('div', { class: 'row' }, h('h2', { class: 'grow' }, '分类清单 / 生产'), sel), h('div', { class: 'card mute' }, '这个项目的分类清单还在整理（逐张读图纸明细表、逐级算每台数量），整理好会自动出现在这里。')));
    const rows = d.rows.filter((r) => r.cls === cat); const sum = (k) => Math.round(rows.reduce((s, r) => s + (+r[k] || 0), 0) * 100) / 100;
    const link = (r) => { const x = byNo[r.drawing_no]; return x ? [h('a', { href: '#/dwg/' + x.id }, '图纸'), ' ', x.has_model ? h('a', { href: `/viewer.html?asm=${x.asm}&part=${x.id}`, target: '_blank' }, '三维') : null, ' ', x.kind === 'part' ? h('a', { href: '#/pd/' + x.id }, '安装施工图') : null] : h('span', { class: 'mute sm' }, '系统里还没有这张图'); };
    const pf = prod.filter((f) => f.key.startsWith(`prod/${pcode}/${cat}/`) || (cat === '焊接件' && f.key.startsWith(`prod/${pcode}/首批生产(6项)/`)));
    mount(shell('#/cls', h('div', { class: 'row noprint' }, h('h2', { class: 'grow' }, `${d.project_name || pcode}　分类清单`), sel, h('button', { class: 'btn sm', onclick: () => download(`${pcode}_${cat}_清单.csv`, csv(['序号', '所属总成', '总成图号', '零件名称', '零件图号', '材料规格', '单重kg', '每台数量', `${d.sets}台总数`, `${d.sets}台总重kg`], rows.map((r, i) => [i + 1, r.asm_name, r.asm_no, r.name, r.drawing_no, r.material, r.unit_kg, r.qty_per_set, r.total_qty, r.total_kg]))) }, '导出(Excel可开)'), h('button', { class: 'btn sm ghost', onclick: () => print() }, '打印')),
      h('div', { class: 'card' }, h('h3', null, `报价汇总（${d.sets} 台，紧固件不计）`), h('table', null, h('tr', null, ['序号', '附件名称', '材质', '单位', '套数', '单重(T)', '总重(T)'].map((x) => h('th', null, x))),
        d.summary.map((s, i) => h('tr', { style: s.name === cat ? 'background:#fff3d6' : '' }, h('td', null, i + 1), h('td', null, h('a', { href: `#/cls/${pcode}/${encodeURIComponent(s.name)}` }, s.name)), h('td', null, '详见图纸'), h('td', null, '吨'), h('td', { class: 'n' }, d.sets), h('td', { class: 'n' }, s.t_per_set), h('td', { class: 'n' }, s.t_total)))),
        d.note ? h('div', { class: 'mute sm' }, d.note) : null),
      h('div', { class: 'row noprint', style: 'gap:6px;margin:8px 0' }, CATS.map((c) => h('a', { class: 'btn sm' + (c === cat ? '' : ' ghost'), href: `#/cls/${pcode}/${encodeURIComponent(c)}`, style: 'text-decoration:none' }, c + (c === '焊接件' ? '(黑件)' : '')))),
      cat === '焊接件' && bc ? h('div', { class: 'card' }, h('h3', null, `黑件按加工类别分（${bc.sets} 套，${bc.rows.length} 项）`), h('div', { class: 'mute sm' }, '「车铣件」是圆钢车削件，发外协加工；其余自制。点类别名展开明细，可下载外协清单。'),
        Object.entries(bc.rows.reduce((m, r) => { (m[r.cls] = m[r.cls] || []).push(r); return m; }, {})).map(([k, arr]) => h('details', { open: k.startsWith('车铣') }, h('summary', { style: 'cursor:pointer;margin:6px 0;font-weight:700' + (k.startsWith('车铣') ? ';color:#b05a00' : '') }, `${k}　${arr.length} 项 · ${arr.reduce((s2, r) => s2 + r.per * bc.sets, 0)} 件 · ${Math.round(arr.reduce((s2, r) => s2 + r.per * bc.sets * r.kg, 0))} kg`, k.startsWith('车铣') ? '　（发外协）' : ''),
          h('table', { class: 'sm' }, h('tr', null, ['图号', '名称', '材料', '单重kg', '每台', bc.sets + '套总数', '批次'].map((x) => h('th', null, x))), arr.map((r) => h('tr', null, h('td', null, r.no), h('td', null, r.name), h('td', null, r.mat), h('td', { class: 'n' }, r.kg), h('td', { class: 'n' }, r.per), h('td', { class: 'n' }, r.per * bc.sets), h('td', { class: 'sm' }, r.batch)))),
          k.startsWith('车铣') ? h('button', { class: 'btn sm', style: 'margin:6px 0', onclick: () => download(`${pcode}_外协车铣件清单.csv`, csv(['图号', '名称', '材料', '单重kg', '每台', bc.sets + '套总数', '总重kg'], arr.map((r) => [r.no, r.name, r.mat, r.kg, r.per, r.per * bc.sets, Math.round(r.per * bc.sets * r.kg * 100) / 100]))) }, '下载外协清单(CSV)') : null))) : null,
      pf.length ? h('div', { class: 'card' }, h('h3', null, `${cat} 生产图（同类型合并一张，写好数量；直接打印下发车间）`), h('div', null, pf.map((f) => h('a', { class: 'btn ghost sm', style: 'margin:3px;text-decoration:none', href: fk(f.key), target: '_blank' }, f.name || f.key.split('/').pop())))) : (cat === '焊接件' ? h('div', { class: 'card mute' }, '黑件生产图正在出图，出好后会出现在这里。') : null),
      h('div', { class: 'card' }, h('h3', null, `${cat} 明细（${rows.length} 种，${d.sets} 台合计 ${sum('total_kg')} kg）`), h('table', { class: 'sm' }, h('tr', null, ['序号', '所属总成', '零件名称', '零件图号', '材料规格', '单重kg', '每台', `${d.sets}台总数`, '总重kg', '图纸/模型'].map((x) => h('th', null, x))),
        rows.map((r, i) => h('tr', null, h('td', null, i + 1), h('td', null, `${r.asm_name || ''} ${r.asm_no || ''}`), h('td', null, r.name), h('td', null, r.drawing_no || '—'), h('td', null, r.material || ''), h('td', { class: 'n' }, r.unit_kg ?? ''), h('td', { class: 'n' }, r.qty_per_set), h('td', { class: 'n' }, h('b', null, r.total_qty)), h('td', { class: 'n' }, r.total_kg ?? ''), h('td', { class: 'noprint' }, link(r))))))));
  }

  // ---------- 生产对账：迈兹要做的内容（镀锌件/黑件/网格架/铝合金不锈钢），和我们系统逐项对照，有问题的标颜色 ----------
  async function viewMz(pcode) {
    pcode = pcode || 'CAB210'; const fk = (k) => '/api/file?key=' + encodeURIComponent(k); let d = null;
    try { const r = await fetch(fk(`mz/${pcode}/plan.json`), { credentials: 'same-origin' }); if (r.ok) d = await r.json(); } catch (e) { /* 还没有 */ }
    if (!d) return mount(shell('#/mz', h('h2', null, '生产对账'), h('div', { class: 'card mute' }, '这个项目还没有导入生产对账计划表。')));
    const BG = { red: '#ffd9d9', orange: '#ffe3c2', yellow: '#fff6bf' }, RK = ['red', 'orange', 'yellow'];
    let sets = 4, tab = 'first', fl = '', q = ''; try { sets = +localStorage.getItem('mzSets') || 4; } catch (e) { /* */ }
    const body = h('div'); const num = (v) => { const x = parseFloat(v); return isNaN(x) ? null : x; }; const f2 = (x) => (x == null ? '' : Math.round(x * 100) / 100);
    const colOf = (hd, ...ks) => hd.findIndex((x) => ks.some((k) => x.replace(/\s/g, '').includes(k)));
    const head = h('div', { class: 'row noprint', style: 'gap:8px;flex-wrap:wrap' });
    const draw = () => {
      head.replaceChildren(...[['first', '首批黑件对照'], ['recon', `总数对账(${(d.recon || []).filter((r) => r.level === 'big').length})`], ['issues', `问题汇总(${d.issues.length})`], ...d.sheets.map((s) => [s.key, s.name])].map(([k, t]) => h('button', { class: 'btn sm' + (k === tab ? '' : ' ghost'), onclick: () => { tab = k; draw(); } }, t)),
        h('span', { class: 'grow' }), '生产套数 ', h('input', { type: 'number', min: 1, value: sets, style: 'width:70px', onchange: (e) => { sets = +e.target.value || 1; try { localStorage.setItem('mzSets', sets); } catch (x) { /* */ } draw(); } }), ' 套');
      if (tab === 'first') {
        const cl = { ok: '', big: 'background:#ffd9d9;font-weight:700', minor: 'background:#fff6bf;font-weight:700' };
        body.replaceChildren(h('div', { class: 'card' }, h('h3', null, `首批黑件（${sets} 套）：生产单合计 与 总图拆解 是否一致`), h('div', { class: 'mute sm' }, '同一零件共用一张图纸、图上写"镀锌"，其实包含镀锌件和黑件两部分，所以按「镀锌件表 + 黑件汇总表」合计去和总图拆解的总数对。收到的生产单数据为准；不一致的位置记录下来，附依据，反馈给设计/甲方。'),
          h('table', null, h('tr', null, ['图号', '名称', '单重kg', '总图拆解每台', '生产单·镀锌件表', '生产单·黑件表', '生产单合计每台', '差异(生产单−拆解)', `${sets}套按生产单`, '结论'].map((x) => h('th', null, x))),
            d.first.map((r) => { const rc = r.recon || {}; const bad = rc.level === 'big' || rc.level === 'minor';
              return h('tr', { style: bad ? 'background:#fff3f3' : '' }, h('td', null, r.drawing_no), h('td', null, r.name), h('td', { class: 'n' }, r.unit_kg ?? ''), h('td', { class: 'n' }, r.ours ?? '—'), h('td', { class: 'n' }, r.galv_sheet ?? '—'), h('td', { class: 'n' }, r.black_sheet ?? '—'), h('td', { class: 'n', style: 'font-weight:700' }, rc.mz_total ?? '—'), h('td', { class: 'n', style: cl[rc.level] || '' }, rc.diff != null ? (rc.diff > 0 ? '+' : '') + rc.diff : '—'), h('td', { class: 'n', style: 'font-weight:700' }, rc.mz_total != null ? rc.mz_total * sets : '—'),
                h('td', { class: 'sm', style: bad ? 'color:#b00' : 'color:#2f9e4f' }, rc.level === 'big' ? '❗ 差别较大，建议反馈（依据见「总数对账」）' : rc.level === 'minor' ? '差别不大，按生产单做，记录备查' : '✓ 一致')); }))));
      } else if (tab === 'recon') {
        let mode = 'big'; const LB = { big: '差别大', minor: '差别小', ok: '一致', nomatch: '拆解里没有同图号' }; const BGR = { big: '#ffd9d9', minor: '#fff6bf', ok: '', nomatch: '#eef1f5' };
        const sel = (r) => (mode === 'big' ? r.level === 'big' : mode === 'diff' ? ['big', 'minor'].includes(r.level) : mode === 'all' ? true : r.level === mode) && (!q || (r.drawing_no + r.name).includes(q));
        const show = () => { const rs = d.recon.filter(sel).sort((a, b) => ({ big: 0, minor: 1, nomatch: 2, ok: 3 }[a.level] - { big: 0, minor: 1, nomatch: 2, ok: 3 }[b.level]) || Math.abs(b.diff || 0) - Math.abs(a.diff || 0));
          tb.replaceChildren(h('div', { class: 'mute sm' }, `显示 ${rs.length} 项（共 ${d.recon.length} 个生产单零件：一致 ${d.recon.filter((r) => r.level === 'ok').length}，差别大 ${d.recon.filter((r) => r.level === 'big').length}，差别小 ${d.recon.filter((r) => r.level === 'minor').length}，拆解里没有同图号 ${d.recon.filter((r) => r.level === 'nomatch').length}）`), h('table', { class: 'sm' }, h('tr', null, ['图号', '名称', '总图拆解每台', '镀锌件表', '黑件表', '生产单合计', '差异', '情况', '依据：总图拆解路径 / 生产单行号'].map((x) => h('th', null, x))),
            rs.map((r) => h('tr', { style: `background:${BGR[r.level]}` }, h('td', { style: 'white-space:nowrap' }, r.drawing_no), h('td', null, r.name), h('td', { class: 'n' }, r.ours ?? '—'), h('td', { class: 'n' }, r.galv || ''), h('td', { class: 'n' }, r.black || ''), h('td', { class: 'n', style: 'font-weight:700' }, r.mz_total), h('td', { class: 'n', style: 'font-weight:700' }, r.diff == null ? '—' : r.diff ? (r.diff > 0 ? '+' : '') + r.diff : '✓'), h('td', null, LB[r.level]),
              h('td', { class: 'sm' }, r.level === 'ok' ? '' : [r.ours_paths.length ? h('div', null, '总图拆解：' + r.ours_paths.map((p) => `${p.asm || ''}×${p.qty}`).join('；')) : h('div', null, '总图拆解里没有这个图号'), r.galv_rows.length ? h('div', null, '镀锌件表：' + r.galv_rows.map((p) => `第${p.row}行 ${p.asm || ''}×${p.qty}${p.black ? '(标焊接件)' : ''}`).join('；')) : null, r.black_rows.length ? h('div', null, '黑件汇总表：' + r.black_rows.map((p) => `第${p.row}行×${p.qty}`).join('；')) : null])))));  };
        const tb = h('div');
        body.replaceChildren(h('div', { class: 'card' }, h('div', { class: 'mute' }, '按生产单数据生产。这里只是检查有没有特别离谱的地方：同一零件（图纸共用，含镀锌件和黑件两部分），生产单「镀锌件表+黑件表」合计 和 总图拆解总数是否一致；差异≥30% 且≥3 件算"差别大"。')),
          h('div', { class: 'row noprint', style: 'gap:10px;flex-wrap:wrap' }, h('select', { onchange: (e) => { mode = e.target.value; show(); } }, [['big', '只看差别大的'], ['diff', '差别大+小'], ['ok', '一致的'], ['nomatch', '拆解里没有同图号的'], ['all', '全部']].map(([v, t]) => h('option', { value: v }, t))), h('input', { placeholder: '搜图号/名称', onchange: (e) => { q = e.target.value; show(); } }),
          h('button', { class: 'btn sm', onclick: () => download(`${pcode}_生产对账与总图拆解对账记录.csv`, csv(['图号', '名称', '单重kg', '情况', '总图拆解每台', '镀锌件表每台', '黑件表每台', '生产单合计每台', '差异', '总图拆解依据', '生产单依据'], d.recon.filter((r) => r.level === 'big' || r.level === 'minor').map((r) => [r.drawing_no, r.name, r.unit_kg ?? '', LB[r.level], r.ours, r.galv, r.black, r.mz_total, r.diff, r.ours_paths.map((p) => `${p.asm}×${p.qty}`).join('；'), [...r.galv_rows.map((p) => `镀锌件表第${p.row}行×${p.qty}`), ...r.black_rows.map((p) => `黑件表第${p.row}行×${p.qty}`)].join('；')]))) }, '导出反馈记录(Excel可开)')),
          h('div', { class: 'card', style: 'overflow:auto' }, tb)); show();
      } else if (tab === 'issues') {
        const rs = d.issues.filter((x) => (!fl || x.level === fl) && (!q || (x.drawing_no + x.name + x.text).includes(q)));
        body.replaceChildren(h('div', { class: 'row noprint', style: 'gap:8px' }, h('select', { onchange: (e) => { fl = e.target.value; draw(); } }, [['', '全部等级'], ['red', '红：数量/重量对不上'], ['orange', '橙：缺图/缺项'], ['yellow', '黄：需核对']].map(([v, t]) => h('option', { value: v, selected: v === fl }, t))), h('input', { placeholder: '搜图号/说明', value: q, oninput: (e) => { q = e.target.value; } , onchange: () => draw() }),
          h('button', { class: 'btn sm', onclick: () => download(`${pcode}_生产对账问题.csv`, csv(['等级', '来源表', '图号', '名称', '问题', '迈兹表数量', '我们数量'], d.issues.map((x) => [x.level, x.sheet, x.drawing_no, x.name, x.text, x.mz_qty ?? '', x.ours_qty ?? '']))) }, '导出(Excel可开)')),
          h('div', { class: 'card', style: 'overflow:auto' }, h('div', { class: 'mute sm' }, `显示 ${rs.length}/${d.issues.length} 条`), h('table', { class: 'sm' }, h('tr', null, ['等级', '来源表', '图号', '名称', '问题'].map((x) => h('th', null, x))), rs.map((x) => h('tr', { style: `background:${BG[x.level]}` }, h('td', null, { red: '红', orange: '橙', yellow: '黄' }[x.level]), h('td', null, x.sheet), h('td', { style: 'white-space:nowrap' }, x.drawing_no || '—'), h('td', null, x.name), h('td', null, x.text))))));
      } else {
        const sh = d.sheets.find((x) => x.key === tab); const hd = sh.header; const ci = colOf(hd, '单套塔筒所需数量', '单套量', '单套数量'); const wi = colOf(hd, '单件重量', '单重'); const base = sh.sets || 13;
        const rows = sh.rows.filter((r) => !r.std || true);
        body.replaceChildren(h('div', { class: 'card', style: 'overflow:auto' }, h('div', { class: 'row' }, h('h3', { class: 'grow', style: 'margin:0' }, sh.name), h('label', { class: 'sm' }, h('input', { type: 'checkbox', onchange: (e) => { window.__mzOnly = e.target.checked; draw(); } }), ' 只看有问题的')),
          h('div', { class: 'mute sm' }, `最右两列按 ${sets} 套重新算（单套量×${sets}）；底色=有问题（红>橙>黄），问题写在最后一列。`),
          h('table', { class: 'sm' }, h('tr', null, [...hd.slice(0, 13), `${sets}套数量`, `${sets}套重量kg`, '问题'].map((x) => h('th', null, x))),
            rows.filter((r) => !window.__mzOnly || r.flags.length).map((r) => { const top = RK.find((k) => r.flags.some((f) => f[0] === k)); const per = ci >= 0 ? num(r.row[ci]) : null, wt = wi >= 0 ? num(r.row[wi]) : null;
              return h('tr', { style: `${top ? 'background:' + BG[top] : ''}${r.black ? ';outline:2px solid #d33' : ''}${r.std ? ';color:#999' : ''}` }, ...r.row.slice(0, 13).map((x) => h('td', null, x)), h('td', { class: 'n' }, per != null ? f2(per * sets) : ''), h('td', { class: 'n' }, per != null && wt != null ? f2(per * sets * wt) : ''), h('td', { class: 'sm' }, r.flags.map((f2_) => h('div', null, f2_[1])))); }))));
      }
    };
    const prodBox = h('div', { class: 'card' }, h('div', { class: 'mute' }, '黑件生产图纸加载中…'));
    (async () => { let fl2 = []; try { const r = await fetch('/api/files?prefix=' + encodeURIComponent(`prod/${pcode}/`), { credentials: 'same-origin' }); if (r.ok) fl2 = (await r.json()).files || []; } catch (e) { /* */ }
      const nm = (f) => f.key.split('/').pop(); const pdf = fl2.filter((f) => /黑件_生产图汇总.*\.pdf$/.test(f.key)).sort((a, b) => a.key < b.key ? 1 : -1)[0], xl = fl2.filter((f) => /黑件_生产总清单.*\.xlsx$/.test(f.key)).sort((a, b) => a.key < b.key ? 1 : -1)[0], cad = fl2.filter((f) => /\/CAD\/.*\.dxf$/.test(f.key));
      if (!pdf && !xl) { prodBox.replaceChildren(h('div', { class: 'mute' }, '黑件生产图纸还没有上传。')); return; }
      prodBox.replaceChildren(h('h3', { style: 'margin:0 0 6px' }, '黑件(焊接件)生产图纸与清单（按生产单 37 个序号，4 套）'),
        h('div', { class: 'row', style: 'gap:8px;flex-wrap:wrap' }, pdf ? h('a', { class: 'btn sm', href: fk(pdf.key), target: '_blank' }, '打开汇总 PDF（每页一个零件，有书签）') : null, pdf ? h('a', { class: 'btn sm', href: fk(pdf.key), download: nm(pdf) }, '下载 PDF') : null, xl ? h('a', { class: 'btn sm', href: fk(xl.key), download: nm(xl) }, '下载总清单 Excel（含状态/缺图）') : null, h('span', { class: 'mute sm' }, `${nm(pdf || xl)}　·　CAD 一零件一张图（1:1）共 ${cad.length} 个`)),
        cad.length ? h('details', { style: 'margin-top:6px' }, h('summary', null, '单个零件 CAD（DXF）下载'), h('div', { style: 'columns:2;font-size:13px;margin-top:4px' }, cad.sort((a, b) => a.key < b.key ? -1 : 1).map((f) => h('div', null, h('a', { href: fk(f.key), download: nm(f) }, nm(f).replace(/\.dxf$/, '')))))) : null,
        pdf ? h('details', { style: 'margin-top:6px' }, h('summary', null, '在页面里直接翻看汇总 PDF'), h('iframe', { src: fk(pdf.key), style: 'width:100%;height:80vh;border:1px solid #ccd' })) : null); })();
    mount(shell('#/mz', h('div', { class: 'row' }, h('h2', { class: 'grow' }, '生产对账'), h('span', { class: 'mute sm' }, `来源：${d.file}`)), prodBox, head, body)); draw();
  }

  // ---------- 拆图状态明细：拆图/建模中有问题、缺失的全部汇总 ----------
  async function viewSplit(pcode) {
    const pj = await api('/projects'); pcode = pcode || 'CAB210'; const j = await api('/splitstatus?project=' + encodeURIComponent(pcode));
    const LV = { 严重: '#ffd9d9', 一般: '#fff6bf', 提示: '#eef1f5' }; const sel = h('select', { onchange: (e) => go('#/split/' + e.target.value) }, pj.projects.map((p) => h('option', { value: p.code, selected: p.code === pcode }, p.name)));
    let ft = '', fl = '', fa = '', q = ''; const body = h('div'); const types = Object.keys(j.by_type);
    const draw = () => { const rs = j.items.filter((x) => (!ft || x.type === ft) && (!fl || x.level === fl) && (!fa || x.asm_code === fa) && (!q || (x.drawing_no + x.name + x.detail).includes(q))); const ord = { 严重: 0, 一般: 1, 提示: 2 }; rs.sort((a, b) => ord[a.level] - ord[b.level]);
      body.replaceChildren(h('div', { class: 'mute sm' }, `显示 ${rs.length} / ${j.items.length} 条`), h('table', { class: 'sm' }, h('tr', null, ['等级', '问题类型', '总成', '图号', '名称', '问题说明', '来源'].map((x) => h('th', null, x))),
        rs.map((x) => h('tr', { style: `background:${LV[x.level]}` }, h('td', { style: 'white-space:nowrap' }, x.level), h('td', { style: 'white-space:nowrap' }, x.type), h('td', null, x.asm_code ? h('a', { href: '#/dwg/a' + x.asm_id }, `${x.asm_name || ''} ${x.asm_code}`) : '—'), h('td', { style: 'white-space:nowrap' }, x.part_id ? h('a', { href: '#/dwg/' + x.part_id }, x.drawing_no || '—') : x.drawing_no || '—'), h('td', null, x.name), h('td', null, x.detail), h('td', { class: 'sm mute', style: 'white-space:nowrap' }, x.source))))); };
    const mk = (opts, set) => h('select', { onchange: (e) => { set(e.target.value); draw(); } }, opts);
    const fb = h('div', { class: 'row noprint', style: 'gap:8px;flex-wrap:wrap' }, mk([h('option', { value: '' }, '全部类型'), ...types.map((t) => h('option', { value: t }, `${t}（${j.by_type[t].n}）`))], (v) => (ft = v)), mk([h('option', { value: '' }, '全部等级'), ...['严重', '一般', '提示'].map((t) => h('option', { value: t }, t))], (v) => (fl = v)),
      mk([h('option', { value: '' }, '全部总成'), ...j.asms.filter((a) => a.issues).map((a) => h('option', { value: a.code }, `${a.name || ''} ${a.code}（${a.issues}）`))], (v) => (fa = v)), h('input', { placeholder: '搜图号/名称/说明', oninput: (e) => { q = e.target.value; draw(); } }));
    const nm = j.asms.reduce((s, a) => s + a.modeled, 0), np = j.asms.reduce((s, a) => s + a.parts, 0);
    mount(shell('#/split', h('div', { class: 'row' }, h('h2', { class: 'grow' }, '拆图状态明细'), sel, h('button', { class: 'btn sm', onclick: () => download(`${pcode}_拆图状态明细.csv`, csv(['等级', '问题类型', '总成', '图号', '名称', '问题说明', '来源'], j.items.map((x) => [x.level, x.type, x.asm_code, x.drawing_no, x.name, x.detail, x.source]))) }, '导出(Excel可开)'), h('button', { class: 'btn sm ghost', onclick: () => print() }, '打印')),
      h('div', { class: 'card' }, h('b', { class: 'kpi' }, `${j.total} 条`), `　其中严重 ${j.severe} 条；自制件已建模 ${nm}/${np}` + (j.p3d ? `；零件三维按图自动重建并验收通过 ${j.p3d.pass}/${j.p3d.total} 张图` : ''), h('div', { style: 'margin-top:6px' }, types.map((t) => h('span', { class: 'tag', style: `margin:2px 6px 2px 0;${j.by_type[t].严重 ? 'background:#ffd9d9' : ''}` }, `${t} ${j.by_type[t].n}`)))),
      fb, h('div', { class: 'card', style: 'overflow:auto' }, body))); draw();
  }

  // ---------- BOM：全部零件按总成列出，信息不全/不确定的用颜色标出 ----------
  async function viewBom(pcode) {
    const pj = await api('/projects'); pcode = pcode || 'CAB210'; const j = await api('/bom?project=' + encodeURIComponent(pcode));
    const COL = { red: ['#ffd9d9', '数据缺失'], orange: ['#ffe3c2', '无零件图·需补画'], yellow: ['#fff6bf', '需核对'], blue: ['#d9ecff', '未建模'] }; const KN = { part: '自制件', assembly: '组焊件', standard: '标准件', purchased: '外购件' };
    const sel = h('select', { onchange: (e) => go('#/bom/' + e.target.value) }, pj.projects.map((p) => h('option', { value: p.code, selected: p.code === pcode }, p.name)));
    const on = { red: true, orange: true, yellow: true, blue: true }; let only = false; const body = h('div'); const cnt = {}; j.rows.forEach((r) => { new Set(r.flags.map((x) => x[0])).forEach((k) => (cnt[k] = (cnt[k] || 0) + 1)); });
    const rank = ['red', 'orange', 'yellow', 'blue'], top = (r) => rank.find((k) => r.flags.some((x) => x[0] === k));
    const draw = () => {
      const groups = new Map(); j.rows.forEach((r) => { const k = r.asm_code || '—'; if (!groups.has(k)) groups.set(k, { name: r.asm_name, rows: [] }); groups.get(k).rows.push(r); });
      body.replaceChildren(...[...groups.entries()].map(([code, g]) => { const rs = g.rows.filter((r) => !only || r.flags.some((x) => on[x[0]]));
        if (!rs.length) return null;
        return h('div', { class: 'card' }, h('h3', { style: 'margin:0 0 6px' }, `${g.name || code}　${code}`, h('span', { class: 'mute sm' }, `　${rs.length} 行`)),
          h('table', { class: 'sm' }, h('tr', null, ['序', '图号', '名称', '类型', '材料/规格', '板厚', '数', '单重kg', '外形', '下料', '上级', '问题'].map((x) => h('th', null, x))),
            rs.map((r, i) => { const t = top(r); return h('tr', { style: t ? `background:${COL[t][0]}` : r.kind === 'standard' || r.kind === 'purchased' ? 'color:#777' : '' },
              h('td', null, i + 1), h('td', { style: 'white-space:nowrap' }, r.drawing_no ? h('a', { href: '#/dwg/' + r.id }, r.drawing_no) : '—'), h('td', null, r.name === 'None' ? '—' : r.name), h('td', null, KN[r.kind] || r.kind), h('td', null, [r.material, r.spec].filter(Boolean).join(' ')), h('td', { class: 'n' }, r.thickness || ''), h('td', { class: 'n' }, r.qty),
              h('td', { class: 'n' }, r.unit_weight ?? ''), h('td', { class: 'n' }, r.dim ? r.dim.join('×') : ''), h('td', { class: 'n' }, r.blank ? r.blank.join('×') : ''), h('td', { class: 'sm mute' }, r.parent_no || ''),
              h('td', { class: 'sm' }, r.flags.map((x) => h('div', { style: `border-left:4px solid ${{ red: '#d33', orange: '#e67e00', yellow: '#c9a400', blue: '#2a7fd0' }[x[0]]};padding-left:4px;margin:1px 0` }, x[1])))); }))); }));
    };
    const leg = h('div', { class: 'row noprint', style: 'gap:8px;flex-wrap:wrap' }, Object.entries(COL).map(([k, [bg, t]]) => h('label', { style: `background:${bg};padding:3px 8px;border-radius:6px` }, h('input', { type: 'checkbox', checked: true, onchange: (e) => { on[k] = e.target.checked; draw(); } }), ` ${t}（${cnt[k] || 0} 行）`)),
      h('label', null, h('input', { type: 'checkbox', onchange: (e) => { only = e.target.checked; draw(); } }), ' 只看有问题的'));
    // 模板格式 BOM（按 RJ 给的 TB26-25 模板：层级/件号/图号/名称/单数/总数/单位/单重/总重/材质/表面处理/位置/分类/备注）
    const tplBox = h('div', { class: 'card' }, h('div', { class: 'mute' }, '模板格式 BOM 加载中…'));
    (async () => {
      let t = null; try { const r = await fetch('/api/file?key=' + encodeURIComponent(`prod/${pcode}/bom_tpl.json`)); if (r.ok) t = await r.json(); } catch (e) { /* */ }
      if (!t) { tplBox.replaceChildren(h('div', { class: 'mute' }, '这个项目还没有生成模板格式 BOM。')); return; }
      let fcls = '', q = '';
      const cls = [...new Set(t.rows.map((r) => r.cls))]; const tb = h('div', { style: 'max-height:70vh;overflow:auto' });
      const draw3 = () => { const rs = t.rows.filter((r) => (!fcls || r.cls === fcls) && (!q || (r.no + r.name).toLowerCase().includes(q)));
        tb.replaceChildren(h('table', { class: 'sm', style: 'white-space:nowrap;min-width:1100px' }, h('tr', null, ['层级', '件号', '图号', '名称', '单数', '总数', '单位', '单重kg', '总重kg', '材质', '表面处理', '位置', '分类', '备注'].map((x) => h('th', null, x))),
          rs.map((r) => h('tr', { style: r.level === 0 ? 'background:#dfe9f7;font-weight:bold' : r.level === 1 ? 'background:#eef3fb;font-weight:bold' : '' }, h('td', null, r.level), h('td', null, r.jno), h('td', { style: 'white-space:nowrap' }, r.no), h('td', { style: `padding-left:${8 + r.level * 16}px` }, r.name), h('td', { class: 'n' }, r.n), h('td', { class: 'n' }, r.n), h('td', null, r.unit),
            h('td', { class: 'n' }, r.level === 2 ? (r.kg ?? '') : ''), h('td', { class: 'n' }, r.kg == null ? '' : r.level === 2 ? Math.round(r.kg * r.n * 100) / 100 : r.kg), h('td', null, r.mat), h('td', null, r.surf), h('td', null, r.pos), h('td', null, r.cls), h('td', { class: 'sm mute' }, r.note))))); };
      tplBox.replaceChildren(h('div', { class: 'row', style: 'gap:8px;flex-wrap:wrap' }, h('h3', { class: 'grow', style: 'margin:0' }, t.title), h('select', { onchange: (e) => { fcls = e.target.value; draw3(); } }, h('option', { value: '' }, '全部分类'), cls.map((c) => h('option', { value: c }, c))), h('input', { placeholder: '搜图号/名称', oninput: (e) => { q = e.target.value.toLowerCase(); draw3(); } }),
        h('a', { class: 'btn sm', href: '/api/file?key=' + encodeURIComponent(`prod/${pcode}/港南项目_BOM_v1.xlsx`), download: '港南项目_BOM_v1.xlsx' }, '下载 Excel（模板格式）')), h('div', { class: 'mute sm' }, '层级 0=整台总装，1=总成，2=零件；数量为每台套；紧固件已删。下面灰色是原来的"问题检查版"BOM。'), tb); draw3();
    })();
    mount(shell('#/bom', tplBox, h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'BOM（全部零件，颜色标出不清楚的位置）'), sel, h('button', { class: 'btn sm', onclick: () => download(`${pcode}_BOM.csv`, csv(['总成', '图号', '名称', '类型', '材料', '规格', '板厚', '数量', '单重kg', '外形', '下料', '上级图号', '问题'], j.rows.map((r) => [r.asm_code, r.drawing_no, r.name, KN[r.kind] || r.kind, r.material, r.spec, r.thickness, r.qty, r.unit_weight, r.dim ? r.dim.join('×') : '', r.blank ? r.blank.join('×') : '', r.parent_no, r.flags.map((x) => x[1]).join('；')]))) }, '导出(Excel可开)'), h('button', { class: 'btn sm ghost', onclick: () => print() }, '打印')),
      h('div', { class: 'mute sm' }, `共 ${j.rows.length} 行。底色按最严重的问题着色：红＞橙＞黄＞蓝；灰字是标准件/外购件。`), leg, body)); draw();
  }

  // ---------- 原图：每个项目的全部原 PDF 按原文件夹顺序合成合集，核对用 ----------
  async function viewOrig(pcode) {
    const pj = await api('/projects'); pcode = pcode || 'CAB210'; const fk = (k) => '/api/file?key=' + encodeURIComponent(k);
    const sel = h('select', { onchange: (e) => go('#/orig/' + e.target.value) }, pj.projects.map((p) => h('option', { value: p.code, selected: p.code === pcode }, p.name)));
    let ix = null; try { const r = await fetch(fk(`orig/${pcode}/index.json`), { credentials: 'same-origin' }); if (r.ok) ix = await r.json(); } catch (e) { /* 还没有 */ }
    const view = h('div'); let cur = 0; const vbar = h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap;margin:6px 0' });
    const show = (vi, page) => {
      cur = vi; const v = ix.volumes[vi];
      view.replaceChildren(h('iframe', { src: fk(v.key) + '#page=' + (page || 1) + '&view=FitH', style: 'width:100%;height:calc(100vh - 150px);min-height:600px;border:1px solid #ccd;background:#fff' }));
      vbar.replaceChildren(...ix.volumes.map((x, i) => h('button', { class: 'btn sm' + (i === vi ? '' : ' ghost'), onclick: () => show(i, 1) }, `${x.name}（${x.items.length} 张）`)), h('a', { class: 'btn sm ghost', href: fk(v.key), download: '', style: 'text-decoration:none' }, '下载本册'));
    };
    const idx = ix ? h('details', { class: 'card noprint' }, h('summary', null, `按图号跳转（共 ${ix.total} 张）`), ix.volumes.map((v, vi) => h('div', { class: 'sm', style: 'margin-top:6px;line-height:1.9' }, h('b', null, v.name + '　'), v.items.map((it, i) => [h('a', { href: 'javascript:void 0', onclick: () => show(vi, it.page), title: `第 ${it.page} 页` }, `${i + 1}.${it.name}`), '　'])))) : null;
    mount(shell('#/orig', h('div', { class: 'row' }, h('h2', { class: 'grow' }, '原图（整个项目的全部 PDF，统一 A3 大小，从上往下连续翻看）'), sel),
      !ix ? h('div', { class: 'card mute' }, '这个项目的原图合集还在生成，稍后刷新。') : h('div', null, vbar, view, idx)));
    if (ix) show(0, 1);
  }

  // ---------- 首页：按角色（老板/厂长/设计师）直接展示各自要看的内容 ----------
  async function viewHome(pcode, tab) {
    const pj = await api('/projects'); pcode = pcode || 'CAB210';
    const view = tab || ({ boss: 'boss', manager: 'mgr', tech: 'tech' }[me.role] || 'boss');
    const sel = h('select', { onchange: (e) => go(`#/home/${e.target.value}/${view}`) }, pj.projects.map((p) => h('option', { value: p.code, selected: p.code === pcode }, p.name)));
    const tabs = me.role === 'admin' ? h('div', { class: 'row', style: 'gap:6px' }, [['boss', '老板看到的'], ['mgr', '厂长看到的'], ['tech', '设计师看到的']].map(([k, t]) => h('a', { class: 'btn sm' + (k === view ? '' : ' ghost'), href: `#/home/${pcode}/${k}`, style: 'text-decoration:none' }, t))) : null;
    const [dash, st, td, rep, dw] = await Promise.all([api('/dashboard'), api('/projstats?project=' + pcode), api('/todos?project=' + pcode), api('/report'), api('/drawings?project=' + pcode).catch(() => ({ assemblies: [] }))]);
    const dp = dash.projects.find((p) => p.code === pcode) || { trades: [] }; const proj = pj.projects.find((p) => p.code === pcode) || {};
    const items = td.items; const open = items.filter((x) => !x.done); const fk = (k) => '/api/file?key=' + encodeURIComponent(k);
    const tn = (c) => (TRADES.find((t) => t.code === c) || {}).name || c; const todayOut = Object.fromEntries((dash.today || []).map((o) => [o.trade, o.n]));
    const bar = (a, b) => h('div', { style: 'background:#e8ecf3;border-radius:4px;height:10px;min-width:120px' }, h('div', { style: `background:#3a7bd5;height:10px;border-radius:4px;width:${b ? Math.min(100, Math.round(100 * a / b)) : 0}%` }));
    const days = proj.due ? Math.ceil((new Date(proj.due) - new Date()) / 864e5) : null;
    // 汇报表单
    const myRep = rep.reports.find((r) => r.uid === me.id) || {}; const rd = h('textarea', { rows: 3, placeholder: '今天完成了什么（一行一条）', style: 'width:100%' }, myRep.done || ''); const rh = h('textarea', { rows: 2, placeholder: '需要老板协助解决的事（没有就空着）', style: 'width:100%' }, myRep.help || '');
    const repForm = ['admin', 'manager', 'tech'].includes(me.role) ? h('div', { class: 'card' }, h('h3', null, '今日工作汇报（' + rep.date + '）'), rd, rh, h('button', { class: 'btn', style: 'margin-top:6px', onclick: async () => { try { await api('/report', { body: { done: rd.value, help: rh.value } }); toast('已提交'); route(); } catch (e) { fail(e); } } }, '提交今天的汇报'), h('div', { class: 'mute sm' }, '提交后老板首页马上能看到；同一天可以反复改。')) : null;
    const repShow = h('div', { class: 'card' }, h('h3', null, '各部门今日工作汇报'), rep.reports.length ? rep.reports.map((r) => h('div', { style: 'margin:6px 0;padding:6px 8px;border-left:3px solid #3a7bd5;background:#f6f8fc' }, h('b', null, `${r.dept}·${r.name}`), h('span', { class: 'mute sm' }, '  ' + fmtT(r.ts)), h('div', { style: 'white-space:pre-wrap' }, '完成：' + (r.done || '（未填）')), r.help ? h('div', { style: 'white-space:pre-wrap;color:#b03030' }, '需要老板协助：' + r.help) : null)) : h('div', { class: 'mute' }, '今天还没人提交汇报（厂长/设计师在自己首页底部填写）。'), h('div', { class: 'mute sm' }, '系统自动统计今日车间完成：' + (Object.keys(todayOut).length ? Object.entries(todayOut).map(([c, n]) => `${tn(c)} ${n}`).join('、') : '暂无登记')));
    // ---- 老板 ----
    const boss = () => {
      const ld = (k) => { try { return +localStorage.getItem('px_' + k) || null; } catch (e) { return null; } }; const P = { mat: ld('mat') || 6.5, work: ld('work') || 2.0, galv: ld('galv') || 1.2 };
      const kind = Object.fromEntries(st.by_kind.map((x) => [x.name, x])); const kg = (kind['自制零件'] || {}).kg || 0; const galv = (st.by_route.find((x) => x.name.startsWith('镀锌')) || {}).kg || 0;
      const out = h('div'); const inp = (k, lab) => h('label', { class: 'sm' }, lab, h('input', { type: 'number', step: '0.1', value: P[k], style: 'width:70px;margin:0 10px 0 4px', onchange: (e) => { P[k] = +e.target.value || 0; try { localStorage.setItem('px_' + k, P[k]); } catch (x) { /* */ } calc(); } }));
      const calc = () => { const m = kg * P.mat, w = kg * P.work, g = galv * P.galv; out.replaceChildren(h('div', { style: 'font-size:15px' }, `材料 ${Math.round(m / 1e4 * 10) / 10} 万 ＋ 加工 ${Math.round(w / 1e4 * 10) / 10} 万 ＋ 镀锌 ${Math.round(g / 1e4 * 10) / 10} 万 ＝ `, h('b', { style: 'font-size:20px' }, `${Math.round((m + w + g) / 1e4 * 10) / 10} 万元`), '（粗估，不含标准件/外购件/运费）')); };
      calc(); const mats = (dw.assemblies || []).filter((a) => a.has_model && !/^LOOSE/.test(a.code)).slice(0, 18);
      return h('div', null,
        h('div', { class: 'card' }, h('div', { class: 'row' }, h('h3', { class: 'grow', style: 'margin:0' }, proj.name || pcode), h('a', { class: 'btn sm ghost', href: '#/proj/' + pcode, style: 'text-decoration:none' }, '请购/发货明细'), h('a', { class: 'btn sm ghost', href: '#/mz/' + pcode, style: 'text-decoration:none' }, '生产对账')),
          h('div', { class: 'row', style: 'gap:24px;margin-top:8px;flex-wrap:wrap' }, [['总成', proj.n_asm], ['零件种类', proj.n_parts], ['总重(自制)', Math.round(kg / 10) / 100 + ' 吨'], ['完成进度', (dp.pct || 0) + '%'], ['交期', proj.due ? `${proj.due}${days != null ? `（还剩 ${days} 天）` : ''}` : '未设置'], ['待解决事项', `${open.length} 件`]].map(([a, b]) => h('div', null, h('div', { class: 'mute sm' }, a), h('div', { style: 'font-size:20px;font-weight:700' }, b ?? '—'))))),
        h('div', { class: 'card' }, h('h3', null, '要买多少钱的材料 / 成本估算'), h('div', { class: 'mute sm' }, `自制件总重 ${Math.round(kg)} kg，其中要镀锌 ${Math.round(galv)} kg。下面单价按行情随手改（只存在你自己的浏览器）：`), h('div', { class: 'row', style: 'margin:6px 0' }, inp('mat', '钢材 元/kg'), inp('work', '加工 元/kg'), inp('galv', '镀锌 元/kg')), out),
        h('div', { class: 'card' }, h('h3', null, '进展到哪一步了'), h('table', null, dp.trades.map((t) => h('tr', null, h('td', null, tn(t.trade)), h('td', null, bar(t.done, t.req)), h('td', { class: 'n' }, `${t.done}/${t.req}`), h('td', { class: 'n mute sm' }, todayOut[t.trade] ? '今日+' + todayOut[t.trade] : ''))))),
        repShow,
        mats.length ? h('div', { class: 'card' }, h('h3', null, '三维模型缩略图（点开看三维）'), h('div', { style: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px' }, mats.map((a) => h('a', { href: `/viewer.html?asm=${a.id}`, target: '_blank', style: 'text-decoration:none;color:inherit' }, h('div', { style: 'border:2px solid #4caf50;border-radius:6px;overflow:hidden;background:#fff' }, h('img', { src: fk(`thumb/${pcode}/3d_${a.code}.jpg`), loading: 'lazy', style: 'width:100%;height:100px;object-fit:contain', onerror: (e) => { e.target.style.display = 'none'; } }), h('div', { class: 'sm', style: 'padding:2px 6px' }, a.name || a.code))))) ) : null,
        open.length ? h('div', { class: 'card' }, h('h3', null, `等待解决的事项（共 ${open.length} 件，最近 8 件）`), open.slice(0, 8).map((x) => h('div', { class: 'sm', style: 'margin:3px 0' }, `· [${x.dept}] ${x.text}`))) : null);
    };
    // ---- 厂长 ----
    const mgr = () => h('div', null,
      h('div', { class: 'card' }, h('h3', null, '今天要干的活（点进去直接是自己的清单）'), h('div', { class: 'row', style: 'gap:8px;flex-wrap:wrap' }, dp.trades.filter((t) => t.req).map((t) => h('a', { class: 'btn', href: '#/list/' + t.trade, style: 'text-decoration:none' }, `${tn(t.trade)}  ${t.done}/${t.req}`, todayOut[t.trade] ? `  今日+${todayOut[t.trade]}` : '')))),
      h('div', { class: 'card' }, h('h3', null, '各工序进度'), h('table', null, dp.trades.map((t) => h('tr', null, h('td', null, tn(t.trade)), h('td', null, bar(t.done, t.req)), h('td', { class: 'n' }, `${t.done}/${t.req}`))))),
      h('div', { class: 'card' }, h('h3', null, '常用入口'), h('div', { class: 'row', style: 'gap:8px;flex-wrap:wrap' }, [['#/mz/' + pcode, '生产对账（黑件/镀锌/外协）'], ['#/cls/' + pcode, '分类清单·外协车铣件'], ['#/proj/' + pcode, '请购单·排料·发货估算'], ['#/laser', '激光排版'], ['#/list/PURCH', '到货验收'], ['#/drawings/' + pcode, '图纸/三维'], ['#/orig/' + pcode, '原图']].map(([hr, t]) => h('a', { class: 'btn ghost', href: hr, style: 'text-decoration:none' }, t)))),
      h('div', { class: 'card' }, h('h3', null, `车间相关待办（${open.filter((x) => x.dept !== '设计').length}）`), open.filter((x) => x.dept !== '设计').length ? open.filter((x) => x.dept !== '设计').slice(0, 15).map((x) => h('div', { class: 'sm', style: 'margin:3px 0' }, `· [${x.dept}] ${x.text}`)) : h('div', { class: 'mute' }, '暂无。设计师/管理员可在「设计师看到的」里新增。')),
      h('div', { class: 'card' }, h('h3', null, '图纸缺口提醒'), h('div', { class: 'sm' }, `缺零件图相关待办 ${open.filter((x) => x.kind === 'missing').length} 件、审图疑问 ${open.filter((x) => x.kind === 'review').length} 件还没解决 —— 这些会影响下料/排产，设计师处理后会自动消失。`)),
      repForm, repShow);
    // ---- 设计师 ----
    const tech = () => {
      const g = { missing: items.filter((x) => x.kind === 'missing'), review: items.filter((x) => x.kind === 'review'), comm: items.filter((x) => x.kind === 'comm') };
      const upload = (it) => { const fi = h('input', { type: 'file', accept: '.pdf,.zip', multiple: true, style: 'display:none' }); fi.onchange = async () => { const names = []; for (const f of fi.files) { await new Promise((res) => { const x = new XMLHttpRequest(); x.open('POST', `/api/jobs/upload?project=${encodeURIComponent(pcode)}&name=${encodeURIComponent(f.name)}&batch=${encodeURIComponent('补图-' + (it.drawing_no || ''))}&sets=1`); x.onload = () => { names.push(f.name); res(); }; x.onerror = res; x.send(f); }); } await api('/todos', { body: { project: pcode, id: it.id, done: true, note: names.length ? '已上传：' + names.join('、') : '', file: names[0] || null } }); toast('已更新，后台正在识图入库'); route(); }; document.body.append(fi); fi.click(); };
      const row = (it) => h('tr', { style: it.done ? 'opacity:.55' : '' }, h('td', null, h('input', { type: 'checkbox', checked: !!it.done, onchange: async (e) => { try { if (e.target.checked && it.kind === 'missing') { e.target.checked = false; if (confirm('这张图拿到了吗？点「确定」选择文件上传（PDF），上传后自动勾上并更新系统。')) upload(it); return; } let note = it.note; if (e.target.checked && it.kind === 'review') { const n = prompt('怎么解决的？（可不填）', it.note || ''); if (n !== null) note = n; } await api('/todos', { body: { project: pcode, id: it.id, done: e.target.checked, note } }); route(); } catch (x) { fail(x); } } })), h('td', null, it.text, it.note ? h('div', { class: 'sm', style: 'color:#2a7a2a' }, '✔ ' + it.note + (it.done_by ? `（${it.done_by}）` : '')) : null), h('td', { class: 'sm' }, it.ask || ''), h('td', { class: 'sm' }, it.dept));
      const blk = (title, arr) => h('div', { class: 'card' }, h('div', { class: 'row' }, h('h3', { class: 'grow', style: 'margin:0' }, `${title}（未解决 ${arr.filter((x) => !x.done).length} / 共 ${arr.length}）`)), arr.length ? h('table', { class: 'sm' }, h('tr', null, ['完成', '内容', '找谁/怎么办', '部门'].map((x) => h('th', null, x))), [...arr.filter((x) => !x.done), ...arr.filter((x) => x.done)].slice(0, 60).map(row)) : h('div', { class: 'mute' }, '没有'));
      const nt = h('input', { placeholder: '新增一件要沟通的事（如：采购 T100 螺栓规格不明）', style: 'flex:1;min-width:220px' }), nd = h('select', null, ['设计', '采购', '车间', '老板', '甲方'].map((d) => h('option', null, d))), na = h('input', { placeholder: '找谁/怎么办', style: 'width:160px' });
      return h('div', null,
        h('div', { class: 'card' }, h('h3', null, '图纸审图情况'), h('div', { class: 'row', style: 'gap:24px;flex-wrap:wrap' }, [['缺零件图', g.missing], ['审图/图纸疑问', g.review], ['其它沟通事项', g.comm]].map(([t, a]) => h('div', null, h('div', { class: 'mute sm' }, t), h('div', { style: 'font-size:20px;font-weight:700' }, `${a.filter((x) => x.done).length}/${a.length} 已解决`)))), h('div', { class: 'mute sm', style: 'margin-top:4px' }, '解决了就在前面打勾，后台自动更新结果；缺零件图的，打勾时会弹出选择文件，上传新图纸后系统自动识图入库。')),
        blk('缺零件图 —— 要找谁要', g.missing), blk('审图/图纸疑问 —— 要和谁沟通', g.review), blk('其它沟通事项', g.comm),
        h('div', { class: 'card' }, h('h3', null, '新增待办'), h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' }, nt, nd, na, h('button', { class: 'btn', onclick: async () => { if (!nt.value.trim()) return; try { await api('/todos', { body: { project: pcode, add: { kind: 'comm', dept: nd.value, text: nt.value, ask: na.value } } }); route(); } catch (e) { fail(e); } } }, '添加'))), repForm);
    };
    mount(shell('#/home', h('div', { class: 'row' }, h('h2', { class: 'grow' }, ({ boss: '老板首页', mgr: '厂长首页', tech: '设计师首页' })[view]), sel), tabs, ({ boss, mgr, tech })[view]()));
  }

  // ---------- 项目 / BOM 导入 ----------
  async function viewProjects() {
    const j = await api('/projects');
    const f = { pc: h('input', { placeholder: '项目号 如 HPYWS' }), pn: h('input', { placeholder: '项目名 如 黄平一碗水' }), ac: h('input', { placeholder: '总成号 如 T6-MAAN' }), an: h('input', { placeholder: '总成名 如 马鞍总成' }), sets: h('input', { type: 'number', value: 1, style: 'width:80px' }), due: h('input', { type: 'date' }),
      body: h('textarea', { rows: 8, placeholder: '图号,名称,规格,材料,每套数量,单重kg,工序（用>连接，如 激光切割>折弯>焊接>打磨>镀锌>检验）,备注' }) };
    const sample = '图号,名称,规格,材料,每套数量,单重kg,工序,备注\nTAD0H-BW0571A,左侧板,钢板t10,Q235B,1,43.24,激光切割>折弯>焊接>打磨>镀锌>检验,折弯件\nXTZ00-00001A001,固定柱,Φ40×L75,同筒体,6,0.59,下料>车削>镀锌>焊接,';
    const doImport = async () => {
      try {
        const lines = f.body.value.trim().split(/\r?\n/).filter(Boolean); const rows = lines.slice(/图号/.test(lines[0]) ? 1 : 0).map((l) => l.split(/,|\t/).map((s) => s.trim()));
        const code = (n) => { const t = TRADES.find((t) => t.code === n || t.name === n || t.name.startsWith(n)); if (!t) throw new Error('工种名不认识：' + n); return t.code; };
        const parts = rows.map((r, i) => ({ part_no: `${f.pc.value}-${f.ac.value}-${String(i + 1).padStart(2, '0')}`, drawing_no: r[0], name: r[1], spec: r[2], material: r[3], qty: +r[4] || 1, unit_weight: +r[5] || null, route: (r[6] || '').split(/>|＞|→/).map((s) => s.trim()).filter(Boolean).map(code), note: r[7] || '' }));
        const res = await api('/import', { body: { project: { code: f.pc.value, name: f.pn.value, due: f.due.value || null }, assembly: { code: f.ac.value, name: f.an.value }, sets: +f.sets.value || 1, parts } });
        toast(`导入完成：新增 ${res.added}，更新 ${res.updated}`); route();
      } catch (e) { fail(e); }
    };
    mount(shell('#/projects', h('h2', null, '项目'),
      j.projects.map((p) => h('div', { class: 'card' }, h('div', { class: 'row' }, h('b', { class: 'grow' }, p.code + ' ' + p.name), h('span', { class: 'mute' }, `${p.n_asm} 个总成 · ${p.n_parts} 种零件`), ['admin', 'tech', 'boss'].includes(me.role) ? h('a', { class: 'btn ghost sm', href: '#/req/' + p.code, style: 'text-decoration:none' }, '全项目请购单') : null), p.assemblies.map((a) => h('div', { class: 'row', style: 'margin-top:6px' }, h('span', { class: 'grow' }, a.code + ' ' + a.name + (a.sets > 1 ? ` ×${a.sets}套` : '')), a.model_type ? h('a', { class: 'btn ghost sm', target: '_blank', href: '/viewer.html?mode=boss&asm=' + a.id, style: 'text-decoration:none' }, '三维进度') : h('span', { class: 'tag' }, '无模型'), h('a', { class: 'btn ghost sm', href: '#/dwg/a' + a.id, style: 'text-decoration:none' }, '图纸小清单'), ['admin', 'tech', 'boss'].includes(me.role) ? h('a', { class: 'btn ghost sm', href: `#/req/${p.code}/${a.id}`, style: 'text-decoration:none' }, '材料请购单') : null, ['admin', 'tech', 'boss'].includes(me.role) && a.model_type ? h('a', { class: 'btn ghost sm', target: '_blank', href: `/viewer.html?mode=boss&asm=${a.id}&open=ship`, style: 'text-decoration:none' }, '发货估算') : null)))),
      ['admin', 'tech'].includes(me.role) ? h('div', { class: 'card' }, h('h3', null, '导入清单（从表格粘贴）'), h('div', { class: 'mute sm' }, '从 Excel 复制表格粘贴即可（也可由设计师电脑上传 PDF 后由后端自动生成）。同项目号+总成号+行序重复导入 = 更新。'),
        h('div', { class: 'row' }, f.pc, f.pn, f.ac, f.an, '套数', f.sets, f.due), f.body, h('div', { class: 'row' }, h('button', { class: 'btn', onclick: doImport }, '导入'), h('button', { class: 'btn ghost', onclick: () => { f.body.value = sample; f.pc.value = f.pc.value || 'DEMO'; f.pn.value = f.pn.value || '演示项目'; f.ac.value = f.ac.value || 'A1'; f.an.value = f.an.value || '演示总成'; } }, '填入示例'))) : null));
  }


  // ---------- 图纸：每张图纸一页（这张图的三维模型 + 这张图自己的小清单） ----------
  const chip = (t) => h('span', { class: 'ch', style: `background:${t.done >= t.req ? '#2f9e4f' : t.done > 0 ? '#c9a21a' : '#b3403a'}` }, `${String(t.name).replace(/\(.*\)/, '')} ${t.done}/${t.req}`);
  const legend = () => h('span', { class: 'mute sm' }, '工序颜色：', h('span', { class: 'ch', style: 'background:#2f9e4f' }, '已完成'), h('span', { class: 'ch', style: 'background:#c9a21a' }, '做了一部分'), h('span', { class: 'ch', style: 'background:#b3403a' }, '未做'));
  function mdLite(t) {
    const out = []; let tb = null, ul = null; const inl = (x) => { const sp = h('span'); String(x).split(/\*\*(.+?)\*\*/).forEach((v, i) => sp.append(i % 2 ? h('b', null, v) : v)); return sp; };
    for (const l of String(t).split('\n')) {
      if (/^\|/.test(l)) { if (/^\|[-| ]+\|?$/.test(l)) continue; const c = l.replace(/^\||\|\s*$/g, '').split('|').map((x) => x.trim()); if (!tb) { tb = h('table', { class: 'sm' }); out.push(tb); tb.append(h('tr', null, c.map((x) => h('th', null, x)))); } else tb.append(h('tr', null, c.map((x) => h('td', null, inl(x))))); ul = null; continue; }
      tb = null;
      if (/^#+ /.test(l)) { out.push(h(/^# /.test(l) ? 'h3' : 'h4', { style: 'margin:12px 0 4px' }, l.replace(/^#+ /, ''))); ul = null; }
      else if (/^(-|\d+\.) /.test(l)) { if (!ul) { ul = h(/^\d/.test(l) ? 'ol' : 'ul', { style: 'margin:4px 0;padding-left:22px' }); out.push(ul); } ul.append(h('li', null, inl(l.replace(/^(-|\d+\.) /, '')))); }
      else if (l.trim()) { out.push(h('div', null, inl(l))); ul = null; }
    }
    return out;
  }
  async function viewDrawings(pcode) {
    const pj = await api('/projects');
    if (!pcode) pcode = (pj.projects.slice().sort((a, b) => b.n_parts - a.n_parts)[0] || {}).code;
    if (!pcode) return mount(shell('#/drawings', h('div', { class: 'card mute' }, '还没有项目。')));
    const j = await api('/drawings?project=' + encodeURIComponent(pcode));
    let ord = 'orig'; try { ord = localStorage.getItem('dwgOrder') || 'orig'; } catch (e) { /* 无痕模式 */ }
    const cmp = ord === 'no' ? (a, b) => String(a.drawing_no || a.code || '').localeCompare(String(b.drawing_no || b.code || '')) : (a, b) => a.id - b.id;
    j.assemblies.sort(cmp); j.assemblies.forEach((a) => a.items.sort(cmp));
    let nAll = 0, nModel = 0; j.assemblies.forEach((a) => a.items.forEach((x) => { if (x.kind === 'part') { nAll++; if (x.has_model) nModel++; } }));
    const line = (a, x, d) => h('div', { class: 'row dl', style: `padding-left:${8 + d * 20}px` },
      h('a', { href: '#/dwg/' + x.id, class: 'grow', style: 'text-decoration:none;color:inherit' }, h('b', null, x.kind === 'assembly' ? '▣ ' : '▫ ', x.drawing_no || ''), ' ' + x.name, h('span', { class: 'mute' }, ` ×${x.qty}`), x.own ? null : h('span', { class: 'tag', style: 'background:#ffe3c2;color:#a65300;margin-left:6px' }, '无零件图·补画')),
      x.kind === 'part' ? h('span', { class: 'tag ' + (x.has_model ? 'ok' : 'bad') }, x.has_model ? '已建模' : '未建模') : null,
      h('span', { class: 'chips' }, x.trades.map(chip)));
    const tree = (a) => { const out = []; const seen = new Set(); const nos = new Set(a.items.map((x) => x.drawing_no)); const walk = (no, d) => { for (const x of a.items) { if (seen.has(x.id) || (x.parent_no || a.code) !== no) continue; seen.add(x.id); out.push(line(a, x, d)); if (x.drawing_no && x.drawing_no !== no && d < 6) walk(x.drawing_no, d + 1); } }; walk(a.code, 0); a.items.filter((x) => !seen.has(x.id) && !nos.has(x.parent_no)).forEach((x) => { seen.add(x.id); out.push(line(a, x, 0)); if (x.drawing_no) walk(x.drawing_no, 1); }); a.items.filter((x) => !seen.has(x.id)).forEach((x) => out.push(line(a, x, 0))); return out; };
    let vmode = 'thumb', onlyTodo = false; try { vmode = localStorage.getItem('dwgView') || 'thumb'; } catch (e) { /* */ }
    const TK = (no) => '/api/file?key=' + encodeURIComponent(`thumb/${pcode}/${no}.png`);
    const tiles = (a) => { const its = a.items.filter((x) => (x.kind === 'part' || x.kind === 'assembly') && (!onlyTodo || (x.kind === 'part' && !x.has_model)));
      return its.length ? h('div', { style: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px' }, its.map((x) => { const own = x.own, no = own ? x.drawing_no : (x.parent_no || a.code), ok = x.kind === 'assembly' ? a.has_model : x.has_model;
        return h('a', { href: '#/dwg/' + x.id, style: `text-decoration:none;color:inherit;border:2px solid ${ok ? '#3fbf5a' : '#d9534f'};border-radius:8px;overflow:hidden;background:#fff;display:block;position:relative` },
          h('div', { style: 'height:104px;background:#eef1f5;display:flex;align-items:center;justify-content:center;overflow:hidden' }, h('img', { src: TK(no), loading: 'lazy', style: 'max-width:100%;max-height:104px;object-fit:contain', onerror: (e) => { e.target.style.display = 'none'; e.target.parentNode.append(h('span', { class: 'mute sm' }, '无缩略图')); } })),
          h('span', { style: `position:absolute;top:4px;left:4px;padding:1px 6px;border-radius:10px;font-size:12px;color:#fff;background:${ok ? '#2f9e4f' : '#d9534f'}` }, ok ? '✓ 已建模' : '✗ 未建模'),
          !own ? h('span', { style: 'position:absolute;top:4px;right:4px;padding:1px 6px;border-radius:10px;font-size:12px;background:#ffe3c2;color:#a65300' }, '无零件图') : null,
          h('div', { style: 'padding:4px 6px' }, h('div', { style: 'font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis' }, x.drawing_no || '—'), h('div', { class: 'sm mute', style: 'white-space:nowrap;overflow:hidden;text-overflow:ellipsis' }, `${x.name === 'None' ? '' : x.name} ×${x.qty}`))); })) : null; };
    const draw2 = () => { holder.replaceChildren(...j.assemblies.map((a) => { const parts = a.items.filter((x) => x.kind === 'part'), m = parts.filter((x) => x.has_model).length;
      if (onlyTodo && m === parts.length) return null;
      return h('div', { class: 'card' }, h('div', { class: 'row' }, h('a', { class: 'grow', href: '#/dwg/a' + a.id, style: 'text-decoration:none;color:inherit' }, h('h3', { style: 'margin:0' }, a.name)), h('span', { class: 'tag ' + (m === parts.length && a.has_model ? 'ok' : 'bad') }, `建模 ${m}/${parts.length}`)), vmode === 'thumb' ? tiles(a) : tree(a)); })); };
    const holder = h('div');
    const bar = h('div', { class: 'row noprint', style: 'gap:8px' }, h('button', { class: 'btn sm', onclick: () => { vmode = vmode === 'thumb' ? 'list' : 'thumb'; try { localStorage.setItem('dwgView', vmode); } catch (e) { /* */ } draw2(); } }, '切换 缩略图 / 列表'), h('label', null, h('input', { type: 'checkbox', onchange: (e) => { onlyTodo = e.target.checked; draw2(); } }), ' 只看没建模的'), h('span', { class: 'mute sm' }, `绿框=已建模，红框=没建模；${nModel}/${nAll} 个自制件已建模`));
    mount(shell('#/drawings',
      h('div', { class: 'row' }, h('h2', { class: 'grow' }, '图纸与小清单'), h('select', { title: '排序', onchange: (e) => { try { localStorage.setItem('dwgOrder', e.target.value); } catch (x) { /* */ } route(); } }, [['orig', '按原图纸顺序'], ['no', '按图号排序']].map(([v, t]) => h('option', { value: v, selected: v === ord }, t))), h('a', { class: 'btn ghost sm', href: '#/issues/' + pcode, style: 'text-decoration:none' }, '图纸疑问汇总'), pj.projects.length > 1 ? h('select', { onchange: (e) => go('#/drawings/' + e.target.value) }, pj.projects.map((p) => h('option', { value: p.code, selected: p.code === pcode }, p.code + ' ' + p.name))) : null),
      h('div', { class: 'card' }, `共 ${j.assemblies.length} 个总成、${nAll} 种自制零件，已建模 ${nModel} 种，未建模 ${nAll - nModel} 种。点任意一行，打开这张图纸的三维模型和它自己的小清单。`, h('div', { style: 'margin-top:6px' }, legend())),
      bar, holder));
    draw2();
  }
  async function viewDwg(key) {
    const isA = key[0] === 'a'; const q = isA ? 'asm=' + key.slice(1) : 'part=' + key;
    const j = await api('/drawing?' + q); const a = j.assembly, hd = j.head; const dk = hd ? hd.drawing_key : a.drawing_key;
    const hasModel = a.model_type && (isA || j.refs.length); const vsrc = `/viewer.html?asm=${a.id}&mode=view` + (hd ? '&dwg=' + hd.id : '');
    const dim = (x) => (x.dim_l ? `${x.dim_l}×${x.dim_w}×${x.dim_h}` : '—'), blank = (x) => (x.blank_l ? `${x.blank_l}×${x.blank_w}${x.thickness ? ' t' + x.thickness : ''}` : '—');
    const tbl = h('div');
    const draw = (rows) => {
      const made = rows.filter((x) => x.kind === 'part' || x.kind === 'assembly'), buy = rows.filter((x) => !(x.kind === 'part' || x.kind === 'assembly'));
      tbl.replaceChildren(
        h('table', { class: 'sm' }, h('tr', null, ['图号', '名称', '材料/规格', '数量', '单重kg', '成品外形', '下料尺寸', '加工进度', '怎么做'].map((x) => h('th', null, x))),
          made.map((x) => h('tr', null, h('td', null, x.n_kids || x.id !== (hd && hd.id) ? h('a', { href: '#/dwg/' + x.id }, x.drawing_no || '—') : (x.drawing_no || '—')), h('td', null, (x.kind === 'assembly' ? '▣ ' : '') + x.name, x.n_kids ? h('span', { class: 'mute sm' }, `（含 ${x.n_kids} 项）`) : null, x.kind === 'part' ? h('a', { href: '#/pd/' + x.id, class: 'noprint', style: 'margin-left:6px' }, '安装施工图') : null), h('td', null, [x.material, x.spec].filter(Boolean).join(' ')), h('td', { class: 'n' }, x.qty), h('td', { class: 'n' }, x.unit_weight ?? ''), h('td', null, dim(x)), h('td', null, blank(x), x.dxf_key && ['admin', 'tech'].includes(me.role) ? h('a', { href: '/api/file?key=' + encodeURIComponent(x.dxf_key), target: '_blank', style: 'margin-left:6px' }, '下料图') : null), h('td', null, x.trades.map(chip)), h('td', { class: 'sm', style: 'max-width:340px' }, x.note || '')))),
        buy.length ? h('div', null, h('h4', { style: 'margin:12px 0 4px' }, '采购件 / 标准件'), h('table', { class: 'sm' }, h('tr', null, ['标准/图号', '名称', '规格', '数量', '到货'].map((x) => h('th', null, x))), buy.map((x) => h('tr', null, h('td', null, x.drawing_no || ''), h('td', null, x.name), h('td', null, [x.material, x.spec].filter(Boolean).join(' ')), h('td', { class: 'n' }, x.qty), h('td', null, x.trades.map(chip)))))) : null);
    };
    draw(j.rows);
    mount(shell('#/drawings',
      h('div', { class: 'mute sm noprint' }, h('a', { href: '#/drawings/' + a.project_code }, '图纸与小清单'), ' › ', hd ? h('a', { href: '#/dwg/a' + a.id }, a.name) : a.name, j.crumbs.map((c) => [' › ', h('a', { href: '#/dwg/' + c.id }, c.drawing_no || c.name)])),
      h('div', { class: 'row' }, h('h2', { class: 'grow' }, hd ? `${hd.drawing_no || ''} ${hd.name}` : a.name, hd ? h('span', { class: 'mute' }, `　×${hd.qty}${hd.unit_weight ? '　单重 ' + hd.unit_weight + 'kg' : ''}`) : null),
        dk ? h('a', { class: 'btn ghost sm noprint', target: '_blank', href: '/api/file?key=' + encodeURIComponent(dk), style: 'text-decoration:none' }, '📐 看图纸') : h('span', { class: 'mute sm' }, '（没有图纸文件）'),
        hasModel ? h('a', { class: 'btn ghost sm noprint', target: '_blank', href: vsrc.replace('mode=view', 'mode=boss'), style: 'text-decoration:none' }, '三维全屏') : null,
        h('a', { class: 'btn ghost sm noprint', href: '/api/file?key=' + encodeURIComponent(`step/${a.project_code}/${a.code}.zip`), title: '每个零件一个 STEP + 总装 STEP，SolidWorks 直接打开', style: 'text-decoration:none' }, '导出SolidWorks(STEP)'),
        h('button', { class: 'btn ghost sm noprint', onclick: () => window.print() }, '打印小清单')),
      hd && hd.note ? h('div', { class: 'card' }, h('b', null, '怎么做：'), hd.note, hd.dim_l ? h('div', { class: 'mute sm' }, `成品外形 ${dim(hd)}${hd.blank_l ? '　下料 ' + blank(hd) : ''}`) : null) : null,
      h('div', { class: 'dwg' },
        h('div', { class: 'card noprint', style: 'padding:0;overflow:hidden' }, hasModel ? h('iframe', { src: vsrc, style: 'width:100%;height:440px;border:0;display:block' }) : h('div', { class: 'mute', style: 'padding:40px 12px;text-align:center' }, '这张图纸的零件还没有建模')),
        h('div', { class: 'card', style: 'overflow:auto' }, h('div', { class: 'row' }, h('h3', { class: 'grow', style: 'margin:0' }, '小清单'), legend()), tbl)),
      j.card ? h('div', { class: 'card' }, mdLite(j.card)) : null,
      dk ? h('div', { class: 'card noprint' }, h('div', { class: 'row' }, h('h3', { class: 'grow', style: 'margin:0' }, '依据图纸（原 PDF，核对用）'), h('a', { class: 'btn ghost sm', target: '_blank', href: '/api/file?key=' + encodeURIComponent(dk), style: 'text-decoration:none' }, '新窗口打开')), h('iframe', { src: '/api/file?key=' + encodeURIComponent(dk), style: 'width:100%;height:640px;border:1px solid #ccd;margin-top:6px' })) : null));
    if (j.card && /图纸疑问/.test(j.card)) { const iss = (j.card.split(/##\s*四、图纸疑问[^\n]*\n/)[1] || '').split(/\n##/)[0].split('\n').map((x) => x.replace(/^-\s*/, '').trim()).filter(Boolean);
      if (iss.length) document.querySelector('.dwg').before(h('div', { class: 'card', style: 'border:2px solid #d33;background:#fff5f5' }, h('h3', { style: 'margin:0 0 4px;color:#c00' }, `⚠ 图纸问题 ${iss.length} 条（请设计师确认）`), h('ol', { style: 'margin:0;color:#b00' }, iss.map((x) => h('li', null, x))))); }
    timer = setInterval(async () => { if (document.hidden) return; try { draw((await api('/drawing?' + q)).rows); } catch (e) { /* 忽略 */ } }, 10000);
  }

  // ---------- 零件图（生产用：视图 + 尺寸 + 孔位表 + 技术要求 + 标题栏，A4 横向，可打印/存 PDF） ----------
  async function viewPD(id) {
    const j = await api('/partdrawing?part=' + id); const p = j.part; const NS = 'http://www.w3.org/2000/svg';
    let p3 = null; try { p3 = await api('/part3d?part=' + id); } catch (e) { /* 没有 */ } if (p3 && p3.object) { j.objects = [p3.object]; j.flat = null; }
    const S = (tag, at, ...kids) => { const e = document.createElementNS(NS, tag); for (const k in at || {}) e.setAttribute(k, at[k]); kids.flat().forEach((c) => c != null && e.append(c.nodeType ? c : document.createTextNode(c))); return e; };
    const f1 = (v) => (Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : v.toFixed(1));
    const loop = (pts) => pts.map((q, i) => [q[0], q[1], pts[(i + 1) % pts.length][0], pts[(i + 1) % pts.length][1]]);
    const norm = (segs, circ, name) => { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; segs.forEach((s) => { x0 = Math.min(x0, s[0], s[2]); x1 = Math.max(x1, s[0], s[2]); y0 = Math.min(y0, s[1], s[3]); y1 = Math.max(y1, s[1], s[3]); }); circ.forEach((c) => { x0 = Math.min(x0, c[0] - c[2]); x1 = Math.max(x1, c[0] + c[2]); y0 = Math.min(y0, c[1] - c[2]); y1 = Math.max(y1, c[1] + c[2]); }); return { name, x0, y0, segs: segs.map((s) => [s[0] - x0, s[1] - y0, s[2] - x0, s[3] - y0]), circ: circ.map((c) => [c[0] - x0, c[1] - y0, c[2]]), w: x1 - x0, h: y1 - y0 }; };
    const views = []; let holes = [];
    if (j.flat) {
      const fl = j.flat; const v = norm([...loop(fl.outline), ...(fl.cutouts || []).flatMap(loop)], (fl.holes || []).map((q) => [q[0], q[1], q[2] / 2]), p.route.includes('BEND') ? '展开下料图' : '主视图');
      holes = v.circ.map((c) => ({ x: c[0], y: c[1], d: c[2] * 2 })); views.push(v);
    } else if (j.objects.length) {
      const o = j.objects[0], one = o.shapes.length === 1, s3 = [], c3 = [];
      const rotM = (r) => { const [a, b, c] = (r || [0, 0, 0]).map((d) => d * Math.PI / 180), ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b), cc = Math.cos(c), sc = Math.sin(c); return [[cb * cc, -cb * sc, sb], [sa * sb * cc + ca * sc, -sa * sb * sc + ca * cc, -sa * cb], [-ca * sb * cc + sa * sc, ca * sb * sc + sa * cc, ca * cb]]; };
      for (const sh of o.shapes) {
        let e = []; const ring = (pts, z0, z1, vert) => { const a = pts.map((q) => [q[0], q[1], z0]), b = pts.map((q) => [q[0], q[1], z1]); a.forEach((q, i) => { e.push([q, a[(i + 1) % a.length]]); e.push([b[i], b[(i + 1) % b.length]]); if (vert) e.push([q, b[i]]); }); };
        if (sh.type === 'box') { const [x, y, z] = sh.size.map((v) => v / 2); ring([[-x, -y], [x, -y], [x, y], [-x, y]], -z, z, true); }
        else if (sh.type === 'cyl') { const n = 24, a = [...Array(n)].map((_, i) => [sh.r * Math.cos(i * 2 * Math.PI / n), -sh.h / 2, sh.r * Math.sin(i * 2 * Math.PI / n)]), b = a.map((q) => [q[0], sh.h / 2, q[2]]); a.forEach((q, i) => { e.push([q, a[(i + 1) % n]]); e.push([b[i], b[(i + 1) % n]]); if (i % 6 === 0) e.push([q, b[i]]); }); }
        else if (sh.type === 'extrude') { const d = sh.depth || 10; ring(sh.profile, 0, d, sh.profile.length <= 60); for (const hh of sh.holes || []) { if (hh.r) { if (one) c3.push([hh.c[0], hh.c[1], hh.r]); else ring([...Array(12)].map((_, i) => [hh.c[0] + hh.r * Math.cos(i * Math.PI / 6), hh.c[1] + hh.r * Math.sin(i * Math.PI / 6)]), 0, d, false); } else ring(hh.pts || [[hh.x, hh.y], [hh.x + hh.w, hh.y], [hh.x + hh.w, hh.y + hh.h], [hh.x, hh.y + hh.h]], 0, d, false); } }
        else if (sh.type === 'mesh') e = (sh.edges || []).map((q) => [[q[0], q[1], q[2]], [q[3], q[4], q[5]]]);
        else if (sh.type === 'pipe') sh.pts.slice(1).forEach((q, i) => e.push([sh.pts[i], q]));
        const M = one ? null : rotM(sh.rot), t = one ? [0, 0, 0] : (sh.pos || [0, 0, 0]); const tf = (q) => (M ? [M[0][0] * q[0] + M[0][1] * q[1] + M[0][2] * q[2] + t[0], M[1][0] * q[0] + M[1][1] * q[1] + M[1][2] * q[2] + t[1], M[2][0] * q[0] + M[2][1] * q[1] + M[2][2] * q[2] + t[2]] : q);
        e.forEach(([a, b]) => s3.push([tf(a), tf(b)]));
      }
      if (!o.shapes.some((q) => q.type === 'mesh')) { const ext = [0, 1, 2].map((k) => { const v = s3.flatMap(([a, b]) => [a[k], b[k]]); return Math.max(...v) - Math.min(...v); }); const ord = [0, 1, 2].sort((a, b) => ext[b] - ext[a]);   // 最长方向横着画
        if (ord[0] !== 0 || ord[1] !== 1) { s3.forEach((sg) => sg.forEach((q, k) => (sg[k] = [q[ord[0]], q[ord[1]], q[ord[2]]]))); if (!(ord[0] === 1 && ord[1] === 0)) c3.length = 0; else c3.forEach((c) => { const t = c[0]; c[0] = c[1]; c[1] = t; }); } }
      const pr = (fx, fy, nm, circ) => norm(s3.map(([a, b]) => [fx(a), fy(a), fx(b), fy(b)]).filter((q) => Math.hypot(q[0] - q[2], q[1] - q[3]) > 0.01), circ || [], nm);
      const fr = pr((q) => q[0], (q) => q[1], '主视图', c3), tp = pr((q) => q[0], (q) => -q[2], '俯视图'), sd = pr((q) => q[2], (q) => q[1], '左视图');
      holes = fr.circ.map((c) => ({ x: c[0], y: c[1], d: c[2] * 2 })); views.push(fr); if (tp.h > 0.5) views.push(tp); if (sd.w > 0.5) views.push(sd);
    }
    // ---- 图纸：A4 横向 297×210，单位 mm ----
    const svg = S('svg', { viewBox: '0 0 297 210', style: 'width:100%;background:#fff;border:1px solid #ccd;display:block', 'font-family': 'SimSun,"Songti SC","Noto Serif CJK SC",serif' });
    const L = (x1, y1, x2, y2, w) => S('line', { x1, y1, x2, y2, stroke: '#000', 'stroke-width': w || 0.18 }), T = (x, y, t, sz, at) => S('text', { x, y, 'font-size': sz || 3, fill: '#000', ...(at || {}) }, t);
    svg.append(S('rect', { x: 10, y: 10, width: 277, height: 190, fill: 'none', stroke: '#000', 'stroke-width': 0.7 }));
    const showTbl = false;   // 老板要求：孔位直接标尺寸，不用坐标表
    const uq = (arr) => { const o = []; arr.sort((a, b) => a - b).forEach((v) => { if (!o.length || Math.abs(v - o[o.length - 1]) > 0.6) o.push(v); }); return o; };
    const ux = uq(holes.map((q) => q.x)).slice(0, 10), uy = uq(holes.map((q) => q.y)).slice(0, 10);
    const AW = 269 - 30 - uy.length * 4.5, AH = 128 - 26 - ux.length * 4.5; let n = 1;
    if (views.length) {
      const f = views[0], tp = views.find((v) => v.name === '俯视图'), sd = views.find((v) => v.name === '左视图'); const W = f.w + (sd ? sd.w : 0), H = f.h + (tp ? tp.h : 0), gx = sd ? 20 : 0, gy = tp ? 18 : 0;
      n = [1, 2, 2.5, 4, 5, 10, 15, 20, 25, 30, 40, 50, 100].find((k) => W / k + gx <= AW && H / k + gy <= AH) || 200;
      const dimH = (xa, xb, y, t) => { const yy = y + 7; svg.append(L(xa, y + 1, xa, yy + 1.5), L(xb, y + 1, xb, yy + 1.5), L(xa, yy, xb, yy), S('path', { d: `M${xa},${yy}l2,-.6v1.2zM${xb},${yy}l-2,-.6v1.2z`, fill: '#000' }), T((xa + xb) / 2, yy - 1, t, 3.2, { 'text-anchor': 'middle' })); };
      const dimV = (x, ya, yb, t) => { const xx = x - 7; svg.append(L(x - 1, ya, xx - 1.5, ya), L(x - 1, yb, xx - 1.5, yb), L(xx, ya, xx, yb), S('path', { d: `M${xx},${ya}l-.6,2h1.2zM${xx},${yb}l-.6,-2h1.2z`, fill: '#000' }), T(xx - 1, (ya + yb) / 2, t, 3.2, { 'text-anchor': 'middle', transform: `rotate(-90 ${xx - 1} ${(ya + yb) / 2})` })); };
      const put = (v, X, Y, dh, dv, num) => { const g = S('g'); v.segs.forEach((q) => g.append(L(X + q[0] / n, Y + (v.h - q[1]) / n, X + q[2] / n, Y + (v.h - q[3]) / n, 0.45))); v.circ.forEach((c, i) => { const cx = X + c[0] / n, cy = Y + (v.h - c[1]) / n, r = Math.max(c[2] / n, 0.35); g.append(S('circle', { cx, cy, r, fill: 'none', stroke: '#000', 'stroke-width': 0.4 }), L(cx - r - 1, cy, cx + r + 1, cy, 0.1), L(cx, cy - r - 1, cx, cy + r + 1, 0.1)); if (num && showTbl) g.append(T(cx + r + 0.5, cy - r - 0.3, String(i + 1), 2.1, { fill: '#b00' })); }); if (num) {
          const yb = Y + v.h / n; ux.forEach((x, i) => { const yy = yb + 7 + 4.5 * (i + 1), xa = X, xb = X + x / n; svg.append(L(xb, yb + 1, xb, yy + 1.2, 0.12), L(xa, yy, xb, yy, 0.12), S('path', { d: `M${xb},${yy}l-1.6,-.5v1z`, fill: '#000' }), T(xb - 0.6, yy - 0.6, f1(x), 2.5, { 'text-anchor': 'end' })); });
          uy.forEach((y, i) => { const xx = X - 7 - 4.5 * (i + 1), ya = yb, yt = Y + (v.h - y) / n; svg.append(L(X - 1, yt, xx - 1.2, yt, 0.12), L(xx, ya, xx, yt, 0.12), S('path', { d: `M${xx},${yt}l-.5,1.6h1z`, fill: '#000' }), T(xx - 0.6, yt + 0.6, f1(y), 2.5, { 'text-anchor': 'start', transform: `rotate(-90 ${xx - 0.6} ${yt + 0.6})` })); });
          if (ux.length) svg.append(L(X, yb + 1, X, yb + 7 + 4.5 * ux.length + 1.2, 0.12)); if (uy.length) svg.append(L(X - 1, yb, X - 7 - 4.5 * uy.length - 1.2, yb, 0.12));
          const seen = {}; v.circ.forEach((c) => { const k = f1(c[2] * 2); if (seen[k]) return; seen[k] = 1; const cnt = v.circ.filter((q) => f1(q[2] * 2) === k).length, cx = X + c[0] / n, cy = Y + (v.h - c[1]) / n, r = Math.max(c[2] / n, 0.35); svg.append(L(cx + r * 0.7, cy - r * 0.7, cx + r + 6, cy - r - 5, 0.12), L(cx + r + 6, cy - r - 5, cx + r + 6 + (cnt > 1 ? 13 : 9), cy - r - 5, 0.12), T(cx + r + 6.5, cy - r - 5.6, `${cnt > 1 ? cnt + '-' : ''}Ø${k}`, 2.6)); });
          (j.flat && j.flat.bends || []).forEach((b) => { const p1 = [X + (b[0][0] - v.x0) / n, Y + (v.h - (b[0][1] - v.y0)) / n], p2 = [X + (b[1][0] - v.x0) / n, Y + (v.h - (b[1][1] - v.y0)) / n]; svg.append(S('line', { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1], stroke: '#0a7', 'stroke-width': 0.3, 'stroke-dasharray': '2 1' }), T((p1[0] + p2[0]) / 2 + 1, (p1[1] + p2[1]) / 2 - 1, `折弯 ${b[2] ?? ''}°${b[3] || ''}`, 2.4, { fill: '#0a7' })); });
          (j.flat && j.flat.hole_notes || []).forEach((t, i) => { if (!t || !v.circ[i]) return; const c = v.circ[i]; svg.append(T(X + c[0] / n + 1, Y + (v.h - c[1]) / n + 3, t, 2.3, { fill: '#b00' })); });
        }
        svg.append(g, T(X, Y - 3, v.name, 3, { 'font-weight': 'bold' })); if (dh) dimH(X, X + v.w / n, Y + v.h / n, f1(v.w)); if (dv) dimV(X, Y, Y + v.h / n, f1(v.h)); };
      const X0 = 30 + uy.length * 4.5, Y0 = 24; put(f, X0, Y0, true, true, true);
      if (tp) put(tp, X0, Y0 + f.h / n + gy, false, true); if (sd) put(sd, X0 + f.w / n + gx, Y0, true, false);
    } else svg.append(T(30, 70, '这个零件还没有建模，暂时不能自动出安装施工图 —— 请点上方「原图纸」。', 5, { fill: '#888' }));
    // 孔：分组标注 + 孔位表
    const grp = {}; holes.forEach((q) => { const k = f1(q.d); grp[k] = (grp[k] || 0) + 1; }); const gtxt = Object.entries(grp).map(([d, c]) => `${c}-Ø${d}`).join('，');
    if (showTbl) { const tx = 222, ty = 16, rh = Math.min(3.4, 118 / (holes.length + 2)); svg.append(T(tx, ty + 2, '孔位表（原点：视图左下角）', 2.8, { 'font-weight': 'bold' })); ['序号', 'X', 'Y', 'Ø'].forEach((c, i) => svg.append(T(tx + i * 15, ty + 2 + rh * 1.4, c, 2.6))); holes.forEach((q, i) => [i + 1, f1(q.x), f1(q.y), f1(q.d)].forEach((c, k) => svg.append(T(tx + k * 15, ty + 2 + rh * (i + 2.4), String(c), Math.min(2.6, rh * 0.85))))); }
    // 技术要求
    const names = j.tasks.map((t) => String(t.name).replace(/\(.*\)/, '')); const req = String(p.note || '').replace(/　?⚠[^；]*$/, '').split(/[；;]\s*/).map((x) => x.trim()).filter(Boolean);
    if (gtxt) req.push(`孔：${gtxt}，孔位尺寸见主视图（以左下角为基准）`);
    req.push('未注尺寸公差按 GB/T 1804-m，未注形位公差按 GB/T 1184-K', '去除毛刺，锐边倒钝'); if (names.length) req.push('工序：' + names.join(' → '));
    const lines = []; req.forEach((r, i) => { const t = `${i + 1}. ${r}`; for (let k = 0; k < t.length; k += 43) lines.push((k ? '   ' : '') + t.slice(k, k + 43)); });
    svg.append(T(14, 147, '技术要求', 3.6, { 'font-weight': 'bold' })); lines.slice(0, 14).forEach((t, i) => svg.append(T(14, 152 + i * 3.5, i === 13 && lines.length > 14 ? '   ……（完整说明见小清单）' : t, 2.9)));
    // 标题栏
    const bx = 157, by = 152, bw = 130, rh = 8; svg.append(S('rect', { x: bx, y: by, width: bw, height: 48, fill: 'none', stroke: '#000', 'stroke-width': 0.5 })); for (let i = 1; i < 6; i++) svg.append(L(bx, by + i * rh, bx + bw, by + i * rh));
    const cell = (r, x, w, lab, val, big) => { svg.append(L(bx + x, by + r * rh, bx + x, by + (r + 1) * rh), L(bx + x + 16, by + r * rh, bx + x + 16, by + (r + 1) * rh), T(bx + x + 1.5, by + r * rh + 5.3, lab, 2.8, { fill: '#444' }), T(bx + x + 17.5, by + r * rh + 5.5, String(val ?? '—').slice(0, Math.floor((w - 17) / (big ? 2.2 : 1.7))), big ? 4.2 : 3.1, big ? { 'font-weight': 'bold' } : {})); };
    cell(0, 0, bw, '名称', p.name + ((j.objects || []).some((o) => o.gen) ? '（补画·无零件图）' : ''), true); cell(1, 0, bw, '图号', p.drawing_no || p.part_no, true); cell(2, 0, 86, '材料', p.material); cell(2, 86, 44, '板厚', p.thickness ? 't' + p.thickness : '—');
    cell(3, 0, 40, '数量', p.qty); cell(3, 40, 46, '单重', p.unit_weight ? p.unit_weight + ' kg' : '—'); cell(3, 86, 44, '比例', '1:' + n);
    cell(4, 0, 70, '成品外形', p.dim_l ? `${p.dim_l}×${p.dim_w}×${p.dim_h}` : '—'); cell(4, 70, 60, '下料', p.blank_l ? `${p.blank_l}×${p.blank_w}` : '—');
    cell(5, 0, 86, '项目', `${p.project_name || p.project_code} · ${p.asm_code || ''}`); cell(5, 86, 44, '出图', '容凯机械 ' + new Date().toISOString().slice(0, 10));
    mount(shell('#/drawings',
      h('style', null, '@media print{@page{size:A4 landscape;margin:5mm}.wrap{max-width:none!important;padding:0!important}}'),
      h('div', { class: 'row noprint' }, h('h2', { class: 'grow' }, `安装施工图　${p.drawing_no || ''} ${p.name}`),
        h('button', { class: 'btn sm', onclick: () => window.print() }, '打印 / 存为 PDF'),
        p.drawing_key ? h('a', { class: 'btn ghost sm', target: '_blank', href: '/api/file?key=' + encodeURIComponent(p.drawing_key), style: 'text-decoration:none' }, '原图纸') : null,
        p.dxf_key && (['admin', 'manager', 'tech'].includes(me.role) || (me.trades || []).includes('LASER')) ? h('a', { class: 'btn ghost sm', target: '_blank', href: '/api/file?key=' + encodeURIComponent(p.dxf_key), style: 'text-decoration:none' }, '下料图DXF 1:1') : null,
        p.assembly_id && p.model_type ? h('a', { class: 'btn ghost sm', target: '_blank', href: `/viewer.html?asm=${p.assembly_id}&part=${p.id}`, style: 'text-decoration:none' }, '三维') : null,
        me.role !== 'worker' ? h('a', { class: 'btn ghost sm', href: '#/dwg/' + p.id, style: 'text-decoration:none' }, '小清单') : null),
      h('div', { class: 'mute sm noprint' }, '这张图由系统按建模数据自动生成：外形和孔来自图纸矢量轮廓（1:1），总尺寸和孔位自动标注；细部尺寸以原图纸为准。'),
      svg));
  }

  // ---------- 材料请购单（和总模型放一起：项目页/三维页都能打开）----------
  async function viewReq(pcode, asm) {
    const j = await api('/requisition?' + (asm ? 'assembly=' + asm : 'project=' + encodeURIComponent(pcode)));
    const rows = j.items.map((i) => [i.cat, i.name, i.material, i.qty, i.net, i.loss ?? '', i.order_kg ?? '', i.from.join(' ')]);
    mount(shell('#/projects', h('div', { class: 'noprint row' }, h('a', { href: '#/projects' }, '← 项目'), h('span', { class: 'grow' }), h('a', { class: 'btn ghost sm', style: 'text-decoration:none', target: '_blank', href: '/viewer.html?mode=boss' + (asm ? '&asm=' + asm : '') }, '看三维总模型'),
      h('button', { class: 'btn sm', onclick: () => download(`材料请购单_${j.project}${asm ? '_' + asm : ''}.csv`, csv(['类别', '名称/规格', '材料', '数量(件)', '净重kg', '损耗%', '请购量kg', '来源图号'], rows)) }, '导出(Excel可开)'), h('button', { class: 'btn sm ghost', onclick: () => print() }, '打印')),
      h('h2', null, `材料请购单　${j.project} ${j.project_name || ''}${j.assembly ? '　' + j.assembly : ''}`),
      h('div', { class: 'mute sm' }, `由零件清单自动汇总（清单改了这里实时跟着变）。损耗率：板材 ${j.loss.loss_plate}% 型材 ${j.loss.loss_profile}% 圆钢 ${j.loss.loss_round}%，可在「设置」里改。板材/型材先按重量汇总，下料用量以套料为准。`),
      h('div', { class: 'card' }, j.items.length ? h('table', null, h('tr', null, ['类别', '名称/规格', '材料', '数量', '净重kg', '损耗', '请购量kg', '来源图号'].map((x, i) => h('th', { class: i > 2 && i < 7 ? 'n' : '' }, x))),
        j.items.map((i) => h('tr', null, h('td', null, i.cat), h('td', null, i.name), h('td', null, i.material), h('td', { class: 'n' }, i.qty), h('td', { class: 'n' }, i.net || '—'), h('td', { class: 'n' }, i.loss != null && i.order_kg != null ? i.loss + '%' : ''), h('td', { class: 'n' }, i.order_kg != null ? h('b', null, i.order_kg) : ''), h('td', { class: 'sm mute' }, i.from.join(' '))))) : h('div', { class: 'mute' }, '这个项目还没有零件清单。')),
      h('div', { class: 'card' }, h('h3', null, '镀锌外协量（估算）'), h('div', null, h('b', { class: 'kpi' }, j.galv.kg + ' kg'), `　涉及 ${j.galv.parts} 种零件/总成`), h('div', { class: 'mute sm' }, j.galv.note))));
  }

  // ---------- 图纸/任务 ----------
  async function viewJobs() {
    const [pj, jj] = await Promise.all([api('/projects'), api('/jobs?limit=30')]);
    const canUp = ['admin', 'tech'].includes(me.role);
    const sel = h('select', null, pj.projects.map((p) => h('option', { value: p.code }, p.code + ' ' + p.name)));
    const files = h('input', { type: 'file', multiple: true, accept: '.pdf,.zip' }); const sets = h('input', { type: 'number', value: 1, style: 'width:80px' });
    const prog = h('div', { class: 'mute' });
    const up = async () => {
      if (!files.files.length) return toast('先选文件');
      const batch = 'b' + Date.now();
      for (const f of files.files) {
        await new Promise((res) => { const x = new XMLHttpRequest(); x.open('POST', `/api/jobs/upload?project=${encodeURIComponent(sel.value)}&name=${encodeURIComponent(f.name)}&batch=${batch}&sets=${sets.value}`); x.upload.onprogress = (e) => (prog.textContent = `${f.name} ${Math.round(100 * e.loaded / e.total)}%`); x.onload = () => { prog.textContent = x.status < 300 ? '✔ ' + f.name : '⚠ ' + (JSON.parse(x.responseText || '{}').error || x.status); res(); }; x.onerror = () => { prog.textContent = '⚠ 网络错误'; res(); }; x.send(f); });
      }
      route();
    };
    const fb = h('textarea', { placeholder: '一句话说清哪里不对，例如：“左侧板长度应是 1500，不是 1490”“导向环的孔应该是 4 个”' }), fp = h('input', { placeholder: '零件号/图号（可不填）' });
    const stTag = { queued: ['排队中', ''], running: ['处理中', 'warn'], done: ['完成', 'ok'], failed: ['失败', 'bad'], needs_a: ['已转 A 处理', 'bad'], uploading: ['上传中', ''] };
    mount(shell('#/jobs', h('h2', null, '图纸与任务'),
      canUp ? h('div', { class: 'card' }, h('h3', null, '上传图纸 PDF'), h('div', { class: 'mute sm' }, '设计师电脑按 Ctrl+Alt+U 也能直接传。后端电脑收到后自动：识图→出清单→生成工序→激光件单独出 DXF/代码→建三维模型草稿。'), h('div', { class: 'row' }, sel, '套数', sets), files, h('button', { class: 'btn', onclick: up }, '上传'), prog) : null,
      canUp ? h('div', { class: 'card' }, h('h3', null, '反馈修改（建模/清单错了）'), fb, h('div', { class: 'row' }, fp, h('button', { class: 'btn warn', onclick: async () => { try { await api('/jobs/feedback', { body: { text: fb.value, part_no: fp.value || null } }); toast('已提交，后端会立刻修改'); route(); } catch (e) { fail(e); } } }, '提交反馈'))) : null,
      h('div', { class: 'card' }, h('h3', null, '最近任务'), h('table', null, jj.jobs.map((x) => { const s = stTag[x.status] || [x.status, '']; return h('tr', null, h('td', null, '#' + x.id), h('td', null, x.type === 'pdf' ? '图纸 ' + (x.payload.name || '') : '反馈 ' + (x.payload.text || '').slice(0, 40)), h('td', null, h('span', { class: 'tag ' + s[1] }, s[0])), h('td', { class: 'sm' }, x.msg || ''), h('td', { class: 'sm mute' }, fmtT(x.updated)), me.role === 'admin' && x.status === 'needs_a' ? h('td', null, h('button', { class: 'btn sm', onclick: async () => { await api(`/jobs/${x.id}/resolve`, { body: { requeue: true } }); route(); } }, '重新排队')) : h('td')); })))));
    timer = setInterval(() => { if (location.hash.startsWith('#/jobs') && !files.files.length) viewJobs().catch(() => {}); }, 8000);
  }

  // ---------- 激光 ----------
  async function viewLaser() {
    const j = await api('/laser'); const pj = await api('/projects'); const box = h('div');
    const fk = (k) => '/api/file?key=' + encodeURIComponent(k);
    (async () => { for (const p of pj.projects) { try { const r = await fetch(fk(`nest/${p.code}/index.json`), { credentials: 'same-origin' }); if (!r.ok) continue; const ix = await r.json();
      box.append(h('div', { class: 'card' }, h('h3', null, `${p.name}　激光排版（同材质同板厚，按市场标准板真形排样）`),
        h('table', null, h('tr', null, ['材质/板厚', '零件', '用板', '利用率', '排版图', '依据'].map((x) => h('th', null, x))), ix.groups.map((g) => h('tr', null, h('td', { style: 'white-space:nowrap' }, h('b', null, `${g.grade} t${g.t}`)), h('td', null, `${g.kinds} 种 ${g.pieces || ''} 件`),
          h('td', null, g.error ? h('span', { style: 'color:#c00' }, '排版失败：' + g.error) : Object.entries(g.sheets).map(([k, n]) => `${k} × ${n} 张`).join('，')), h('td', { class: 'n' }, g.use_rate != null ? g.use_rate + '%' : ''),
          h('td', { style: 'white-space:nowrap' }, g.dxf ? [h('a', { class: 'btn sm', href: fk(g.dxf), target: '_blank', style: 'text-decoration:none' }, 'DXF'), ' ', h('a', { class: 'btn ghost sm', href: fk(g.svg), target: '_blank', style: 'text-decoration:none' }, '预览')] : null),
          h('td', { class: 'sm mute' }, (g.parts || []).slice(0, 8).join(' ') + ((g.parts || []).length > 8 ? ' …' : ''))))))); } catch (e) { /* 该项目还没排版 */ } } })();
    mount(shell('#/laser', h('h2', null, '激光切割文件'), h('div', { class: 'mute' }, '上面是按材质板厚排好的整板排版图（DXF 圆弧为真圆弧，激光机可直接导入）；下面是每个零件的单件下料图。标「需核对」的请技术员先对照原图纸。'), box,
      h('div', { class: 'card' }, j.files.length ? h('table', null, h('tr', null, ['零件', '类型', '文件', '板材', '状态', '时间'].map((x) => h('th', null, x))), j.files.filter((f) => f.kind !== 'laser_nc').map((f) => h('tr', null, h('td', null, (f.part_no || '') + ' ' + (f.pname || ''), f.part_id ? [' ', h('a', { href: '#/dwg/' + f.part_id, class: 'sm' }, '依据图纸'), ' ', h('a', { href: '#/pd/' + f.part_id, class: 'sm' }, '安装施工图')] : null), h('td', null, 'DXF'), h('td', null, h('a', { href: '/api/file?key=' + encodeURIComponent(f.key), target: '_blank' }, f.name)), h('td', null, [f.meta.material, f.meta.thickness ? 't' + f.meta.thickness : ''].filter(Boolean).join(' ')), h('td', null, f.meta.needs_check ? h('span', { class: 'tag warn' }, '需核对：' + (f.meta.note || '')) : h('span', { class: 'tag ok' }, '可用')), h('td', { class: 'sm' }, fmtT(f.created))))) : h('div', { class: 'mute' }, '还没有激光文件。'))));
  }

  // ---------- 用户 ----------
  async function viewUsers() {
    const [j] = await Promise.all([api('/users')]);
    const nf = { u: h('input', { placeholder: '账号 如 zhang3' }), n: h('input', { placeholder: '姓名' }), r: h('select', null, Object.entries(ROLE).map(([k, v]) => h('option', { value: k, selected: k === 'worker' }, v))), pw: h('input', { placeholder: '初始密码（不填则自动生成）' }) };
    const tcb = TRADES.map((t) => h('label', { style: 'margin-right:10px;white-space:nowrap' }, h('input', { type: 'checkbox', value: t.code }), ' ' + t.name));
    const out = h('div');
    mount(shell('#/users', h('h2', null, '用户与权限'), h('div', { class: 'mute' }, '工人只能勾选自己工种的清单；一个人可以有多个工种（如焊工兼打磨）。老板=只读；大屏=车间电视专用账号。'),
      h('div', { class: 'card' }, h('h3', null, '新增用户'), h('div', { class: 'row' }, nf.u, nf.n, nf.r, nf.pw), h('div', { style: 'margin:8px 0' }, '工种：', tcb), h('button', { class: 'btn', onclick: async () => { try { const r = await api('/users', { body: { username: nf.u.value, name: nf.n.value, role: nf.r.value, password: nf.pw.value || undefined, trades: tcb.map((l) => l.firstChild).filter((c) => c.checked).map((c) => c.value) } }); out.replaceChildren(h('div', { class: 'card', style: 'background:#fff7e0' }, `已创建：账号 ${r.username}　密码 ${r.password}　（首次登录需改密码，请发给本人）`)); toast('已创建'); setTimeout(() => viewUsers(), 6000); } catch (e) { fail(e); } } }, '创建'), out),
      h('div', { class: 'card' }, h('table', null, h('tr', null, ['账号', '姓名', '角色', '工种', '状态', '操作'].map((x) => h('th', null, x))), j.users.map((u) => {
        const tsel = h('input', { value: u.trades.join(','), style: 'width:140px', title: '工种代码，逗号分隔' });
        return h('tr', null, h('td', null, u.username), h('td', null, u.name), h('td', null, h('select', { onchange: async (e) => { await api('/users/' + u.id, { method: 'PATCH', body: { role: e.target.value } }).catch(fail); } }, Object.entries(ROLE).map(([k, v]) => h('option', { value: k, selected: k === u.role }, v)))), h('td', null, tsel, h('button', { class: 'btn sm ghost', onclick: async () => { try { await api('/users/' + u.id, { method: 'PATCH', body: { trades: tsel.value.split(',').map((s) => s.trim()).filter(Boolean) } }); toast('已保存'); } catch (e) { fail(e); } } }, '存')),
          h('td', null, u.active ? h('span', { class: 'tag ok' }, '启用') : h('span', { class: 'tag bad' }, '停用')),
          h('td', null, h('button', { class: 'btn sm ghost', onclick: async () => { const r = await api('/users/' + u.id, { method: 'PATCH', body: { reset_password: true } }).catch(fail); if (r) alert(`新密码：${r.password}\n（首次登录需修改）`); } }, '重置密码'), ' ', h('button', { class: 'btn sm ' + (u.active ? 'bad' : 'ok'), onclick: async () => { await api('/users/' + u.id, { method: 'PATCH', body: { active: !u.active } }).catch(fail); viewUsers(); } }, u.active ? '停用' : '启用')));
      })), h('div', { class: 'mute sm' }, '工种代码：' + TRADES.map((t) => t.code + '=' + t.name).join('　')))));
  }

  // ---------- 工种单价 ----------
  async function viewTrades() {
    const rows = TRADES.map((t) => { const price = h('input', { type: 'number', step: '0.01', value: t.price, style: 'width:90px' }); const pt = h('select', null, h('option', { value: 'piece', selected: t.price_type === 'piece' }, '元/件'), h('option', { value: 'kg', selected: t.price_type === 'kg' }, '元/公斤')); const nm = h('input', { value: t.name, style: 'width:150px' });
      return h('tr', null, h('td', null, t.code), h('td', null, nm), h('td', null, price, ' ', pt), h('td', null, h('button', { class: 'btn sm', onclick: async () => { try { await api('/trades', { body: { ...t, name: nm.value, price: +price.value, price_type: pt.value } }); toast('已保存'); await loadTrades(); } catch (e) { fail(e); } } }, '保存'))); });
    mount(shell('#/trades', h('h2', null, '工种与计件单价'), h('div', { class: 'mute' }, '这里设置的是该工种默认单价（元/件 或 元/公斤）。工人登记完成时，系统把当时的单价记在那条记录上，之后改价不影响已登记的。个别零件需要单独定价的，让 A 在数据里设置。'), h('div', { class: 'card' }, h('table', null, h('tr', null, ['代码', '名称', '默认单价', ''].map((x) => h('th', null, x))), rows))));
  }

  // ---------- 后端注册 ----------
  async function viewNodes() {
    const j = await api('/nodes'); const out = h('div');
    mount(shell('#/nodes', h('h2', null, '车间后端电脑（注册）'), h('div', { class: 'mute' }, '后端电脑装好程序后，用「注册码」向这里报到，换到自己的长期令牌；之后它只主动向云端连接取任务，电脑不用开公网端口。注册码 24 小时内有效、只能用一次。'),
      h('div', { class: 'card' }, h('button', { class: 'btn', onclick: async () => { const r = await api('/nodes/code', { method: 'POST' }).catch(fail); if (r) out.replaceChildren(h('div', { style: 'font-size:26px;font-weight:700;letter-spacing:2px;margin-top:10px' }, r.code), h('div', { class: 'mute' }, '在后端电脑运行：python agent.py register --code ' + r.code)); } }, '生成注册码'), out),
      h('div', { class: 'card' }, h('table', null, h('tr', null, ['#', '名称', '状态', '最后联系', ''].map((x) => h('th', null, x))), j.nodes.map((n) => h('tr', null, h('td', null, n.id), h('td', null, n.name + (n.info && n.info.host ? ' (' + n.info.host + ')' : '')), h('td', null, n.revoked ? h('span', { class: 'tag bad' }, '已吊销') : h('span', { class: 'tag ' + (n.online ? 'ok' : 'warn') }, n.online ? '在线' : '离线')), h('td', null, fmtT(n.last_seen)), h('td', null, n.revoked ? '' : h('button', { class: 'btn sm bad', onclick: async () => { if (confirm('吊销后这台电脑不能再取任务，确定？')) { await api(`/nodes/${n.id}/revoke`, { method: 'POST' }); viewNodes(); } } }, '吊销'))))))));
  }

  // ---------- 设置 / 培训教材 ----------
  async function viewSettings() {
    const [s, pb] = await Promise.all([api('/settings'), api('/playbooks')]); const S = s.settings;
    const strict = h('input', { type: 'checkbox', checked: S.strict_order === '1' }); const undo = h('input', { type: 'number', value: S.undo_hours, style: 'width:80px' }); const lp = h('input', { type: 'number', value: S.loss_plate, style: 'width:70px' }), lf = h('input', { type: 'number', value: S.loss_profile, style: 'width:70px' }), lr = h('input', { type: 'number', value: S.loss_round, style: 'width:70px' });
    mount(shell('#/settings', h('h2', null, '设置'),
      h('div', { class: 'card' }, h('label', null, strict, ' 严格按工序顺序：后一道工序登记的数量不能超过前一道已完成数量'), h('div', { style: 'margin:8px 0' }, '工人自己撤销登记的时限（小时）：', undo), h('div', { style: 'margin:8px 0' }, '请购损耗率%：板材 ', lp, ' 型材 ', lf, ' 圆钢 ', lr), h('button', { class: 'btn', onclick: async () => { await api('/settings', { body: { strict_order: strict.checked ? 1 : 0, undo_hours: undo.value, loss_plate: lp.value, loss_profile: lf.value, loss_round: lr.value } }).catch(fail); toast('已保存'); } }, '保存')),
      h('div', { class: 'card' }, h('h3', null, 'AI 培训教材（给后端第三方 AI 的规则，A 负责维护）'), h('div', { class: 'mute sm' }, '后端每次接活前会取最新版。改完立即对下一个任务生效。'), pb.playbooks.map((p) => h('details', null, h('summary', null, p.name + '　', h('span', { class: 'mute sm' }, fmtT(p.updated) + ' by ' + p.by)), h('pre', { style: 'white-space:pre-wrap;font-size:13px' }, p.text))))));
  }

  // ---------- 路由 ----------
  function route() {
    clearInterval(timer);
    if (!me) return viewLogin();
    if (me.must_change) return viewChangePw();
    if (me.role === 'screen') { location.href = '/viewer.html?mode=screen'; return; }
    const [path, q] = (location.hash || '#/').slice(1).split('?'); const qs = new URLSearchParams(q || ''); const seg = path.split('/').filter(Boolean);
    const run = (p) => p.catch(fail);
    switch (seg[0]) {
      case 'list': return run(viewList(seg[1], qs));
      case 'lists': return viewLists();
      case 'print': return run(viewPrint(seg[1]));
      case 'nest': return run(viewNest(seg[1]));
      case 'stats': return run(viewStats(qs));
      case 'dash': return run(viewDash());
      case 'projects': return run(viewProjects());
      case 'proj': return run(viewProj(seg[1]));
      case 'cls': return run(viewCls(seg[1], seg[2]));
      case 'home': return run(viewHome(seg[1], seg[2]));
      case 'orig': return run(viewOrig(seg[1]));
      case 'bom': return run(viewBom(seg[1]));
      case 'split': return run(viewSplit(seg[1]));
      case 'mz': return run(viewMz(seg[1]));
      case 'drawings': return run(viewDrawings(seg[1]));
      case 'dwg': return run(viewDwg(seg[1]));
      case 'pd': return run(viewPD(seg[1]));
      case 'issues': return run((async () => { const r = await fetch('/api/file?key=' + encodeURIComponent(`card/${seg[1]}/_issues.md`), { credentials: 'same-origin' }); mount(shell('#/drawings', h('div', { class: 'row noprint' }, h('a', { href: '#/drawings/' + seg[1] }, '← 图纸与小清单'), h('span', { class: 'grow' }), h('button', { class: 'btn ghost sm', onclick: () => window.print() }, '打印')), h('div', { class: 'card' }, r.ok ? mdLite(await r.text()) : '还没有疑问汇总'))); })());
      case 'req': return run(viewReq(seg[1], seg[2]));
      case 'jobs': return run(viewJobs());
      case 'laser': return run(viewLaser());
      case 'users': return run(viewUsers());
      case 'trades': return run(viewTrades());
      case 'nodes': return run(viewNodes());
      case 'settings': return run(viewSettings());
      default: return go(me.role === 'worker' ? '#/lists' : ['boss', 'manager', 'tech', 'admin'].includes(me.role) ? '#/home' : '#/dash');
    }
  }
  async function loadTrades() { TRADES = (await api('/trades')).trades; }
  async function boot() { if (!me.must_change) await loadTrades(); route(); }
  window.addEventListener('hashchange', route);
  api('/me').then((r) => { me = r.user; return boot(); }).catch(() => { me = null; viewLogin(); });
})();
