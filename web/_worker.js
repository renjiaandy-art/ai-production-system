// AI生产系统 v0.1 —— Cloudflare Pages Advanced Mode（cf2）。绑定：DB(D1) FILES(R2) ASSETS(静态)
// 前端=云端网页；"数据处理后端"=车间电脑上的 agent，只向外连这里（注册码换令牌 → 轮询任务），不需要公网地址。
const PBKDF2_ITER = 100000;               // Workers 允许的最大值
const SESSION_DAYS = { default: 30, screen: 365 };
const MAX_UPLOAD = 95 * 1024 * 1024;
const enc = new TextEncoder();
const now = () => Math.floor(Date.now() / 1000);
const J = (o, s = 200, h = {}) => new Response(JSON.stringify(o), { status: s, headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...h } });
const bad = (m, s = 400) => J({ error: m }, s);

const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)));
const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
async function sha256hex(s) { const d = await crypto.subtle.digest('SHA-256', enc.encode(s)); return [...new Uint8Array(d)].map((x) => x.toString(16).padStart(2, '0')).join(''); }
async function pbk(pw, salt, iter) {
  const k = await crypto.subtle.importKey('raw', enc.encode(pw), 'PBKDF2', false, ['deriveBits']);
  return crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: iter }, k, 256);
}
async function hashPw(pw) { const salt = crypto.getRandomValues(new Uint8Array(16)); return `pbkdf2$${PBKDF2_ITER}$${b64(salt)}$${b64(await pbk(pw, salt, PBKDF2_ITER))}`; }
async function checkPw(pw, stored) {
  const [, it, s, h] = stored.split('$');
  const got = b64(await pbk(pw, unb64(s), +it));
  let d = 0; for (let i = 0; i < got.length; i++) d |= got.charCodeAt(i) ^ (h.charCodeAt(i) || 0);
  return d === 0 && got.length === h.length;
}
const rnd = (n = 24) => b64(crypto.getRandomValues(new Uint8Array(n))).replace(/[+/=]/g, '').slice(0, n * 4 / 3 | 0);
function genPw() { const a = 'abcdefghjkmnpqrstuvwxyz23456789'; let s = ''; const r = crypto.getRandomValues(new Uint8Array(8)); for (const x of r) s += a[x % a.length]; return s; }

const parse = (s, d) => { try { return JSON.parse(s); } catch { return d; } };
// ---------- AG：权限点（和 ag/core/people.py 一致）。用户可单独加减权限，像花名册一样管理 ----------
const PERMS = ['view_bom', 'view_drawing', 'download', 'edit_model', 'import_project', 'delete_project', 'quote', 'buy', 'stock', 'equip', 'issues', 'report', 'progress', 'ai_chat', 'ai_run', 'users', 'settings'];
const PERM_TPL = {
  admin: PERMS, boss: ['view_bom', 'view_drawing', 'download', 'quote', 'buy', 'stock', 'progress', 'issues', 'ai_chat'],
  manager: ['view_bom', 'view_drawing', 'download', 'edit_model', 'import_project', 'quote', 'buy', 'stock', 'equip', 'issues', 'report', 'progress', 'ai_chat', 'ai_run', 'users'],
  tech: ['view_bom', 'view_drawing', 'download', 'edit_model', 'import_project', 'quote', 'buy', 'equip', 'issues', 'progress', 'ai_chat', 'ai_run'],
  buyer: ['view_bom', 'quote', 'buy', 'stock', 'progress', 'ai_chat'], store: ['view_bom', 'buy', 'stock', 'progress'],
  qc: ['view_bom', 'view_drawing', 'issues', 'report', 'progress', 'ai_chat'], worker: ['view_bom', 'view_drawing', 'report'], screen: ['view_bom', 'progress'],
};
const permsOf = (u) => { const own = parse(u.perms, null); return Array.isArray(own) ? own.filter((x) => PERMS.includes(x)) : (PERM_TPL[u.role] || []); };
const can = (u, p) => u.role === 'admin' || permsOf(u).includes(p);
// 会员功能单独开通，管理员、岗位模板和访客都不自动获得。
const memberTools = u => !!u && !u.lan && !u.sso && u.member_tools === 1;
const pubUser = (u) => ({ id: u.id, email: u.email || '', sso: !!u.sso, access: !!u.access, member_tools: memberTools(u), username: u.username, name: u.name, role: u.role, trades: parse(u.trades, []), must_change: !!u.must_change, perms: permsOf(u), custom_perms: Array.isArray(parse(u.perms, null)), dept: u.dept || '', title: u.title || '', phone: u.phone || '', emp_no: u.emp_no || '' });
let USER_COLS = false;
async function ensureUserCols(env) {         // 老库自动加花名册字段（只跑一次）
  if (USER_COLS) return;
  for (const c of ['perms TEXT', 'dept TEXT', 'title TEXT', 'phone TEXT', 'emp_no TEXT', 'member_tools INTEGER NOT NULL DEFAULT 0']) { try { await env.DB.prepare('ALTER TABLE users ADD COLUMN ' + c).run(); } catch (e) {} }
  USER_COLS = true;
}
const cn = () => new Date(Date.now() + 8 * 3600e3);
const ym = (d = cn()) => d.toISOString().slice(0, 7);

// ---------- 身份 ----------
async function userOf(req, env) {
  const c = req.headers.get('cookie') || '';
  let tok = (c.match(/(?:^|; )sid=([^;]+)/) || [])[1];
  const a = req.headers.get('authorization') || '';
  if (a.startsWith('Bearer ')) tok = a.slice(7);
  if (tok) {                                  // 有凭证先认凭证；凭证过期/失效（如旧 cookie）就当没登录，按下面的本机/局域网规则
    const su = await env.DB.prepare('SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.h=? AND s.expires>? AND u.active=1').bind(await sha256hex(tok), now()).first();
    if (su || a.startsWith('Bearer ')) return su;
  }
  const au = await accessUser(req, env); if (au) return au;      // 从公司邮箱入口进来的，认得出是谁
  // 没有凭证一律是只读访客（车间大屏、看图纸三维）。Host 和来源 IP 请求头都能伪造，不能用来认定本机管理员。
  // 本机免密登录走 start.sh：用本机令牌换一次性登录码，见 /api/node/local-code 与 /api/local。
  return { id: 0, username: 'lan', name: '局域网访客', role: 'screen', trades: '[]', active: 1, lan: 1 };
}
async function nodeOf(req, env) {
  const a = req.headers.get('authorization') || '';
  if (!a.startsWith('Bearer ')) return null;
  return env.DB.prepare('SELECT * FROM nodes WHERE token_h=? AND revoked=0').bind(await sha256hex(a.slice(7))).first();
}
const isAdmin = (u) => u.role === 'admin';
const isMgr = (u) => ['admin', 'manager'].includes(u.role);   // 管理员或厂长：可代登记/撤销、管工人账号和单价
const canSee = (u) => ['admin', 'manager', 'boss', 'tech', 'screen', 'buyer', 'qc', 'store'].includes(u.role);   // 能看全部清单/统计
const canTech = (u) => ['admin', 'tech'].includes(u.role);
async function audit(env, u, action, detail) { await env.DB.prepare('INSERT INTO audit(ts,user_id,action,detail) VALUES(?,?,?,?)').bind(now(), u ? u.id : null, action, typeof detail === 'string' ? detail : JSON.stringify(detail)).run(); }
async function setting(env, k, d) { const r = await env.DB.prepare('SELECT v FROM settings WHERE k=?').bind(k).first(); return r ? r.v : d; }

async function newSession(env, user, req, days) {
  const tok = rnd(36);
  await env.DB.prepare('INSERT INTO sessions(h,user_id,expires,created,ua) VALUES(?,?,?,?,?)').bind(await sha256hex(tok), user.id, now() + days * 86400, now(), (req.headers.get('user-agent') || '').slice(0, 120)).run();
  return tok;
}

// ---------- 路由 ----------

// ---------- 文件存储：账户1 没开 R2，用 D1 分块存（接口与 R2 的 get/put/list 一致）----------
const CH = 900 * 1024;
function d1files(DB) {
  return {
    async head(key) {
      return DB.prepare('SELECT size FROM blob_meta WHERE key=?').bind(key).first();
    },
    async get(key) {
      const meta = await DB.prepare('SELECT size,ctype FROM blob_meta WHERE key=?').bind(key).first(); if (!meta) return null;
      const rows = (await DB.prepare('SELECT data FROM blobs WHERE key=? ORDER BY idx').bind(key).all()).results;
      const buf = new Uint8Array(meta.size); let off = 0;
      for (const r of rows) { const d = new Uint8Array(r.data); buf.set(d, off); off += d.length; }
      return { body: buf, size: meta.size, httpMetadata: { contentType: meta.ctype }, async text() { return new TextDecoder().decode(buf); }, async arrayBuffer() { return buf.buffer; }, async json() { return JSON.parse(new TextDecoder().decode(buf)); } };
    },
    async put(key, body, opts) {
      const buf = new Uint8Array(typeof body === 'string' ? new TextEncoder().encode(body) : await new Response(body).arrayBuffer());
      await DB.prepare('DELETE FROM blobs WHERE key=?').bind(key).run();
      for (let i = 0, n = 0; i < buf.length || n === 0; i += CH, n++) await DB.prepare('INSERT INTO blobs(key,idx,data) VALUES(?,?,?)').bind(key, n, buf.slice(i, i + CH)).run();
      await DB.prepare('INSERT OR REPLACE INTO blob_meta(key,size,ctype) VALUES(?,?,?)').bind(key, buf.length, (opts && opts.httpMetadata && opts.httpMetadata.contentType) || 'application/octet-stream').run();
    },
    async list() { const r = (await DB.prepare('SELECT key FROM blob_meta').all()).results; return { objects: r.map((x) => ({ key: x.key })), truncated: false }; },
  };
}
export default {
  async fetch(req, env) {
    if (!env.FILES) env.FILES = d1files(env.DB);
    const url = new URL(req.url);
    const p = url.pathname;
    try {
      if (p.startsWith('/api/')) return await api(req, env, url, p);
      if (p === '/rk2/ship.js') {
        if (!memberTools(await userOf(req, env))) return bad('未开通会员功能', 403);
        const res = await env.ASSETS.fetch(req);
        const out = new Response(res.body, res);
        out.headers.set('Cache-Control', 'private, no-store');
        return out;
      }
      if (p.startsWith('/m/')) {                 // 三维模型代码：必须登录才能取（图纸保密）
        const u = await userOf(req, env);
        if (!u) return new Response('请先登录', { status: 401 });
        return env.ASSETS.fetch(req);
      }
      return env.ASSETS.fetch(req);
    } catch (e) {
      return J({ error: '服务器错误：' + (e && e.message || e) }, 500);
    }
  },
};

