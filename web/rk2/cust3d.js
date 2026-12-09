/* 文档区「客户三维模型」：客户发来的 STEP 原样显示 + 与自建三维/BOM 逐件对照（以客户资料为准，差异由工程师确认） */
(function () {
  const C = {};
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  function load(code) {
    return C[code] || (C[code] = (async () => {
      const r = await fetch('/d/' + code + '/cust3d.json', { cache: 'no-cache' }); if (!r.ok) return null;
      const j = await r.json(); j.buf = null; return j;
    })().catch(() => null));
  }
  async function has(code) { return !!(await load(code)); }
  async function bin(code, j) { if (!j.buf) j.buf = await (await fetch('/d/' + code + '/cust3d.bin', { cache: 'no-cache' })).arrayBuffer(); return j.buf; }
  const f1 = (v) => (v == null ? '' : (Math.round(v * 10) / 10).toString());
  const dims = (a) => (a ? a.map((x) => Math.round(x * 10) / 10).join('×') : '—');
  const dif = (a) => (a ? a.slice(0, 2).map((x) => (x > 0 ? '+' : '') + f1(x)).join(' / ') : '');
  function viewer(host, j, buf, hl) {
    const W = () => host.clientWidth, H = () => host.clientHeight;
    const ren = new THREE.WebGLRenderer({ antialias: true }); ren.setPixelRatio(Math.min(devicePixelRatio || 1, 2)); host.appendChild(ren.domElement);
    const sc = new THREE.Scene(); sc.background = new THREE.Color(0xf4f6f8);
    sc.add(new THREE.HemisphereLight(0xffffff, 0x8899aa, 0.9)); const dl = new THREE.DirectionalLight(0xffffff, 0.7); dl.position.set(1, 2, 1.5); sc.add(dl);
    const cam = new THREE.PerspectiveCamera(35, 1, 1, 1e6); const ctl = new THREE.OrbitControls(cam, ren.domElement); ctl.enableDamping = true;
    const P = new Float32Array(buf, 0, j.posBytes / 4), I = new Uint32Array(buf, j.posBytes);
    const grp = new THREE.Group(); grp.rotation.x = -Math.PI / 2; sc.add(grp);       // 客户模型 Z 向上 → 屏幕 Y 向上
    const meshes = {};
    j.parts.forEach((pt, k) => {
      const [v0, nv] = pt.v, [i0, ni] = pt.i; if (!nv) return;
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(P.slice(v0 * 3, (v0 + nv) * 3), 3));
      const idx = I.slice(i0, i0 + ni); for (let q = 0; q < idx.length; q++) idx[q] -= 0; g.setIndex(new THREE.BufferAttribute(idx, 1)); g.computeVertexNormals();
      const env = /^(SOLID|COMPOUND)/.test(pt.name) && j.cust_only && j.cust_only.some((c) => c.name === pt.name && c.env);
      const on = !hl || hl.includes(pt.name);
      const m = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: hl ? (on ? 0xe0662f : 0x9aa7b4) : new THREE.Color().setHSL((k * 0.137) % 1, 0.45, 0.6), metalness: 0.2, roughness: 0.65, transparent: env || (hl && !on), opacity: env ? 0.06 : hl && !on ? 0.18 : 1, depthWrite: !(env || (hl && !on)), side: THREE.DoubleSide }));
      m.userData.name = pt.name; grp.add(m); meshes[pt.name] = m;
    });
    const fitTo = (names) => {
      const bb = new THREE.Box3(); grp.updateMatrixWorld(true);
      (names && names.length ? names.map((n) => meshes[n]).filter(Boolean) : Object.values(meshes)).forEach((m) => bb.expandByObject(m));
      if (bb.isEmpty()) return; const c = bb.getCenter(new THREE.Vector3()), r = bb.getSize(new THREE.Vector3()).length() / 2 || 100;
      ctl.target.copy(c); cam.position.copy(c).add(new THREE.Vector3(1, 0.8, 1.2).normalize().multiplyScalar(r * 2.6)); cam.near = r / 100; cam.far = r * 100; cam.updateProjectionMatrix();
    };
    fitTo(hl);
    let alive = true; const rs = () => { const w = W(), h = H(); if (!w || !h) return; ren.setSize(w, h, false); ren.domElement.style.width = '100%'; ren.domElement.style.height = '100%'; cam.aspect = w / h; cam.updateProjectionMatrix(); };
    const tick = () => { if (!alive) return; if (!host.isConnected) { alive = false; ren.dispose(); return; } rs(); ctl.update(); ren.render(sc, cam); requestAnimationFrame(tick); };
    tick(); return { fitTo };
  }
  async function render(el, o, c) {
    const code = c.code; const j = await load(code);
    if (!j) { el.innerHTML = '<div class="docwrap pad"><p>本项目还没有导入客户三维模型。</p></div>'; return; }
    const R = j.rep, path = o.p || '';
    const inSub = (p) => !path || p === path || p.startsWith(path + '.');
    const items = j.items.filter((it) => inSub(it.path));
    const mine = j.items.find((it) => it.path === path);
    const hl = mine ? [mine.cust, ...(mine.variants || [])] : null;
    const flagN = j.items.filter((it) => it.flags.some((f) => !/只画 1 根代表|自建模型外形差/.test(f))).length;
    const stdBad = (j.std || []).filter((m) => !m.ok).length;
    el.innerHTML = `<div class="c3d">
      <div class="c3bar"><b>客户三维模型</b><span>${esc(j.stp)}</span><span>顶层 ${esc(R.top)} ↔ BOM ${esc(R.node1)}</span>
        <span>外形 客户 ${dims(R.cust_bbox)} / 自建 ${dims(R.our_bbox)}</span><span>重量 客户 ${f1(R.cust_kg)} kg / BOM ${f1(R.bom_tw)} kg</span>
        <span class="${flagN || stdBad ? 'warn' : 'ok'}">${flagN || stdBad ? '待核 ' + (flagN + stdBad) + ' 项' : '与 BOM 一致'}</span></div>
      <div class="c3v"></div>
      <div class="c3t docwrap pad">
        <p class="c3n">以客户资料为准。客户模型只画 1 根代表的管子按 BOM 数量算重量；折弯件展开按 K=0.5 估算(每道弯约 ±1mm)。「自建差」是我们系统自建三维和客户三维的外形差，供学习改进。${mine ? '' : '点左边 BOM 里的零件，三维里会高亮客户对应的零件。'}</p>
        <table class="c3tab"><thead><tr><th>件号</th><th>名称</th><th>BOM 下料</th><th>数量</th><th>客户零件</th><th>客户外形</th><th>数量</th><th>对 BOM 差</th><th>孔(自建 ↔ 客户)</th><th>提示</th></tr></thead><tbody>
        ${items.map((it) => `<tr data-p="${esc(it.path)}" class="${it.path === path ? 'on' : ''} ${it.flags.some((f) => !/只画 1 根代表|自建模型外形差/.test(f)) ? 'bad' : ''}"><td>${esc(it.path)}</td><td>${esc(it.zh)}</td><td>${dims(it.bom)}</td><td>${f1(it.bomq)}</td>
          <td>${esc(it.cust)}${(it.variants || []).map((v) => '<br>' + esc(v)).join('')}</td><td>${dims(it.cdims)} <small>${it.kind === 'bent' ? '折弯' : it.kind === 'rolled' ? '卷圆/折弯' : ''}</small></td><td>${it.cq}</td>
          <td>${it.kind === 'bent' ? '展开 ' + (it.d_bom ? (it.d_bom[1] > 0 ? '+' : '') + f1(it.d_bom[1]) : '?') : dif(it.d_bom)}</td><td><small>${esc(hs(it.ohd))} ↔ ${esc(hs(it.chd))}</small></td><td><small>${esc(it.flags.join('；'))}</small></td></tr>`).join('')}
        </tbody></table>
        ${!path ? `<h4>标准件（焊接件内）对数量</h4><table class="c3tab"><thead><tr><th>件号</th><th>名称</th><th>BOM</th><th>客户零件</th><th>客户数量</th></tr></thead><tbody>
          ${(j.std || []).map((m) => `<tr class="${m.ok ? '' : 'bad'}"><td>${esc(m.path)}</td><td>${esc(m.name)}</td><td>${f1(m.q)}</td><td>${esc(m.cust || '—')}</td><td>${m.cq || 0}</td></tr>`).join('')}</tbody></table>
        <h4>客户三维有、BOM 没对上</h4><table class="c3tab"><thead><tr><th>客户零件</th><th>数量</th><th>外形</th><th>重量 kg</th><th>说明</th></tr></thead><tbody>
          ${(j.cust_only || []).filter((p) => !p.std).map((p) => `<tr class="${p.env || p.dup ? '' : 'bad'}" data-c="${esc(p.name)}"><td>${esc(p.name)}</td><td>${p.n}</td><td>${dims(p.dims)}</td><td>${p.env ? '—' : f1(p.kg)}</td><td>${p.env ? '包络/合并体(不算)' : p.dup ? '与已命名零件重合的重复体(不算)' : '待确认'}</td></tr>`).join('')}</tbody></table>
        <h4>BOM 有、客户三维没对上</h4><table class="c3tab"><thead><tr><th>件号</th><th>名称</th><th>下料</th><th>数量</th></tr></thead><tbody>
          ${(j.bom_only || []).map((b) => `<tr data-p="${esc(b.path)}"><td>${esc(b.path)}</td><td>${esc(b.zh)}</td><td>${dims(b.dims)}</td><td>${f1(b.q)}</td></tr>`).join('')}</tbody></table>` : ''}
      </div></div>`;
    el.querySelector('.c3t').onclick = (e) => { const r = e.target.closest('tr[data-p]'); if (r) location.hash = `#/n/${code}/${r.dataset.p}?tab=${encodeURIComponent('客户三维模型')}`; else { const q = e.target.closest('tr[data-c]'); if (q && V) V.fitTo([q.dataset.c]); } };
    let V = null;
    try { V = viewer(el.querySelector('.c3v'), j, await bin(code, j), hl); } catch (e) { el.querySelector('.c3v').textContent = '三维读取失败：' + e.message; }
  }
  function hs(l) { if (!l) return '—'; const c = {}; l.forEach((x) => { const k = Math.round(x); c[k] = (c[k] || 0) + 1; }); const s = Object.keys(c).sort((a, b) => a - b).map((k) => c[k] + '×Ø' + k).join(' '); return s || '无'; }
  window.RKC3D = { has, render };
})();
