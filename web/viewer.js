// 三维进度查看器：老板(boss) / 车间大屏(screen) / 工人看零件(view)。进度来自 /api/progress，每 8 秒刷新。
(function () {
  const Q = new URLSearchParams(location.search);
  const part = Q.get('part'); const mode = Q.get('mode') || (part ? 'view' : 'boss');
  let asm = Q.get('asm');
  document.body.classList.add(mode);
  if (Q.get('clean')) { const st = document.createElement('style'); st.textContent = '#top,#panel,#bar,#lg,#card{display:none!important}'; document.head.append(st); }
  const $ = (s) => document.querySelector(s);
  const msg = (t) => { const m = $('#msg'); m.textContent = t; m.style.display = t ? 'flex' : 'none'; };
  async function api(p) { const r = await fetch('/api' + p, { credentials: 'same-origin' }); if (r.status === 401) { location.href = '/'; throw new Error('login'); } return r.json(); }

  const scene = new THREE.Scene(); scene.background = new THREE.Color(0x1d2330);
  const cam = new THREE.PerspectiveCamera(40, 1, 10, 40000);
  const ren = new THREE.WebGLRenderer({ antialias: true }); ren.setPixelRatio(Math.min(devicePixelRatio, 2)); $('#cv').appendChild(ren.domElement);
  const ctl = new THREE.OrbitControls(cam, ren.domElement); ctl.enableDamping = true;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 0.9));
  const d1 = new THREE.DirectionalLight(0xffffff, 0.9); d1.position.set(1500, 2500, 1500); scene.add(d1);
  const d2 = new THREE.DirectionalLight(0xffffff, 0.4); d2.position.set(-1500, 800, -1200); scene.add(d2);
  const M = { zn: new THREE.MeshStandardMaterial({ color: 0xc4cbd2, metalness: .55, roughness: .45 }), ny: new THREE.MeshStandardMaterial({ color: 0x2c2f33, metalness: .1, roughness: .7 }), bt: new THREE.MeshStandardMaterial({ color: 0x8a8f95, metalness: .7, roughness: .35 }), hl: new THREE.MeshStandardMaterial({ color: 0xffb020, emissive: 0x553300, metalness: .3, roughness: .4 }), ss: new THREE.MeshStandardMaterial({ color: 0xe6ebef, metalness: .8, roughness: .22 }), gen: new THREE.MeshStandardMaterial({ color: 0xd9b38c, metalness: .2, roughness: .6 }) };
  const objs = {};                                // 模型物体 id → group
  const mesh = (g, m) => new THREE.Mesh(g, m), box = (x, y, z, m) => mesh(new THREE.BoxGeometry(x, y, z), m);
  const edges = (m) => { m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 30), new THREE.LineBasicMaterial({ color: 0x222831 }))); return m; };
  function reg(id, name, no, qty, mat, wt, note, obj, ex, mk) {
    const g = new THREE.Group(); g.add(obj); g.userData = { id, name, no, qty, mat, wt, note, ex: ex || [0, 0, 0], mk, meshes: [] };
    obj.traverse((o) => { if (o.isMesh) { o.userData.part = g; g.userData.meshes.push(o); o.userData.base = o.material; } });
    scene.add(g); objs[id] = g; return g;
  }
  // ---- 通用模型描述(spec)：后端 AI 生成 ----
  function buildSpec(spec) {
    const rot = (m, s) => { m.position.set(...(s.pos || [0, 0, 0])); m.rotation.set(...(s.rot || [0, 0, 0]).map((d) => d * Math.PI / 180)); return m; };
    for (const o of spec.objects || []) {
      const grp = new THREE.Group();
      for (const s of o.shapes || []) {
        const mat = M[s.mat || 'zn']; let m;
        if (s.type === 'box') m = box(...s.size, mat);
        else if (s.type === 'cyl') m = mesh(new THREE.CylinderGeometry(s.r, s.r2 ?? s.r, s.h, 32, 1, !!s.open), s.open ? Object.assign(mat.clone(), { side: THREE.DoubleSide }) : mat);
        else if (s.type === 'extrude') {
          const sh = new THREE.Shape(); s.profile.forEach((p, i) => (i ? sh.lineTo(p[0], p[1]) : sh.moveTo(p[0], p[1])));
          for (const hh of s.holes || []) { const path = new THREE.Path(); if (hh.r) path.absarc(hh.c[0], hh.c[1], hh.r, 0, Math.PI * 2, true); else if (hh.w) { const x = hh.x, y = hh.y; path.moveTo(x, y); path.lineTo(x + hh.w, y); path.lineTo(x + hh.w, y + hh.h); path.lineTo(x, y + hh.h); path.lineTo(x, y); } else if (hh.pts) hh.pts.forEach((p, i) => (i ? path.lineTo(p[0], p[1]) : path.moveTo(p[0], p[1]))); sh.holes.push(path); }
          m = mesh(new THREE.ExtrudeGeometry(sh, { depth: s.depth || 10, bevelEnabled: false, curveSegments: 24 }), mat);
        } else if (s.type === 'mesh') {           // 三视图相交法生成的实体网格：v=顶点平铺[x,y,z,...]，f=三角形索引
          let g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(s.v, 3)); g.setIndex(s.f); g = g.toNonIndexed(); g.computeVertexNormals(); m = mesh(g, mat);
        } else if (s.type === 'pipe') {           // 圆管/圆钢沿折线走：pts=[[x,y,z],...]，r=半径
          const pg = new THREE.Group(), pts = s.pts.map((q) => new THREE.Vector3(...q)), up = new THREE.Vector3(0, 1, 0);
          for (let i = 0; i < pts.length - 1; i++) { const d = pts[i + 1].clone().sub(pts[i]), L = d.length(); if (L < 0.01) continue; const c = mesh(new THREE.CylinderGeometry(s.r, s.r, L, 14), mat); c.position.copy(pts[i]).add(d.clone().multiplyScalar(.5)); c.quaternion.setFromUnitVectors(up, d.normalize()); pg.add(c); if (i) { const j = mesh(new THREE.SphereGeometry(s.r, 12, 8), mat); j.position.copy(pts[i]); pg.add(j); } }
          grp.add(rot(pg, s)); continue;
        } else continue;
        grp.add(edges(rot(m, s)));
      }
      reg(o.id, o.name, o.no, o.qty, o.material, o.weight, (o.gen ? '【补画件：没有零件图，按技术要求补画】' : '') + (o.note || ''), grp, o.explode || [0, 0, 0], ''); if (o.gen) objs[o.id].userData.gen = true;
    }
  }
  // ---- 颜色 ----
  const COLORS = { none: 0x6b7480, zero: 0x7a2a2a, low: 0x2d6a9f, mid: 0xd9b21f, high: 0xe08a1e, full: 0x3fbf5a };
  function colorOf(fr) { if (fr == null) return COLORS.none; if (fr <= 0) return COLORS.zero; if (fr >= 0.999) return COLORS.full; return fr < .34 ? COLORS.low : fr < .67 ? COLORS.mid : COLORS.high; }
  let prog = null, sel = null, focusRefs = null, srcMode = false; const hidDw = {}; let edits = [];
  function paint() {
    for (const [id, g] of Object.entries(objs)) {
      const fr = prog && prog.refs[id] ? prog.refs[id].frac : null;
      g.userData.meshes.forEach((m) => {
        if (!m.userData.pm) m.userData.pm = new THREE.MeshStandardMaterial({ metalness: .3, roughness: .5 });
        const pm = m.userData.pm; pm.transparent = false; pm.opacity = 1; pm.emissive && pm.emissive.setHex(0);
        if (g === sel) { m.material = M.hl; return; }
        if (focusRefs) { if (focusRefs.includes(id)) { m.material = M.hl; } else { pm.color.setHex(0x8892a0); pm.transparent = true; pm.opacity = 0.12; m.material = pm; } return; }
        if (srcMode) { pm.color.setHex(g.userData.gen ? 0xff8c1a : 0x9aa4b2); m.material = pm; } else if (prog) { pm.color.setHex(colorOf(fr)); m.material = pm; } else m.material = m.userData.base;
      });
    }
    if (prog) { $('#pct').textContent = prog.pct + '%'; $('#pbar').style.width = prog.pct + '%'; }
  }
  // ---- 选择/信息卡 ----
  const card = $('#card');
  function setSel(g) {
    sel = g; paint(); if (typeof edPanel === 'function') edPanel();
    if (!g) { card.style.display = 'none'; return; }
    const u = g.userData; const ps = prog && prog.refs[u.id] ? prog.parts.filter((p) => prog.refs[u.id].parts.includes(p.id)) : [];
    card.innerHTML = `<b>${u.name || u.id}</b><br>${u.no ? '图号：' + u.no + '<br>' : ''}${u.qty ? '数量：' + u.qty + '<br>' : ''}${u.mat ? '材料：' + u.mat + '<br>' : ''}${u.wt ? '单重：' + u.wt + '<br>' : ''}${u.note || ''}` +
      ps.map((p) => `<hr style="margin:4px 0"><b>${p.name}</b> 当前：${p.stage}<br>` + p.trades.map((t) => `<span style="display:inline-block;margin:2px 3px 0 0;padding:1px 6px;border-radius:8px;color:#fff;background:${t.done >= t.req ? '#2f9e4f' : t.done > 0 ? '#c9a21a' : '#8a2d2d'}">${t.name} ${t.done}/${t.req}</span>`).join('')).join('');
    card.style.display = 'block';
  }
  const ray = new THREE.Raycaster(), mv = new THREE.Vector2(); let down = null;
  ren.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
  ren.domElement.addEventListener('dblclick', (e) => {   // 双击零件 → 打开它的生产零件图
    const r = ren.domElement.getBoundingClientRect(); mv.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); ray.setFromCamera(mv, cam);
    let ms = []; Object.values(objs).forEach((g) => (ms = ms.concat(g.userData.meshes))); const hit = ray.intersectObjects(ms); if (!hit.length) return;
    const ref = prog && prog.refs && prog.refs[hit[0].object.userData.part.userData.id]; if (ref && ref.parts && ref.parts.length) window.open('/#/pd/' + ref.parts[0], '_blank');
  });
  ren.domElement.addEventListener('pointerup', (e) => {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return;
    const r = ren.domElement.getBoundingClientRect(); mv.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1); ray.setFromCamera(mv, cam);
    let ms = []; Object.values(objs).forEach((g) => (ms = ms.concat(g.userData.meshes))); const hit = ray.intersectObjects(ms); setSel(hit.length ? hit[0].object.userData.part : null);
  });
  // ---- 视角 ----
  let bb, ctr, dia;
  function fit() { bb = new THREE.Box3(); Object.values(objs).forEach((g) => bb.expandByObject(g)); ctr = bb.getCenter(new THREE.Vector3()); dia = bb.getSize(new THREE.Vector3()).length() || 1000; }
  function view(k) {
    const d = dia * 1.0; const V = { iso: [1, .7, .9], top: [0.001, 1.6, 0.001], side: [0, .12, 1.5], front: [-1.5, .12, 0] }[k];
    cam.position.set(ctr.x + V[0] * d, ctr.y + V[1] * d, ctr.z + V[2] * d); ctl.target.copy(ctr);
  }
  document.querySelectorAll('[data-v]').forEach((b) => (b.onclick = () => view(b.dataset.v)));
  $('#ex').oninput = (e) => { const k = e.target.value / 100; Object.values(objs).forEach((g) => { const x = g.userData.ex; g.children[0].position.set(x[0] * k, x[1] * k, x[2] * k); }); };
  let rot = mode === 'screen' || Q.get('rot') === '1'; $('#b_rot').onclick = () => (rot = !rot); $('#b_pn').onclick = () => { const p = $('#panel'); p.style.display = p.style.display === 'none' ? 'block' : 'none'; rs(); };
  function rs() { ren.setSize(innerWidth, innerHeight); cam.aspect = innerWidth / innerHeight; const pn = $('#panel'); const pw = pn && pn.style.display !== 'none' && mode !== 'view' && innerWidth > 700 ? pn.offsetWidth : 0; if (pw) cam.setViewOffset(innerWidth, innerHeight, pw / 2, 0, innerWidth, innerHeight); else cam.clearViewOffset(); cam.updateProjectionMatrix(); } addEventListener('resize', rs); rs();
  (function loop() { requestAnimationFrame(loop); if (rot) { const a = 0.0016, c = Math.cos(a), s = Math.sin(a), x = cam.position.x - ctl.target.x, z = cam.position.z - ctl.target.z; cam.position.x = ctl.target.x + x * c - z * s; cam.position.z = ctl.target.z + x * s + z * c; } ctl.update(); ren.render(scene, cam); })();
  setInterval(() => { $('#clk').textContent = new Date().toLocaleString('zh-CN', { hour12: false }); }, 1000);

  // ---- 面板 ----
  async function drawPanel() {
    const p = $('#panel');
    if (mode === 'view') { p.style.display = 'none'; $('#lg').style.display = 'none'; return; }
    if (!prog) return;
    let html = '';
    if (mode === 'screen') {
      try {
        const dj = await api('/dashboard'); const pr = dj.projects.find((x) => x.code === window.__pcode) || dj.projects[0];
        if (pr) { const nm = (c) => (dj.trades.find((t) => t.code === c) || {}).name || c; html += `<div style="font-size:26px;margin-bottom:6px"><b>${pr.name}</b></div>` + pr.trades.sort((a, b) => dj.trades.findIndex((t) => t.code === a.trade) - dj.trades.findIndex((t) => t.code === b.trade)).map((t) => `<div class="pr" style="cursor:default">${nm(t.trade)}　${t.done}/${t.req}<div class="pb"><i style="width:${t.req ? 100 * t.done / t.req : 0}%"></i></div></div>`).join(''); }
        html += '<div style="margin-top:12px;font-size:16px;color:#9aa6b8">最近完成</div>' + dj.feed.slice(0, 8).filter((f) => f.kind === 'done').map((f) => `<div style="font-size:16px">${f.uname} · ${f.name} +${f.delta}</div>`).join('');
      } catch (e) { /* 忽略 */ }
    } else {
      const chip = (t) => `<span class="ch" style="background:${t.done >= t.req ? '#2f9e4f' : t.done > 0 ? '#c9a21a' : '#8a2d2d'}">${t.name.replace(/\(.*\)/, '')}${t.req > 1 ? ' ' + t.done + '/' + t.req : ''}</span>`;
      const made = prog.parts.filter((x) => x.kind !== 'standard' && x.kind !== 'purchased'), buy = prog.parts.filter((x) => x.kind === 'standard' || x.kind === 'purchased');
      html += '<div style="color:#9aa6b8;margin-bottom:4px">每道工序：<span class="ch" style="background:#2f9e4f">已完成</span><span class="ch" style="background:#c9a21a">部分</span><span class="ch" style="background:#8a2d2d">未做</span></div>' +
        made.map((x) => `<div class="pr" data-m="${x.model_ref || ''}"><span class="d" style="background:#${('000000' + colorOf(x.frac).toString(16)).slice(-6)}"></span><b>${x.name}</b> <small>${x.drawing_no || ''}　${Math.round(x.frac * 100)}%</small><div>${x.trades.map(chip).join('')}</div></div>`).join('');
      if (buy.length) { const got = buy.filter((x) => x.trades.every((t) => t.done >= t.req)).length; html += `<details style="margin-top:8px"><summary>采购件 ${buy.length} 种（已到货 ${got}）</summary>` + buy.map((x) => `<div class="pr" style="cursor:default"><b>${x.name}</b> <small>×${x.qty}</small><div>${x.trades.map(chip).join('')}</div></div>`).join('') + '</details>'; }
    }
    p.innerHTML = html; rs();
    p.querySelectorAll('[data-m]').forEach((el) => (el.onclick = () => { const id = (el.dataset.m || '').split(',')[0]; if (objs[id]) setSel(objs[id]); }));
  }
  async function refresh() { try { prog = await api('/progress?assembly=' + asm); paint(); await drawPanel(); } catch (e) { /* 网络抖动忽略 */ } }

  // ---- 材料请购单（总模型旁边直接看）----
  $('#b_req').onclick = async () => {
    const box = $('#req'); if (box.style.display === 'block') { box.style.display = 'none'; return; }
    $('#ship').style.display = 'none'; clearLoad(); box.style.display = 'block'; box.textContent = '加载中…';
    try {
      const r = await api('/requisition?assembly=' + asm); const rows = r.items;
      box.innerHTML = `<div style="display:flex;gap:10px;align-items:center"><b style="font-size:16px">材料请购单　${r.project_name || r.project}　${r.assembly || ''}</b><span style="flex:1"></span><a style="color:#9cf" href="/#/req/${r.project}/${asm}" target="_blank">完整页面/导出</a></div><div style="color:#9aa6b8;margin:4px 0">损耗率：板材${r.loss.loss_plate}% 型材${r.loss.loss_profile}% 圆钢${r.loss.loss_round}%（按重量汇总，下料以套料为准）</div>` +
        '<table><tr><th>类别</th><th>名称/规格</th><th>材料</th><th class="n">数量</th><th class="n">净重kg</th><th class="n">请购量kg</th></tr>' + rows.map((i) => `<tr><td>${i.cat}</td><td>${i.name}</td><td>${i.material || ''}</td><td class="n">${i.qty}</td><td class="n">${i.net || '—'}</td><td class="n"><b>${i.order_kg ?? ''}</b></td></tr>`).join('') + `</table><div style="margin-top:8px">镀锌外协量（估算）：<b>${r.galv.kg} kg</b>，涉及 ${r.galv.parts} 种</div>`;
    } catch (e) { box.textContent = '加载失败：' + e.message; }
  };
  // ---- 发货估算：建议车型/辆数/运费 + 三维装车示意（和总模型放一起）----
  const PAL = [0x4f8fd6, 0xe08a1e, 0x4fbf7a, 0xc46ad6, 0xd9c21f, 0x35b8b8, 0xd65f5f, 0x8f9bb0, 0x9ad65f, 0xd68fb4];
  let loadG = null, hidden = [];
  function clearLoad() { if (loadG) { scene.remove(loadG); loadG = null; } hidden.forEach((c) => (c.visible = true)); hidden = []; $('#card').style.display = 'none'; }
  function showLoad(plan, ti) {
    clearLoad(); scene.children.forEach((c) => { if (!c.isLight && c.visible) { c.visible = false; hidden.push(c); } });
    const T = plan.spec, tr = plan.per_truck[ti]; loadG = new THREE.Group();
    const bed = mesh(new THREE.BoxGeometry(T.L, 40, T.W), new THREE.MeshStandardMaterial({ color: 0x59606c })); bed.position.set(T.L / 2, -20, T.W / 2); loadG.add(bed);
    const cargo = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(T.L, T.H, T.W)), new THREE.LineBasicMaterial({ color: 0x8fa3c0 })); cargo.position.set(T.L / 2, T.H / 2, T.W / 2); loadG.add(cargo);
    const names = [...new Set(tr.stacks.map((s) => s.name))];
    tr.stacks.forEach((s) => { const col = PAL[names.indexOf(s.name) % PAL.length]; const b = mesh(new THREE.BoxGeometry(s.l, s.h, s.w), new THREE.MeshStandardMaterial({ color: col, metalness: .2, roughness: .6 })); b.position.set(s.x + s.l / 2, s.h / 2, s.y + s.w / 2); loadG.add(edges(b)); });
    scene.add(loadG); const c = new THREE.Vector3(T.L / 2, T.H / 3, T.W / 2), d = Math.hypot(T.L, T.W) * 1.15; ctl.target.copy(c); cam.position.set(c.x - d * .25, c.y + d * .75, c.z + d * .85);
    return names.map((n, i) => `<span style="display:inline-block;margin-right:12px"><i style="display:inline-block;width:12px;height:12px;background:#${PAL[i % PAL.length].toString(16).padStart(6, '0')};margin-right:4px"></i>${n}</span>`).join('');
  }
  $('#b_ship').onclick = async () => {
    const box = $('#ship'); if (box.style.display === 'block') { box.style.display = 'none'; clearLoad(); return; }
    $('#req').style.display = 'none'; box.style.display = 'block'; box.textContent = '计算中…';
    async function load(km) {
      const r = await api('/shipping?assembly=' + asm + (km ? '&km=' + km : '')); const best = r.plans.find((p) => p.type === r.best);
      let h = `<div style="display:flex;gap:10px;align-items:center"><b style="font-size:16px">发货估算（堆放装车）</b><span style="flex:1"></span>运输里程 <input id="km" type="number" value="${r.km}"> 公里 <button id="kmgo">重新计算</button></div>`;
      if (best) h += `<div style="margin:8px 0">建议：<span class="big"><b>${best.type} × ${best.n} 辆</b></span>　预估运费 <span class="big"><b>¥${best.cost.toLocaleString()}</b></span><span style="color:#9aa6b8">（每车约 ¥${best.cost_each.toLocaleString()}，总重 ${best.total_weight} kg）</span></div>`;
      h += '<table><tr><th>车型</th><th class="n">辆数</th><th class="n">每车运费</th><th class="n">合计</th><th>情况</th></tr>' + r.plans.map((p) => p.feasible ? `<tr><td>${p.type}${p.type === r.best ? ' ⭐' : ''}</td><td class="n">${p.n}</td><td class="n">¥${p.cost_each.toLocaleString()}</td><td class="n">¥${p.cost.toLocaleString()}</td><td>车厢 ${p.spec.L}×${p.spec.W}mm，载重 ${p.spec.payload}kg</td></tr>` : `<tr style="color:#9aa6b8"><td>${p.type}</td><td colspan=3>装不下</td><td>${p.reason}</td></tr>`).join('') + '</table>';
      if (best) h += '<div style="margin-top:8px">' + best.per_truck.map((t, i) => `<button class="ld" data-i="${i}">看第 ${t.idx} 车装载（重 ${t.weight}kg，载重率 ${t.util_weight}%，地板 ${t.util_floor}%）</button> `).join('') + ' <button id="ldoff">返回模型</button></div><div id="legend" style="margin-top:6px;font-size:13px"></div>';
      h += '<div style="margin-top:8px;color:#e0b35f;font-size:13px">' + r.warnings.map((w) => '· ' + w).join('<br>') + '</div>'; box.innerHTML = h;
      $('#kmgo').onclick = () => load($('#km').value).catch((e) => (box.textContent = e.message));
      box.querySelectorAll('.ld').forEach((b) => (b.onclick = () => { $('#legend').innerHTML = showLoad(best, +b.dataset.i); box.style.bottom = 'auto'; box.querySelectorAll('table').forEach((t) => (t.style.display = 'none')); $('#panel').style.display = 'none'; }));
      const off = $('#ldoff'); if (off) off.onclick = () => { clearLoad(); box.style.bottom = ''; box.querySelectorAll('table').forEach((t) => (t.style.display = '')); $('#panel').style.display = 'block'; view('iso'); };
    }
    try { await load(); } catch (e) { box.textContent = '加载失败：' + e.message; }
  };
  // ---- 全部显示 / 颜色切换 / 简单编辑（改完保存，A 读回去） ----
  function showAll() { focusRefs = null; Object.values(hidDw).forEach((g) => { scene.add(g); objs[g.userData.id] = g; }); for (const k in hidDw) delete hidDw[k]; Object.values(objs).forEach((g) => (g.visible = true)); fit(); view('iso'); paint(); }
  $('#b_all').onclick = showAll;
  addEventListener('keydown', (e) => { if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return; if (e.key === 'a' || e.key === 'A') showAll(); if (e.key === 'Escape') setSel(null); });
  $('#b_src').onclick = () => { srcMode = !srcMode; $('#b_src').textContent = srcMode ? '按进度着色' : '补画件着色'; paint(); };
  const eb = $('#edit');
  function edRec(id) { let e = edits.find((x) => x.id === id); if (!e) { e = { id, move: [0, 0, 0], rot: [0, 0, 0], hidden: false, note: '' }; edits.push(e); } return e; }
  function edApply(g, e) { const o = g.children[0]; g.position.set(...e.move); g.rotation.set(...e.rot.map((d) => d * Math.PI / 180)); g.visible = !e.hidden; }
  $('#b_edit').onclick = () => { eb.style.display = eb.style.display === 'block' ? 'none' : 'block'; edPanel(); };
  function edPanel() {
    if (eb.style.display !== 'block') return;
    if (!sel) { eb.innerHTML = '<b>编辑模式</b>：先单击选中一个零件，再在这里移动/旋转/隐藏、写批注；改完点「保存修改」。<br><button id="ed_save">保存修改（' + edits.length + ' 处）</button>'; } else {
      const e = edRec(sel.userData.id);
      eb.innerHTML = `<b>${sel.userData.name}</b> ${sel.userData.no || ''}<br>步长 <input id="ed_st" type="number" value="${eb.dataset.st || 10}" style="width:60px">mm
        <div style="margin:4px 0">${['X', 'Y', 'Z'].map((a, i) => `<button data-mv="${i},-1">${a}−</button><button data-mv="${i},1">${a}+</button>`).join(' ')}</div>
        <div>${['X', 'Y', 'Z'].map((a, i) => `<button data-rt="${i}">绕${a}转90°</button>`).join(' ')}</div>
        <div style="margin:4px 0"><button id="ed_hide">${e.hidden ? '取消隐藏' : '隐藏这个件'}</button> <button id="ed_reset">恢复原位</button></div>
        <textarea id="ed_note" rows="2" style="width:100%" placeholder="批注：这里哪里不对（例：件6应在左侧，孔漏了2个）">${e.note || ''}</textarea>
        <div>位移 ${e.move.map((x) => Math.round(x)).join(', ')} mm　旋转 ${e.rot.join(', ')}°</div><button id="ed_save">保存修改（${edits.length} 处）</button>`;
      eb.querySelectorAll('[data-mv]').forEach((b) => (b.onclick = () => { const [i, sg] = b.dataset.mv.split(',').map(Number); eb.dataset.st = $('#ed_st').value; e.move[i] += sg * (+$('#ed_st').value || 10); edApply(sel, e); edPanel(); }));
      eb.querySelectorAll('[data-rt]').forEach((b) => (b.onclick = () => { e.rot[+b.dataset.rt] = (e.rot[+b.dataset.rt] + 90) % 360; edApply(sel, e); edPanel(); }));
      $('#ed_hide').onclick = () => { e.hidden = !e.hidden; edApply(sel, e); edPanel(); };
      $('#ed_reset').onclick = () => { e.move = [0, 0, 0]; e.rot = [0, 0, 0]; e.hidden = false; edApply(sel, e); edPanel(); };
      $('#ed_note').onchange = (ev) => (e.note = ev.target.value);
    }
    $('#ed_save').onclick = async () => { const keep = edits.filter((e) => e.note || e.hidden || e.move.some(Boolean) || e.rot.some(Boolean)); const r = await fetch('/api/assembly/' + asm + '/edits', { method: 'POST', credentials: 'same-origin', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ edits: keep }) }); const j = await r.json(); alert(j.ok ? `已保存 ${j.n} 处修改，A 会读取并据此改模型` : '保存失败：' + (j.error || r.status)); };
  }
  // ---- 启动 ----
  (async function () {
    if (mode === 'view' || mode === 'screen') { $('#b_req').style.display = 'none'; $('#b_ship').style.display = 'none'; }
    if (!asm) { const pj = await api('/projects'); const a = pj.projects.flatMap((p) => p.assemblies.map((x) => ({ ...x, pcode: p.code }))).find((x) => x.model_type); if (!a) return msg('还没有可显示的三维模型'); asm = a.id; }
    const mj = await api('/assembly/' + asm + '/model'); const a = mj.assembly; window.__pcode = a.project_code;
    $('#ttl').textContent = `${a.project_name} · ${a.name}`; document.title = a.name + ' 进度';
    if (a.model_type === 'js') {
      await new Promise((res, rej) => { const s = document.createElement('script'); s.src = `/m/${a.model_ref}.js`; s.onload = res; s.onerror = () => rej(new Error('模型文件加载失败')); document.head.append(s); });
      window.MODELS[a.model_ref]({ THREE, scene, reg, M, mesh, box, edges });
    } else if (a.model_type === 'spec' && mj.spec) buildSpec(mj.spec);
    else return msg('这个总成还没有三维模型（后端建好后会自动出现）');
    if (Q.get('dwg')) {                              // 只显示某一张图纸范围内的零件
      const dj = await api('/drawing?part=' + Q.get('dwg')); const keep = new Set(dj.refs);
      Object.keys(objs).forEach((id) => { if (!keep.has(id)) { hidDw[id] = objs[id]; scene.remove(objs[id]); delete objs[id]; } });
      if (!Object.keys(objs).length) return msg('这张图纸里的零件还没有建模');
      $('#ttl').textContent = `${dj.head.name}（${dj.head.drawing_no || ''}）`;
    }
    if (part) {                                      // 打开单个零件：有通过验收的实体就单独显示它（三视图相交法生成）
      try { const p3 = await api('/part3d?part=' + part); if (p3 && p3.object) { Object.values(objs).forEach((g) => scene.remove(g)); for (const k in objs) delete objs[k]; const sv = Object.keys(objs).length; buildSpec({ objects: [p3.object] }); $('#ttl').textContent = p3.object.name + '（' + (p3.object.no || '') + '）· 三视图相交法生成'; window.__p3 = true; } } catch (e) { /* 忽略 */ }
    }
    if (Q.get('dwg') && !window.__p3) {                              // 只显示某一张图纸范围内的零件
      try { const p3 = await api('/part3d?part=' + Q.get('dwg')); if (p3 && p3.object) { Object.values(objs).forEach((g) => scene.remove(g)); for (const k in objs) delete objs[k]; buildSpec({ objects: [p3.object] }); $('#ttl').textContent = p3.object.name + '（' + (p3.object.no || '') + '）· 三视图相交法生成'; window.__p3 = true; } } catch (e) { /* 忽略 */ }
    }
    fit(); view('iso');
    if (part) { const pd = await api('/part/' + part); focusRefs = String(pd.part.model_ref || '').split(',').map((s) => s.trim()).filter(Boolean); if (focusRefs.length) { const bb2 = new THREE.Box3(); focusRefs.forEach((id) => objs[id] && bb2.expandByObject(objs[id])); if (!bb2.isEmpty()) { const c = bb2.getCenter(new THREE.Vector3()), d = bb2.getSize(new THREE.Vector3()).length() * 1.6; ctl.target.copy(c); cam.position.set(c.x + d * .7, c.y + d * .5, c.z + d * .8); } } $('#top').firstElementChild.textContent = `${pd.part.name}（${pd.part.drawing_no || pd.part.part_no}）`; }
    try { edits = (await api('/assembly/' + asm + '/edits')).edits || []; edits.forEach((e) => objs[e.id] && edApply(objs[e.id], e)); } catch (e) { /* 没有修改记录 */ }
    if (mode === 'view' || mode === 'screen') { $('#b_edit').style.display = 'none'; }
    await refresh(); setInterval(refresh, 8000);
    if (Q.get('open') === 'ship') $('#b_ship').click(); else if (Q.get('open') === 'req') $('#b_req').click();
    if (mode === 'screen') setTimeout(() => location.reload(), 30 * 60 * 1000);
  })().catch((e) => { if (e.message !== 'login') msg('⚠ ' + e.message); });
})();