async function api(req, env, url, p) {
  const M = req.method;
  // ---- 无需登录 ----
  if (p === '/api/login' && M === 'POST') return login(req, env);
  if (p === '/api/ping') return J({ ok: true, ts: now() });
  if (p === '/api/node/register' && M === 'POST') return nodeRegister(req, env);
  if (p === '/api/local' && M === 'GET') return localLogin(req, env, url);
  // ---- 车间后端(node)专用 ----
  if (p.startsWith('/api/node/')) {
    const n = await nodeOf(req, env);
    if (!n) return bad('后端令牌无效或已被吊销', 401);
    return nodeApi(req, env, url, p, n);
  }
  // ---- 用户登录后 ----
  await ensureUserCols(env);
  const u = await userOf(req, env);
  if (!u) return bad('请先登录', 401);
  if ((u.sso || u.access) && M !== 'GET' && /^(cross-site|same-site)$/.test(req.headers.get('sec-fetch-site') || '')) return bad('请在生产系统页面里操作', 403);   // 邮箱登录靠外层 cookie，别的网站代发的请求不认
  if (p === '/api/issue-talk' || p.startsWith('/api/issue-talk/')) return issueTalk(req, env, u, url, p, M);
  if (p === '/api/access-name' && M === 'POST') return accessName(req, env, u);
  if ((u.lan || u.sso) && M !== 'GET' && p !== '/api/login') return bad(u.sso ? '公司邮箱登录只能查看和回复问题；要修改请用系统账号登录' : '局域网访客只能查看；要修改请先登录', 403);
  if (p === '/api/model-share' || p === '/api/model-share/identity') return modelPublisher(req, env, u);
  if (p === '/api/perms') return J({ perms: PERMS, tpl: PERM_TPL, roles: ROLES });
  if (p.startsWith('/api/ag/')) return agProxy(req, env, u, url, p, M);
  if (p === '/api/logout' && M === 'POST') { const c = req.headers.get('cookie') || ''; const t = (c.match(/(?:^|; )sid=([^;]+)/) || [])[1]; if (t) await env.DB.prepare('DELETE FROM sessions WHERE h=?').bind(await sha256hex(t)).run(); return J({ ok: true }, 200, { 'set-cookie': 'sid=; Path=/; Max-Age=0' }); }
  if (p === '/api/me') return J({ user: pubUser(u), company: await setting(env, 'company', ''), site: await setting(env, 'site_url', '') });   // site_url：带邮箱验证的外网入口，没配就不显示邮箱登录
  if (p === '/api/password' && M === 'POST') {
    const b = await req.json(); if (!b.new || b.new.length < 4) return bad('新密码至少 4 位');
    if (!(await checkPw(b.old || '', u.pw))) return bad('旧密码不对');
    await env.DB.prepare('UPDATE users SET pw=?, must_change=0 WHERE id=?').bind(await hashPw(b.new), u.id).run();
    return J({ ok: true });
  }
  if (u.must_change) return bad('首次登录请先修改密码', 403);

  if (p === '/api/trades' && M === 'GET') return J({ trades: (await env.DB.prepare('SELECT * FROM trades WHERE active=1 ORDER BY seq').all()).results });
  if (p === '/api/projects' && M === 'GET') return projectsList(env);
  if (p === '/api/list' && M === 'GET') return tradeList(env, u, url);
  if (p === '/api/progress' && M === 'GET') {
    if (!memberTools(u) && !url.searchParams.get('assembly')) return bad('未开通会员功能', 403);
    return progress(env, url);
  }
  if (p === '/api/model-status' && M === 'GET') {
    if (!url.searchParams.get('project')) return bad('缺项目号', 400);
    return progress(env, url, true);
  }
  if (p === '/api/dashboard' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); return dashboard(env); }
  if (p === '/api/stats/monthly' && M === 'GET') return statsMonthly(env, u, url);
  let m;
  if ((m = p.match(/^\/api\/tasks\/(\d+)\/done$/)) && M === 'POST') return taskDone(req, env, u, +m[1]);
  if ((m = p.match(/^\/api\/logs\/(\d+)\/undo$/)) && M === 'POST') return logUndo(env, u, +m[1]);
  if (p === '/api/mylogs') return myLogs(env, u, url);
  if ((m = p.match(/^\/api\/part\/(\d+)$/))) return partDetail(env, +m[1]);
  if ((m = p.match(/^\/api\/assembly\/(\d+)\/model$/))) return assemblyModel(env, +m[1]);
  if ((m = p.match(/^\/api\/assembly\/(\d+)\/edits$/))) {      // 三维里人工改过的位置/隐藏/批注（给 A 读回去找问题）
    const key = `edits/${+m[1]}.json`;
    if (M === 'GET') { const o = await env.FILES.get(key); return J({ edits: o ? parse(await o.text(), []) : [] }); }
    if (!(isMgr(u) || canTech(u))) return bad('无权限', 403);
    const b = await req.json(); const list = (Array.isArray(b.edits) ? b.edits : []).slice(0, 500).map((e) => ({ ...e, by: u.name, ts: now() }));
    await env.FILES.put(key, JSON.stringify(list), { httpMetadata: { contentType: 'application/json' } }); await audit(env, u, 'model_edit', { asm: +m[1], n: list.length });
    return J({ ok: true, n: list.length });
  }
  if (p === '/api/drawings' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); return drawingList(env, url); }
  if (p === '/api/drawing' && M === 'GET') return drawingView(env, url);
  if (p === '/api/partdrawing' && M === 'GET') return partDrawing(env, +url.searchParams.get('part'));
  if (p === '/api/file') return fileGet(env, u, url);
  if (p === '/api/laser' && M === 'GET') return laserList(env, u);
  if (p === '/api/nesting' && M === 'GET') return nesting(env, u, url);
  if (p === '/api/shipping' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); return shipping(env, url); }
  if (p === '/api/files' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); const px = url.searchParams.get('prefix') || ''; if (!/^(prod|cls|nest|step|orig)\//.test(px)) return bad('prefix 不对'); 
    const rows=(await env.DB.prepare('SELECT key,name,size,created,kind FROM files WHERE key LIKE ? ORDER BY key').bind(px+'%').all()).results;
    const retired = new Set((await env.DB.prepare("SELECT part_no FROM parts WHERE spec LIKE '冷拉扁钢 %锯床 %' AND route LIKE '%\"SAW\"%'").all()).results.map(x=>x.part_no));
    return J({files:rows.filter(f=>!retired.has(cutPart(f.key)))});
  }
  if (p === '/api/part3d' && M === 'GET') {       // 三视图相交法生成的零件实体（通过自动验收的才有）
    const r = await env.DB.prepare('SELECT p.part_no, pr.code pc FROM parts p JOIN projects pr ON pr.id=p.project_id WHERE p.id=?').bind(+url.searchParams.get('part')).first();
    const o = r && await env.FILES.get(`p3d/${r.pc}/${r.part_no}.json`); return J(o ? parse(await o.text(), null) || {} : {});
  }
  // ---------- 待办（审图沟通/缺图/各部门事项）：设计师勾"解决了"，后台自动更新；每日工作汇报 ----------
  if (p === '/api/todos' && M === 'GET') {
    if (u.role === 'worker') return bad('无权限', 403);
    const pc = (url.searchParams.get('project') || 'DEMO1').replace(/[^A-Za-z0-9_-]/g, ''); const o = await env.FILES.get(`todo/${pc}.json`);
    return J({ items: o ? parse(await o.text(), []) : [] });
  }
  if (p === '/api/todos' && M === 'POST') {
    if (!['admin', 'manager', 'tech', 'boss'].includes(u.role)) return bad('无权限', 403);
    const b = await req.json(); const pc = String(b.project || 'DEMO1').replace(/[^A-Za-z0-9_-]/g, ''); const key = `todo/${pc}.json`;
    const o = await env.FILES.get(key); const list = o ? parse(await o.text(), []) : [];
    if (b.add) { const t = b.add; list.push({ id: 'T' + Date.now().toString(36) + Math.floor(Math.random() * 99), kind: t.kind || 'comm', dept: t.dept || '设计', text: String(t.text || '').slice(0, 300), drawing_no: t.drawing_no || '', ask: t.ask || '', done: false, created: now(), by: u.name }); }
    else if (b.id) { const it = list.find((x) => x.id === b.id); if (!it) return bad('没有这条'); if (b.done !== undefined) { it.done = !!b.done; it.done_by = b.done ? u.name : null; it.done_ts = b.done ? now() : null; } if (b.note !== undefined) it.note = String(b.note).slice(0, 300); if (b.file) it.file = b.file; }
    else if (b.replace && isAdmin(u)) { list.length = 0; list.push(...b.replace); }
    await env.FILES.put(key, JSON.stringify(list), { httpMetadata: { contentType: 'application/json' } }); return J({ ok: true, n: list.length });
  }
  if (p === '/api/report' && M === 'GET') {
    if (u.role === 'worker') return bad('无权限', 403);
    const d = (url.searchParams.get('date') || new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10)).replace(/[^0-9-]/g, ''); const o = await env.FILES.get(`report/${d}.json`);
    return J({ date: d, reports: o ? parse(await o.text(), []) : [] });
  }
  if (p === '/api/report' && M === 'POST') {
    if (!['admin', 'manager', 'tech', 'boss'].includes(u.role)) return bad('无权限', 403);
    const b = await req.json(); const d = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10); const key = `report/${d}.json`;
    const o = await env.FILES.get(key); const list = o ? parse(await o.text(), []) : []; const i = list.findIndex((x) => x.uid === u.id);
    const r = { uid: u.id, name: u.name, dept: ({ tech: '设计', manager: '厂长/车间', boss: '老板', admin: '管理' })[u.role] || u.role, done: String(b.done || '').slice(0, 1500), help: String(b.help || '').slice(0, 1000), ts: now() };
    if (i >= 0) list[i] = r; else list.push(r);
    await env.FILES.put(key, JSON.stringify(list), { httpMetadata: { contentType: 'application/json' } }); return J({ ok: true });
  }
  if (p === '/api/splitstatus' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); return splitStatus(env, url.searchParams.get('project')); }
  if (p === '/api/bom' && M === 'GET') {
    if (!canSee(u)) return bad('无权限', 403);
    const rows = (await env.DB.prepare(`SELECT p.id,p.part_no,p.drawing_no,p.name,p.spec,p.material,p.thickness,p.qty,p.unit_weight,p.kind,p.category,p.route,p.model_ref,p.note,p.dim_l,p.dim_w,p.dim_h,p.blank_l,p.blank_w,p.parent_no,p.drawing_key,a.code asm_code,a.name asm_name,a.id asm_id,a.model_type FROM parts p JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id WHERE pr.code=? ORDER BY a.id,p.id`).bind(url.searchParams.get('project')).all()).results;
    const out = rows.map((r) => {
      const kind = r.kind || (r.category === '标准件' ? 'standard' : r.category === '外购件' ? 'purchased' : 'part'); const f = [];
      if (kind === 'part' || kind === 'assembly') {
        if (!r.drawing_no) f.push(['red', '没有图号']);
        if (!r.unit_weight) f.push(['red', '没读到单重']);
        if (!r.material && !r.spec) f.push(['red', '没读到材料/规格']);
        if (kind === 'part' && !r.drawing_key) f.push(['orange', '没有自己的零件图（画在总图里，需补画/核对）']);
        if (/⚠|待确认|不符/.test(r.note || '')) f.push(['yellow', '重量或尺寸与图纸对不上，待确认']);
        if (kind === 'part' && !r.dim_l) f.push(['yellow', '没有外形尺寸（装车/排版算不了）']);
        if (kind === 'part' && !r.model_ref) f.push(['blue', '还没建三维模型']);
      }
      return { id: r.id, asm_id: r.asm_id, asm_code: r.asm_code, asm_name: r.asm_name, drawing_no: r.drawing_no, name: r.name, spec: r.spec, material: r.material, thickness: r.thickness, qty: r.qty, unit_weight: r.unit_weight, kind, route: parse(r.route, []), parent_no: r.parent_no, dim: r.dim_l ? [r.dim_l, r.dim_w, r.dim_h] : null, blank: r.blank_l ? [r.blank_l, r.blank_w] : null, note: r.note, has_drawing: !!r.drawing_key, flags: f };
    });
    return J({ rows: out });
  }
  if (p === '/api/files' && M === 'DELETE') { if (!isAdmin(u)) return bad('无权限', 403); const k = url.searchParams.get('key') || ''; if (!/^(prod|cls|nest|step|orig|thumb|p3d|mz)\//.test(k)) return bad('key 不对'); await env.DB.batch([env.DB.prepare('DELETE FROM blobs WHERE key=?').bind(k), env.DB.prepare('DELETE FROM blob_meta WHERE key=?').bind(k), env.DB.prepare('DELETE FROM files WHERE key=?').bind(k)]); return J({ ok: true }); }
  if (p === '/api/projstats' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); return projStats(env, url.searchParams.get('project')); }
  if (p.startsWith('/api/stock')) {
    if (!memberTools(u)) return bad('未开通会员功能', 403);
    return stockApi(req, env, u, url, p, M);
  }
  if (p === '/api/buy/available' && M === 'GET') {
    // 请购只读计算缺口所需字段，不提供库存日志、位置和管理操作。
    await ensureStock(env);
    const items = (await env.DB.prepare('SELECT type,grade,spec,L,W,qty FROM stock WHERE qty>0 ORDER BY type, grade, spec, L DESC').all()).results;
    return J({ items });
  }
  if (p === '/api/inspection') return inspectionApi(req,env,u,url,M);
  if (p.startsWith('/api/issues')) return issuesApi(req, env, u, url, p, M);
  if (p.startsWith('/api/svc/')) {               // 本机服务：拍照识别(OCR)、新建项目导入 —— 转给 127.0.0.1:8791/svc/*
    const sub = p.slice(5); const write = M !== 'GET';
    if (sub.startsWith('svc/proj/')) {
      if (!['admin', 'manager', 'tech'].includes(u.role)) return bad('只有技术员或管理员能查看导入批次', 403);
      if (!write && !['svc/proj/status','svc/proj/list','svc/proj/capabilities'].includes(sub)) return bad('请从导入窗口提交', 405);
    }
    if (write && sub === 'svc/ocr' && !(canStock(u) || ['admin', 'manager', 'tech'].includes(u.role))) return bad('无权限', 403);
    let r; try { r = await fetch('http://127.0.0.1:8791/' + sub + url.search, { method: M, body: write ? await req.arrayBuffer() : undefined }); } catch (e) { return bad('本机服务没有启动（重新打开「AI生产系统」桌面图标即可）', 503); }
    return new Response(r.body, { status: r.status, headers: { 'content-type': r.headers.get('content-type') || 'application/json', 'cache-control': 'no-store' } });
  }
  if (p.startsWith('/api/equip')) return equipApi(req, env, u, url, p, M);
  if (p.startsWith('/api/ov/')) {                 // 人工模型导入替换：存在本机 CAD 服务里(~/AI生产系统/overrides)
    const sub = p.slice(5); const write = M !== 'GET';
    if (write && !(['admin', 'manager', 'tech'].includes(u.role))) return bad('只有技术员/管理员能替换模型', 403);
    const qs = new URLSearchParams(url.search); if (write) qs.set('by', u.name || u.username || '');
    let r; try { r = await fetch('http://127.0.0.1:8791/' + sub + '?' + qs, { method: M, body: write ? await req.arrayBuffer() : undefined }); } catch (e) { return bad('CAD 服务没有启动（重新打开「AI生产系统」桌面图标即可）', 503); }
    if (!r.ok) return bad(await r.text(), r.status);
    return new Response(r.body, { headers: { 'content-type': r.headers.get('content-type') || 'application/octet-stream', 'cache-control': 'no-store' } });
  }
  if (p === '/api/cad' && M === 'GET') {          // 真实 CAD 实体导出(STEP/IGES)：转给本机 CAD 导出服务 127.0.0.1:8791
    let r; try { r = await fetch('http://127.0.0.1:8791/cad' + url.search); } catch (e) { return bad('CAD 导出服务没有启动（重新打开「AI生产系统」桌面图标即可）', 503); }
    if (!r.ok) return bad(await r.text(), r.status);
    return new Response(r.body, { headers: { 'content-type': r.headers.get('content-type') || 'application/octet-stream', 'content-disposition': `attachment; filename*=UTF-8''${encodeURIComponent(url.searchParams.get('name') || 'model')}` } });
  }
  if (p === '/api/requisition' && M === 'GET') { if (!canSee(u)) return bad('无权限', 403); return requisition(env, url); }

  // ---- 技术/管理 ----
  if (p === '/api/import' && M === 'POST') { if (!canTech(u)) return bad('无权限', 403); return importBom(env, u, await req.json()); }
  if (p === '/api/jobs/upload' && M === 'POST') { if (!canTech(u)) return bad('无权限', 403); return jobUpload(req, env, u, url); }
  if (p === '/api/jobs/feedback' && M === 'POST') { if (!canTech(u)) return bad('无权限', 403); return jobFeedback(req, env, u); }
  if (p === '/api/jobs' && M === 'GET') { if (!canTech(u) && !['boss', 'manager'].includes(u.role)) return bad('无权限', 403); return jobsList(env, url); }
  if ((m = p.match(/^\/api\/jobs\/(\d+)$/)) && M === 'GET') { if (!canTech(u) && !['boss', 'manager'].includes(u.role)) return bad('无权限', 403); return J({ job: await env.DB.prepare('SELECT * FROM jobs WHERE id=?').bind(+m[1]).first() }); }
  if ((m = p.match(/^\/api\/jobs\/(\d+)\/resolve$/)) && M === 'POST') { if (!isAdmin(u)) return bad('无权限', 403); return jobResolve(req, env, u, +m[1]); }

  if (!isMgr(u)) return bad('无权限', 403);
  if (p === '/api/users' && M === 'GET') return J({ users: (await env.DB.prepare('SELECT id,username,name,role,trades,active,must_change,last_login,perms,dept,title,phone,emp_no,member_tools FROM users ORDER BY id').all()).results.map((x) => ({ ...x, trades: parse(x.trades, []), perms: permsOf(x), custom_perms: Array.isArray(parse(x.perms, null)) })) });
  if (p === '/api/users' && M === 'POST') return userCreate(req, env, u);
  if (p === '/api/users/batch' && M === 'POST') return usersBatch(req, env, u);
  if ((m = p.match(/^\/api\/users\/(\d+)$/)) && M === 'PATCH') return userPatch(req, env, u, +m[1]);
  if (p === '/api/trades' && M === 'POST') return tradeUpsert(req, env, u);
  if (p === '/api/projects' && M === 'POST') return projectUpsert(req, env, u);
  if (!isAdmin(u)) return bad('无权限', 403);                       // 以下只有管理员（系统维护）
  if (p === '/api/settings' && M === 'GET') return J({ settings: Object.fromEntries((await env.DB.prepare('SELECT k,v FROM settings WHERE k<>?').bind('local_code').all()).results.map((r) => [r.k, r.v])) });
  if (p === '/api/settings' && M === 'POST') { const b = await req.json(); if (Object.hasOwn(b, 'local_code')) return bad('启动器专用', 403); for (const [k, v] of Object.entries(b)) await env.DB.prepare('INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v').bind(k, String(v)).run(); await audit(env, u, 'settings', b); return J({ ok: true }); }
  if (p === '/api/projects' && M === 'POST') return projectUpsert(req, env, u);
  if (p === '/api/nodes' && M === 'GET') return J({ nodes: (await env.DB.prepare('SELECT id,name,last_seen,info,created,revoked FROM nodes ORDER BY id').all()).results.map((n) => ({ ...n, info: parse(n.info, {}), online: !n.revoked && now() - n.last_seen < 90 })) });
  if (p === '/api/nodes/code' && M === 'POST') {
    const code = ('MZ-' + genPw() + '-' + genPw()).toUpperCase().slice(0, 21);
    await env.DB.prepare('INSERT INTO node_codes(code_h,expires,note) VALUES(?,?,?)').bind(await sha256hex(code), now() + 86400, 'by ' + u.username).run();
    await audit(env, u, 'node_code', ''); return J({ code, valid_hours: 24 });
  }
  if ((m = p.match(/^\/api\/nodes\/(\d+)\/revoke$/)) && M === 'POST') { await env.DB.prepare('UPDATE nodes SET revoked=1 WHERE id=?').bind(+m[1]).run(); await audit(env, u, 'node_revoke', m[1]); return J({ ok: true }); }
  if (p === '/api/playbooks' && M === 'GET') return J({ playbooks: (await env.DB.prepare('SELECT name,text,updated,by FROM playbooks ORDER BY name').all()).results });
  if (p === '/api/playbooks' && M === 'POST') { const b = await req.json(); if (!b.name || typeof b.text !== 'string') return bad('缺 name/text'); await env.DB.prepare('INSERT INTO playbooks(name,text,updated,by) VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET text=excluded.text, updated=excluded.updated, by=excluded.by').bind(b.name, b.text, now(), u.username).run(); return J({ ok: true }); }
  if (p === '/api/audit' && M === 'GET') return J({ audit: (await env.DB.prepare('SELECT a.*, u.name uname FROM audit a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 200').all()).results });
  return bad('没有这个接口：' + p, 404);
}

// ---------- 登录 ----------
async function login(req, env) {
  const b = await req.json().catch(() => ({}));
  const un = String(b.username || '').trim().toLowerCase();
  if (!un || !b.password) return bad('请输入账号和密码');
  const fails = await env.DB.prepare('SELECT COUNT(*) c FROM login_fail WHERE username=? AND ts>?').bind(un, now() - 600).first();
  if (fails.c >= 8) return bad('密码错误次数太多，请 10 分钟后再试', 429);
  const u = await env.DB.prepare('SELECT * FROM users WHERE lower(username)=? AND active=1').bind(un).first();
  if (!u || !(await checkPw(String(b.password), u.pw))) { await env.DB.prepare('INSERT INTO login_fail(username,ts) VALUES(?,?)').bind(un, now()).run(); return bad('账号或密码不对', 401); }
  const days = u.role === 'screen' || b.token ? SESSION_DAYS.screen : SESSION_DAYS.default;
  const tok = await newSession(env, u, req, days);
  await env.DB.prepare('UPDATE users SET last_login=? WHERE id=?').bind(now(), u.id).run();
  await env.DB.prepare('DELETE FROM sessions WHERE expires<?').bind(now()).run();
  return J({ user: pubUser(u), token: b.token ? tok : undefined }, 200, { 'set-cookie': `sid=${tok}; Path=/; Max-Age=${days * 86400}; HttpOnly;${new URL(req.url).protocol === 'https:' ? ' Secure;' : ''} SameSite=Lax` });
}

async function localLogin(req, env, url) {
  const value = await setting(env, 'local_code', '');
  const [h, exp, nodeId, uid, proof] = value.split('|');
  const code = url.searchParams.get('c') || '';
  if (!proof || proof !== env.LOCAL_LAUNCHER_HASH || uid !== String(env.LOCAL_ADMIN_ID) ||
      !code || !(+exp > now()) || (await sha256hex(code)) !== h)
    return bad('登录码无效或已过期，请重新双击启动图标', 401);
  const used = await env.DB.prepare('DELETE FROM settings WHERE k=? AND v=?').bind('local_code', value).run();
  if (used.meta?.changes !== 1) return bad('登录码已使用', 401);
  const u = await env.DB.prepare('SELECT * FROM users WHERE id=? AND role=? AND active=1 AND EXISTS (SELECT 1 FROM nodes WHERE id=? AND revoked=0)').bind(+uid, 'admin', +nodeId).first();
  if (!u) return bad('本机登录未获授权', 403);
  const tok = await newSession(env, u, req, SESSION_DAYS.default); await audit(env, u, 'local_login', '本机启动脚本');
  return new Response(null, { status: 302, headers: { location: '/', 'cache-control': 'no-store', 'referrer-policy': 'no-referrer', 'set-cookie': `sid=${tok}; Path=/; Max-Age=${SESSION_DAYS.default * 86400}; HttpOnly; SameSite=Lax` } });
}

