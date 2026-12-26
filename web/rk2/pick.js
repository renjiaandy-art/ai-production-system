/* 顶栏两件事：按产品分类找项目，登录入口 */
(() => {
  const $ = (s, r) => (r || document).querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  let SITE = '';                                                      // 带邮箱验证的外网入口，在系统设置 site_url 里填
  // ---------- 分类：按名称认产品，从上往下第一个对上的算。项目自己带 family 时以它为准 ----------
  const FAMILY = [
    ['吊具工装', /焊接胎|工装|夹具|吊梁|吊具/],
    ['空冷器', /空冷器/],
    ['水冷器', /水冷器|冷却器/],
    ['电机配套', /进风罩|电机.*底座|风罩/],
    ['输送设备', /提升机|给料机|输送|滚轮小车|驱动平台|卷筒|磁铁/],
    ['发动机支架', /发动机|油箱|排气|尾管|电池箱|配重板/],
    ['塔臂立柱', /塔臂|立柱|主轴/],
  ];
  const ORDER = ['空冷器', '水冷器', '电机配套', '塔臂立柱', '发动机支架', '输送设备', '吊具工装', '其他'];
  const order = (ps) => [...new Set(ps.map((p) => p.family).filter((f) => f && !ORDER.includes(f)))].concat(ORDER);   // 单独指定的分类（如合作单位）排最前
  const STATE = [['', '全部'], ['prod', '正式'], ['train', '训练'], ['dev', '研发']];
  const family = (p) => p.family || (FAMILY.find(([, re]) => re.test(p.name)) || ['其他'])[0];
  const state = (p) => (p.training ? 'train' : p.development ? 'dev' : 'prod');
  const label = (p) => {                                              // 名称里重复的代号和“训练”去掉，单独显示
    let n = p.name || '', rev = '';
    if (n.startsWith(p.code)) { n = n.slice(p.code.length); const m = n.match(/^-([A-Z])(?=[\s·]|$)/); if (m) { rev = m[1] + ' 版'; n = n.slice(2); } }
    n = n.replace(/^[\s·]*(训练\s*·)?[\s·]*/, '').replace(/历史训练（已发货）|（训练）/, '').replace(/[\s·]+$/, '');
    return (n || p.name) + (rev ? ' ' + rev : '');
  };
  const read = (k) => { try { return JSON.parse(localStorage.getItem(k)) || []; } catch (e) { return []; } };
  const seen = (code) => { try { localStorage.setItem('rk_recent', JSON.stringify([code, ...read('rk_recent').filter((c) => c !== code)].slice(0, 5))); } catch (e) {} };

  // ---------- 找项目 ----------
  function projects(S, reload) {
    let fam = '', st = '', q = '';
    const box = $('#pjm'), can = (p) => !!(window.RKAG && RKAG.can(p));
    const words = () => q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (p, noFam) => (!st || state(p) === st) && (noFam || !fam || family(p) === fam) && words().every((w) => (p.code + ' ' + p.name + ' ' + (p.short || '') + ' ' + family(p)).toLowerCase().includes(w));
    const row = (p) => {
      const s = state(p), edit = !p.training && can('import_project');
      return `<div class="pr${p.code === S.code ? ' on' : ''}"><a data-c="${esc(p.code)}" href="#"><b>${esc(p.code)}</b><span>${esc(label(p))}</span></a>${s === 'prod' ? '' : `<i class="ps ${s}">${s === 'train' ? '训练' : '研发'}</i>`}${edit ? `<label title="这个项目要做几套，材料请购和报价按套数算">套数<input class="pjs" type="number" min="1" value="${p.sets || 1}" data-s="${esc(p.code)}"></label>` : p.sets > 1 ? `<small>${p.sets} 套</small>` : ''}${!p.training && can('delete_project') ? `<button class="pd" data-d="${esc(p.code)}" title="挪到备份，可找回">删除</button>` : ''}</div>`;
    };
    const draw = () => {
      const base = S.projects.filter((p) => hit(p, true)), list = base.filter((p) => !fam || family(p) === fam);
      $('.pst', box).innerHTML = STATE.map(([k, n]) => `<button data-st="${k}" aria-pressed="${st === k}">${n} ${S.projects.filter((p) => !k || state(p) === k).length}</button>`).join('');
      $('.pfm', box).innerHTML = [['', '全部产品', base.length], ...order(S.projects).map((f) => [f, f, base.filter((p) => family(p) === f).length]).filter(([f, , n]) => n || f === fam)].map(([k, n, c]) => `<button data-f="${k}" aria-pressed="${fam === k}"><span>${n}</span><em>${c}</em></button>`).join('');
      const plain = !q && !fam && !st, rec = plain ? read('rk_recent').filter((c) => c !== S.code).map((c) => S.projects.find((p) => p.code === c)).filter(Boolean) : [];
      const part = (t, a) => (a.length ? `<h4>${t}</h4>${a.map(row).join('')}` : '');
      $('#pjl').innerHTML = part('最近打开', rec) + order(S.projects).map((f) => part(f, list.filter((p) => family(p) === f).sort((a, b) => ['prod', 'dev', 'train'].indexOf(state(a)) - ['prod', 'dev', 'train'].indexOf(state(b)) || (a.code > b.code ? 1 : -1)))).join('') || '<div class="em">没有匹配的项目，换个词或点“全部产品”。</div>';
    };
    const show = (on) => { box.style.display = on ? 'grid' : 'none'; $('#pjb').setAttribute('aria-expanded', on); };
    const open = (c) => { show(false); const r = location.hash.split('/')[1] || 'n'; location.hash = `#/${r === 's' ? 'n' : r}/${c}/`; };
    $('#pj').querySelector('#pjb').onclick = (e) => { e.stopPropagation(); const on = box.style.display !== 'grid'; if (on) { q = $('#pjq').value = ''; const b = $('#pjb').getBoundingClientRect(); box.style.left = Math.max(8, Math.min(b.left, innerWidth - Math.min(760, innerWidth - 16) - 8)) + 'px'; draw(); } show(on); if (on && innerWidth > 700) $('#pjq').focus(); };
    $('#pjq').oninput = (e) => { q = e.target.value.trim(); draw(); };
    $('#pjq').onkeydown = (e) => { if (e.key === 'Enter') { const a = $('#pjl [data-c]'); if (a && q) open(a.dataset.c); } if (e.key === 'Escape') { show(false); $('#pjb').focus(); } };
    box.onclick = (e) => {
      e.stopPropagation(); const b = e.target.closest('button,a'); if (!b) return;
      if (b.dataset.st != null) { st = b.dataset.st; return draw(); }
      if (b.dataset.f != null) { fam = b.dataset.f; draw(); $('#pjl').scrollTop = 0; return; }
      if (b.dataset.d) return RKAG.delProject(b.dataset.d);
      if (b.dataset.c) { e.preventDefault(); open(b.dataset.c); }
      if (b.id === 'pjnew') { show(false); window.RKAUX && RKAUX.newProject(); }
    };
    $('#pjl').onchange = async (e) => { const c = e.target.dataset.s; if (!c) return; try { const { sets } = await RKAG.api('/projects/sets', { code: c, sets: +e.target.value }); RKAG.setSets(c, sets); RKAG.toast(`${c} 改为 ${sets} 套`); if (c === S.code || /^#\/(cls|buy)\//.test(location.hash)) reload(); } catch (er) { alert(er.message); } };
    document.addEventListener('click', () => show(false));
  }
  const html = () => `<button id="pjb" aria-haspopup="true" aria-expanded="false"><small>项目</small><b id="pjc"></b><span id="pjn"></span><i>▾</i></button><div id="pjm"><div class="ptop"><input id="pjq" placeholder="查代号或名称，如 空冷器 71" aria-label="查找项目" autocomplete="off"><div class="pst"></div></div><div class="pfm"></div><div id="pjl"></div><div class="pjf"><a href="/training.html" target="_blank">训练对照 ↗</a><button id="pjnew">＋ 新建项目</button></div></div>`;

  // ---------- 登录 ----------
  const ROLE = { admin: '管理员', manager: '厂长', boss: '老板', tech: '技术', screen: '只读', buyer: '采购', qc: '质检', store: '仓库', worker: '工人' };
  const post = async (u, b) => { const r = await fetch(u, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(b || {}) }), j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || '服务没有回应，稍后再试'); return j; };
  function dialog(title, body) {
    const d = document.createElement('dialog'); d.className = 'lg'; d.setAttribute('aria-label', title);
    d.innerHTML = `<h3>${title}</h3>${body}<button class="lx" aria-label="关闭">×</button>`; document.body.append(d); d.showModal();
    d.onclose = () => d.remove(); $('.lx', d).onclick = () => d.close(); d.onclick = (e) => { if (e.target === d) d.close(); };
    return d;
  }
  const form = (d, fn) => { const f = $('form', d), er = $('.le', d); f.onsubmit = async (e) => { e.preventDefault(); const b = $('button[type=submit]', f); er.textContent = ''; b.disabled = true; try { await fn(Object.fromEntries(new FormData(f))); location.reload(); } catch (x) { er.textContent = x.message; b.disabled = false; } }; };
  const back = () => { const h = location.hash.replace(/^#\//, ''); return SITE + '/' + (/^[\w/.-]{1,80}$/.test(h) ? '?go=' + encodeURIComponent(h) : ''); };
  function signin(u) {
    const onSite = !SITE || location.origin === SITE;
    const d = dialog('登录', `${u.sso || onSite ? '' : `<section><b>公司邮箱</b><p>输入企业邮箱，收到验证码就能进。能看图纸、回复问题。开过账号的邮箱，进来就是自己的权限。</p><a class="btn" href="${back()}">用公司邮箱登录</a></section>`}
      <section><b>系统账号</b><p>管理员、技术、采购等有账号的人用这个。</p><form><label>账号<input name="username" autocomplete="username" autocapitalize="off" required></label><label>密码<input name="password" type="password" autocomplete="current-password" required></label><div class="le" role="alert"></div><button class="btn" type="submit">登录</button></form></section>`);
    form(d, (v) => post('/api/login', { username: v.username.trim(), password: v.password }));
  }
  function askName(u) {
    const d = dialog('写一下你的名字', `<p>你用 ${esc(u.email)} 登录了。回复问题时会显示这个名字，登记后只有管理员能改。</p><form><label>真实姓名<input name="name" maxlength="12" autocomplete="name" required></label><div class="le" role="alert"></div><button class="btn" type="submit">保存</button></form>`);
    form(d, (v) => post('/api/access-name', { name: v.name }));
  }
  function password() {
    const d = dialog('修改密码', `<form><label>旧密码<input name="old" type="password" autocomplete="current-password" required></label><label>新密码<input name="new" type="password" autocomplete="new-password" minlength="8" required></label><label>再输一次<input name="again" type="password" autocomplete="new-password" minlength="8" required></label><div class="le" role="alert"></div><button class="btn" type="submit">保存</button></form>`);
    form(d, (v) => { if (v.new !== v.again) throw new Error('两次输入的新密码不一样'); return post('/api/password', { old: v.old, new: v.new }); });
  }
  async function login() {
    const box = document.createElement('div'); box.id = 'usr'; $('#hd').append(box);
    let u; try { const j = await (await fetch('/api/me', { cache: 'no-store' })).json(); u = j.user || {}; SITE = String(j.site || '').replace(/\/+$/, ''); } catch (e) { return; }
    if (!u.id && !u.sso) { box.innerHTML = '<button class="ub in">登录</button>'; $('.ub', box).onclick = () => signin(u); return; }
    const name = u.name || u.username || u.email;
    box.innerHTML = `<button class="ub" aria-haspopup="true" aria-expanded="false"><i>${esc(name.slice(0, 1))}</i><span>${esc(name)}</span></button><div class="um" hidden><p><b>${esc(name)}</b><small>${esc(u.sso ? u.email : u.username)}　${u.sso ? '公司邮箱' : ROLE[u.role] || esc(u.role)}</small></p>${u.sso ? (u.name ? '' : '<button data-a="name">登记名字</button>') + '<button data-a="in">换系统账号登录</button>' : u.access ? '' : '<button data-a="pw">修改密码</button>'}<button data-a="out">退出登录</button></div>`;
    const m = $('.um', box), b = $('.ub', box), show = (on) => { m.hidden = !on; b.setAttribute('aria-expanded', on); };
    b.onclick = (e) => { e.stopPropagation(); show(m.hidden); }; document.addEventListener('click', () => show(false));
    m.onclick = async (e) => {
      const a = e.target.dataset.a; if (a === 'pw') password(); if (a === 'in') signin(u); if (a === 'name') askName(u);
      if (a === 'out') { if (u.sso || u.access) location.href = '/cdn-cgi/access/logout'; else { await post('/api/logout').catch(() => 0); location.reload(); } }
    };
    if (u.sso && !u.name) askName(u);
    if (u.must_change && !u.access) password();
  }
  window.RKPICK = { html, projects, login, seen, family, label };
})();
