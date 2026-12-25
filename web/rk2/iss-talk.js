/* 问题清单的回复窗口：直接回话，AI 帮着问清楚，提交后自动派去修改 */
(() => {
  // 登录跳转会丢掉 # 后面的位置，用 ?go= 带过来再还原
  const go = new URLSearchParams(location.search).get('go'); if (go && /^[\w/.-]{1,80}$/.test(go)) { history.replaceState(null, '', '/#/' + go); dispatchEvent(new HashChangeEvent('hashchange')); }
  const esc = (v) => RKU.esc(v == null ? '' : String(v));
  const S = { '': '等回复', talk: '沟通中', approve: '等负责人批准', queued: '已提交，今晚 9 点统一修改', working: '正在修改', done: '已改好', fail: '没改成' };
  const mem = {}, draft = {}, busy = {}; let me = null, timer = 0, view = null;
  const key = (c, id) => c + '/' + id;
  const snd = {}; let rec = null;
  async function user() { if (!me) me = fetch('/api/me').then((r) => r.json()).then((j) => ({ ...(j.user || {}), site: String(j.site || '').replace(/\/+$/, '') })).catch(() => ({})); return me; }
  async function load(code) {
    const r = await fetch('/api/issue-talk?code=' + encodeURIComponent(code), { cache: 'no-store' });
    if (!r.ok) throw new Error('读不到回复记录');
    return (mem[code] = await r.json());
  }
  async function post(body) {
    const r = await fetch('/api/issue-talk', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({ error: '服务没有回应' }));
    if (!r.ok && !j.error) j.error = '没有保存，稍后再试';
    return j;
  }
  const when = (t) => t ? new Date(t * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
  function html(code, id, u) {
    const r = (mem[code] || {})[id] || { talk: [], state: '' }, k = key(code, id), wait = busy[k], locked = ['queued', 'working', 'approve'].includes(r.state), s = r.sum;
    const said = r.talk.some((m) => !m.ai), can = u.id || (u.sso && u.name), on = rec && rec.k === k, mine = u.email && u.email === r.email;
    return `<div class="tkh"><b>回复</b><span class="tks s-${r.state || 'none'}">${S[r.state || '']}</span>${r.by && r.state !== 'talk' ? `<i>${esc(r.by)} ${when(r.sent)} 提交</i>` : ''}</div>
      ${r.talk.length ? `<div class="tkl">${r.talk.map((m) => `<div class="tkm ${m.ai ? 'ai' : 'hu'}"><i>${m.ai ? 'AI' : esc(m.who)}　${when(m.ts)}${m.audio ? `　<button class="tkp" data-t="play" data-f="${esc(m.audio)}">听原声</button>` : ''}</i><p>${esc(m.text)}</p></div>`).join('')}${wait === 1 ? '<div class="tkm ai"><i>AI</i><p class="dots">正在看图</p></div>' : ''}</div>` : ''}
      ${s && s.decision ? `<div class="tkd ${s.ready ? 'ok' : ''}"><b>${s.ready ? '整理好的结论，请核对' : '目前定下来的'}</b><p>${esc(s.decision)}</p>${s.changes.length ? `<ul>${s.changes.map((c) => `<li>件 ${esc(c.part)}　${esc(c.what)}　→　<strong>${esc(c.to)}</strong></li>`).join('')}</ul>` : ''}${s.missing ? `<p class="tkx">还缺：${esc(s.missing)}</p>` : ''}</div>` : ''}
      ${r.result ? `<div class="tkr ${r.state === 'done' ? 'ok' : 'no'}"><b>${r.state === 'done' ? '已改好' : r.state === 'fail' ? '没改成' : '说明'}</b><p>${esc(r.result)}</p></div>` : ''}
      ${locked ? `<div class="tkw">${r.state === 'approve' ? '这个项目已经下发过，要管理员批准才会改。' : r.state === 'queued' ? '每晚 9 点把当天提交的一起改。改之前可以撤回重说。' : '改完会在这里写明改了什么。'}${u.role === 'admin' && r.state === 'approve' ? '<button class="btn sm" data-t="approve">批准修改</button>' : ''}${u.role === 'admin' || (mine && r.state !== 'working') ? '<button class="btn sm ghost" data-t="cancel">撤回</button>' : ''}</div>`
        : u.sso && !u.name ? `<div class="tkg"><b>第一次回复，先填你的名字</b><span>${esc(u.email)}，以后你的回复都自动署这个名</span><div class="tkb"><input class="tkn" maxlength="12" placeholder="真实姓名" autocomplete="name"><button class="btn sm" data-t="name">保存</button></div></div>`
        : !can ? `<div class="tkg"><b>要回复，请先登录</b><span>${u.site ? '输入企业邮箱，收到验证码就能进，回复会自动署你的名字' : '点右上角“登录”，回复会自动署你的名字'}</span>${u.site ? `<div class="tkb"><a class="btn sm" href="${u.site}/?go=iss/${encodeURIComponent(code)}">用公司邮箱登录</a></div>` : ''}</div>`
        : `<div class="tki"><textarea rows="2" maxlength="2000" placeholder="${said ? '接着说…' : '在这里直接回复，比如：行，就按这个做'}" ${wait || on ? 'disabled' : ''}>${esc(draft[k] || '')}</textarea>
        ${snd[k] ? `<div class="tkv">带了一段录音，文字可以先改再发 <button class="tkp" data-t="play" data-f="${esc(snd[k])}">听一下</button> <button class="tkp" data-t="drop">去掉录音</button></div>` : ''}
        <div class="tkb"><button class="btn sm ghost tkmic ${on ? 'on' : ''}" data-t="mic" ${wait || (rec && !on) ? 'disabled' : ''}>${on ? '说完了 <em>0:00</em>' : '语音'}</button>${u.name ? `<i class="tkme">${esc(u.name)}</i>` : ''}<span class="grow"></span><button class="btn sm ghost" data-t="say" ${wait || on ? 'disabled' : ''}>发送</button><button class="btn sm" data-t="submit" ${said && !wait && !on && r.state !== 'done' ? '' : 'disabled'}>提交</button></div></div>`}
      <div class="tke" role="alert"></div>`;
  }
  async function paint(el, code, id, keep) {
    const u = await user(), had = el.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA';
    if (keep && el.contains(document.activeElement)) return;
    el.innerHTML = html(code, id, u);
    const l = el.querySelector('.tkl'); if (l) l.scrollTop = l.scrollHeight;
    if (had) { const t = el.querySelector('textarea'); if (t && !t.disabled) { t.focus(); t.selectionStart = t.value.length; } }
  }
  function err(el, t) { const e = el.querySelector('.tke'); if (e) e.textContent = t || ''; }
  // ---------- 语音：浏览器里转成 16k 单声道，传给本机识别 ----------
  async function toWav(blob) {
    const AC = window.AudioContext || window.webkitAudioContext, ac = new AC();
    try {
      const a = await ac.decodeAudioData(await blob.arrayBuffer()), n = Math.ceil(a.duration * 16000), oc = new OfflineAudioContext(1, Math.max(1, n), 16000), src = oc.createBufferSource();
      src.buffer = a; src.connect(oc.destination); src.start(); const f = (await oc.startRendering()).getChannelData(0), b = new DataView(new ArrayBuffer(44 + f.length * 2)), w = (o, t) => [...t].forEach((c, q) => b.setUint8(o + q, c.charCodeAt(0)));
      w(0, 'RIFF'); b.setUint32(4, 36 + f.length * 2, true); w(8, 'WAVEfmt '); b.setUint32(16, 16, true); b.setUint16(20, 1, true); b.setUint16(22, 1, true); b.setUint32(24, 16000, true); b.setUint32(28, 32000, true); b.setUint16(32, 2, true); b.setUint16(34, 16, true); w(36, 'data'); b.setUint32(40, f.length * 2, true);
      for (let q = 0; q < f.length; q++) b.setInt16(44 + q * 2, Math.max(-1, Math.min(1, f[q])) * 32767, true);
      return new Blob([b.buffer], { type: 'audio/wav' });
    } finally { ac.close(); }
  }
  async function heard(el, code, id, blob) {
    const k = key(code, id); busy[k] = 2; draft[k] = (el.querySelector('textarea') || {}).value || draft[k] || ''; await paint(el, code, id); err(el, '正在转成文字…'); let j;
    try {
      const r = await fetch('/api/issue-talk/voice?code=' + encodeURIComponent(code), { method: 'POST', headers: { 'content-type': 'audio/wav' }, body: await toWav(blob) }); j = await r.json();
    } catch (e) { j = { error: '录音没传上去，再试一次或者直接打字' }; }
    busy[k] = 0; if (j.audio) snd[k] = j.audio;
    if (j.text) draft[k] = (draft[k] ? draft[k].replace(/\s+$/, '') + ' ' : '') + j.text;
    await paint(el, code, id); err(el, j.error || j.warn || ''); const t = el.querySelector('textarea'); if (t) { t.focus(); t.dispatchEvent(new Event('input', { bubbles: true })); }
  }
  function pick(el, code, id) {                          // 浏览器不给开麦克风时，改用手机自带录音
    const f = document.createElement('input'); f.type = 'file'; f.accept = 'audio/*'; f.setAttribute('capture', 'microphone'); f.onchange = () => f.files[0] && heard(el, code, id, f.files[0]); f.click();
  }
  async function mic(el, code, id) {
    const k = key(code, id); if (rec) { if (rec.k === k) rec.stop(); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) return pick(el, code, id);
    let st; try { st = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true, echoCancellation: false } }); }
    catch (e) { err(el, e.name === 'NotAllowedError' ? '浏览器没有允许用麦克风。在地址栏旁边允许后再点一次，或者直接打字' : '没找到麦克风，直接打字吧'); return; }
    draft[k] = (el.querySelector('textarea') || {}).value || draft[k] || '';
    const m = new MediaRecorder(st), parts = [], t0 = Date.now(); m.ondataavailable = (e) => e.data.size && parts.push(e.data);
    const tick = setInterval(() => { const q = Math.floor((Date.now() - t0) / 1000), x = el.querySelector('.tkmic em'); if (x) x.textContent = Math.floor(q / 60) + ':' + String(q % 60).padStart(2, '0'); if (q >= 110) rec.stop(); }, 300);
    rec = { k, stop: () => m.state !== 'inactive' && m.stop() };
    m.onstop = () => { clearInterval(tick); st.getTracks().forEach((x) => x.stop()); rec = null; heard(el, code, id, new Blob(parts, { type: m.mimeType })); };
    m.start(); await paint(el, code, id);
  }
  let player = null;
  function play(code, f) { if (player) player.pause(); player = new Audio('/api/issue-talk/audio?code=' + encodeURIComponent(code) + '&f=' + encodeURIComponent(f)); player.play().catch(() => alert('这段录音放不出来')); }
  async function act(el, code, id, a, b) {
    const k = key(code, id), t = el.querySelector('textarea'), who = '', text = t ? t.value.trim() : '';
    if (a === 'play') return play(code, b.dataset.f);
    if (a === 'mic') return mic(el, code, id);
    if (a === 'drop') { snd[k] = ''; draft[k] = t.value; return paint(el, code, id); }
    if (a === 'name') {
      const n = el.querySelector('.tkn').value.trim(); if (n.length < 2) return err(el, '写真实姓名，至少两个字');
      const r = await fetch('/api/access-name', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ name: n }) }), j = await r.json().catch(() => ({})); if (!r.ok) return err(el, j.error || '没存上，再试一次');
      me = null; view.root.querySelectorAll('.tk').forEach((x) => paint(x, code, x.dataset.id)); return;
    }
    if (a === 'say' && !text) { err(el, snd[k] ? '录音没转成文字，打几个字说明一下再发' : '先写几个字再发'); t.focus(); return; }
    if (busy[k]) return;
    if (a === 'say' || (a === 'submit' && text)) {
      busy[k] = 1; const m = (mem[code] = mem[code] || {}), r = (m[id] = m[id] || { talk: [], state: '' });
      const au = snd[k] || ''; r.talk.push({ who: (await user()).name || '', text, audio: au, ts: Date.now() / 1000 }); r.sum = null; draft[k] = ''; await paint(el, code, id);
      const j = await post({ act: 'say', code, id, text, audio: au }); busy[k] = 0; if (!j.error) snd[k] = '';
      if (j.error) { r.talk.pop(); draft[k] = text; await paint(el, code, id); err(el, j.error); return; }
      mem[code][id] = j.row; await paint(el, code, id);
      if (a === 'say' || !(j.row.sum && j.row.sum.ready)) return;
    }
    if (a === 'submit') {
      const s = (mem[code][id] || {}).sum;
      if (!confirm('今晚 9 点系统会照这个改图：\n\n' + (s && s.decision ? s.decision : '按上面对话里说的改') + '\n\n确定提交吗？')) return;
      let j = await post({ act: 'submit', code, id });
      if (j.ask && confirm(j.error + '\n\n还是要提交吗？改图的人会照对话原文处理。')) j = await post({ act: 'submit', code, id, force: 1 });
      if (j.error) { err(el, j.ask ? '' : j.error); return; }
      mem[code][id] = j.row; await paint(el, code, id); watch(); return;
    }
    if (a === 'approve' || a === 'cancel') { const j = await post({ act: a, code, id }); if (j.error) return err(el, j.error); mem[code][id] = j.row; await paint(el, code, id); }
  }
  function watch() {
    clearTimeout(timer); if (!view || !view.root.isConnected) return;
    const m = mem[view.code] || {}; if (!Object.values(m).some((r) => ['queued', 'working', 'approve'].includes(r.state))) return;
    timer = setTimeout(async () => {
      if (!view.root.isConnected) return;
      if (!document.hidden) { const old = JSON.stringify(mem[view.code]); try { await load(view.code); } catch (e) {} if (JSON.stringify(mem[view.code]) !== old) view.root.querySelectorAll('.tk').forEach((el) => busy[key(view.code, el.dataset.id)] || paint(el, view.code, el.dataset.id, 1)); }
      watch();
    }, 10000);
  }
  const card = (it) => `<section class="tk" data-id="${esc(it.id)}"></section>`;
  async function mount(root, code) {
    logButton(root, code); const L = [...root.querySelectorAll('.tk')]; if (!L.length) return; view = { root, code };
    try { await load(code); } catch (e) { L.forEach((el) => (el.innerHTML = '<div class="tke">回复记录读不到，刷新再试</div>')); return; }
    for (const el of L) {
      const id = el.dataset.id; await paint(el, code, id);
      el.onclick = (e) => { e.stopPropagation(); const b = e.target.closest('[data-t]'); if (b) act(el, code, id, b.dataset.t, b); };
      el.oninput = (e) => { if (e.target.tagName === 'TEXTAREA') { draft[key(code, id)] = e.target.value; e.target.style.height = 'auto'; e.target.style.height = Math.min(220, e.target.scrollHeight + 2) + 'px'; } };
      el.onkeydown = (e) => { if (e.target.tagName === 'TEXTAREA' && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); act(el, code, id, 'say'); } };
    }
    watch();
  }
  // ---------- 回复档案（管理员）：谁、什么时候、说了什么、改成了什么 ----------
  async function log(code) {
    const r = await fetch('/api/issue-talk/log?code=' + encodeURIComponent(code)), j = await r.json().catch(() => ({ error: '读不到' })); if (!r.ok) return alert(j.error || '读不到回复档案');
    const what = (x) => x.text || x.result || (x.decision ? x.decision + (x.changes || []).map((c) => `；件 ${c.part} ${c.what} 改成 ${c.to}`).join('') : ''), d = document.createElement('dialog'); d.className = 'tklog';
    const T = (t) => new Date(t * 1000).toLocaleString('zh-CN', { hour12: false }), rows = (q) => j.rows.filter((x) => !q || [x.who, x.email, x.id, x.title, what(x)].join(' ').includes(q));
    const body = (q) => rows(q).map((x) => `<tr><td>${T(x.ts)}</td><td>${esc(x.act)}</td><td>${esc(x.who)}<small>${esc(x.email)}</small></td><td>${esc(x.id.replace(x.code + '-', ''))}<small>${esc(x.title || '')}</small></td><td>${esc(what(x))}${x.audio ? ` <button class="tkp" data-f="${esc(x.audio)}">听原声</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="5">还没有回复</td></tr>';
    d.innerHTML = `<header><b>回复档案　${esc(code)}</b><input placeholder="找人、件号、内容"><button class="btn sm ghost" data-x="csv">导出表格</button><button class="btn sm" data-x="close">关闭</button></header>${j.broken ? `<p class="tke">有 ${j.broken} 条记录和校验码对不上，可能被改动过</p>` : ''}<div><table><thead><tr><th>时间</th><th>动作</th><th>谁</th><th>问题</th><th>内容</th></tr></thead><tbody>${body('')}</tbody></table></div>`;
    d.querySelector('input').oninput = (e) => (d.querySelector('tbody').innerHTML = body(e.target.value.trim()));
    d.onclick = (e) => { const f = e.target.dataset.f, x = e.target.dataset.x; if (f) play(code, f); if (x === 'close' || e.target === d) d.close(); if (x === 'csv') { const c = (v) => '"' + String(v || '').replace(/^[=+\-@]/, "'$&").replace(/"/g, '""') + '"', a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\ufeff' + [['时间', '动作', '姓名', '邮箱', '问题编号', '问题', '内容', '录音'], ...rows(d.querySelector('input').value.trim()).map((x) => [T(x.ts), x.act, x.who, x.email, x.id, x.title, what(x), x.audio])].map((l) => l.map(c).join(',')).join('\r\n')], { type: 'text/csv' })); a.download = code + '_回复档案.csv'; a.click(); } };
    d.onclose = () => d.remove(); document.body.appendChild(d); d.showModal();
  }
  async function logButton(root, code) { const u = await user(), b = root.querySelector('#iadd'); if (u.role !== 'admin' || !b || root.querySelector('#itlog')) return; b.insertAdjacentHTML('beforebegin', '<button class="btn sm ghost" id="itlog">回复档案</button>'); root.querySelector('#itlog').onclick = (e) => { e.stopPropagation(); log(code); }; }
  window.RKTalk = { card, mount };
})();
