/* AG 生产系统：主页（对话框+快捷指令+进度+项目）、设置（API 接入/岗位/人员权限/报价单价/知识库/备份）、标准件库、全局进度条 */
(function () {
  const U = () => window.RKU;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const $ = (s, r) => (r || document).querySelector(s), $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  async function api(p, body, method) {
    const raw = body instanceof Blob || body instanceof ArrayBuffer;
    const r = await fetch('/api/ag' + p, { method: method || (body !== undefined ? 'POST' : 'GET'), headers: raw ? { 'content-type': 'application/octet-stream' } : { 'content-type': 'application/json' }, body: raw ? body : body !== undefined ? JSON.stringify(body) : undefined, cache: 'no-store' });
    const j = await r.json().catch(() => ({})); if (!r.ok || j.error) throw new Error(j.error || 'HTTP ' + r.status); return j;
  }
  async function wapi(p, body, method) {      // 网页自己的接口（用户/权限）
    const r = await fetch('/api' + p, { method: method || (body !== undefined ? 'POST' : 'GET'), headers: { 'content-type': 'application/json' }, body: body !== undefined ? JSON.stringify(body) : undefined, cache: 'no-store' });
    const j = await r.json().catch(() => ({})); if (!r.ok || j.error) throw new Error(j.error || 'HTTP ' + r.status); return j;
  }
  const A = { me: null, cfg: null };
  const can = (p) => !A.me || A.me.role === 'admin' || (A.me.perms || []).includes(p);
  const toast = (t, ms) => { const d = document.createElement('div'); d.className = 'toast'; d.textContent = t; document.body.appendChild(d); setTimeout(() => d.remove(), ms || 2600); return d; };
  const fmtT = (t) => t ? new Date(t * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
  const STATE = { running: '进行中', queued: '排队', done: '完成', error: '出错' };
  function mask(html, cls) { const d = document.createElement('div'); d.className = 'mask'; d.innerHTML = `<div class="box ${cls || ''}">${html}</div>`; document.body.appendChild(d); d.onclick = (e) => { if (e.target === d) d.remove(); }; return d; }
  function pickFiles(opt) { return new Promise((ok) => { const i = document.createElement('input'); i.type = 'file'; Object.assign(i, opt || {}); if (opt && opt.dir) { i.webkitdirectory = true; i.multiple = true; } i.onchange = () => ok([...i.files]); i.click(); }); }

  // ---------- 全局进度条（所有页面右上角） ----------
  let barT = null, lastDone = {};
  async function bar() {
    clearTimeout(barT); let el = $('#agbar');
    if (!el) { el = document.createElement('div'); el.id = 'agbar'; document.body.appendChild(el); el.onclick = () => (location.hash = '#/home/'); }
    try {
      const { jobs } = await api('/jobs?active=1'); const run = jobs.filter((j) => j.state === 'running' || j.state === 'queued');
      for (const j of jobs) if (j.state === 'done' && !lastDone[j.id] && Date.now() / 1000 - j.updated < 20) { lastDone[j.id] = 1; toast('✓ ' + j.title + '：' + (j.msg || '完成'), 5000); if ($('#agjobs')) jobsPanel(); }
      if (!run.length) { el.style.display = 'none'; } else {
        const j = run[0]; el.style.display = 'flex';
        el.innerHTML = `<b>▶ ${esc(j.title)}</b><span class="pb"><i style="width:${j.pct || 2}%"></i></span><em>${j.pct || 0}%</em><small>${esc(j.msg || '')}</small>${run.length > 1 ? `<small>+${run.length - 1} 个任务</small>` : ''}`;
      }
      barT = setTimeout(bar, run.length ? 2500 : 8000);
    } catch (e) { el.style.display = 'none'; barT = setTimeout(bar, 15000); }
  }

  // ---------- 主页：对话框 + 快捷指令 + 进度 + 项目 ----------
  let HIST = []; try { HIST = JSON.parse(sessionStorage.getItem('ag_chat') || '[]'); } catch (e) {}
  const saveHist = () => { try { sessionStorage.setItem('ag_chat', JSON.stringify(HIST.slice(-40))); } catch (e) {} };
  async function home(main, code) {
    main.innerHTML = `<div class="page aghome"><div class="agl"><div class="agchat"><div class="agmsgs" id="agmsgs"></div>
      <div class="agquick" id="agquick">
        ${can('import_project') ? '<button data-q="import">📥 导入图纸（全自动）</button>' : ''}
        ${can('quote') ? '<button data-q="qup">💰 上传资料只报价</button><button data-q="quote">💰 给项目报价</button>' : ''}
        <button data-q="jobs">📊 查进度</button>
        ${can('ai_run') ? '<button data-q="review">🧐 AI 审查问题清单</button><button data-q="lib">🔩 标准件自动入库</button><button data-q="kb">📚 整理知识库</button>' : ''}
      </div>
      <div class="agin"><textarea id="agq" rows="2" placeholder="${can('ai_chat') ? '跟 AG 说要干什么，比如：给 DEMO1 报价 20 套；DEMO2 的 1.2.3 是什么件；导入新图纸……（Enter 发送，Shift+Enter 换行）' : '你没有 AI 对话权限'}" ${can('ai_chat') ? '' : 'disabled'}></textarea><button class="btn" id="agsend">发送</button></div></div></div>
      <div class="agr"><div class="agcard"><h3>任务进度</h3><div id="agjobs"><div class="em">读取中…</div></div></div>
      <div class="agcard"><h3>项目 <small>套数改了以后，材料请购和报价自动按套数算</small></h3><div id="agproj"></div></div></div></div>`;
    drawMsgs(); jobsPanel(); projPanel(code);
    const send = () => { const q = $('#agq').value.trim(); if (q) { $('#agq').value = ''; ask(q, code); } };
    $('#agsend').onclick = send; $('#agq').onkeydown = (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } };
    $('#agquick').onclick = (e) => { const b = e.target.closest('[data-q]'); if (b) quick(b.dataset.q, code); };
  }
  function drawMsgs() {
    const box = $('#agmsgs'); if (!box) return;
    box.innerHTML = (HIST.length ? '' : `<div class="agwel"><b>你好，我是 AG 生产助手。</b><br>导入客户图纸后我会自动识图、建三维、出生产图纸和工艺、算材料和报价，并把进度显示在右边。<br>我只做本系统里的工作；超出范围的事会直接告诉你不能做。</div>`) +
      HIST.map((m) => `<div class="agm ${m.role}"><div>${m.role === 'user' ? esc(m.content) : fmtReply(m)}</div>${m.by ? `<small>${esc(m.by)}</small>` : ''}</div>`).join('');
    box.scrollTop = 1e9;
  }
  function fmtReply(m) {
    let h = esc(m.content).replace(/\n/g, '<br>');
    for (const r of m.results || []) {
      const v = r.result;
      if (r.tool === 'projects' && Array.isArray(v)) h += `<table class="agt"><tr><th>项目</th><th>名称</th><th>套数</th><th>BOM行</th></tr>${v.map((p) => `<tr><td><a href="#/n/${p.code}/">${p.code}</a></td><td>${esc(p.name)}</td><td>${p.sets}</td><td>${p.bom_items}</td></tr>`).join('')}</table>`;
      else if (r.tool === 'find_part' && Array.isArray(v)) h += `<table class="agt">${v.map((o) => `<tr><td><a href="#/n/${esc((r.args || {}).code)}/${o.p}">${o.p}</a></td><td>${esc(o.n)}</td><td>${esc(o.no || '')}</td><td>×${o.tq || o.q}</td></tr>`).join('')}</table>`;
      else if (r.tool === 'project_info' && v && !v.error) h += `<table class="agt">${Object.entries(v).map(([k, x]) => `<tr><td>${esc(k)}</td><td>${esc(x)}</td></tr>`).join('')}</table>`;
      else if (r.tool === 'jobs' && Array.isArray(v)) h += `<table class="agt">${v.map((j) => `<tr><td>${esc(j.title)}</td><td>${STATE[j.state] || j.state}</td><td>${j.pct || 0}%</td><td>${esc(j.msg || '')}</td></tr>`).join('') || '<tr><td>没有任务</td></tr>'}</table>`;
      else if (v && v.job) h += `<div class="sm">已开始任务，进度看右边 →</div>`;
      else if (v && v.error) h += `<div class="sm warn">${esc(v.error)}</div>`;
    }
    return h;
  }
  async function ask(q, code) {
    HIST.push({ role: 'user', content: q }); drawMsgs(); const box = $('#agmsgs'); const w = document.createElement('div'); w.className = 'agm assistant'; w.innerHTML = '<div class="agdots">思考中<i>.</i><i>.</i><i>.</i></div>'; box.appendChild(w); box.scrollTop = 1e9;
    try {
      const r = await api('/chat', { history: HIST.slice(-12).map((m) => ({ role: m.role, content: m.content })), code: code || (window.RK && RK.code) || '' });
      HIST.push({ role: 'assistant', content: r.reply, results: r.results, by: r.by ? 'AG · ' + r.by : '' });
      for (const c of r.client || []) clientAct(c);
      if ((r.results || []).some((x) => x.result && x.result.job)) { jobsPanel(); bar(); }
    } catch (e) { HIST.push({ role: 'assistant', content: '出错了：' + e.message }); }
    saveHist(); drawMsgs();
  }
  function clientAct(c) {
    const a = c.args || {};
    if (c.tool === 'open_import') return window.RKAUX && RKAUX.newProject();
    if (c.tool === 'open_quote_upload') return quoteUpload();
    if (c.tool === 'goto') { const m = { home: 'home', bom: 'n', cls: 'cls', buy: 'buy', stock: 'stock', equip: 'equip', iss: 'iss', prog: 'prog', lib: 'lib', settings: 'set' }[a.page] || 'home'; location.hash = `#/${m}/${a.code || (window.RK && RK.code) || ''}/${a.p || ''}`; }
  }
  function quick(k, code) {
    code = code || (window.RK && RK.code);
    if (k === 'import') return window.RKAUX && RKAUX.newProject();
    if (k === 'qup') return quoteUpload();
    if (k === 'quote') return quoteDialog(code);
    if (k === 'jobs') return ask('查看任务进度', code);
    if (k === 'review') return run('/review', { code }, 'AI 审查已开始（并行开关打开时多个 agent 同时审）');
    if (k === 'lib') return run('/lib/scan', { code }, '开始扫描 ' + code + ' 的标准件：常用国标件自动建模入库');
    if (k === 'kb') return run('/kb/curate', {}, '知识员开始整理经验并备份到网盘');
  }
  async function run(p, b, msg) { try { await api(p, b); toast(msg); jobsPanel(); bar(); } catch (e) { alert(e.message); } }
  async function jobsPanel() {
    const box = $('#agjobs'); if (!box) return;
    try {
      const { jobs } = await api('/jobs');
      box.innerHTML = jobs.length ? jobs.slice(0, 12).map((j) => `<div class="agjob ${j.state}"><div class="t"><b>${esc(j.title)}</b><span>${STATE[j.state] || j.state}</span><small>${fmtT(j.updated)}</small></div>
        <div class="pb"><i style="width:${j.state === 'done' ? 100 : j.pct || 2}%"></i></div><div class="m">${esc(j.msg || '')}${j.steps && j.state === 'running' ? `<span class="sm"> · 第 ${(j.step || 0) + 1}/${j.steps.length} 步</span>` : ''}
        ${j.result && j.result.file ? ` <a class="btn sm" href="/api/ag/file?name=${encodeURIComponent(j.result.file)}" target="_blank">查看报价单 ↗</a>` : ''}${j.result && j.result.plan ? `<div class="sm">${j.result.plan.map(esc).join('<br>')}</div>` : ''}</div></div>`).join('') : '<div class="em">还没有任务。导入图纸或报价后，进度会显示在这里。</div>';
      if (jobs.some((j) => j.state === 'running' || j.state === 'queued')) setTimeout(() => { if ($('#agjobs') === box) jobsPanel(); }, 3000);
    } catch (e) { box.innerHTML = `<div class="em">${esc(e.message)}</div>`; }
  }
  async function projPanel() {
    const box = $('#agproj'); if (!box) return;
    const { projects } = await api('/projects');
    box.innerHTML = (RK.projects.some(p=>p.training)?'<div class="agp"><a href="/training.html" target="_blank">历史训练 · 客户原图与工厂资料对照 ↗</a></div>':'')+projects.map((p) => `<div class="agp"  data-c="${p.code}"><div class="n"><a href="#/n/${p.code}/"><b>${p.code}</b></a> ${esc(p.name)}<small>${p.weight ? p.weight + ' kg/套 · ' : ''}更新 ${fmtT(p.updated)}</small></div>
      <label>套数 <input type="number" min="1" value="${p.sets || 1}" ${can('import_project') ? '' : 'disabled'}></label>
      ${can('quote') ? '<button class="btn sm ghost" data-a="quote">报价</button>' : ''}${can('delete_project') ? '<button class="btn sm ghost danger" data-a="del">删除</button>' : ''}</div>`).join('');
    box.onchange = async (e) => { const r = e.target.closest('.agp'); if (!r || e.target.type !== 'number') return; try { const { sets } = await api('/projects/sets', { code: r.dataset.c, sets: +e.target.value }); setSets(r.dataset.c, sets); toast(`${r.dataset.c} 改为 ${sets} 套`); } catch (er) { alert(er.message); } };
    box.onclick = async (e) => {
      const b = e.target.closest('[data-a]'); if (!b) return; const c = b.closest('.agp').dataset.c;
      if (b.dataset.a === 'quote') quoteDialog(c);
      if (b.dataset.a === 'del') delProject(c);
    };
  }
  function setSets(code, sets) { const p = window.RK && RK.projects.find((x) => x.code === code); if (p) p.sets = sets; if (window.RK) delete RK.books[code]; }
  async function delProject(c) {
    const t = prompt(`删除项目 ${c}？\n数据会挪到备份目录（backup/_deleted），需要时能找回。\n确认请输入项目代号：`); if (t !== c) return;
    try { const r = await api('/projects/delete', { code: c }); toast(r.msg, 4000); if (window.RK) RK.projects = RK.projects.filter((p) => p.code !== c); setTimeout(() => location.reload(), 1200); } catch (e) { alert(e.message); }
  }
  async function quoteDialog(code) {
    const ps = ((window.RK && RK.projects) || []).filter(p=>!p.training&&!p.development); let tpl = false; try { tpl = (await api('/quote/template')).has; } catch (e) {}
    const d = mask(`<h3>报价</h3><label>项目<select name="code">${ps.map((p) => `<option value="${p.code}" ${p.code === code ? 'selected' : ''}>${p.code} ${esc(p.short || p.name)}</option>`).join('')}</select></label>
      <label>套数<input name="sets" type="number" min="1" value="${(ps.find((p) => p.code === code) || {}).sets || 1}"></label>
      <div class="sm"><label style="display:inline-flex"><input type="checkbox" name="tpl" ${tpl ? 'checked' : 'disabled'} style="width:auto;flex:none"> 套用公司报价模板</label> ${tpl ? '（已上传）' : '（还没上传，可在下面上传，或用系统默认格式）'} <a id="uptpl" style="cursor:pointer">上传公司模板 Excel</a></div>
      <p class="sm">算法：材料重量×材料单价 + 重量×工序费率 + 标准件/外购件估价 + 管理费/利润/税（单价在「设置 → 报价单价」改）。</p>
      <div class="row"><span class="grow"></span><button class="btn sm ghost" data-x>取消</button><button class="btn sm" data-go>开始报价</button></div>`);
    $('[data-x]', d).onclick = () => d.remove();
    $('#uptpl', d).onclick = async () => { const [f] = await pickFiles({ accept: '.xlsx' }); if (!f) return; await api('/quote/template', f); toast('模板已上传'); d.remove(); quoteDialog(code); };
    $('[data-go]', d).onclick = async () => { const v = { code: $('[name=code]', d).value, sets: +$('[name=sets]', d).value || 1, template: $('[name=tpl]', d).checked }; d.remove(); await run('/quote', v, '报价已开始，完成后在「任务进度」查看'); if (!$('#agjobs')) location.hash = '#/home/'; };
  }
  async function quoteUpload() {
    const d = mask(`<h3>上传资料只报价（不建模，几十秒出单）</h3><p class="sm">适合还不确定做不做的询价单：把客户资料（含 BOM 表 xls）选进来，系统只解析 BOM 算报价。确定要做了再用「导入图纸（全自动）」。</p>
      <label>代号<input name="code" placeholder="如 XJ2611（字母数字）"></label><label>套数<input name="sets" type="number" min="1" value="1"></label>
      <div class="row"><button class="btn sm ghost" data-f>选压缩包/文件</button><button class="btn sm ghost" data-d>选整个文件夹</button><span class="sm" id="qfn"></span></div>
      <div class="sm"><label style="display:inline-flex"><input type="checkbox" name="tpl" style="width:auto;flex:none" checked> 有公司模板就套用</label></div><div id="qpg" class="sm"></div>
      <div class="row"><span class="grow"></span><button class="btn sm ghost" data-x>取消</button><button class="btn sm" data-go>开始</button></div>`, 'wide');
    let files = []; const show = () => ($('#qfn', d).textContent = `已选 ${files.length} 个文件`);
    $('[data-x]', d).onclick = () => d.remove();
    $('[data-f]', d).onclick = async () => { files = await pickFiles({ multiple: true, accept: '.zip,.xls,.xlsx,.dwg,.dxf,.pdf' }); show(); };
    $('[data-d]', d).onclick = async () => { files = await pickFiles({ dir: true }); show(); };
    $('[data-go]', d).onclick = async () => {
      if (!files.length) return alert('先选文件'); const pg = $('#qpg', d); $('[data-go]', d).disabled = true;
      try {
        const { id } = await api('/qupload/new', {});
        for (let i = 0; i < files.length; i++) { const f = files[i]; pg.textContent = `上传 ${i + 1}/${files.length}`; await api('/qupload/put?' + new URLSearchParams({ id, path: f.webkitRelativePath || f.name }), f); }
        await api('/qupload/start', { id, code: $('[name=code]', d).value.trim(), sets: +$('[name=sets]', d).value || 1, template: $('[name=tpl]', d).checked });
        d.remove(); toast('报价已开始'); jobsPanel(); bar(); if (!$('#agjobs')) location.hash = '#/home/';
      } catch (e) { pg.textContent = '失败：' + e.message; $('[data-go]', d).disabled = false; }
    };
  }

  // ---------- 设置 ----------
  const TABS = [['api', 'API 接入'], ['roles', '岗位分工'], ['people', '人员与权限'], ['price', '报价单价'], ['kb', '知识库'], ['backup', '备份']];
  async function settings(main, tab) {
    tab = tab || 'api';
    main.innerHTML = `<div class="page agset"><h2>系统设置 <small>填好 API Key，系统自动分岗位、自动路由、断线自动换备用模型</small></h2><div class="agtabs">${TABS.map(([k, n]) => `<a href="#/set/${(window.RK && RK.code) || ''}/${k}" class="${k === tab ? 'on' : ''}">${n}</a>`).join('')}</div><div id="agsb"><div class="em">读取中…</div></div></div>`;
    const box = $('#agsb');
    if (tab === 'people') return people(box);
    if (!can('settings')) { box.innerHTML = '<div class="em">只有管理员能改系统设置。</div>'; return; }
    try { A.cfg = await api('/config'); } catch (e) { box.innerHTML = `<div class="em">${esc(e.message)}</div>`; return; }
    ({ api: apiTab, roles: rolesTab, price: priceTab, kb: kbTab, backup: backupTab }[tab] || apiTab)(box);
  }
  function apiTab(box) {
    const c = A.cfg.config, pre = A.cfg.presets;
    box.innerHTML = `<div class="agcard"><h3>已接入的平台</h3>${c.providers.length ? c.providers.map((p) => `<div class="agprov" data-id="${p.id}">
        <div><b>${esc(p.name)}</b> <span class="sm">${esc(p.base_url)}</span><br><span class="sm">Key：${esc(p.key_mask || '没填')} · 模型 ${(p.models || []).length} 个（实测可用 ${(p.models || []).filter((m) => (m.probe || {}).ok).length}，能看图 ${(p.models || []).filter((m) => m.caps && m.caps.vision && (!m.probe || m.probe.ok)).length}）· 检测于 ${fmtT(p.checked) || '未检测'}</span>${p.list_err ? `<div class="sm warn">${esc(p.list_err)}</div>` : ''}</div>
        <label class="sm"><input type="checkbox" data-a="en" ${p.enabled !== false ? 'checked' : ''}> 启用</label><button class="btn sm ghost" data-a="chk">重新检测</button><button class="btn sm ghost" data-a="key">换 Key</button><button class="btn sm ghost danger" data-a="del">删除</button></div>`).join('') : '<div class="em">还没有接入任何大模型。下面选平台、粘贴 API Key 即可。</div>'}</div>
      <div class="agcard"><h3>接入一个平台</h3><div class="agform"><label>平台<select id="pp">${pre.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select></label>
        <label>接口地址<input id="pu" placeholder="https://…/v1"></label><label>API Key<input id="pk" type="password" placeholder="sk-…"></label><label>显示名称<input id="pn" placeholder="可不填"></label>
        <button class="btn" id="padd">保存并自动检测</button></div><p class="sm">保存后系统会：拉取这家的模型清单 → 逐个实测（能不能对话、多快、能不能看图）→ 按岗位自动分工。接多家时自动拆分任务、每家干一部分；某个模型出错会自动熔断换备用，不断线。</p></div>
      <div class="agcard"><h3>花费上限</h3><label class="sm">每天最多 <input id="bud" type="number" min="0" max="1000" step="1" value="${(c.budget || {}).usd_day ?? 10}" style="width:70px"> 美元，每月最多 <input id="budm" type="number" min="0" max="1000" step="1" value="${(c.budget || {}).usd_month ?? 0}" style="width:70px"> 美元（0 = 不限），到了自动停</label> <span class="sm" id="budw"></span></div>
      <div class="agcard"><h3>多 agent 并行</h3><label class="sm"><input type="checkbox" id="par" ${c.parallel.enabled ? 'checked' : ''}> 开启并行模式（任务多、时间紧时开；按可用模型数自动开多个 agent 同时干）</label>
        <label class="sm">最多同时 <input id="parm" type="number" min="0" max="16" value="${c.parallel.max || 0}" style="width:60px"> 个（0 = 自动）</label> <span class="sm" id="parw"></span></div>`;
    api('/usage').then((r) => ($('#budw').textContent = `今天约 ${(r.today_usd || 0).toFixed(2)} 美元，本月约 ${(r.month_usd || 0).toFixed(2)} 美元（按公开报价估算）`)).catch(() => {});
    const sel = $('#pp'), url = $('#pu'); const sync = () => { const x = pre.find((y) => y.id === sel.value); url.value = x.base_url; url.readOnly = !!x.base_url; }; sel.onchange = sync; sync();
    $('#padd').onclick = async () => {
      const k = $('#pk').value.trim(); if (!k) return alert('请粘贴 API Key'); if (!url.value.trim()) return alert('请填接口地址');
      try { const r = await api('/providers', { preset: sel.value, base_url: url.value.trim(), key: k, name: $('#pn').value.trim() || undefined }); toast('已保存，正在检测模型…'); bar(); waitJob(r.job, () => settings($('#mn'), 'roles')); } catch (e) { alert(e.message); }
    };
    box.onclick = async (e) => {
      const b = e.target.closest('[data-a]'); if (!b || b.dataset.a === 'en') return; const id = b.closest('[data-id]').dataset.id;
      if (b.dataset.a === 'chk') { const r = await api('/providers/check', { id }); toast('开始检测'); bar(); waitJob(r.job, () => settings($('#mn'), 'api')); }
      if (b.dataset.a === 'key') { const k = prompt('新的 API Key：'); if (k) { const r = await api('/providers', { id, key: k }); toast('已更换，重新检测中'); waitJob(r.job, () => settings($('#mn'), 'api')); } }
      if (b.dataset.a === 'del' && confirm('删除这个平台？')) { await api('/providers/del', { id }); settings($('#mn'), 'api'); }
    };
    box.onchange = async (e) => {
      if (e.target.dataset.a === 'en') { await api('/providers', { id: e.target.closest('[data-id]').dataset.id, enabled: e.target.checked }); toast('已更新'); }
      if (e.target.id === 'budm') { try { await api('/budget', { usd_month: +e.target.value || 0 }); toast('已更新'); } catch (er) { alert(er.message); } }
      if (e.target.id === 'bud') { try { await api('/budget', { usd_day: +e.target.value || 0 }); toast('已更新'); } catch (er) { alert(er.message); } }
      if (e.target.id === 'par' || e.target.id === 'parm') { const r = await api('/parallel', { enabled: $('#par').checked, max: +$('#parm').value || 0 }); $('#parw').textContent = `当前会同时开 ${r.workers} 个 agent`; }
    };
  }
  async function waitJob(id, done) { for (let i = 0; i < 200; i++) { await new Promise((r) => setTimeout(r, 2500)); try { const { job } = await api('/job?id=' + id); if (job && (job.state === 'done' || job.state === 'error')) { toast((job.state === 'done' ? '✓ ' : '✗ ') + job.msg, 5000); return done && done(job); } } catch (e) {} } }
  async function rolesTab(box) {
    const { assign, workers } = await api('/assign'); const R = A.cfg.roles, P = A.cfg.pipeline, ov = A.cfg.config.role_override || {};
    const all = []; A.cfg.config.providers.forEach((p) => (p.models || []).filter((m) => !m.probe || m.probe.ok).forEach((m) => all.push([p.id + '/' + m.id, m.id + ' · ' + p.name])));
    box.innerHTML = `<div class="agcard"><h3>岗位分工（全自动，越用越准）</h3><p class="sm">系统按每个模型的实测能力分岗：看图的必须是视觉模型；报价对表头用便宜的；复核员和识图员一定不是同一个模型。每次复核结果都会回写分数，分工自动调整。只有一家平台、一个模型时也一样分岗，各岗位用不同的提示词和知识库。当前并行度：${workers} 个 agent。</p>
      <table class="agt"><tr><th>岗位</th><th>负责什么</th><th>主力模型</th><th>备用</th><th>手动指定（一般不用）</th></tr>${R.map((r) => { const a = assign[r.id] || []; return `<tr><td><b>${r.name}</b></td><td class="sm">${esc(r.desc)}</td><td>${a[0] ? esc(a[0].model) + `<div class="sm">${esc(a[0].pname)}</div>` : '<span class="warn">没有可用模型</span>'}</td><td class="sm">${a.slice(1, 3).map((x) => esc(x.model)).join('<br>')}</td>
        <td><select data-role="${r.id}"><option value="">自动</option>${all.map(([k, n]) => `<option value="${esc(k)}" ${ov[r.id] === k ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></td></tr>`; }).join('')}</table></div>
      <div class="agcard"><h3>内部工作流</h3><p class="sm">能用脚本的全用脚本（不花钱、不出错）；只有脚本判不了的才交给对应岗位的模型；复核不通过不入库。</p><table class="agt">${P.map(([s, who], i) => `<tr><td>${i + 1}</td><td>${esc(s)}</td><td>${who === 'script' ? '<span class="chip">脚本</span>' : `<b>${esc((R.find((r) => r.id === who) || {}).name || who)}</b>`}</td></tr>`).join('')}</table></div>
      <div class="agcard"><h3>用量（按天）</h3><div id="agusage" class="sm">读取中…</div></div>`;
    box.onchange = async (e) => { const s = e.target.closest('[data-role]'); if (s) { await api('/role_override', { role: s.dataset.role, key: s.value }); toast('已更新'); } };
    try { const { days } = await api('/usage'); $('#agusage').innerHTML = days.length ? `<table class="agt"><tr><th>日期</th><th>调用</th><th>输入 token</th><th>输出 token</th><th>约合美元</th></tr>${days.reverse().map(([d, v]) => `<tr><td>${d}</td><td>${v.calls}</td><td>${v.in}</td><td>${v.out}</td><td>${(v.usd || 0).toFixed(3)}</td></tr>`).join('')}</table>` : '还没有调用记录'; } catch (e) {}
  }
  async function priceTab(box) {
    const p = A.cfg.config.prices; const T = (window.RK && RK.books && Object.values(RK.books)[0] && Object.values(RK.books)[0].trades) || {};
    box.innerHTML = `<div class="agcard"><h3>材料单价（元/kg）</h3><div class="aggrid">${Object.entries(p.material).map(([k, v]) => `<label>${esc(k)}<input data-g="material" data-k="${esc(k)}" type="number" step="0.1" value="${v}"></label>`).join('')}</div></div>
      <div class="agcard"><h3>工序费率（元/kg，按零件重量折算工时）</h3><div class="aggrid">${Object.entries(p.route).map(([k, v]) => `<label>${esc(T[k] || k)}<input data-g="route" data-k="${k}" type="number" step="0.1" value="${v}"></label>`).join('')}</div></div>
      <div class="agcard"><h3>其它</h3><div class="aggrid"><label>标准件 元/件<input data-k="std_unit" type="number" value="${p.std_unit}"></label><label>外购件 元/件(估)<input data-k="buy_unit" type="number" value="${p.buy_unit}"></label>
      <label>管理费 %<input data-k="manage_pct" type="number" value="${p.manage_pct}"></label><label>利润 %<input data-k="profit_pct" type="number" value="${p.profit_pct}"></label><label>税率 %<input data-k="tax_pct" type="number" value="${p.tax_pct}"></label></div>
      <button class="btn" id="psave">保存</button> <button class="btn ghost" id="ptpl">上传公司报价模板 Excel</button></div>`;
    $('#psave').onclick = async () => { const b = { material: {}, route: {} }; $$('input[data-k]', box).forEach((i) => { if (i.dataset.g) b[i.dataset.g][i.dataset.k] = +i.value; else b[i.dataset.k] = +i.value; }); await api('/prices', b); toast('已保存'); };
    $('#ptpl').onclick = async () => { const [f] = await pickFiles({ accept: '.xlsx' }); if (!f) return; await api('/quote/template', f); toast('公司模板已上传：报价时自动按模板表头填写（读表员对照表头）'); };
  }
  async function kbTab(box) {
    const { docs, pending } = await api('/kb/docs');
    box.innerHTML = `<div class="agcard"><h3>本地知识库 <small>跟着系统走；接入 API 后按岗位自动喂给模型；人工修正、复核不过、问题方案都会自动收集</small></h3>
      <div class="row"><input id="kbq" placeholder="搜索知识库" style="flex:1"><button class="btn sm" id="kbs">搜索</button>${can('ai_run') ? `<button class="btn sm ghost" id="kbc">整理新经验（${pending} 条待整理）并备份</button>` : ''}</div><div id="kbr"></div>
      <table class="agt">${docs.map((d) => `<tr><td><a data-doc="${esc(d.name)}">${esc(d.name)}</a></td><td class="sm">${(d.size / 1024).toFixed(1)} KB</td><td class="sm">${fmtT(d.mtime)}</td></tr>`).join('')}</table></div><div id="kbv"></div>`;
    $('#kbs').onclick = async () => { const { hits } = await api('/kb/search?q=' + encodeURIComponent($('#kbq').value)); $('#kbr').innerHTML = hits.map((h) => `<div class="kbhit"><b>${esc(h.doc)}</b><pre>${esc(h.text.slice(0, 600))}</pre></div>`).join('') || '<div class="em">没找到</div>'; };
    if ($('#kbc')) $('#kbc').onclick = () => run('/kb/curate', {}, '知识员开始整理');
    box.onclick = async (e) => {
      const a = e.target.closest('[data-doc]'); if (!a) return; const { text } = await api('/kb/doc?name=' + encodeURIComponent(a.dataset.doc));
      $('#kbv').innerHTML = `<div class="agcard"><h3>${esc(a.dataset.doc)}</h3><textarea id="kbt" style="width:100%;height:50vh;font:12px/1.5 ui-monospace,Menlo,monospace">${esc(text)}</textarea><button class="btn" id="kbw">保存</button></div>`;
      $('#kbw').onclick = async () => { await api('/kb/doc', { name: a.dataset.doc, text: $('#kbt').value }); toast('已保存'); }; $('#kbv').scrollIntoView();
    };
  }
  function backupTab(box) {
    const b = A.cfg.config.backup;
    box.innerHTML = `<div class="agcard"><h3>自动备份到网盘（WebDAV）</h3><p class="sm">知识库、人工修正记录、标准件库、模型评分每天自动打包备份。坚果云、Alist（挂百度/阿里/移动云盘）都支持 WebDAV。不填就只备份在本机。</p>
      <div class="agform"><label>WebDAV 地址<input id="bu" value="${esc(b.webdav_url)}" placeholder="https://dav.jianguoyun.com/dav/"></label><label>账号<input id="bn" value="${esc(b.user)}"></label><label>密码<input id="bp" type="password" placeholder="${b.password_set ? '已设置（不改就留空）' : ''}"></label>
      <label>目录<input id="bd" value="${esc(b.dir)}"></label><label class="sm"><input type="checkbox" id="ba" ${b.auto ? 'checked' : ''} style="width:auto;flex:none"> 每天自动备份</label>
      <button class="btn" id="bs">保存</button> <button class="btn ghost" id="br">立即备份</button></div><p class="sm">上次：${fmtT(b.last) || '没有'} ${esc(b.last_msg || '')}</p></div>`;
    $('#bs').onclick = async () => { await api('/backup/config', { webdav_url: $('#bu').value, user: $('#bn').value, password: $('#bp').value, dir: $('#bd').value, auto: $('#ba').checked }); toast('已保存'); };
    $('#br').onclick = () => run('/backup/run', {}, '开始备份');
  }
  // ---------- 人员与权限（花名册） ----------
  async function people(box) {
    if (!can('users')) { box.innerHTML = '<div class="em">你没有管理人员的权限。</div>'; return; }
    const [{ users }, P] = await Promise.all([wapi('/users'), wapi('/perms')]); const PN = Object.fromEntries((A.cfg && A.cfg.perms) || (await api('/config').catch(() => ({ perms: [] }))).perms || []);
    const RN = { admin: '管理员', boss: '老板', manager: '厂长/主管', tech: '技术/设计', buyer: '采购', store: '仓管', qc: '质检', worker: '工人', screen: '车间大屏' };
    box.innerHTML = `<div class="agcard"><h3>人员花名册 <small>拍照或上传 Excel 花名册，自动识别并按岗位配好权限；也可以逐个改</small></h3>
      <div class="row"><button class="btn sm" id="ppho">📷 拍照导入花名册</button><button class="btn sm" id="pxls">📄 Excel 导入花名册</button><span class="grow"></span><span class="sm">共 ${users.length} 人</span></div><div id="ppre"></div>
      <table class="agt" id="ptab"><tr><th>姓名</th><th>账号</th><th>部门</th><th>岗位</th><th>角色</th><th>权限（点击开关）</th>${A.me?.role === 'admin' ? '<th>会员功能</th>' : ''}<th>状态</th><th></th></tr>${users.map((u) => `<tr data-id="${u.id}"><td><b>${esc(u.name)}</b></td><td class="mono">${esc(u.username)}</td><td>${esc(u.dept || '')}</td><td>${esc(u.title || '')}</td>
        <td><select data-a="role">${P.roles.map((r) => `<option value="${r}" ${r === u.role ? 'selected' : ''}>${RN[r] || r}</option>`).join('')}</select></td>
        <td class="pchips">${P.perms.map((x) => `<i data-p="${x}" class="${u.perms.includes(x) ? 'on' : ''}" title="${esc(PN[x] || x)}">${esc(PN[x] || x)}</i>`).join('')}${u.custom_perms ? ' <a data-a="tpl" class="sm" title="恢复按角色的默认权限">↺默认</a>' : ''}</td>
        ${A.me?.role === 'admin' ? `<td><label class="sm" title="库存管理、生产进度、运输。开通后刷新生效"><input type="checkbox" data-a="member" ${u.member_tools === 1 ? 'checked' : ''}>会员</label></td>` : ''}
        <td><label class="sm"><input type="checkbox" data-a="act" ${u.active ? 'checked' : ''}>在职</label></td><td><a data-a="pw" class="sm">重置密码</a></td></tr>`).join('')}</table></div>`;
    const patch = async (id, b) => { const r = await wapi('/users/' + id, b, 'PATCH'); if (r.password) alert('新密码：' + r.password + '（让他登录后改掉）'); people(box); };
    box.onclick = async (e) => {
      const i = e.target.closest('[data-p]'), a = e.target.closest('[data-a]'); const tr = e.target.closest('tr[data-id]');
      if (i && tr) { const on = $$('.pchips i.on', tr).map((x) => x.dataset.p); const nx = i.classList.contains('on') ? on.filter((x) => x !== i.dataset.p) : on.concat(i.dataset.p); await patch(tr.dataset.id, { perms: nx }); }
      if (a && tr && a.dataset.a === 'pw' && confirm('重置这个人的密码？')) await patch(tr.dataset.id, { reset_password: true });
      if (a && tr && a.dataset.a === 'tpl') await patch(tr.dataset.id, { perms: null });
    };
    box.onchange = async (e) => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; if (e.target.dataset.a === 'role') await patch(tr.dataset.id, { role: e.target.value, perms: null }); if (e.target.dataset.a === 'member') {
        const cb = e.target; cb.disabled = true;
        try {
          await patch(tr.dataset.id, { member_tools: cb.checked });
          if (+tr.dataset.id === A.me.id) location.reload();
          else toast('会员功能已更新，对方刷新页面后生效');
        } catch (err) { cb.checked = !cb.checked; cb.disabled = false; toast(err.message); }
        return;
      }
      if (e.target.dataset.a === 'act') await patch(tr.dataset.id, { active: e.target.checked }); };
    const preview = (rows, by) => {
      const pre = $('#ppre'); if (!rows.length) { pre.innerHTML = '<div class="em">没识别出人员（表里要有「姓名」列；照片要清楚、正对）。</div>'; return; }
      pre.innerHTML = `<div class="agcard sub"><b>识别出 ${rows.length} 人</b> <span class="sm">（${esc(by)}；角色和权限按岗位自动配好，可以先改再建号）</span><table class="agt">${rows.map((r, i) => `<tr data-i="${i}"><td><input value="${esc(r.name)}" data-k="name"></td><td><input value="${esc(r.username)}" data-k="username" class="mono"></td><td>${esc(r.dept)}</td><td>${esc(r.title)}</td>
        <td><select data-k="role">${P.roles.filter((x) => x !== 'admin').map((x) => `<option value="${x}" ${x === r.role ? 'selected' : ''}>${RN[x]}</option>`).join('')}</select></td><td class="sm">${(r.trades || []).join(' ')}</td><td><input type="checkbox" data-k="on" checked></td></tr>`).join('')}</table>
        <button class="btn" id="pgo">一键建号并配权限</button></div>`;
      $('#pgo').onclick = async () => {
        const sel = $$('#ppre tr[data-i]').filter((tr) => $('[data-k=on]', tr).checked).map((tr) => { const r = rows[+tr.dataset.i]; const role = $('[data-k=role]', tr).value; return { ...r, name: $('[data-k=name]', tr).value, username: $('[data-k=username]', tr).value, role, perms: role === r.role ? r.perms : null }; });
        const { rows: out } = await wapi('/users/batch', { rows: sel });
        const w = window.open('', '_blank'); const html = `<meta charset="utf-8"><title>账号密码</title><h3>新建账号（首次登录要改密码）</h3><table border=1 cellpadding=6 style="border-collapse:collapse">${out.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.username || '')}</td><td>${esc(r.password || r.error || '')}</td><td>${esc(RN[r.role] || '')}</td></tr>`).join('')}</table><p>打印后发给本人，或剪成小条。</p>`;
        if (w) { w.document.write(html); w.document.close(); } else alert(out.map((r) => `${r.name} ${r.username || ''} ${r.password || r.error}`).join('\n'));
        people(box);
      };
    };
    $('#pxls').onclick = async () => { const [f] = await pickFiles({ accept: '.xlsx,.xls' }); if (!f) return; const t = toast('识别中…', 60000); try { const r = await api('/people/xlsx', f); t.remove(); preview(r.rows, r.by); } catch (er) { t.remove(); alert(er.message); } };
    $('#ppho').onclick = async () => { const [f] = await pickFiles({ accept: 'image/*', capture: 'environment' }); if (!f) return; const t = toast('识别中（有视觉模型用识图员，没有就用本机离线识别）…', 120000); try { const b = window.RKAUX ? await shrinkImg(f) : f; const r = await api('/people/image', b); t.remove(); preview(r.rows, r.by); } catch (er) { t.remove(); alert(er.message); } };
  }
  async function shrinkImg(file, max = 2400) {
    const img = await new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = URL.createObjectURL(file); });
    const k = Math.min(1, max / Math.max(img.width, img.height)); const c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); return await new Promise((ok) => c.toBlob(ok, 'image/jpeg', 0.9));
  }

  // ---------- 标准件库 / 外购件库 ----------
  async function lib(main, kind) {
    kind = kind || 'std';
    main.innerHTML = `<div class="page"><h2>${kind === 'std' ? '标准件库' : '外购件库'} <small>按物料号和规格查找。标为简化参考的模型供装配核对，制造前请核对原图。</small></h2>
      <div class="agtabs"><a href="#/lib/${(window.RK && RK.code) || ''}/std" class="${kind === 'std' ? 'on' : ''}">标准件</a><a href="#/lib/${(window.RK && RK.code) || ''}/buy" class="${kind === 'buy' ? 'on' : ''}">外购件</a></div>
      <div class="row" style="margin:8px 0"><input id="lq" placeholder="搜索名称、规格或物料号" style="flex:1;max-width:320px">${can('edit_model') ? `<button class="btn sm" id="lscan">扫描当前项目 ${(window.RK && RK.code) || ''} 自动入库</button><button class="btn sm ghost" id="lup">上传模型</button><button class="btn sm ghost" id="ldir">从网盘文件夹导入</button>` : ''}</div><div id="lres"></div></div>`;
    const draw = async () => {
      const { items } = await api('/lib?kind=' + kind + '&q=' + encodeURIComponent($('#lq').value)); const ok = items.filter((e) => e.status === 'ok').length;
      $('#lres').innerHTML = `<div class="sm" style="margin-bottom:6px">共 ${items.length} 项，已建模 ${ok}，待建模 ${items.length - ok}</div><table class="agt"><tr><th>名称</th><th>规格</th><th>标准</th><th>状态</th><th>来源</th><th>用在</th><th></th></tr>${items.map((e) => `<tr data-id="${esc(e.id)}"><td><b>${esc(e.name)}</b><div class="sm mono">${esc(e.partNo || e.id)}</div></td><td>${esc(e.spec || '')}<div class="sm">${esc(e.material || '')}</div></td><td>${esc(e.std || '')}</td>
        <td>${e.status === 'ok' ? '<span class="chip ok">✓ 已建模</span>' : '<span class="chip">待建模</span>'}</td><td class="sm">${esc(e.src || '')}</td><td class="sm">${(e.used || []).slice(0, 3).map(esc).join('<br>')}${(e.used || []).length > 3 ? '<br>…共 ' + e.used.length : ''}</td>
        <td>${e.status === 'ok' ? `<a data-a="view">预览</a> · <a href="/api/ag/lib/file?id=${encodeURIComponent(e.id)}&f=model.step" target="_blank">STEP ↗</a>` : can('edit_model') ? '<a data-a="up">上传模型</a>' : ''}</td></tr>`).join('')}</table>`;
    };
    $('#lq').oninput = () => { clearTimeout(lib.t); lib.t = setTimeout(draw, 200); }; draw();
    if ($('#lscan')) $('#lscan').onclick = async () => { await run('/lib/scan', { code: RK.code }, '开始扫描 BOM'); setTimeout(draw, 4000); };
    const upload = async (id) => { const [f] = await pickFiles({ accept: '.step,.stp,.igs,.iges,.stl' }); if (!f) return; const name = id ? '' : prompt('名称（如 SEW 减速机 R47）', f.name.replace(/\.\w+$/, '')) || f.name; const t = toast('上传转换中…', 60000); try { await api('/lib/upload?' + new URLSearchParams({ id: id || '', kind, name, fmt: f.name.split('.').pop() }), f); t.remove(); draw(); } catch (e) { t.remove(); alert(e.message); } };
    if ($('#lup')) $('#lup').onclick = () => upload('');
    if ($('#ldir')) $('#ldir').onclick = async () => { const p = prompt('网盘同步到本机的文件夹路径（如 ~/Google Drive/AI共享记忆/标准件库）'); if (p) { await run('/lib/import_dir', { path: p, kind }, '开始导入'); setTimeout(draw, 5000); } };
    $('#lres').onclick = (e) => { const a = e.target.closest('[data-a]'); if (!a) return; const id = a.closest('tr').dataset.id; if (a.dataset.a === 'up') upload(id); if (a.dataset.a === 'view') preview3d(id); };
  }
  async function preview3d(id) {
    const d = mask(`<h3>${esc(id)}</h3><div id="lv" style="width:min(640px,86vw);height:420px;background:#1c2230;border-radius:8px"></div><div class="row"><span class="grow"></span><button class="btn sm" data-x>关闭</button></div>`, 'wide');
    $('[data-x]', d).onclick = () => { V.dispose(); d.remove(); };
    const V = RK3D($('#lv', d)); const buf = await (await fetch('/api/ag/lib/file?id=' + encodeURIComponent(id) + '&f=mesh.stl')).arrayBuffer();
    const g = new THREE.STLLoader().parse(buf); V.setGeo({ x: [] }, null); V.show([]); V.addMesh(g); V.view('iso');
  }

  // ---------- 入口 ----------
  async function init() { try { A.me = (await wapi('/me')).user; } catch (e) {} bar(); }
  window.RKAG = { home, settings, lib, bar, init, can, quoteDialog, delProject, setSets, api, me: () => A.me, toast };
})();