// ---------- 用户/工种/项目 管理 ----------
const ROLES = ['admin', 'manager', 'boss', 'tech', 'buyer', 'store', 'qc', 'worker', 'screen'];
async function userCreate(req, env, a) {
  const b = await req.json();
  const un = String(b.username || '').trim().toLowerCase();
  if (!/^[a-z0-9_.-]{2,24}$/.test(un)) return bad('账号用 2~24 位英文/数字/_ . -（如 zhang3、gh001）');
  if (!b.name) return bad('请填姓名');
  if (!ROLES.includes(b.role)) return bad('角色不对');
  if (!isAdmin(a) && ['admin', 'manager'].includes(b.role)) return bad('厂长不能建管理员/厂长账号');
  const pw = b.password || genPw();
  try {
    await env.DB.prepare('INSERT INTO users(username,name,role,trades,pw,must_change,created) VALUES(?,?,?,?,?,?,?)').bind(un, b.name, b.role, JSON.stringify(b.trades || []), await hashPw(pw), b.password ? 0 : 1, now()).run();
  } catch (e) { return bad('这个账号已存在'); }
  await audit(env, a, 'user_create', { un, role: b.role, trades: b.trades });
  return J({ ok: true, username: un, password: pw });
}
async function userPatch(req, env, a, id) {
  const b = await req.json(); const sets = [], vals = []; let newpw;
  if (!isAdmin(a)) { const t = await env.DB.prepare('SELECT role FROM users WHERE id=?').bind(id).first(); if (!t || ['admin', 'manager'].includes(t.role) || ['admin', 'manager'].includes(b.role)) return bad('厂长只能管理工人、技术、老板、大屏账号', 403); }
  if ((b.role !== undefined && b.role !== 'admin') || b.active === false) {   // 不允许把最后一个管理员降级/停用（本机免登录要靠它）
    const t = await env.DB.prepare('SELECT role FROM users WHERE id=?').bind(id).first();
    const n = await env.DB.prepare("SELECT COUNT(*) c FROM users WHERE role='admin' AND active=1").first();
    if (t && t.role === 'admin' && n.c <= 1) return bad('这是唯一的管理员账号，不能降级或停用（先另建一个管理员）', 400);
  }
  if (b.name !== undefined) { sets.push('name=?'); vals.push(b.name); }
  if (b.role !== undefined) { if (!ROLES.includes(b.role)) return bad('角色不对'); sets.push('role=?'); vals.push(b.role); }
  if (b.trades !== undefined) { sets.push('trades=?'); vals.push(JSON.stringify(b.trades)); }
  if (b.active !== undefined) { sets.push('active=?'); vals.push(b.active ? 1 : 0); }
  if (b.member_tools !== undefined) {
    if (!isAdmin(a)) return bad('仅管理员可开通或关闭会员功能', 403);
    if (typeof b.member_tools !== 'boolean') return bad('会员开关无效', 400);
    sets.push('member_tools=?'); vals.push(b.member_tools ? 1 : 0);
  }
  if (b.perms !== undefined) { sets.push('perms=?'); vals.push(Array.isArray(b.perms) ? JSON.stringify(b.perms.filter((x) => PERMS.includes(x) && (isAdmin(a) || !['settings', 'users'].includes(x)))) : null); }
  for (const k of ['dept', 'title', 'phone', 'emp_no']) if (b[k] !== undefined) { sets.push(k + '=?'); vals.push(String(b[k]).slice(0, 30)); }
  if (b.reset_password) { newpw = genPw(); sets.push('pw=?', 'must_change=1'); vals.push(await hashPw(newpw)); }
  if (!sets.length) return bad('没有要改的');
  await env.DB.prepare(`UPDATE users SET ${sets.join(',')} WHERE id=?`).bind(...vals, id).run();
  if (b.active === false || b.reset_password) await env.DB.prepare('DELETE FROM sessions WHERE user_id=?').bind(id).run();
  await audit(env, a, 'user_patch', { id, ...b, reset_password: !!b.reset_password });
  return J({ ok: true, password: newpw });
}
async function usersBatch(req, env, a) {         // 花名册（拍照/Excel 识别后）一次建一批账号，自动按岗位配权限
  const b = await req.json(); const out = [];
  for (const r of (b.rows || []).slice(0, 500)) {
    let un = String(r.username || '').trim().toLowerCase().replace(/[^a-z0-9_.-]/g, '');
    if (!/^[a-z0-9_.-]{2,24}$/.test(un) || !r.name) { out.push({ name: r.name, error: '账号或姓名不对' }); continue; }
    const role = ROLES.includes(r.role) ? r.role : 'worker';
    if (!isAdmin(a) && ['admin', 'manager'].includes(role)) { out.push({ name: r.name, error: '厂长不能建管理员/厂长账号' }); continue; }
    const pw = genPw(); const perms = Array.isArray(r.perms) ? JSON.stringify(r.perms.filter((x) => PERMS.includes(x))) : null;
    try {
      await env.DB.prepare('INSERT INTO users(username,name,role,trades,pw,must_change,created,perms,dept,title,phone,emp_no) VALUES(?,?,?,?,?,1,?,?,?,?,?,?)')
        .bind(un, String(r.name).slice(0, 20), role, JSON.stringify(r.trades || []), await hashPw(pw), now(), perms, r.dept || '', r.title || '', r.phone || '', r.emp_no || '').run();
      out.push({ name: r.name, username: un, password: pw, role });
    } catch (e) { out.push({ name: r.name, username: un, error: '账号已存在' }); }
  }
  await audit(env, a, 'users_batch', { n: out.filter((x) => x.password).length });
  return J({ ok: true, rows: out });
}
// ---------- AG agent 服务转发（本机 127.0.0.1:8792）：先按权限点把关 ----------
function agPerm(sub, M) {
  if (M === 'GET') {
    if (/^(config|usage|kb\/docs|kb\/doc|kb\/learn)$/.test(sub)) return 'settings';
    if (sub === 'file') return 'quote';
    return 'view_bom';
  }
  if (sub === 'chat') return 'ai_chat';
  if (/^(providers|role_override|parallel|budget|backup|prices)/.test(sub)) return 'settings';
  if (/^(quote|qupload)/.test(sub)) return 'quote';
  if (sub === 'projects/sets') return 'import_project';
  if (sub === 'projects/delete') return 'delete_project';
  if (/^(fixes|lib)/.test(sub)) return 'edit_model';
  if (/^people/.test(sub)) return 'users';
  return 'ai_run';
}
async function agProxy(req, env, u, url, p, M) {
  const sub = p.slice(8); const need = agPerm(sub, M);
  if (!can(u, need)) return bad('你没有这个权限（' + need + '），找管理员在「设置 → 人员与权限」里开', 403);
  const who = encodeURIComponent(JSON.stringify({ id: u.id, username: u.username, name: u.name, role: u.role }));
  let r; try { r = await fetch('http://127.0.0.1:8792/' + sub + url.search, { method: M, headers: { 'x-ag-user': who, 'content-type': req.headers.get('content-type') || 'application/octet-stream' }, body: M === 'GET' ? undefined : await req.arrayBuffer() }); }
  catch (e) { return bad('AG 智能服务没有启动（重新打开桌面图标即可）', 503); }
  if (['projects/delete', 'fixes', 'fixes/del', 'people/xlsx', 'people/image'].includes(sub) && M === 'POST') await audit(env, u, 'ag_' + sub.replace('/', '_'), { q: url.search });
  return new Response(r.body, { status: r.status, headers: { 'content-type': r.headers.get('content-type') || 'application/json', 'content-disposition': r.headers.get('content-disposition') || '', 'cache-control': 'no-store' } });
}
async function tradeUpsert(req, env, a) {
  const b = await req.json();
  if (!/^[A-Z0-9_]{2,12}$/.test(b.code || '')) return bad('工种代码用 2~12 位大写英文');
  await env.DB.prepare(`INSERT INTO trades(code,name,seq,price,price_type,is_laser,outsourced,active) VALUES(?,?,?,?,?,?,?,?)
    ON CONFLICT(code) DO UPDATE SET name=excluded.name, seq=excluded.seq, price=excluded.price, price_type=excluded.price_type, is_laser=excluded.is_laser, outsourced=excluded.outsourced, active=excluded.active`)
    .bind(b.code, b.name || b.code, b.seq ?? 50, +b.price || 0, b.price_type === 'kg' ? 'kg' : 'piece', b.is_laser ? 1 : 0, b.outsourced ? 1 : 0, b.active === false ? 0 : 1).run();
  await audit(env, a, 'trade_upsert', b); return J({ ok: true });
}
async function projectUpsert(req, env, a) {
  const b = await req.json(); if (!b.code || !b.name) return bad('缺 code/name');
  await env.DB.prepare(`INSERT INTO projects(code,name,customer,due,status,created) VALUES(?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name, customer=excluded.customer, due=excluded.due, status=excluded.status`).bind(b.code, b.name, b.customer || null, b.due || null, b.status || 'active', now()).run();
  await audit(env, a, 'project_upsert', b); return J({ ok: true });
}
async function projectsList(env) {
  const r = await env.DB.prepare(`SELECT p.*, (SELECT COUNT(*) FROM assemblies a WHERE a.project_id=p.id) n_asm, (SELECT COUNT(*) FROM parts x WHERE x.project_id=p.id) n_parts FROM projects p ORDER BY p.id DESC`).all();
  const asm = await env.DB.prepare('SELECT id,project_id,code,name,sets,model_type,model_ref,model_ver FROM assemblies ORDER BY id').all();
  return J({ projects: r.results.map((p) => ({ ...p, assemblies: asm.results.filter((a) => a.project_id === p.id) })) });
}

// ---------- BOM 导入（技术员/后端 agent 共用）----------
async function importBom(env, who, b, validateOnly=false) {
  if (!b.project || !b.project.code || !Array.isArray(b.parts)) return bad('格式不对：需要 project.code 和 parts[]');
  const trades = new Set((await env.DB.prepare('SELECT code FROM trades').all()).results.map((t) => t.code));
  for (const pt of b.parts) {
    for (const k of Object.keys(pt)) if (k !== 'route' && pt[k] !== null && typeof pt[k] === 'object') pt[k] = JSON.stringify(pt[k]);
    if (!pt.part_no || !pt.name) return bad('零件缺 part_no 或 name：' + JSON.stringify(pt).slice(0, 80));
    for (const t of pt.route || []) if (!trades.has(t)) return bad(`零件 ${pt.part_no} 的工序 ${t} 不在工种表里`);
  }
  if (validateOnly) return null;
  const P = b.project;
  await env.DB.prepare(`INSERT INTO projects(code,name,customer,due,created) VALUES(?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=CASE WHEN excluded.name=excluded.code THEN projects.name ELSE excluded.name END, customer=COALESCE(excluded.customer,customer), due=COALESCE(excluded.due,due)`).bind(P.code, P.name || P.code, P.customer || null, P.due || null, now()).run();
  const pid = (await env.DB.prepare('SELECT id FROM projects WHERE code=?').bind(P.code).first()).id;
  let aid = null; const sets = Math.max(1, +b.sets || 1);
  if (b.assembly) {
    const A = b.assembly;
    await env.DB.prepare(`INSERT INTO assemblies(project_id,code,name,sets,model_type,model_ref,note) VALUES(?,?,?,?,?,?,?) ON CONFLICT(project_id,code) DO UPDATE SET name=excluded.name, sets=excluded.sets, model_type=COALESCE(excluded.model_type,model_type), model_ref=COALESCE(excluded.model_ref,model_ref), note=COALESCE(excluded.note,note)`).bind(pid, A.code, A.name || A.code, sets, A.model_type || null, A.model_ref || null, A.note || null).run();
    aid = (await env.DB.prepare('SELECT id FROM assemblies WHERE project_id=? AND code=?').bind(pid, A.code).first()).id;
  }
  let added = 0, updated = 0;
  for (const pt of b.parts) {
    const amount = (+pt.qty || 1) * (pt.qty_is_total ? 1 : sets);
    // 按重量计的外购物料保留 BOM 小数。按件加工的数量仍按原规则计算。
    const qty = pt.kind === 'purchased' && String(pt.uom).toUpperCase() === 'KG' && amount > 0
      ? Number(amount.toFixed(9)) : Math.max(1, Math.round(amount));
    const route = pt.route || [];
    const ex = await env.DB.prepare('SELECT id FROM parts WHERE part_no=?').bind(pt.part_no).first();
    if (ex) {
      await env.DB.prepare(`UPDATE parts SET project_id=?, assembly_id=COALESCE(?,assembly_id), drawing_no=?, name=?, spec=?, material=?, thickness=?, qty=?, unit_weight=?, category=?, route=?, model_ref=?, note=?, kind=?, dim_l=COALESCE(?,dim_l), dim_w=COALESCE(?,dim_w), dim_h=COALESCE(?,dim_h), blank_l=COALESCE(?,blank_l), blank_w=COALESCE(?,blank_w), parent_no=COALESCE(?,parent_no) WHERE id=?`)
        .bind(pid, aid, pt.drawing_no || null, pt.name, pt.spec || null, pt.material || null, pt.thickness ?? null, qty, pt.unit_weight ?? null, pt.category || null, JSON.stringify(route), pt.model_ref || null, pt.note || null, pt.kind || null, pt.dim_l ?? null, pt.dim_w ?? null, pt.dim_h ?? null, pt.blank_l ?? null, pt.blank_w ?? null, pt.parent_no ?? null, ex.id).run(); updated++;
    } else {
      await env.DB.prepare(`INSERT INTO parts(project_id,assembly_id,part_no,drawing_no,name,spec,material,thickness,qty,unit_weight,category,route,model_ref,note,created,kind,dim_l,dim_w,dim_h,blank_l,blank_w,parent_no) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`)
        .bind(pid, aid, pt.part_no, pt.drawing_no || null, pt.name, pt.spec || null, pt.material || null, pt.thickness ?? null, qty, pt.unit_weight ?? null, pt.category || null, JSON.stringify(route), pt.model_ref || null, pt.note || null, now(), pt.kind || null, pt.dim_l ?? null, pt.dim_w ?? null, pt.dim_h ?? null, pt.blank_l ?? null, pt.blank_w ?? null, pt.parent_no ?? null).run(); added++;
    }
    const partId = (await env.DB.prepare('SELECT id FROM parts WHERE part_no=?').bind(pt.part_no).first()).id;
    const st = [];
    route.forEach((t, i) => st.push(env.DB.prepare(`INSERT INTO tasks(part_id,trade,seq,qty_required) VALUES(?,?,?,?) ON CONFLICT(part_id,trade) DO UPDATE SET seq=excluded.seq, qty_required=excluded.qty_required`).bind(partId, t, i, qty)));
    st.push(env.DB.prepare(`DELETE FROM tasks WHERE part_id=? AND qty_done=0 AND trade NOT IN (${route.map(() => '?').join(',') || "''"})`).bind(partId, ...route));
    await env.DB.batch(st);
  }
  let pruned = 0;
  if (b.prune && aid) {
    const keep = new Set(b.parts.map((x) => x.part_no));
    const stale = (await env.DB.prepare(`SELECT p.id, p.part_no FROM parts p WHERE p.assembly_id=? AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.part_id=p.id AND t.qty_done>0)`).bind(aid).all()).results.filter((x) => !keep.has(x.part_no));
    for (const s of stale) await env.DB.batch([env.DB.prepare('DELETE FROM tasks WHERE part_id=?').bind(s.id), env.DB.prepare('DELETE FROM parts WHERE id=?').bind(s.id)]);
    pruned = stale.length;
    const left = await env.DB.prepare('SELECT COUNT(*) c FROM parts WHERE assembly_id=?').bind(aid).first();
    if (!left.c) await env.DB.prepare('DELETE FROM assemblies WHERE id=?').bind(aid).run();
  }
  await audit(env, who && who.id ? who : null, 'import', { project: P.code, assembly: b.assembly && b.assembly.code, added, updated, pruned });
  return J({ ok: true, project_id: pid, assembly_id: aid, added, updated, pruned });
}

// ---------- 清单（按工种）----------
async function tradeList(env, u, url) {
  const trade = url.searchParams.get('trade'); if (!trade) return bad('缺 trade');
  if (u.role === 'worker' && !parse(u.trades, []).includes(trade)) return bad('你没有这个工种的权限', 403);
  const proj = url.searchParams.get('project'); const show = url.searchParams.get('show') || 'open'; const q = (url.searchParams.get('q') || '').trim();
  let sql = `SELECT t.id task_id, t.trade, t.seq, t.qty_required, t.qty_done, t.price, p.id part_id, p.part_no, p.drawing_no, p.name, p.spec, p.material, p.unit_weight, p.note, p.model_ref, p.assembly_id,
      p.drawing_key, p.dxf_key, pr.id project_id, pr.code project_code, pr.name project_name, pr.due, a.name asm_name, a.model_type,
      (SELECT t2.qty_done FROM tasks t2 WHERE t2.part_id=t.part_id AND t2.seq=(SELECT MAX(t3.seq) FROM tasks t3 WHERE t3.part_id=t.part_id AND t3.seq<t.seq)) prev_done,
      (SELECT t2.trade FROM tasks t2 WHERE t2.part_id=t.part_id AND t2.seq=(SELECT MAX(t3.seq) FROM tasks t3 WHERE t3.part_id=t.part_id AND t3.seq<t.seq)) prev_trade
    FROM tasks t JOIN parts p ON p.id=t.part_id JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id
    WHERE t.trade=? AND pr.status='active'`;
  const vals = [trade];
  if (proj) { sql += ' AND pr.code=?'; vals.push(proj); }
  if (show === 'open') sql += ' AND t.qty_done<t.qty_required';
  if (q) { sql += ' AND (p.part_no LIKE ? OR p.drawing_no LIKE ? OR p.name LIKE ?)'; vals.push(`%${q}%`, `%${q}%`, `%${q}%`); }
  sql += ' ORDER BY COALESCE(pr.due,"9999"), pr.id, p.assembly_id, p.drawing_no, p.id LIMIT 500';
  const rows = (await env.DB.prepare(sql).bind(...vals).all()).results;
  const tr = await env.DB.prepare('SELECT * FROM trades WHERE code=?').bind(trade).first();
  const strict = (await setting(env, 'strict_order', '0')) === '1';
  return J({ trade: tr, strict, items: rows.map((r) => ({ ...r, remaining: r.qty_required - r.qty_done, ready: r.prev_trade ? Math.max(0, r.prev_done - r.qty_done) : r.qty_required - r.qty_done })) });
}
async function partDetail(env, id) {
  const p = await env.DB.prepare('SELECT p.*, pr.code project_code, pr.name project_name, a.name asm_name FROM parts p JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id WHERE p.id=?').bind(id).first();
  if (!p) return bad('没有这个零件', 404);
  const tasks = (await env.DB.prepare('SELECT t.*, tr.name trade_name FROM tasks t JOIN trades tr ON tr.code=t.trade WHERE t.part_id=? ORDER BY t.seq').bind(id).all()).results;
  const logs = (await env.DB.prepare('SELECT l.id,l.ts,l.delta,l.kind,l.undone,l.note,u.name uname,t.trade FROM logs l JOIN tasks t ON t.id=l.task_id JOIN users u ON u.id=l.user_id WHERE t.part_id=? ORDER BY l.id DESC LIMIT 50').bind(id).all()).results;
  return J({ part: { ...p, route: parse(p.route, []) }, tasks, logs });
}

// ---------- 图纸：每张图纸一页（这张图的三维模型 + 这张图自己的小清单） ----------
async function asmParts(env, aid) {
  const rows = (await env.DB.prepare(`SELECT p.id,p.part_no,p.drawing_no,p.name,p.spec,p.material,p.thickness,p.qty,p.unit_weight,p.kind,p.model_ref,p.note,p.dim_l,p.dim_w,p.dim_h,p.blank_l,p.blank_w,p.parent_no,p.drawing_key,p.dxf_key,
    t.trade,t.qty_required,t.qty_done,tr.name trade_name FROM parts p LEFT JOIN tasks t ON t.part_id=p.id LEFT JOIN trades tr ON tr.code=t.trade WHERE p.assembly_id=? ORDER BY p.id, t.seq`).bind(aid).all()).results;
  const m = new Map();
  for (const r of rows) {
    let x = m.get(r.id);
    if (!x) { x = { id: r.id, part_no: r.part_no, drawing_no: r.drawing_no, name: r.name, spec: r.spec, material: r.material, thickness: r.thickness, qty: r.qty, unit_weight: r.unit_weight, kind: r.kind, model_ref: r.model_ref, note: r.note, dim_l: r.dim_l, dim_w: r.dim_w, dim_h: r.dim_h, blank_l: r.blank_l, blank_w: r.blank_w, parent_no: r.parent_no, drawing_key: r.drawing_key, dxf_key: r.dxf_key, trades: [] }; m.set(r.id, x); }
    if (r.trade) x.trades.push({ trade: r.trade, name: r.trade_name, req: r.qty_required, done: r.qty_done });
  }
  return [...m.values()];
}
const fracOf = (x) => (x.trades.length ? x.trades.reduce((s, t) => s + (t.req ? t.done / t.req : 1), 0) / x.trades.length : 0);
async function drawingList(env, url) {
  const pcode = url.searchParams.get('project');
  const asms = (await env.DB.prepare('SELECT a.id,a.code,a.name,a.model_type,a.model_ref,a.drawing_key FROM assemblies a JOIN projects pr ON pr.id=a.project_id WHERE pr.code=? ORDER BY a.id').bind(pcode).all()).results;
  const out = [];
  for (const a of asms) {
    const ps = await asmParts(env, a.id); let ids = null;
    if (a.model_type === 'spec' && a.model_ref) { const o = await env.FILES.get(a.model_ref); const sp = o && parse(await o.text(), null); ids = new Set(((sp && sp.objects) || []).map((x) => x.id)); }
    const has = (x) => a.model_type === 'js' || !!(ids && String(x.model_ref || '').split(',').some((r) => ids.has(r.trim())));
    const made = ps.filter((x) => x.kind === 'part' || x.kind === 'assembly');
    out.push({ id: a.id, code: a.code, name: a.name, has_model: !!a.model_type, drawing_key: a.drawing_key, n_std: ps.length - made.length,
      items: made.map((x) => ({ id: x.id, drawing_no: x.drawing_no, name: x.name, kind: x.kind, qty: x.qty, parent_no: x.parent_no, own: !!(x.drawing_key && (x.drawing_key.indexOf(x.part_no) >= 0 || (x.drawing_no && x.drawing_key.endsWith('/' + x.drawing_no + '.pdf')))), has_model: has(x), has_dim: !!x.dim_l, frac: fracOf(x), trades: x.trades })) });
  }
  return J({ assemblies: out });
}
async function drawingView(env, url) {
  const pid = +url.searchParams.get('part') || 0; let aid = +url.searchParams.get('asm') || 0, head = null;
  if (pid) { head = await env.DB.prepare('SELECT id,assembly_id,drawing_no FROM parts WHERE id=?').bind(pid).first(); if (!head) return bad('没有这张图', 404); aid = head.assembly_id; }
  const asm = await env.DB.prepare('SELECT a.id,a.code,a.name,a.model_type,a.sets,a.drawing_key,pr.code project_code,pr.name project_name FROM assemblies a JOIN projects pr ON pr.id=a.project_id WHERE a.id=?').bind(aid).first();
  if (!asm) return bad('没有这个总成', 404);
  const ps = await asmParts(env, aid); const kids = new Map();
  for (const x of ps) { const k = x.parent_no || asm.code; (kids.get(k) || kids.set(k, []).get(k)).push(x); }
  const me = pid ? ps.find((x) => x.id === pid) : null; const rootNo = me ? me.drawing_no : asm.code;
  const sub = []; const seen = new Set(); const walk = (no, d) => { for (const x of kids.get(no) || []) { if (seen.has(x.id)) continue; seen.add(x.id); sub.push(x); if (x.drawing_no && x.drawing_no !== no && d < 6) walk(x.drawing_no, d + 1); } };
  if (!me || me.kind === 'assembly' || (kids.get(rootNo) || []).some((x) => x.id !== pid)) walk(rootNo, 0);
  const direct = (kids.get(rootNo) || []).filter((x) => x.id !== pid);
  const rows = (direct.length ? direct : me ? [me] : []).map((x) => ({ ...x, frac: fracOf(x), n_kids: (kids.get(x.drawing_no) || []).filter((k) => k.id !== x.id).length }));
  const refs = [...new Set([...(me ? [me] : []), ...sub].flatMap((x) => String(x.model_ref || '').split(',').map((r) => r.trim()).filter(Boolean)))];
  const crumbs = []; let cur = me; for (let i = 0; cur && i < 6; i++) { const par = ps.find((x) => x.drawing_no === cur.parent_no && x.id !== cur.id); if (!par) break; crumbs.unshift({ id: par.id, drawing_no: par.drawing_no, name: par.name }); cur = par; }
  let card = null; if (!me) { const o = await env.FILES.get(`card/${asm.project_code}/${asm.code}.md`); card = o ? await o.text() : null; }
  return J({ assembly: asm, head: me, rows, refs, crumbs, card });
}

// ---------- 零件图：某个零件的展开轮廓 / 模型形状 + 清单信息，前端画成带图框、尺寸、技术要求的生产图 ----------
async function partDrawing(env, id) {
  const p = await env.DB.prepare('SELECT p.*, pr.code project_code, pr.name project_name, a.name asm_name, a.code asm_code, a.model_type, a.model_ref asm_model FROM parts p JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id WHERE p.id=?').bind(id).first();
  if (!p) return bad('没有这个零件', 404);
  let objects = [], flat = null;
  if (p.model_type === 'spec' && p.asm_model) {
    const o = await env.FILES.get(p.asm_model); const sp = o && parse(await o.text(), null);
    if (sp) { const ids = String(p.model_ref || '').split(',').map((x) => x.trim()); objects = (sp.objects || []).filter((x) => ids.includes(x.id)); flat = (sp.flats || {})[p.part_no] || null; }
  }
  const tasks = (await env.DB.prepare('SELECT t.trade, t.qty_required req, t.qty_done done, tr.name FROM tasks t JOIN trades tr ON tr.code=t.trade WHERE t.part_id=? ORDER BY t.seq').bind(id).all()).results;
  return J({ part: { ...p, route: parse(p.route, []) }, objects, flat, tasks });
}

// ---------- 勾选完成 / 撤销 ----------
async function taskDone(req, env, u, tid) {
  const b = await req.json().catch(() => ({}));
  const qty = Math.round(+b.qty);
  if (!(qty >= 1)) return bad('数量要 ≥ 1');
  if (b.op_id) { const dup = await env.DB.prepare('SELECT id FROM logs WHERE op_id=?').bind(String(b.op_id)).first(); if (dup) return J({ ok: true, dup: true, log_id: dup.id }); }
  const t = await env.DB.prepare('SELECT t.*, p.unit_weight, p.name FROM tasks t JOIN parts p ON p.id=t.part_id WHERE t.id=?').bind(tid).first();
  if (!t) return bad('没有这条任务', 404);
  const allowed = isMgr(u) || (u.role === 'worker' && parse(u.trades, []).includes(t.trade));
  if (!allowed) return bad('你没有「' + t.trade + '」工种的勾选权限', 403);
  if (t.qty_done + qty > t.qty_required) return bad(`超出需要数量（需要 ${t.qty_required}，已完成 ${t.qty_done}）`);
  if ((await setting(env, 'strict_order', '0')) === '1') {
    const prev = await env.DB.prepare('SELECT qty_done FROM tasks WHERE part_id=? AND seq<? ORDER BY seq DESC LIMIT 1').bind(t.part_id, t.seq).first();
    if (prev && t.qty_done + qty > prev.qty_done) return bad(`上一道工序只完成了 ${prev.qty_done} 件，这里最多登记到 ${prev.qty_done} 件`);
  }
  const tr = await env.DB.prepare('SELECT price,price_type FROM trades WHERE code=?').bind(t.trade).first();
  const price = t.price ?? tr.price;
  const r = await env.DB.batch([
    env.DB.prepare('UPDATE tasks SET qty_done=qty_done+? WHERE id=? AND qty_done+?<=qty_required').bind(qty, tid, qty),
    env.DB.prepare(`INSERT INTO logs(task_id,user_id,delta,ts,kind,note,price,price_type,unit_weight,op_id) SELECT ?,?,?,?,'done',?,?,?,?,? WHERE changes()=1`).bind(tid, u.id, qty, now(), b.note || null, price, tr.price_type, t.unit_weight, b.op_id ? String(b.op_id) : null),
  ]);
  if (!r[0].meta.changes) return bad('刚刚有人登记了，数量不够了，请刷新');
  return J({ ok: true, log_id: r[1].meta.last_row_id, qty_done: t.qty_done + qty });
}
async function logUndo(env, u, id) {
  const l = await env.DB.prepare('SELECT l.*, t.trade FROM logs l JOIN tasks t ON t.id=l.task_id WHERE l.id=?').bind(id).first();
  if (!l || l.kind !== 'done') return bad('没有这条记录', 404);
  if (l.undone) return bad('这条已经撤销过了');
  const hrs = +(await setting(env, 'undo_hours', '48'));
  const mine = l.user_id === u.id && now() - l.ts <= hrs * 3600;
  if (!(isMgr(u) || mine)) return bad(`只能撤销自己 ${hrs} 小时内登记的；其他请找管理员`, 403);
  const r = await env.DB.batch([
    env.DB.prepare("UPDATE logs SET undone=1 WHERE id=? AND undone=0 AND kind='done'").bind(id),
    env.DB.prepare('UPDATE tasks SET qty_done=qty_done-? WHERE id=? AND qty_done>=? AND changes()=1').bind(l.delta, l.task_id, l.delta),
    env.DB.prepare("INSERT INTO logs(task_id,user_id,delta,ts,kind,ref_id,note) SELECT ?,?,?,?,'undo',?,? WHERE changes()=1").bind(l.task_id, u.id, -l.delta, now(), id, '撤销 #' + id),
  ]);
  if (!r[2].meta.changes) { await env.DB.prepare('UPDATE logs SET undone=0 WHERE id=? AND kind=\'done\'').bind(id).run(); return bad('撤销失败（后续工序已用掉这些数量？请找管理员）'); }
  await audit(env, u, 'undo', { log: id, delta: l.delta, task: l.task_id });
  return J({ ok: true });
}
async function myLogs(env, u, url) {
  const days = Math.min(+url.searchParams.get('days') || 3, 31);
  const rows = (await env.DB.prepare(`SELECT l.id,l.ts,l.delta,l.undone,l.task_id,t.trade,p.name,p.drawing_no,p.part_no FROM logs l JOIN tasks t ON t.id=l.task_id JOIN parts p ON p.id=t.part_id WHERE l.user_id=? AND l.kind='done' AND l.ts>? ORDER BY l.id DESC LIMIT 100`).bind(u.id, now() - days * 86400).all()).results;
  return J({ logs: rows });
}

// ---------- 进度（三维模型/大屏/老板共用）----------
async function progress(env, url, modelOnly = false) {
  const aid = url.searchParams.get('assembly'); const pcode = url.searchParams.get('project');
  let where = '1=1', vals = [];
  if (aid) { where = 'p.assembly_id=?'; vals = [aid]; } else if (pcode) { where = 'pr.code=?'; vals = [pcode]; }
  const rows = (await env.DB.prepare(`SELECT p.id pid, p.part_no, p.drawing_no, p.name, p.model_ref, p.qty, p.unit_weight, p.kind, t.trade, t.seq, t.qty_required, t.qty_done, tr.name trade_name
    FROM parts p JOIN projects pr ON pr.id=p.project_id JOIN tasks t ON t.part_id=p.id JOIN trades tr ON tr.code=t.trade WHERE ${where} ORDER BY p.id, t.seq`).bind(...vals).all()).results;
  const parts = new Map();
  for (const r of rows) {
    let x = parts.get(r.pid); if (!x) { x = { id: r.pid, part_no: r.part_no, drawing_no: r.drawing_no, name: r.name, model_ref: r.model_ref, qty: r.qty, kind: r.kind, w: (r.unit_weight || 1) * r.qty, trades: [] }; parts.set(r.pid, x); }
    x.trades.push({ trade: r.trade, name: r.trade_name, req: r.qty_required, done: r.qty_done });
  }
  let tw = 0, dw = 0; const refs = {};
  const list = [...parts.values()].map((x) => {
    const frac = x.trades.length ? x.trades.reduce((s, t) => s + (t.req ? t.done / t.req : 1), 0) / x.trades.length : 0;
    const cur = x.trades.find((t) => t.done < t.req); x.frac = frac; x.stage = cur ? cur.name : '全部完成'; tw += x.w; dw += x.w * frac;
    for (const ref of String(x.model_ref || '').split(',').map((s) => s.trim()).filter(Boolean)) { const r = refs[ref] || (refs[ref] = { w: 0, s: 0, parts: [] }); r.w += x.w; r.s += x.w * frac; r.parts.push(x.id); }
    return x;
  });
  if (modelOnly) return J({ parts: list.map(({part_no,frac,stage}) => ({part_no,frac,stage})) });
  const out = {}; for (const [k, r] of Object.entries(refs)) out[k] = { frac: r.w ? r.s / r.w : 0, parts: r.parts };
  return J({ pct: tw ? Math.round(1000 * dw / tw) / 10 : 0, parts: list, refs: out, ts: now() });
}
async function assemblyModel(env, id) {
  const a = await env.DB.prepare('SELECT a.*, p.name project_name, p.code project_code FROM assemblies a JOIN projects p ON p.id=a.project_id WHERE a.id=?').bind(id).first();
  if (!a) return bad('没有这个总成', 404);
  let spec = null;
  if (a.model_type === 'spec' && a.model_ref) { const o = await env.FILES.get(a.model_ref); if (o) spec = parse(await o.text(), null); }
  return J({ assembly: a, spec });
}
let _dash = { t: 0, v: null };
async function dashboard(env) {
  if (_dash.v && Date.now() - _dash.t < 30000) return new Response(_dash.v, { headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' } });
  const r = await dashboard0(env); _dash = { t: Date.now(), v: await r.clone().text() }; return r;
}
async function dashboard0(env) {
  const pr = (await env.DB.prepare("SELECT id,code,name,due FROM projects WHERE status='active' ORDER BY id").all()).results;
  const per = (await env.DB.prepare(`SELECT pr.id project_id, t.trade, SUM(t.qty_required) req, SUM(t.qty_done) done, SUM(t.qty_required*COALESCE(p.unit_weight,1)) wreq, SUM(t.qty_done*COALESCE(p.unit_weight,1)) wdone FROM tasks t JOIN parts p ON p.id=t.part_id JOIN projects pr ON pr.id=p.project_id WHERE pr.status='active' GROUP BY pr.id, t.trade`).all()).results;
  const trades = (await env.DB.prepare('SELECT code,name,seq FROM trades WHERE active=1 ORDER BY seq').all()).results;
  const today0 = Math.floor((Date.now() + 8 * 3600e3) / 86400e3) * 86400 - 8 * 3600;
  const out = (await env.DB.prepare(`SELECT t.trade, SUM(l.delta) n FROM logs l JOIN tasks t ON t.id=l.task_id WHERE l.kind='done' AND l.undone=0 AND l.ts>=? GROUP BY t.trade`).bind(today0).all()).results;
  const feed = (await env.DB.prepare(`SELECT l.id,l.ts,l.delta,l.kind,u.name uname,t.trade,p.name,p.drawing_no FROM logs l JOIN users u ON u.id=l.user_id JOIN tasks t ON t.id=l.task_id JOIN parts p ON p.id=t.part_id ORDER BY l.id DESC LIMIT 30`).all()).results;
  const nodes = (await env.DB.prepare('SELECT id,name,last_seen FROM nodes WHERE revoked=0').all()).results.map((n) => ({ ...n, online: now() - n.last_seen < 90 }));
  const jobs = (await env.DB.prepare("SELECT status, COUNT(*) n FROM jobs GROUP BY status").all()).results;
  return J({ projects: pr.map((p) => { const rs = per.filter((r) => r.project_id === p.id); const wr = rs.reduce((s, r) => s + r.wreq, 0), wd = rs.reduce((s, r) => s + r.wdone, 0); return { ...p, pct: wr ? Math.round(1000 * wd / wr) / 10 : 0, trades: rs.map((r) => ({ trade: r.trade, req: r.req, done: r.done })) }; }), trades, today: out, feed, nodes, jobs });
}

// ---------- 月统计（计件）----------
async function statsMonthly(env, u, url) {
  const month = url.searchParams.get('month') || ym();
  if (!/^\d{4}-\d{2}$/.test(month)) return bad('月份格式 YYYY-MM');
  let uid = +url.searchParams.get('user') || null;
  if (!canSee(u)) uid = u.id;                      // 工人只能看自己
  const rows = (await env.DB.prepare(`SELECT l.id, l.ts, l.delta, l.price, l.price_type, l.unit_weight, u.id uid, u.name uname, t.trade, tr.name trade_name, p.part_no, p.drawing_no, p.name pname, pr.code pcode
    FROM logs l JOIN users u ON u.id=l.user_id JOIN tasks t ON t.id=l.task_id JOIN trades tr ON tr.code=t.trade JOIN parts p ON p.id=t.part_id JOIN projects pr ON pr.id=p.project_id
    WHERE l.kind='done' AND l.undone=0 AND strftime('%Y-%m', l.ts+28800, 'unixepoch')=? ${uid ? 'AND l.user_id=?' : ''} ORDER BY l.ts`).bind(...(uid ? [month, uid] : [month])).all()).results;
  const kg = (r) => r.delta * (r.unit_weight || 0);
  const amt = (r) => r.price ? (r.price_type === 'kg' ? kg(r) * r.price : r.delta * r.price) : 0;
  const users = new Map();
  for (const r of rows) {
    let x = users.get(r.uid); if (!x) { x = { uid: r.uid, name: r.uname, qty: 0, kg: 0, amount: 0, byTrade: {}, byDay: {} }; users.set(r.uid, x); }
    const day = new Date(r.ts * 1000 + 8 * 3600e3).toISOString().slice(0, 10);
    x.qty += r.delta; x.kg += kg(r); x.amount += amt(r);
    const bt = x.byTrade[r.trade] || (x.byTrade[r.trade] = { name: r.trade_name, qty: 0, kg: 0, amount: 0 }); bt.qty += r.delta; bt.kg += kg(r); bt.amount += amt(r);
    const bd = x.byDay[day] || (x.byDay[day] = { qty: 0, amount: 0 }); bd.qty += r.delta; bd.amount += amt(r);
  }
  const detail = rows.map((r) => ({ id: r.id, date: new Date(r.ts * 1000 + 8 * 3600e3).toISOString().replace('T', ' ').slice(0, 16), uid: r.uid, user: r.uname, trade: r.trade_name, project: r.pcode, part_no: r.part_no, drawing_no: r.drawing_no, name: r.pname, qty: r.delta, unit_weight: r.unit_weight, price: r.price, price_type: r.price_type, kg: +kg(r).toFixed(2), amount: +amt(r).toFixed(2) }));
  const rnd2 = (n) => Math.round(n * 100) / 100;
  return J({ month, users: [...users.values()].map((x) => ({ ...x, kg: rnd2(x.kg), amount: rnd2(x.amount), byTrade: Object.fromEntries(Object.entries(x.byTrade).map(([k, v]) => [k, { ...v, kg: rnd2(v.kg), amount: rnd2(v.amount) }])) })), detail });
}

// ---------- 文件 ----------
// 已退出下料的旧轮廓仅作归档，保留组焊图和带尺寸的制图 CAD。
function cutPart(key) {
  return /^prod\/[^/]+\/([^/]+?)(?:_[AB])?\.dxf$/i.exec(key)?.[1];
}
async function retiredCut(env,key) {
  const part=cutPart(key);
  if(!part || part.endsWith('_图'))return false;
  return !!(await env.DB.prepare("SELECT id FROM parts WHERE part_no=? AND spec LIKE '冷拉扁钢 %锯床 %' AND route LIKE '%\"SAW\"%'").bind(part).first());
}
async function fileGet(env, u, url) {
  const key = url.searchParams.get('key'); if (!key) return bad('缺 key');
  if (await retiredCut(env,key)) return bad('原切割轮廓已停用，请查看冷拉扁钢锯床下料图。',410);
  const f = await env.DB.prepare('SELECT * FROM files WHERE key=?').bind(key).first();
  if (!f) return bad('没有这个文件', 404);
  const trades = parse(u.trades, []);
  const ok = canSee(u) || u.role === 'worker' && (['drawing', 'model'].includes(f.kind) || (['dxf', 'laser_nc', 'laser_dxf', 'nest', 'orig'].includes(f.kind) && trades.includes('LASER')));
  if (!ok) return bad('无权限', 403);
  if (url.searchParams.get('info')==='1') {
    const meta=await env.FILES.head(key);
    return J({available: !!meta && meta.size>0 && meta.size===f.size});
  }
  const o = await env.FILES.get(key); if (!o) return bad('文件丢失', 404);
  if (url.searchParams.get('inspection') === '1' && /^(prod|drawing)\/.+\.pdf$/i.test(key)) {
    const data = await o.arrayBuffer();
    return new Response(data, {headers:{'Content-Type':'application/pdf', 'Cache-Control':'private, no-store', 'X-Drawing-Digest':await drawingDigest(data)}});
  }
  const cad = /\.(?:dxf|dwg)$/i.test(key);
  const expected = cad && url.searchParams.get('cutDigest');
  let body = o.body;
  if (expected) {
    if (!/^[0-9a-f]{64}$/.test(expected)) return bad('无效的下料图版本', 400);
    body = await o.arrayBuffer();
    const value = await crypto.subtle.digest('SHA-256', body);
    const current = Array.from(new Uint8Array(value), b => b.toString(16).padStart(2,'0')).join('');
    if (current !== expected) return bad('下料图与本批核验版本不一致，请刷新复核', 409);
  }
  const type = /\.pdf$/i.test(f.name || '') ? 'application/pdf' : /\.json$/i.test(f.name || '') ? 'application/json' : 'application/octet-stream';
  return new Response(body, { headers: { 'content-type': type, 'content-disposition': `inline; filename*=UTF-8''${encodeURIComponent(f.name || 'file')}`, 'cache-control': cad ? 'private, no-store' : 'private, max-age=300' } });
}
async function laserList(env, u) {
  if (!(canSee(u) || parse(u.trades, []).includes('LASER'))) return bad('无权限', 403);
  const rows = (await env.DB.prepare(`SELECT f.key,f.kind,f.name,f.size,f.created,f.meta,f.part_id,f.project_id,p.part_no,p.name pname FROM files f LEFT JOIN parts p ON p.id=f.part_id WHERE f.kind IN ('laser_nc','laser_dxf') ORDER BY f.created DESC LIMIT 300`).all()).results;
  return J({ files: rows.map((r) => ({ ...r, meta: parse(r.meta, {}) })) });
}

// ---------- 任务队列（设计师侧）----------
async function jobUpload(req, env, u, url) {
  const proj = url.searchParams.get('project') || ''; const name = (url.searchParams.get('name') || 'drawing.pdf').replace(/[\\/:*?"<>|]/g, '_').slice(0, 120);
  const len = +req.headers.get('content-length') || 0;
  if (!len) return bad('缺少文件内容（Content-Length）'); if (len > MAX_UPLOAD) return bad('文件超过 95MB，请拆成多个包再传');
  const pr = proj ? await env.DB.prepare('SELECT id FROM projects WHERE code=?').bind(proj).first() : null;
  const r = await env.DB.prepare("INSERT INTO jobs(type,status,project_id,created_by,created,updated,payload) VALUES('pdf','uploading',?,?,?,?,?)").bind(pr ? pr.id : null, u.id, now(), now(), JSON.stringify({ name, project: proj, batch: url.searchParams.get('batch') || null, sets: +url.searchParams.get('sets') || 1 })).run();
  const jid = r.meta.last_row_id; const key = `up/${jid}/${name}`;
  await env.FILES.put(key, req.body, { httpMetadata: { contentType: req.headers.get('content-type') || 'application/octet-stream' } });
  await env.DB.batch([
    env.DB.prepare("INSERT INTO files(key,kind,name,size,job_id,project_id,created) VALUES(?,?,?,?,?,?,?)").bind(key, 'upload', name, len, jid, pr ? pr.id : null, now()),
    env.DB.prepare("UPDATE jobs SET status='queued', updated=?, payload=json_set(payload,'$.key',?) WHERE id=?").bind(now(), key, jid),
  ]);
  return J({ ok: true, job_id: jid });
}
async function jobFeedback(req, env, u) {
  const b = await req.json(); const text = String(b.text || '').trim(); if (text.length < 2) return bad('请写清楚哪里不对');
  const r = await env.DB.prepare("INSERT INTO jobs(type,status,created_by,created,updated,payload,parent_id) VALUES('feedback','queued',?,?,?,?,?)").bind(u.id, now(), now(), JSON.stringify({ text, project: b.project || null, assembly: b.assembly || null, part_no: b.part_no || null, by: u.name }), b.job_id || null).run();
  return J({ ok: true, job_id: r.meta.last_row_id });
}
async function jobsList(env, url) {
  const st = url.searchParams.get('status'); const lim = Math.min(+url.searchParams.get('limit') || 50, 200);
  const rows = (await env.DB.prepare(`SELECT j.id,j.type,j.status,j.project_id,j.created,j.updated,j.msg,j.tries,j.parent_id,j.payload,j.result,u.name uname FROM jobs j LEFT JOIN users u ON u.id=j.created_by ${st ? 'WHERE j.status=?' : ''} ORDER BY j.id DESC LIMIT ${lim}`).bind(...(st ? [st] : [])).all()).results;
  return J({ jobs: rows.map((j) => ({ ...j, payload: parse(j.payload, {}), result: parse(j.result, null) })) });
}
async function jobResolve(req, env, u, id) {
  const b = await req.json().catch(() => ({}));
  if (b.requeue) await env.DB.prepare("UPDATE jobs SET status='queued', msg=?, lease=NULL, node_id=NULL, tries=0, updated=? WHERE id=?").bind(b.note || 'A 已处理，重新排队', now(), id).run();
  else await env.DB.prepare("UPDATE jobs SET status=?, msg=?, updated=? WHERE id=?").bind(b.status || 'done', b.note || 'A 已处理', now(), id).run();
  await audit(env, u, 'job_resolve', { id, ...b }); return J({ ok: true });
}

// ---------- 车间后端(node)：注册 + 轮询 ----------
async function nodeRegister(req, env) {
  const b = await req.json().catch(() => ({})); if (!b.code) return bad('缺注册码');
  const h = await sha256hex(String(b.code).trim().toUpperCase());
  const c = await env.DB.prepare('SELECT * FROM node_codes WHERE code_h=?').bind(h).first();
  if (!c || c.used || c.expires < now()) return bad('注册码无效、已用过或已过期（有效期 24 小时，只能用一次）', 403);
  const tok = 'nd_' + rnd(36);
  const r = await env.DB.batch([
    env.DB.prepare('UPDATE node_codes SET used=1 WHERE code_h=? AND used=0').bind(h),
    env.DB.prepare('INSERT INTO nodes(name,token_h,last_seen,info,created) SELECT ?,?,?,?,? WHERE changes()=1').bind(String(b.name || '车间后端').slice(0, 40), await sha256hex(tok), now(), JSON.stringify(b.info || {}), now()),
  ]);
  if (!r[1].meta.changes) return bad('注册码刚被别人用掉了', 409);
  return J({ ok: true, node_id: r[1].meta.last_row_id, token: tok });
}
async function nodeApi(req, env, url, p, n) {
  const M = req.method; let m;
  await env.DB.prepare('UPDATE nodes SET last_seen=?, info=COALESCE(?,info) WHERE id=?').bind(now(), req.headers.get('x-node-info'), n.id).run();
  if (p === '/api/node/poll' && M === 'POST') {
    const b = await req.json().catch(() => ({}));
    const pbs = (await env.DB.prepare('SELECT name,updated FROM playbooks').all()).results;
    const pbver = pbs.reduce((s, x) => Math.max(s, x.updated || 0), 0);
    let job = null;
    if (!b.busy) {
      job = await env.DB.prepare(`UPDATE jobs SET status='running', node_id=?, lease=?, tries=tries+1, updated=? WHERE id=(SELECT id FROM jobs WHERE (status='queued' OR (status='running' AND lease<?)) AND tries<3 ORDER BY id LIMIT 1) RETURNING *`).bind(n.id, now() + 900, now(), now()).first();
    }
    return J({ job: job ? { ...job, payload: parse(job.payload, {}) } : null, playbook_version: pbver, server_ts: now() });
  }
  if (p === '/api/node/local-code' && M === 'POST') {       // 本机启动脚本换取一次性登录码，60 秒内有效
    const secret = req.headers.get('X-Launcher-Secret') || '';
    const uid = String(env.LOCAL_ADMIN_ID || '');
    if (!/^[1-9][0-9]*$/.test(uid) || !/^[a-f0-9]{64}$/.test(secret) ||
        (await sha256hex(n.token_h + ':' + secret + ':' + uid)) !== env.LOCAL_LAUNCHER_HASH ||
        !(await env.DB.prepare('SELECT id FROM users WHERE id=? AND active=1 AND role=?').bind(+uid, 'admin').first()))
      return bad('仅限已配置的本机启动器', 403);
    const code = rnd(36);
    const value = [await sha256hex(code), now() + 60, n.id, uid, env.LOCAL_LAUNCHER_HASH].join('|');
    await env.DB.prepare('INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)').bind('local_code', value).run();
    return J({ code });
  }
  if (p === '/api/node/playbooks') return J({ playbooks: (await env.DB.prepare('SELECT name,text,updated FROM playbooks').all()).results });
  if ((m = p.match(/^\/api\/node\/jobs\/(\d+)\/update$/)) && M === 'POST') {
    const b = await req.json(); const id = +m[1];
    const st = ['running', 'done', 'failed', 'needs_a'].includes(b.status) ? b.status : 'running';
    await env.DB.prepare('UPDATE jobs SET status=?, msg=COALESCE(?,msg), result=COALESCE(?,result), lease=?, updated=? WHERE id=? AND node_id=?').bind(st, b.msg ?? null, b.result ? JSON.stringify(b.result) : null, now() + 900, now(), id, n.id).run();
    return J({ ok: true });
  }
  if (p === '/api/node/file' && M === 'GET') {
    const key = url.searchParams.get('key'); if (await retiredCut(env,key)) return bad('原切割轮廓已停用',410); const o = key && await env.FILES.get(key); if (!o) return bad('没有文件', 404);
    return new Response(o.body, { headers: { 'content-type': 'application/octet-stream' } });
  }
  if (p === '/api/node/put' && M === 'PUT') {
    const key = url.searchParams.get('key'); const kind = url.searchParams.get('kind') || 'out'; if (!key) return bad('缺 key');
    const len = +req.headers.get('content-length') || 0; if (!len || len > MAX_UPLOAD) return bad('文件大小不合法');
    await env.FILES.put(key, req.body);
    const partNo = url.searchParams.get('part_no'); const part = partNo ? await env.DB.prepare('SELECT id,project_id FROM parts WHERE part_no=?').bind(partNo).first() : null;
    await env.DB.prepare(`INSERT INTO files(key,kind,name,size,job_id,project_id,part_id,created,meta) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET size=excluded.size, created=excluded.created, meta=excluded.meta`)
      .bind(key, kind, url.searchParams.get('name') || key.split('/').pop(), len, +url.searchParams.get('job') || null, part ? part.project_id : null, part ? part.id : null, now(), url.searchParams.get('meta') || null).run();
    if (part && kind === 'drawing') await env.DB.prepare('UPDATE parts SET drawing_key=? WHERE id=?').bind(key, part.id).run();
    const asmQ = url.searchParams.get('asm');   // 总成总图：asm=项目/总成代号
    if (asmQ && kind === 'drawing') { const [pc, ac] = asmQ.split('/'); await env.DB.prepare('UPDATE assemblies SET drawing_key=? WHERE code=? AND project_id=(SELECT id FROM projects WHERE code=?)').bind(key, ac, pc).run(); }
    if (part && (kind === 'dxf' || kind === 'laser_dxf')) await env.DB.prepare('UPDATE parts SET dxf_key=? WHERE id=?').bind(key, part.id).run();
    return J({ ok: true, key });
  }
  if (p === '/api/node/import-check' && M === 'POST') {
    const {code, replace, payloads} = await req.json();
    if (!code || !Array.isArray(payloads) || !payloads.length) return bad('加工清单为空');
    if (!replace && await env.DB.prepare('SELECT id FROM projects WHERE code=?').bind(code).first()) return bad('工单中已有同代号项目，请核对后处理');
    for (const batch of payloads) {
      if (batch.project?.code !== code) return bad('项目与加工清单不一致');
      const error = await importBom(env, null, batch, true);
      if (error) return error;
    }
    return J({ok:true});
  }
  if (p === '/api/node/import' && M === 'POST') return importBom(env, null, await req.json());
  if (p === '/api/node/model' && M === 'POST') {          // 保存/更新 AI 生成的三维模型（spec JSON）
    const b = await req.json(); const a = await env.DB.prepare('SELECT a.id, a.model_ver FROM assemblies a JOIN projects p ON p.id=a.project_id WHERE p.code=? AND a.code=?').bind(b.project, b.assembly).first();
    if (!a) return bad('没有这个总成：先导入 BOM', 404);
    const ver = a.model_ver + 1; const key = `model/${b.project}/${b.assembly}/v${ver}.json`;
    await env.FILES.put(key, JSON.stringify(b.spec));
    await env.DB.batch([
      env.DB.prepare("INSERT INTO files(key,kind,name,size,created) VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET size=excluded.size, created=excluded.created").bind(key, 'model', `v${ver}.json`, JSON.stringify(b.spec).length, now()),
      env.DB.prepare("UPDATE assemblies SET model_type='spec', model_ref=?, model_ver=? WHERE id=?").bind(key, ver, a.id),
    ]);
    return J({ ok: true, version: ver, key });
  }
  if (p === '/api/node/model' && M === 'GET') {
    const a = await env.DB.prepare('SELECT a.model_ref FROM assemblies a JOIN projects p ON p.id=a.project_id WHERE p.code=? AND a.code=?').bind(url.searchParams.get('project'), url.searchParams.get('assembly')).first();
    const o = a && a.model_ref && await env.FILES.get(a.model_ref); return J({ spec: o ? parse(await o.text(), null) : null });
  }
  if (p === '/api/node/parts' && M === 'GET') {
    const rows = (await env.DB.prepare(`SELECT a.code asm_code,p.part_no,p.drawing_no,p.name,p.spec,p.material,p.thickness,p.qty,p.unit_weight,p.category,p.kind,p.route,p.model_ref,p.note,p.dim_l,p.dim_w,p.dim_h,p.blank_l,p.blank_w,p.parent_no,p.drawing_key,p.id FROM parts p JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id WHERE pr.code=? ${url.searchParams.get('assembly') ? 'AND a.code=?' : ''} ORDER BY p.id`).bind(...[url.searchParams.get('project'), ...(url.searchParams.get('assembly') ? [url.searchParams.get('assembly')] : [])]).all()).results;
    return J({ parts: rows.map((r) => ({ ...r, route: parse(r.route, []) })) });
  }
  return bad('没有这个后端接口：' + p, 404);
}

// ---------- 材料请购单（由零件清单自动汇总；总成重量含子件，所以 kind=assembly 的不重复算料）----------
async function requisition(env, url) {
  const pcode = url.searchParams.get('project'); const aid = url.searchParams.get('assembly');
  if (!pcode && !aid) return bad('缺 project 或 assembly');
  const cfg = Object.fromEntries((await env.DB.prepare("SELECT k,v FROM settings WHERE k LIKE 'loss_%'").all()).results.map((r) => [r.k, +r.v || 0]));
  const rows = (await env.DB.prepare(`SELECT p.part_no,p.drawing_no,p.name,p.spec,p.material,p.thickness,p.qty,p.unit_weight,p.category,p.kind,p.route,p.dim_l,p.dim_w,p.dim_h,p.blank_l,p.blank_w,pr.code project_code,pr.name project_name,a.code asm_code,a.name asm_name
    FROM parts p JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id WHERE ${aid ? 'p.assembly_id=?' : 'pr.code=?'} ORDER BY p.id`).bind(aid || pcode).all()).results;
  const groups = new Map(); let galv = 0, galvParts = [];
  const put = (cat, key, r, net, lossPct, note) => {
    let g = groups.get(cat + '|' + key); if (!g) { g = { cat, name: key, material: r.material || '', qty: 0, net: 0, loss: lossPct, from: [], note: note || '' }; groups.set(cat + '|' + key, g); }
    g.qty += r.qty; g.net += net; g.from.push(r.drawing_no || r.part_no);
    if (cat === '板材') {
      const L = r.blank_l || r.dim_l, W = r.blank_w || r.dim_w;
      const bars = /^拼焊框 t[\d.]+ · A ([\d.]+)×([\d.]+)×2根 \+ B ([\d.]+)×([\d.]+)×2根$/.exec(r.spec || '');
      if (bars) g.area = (g.area||0) + 2*(bars[1]*bars[2]+bars[3]*bars[4])*r.qty;
      else if (L && W) g.area = (g.area || 0) + L * W * r.qty;
      else g.noarea = (g.noarea || 0) + r.qty;
    }
    if (cat === '型材' || cat === '圆钢/棒料') { const L = r.blank_l || r.dim_l; if (L) { g.pieces = g.pieces || []; g.pieces.push([r.drawing_no || r.part_no, L, r.qty]); } else g.nolen = (g.nolen || 0) + r.qty; }
    return g;
  };
  for (const r of rows) {
    const route = parse(r.route, []); const kind = r.kind || (r.category === '标准件' ? 'standard' : r.category === '外购件' ? 'purchased' : 'part');
    const w = (r.unit_weight || 0) * r.qty;
    if (route.includes('GALV') && w) { galv += w; galvParts.push(r.drawing_no || r.part_no); }
    if (kind === 'assembly') continue;
    if (kind === 'standard' || kind === 'purchased') { put(kind === 'standard' ? '标准件' : '外购件', `${r.name}${r.spec ? ' ' + r.spec : ''}${r.drawing_no ? '（' + r.drawing_no + '）' : ''}`, r, w, 0, ''); continue; }
    const bars = route.includes('SAW') && /^冷拉扁钢 (\d+)×(\d+) · 锯床 A (\d+)×2根 \+ B (\d+)×2根$/.exec(r.spec||'');
    if (bars) {
      const [,width,thickness,a,b]=bars;
      for (const length of [+a,+b]) {
        const strip={...r,qty:2*r.qty,blank_l:length,drawing_no:r.part_no};
        put('型材',`冷拉扁钢 ${width}×${thickness} ${r.material || ''}`.trim(),strip,w*length/(+a + +b),cfg.loss_profile,'冷拉后锯床下料');
      }
      continue;
    }
    const text = `${r.name}${r.spec || ''}${r.material || ''}`;
    const sec = section(text);
    if (sec && !/板/.test(r.name || '')) { const rd = /^圆钢/.test(sec); put(rd ? '圆钢/棒料' : '型材', `${sec} ${grade(text)}`.trim(), r, w, rd ? cfg.loss_round : cfg.loss_profile, '按定尺排料'); continue; }
    if (/橡胶/.test(text)) { put('外购件', `${r.material || r.name}`, r, w, 0, '外购成品橡胶板，按尺寸剪切'); continue; }
    if (r.thickness) { put('板材', `${/橡胶/.test(text) ? '橡胶板' : /铝/.test(text) ? (/花纹/.test(text) ? '花纹铝板' : '铝板') : /花纹/.test(text) ? '花纹钢板' : '钢板'} t${r.thickness} ${grade(text)}`.trim(), r, w, cfg.loss_plate, '按重量汇总；下料利用率以套料为准'); continue; }
    put('其他(规格待定)', `${r.name}${r.spec ? ' ' + r.spec : ''}`, r, w, null, '图纸上没识别出材料规格，请人工确认');
  }
  const st = Object.fromEntries((await env.DB.prepare("SELECT k,v FROM settings WHERE k IN ('stock_lengths','sheet_size','kerf','plate_util')").all()).results.map((r) => [r.k, r.v]));
  const stocks = parse(st.stock_lengths, null) || [6000, 9000, 12000], kerf = +st.kerf || 3, sheet = parse(st.sheet_size, null) || [1500, 6000], util = +st.plate_util || 0.8;
  for (const g of groups.values()) {
    if (g.pieces) { const cp = cutPlan(g.pieces, stocks, kerf); const m = 1 + (g.loss || 0) / 100; g.cut = { ...cp, buy: Object.fromEntries(Object.entries(cp.bars_by_stock).map(([k, n]) => [k, Math.ceil(n * m)])) }; delete g.pieces; }
    if (g.area) { const sa = sheet[0] * sheet[1]; const n = g.area / (sa * util); g.sheets = { size: sheet, net_m2: Math.round(g.area / 1e4) / 100, util, buy: Math.ceil(n * (1 + (g.loss || 0) / 100)), note: `按 ${sheet[0]}×${sheet[1]} 板、利用率 ${util * 100}% 估算；以激光排版结果为准` }; }
  }
  const order = { 板材: 1, 型材: 2, '圆钢/棒料': 3, '其他(规格待定)': 4, 外购件: 5, 标准件: 6 };
  const items = [...groups.values()].sort((a, b) => order[a.cat] - order[b.cat] || a.name.localeCompare(b.name)).map((g) => ({ ...g, net: Math.round(g.net * 100) / 100, order_kg: g.loss != null && g.cat !== '外购件' && g.cat !== '标准件' ? Math.round(g.net * (1 + g.loss / 100) * 100) / 100 : null, from: [...new Set(g.from)].slice(0, 12) }));
  const lead = rows[0] || {};
  return J({ project: lead.project_code, project_name: lead.project_name, assembly: aid ? lead.asm_name : null, loss: cfg, items, galv: { kg: Math.round(galv * 100) / 100, parts: [...new Set(galvParts)].length, note: '镀锌外协量按含镀锌工序的零件/总成重量估算，先核对再下单' }, ts: now() });
}

// 型材截面规格归一：从名称/规格/材料文字里认出 "角钢 63×63×5"、"槽钢 10#"、"钢管 φ50×2.5"、"圆钢 Φ30" 等
function section(t) {
  t = String(t || '').replace(/[xX*＊]/g, '×').replace(/[Φφ∅]/g, 'φ');
  let m;
  if ((m = /(?:角钢|角铁|∠|L)\s*(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)/.exec(t))) return `角钢 ${m[1]}×${m[2]}×${m[3]}`;
  if ((m = /(\d+(?:\.\d+)?)#\s*槽钢|槽钢\s*(\d+(?:\.\d+)?)#/.exec(t))) return `槽钢 ${m[1] || m[2]}#`;
  if ((m = /槽钢\s*(\d+)×(\d+)(?:×(\d+(?:\.\d+)?))?/.exec(t))) return `槽钢 ${m[1]}×${m[2]}${m[3] ? '×' + m[3] : ''}`;
  if ((m = /(\d+(?:\.\d+)?)#\s*工字钢|工字钢\s*(\d+(?:\.\d+)?)#?/.exec(t))) return `工字钢 ${m[1] || m[2]}#`;
  if ((m = /H[WMNP]?型?钢?\s*(\d+)×(\d+)×(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)/.exec(t)) && /H/.test(t)) return `H型钢 ${m[1]}×${m[2]}×${m[3]}×${m[4]}`;
  if ((m = /(?:方管|矩形管|矩管)\s*(\d+)×(\d+)×(\d+(?:\.\d+)?)/.exec(t))) return `方矩管 ${m[1]}×${m[2]}×${m[3]}`;
  if ((m = /(?:钢管|圆管|焊管|无缝管|管)\s*φ?\s*(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)/.exec(t))) return `钢管 φ${m[1]}×${m[2]}`;
  if ((m = /扁钢\s*-?(\d+)×(\d+)/.exec(t))) return `扁钢 ${m[1]}×${m[2]}`;
  if ((m = /圆钢\s*\/?\s*φ?\s*(\d+(?:\.\d+)?)/.exec(t))) return `圆钢 φ${m[1]}`;
  return null;
}
function grade(t) { const m = /(Q235[A-D]?|Q345[A-E]?|Q355[A-Z\-]*|S355[A-Z0-9\-]*|316L?|304|2A12|2A11-H\d+|2A11|20#|45#)/.exec(String(t || '')); return m ? m[1] : (/筒体/.test(t || '') ? '同筒体材料' : ''); }
// ---------- 拆图状态：把拆图/建模中缺失、对不上、没做的问题汇总成一张表 ----------
const _ss = {};
async function splitStatus(env, pcode) {
  if (_ss[pcode] && Date.now() - _ss[pcode].t < 20000) return J(_ss[pcode].v);
  const rows = (await env.DB.prepare(`SELECT p.id,p.part_no,p.drawing_no,p.name,p.spec,p.material,p.qty,p.unit_weight,p.kind,p.category,p.model_ref,p.note,p.dim_l,p.drawing_key,a.id asm_id,a.code asm_code,a.name asm_name,a.model_type FROM parts p JOIN projects pr ON pr.id=p.project_id LEFT JOIN assemblies a ON a.id=p.assembly_id WHERE pr.code=? ORDER BY a.id,p.id`).bind(pcode).all()).results;
  const out = []; const asms = new Map(); const add = (type, level, r, detail, source) => out.push({ type, level, asm_code: r.asm_code || '', asm_name: r.asm_name || '', asm_id: r.asm_id, part_id: r.id || null, drawing_no: r.drawing_no || '', name: r.name === 'None' ? '' : (r.name || ''), detail, source });
  for (const r of rows) {
    const k = r.kind || (r.category === '标准件' ? 'standard' : r.category === '外购件' ? 'purchased' : 'part');
    const a = asms.get(r.asm_code) || { code: r.asm_code, name: r.asm_name, id: r.asm_id, parts: 0, modeled: 0, model: !!r.model_type }; asms.set(r.asm_code, a);
    if (k !== 'part' && k !== 'assembly') continue;
    if (k === 'part') { a.parts++; if (r.model_ref) a.modeled++; }
    if (!r.drawing_no) add('缺数据', '一般', r, '没有图号', '识别');
    if (!r.unit_weight) add('缺数据', '一般', r, '没读到单重', '识别');
    if (!r.material && !r.spec) add('缺数据', '一般', r, '没读到材料/规格', '识别');
    if (k === 'part' && !r.drawing_key && r.drawing_no) add('缺零件图', '严重', r, '没有自己的零件图，只能按总图补画（用于算料估价，尺寸需设计确认）', '拆图');
    if (/⚠|待确认|不符/.test(r.note || '')) add('重量/尺寸对不上', '一般', r, (r.note.match(/[^；。]*(?:重量|不符|待确认)[^；。]*/) || ['与图纸对不上'])[0].slice(0, 120), '建模自检');
    if (k === 'part' && !r.model_ref) add('未建模', '严重', r, '还没有三维模型', '建模');
  }
  const cards = await Promise.all([...asms.values()].filter((a) => a.code).map(async (a) => { const o = await env.FILES.get(`card/${pcode}/${a.code}.md`); return [a, o ? await o.text() : '']; }));
  for (const [a, t] of cards) {
    const sec = (re) => { const m = re.exec(t); return m ? m[1].split('\n').filter((x) => x.startsWith('- ')).map((x) => x.slice(2).trim()) : []; };
    for (const x of sec(/## 四、图纸疑问[^\n]*\n([\s\S]*?)(?:\n## |$)/)) { const dn = (/^[^：:(（]*[(（]([A-Za-z0-9-]+)[)）]/.exec(x) || /^([A-Z0-9][A-Za-z0-9-]{5,})/.exec(x) || [])[1] || ''; add('图纸疑问', /重量|不符|缺|没有|无法|看不清/.test(x) ? '严重' : '一般', { asm_code: a.code, asm_name: a.name, asm_id: a.id, drawing_no: dn }, x.slice(0, 200), '建模发现'); }
    for (const x of sec(/## 五、没有建模的零件及原因\n([\s\S]*)$/)) add('没建模(有原因)', '提示', { asm_code: a.code, asm_name: a.name, asm_id: a.id, drawing_no: (x.split('：')[0] || '').replace(/^.*?-(?=[A-Z0-9]{5})/, '') }, x.slice(0, 200), '建模说明');
  }
  const rv = await env.FILES.get(`card/${pcode}/_issues.md`);
  if (rv) for (const l of (await rv.text()).split('\n')) { const m = /^\| (\*\*🔴严重\*\*|一般|提示) \| ([^|]+) \| ([^|]*) \| ([^|]*) \| ([^|]*) \|/.exec(l); if (m && m[1] !== '提示') add('审图意见', m[1].includes('严重') ? '严重' : '一般', { asm_code: '', asm_name: '', drawing_no: m[2].trim(), name: m[3].trim() }, m[4].trim().slice(0, 200), '审图'); }
  const ix = await env.FILES.get(`p3d/${pcode}/index.json`); let p3 = null;
  if (ix) { p3 = parse(await ix.text(), null); const nm = {}; rows.forEach((r) => { if (r.drawing_no) nm[r.drawing_no] = r; });
    for (const r of p3.rows || []) { if (r.status === '通过') continue; const pr = nm[r.drawing_no] || {};
      add('零件三维自动验收没通过', '提示', { id: pr.id, asm_code: pr.asm_code, asm_name: pr.asm_name, asm_id: pr.asm_id, drawing_no: r.drawing_no, name: r.name }, `${r.status}：${r.reason || ('算出 ' + r.kg + 'kg，图纸明细 ' + JSON.stringify(r.draw_kg))}`, '三视图相交法'); } }
  const by = {}; for (const x of out) { by[x.type] = by[x.type] || { n: 0, 严重: 0 }; by[x.type].n++; if (x.level === '严重') by[x.type].严重++; }
  const asmList = [...asms.values()].filter((a) => a.code).map((a) => ({ ...a, issues: out.filter((x) => x.asm_code === a.code && x.level !== '提示').length }));
  const v = { project: pcode, total: out.length, severe: out.filter((x) => x.level === '严重').length, by_type: by, asms: asmList, items: out, p3d: p3 ? { pass: (p3.rows || []).filter((r) => r.status === '通过').length, total: (p3.rows || []).length } : null };
  _ss[pcode] = { t: Date.now(), v }; return J(v);
}
// ---------- 型材按定尺排料（First-Fit-Decreasing）：pieces=[[编号,长度,数量]] → 每根料怎么切 ----------
function cutPlan(pieces, stocks, kerf) {
  const all = []; for (const [id, L, q] of pieces) for (let i = 0; i < q; i++) all.push([id, Math.round(L)]);
  all.sort((a, b) => b[1] - a[1]); const bars = []; const base = Math.min(...stocks);
  for (const [id, L] of all) {
    let b = bars.find((x) => x.left >= L + (x.cuts.length ? kerf : 0));
    if (!b) { const s = L <= base ? base : (stocks.filter((x) => x >= L).sort((a, c) => a - c)[0] || Math.max(...stocks)); b = { stock: s, cuts: [], left: s }; bars.push(b); }
    b.left -= L + (b.cuts.length ? kerf : 0); b.cuts.push([id, L]);
  }
  const by = {}; let used = 0, tot = 0; for (const b of bars) { by[b.stock] = (by[b.stock] || 0) + 1; tot += b.stock; used += b.stock - b.left; }
  return { bars: bars.map((b) => ({ stock: b.stock, cuts: b.cuts, waste: b.left })), bars_by_stock: by, total_len: Math.round(used), use_rate: tot ? Math.round(used / tot * 1000) / 10 : 0, kerf };
}
// ---------- 项目按类型统计（给其他部门对接用）----------
async function projStats(env, pcode) {
  const rows = (await env.DB.prepare(`SELECT p.kind,p.category,p.material,p.thickness,p.qty,p.unit_weight,p.route,p.drawing_key FROM parts p JOIN projects pr ON pr.id=p.project_id WHERE pr.code=?`).bind(pcode).all()).results;
  const add = (m, k, r, w) => { const g = m[k] || (m[k] = { kinds: 0, qty: 0, kg: 0 }); g.kinds++; g.qty += r.qty; g.kg += w; };
  const byKind = {}, byRoute = {}, byMat = {}; const KN = { part: '自制零件', assembly: '组焊件/部件', standard: '标准件', purchased: '外购件' };
  for (const r of rows) {
    const k = r.kind || (r.category === '标准件' ? 'standard' : r.category === '外购件' ? 'purchased' : 'part'); const w = (r.unit_weight || 0) * r.qty;
    add(byKind, KN[k] || k, r, k === 'assembly' ? 0 : w);
    if (k === 'part') { for (const t of parse(r.route, [])) add(byRoute, t, r, w); add(byMat, (r.material || '未注材料') + (r.thickness ? ' t' + r.thickness : ''), r, w); }
  }
  const tr = Object.fromEntries((await env.DB.prepare('SELECT code,name FROM trades').all()).results.map((t) => [t.code, t.name]));
  const fmt = (m, nm) => Object.entries(m).map(([k, g]) => ({ name: nm ? nm(k) : k, kinds: g.kinds, qty: g.qty, kg: Math.round(g.kg * 10) / 10 })).sort((a, b) => b.kg - a.kg);
  return J({ project: pcode, by_kind: fmt(byKind), by_route: fmt(byRoute, (c) => tr[c] || c), by_material: fmt(byMat).slice(0, 40), total_kg: Math.round(rows.filter((r) => r.kind !== 'assembly').reduce((s, r) => s + (r.unit_weight || 0) * r.qty, 0)) });
}

// ---------- 发货：堆放装车估算 → 建议车型/辆数/预估运费 ----------
// 车型库（国内常见整车行情，仅作估算；可在 settings 里放 ship_trucks(JSON 数组) 覆盖）。尺寸 mm，载重 kg，rate=元/公里，min=起步价
const TRUCKS = [
  { name: '4.2米厢式/平板', L: 4200, W: 2100, H: 1900, payload: 1800, rate: 4.2, min: 450 },
  { name: '6.8米高栏', L: 6800, W: 2350, H: 2300, payload: 9000, rate: 6.8, min: 900 },
  { name: '9.6米高栏/平板', L: 9600, W: 2350, H: 2500, payload: 16000, rate: 9.0, min: 1600 },
  { name: '13米平板', L: 13000, W: 2450, H: 2600, payload: 30000, rate: 11.0, min: 2600 },
  { name: '17.5米平板(超长)', L: 17500, W: 3000, H: 2700, payload: 32000, rate: 13.5, min: 3600 },
];
class Bin {   // 二维装箱（MaxRects），在车厢地板上排放"堆垛"的底面
  constructor(W, L) { this.free = [{ x: 0, y: 0, w: L, h: W }]; this.used = []; }
  insert(w, h) {
    let best = null;
    for (const f of this.free) for (const rot of [false, true]) {
      const rw = rot ? h : w, rh = rot ? w : h; if (rw > f.w || rh > f.h) continue;
      const s = Math.min(f.w - rw, f.h - rh), l = Math.max(f.w - rw, f.h - rh);
      if (!best || s < best.s || (s === best.s && l < best.l)) best = { x: f.x, y: f.y, w: rw, h: rh, rot, s, l };
    }
    if (!best) return null;
    const nf = [];
    for (const f of this.free) {
      if (best.x >= f.x + f.w || best.x + best.w <= f.x || best.y >= f.y + f.h || best.y + best.h <= f.y) { nf.push(f); continue; }
      if (best.x > f.x) nf.push({ x: f.x, y: f.y, w: best.x - f.x, h: f.h });
      if (best.x + best.w < f.x + f.w) nf.push({ x: best.x + best.w, y: f.y, w: f.x + f.w - best.x - best.w, h: f.h });
      if (best.y > f.y) nf.push({ x: f.x, y: f.y, w: f.w, h: best.y - f.y });
      if (best.y + best.h < f.y + f.h) nf.push({ x: f.x, y: best.y + best.h, w: f.w, h: f.y + f.h - best.y - best.h });
    }
    this.free = nf.filter((a, i) => !nf.some((b, j) => i !== j && a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h && (i > j || a.w * a.h < b.w * b.h)));
    this.used.push(best); return best;
  }
}
async function shipping(env, url) {
  const aid = url.searchParams.get('assembly'); const pcode = url.searchParams.get('project');
  if (!aid && !pcode) return bad('缺 project 或 assembly');
  const st = Object.fromEntries((await env.DB.prepare("SELECT k,v FROM settings WHERE k LIKE 'ship_%'").all()).results.map((r) => [r.k, r.v]));
  const km = +url.searchParams.get('km') || +st.ship_km || 1000, handling = +st.ship_handling || 0, scale = +st.ship_rate_scale || 1;
  const trucks = parse(st.ship_trucks, null) || TRUCKS;
  const rows = (await env.DB.prepare(`SELECT p.id,p.part_no,p.drawing_no,p.name,p.qty,p.unit_weight,p.kind,p.dim_l,p.dim_w,p.dim_h,p.model_ref FROM parts p JOIN projects pr ON pr.id=p.project_id WHERE ${aid ? 'p.assembly_id=?' : 'pr.code=?'} ORDER BY p.id`).bind(aid || pcode).all()).results;
  const missing = [], items = []; let stdW = 0, stdN = 0;
  for (const r of rows) {
    const w = r.unit_weight || 0;
    if (r.kind === 'standard') { stdW += w * r.qty; stdN += r.qty; continue; }
    if (r.kind === 'assembly') continue;                       // 总成由子件组成，装车按子件算（焊成整体发货的请把子件尺寸合并后再算）
    if (!r.dim_l) { missing.push(r.drawing_no || r.part_no); continue; }
    items.push({ part_no: r.part_no, name: r.name, drawing_no: r.drawing_no, model_ref: r.model_ref, n: r.qty, w, d: [r.dim_l, r.dim_w || r.dim_l, r.dim_h || r.dim_w || r.dim_l].sort((a, b) => b - a) });
  }
  if (stdN) items.push({ part_no: 'STD-BOX', name: `标准件/紧固件(装箱) ${stdN}件`, drawing_no: '', n: Math.max(1, Math.ceil(stdW / 40)), w: Math.min(40, stdW) || 10, d: [500, 400, 300] });
  if (!items.length) return J({ km, plans: [], missing, warnings: ['还没有零件外形尺寸，无法估算（后端识图会自动填，或在零件里补）'] });
  const big = trucks.reduce((m, T) => (T.L * T.W > m.L * m.W ? T : m), trucks[0]); const over = [];
  for (let i = items.length - 1; i >= 0; i--) { const [a, b, c] = items[i].d; if (!(a <= big.L && b <= big.W && c <= big.H) && !(a <= big.L && c <= big.W && b <= big.H)) over.push(items.splice(i, 1)[0]); }
  const DUN = 20;   // 每层垫木厚度 mm
  const plans = trucks.map((T) => {
    const stacks = [];
    for (const it of items) {
      const [a, b, c] = it.d; const per = Math.max(1, Math.min(8, Math.floor(T.H / (c + DUN)), it.w ? Math.floor((T.payload * 0.6) / it.w) || 1 : 8));
      const ns = Math.ceil(it.n / per), base = Math.floor(it.n / ns), extra = it.n % ns;
      for (let i = 0; i < ns; i++) { const k = base + (i < extra ? 1 : 0); stacks.push({ it, k, l: a, w: b, h: k * (c + DUN) - DUN, wt: k * it.w }); }
    }
    stacks.sort((x, y) => y.l * y.w - x.l * x.w || y.wt - x.wt);
    const bins = []; let infeasible = null;
    for (const s of stacks) {
      if (s.h > T.H) { infeasible = `${s.it.name} 叠后高 ${s.h}mm 超过车厢可装高度 ${T.H}mm`; break; }
      let placed = false;
      for (const b of bins) { if (b.weight + s.wt > T.payload) continue; const pos = b.bin.insert(s.l, s.w); if (pos) { b.weight += s.wt; b.stacks.push({ s, pos }); placed = true; break; } }
      if (!placed) {
        const b = { bin: new Bin(T.W, T.L), weight: 0, stacks: [] }; const pos = b.bin.insert(s.l, s.w);
        if (!pos || s.wt > T.payload) { infeasible = pos ? `${s.it.name} 一垛重 ${Math.round(s.wt)}kg 超载重` : `${s.it.name} 外形 ${s.l}×${s.w}mm 放不进车厢 ${T.L}×${T.W}mm`; break; }
        b.weight += s.wt; b.stacks.push({ s, pos }); bins.push(b);
      }
    }
    if (infeasible) return { type: T.name, feasible: false, reason: infeasible };
    const per = bins.map((b, i) => {
      const area = b.stacks.reduce((q, x) => q + x.pos.w * x.pos.h, 0); const over = b.stacks.some((x) => x.pos.h > 2550 && false);
      return { idx: i + 1, weight: Math.round(b.weight), util_weight: Math.round(100 * b.weight / T.payload), util_floor: Math.round(100 * area / (T.L * T.W)),
        stacks: b.stacks.map((x) => ({ part_no: x.s.it.part_no, name: x.s.it.name, drawing_no: x.s.it.drawing_no, model_ref: x.s.it.model_ref, count: x.s.k, x: x.pos.x, y: x.pos.y, l: x.pos.w, w: x.pos.h, h: x.s.h })) };
    });
    const base = Math.max(T.min, km * T.rate) * scale, each = Math.round(base + handling);
    return { type: T.name, feasible: true, n: bins.length, per_truck: per, cost_each: each, cost: each * bins.length, spec: { L: T.L, W: T.W, H: T.H, payload: T.payload }, total_weight: Math.round(bins.reduce((q, b) => q + b.weight, 0)) };
  });
  const ok = plans.filter((p) => p.feasible).sort((a, b) => a.cost - b.cost);
  const warnings = [];
  if (over.length) warnings.push(`有 ${over.length} 种零件超过最大车型（${big.name}）尺寸，需单独安排超限运输、不在上面车数里：` + over.map((x) => `${x.name}(${x.d.join('×')})×${x.n}`).slice(0, 6).join('、'));
  if (!ok.length) warnings.push('所有车型都装不下最大的零件，需要超长/超限运输方案，请人工询价：' + plans.map((p) => p.reason).filter(Boolean)[0]);
  if (missing.length) warnings.push(`有 ${missing.length} 种零件没有外形尺寸，未计入装车：${missing.slice(0, 6).join('、')}${missing.length > 6 ? '…' : ''}`);
  warnings.push(`运费按 ${km} 公里、行情单价估算（含每车装卸 ${handling} 元），不含超限手续费、保险、吊装；以承运方实际报价为准。`);
  return J({ km, handling, best: ok.length ? ok[0].type : null, plans: [...ok, ...plans.filter((p) => !p.feasible)], missing, warnings, ts: now() });
}

// ---------- 激光排版建议：把还没切的激光件按"材质+板厚"分组，用外形尺寸在整张板上排（矩形排样，仅作建议）----------
async function nesting(env, u, url) {
  const trade = url.searchParams.get('trade') || 'LASER';
  if (!(canSee(u) || parse(u.trades, []).includes(trade))) return bad('无权限', 403);
  const st = Object.fromEntries((await env.DB.prepare("SELECT k,v FROM settings WHERE k LIKE 'sheet_%'").all()).results.map((r) => [r.k, +r.v]));
  const SW = st.sheet_w || 1500, SL = st.sheet_l || 6000, GAP = st.sheet_gap || 10, EDGE = 10;
  const proj = url.searchParams.get('project');
  const rows = (await env.DB.prepare(`SELECT t.id task_id, t.qty_required-t.qty_done remain, p.part_no,p.drawing_no,p.name,p.material,p.thickness,COALESCE(p.blank_l,p.dim_l) dim_l,COALESCE(p.blank_w,p.dim_w) dim_w,pr.code pcode FROM tasks t JOIN parts p ON p.id=t.part_id JOIN projects pr ON pr.id=p.project_id WHERE t.trade=? AND t.qty_done<t.qty_required AND pr.status='active' ${proj ? 'AND pr.code=?' : ''} ORDER BY p.thickness, p.dim_l DESC`).bind(...(proj ? [trade, proj] : [trade])).all()).results;
  const groups = new Map(), missing = [];
  for (const r of rows) {
    if (!r.dim_l || !r.dim_w || !r.thickness) { missing.push(`${r.drawing_no || r.part_no} ${r.name}`); continue; }
    const m = String(r.material || ''); const key = `${/花纹/.test(m) ? '花纹钢板' : /铝/.test(m) ? '铝板' : '钢板'} ${(m.match(/Q\d{3}[A-Z]?|2A\d+|S\d{3}\w*/) || [''])[0]} t${r.thickness}`.replace(/\s+/g, ' ');
    const g = groups.get(key) || groups.set(key, []).get(key); for (let i = 0; i < r.remain; i++) g.push(r);
  }
  const out = [];
  for (const [key, items] of groups) {
    items.sort((a, b) => b.dim_l * b.dim_w - a.dim_l * a.dim_w); const sheets = [], over = [];
    for (const it of items) {
      const w = it.dim_l + GAP, h = it.dim_w + GAP;
      if (Math.max(w, h) > SL - 2 * EDGE || Math.min(w, h) > SW - 2 * EDGE) { over.push(`${it.drawing_no} ${it.name} ${it.dim_l}×${it.dim_w}`); continue; }
      let pos = null, sh = null;
      for (const s of sheets) { pos = s.bin.insert(w, h); if (pos) { sh = s; break; } }
      if (!pos) { sh = { bin: new Bin(SW - 2 * EDGE, SL - 2 * EDGE), parts: [] }; sheets.push(sh); pos = sh.bin.insert(w, h); }
      sh.parts.push({ x: pos.x + EDGE, y: pos.y + EDGE, l: pos.w - GAP, w: pos.h - GAP, name: it.name, drawing_no: it.drawing_no, project: it.pcode });
    }
    out.push({ key, count: items.length, over, sheets: sheets.map((s, i) => ({ idx: i + 1, util: Math.round(100 * s.parts.reduce((q, p) => q + p.l * p.w, 0) / (SW * SL)), used_len: Math.round(Math.max(...s.parts.map((p) => p.x + p.l))), parts: s.parts })) });
  }
  return J({ trade, sheet: { w: SW, l: SL, gap: GAP }, groups: out, missing, note: '按零件外形矩形排样的建议图，异形件实际套料可更省；整板规格在「设置」里改。' });
}

// ---------- 原材料/外购件库存（v2）：仓管录入、出入库记录；请购单按库存算缺口 ----------
let _stockReady = false;
async function ensureStock(env) {
  if (_stockReady) return;
  await env.DB.batch([
    env.DB.prepare("CREATE TABLE IF NOT EXISTS stock(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, grade TEXT DEFAULT '', spec TEXT DEFAULT '', L REAL DEFAULT 0, W REAL DEFAULT 0, qty REAL NOT NULL DEFAULT 0, unit TEXT DEFAULT '', loc TEXT DEFAULT '', safety REAL DEFAULT 0, note TEXT DEFAULT '', updated INTEGER, by TEXT)"),
    env.DB.prepare('CREATE TABLE IF NOT EXISTS stock_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, stock_id INTEGER, delta REAL, qty_after REAL, kind TEXT, note TEXT, project TEXT, by TEXT)'),
  ]);
  _stockReady = true;
}
const canStock = (u) => ['admin', 'manager', 'boss', 'tech', 'store', 'buyer'].includes(u.role) || parse(u.trades, []).includes('STORE');
async function stockApi(req, env, u, url, p, M) {
  await ensureStock(env); const who = u.name || u.username || '';
  if (p === '/api/stock' && M === 'GET') {
    const items = (await env.DB.prepare('SELECT * FROM stock ORDER BY type, grade, spec, L DESC').all()).results;
    const logs = (await env.DB.prepare('SELECT l.*, s.type, s.grade, s.spec, s.L, s.W, s.unit FROM stock_log l LEFT JOIN stock s ON s.id=l.stock_id ORDER BY l.id DESC LIMIT 300').all()).results;
    return J({ items, logs, can: canStock(u) });
  }
  if (!canStock(u)) return bad('没有库存权限', 403);
  const T = ['plate', 'profile', 'bar', 'item'];
  const clean = (b) => ({ type: T.includes(b.type) ? b.type : 'item', grade: String(b.grade || '').trim().slice(0, 40), spec: String(b.spec || '').trim().slice(0, 80), L: +b.L || 0, W: +b.W || 0, qty: +b.qty || 0, unit: String(b.unit || '').slice(0, 8), loc: String(b.loc || '').slice(0, 40), safety: +b.safety || 0, note: String(b.note || '').slice(0, 200) });
  async function upsert(b) {
    const c = clean(b);
    if (b.id) {
      const old = await env.DB.prepare('SELECT * FROM stock WHERE id=?').bind(+b.id).first(); if (!old) return null;
      await env.DB.prepare('UPDATE stock SET type=?,grade=?,spec=?,L=?,W=?,qty=?,unit=?,loc=?,safety=?,note=?,updated=?,by=? WHERE id=?').bind(c.type, c.grade, c.spec, c.L, c.W, c.qty, c.unit, c.loc, c.safety, c.note, now(), who, +b.id).run();
      if (c.qty !== old.qty) await env.DB.prepare('INSERT INTO stock_log(ts,stock_id,delta,qty_after,kind,note,project,by) VALUES(?,?,?,?,?,?,?,?)').bind(now(), +b.id, c.qty - old.qty, c.qty, 'check', b.log_note || '盘点/修改', '', who).run();
      return +b.id;
    }
    const r = await env.DB.prepare('INSERT INTO stock(type,grade,spec,L,W,qty,unit,loc,safety,note,updated,by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)').bind(c.type, c.grade, c.spec, c.L, c.W, c.qty, c.unit, c.loc, c.safety, c.note, now(), who).run();
    const id = r.meta.last_row_id; if (c.qty) await env.DB.prepare('INSERT INTO stock_log(ts,stock_id,delta,qty_after,kind,note,project,by) VALUES(?,?,?,?,?,?,?,?)').bind(now(), id, c.qty, c.qty, 'in', '建档入库', '', who).run();
    return id;
  }
  if (p === '/api/stock' && M === 'POST') { const id = await upsert(await req.json()); return id ? J({ ok: true, id }) : bad('没有这条库存', 404); }
  if (p === '/api/stock/batch' && M === 'POST') { const b = await req.json(); const ids = []; for (const it of (b.items || []).slice(0, 500)) ids.push(await upsert(it)); await audit(env, u, 'stock_batch', { n: ids.length }); return J({ ok: true, ids }); }
  if (p === '/api/stock/move' && M === 'POST') {
    const b = await req.json(); const s = await env.DB.prepare('SELECT * FROM stock WHERE id=?').bind(+b.id).first(); if (!s) return bad('没有这条库存', 404);
    const d = (b.kind === 'out' ? -1 : 1) * Math.abs(+b.qty || 0); if (!d) return bad('数量不对');
    if (s.qty + d < 0) return bad('出库数量超过库存');
    await env.DB.prepare('UPDATE stock SET qty=?, updated=?, by=? WHERE id=?').bind(s.qty + d, now(), who, s.id).run();
    await env.DB.prepare('INSERT INTO stock_log(ts,stock_id,delta,qty_after,kind,note,project,by) VALUES(?,?,?,?,?,?,?,?)').bind(now(), s.id, d, s.qty + d, b.kind === 'out' ? 'out' : 'in', String(b.note || '').slice(0, 200), String(b.project || '').slice(0, 20), who).run();
    return J({ ok: true, qty: s.qty + d });
  }
  if (p === '/api/stock' && M === 'DELETE') { if (!['admin', 'manager'].includes(u.role)) return bad('无权限', 403); const id = +url.searchParams.get('id'); await env.DB.batch([env.DB.prepare('DELETE FROM stock WHERE id=?').bind(id), env.DB.prepare('DELETE FROM stock_log WHERE stock_id=?').bind(id)]); await audit(env, u, 'stock_del', { id }); return J({ ok: true }); }
  return bad('没有这个接口', 404);
}

// ---------- 问题清单(v2)：静态问题列表 d/<项目>/issues.json + 这里存处理状态和设计师新增的问题 ----------
// 检验气泡单独存档。每次保存追加一版，原 PDF、BOM、生产和报工数据均不改写。
const inspectionSchema = `CREATE TABLE IF NOT EXISTS inspection_sheets (
  code TEXT NOT NULL, part TEXT NOT NULL, file TEXT NOT NULL, digest TEXT NOT NULL,
  batch TEXT NOT NULL, revision INTEGER NOT NULL, updated INTEGER NOT NULL,
  editor INTEGER NOT NULL, sheet TEXT NOT NULL,
  PRIMARY KEY(code,part,file,digest,batch,revision)
)`;
async function drawingDigest(bytes) {
  const hash = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('');
}
function validInspection(s) {
  const str = (v,n) => typeof v === 'string' && v.length <= n && !v.includes('\0');
  if (!s || !str(s.inspector,50) || !str(s.date,10) || (s.date && !/^\d{4}-\d\d-\d\d$/.test(s.date))
    || !Number.isSafeInteger(s.next) || s.next < 1 || !Array.isArray(s.items) || s.items.length > 500) return false;
  const used = new Set();
  for (const r of s.items) {
    if (!r || !Number.isSafeInteger(r.no) || r.no < 1 || r.no >= s.next || used.has(r.no)
      || !Number.isSafeInteger(r.page) || r.page < 1 || r.page > 10000
      || ![r.x,r.y,r.bx,r.by].every(v => Number.isFinite(v) && v >= 0 && v <= 1)
      || !str(r.name,80) || !str(r.tool,60) || !str(r.note,250) || !str(r.requirement,150)
      || !['尺寸','符合性'].includes(r.type) || !['mm','°','μm'].includes(r.unit)
      || !['','合格','不合格'].includes(r.manual)
      || ![r.nominal,r.upper,r.lower,r.actual].every(v => str(v,24) && (!v || /^[+-]?(?:\d{1,12}(?:\.\d{0,6})?|\.\d{1,6})$/.test(v)))) return false;
    used.add(r.no);
  }
  return true;
}
async function inspectionApi(req,env,u,url,M) {
  const editable = !u.lan && !u.sso && ['admin','tech','manager','qc'].includes(u.role) && can(u,'issues') && can(u,'view_drawing');
  if (!canSee(u) && !can(u,'view_drawing')) return bad('没有查看检验表的权限',403);
  if (M !== 'GET' && (M !== 'POST' || !editable)) return bad('没有编辑检验表的权限',403);
  const q = url.searchParams;
  const code = q.get('code') || '', part = q.get('part'), file = q.get('file') || '', digest = q.get('digest') || '';
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(code) || part === null || part.length > 80 || !/^(?:\d+(?:\.\d+)*)?$/.test(part)
      || file.length > 380 || !['prod/'+code+'/', 'drawing/'+code+'/'].some(prefix => file.startsWith(prefix))
      || !/\.pdf$/i.test(file) || /[\\\0]|\.\./.test(file) || !/^[a-f0-9]{64}$/.test(digest)) return bad('图纸信息不完整');
  const db = env.DB, key = [code,part,file,digest];
  if (M === 'GET') {
    const exists = await db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inspection_sheets'").first();
    if (!exists) return J({ editable, batches:[], prior:false, record:null });
    const batches = (await db.prepare(`SELECT batch,MAX(revision) AS revision,MAX(updated) AS updated FROM inspection_sheets
      WHERE code=? AND part=? AND file=? AND digest=? GROUP BY batch ORDER BY updated DESC,batch`).bind(...key).all()).results;
    const prior = !!(await db.prepare('SELECT 1 FROM inspection_sheets WHERE code=? AND part=? AND file=? AND digest<>? LIMIT 1').bind(...key).first());
    const batch = q.get('batch') || batches[0]?.batch;
    const row = batch && await db.prepare(`SELECT sheet,revision,updated,batch FROM inspection_sheets
      WHERE code=? AND part=? AND file=? AND digest=? AND batch=? ORDER BY revision DESC LIMIT 1`).bind(...key,batch).first();
    return J({ editable, batches, prior, record:row ? {...row, sheet:JSON.parse(row.sheet)} : null });
  }
  if (!/^application\/json\b/i.test(req.headers.get('Content-Type') || '')) return bad('检验表格式不正确',415);
  if (Number(req.headers.get('content-length')) > 800000) return bad('检验表过大',413);
  const body = await req.json().catch(()=>null);
  if (!body || typeof body.batch !== 'string' || !body.batch.trim() || body.batch !== body.batch.trim() || body.batch.length > 60
    || !Number.isSafeInteger(body.revision) || body.revision < 0 || !validInspection(body.sheet)) return bad('请检查批次、气泡位置与检验数据');
  const sheet = JSON.stringify(body.sheet);
  if (enc.encode(sheet).length > 750000) return bad('检验表过大',413);
  const src = await env.FILES.get(file);
  if (!src || await drawingDigest(await src.arrayBuffer()) !== digest) return bad('项目图纸已换版或停用，请先导出当前记录，再刷新核对',409);
  await db.prepare(inspectionSchema).run();
  const stamp = Date.now();
  // 读版本与追加写在同一条 SQL，避免两台电脑相互覆盖。
  const changed = await db.prepare(`INSERT OR IGNORE INTO inspection_sheets(code,part,file,digest,batch,revision,updated,editor,sheet)
    SELECT ?,?,?,?,?,?,?,?,? WHERE COALESCE((SELECT MAX(revision) FROM inspection_sheets
      WHERE code=? AND part=? AND file=? AND digest=? AND batch=?),0)=?`)
    .bind(...key,body.batch,body.revision+1,stamp,u.id,sheet,...key,body.batch,body.revision).run();
  if (!changed.meta.changes) return bad('该批次已有更新，请先导出当前记录，再刷新核对',409);
  return J({revision:body.revision+1,updated:stamp});
}

// 问题清单的回复窗口。回话的必须是认得出来的人：公司邮箱登录的，或者系统账号
async function issueTalk(req, env, u, url, p, M) {
  if (!canSee(u)) return bad('无权限', 403);
  const ag = async (path, init) => {
    let r; try { r = await fetch('http://127.0.0.1:8792/issue/' + path, init); }
    catch (e) { return bad('AI 服务没有启动，回复暂时存不了，请找管理员', 503); }
    return new Response(r.body, { status: r.status, headers: { 'content-type': r.headers.get('content-type') || 'application/json; charset=utf-8', 'cache-control': 'no-store' } });
  };
  const okCode = (c) => /^[A-Za-z0-9_-]{1,24}$/.test(c || ''), sub = p.slice('/api/issue-talk'.length), c = url.searchParams.get('code');
  if (M === 'GET') {
    if (!okCode(c)) return bad('项目代号不对');
    if (!sub) return ag('talk?code=' + c);
    if (sub === '/audio') return ag('audio?code=' + c + '&f=' + encodeURIComponent(url.searchParams.get('f') || ''));
    if (sub === '/log') return isAdmin(u) ? ag('log?code=' + c) : bad('回复档案只有管理员能看', 403);
    return bad('没有这个接口', 404);
  }
  if (M !== 'POST') return bad('没有这个接口', 404);
  if (u.lan) return bad('要回复，请用公司邮箱登录', 403);
  const who = u.name || '', email = u.email || u.username || '', type = req.headers.get('content-type') || '';
  if (!who) return bad('先填你的名字', 403);
  if (sub === '/voice') {
    if (!okCode(c) || !type.startsWith('audio/wav')) return bad('录音格式不对', 415);
    const b = await req.arrayBuffer(); if (b.byteLength > 6e6) return bad('录音太长，两分钟以内', 413);
    return ag('voice?code=' + c, { method: 'POST', headers: { 'content-type': 'audio/wav' }, body: b });
  }
  if (sub || !type.startsWith('application/json')) return bad('格式不对', 415);
  const b = await req.json().catch(() => null);
  if (!b || !okCode(b.code) || !/^[A-Za-z0-9_.-]{1,60}$/.test(String(b.id || '')) || !['say', 'submit', 'approve', 'cancel'].includes(b.act)) return bad('内容不对');
  if (b.act === 'approve' && !isAdmin(u)) return bad('只有管理员能批准', 403);
  const m = /^c(\d+)$/.exec(b.id); const custom = m ? await env.DB.prepare('SELECT path,title,text FROM issue_custom WHERE id=? AND code=?').bind(+m[1], b.code).first() : null;
  if (m && !custom) return bad('这条问题已经不在清单里了');
  return ag(b.act, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ code: b.code, id: String(b.id), who, email, boss: isAdmin(u), text: String(b.text || '').slice(0, 2000), audio: String(b.audio || '').slice(0, 60), force: !!b.force, custom }) });
}

// ---------- 公司邮箱登录（Cloudflare Access）：验过签名才认邮箱，名字第一次自己填，之后只有管理员能改 ----------
let _acc = null, _accReady = false;
const b64u = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
async function accessEmail(req, env) {
  const t = req.headers.get('cf-access-jwt-assertion'); if (!t) return '';
  const team = await setting(env, 'access_team', ''), aud = await setting(env, 'access_aud', ''); if (!team || !aud) return '';
  try {
    const [h, b, s] = t.split('.'), head = JSON.parse(new TextDecoder().decode(b64u(h))), body = JSON.parse(new TextDecoder().decode(b64u(b)));
    if (head.alg !== 'RS256' || body.iss !== team || ![].concat(body.aud).includes(aud) || !(body.exp > now()) || (body.nbf && body.nbf > now() + 60) || !body.email) return '';
    const load = async () => { _acc = { t: now(), k: (await (await fetch(team + '/cdn-cgi/access/certs')).json()).keys || [] }; };
    if (!_acc || now() - _acc.t > 21600) await load().catch((e) => { if (!_acc) throw e; });
    if (!_acc.k.some((x) => x.kid === head.kid) && now() - _acc.t > 60) await load();
    const jwk = _acc.k.find((x) => x.kid === head.kid); if (!jwk) return '';
    const key = await crypto.subtle.importKey('jwk', { kty: jwk.kty, n: jwk.n, e: jwk.e, alg: 'RS256', ext: true }, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
    return await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, b64u(s), new TextEncoder().encode(h + '.' + b)) ? String(body.email).toLowerCase() : '';
  } catch (e) { return ''; }
}
async function accessTable(env) { if (!_accReady) { await env.DB.prepare('CREATE TABLE IF NOT EXISTS access_users(email TEXT PRIMARY KEY, name TEXT, created INTEGER, by TEXT)').run(); _accReady = true; } }
async function accessUser(req, env) {
  const email = await accessEmail(req, env); if (!email) return null;
  // 管理员给这个邮箱开过系统账号：验证码已证明邮箱是本人的，直接用账号的权限；停用的按访客处理。
  // 管理员账号默认仍要输密码，只有系统设置 access_admins 里点名的邮箱例外，写法：邮箱=账号，多个用逗号隔开
  const named = new Map((await setting(env, 'access_admins', '')).toLowerCase().split(/[,，\s]+/).map((x) => x.split('=')).filter((x) => x.length === 2 && x[0] && x[1]));
  const own = await env.DB.prepare('SELECT * FROM users WHERE lower(username)=?').bind(named.get(email) || email).first();
  if (own && !own.active) return null;
  if (own && (own.role !== 'admin' || named.has(email))) {
    if (now() - (own.last_login || 0) > 3600) { await env.DB.prepare('UPDATE users SET last_login=? WHERE id=?').bind(now(), own.id).run(); await audit(env, own, 'access_login', email); }
    return { ...own, email, access: 1 };
  }
  await accessTable(env); const r = await env.DB.prepare('SELECT name FROM access_users WHERE email=?').bind(email).first();
  return { id: 0, username: email, email, name: (r && r.name) || '', role: 'screen', trades: '[]', active: 1, sso: 1 };
}
async function accessName(req, env, u) {
  const b = await req.json().catch(() => ({})), name = String(b.name || '').replace(/[\s<>"'`&]/g, '').slice(0, 12), email = isAdmin(u) ? String(b.email || '').toLowerCase() : u.email;
  if (!u.sso && !isAdmin(u)) return bad('请用公司邮箱登录', 403);
  if (!email || name.length < 2) return bad('写真实姓名，至少两个字');
  await accessTable(env); const old = await env.DB.prepare('SELECT name FROM access_users WHERE email=?').bind(email).first();
  if (old && !isAdmin(u)) return bad('名字已经登记过，要改请找管理员', 409);
  await env.DB.prepare('INSERT INTO access_users(email,name,created,by) VALUES(?,?,?,?) ON CONFLICT(email) DO UPDATE SET name=excluded.name, by=excluded.by').bind(email, name, now(), u.username || '').run();
  await audit(env, u, 'access_name', { email, name, old: old ? old.name : '' }); return J({ ok: true, name });
}

let _issReady = false;
async function issuesApi(req, env, u, url, p, M) {
  if (!_issReady) { await env.DB.batch([env.DB.prepare('CREATE TABLE IF NOT EXISTS issue_state(code TEXT, id TEXT, status TEXT, note TEXT, by TEXT, ts INTEGER, PRIMARY KEY(code,id))'), env.DB.prepare('CREATE TABLE IF NOT EXISTS issue_custom(id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, path TEXT, no TEXT, title TEXT, text TEXT, by TEXT, ts INTEGER)')]); _issReady = true; }
  const code = url.searchParams.get('code') || ''; const who = u.name || u.username || '';
  if (M === 'GET') {
    const st = (await env.DB.prepare('SELECT * FROM issue_state WHERE code=?').bind(code).all()).results;
    const cu = (await env.DB.prepare('SELECT * FROM issue_custom WHERE code=? ORDER BY id').bind(code).all()).results;
    return J({ state: Object.fromEntries(st.map((x) => [x.id, x])), custom: cu });
  }
  if (u.role === 'worker' || u.role === 'screen') return bad('无权限', 403);
  const b = await req.json();
  if (p === '/api/issues' && M === 'POST') {
    const status = b.status === 'open' ? 'open' : 'done';
    await env.DB.prepare('INSERT INTO issue_state(code,id,status,note,by,ts) VALUES(?,?,?,?,?,?) ON CONFLICT(code,id) DO UPDATE SET status=excluded.status, note=excluded.note, by=excluded.by, ts=excluded.ts').bind(b.code, String(b.id).slice(0, 40), status, String(b.note || '').slice(0, 500), who, now()).run();
    return J({ ok: true, by: who, ts: now() });
  }
  if (p === '/api/issues/add' && M === 'POST') {
    const r = await env.DB.prepare('INSERT INTO issue_custom(code,path,no,title,text,by,ts) VALUES(?,?,?,?,?,?,?)').bind(b.code, String(b.path || '').slice(0, 60), String(b.no || '').slice(0, 40), String(b.title || '').slice(0, 120), String(b.text || '').slice(0, 1000), who, now()).run();
    return J({ ok: true, id: r.meta.last_row_id });
  }
  return bad('没有这个接口', 404);
}

// ---------- 加工设备（铭牌拍照导入；工艺/能力检查用）----------
let _equipReady = false;
async function equipApi(req, env, u, url, p, M) {
  if (!_equipReady) { await env.DB.prepare("CREATE TABLE IF NOT EXISTS equipment(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, name TEXT DEFAULT '', brand TEXT DEFAULT '', model TEXT DEFAULT '', params TEXT DEFAULT '{}', qty INTEGER DEFAULT 1, note TEXT DEFAULT '', ocr TEXT DEFAULT '', updated INTEGER, by TEXT)").run(); _equipReady = true; }
  const can = ['admin', 'manager', 'tech'].includes(u.role);
  if (M === 'GET') { const r = (await env.DB.prepare('SELECT * FROM equipment ORDER BY kind, id').all()).results.map((x) => ({ ...x, params: parse(x.params, {}) })); return J({ items: r, can }); }
  if (!can) return bad('只有技术员/管理员能改设备', 403);
  if (M === 'DELETE') { await env.DB.prepare('DELETE FROM equipment WHERE id=?').bind(+url.searchParams.get('id')).run(); return J({ ok: true }); }
  const b = await req.json(); const who = u.name || u.username || '';
  const v = [String(b.kind || 'OTHER').slice(0, 12), String(b.name || '').slice(0, 60), String(b.brand || '').slice(0, 40), String(b.model || '').slice(0, 60), JSON.stringify(b.params || {}).slice(0, 2000), +b.qty || 1, String(b.note || '').slice(0, 200), String(b.ocr || '').slice(0, 2000), now(), who];
  if (b.id) { await env.DB.prepare('UPDATE equipment SET kind=?,name=?,brand=?,model=?,params=?,qty=?,note=?,ocr=?,updated=?,by=? WHERE id=?').bind(...v, +b.id).run(); return J({ ok: true, id: +b.id }); }
  const r = await env.DB.prepare('INSERT INTO equipment(kind,name,brand,model,params,qty,note,ocr,updated,by) VALUES(?,?,?,?,?,?,?,?,?,?)').bind(...v).run(); return J({ ok: true, id: r.meta.last_row_id });
}

// Private model publisher. The independent reader only has the verification key.
async function modelPublisher(req, env, user) {
  const no = (s,status=403)=>J({error:s},status,{'Cache-Control':'no-store'});
  const target = 'https://model.yamaxun.ccwu.cc';
  const incoming = new URL(req.url);
  if (user.role !== 'admin' || user.lan || req.method !== 'POST') return no('请在生产系统使用管理员身份分享');
  if (req.headers.get('Origin') !== incoming.origin || req.headers.get('X-Model-View') !== '1'
      || (req.headers.get('Sec-Fetch-Site')||'same-origin')!=='same-origin'
      || !['127.0.0.1','localhost','[::1]'].includes(incoming.hostname) && incoming.protocol!=='https:' && !req.headers.has('cookie')) return no('请在本机或已登录的生产系统内分享');
  const identity = incoming.pathname === '/api/model-share/identity';
  if (!identity && (req.headers.get('Content-Type')!=='application/octet-stream' || !/^[1-9]\d{0,7}$/.test(req.headers.get('Content-Length')||'') || Number(req.headers.get('Content-Length'))>4194304)) return no('模型分段过大',413);
  try {
    const c = crypto.subtle;
    const getKey=()=>env.DB.prepare('SELECT priv,pub FROM view_signer WHERE id=1').first();
    if (identity) {
      await env.DB.prepare('CREATE TABLE IF NOT EXISTS view_signer(id INTEGER PRIMARY KEY, priv TEXT NOT NULL, pub TEXT NOT NULL)').run();
      if (!(await getKey())) {
        const k = await c.generateKey({name:'ECDSA',namedCurve:'P-256'},true,['sign','verify']);
        await env.DB.prepare('INSERT OR IGNORE INTO view_signer(id,priv,pub) VALUES(1,?,?)').bind(b64(await c.exportKey('pkcs8',k.privateKey)),b64(await c.exportKey('spki',k.publicKey))).run();
      }
      return J({pub:(await getKey()).pub},200,{'Cache-Control':'no-store'});
    }
    const config=await getKey();
    if(!config)return no('尚未设置分享签名',503);
    const key=await c.importKey('pkcs8',unb64(config.priv),{name:'ECDSA',namedCurve:'P-256'},false,['sign']);
    const bytes=await req.arrayBuffer();
    if (!bytes.byteLength||bytes.byteLength>4194304) return no('模型为空或分段过大',413);
    const token=crypto.getRandomValues(new Uint8Array(32)),iv=crypto.getRandomValues(new Uint8Array(12));
    const cipher=await c.importKey('raw',token,'AES-GCM',false,['encrypt']);
    const encData=await c.encrypt({name:'AES-GCM',iv},cipher,bytes);
    const body=new Uint8Array(12+encData.byteLength);body.set(iv);body.set(new Uint8Array(encData),12);
    const hex=async buf=>[...new Uint8Array(await c.digest('SHA-256',buf))].map(v=>v.toString(16).padStart(2,'0')).join('');
    const id=await hex(token), tick=String(Date.now()/1000|0);
    const payload=new TextEncoder().encode(['model-v1',id,tick,await hex(body)].join('\n'));
    const sig=b64(await c.sign({name:'ECDSA',hash:'SHA-256'},key,payload));
    const result=await fetch(target+'/blob/'+id,{method:'PUT',redirect:'manual',headers:{'X-View-Time':tick,'X-View-Sig':sig,'Content-Type':'application/octet-stream'},body});
    if (result.status!==201 || result.headers.get('X-View-Id')!==id) return no('分享服务暂时不可用（'+result.status+'）',502);
    return J({key:b64(token).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,''),exp:Number(tick)+604800},200,{'Cache-Control':'no-store'});
  } catch (_) {return no('无法连接独立分享服务，请稍后重试',502);}
}

