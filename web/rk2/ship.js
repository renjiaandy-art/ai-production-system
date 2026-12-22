/* 运输：勾选项目 → 自动排车(装车排列 + 选车型，总运费最低) → 输入公里数估总价 → 装车/发车动画 (RJ 12-10)
   设备外形 = 三维整机包围盒(inst.json bbox，Y 向上)；重量 = 客户 BOM 整机重量，没有就按一级件累加
   设备直立装车不叠放，只允许水平转 90°；件与件之间留间隙(默认 100mm，绑扎/吊装用)
   车型和运价是参考值，可在页面里改，改过的保存在本浏览器 */
(function () {
  const U = () => window.RKU;
  const TRUCKS0 = [
    { id: '4.2', name: '4.2米厢式', kind: 'box', L: 4.2, W: 2.1, H: 2.0, deck: 1.0, t: 2.5, rate: 3.2, min: 300 },
    { id: '6.8', name: '6.8米高栏', kind: 'rail', L: 6.8, W: 2.4, deck: 1.35, t: 10, rate: 5.0, min: 600 },
    { id: '7.6', name: '7.6米高栏', kind: 'rail', L: 7.6, W: 2.4, deck: 1.35, t: 12, rate: 5.6, min: 700 },
    { id: '9.6', name: '9.6米高栏', kind: 'rail', L: 9.6, W: 2.4, deck: 1.4, t: 18, rate: 6.8, min: 900 },
    { id: '13', name: '13米高栏', kind: 'rail', L: 13, W: 2.45, deck: 1.45, t: 32, rate: 8.5, min: 1200 },
    { id: '17.5', name: '17.5米平板', kind: 'flat', L: 17.5, W: 3.0, deck: 1.3, t: 32, rate: 10, min: 1500 },
  ];
  const PRICE_NOTE = '参考价：2026年12月国内整车(单程、含油费过路费)市场均价，各地差别大，以实际询价为准；改过的价格保存在本机浏览器';
  const PAL = ['#4f8ef7', '#f2994a', '#27ae60', '#bb6bd9', '#eb5757', '#2d9cdb', '#c9a227', '#16a085'];
  const LIMIT_H = 4.0;                                                  // GB1589 车货总高 4m
  const LS = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || 'null'); localStorage.setItem(k, JSON.stringify(v)); } catch (e) { return null; } return v; };
  const st = { sel: null, qty: {}, km: +(LS('rkShipKm') || 300), gap: +(LS('rkShipGap') || 100), trucks: null, units: {}, plan: null, anim: null };
  const trucks = () => (st.trucks = st.trucks || (LS('rkShipTrucks') || TRUCKS0).map((t) => ({ ...t })));
  const maxH = (t) => (t.kind === 'box' ? t.H : LIMIT_H - t.deck);
  const tcost = (t, km) => Math.max(t.min, t.rate * km);
  const money = (x) => '¥' + Math.round(x).toLocaleString('zh-CN');

  // ---------- 设备数据 ----------
  async function unitOf(code) {
    if (st.units[code]) return st.units[code];
    const [b, inst] = await Promise.all([U().book(code), fetch('/d/' + code + '/inst.json').then((r) => (r.ok ? r.json() : null)).catch(() => null)]);
    let L = 0, W = 0, H = 0;
    if (inst && inst.bbox) { const [a, c] = inst.bbox; L = c[0] - a[0]; H = c[1] - a[1]; W = c[2] - a[2]; if (inst.upAxis === "Z") [H,W]=[W,H]; }
    if (W > L) [L, W] = [W, L];
    const roll = (n, top) => (n.uw && !top ? n.uw : (n.kids || []).reduce((s, k) => s + roll(k) * (k.q || 1), 0));
    const kg = b.tree.uw || roll(b.tree, true);
    return (st.units[code] = { L: Math.round(L), W: Math.round(W), H: Math.round(H), kg: Math.round(kg), est: !b.tree.uw, ok: L > 0 });
  }

  // ---------- 排车：MaxRects 平面排布(车厢地板)，按载重、限高检查 ----------
  function Bin(t, gap) {
    const BL = t.L * 1000 + gap, BW = t.W * 1000 + gap;
    return { t, BL, BW, free: [{ x: 0, y: 0, w: BL, h: BW }], items: [], kg: 0 };
  }
  function place(bin, it, gap) {
    if (it.H > maxH(bin.t) * 1000 || bin.kg + it.kg > bin.t.t * 1000) return false;
    let best = null;
    for (const r of bin.free) for (const [w, h, rot] of [[it.L + gap, it.W + gap, 0], [it.W + gap, it.L + gap, 1]]) {
      if (w > r.w || h > r.h) continue;
      const s = Math.min(r.w - w, r.h - h), s2 = r.x * 3 + r.y;        // 短边剩余最少，其次靠车头、靠一侧
      if (!best || s < best.s || (s === best.s && s2 < best.s2)) best = { s, s2, x: r.x, y: r.y, w, h, rot };
    }
    if (!best) return false;
    const P = { x: best.x, y: best.y, w: best.w, h: best.h };
    const nf = [];
    for (const r of bin.free) {
      if (P.x >= r.x + r.w || P.x + P.w <= r.x || P.y >= r.y + r.h || P.y + P.h <= r.y) { nf.push(r); continue; }
      if (P.x > r.x) nf.push({ x: r.x, y: r.y, w: P.x - r.x, h: r.h });
      if (P.x + P.w < r.x + r.w) nf.push({ x: P.x + P.w, y: r.y, w: r.x + r.w - P.x - P.w, h: r.h });
      if (P.y > r.y) nf.push({ x: r.x, y: r.y, w: r.w, h: P.y - r.y });
      if (P.y + P.h < r.y + r.h) nf.push({ x: r.x, y: P.y + P.h, w: r.w, h: r.y + r.h - P.y - P.h });
    }
    bin.free = nf.filter((a, i) => !nf.some((b, j) => j !== i && a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h && (j < i || a.x !== b.x || a.y !== b.y || a.w !== b.w || a.h !== b.h)));
    bin.items.push({ ...it, x: best.x, y: best.y, rot: best.rot, l: best.rot ? it.W : it.L, w: best.rot ? it.L : it.W });
    bin.kg += it.kg; return true;
  }
  function packAll(items, t, gap) {                                      // 大件先放(面积降序)，放不下开新车
    const bins = [];
    for (const it of [...items].sort((a, b) => b.L * b.W - a.L * a.W || b.kg - a.kg)) {
      if (!bins.some((b) => place(b, it, gap))) { const b = Bin(t, gap); if (!place(b, it, gap)) return null; bins.push(b); }
    }
    return bins;
  }
  function plan(items, km, gap) {
    const T = trucks(); const fits = (it) => T.some((t) => packAll([it], t, gap));
    const over = items.filter((it) => !fits(it)), ok = items.filter((it) => fits(it));
    let best = null;
    for (const t of T) {
      const bins = packAll(ok, t, gap); if (!bins) continue;
      const out = bins.map((b) => {                                     // 每一车再试换成更便宜的车型
        let pick = b;
        for (const u of T) { if (tcost(u, km) >= tcost(pick.t, km)) continue; const r = packAll(b.items.map(strip), u, gap); if (r && r.length === 1) pick = r[0]; }
        return pick;
      });
      const cost = out.reduce((s, b) => s + tcost(b.t, km), 0);
      if (!best || cost < best.cost - 0.5 || (Math.abs(cost - best.cost) <= 0.5 && out.length < best.bins.length)) best = { bins: out, cost };
    }
    if (best) best.bins.forEach(center);
    return { bins: best ? best.bins : [], cost: best ? best.cost : 0, over };
  }
  const strip = (i) => ({ key: i.key, code: i.code, n: i.n, L: i.L, W: i.W, H: i.H, kg: i.kg, ci: i.ci });
  function center(b) {                                                  // 货物整体居中：重心落在车厢中部，左右对称
    if (!b.items.length) return;
    const x1 = Math.max(...b.items.map((i) => i.x + i.l)), y1 = Math.max(...b.items.map((i) => i.y + i.w));
    const gx = b.items.reduce((s, i) => s + (i.x + i.l / 2) * i.kg, 0) / b.kg;
    const L = b.t.L * 1000, W = b.t.W * 1000;
    const dx = Math.max(0, Math.min(L - x1, L * 0.5 - gx)), dy = Math.max(0, (W - y1) / 2);
    b.items.forEach((i) => { i.x += dx; i.y += dy; });
    b.cg = (gx + dx) / L;
  }

  // ---------- 页面 ----------
  async function page(root, code, preset) {
    const route=location.hash;
    const { esc } = U(); const training=!!RK.projects.find(p=>p.code===code)?.training;
    const P=RK.projects.filter(p=>!!p.training===training && !p.development);
    if(st.sel && [...st.sel].some(c=>!P.some(p=>p.code===c))) st.sel=null;
    if (preset) st.sel = new Set(decodeURIComponent(preset).split(',').filter((c) => P.some((p) => p.code === c)));   // 链接带项目：#/ship/<当前>/<代号,代号>
    if (!st.sel) { st.sel = new Set([code]); }
    P.forEach((p) => { if (st.qty[p.code] == null) st.qty[p.code] = p.sets || 1; });
    root.innerHTML = `<style>${CSS}</style><div class="shp"><aside class="sp">
      <h2>运输 · 装车方案与运费估算</h2>
      <div class="card"><h3>1. 选择要发货的项目</h3><div id="spl" class="mute">读取三维外形…</div></div>
      <div class="card"><h3>2. 路程</h3><div class="row"><label>运输距离 <input id="skm" type="number" min="1" value="${st.km}"> 公里</label><label title="设备之间留的间隙，绑扎、吊装、垫木用">件间距 <input id="sgap" type="number" min="0" step="10" value="${st.gap}"> mm</label></div></div>
      <div class="card" id="sres"></div>
      <details class="card"><summary><b>车型与运价</b>（可改）</summary><div id="stk"></div><div class="mute sm">${PRICE_NOTE}</div><button class="btn sm ghost" id="srst">恢复默认价格</button></details>
    </aside><section class="sv"><div class="cv" id="scv"></div><div class="sbar"><button id="splay" class="hot">▶ 装车演示</button><button id="sgo">🚚 发车</button><button id="stop">俯视</button><button id="siso">轴测</button><span id="sinfo"></span></div></section></div>`;
    const $ = (s) => root.querySelector(s);
    const units = await Promise.all(P.map((p) => unitOf(p.code).catch(() => ({ ok: false }))));
    if (route!==location.hash) return;
    const drawList = () => {
      $('#spl').innerHTML = `<table class="sm"><tr><th></th><th>项目</th><th>外形 长×宽×高 mm</th><th>单台kg</th><th>台数</th></tr>${P.map((p, i) => { const u = units[i];
        return `<tr><td><input type="checkbox" data-c="${p.code}" ${st.sel.has(p.code) ? 'checked' : ''} ${u.ok ? '' : 'disabled'}></td><td><i class="sw" style="background:${PAL[i % PAL.length]}"></i><b>${p.code}</b><br><span class="mute">${esc((p.short || p.name).replace(/（.*$/, ''))}</span></td><td class="n">${u.ok ? `${u.L}×${u.W}×${u.H}` : '没有三维'}</td><td class="n">${u.ok ? u.kg + (u.est ? '<sup title="BOM 没写整机重量，按一级件累加估算">估</sup>' : '') : ''}</td><td><input class="sq" type="number" min="0" data-q="${p.code}" value="${st.qty[p.code]}"></td></tr>`; }).join('')}</table>`;
    };
    const drawTrucks = () => {
      $('#stk').innerHTML = `<table class="sm"><tr><th>车型</th><th>车厢长×宽 m</th><th>可装高 m</th><th>载重 t</th><th>元/公里</th><th>起步价</th></tr>${trucks().map((t, i) => `<tr><td>${esc(t.name)}</td><td class="n">${t.L}×${t.W}</td><td class="n">${maxH(t).toFixed(2)}</td><td class="n">${t.t}</td><td><input data-ti="${i}" data-k="rate" type="number" step="0.1" value="${t.rate}"></td><td><input data-ti="${i}" data-k="min" type="number" step="50" value="${t.min}"></td></tr>`).join('')}</table>`;
    };
    const calc = () => {
      const items = [];
      P.forEach((p, i) => { const u = units[i]; if (!st.sel.has(p.code) || !u.ok) return; for (let k = 0; k < (+st.qty[p.code] || 0); k++) items.push({ key: p.code + '#' + (k + 1), code: p.code, n: k + 1, L: u.L, W: u.W, H: u.H, kg: u.kg, ci: i }); });
      const r = (st.plan = plan(items, st.km, st.gap)); const km = st.km;
      const tkg = items.reduce((s, i) => s + i.kg, 0);
      $('#sres').innerHTML = !items.length ? '<h3>3. 方案</h3><div class="mute">先勾选项目</div>' : `<h3>3. 推荐方案</h3>
        <div class="big"><div><em>车辆</em><b>${r.bins.length} 辆</b><span>${summary(r.bins)}</span></div><div><em>总运费(估)</em><b>${money(r.cost)}</b><span>${km} 公里</span></div><div><em>平均每公里</em><b>¥${(r.cost / km).toFixed(2)}</b><span>每吨公里 ${(r.cost / km / Math.max(tkg / 1000, 0.001)).toFixed(2)} 元</span></div></div>
        <div class="mute sm">共 ${items.length} 台，${(tkg / 1000).toFixed(2)} 吨。设备直立、不叠放，只允许水平转向；已比较全部车型和混合车队，取总运费最低。</div>
        ${r.over.length ? `<div class="warn">⚠ ${r.over.map((i) => i.key).join('、')} 超出所有车型(超高/超宽/超重)，需特种车或拆运</div>` : ''}
        ${r.bins.map((b, k) => binCard(b, k, km)).join('')}`;
      const sig = r.bins.map((b) => b.t.id + ':' + b.items.map((i) => i.key + '@' + i.x + ',' + i.y + i.rot).join('|')).join('/');
      if (sig !== st.sig || !st.anim || !document.body.contains(st.anim.r.domElement)) { st.sig = sig; build3d(r.bins); playLoad(); }   // 只有方案变了才重新装车演示
    };
    drawList(); drawTrucks(); calc();
    $('#spl').onchange = (e) => { const c = e.target.dataset.c, q = e.target.dataset.q; if (c) e.target.checked ? st.sel.add(c) : st.sel.delete(c); if (q) st.qty[q] = Math.max(0, +e.target.value || 0); calc(); };
    $('#skm').oninput = (e) => { st.km = Math.max(1, +e.target.value || 1); LS('rkShipKm', st.km); calc(); };
    $('#sgap').onchange = (e) => { st.gap = Math.max(0, +e.target.value || 0); LS('rkShipGap', st.gap); calc(); };
    $('#stk').onchange = (e) => { const i = e.target.dataset.ti; if (i == null) return; trucks()[i][e.target.dataset.k] = +e.target.value; LS('rkShipTrucks', trucks()); calc(); };
    $('#srst').onclick = () => { st.trucks = null; LS('rkShipTrucks', null); drawTrucks(); calc(); };
    $('#splay').onclick = playLoad; $('#sgo').onclick = drive; $('#stop').onclick = () => view('top'); $('#siso').onclick = () => view('iso');
  }
  const summary = (bins) => { const m = {}; bins.forEach((b) => (m[b.t.name] = (m[b.t.name] || 0) + 1)); return Object.entries(m).map(([k, v]) => `${k}×${v}`).join(' + '); };
  function binCard(b, k, km) {                                         // 每车：装车俯视示意 + 利用率 + 运费
    const L = b.t.L * 1000, W = b.t.W * 1000, s = 300 / L, h = W * s;
    const area = b.items.reduce((a, i) => a + i.l * i.w, 0) / (L * W);
    const svg = `<svg viewBox="-4 -14 ${300 + 34} ${h + 30}" width="100%" style="max-height:130px"><rect x="300" y="0" width="26" height="${h}" rx="4" fill="#9aa4b5"/><text x="313" y="${h / 2 + 4}" font-size="9" fill="#fff" text-anchor="middle">车头</text><rect x="0" y="0" width="300" height="${h}" fill="#f3f5f8" stroke="#8792a6"/>${b.items.map((i) => `<rect x="${300 - (i.x + i.l) * s}" y="${i.y * s}" width="${i.l * s}" height="${i.w * s}" fill="${PAL[i.ci % PAL.length]}" fill-opacity=".8" stroke="#333" stroke-width=".5"/><text x="${300 - (i.x + i.l / 2) * s}" y="${(i.y + i.w / 2) * s + 3}" font-size="${Math.min(8, i.l * s / 5.2).toFixed(1)}" text-anchor="middle" fill="#fff">${i.code.slice(-4)}#${i.n}</text>`).join('')}<text x="150" y="-4" font-size="8" fill="#6b7486" text-anchor="middle">${b.t.L} m</text></svg>`;
    return `<div class="trk"><div class="th"><b>第 ${k + 1} 车 · ${b.t.name}</b><span>${money(tcost(b.t, km))}</span></div>${svg}<div class="mute sm">${b.items.map((i) => `${i.code}#${i.n}`).join('、')}　|　载重 ${(b.kg / 1000).toFixed(2)}/${b.t.t} t　地板占用 ${Math.round(area * 100)}%　重心距车头 ${Math.round((b.cg || 0.5) * 100)}% 车长</div></div>`;
  }

  // ---------- 三维动画 ----------
  function build3d(bins) {
    const el = document.getElementById('scv'); if (!el || !window.THREE) return;
    const T = THREE; let A = st.anim;
    if (!A || !el.contains(A.r.domElement)) {
      if (A) A.dead = true;
      const r = new T.WebGLRenderer({ antialias: true }); r.setPixelRatio(Math.min(devicePixelRatio, 2)); el.appendChild(r.domElement);
      const sc = new T.Scene(); sc.background = new T.Color('#1c2230'); sc.fog = new T.Fog('#1c2230', 60, 160);
      const cam = new T.PerspectiveCamera(40, 1, 0.1, 500); const ctl = new T.OrbitControls(cam, r.domElement); ctl.enableDamping = true;
      sc.add(new T.HemisphereLight('#dfe8ff', '#3a3f48', 0.9)); const dl = new T.DirectionalLight('#fff', 0.8); dl.position.set(10, 20, 8); sc.add(dl);
      const road = new T.Mesh(new T.PlaneGeometry(600, 26), new T.MeshStandardMaterial({ color: '#3b4150' })); road.rotation.x = -Math.PI / 2; sc.add(road);
      const dash = new T.Group(); for (let x = -300; x < 300; x += 6) { const m = new T.Mesh(new T.PlaneGeometry(3, 0.15), new T.MeshBasicMaterial({ color: '#d9dee8' })); m.rotation.x = -Math.PI / 2; m.position.set(x, 0.01, 0); dash.add(m); } sc.add(dash);
      const ground = new T.Mesh(new T.PlaneGeometry(600, 300), new T.MeshStandardMaterial({ color: '#27303f' })); ground.rotation.x = -Math.PI / 2; ground.position.y = -0.02; sc.add(ground);
      A = st.anim = { r, sc, cam, ctl, dash, fleet: new T.Group(), t0: 0, mode: 'idle', dead: false };
      sc.add(A.fleet);
      const loop = () => { if (A.dead || !document.body.contains(r.domElement)) { r.dispose(); A.dead = true; return; } requestAnimationFrame(loop); resize(A, el); tick(A); ctl.update(); r.render(sc, cam); };
      loop();
    }
    A.fleet.clear(); A.boxes = []; A.wheels = []; A.fleet.position.x = 0; A.mode = 'idle';
    let z = 0; const lanes = [];
    bins.forEach((b) => { lanes.push(z); z -= b.t.W + 3.2; });
    const shift = -(lanes[lanes.length - 1] || 0) / 2;
    bins.forEach((b, k) => A.fleet.add(truck(A, b, lanes[k] + shift)));
    A.span = Math.max(11, ...bins.map((b) => b.t.L + 5), Math.abs(z) + 4); view('iso');
    const info = document.getElementById('sinfo'); if (info) info.textContent = bins.length ? `${bins.length} 辆车 · 拖动旋转 · 滚轮缩放` : '';
  }
  function truck(A, b, z) {
    const T = THREE; const g = new T.Group(); const L = b.t.L, W = b.t.W, d = b.t.deck;
    const mat = (c, o) => new T.MeshStandardMaterial({ color: c, roughness: 0.7, metalness: 0.1, transparent: o != null, opacity: o == null ? 1 : o });
    const box = (w, h, l, c, x, y, zz, o) => { const m = new T.Mesh(new T.BoxGeometry(w, h, l), mat(c, o)); m.position.set(x, y, zz); g.add(m); return m; };
    box(L, 0.12, W, '#59606e', L / 2, d - 0.06, 0);                    // 车厢地板(车尾 x=0，车头朝 +x)
    box(L + 2.6, 0.3, 0.9, '#2b2f36', (L + 2.6) / 2, d - 0.35, 0);     // 大梁
    box(2.3, 2.5, W, '#d8dde6', L + 1.35, 0.55 + 1.25, 0);              // 驾驶室
    box(0.05, 1.0, W * 0.86, '#203040', L + 2.51, 2.25, 0);             // 挡风玻璃
    if (b.t.kind === 'rail') { const hr = 0.8; for (const s of [-1, 1]) box(L, hr, 0.05, '#8fa3bf', L / 2, d + hr / 2, s * W / 2, 0.35); box(0.05, hr, W, '#8fa3bf', 0, d + hr / 2, 0, 0.35); box(0.05, hr, W, '#8fa3bf', L, d + hr / 2, 0, 0.35); }
    if (b.t.kind === 'box') { const e = new T.LineSegments(new T.EdgesGeometry(new T.BoxGeometry(L, b.t.H, W)), new T.LineBasicMaterial({ color: '#9fb4d6' })); e.position.set(L / 2, d + b.t.H / 2, 0); g.add(e); box(L, b.t.H, W, '#9fb4d6', L / 2, d + b.t.H / 2, 0, 0.08); }
    const wx = L > 7 ? [1.0, 2.2, L + 1.6] : [1.2, L + 1.6];
    for (const x of wx) for (const s of [-1, 1]) { const w = new T.Mesh(new T.CylinderGeometry(0.5, 0.5, 0.35, 20), mat('#15171b')); w.rotation.x = Math.PI / 2; w.position.set(x, 0.5, s * (W / 2 - 0.15)); g.add(w); A.wheels.push(w); }
    for (const i of b.items) {                                          // 设备：项目颜色 + 外框线 + 标签
      const l = i.l / 1000, w = i.w / 1000, h = i.H / 1000; const c = PAL[i.ci % PAL.length];
      const m = new T.Mesh(new T.BoxGeometry(l, h, w), mat(c)); m.add(new T.LineSegments(new T.EdgesGeometry(m.geometry), new T.LineBasicMaterial({ color: '#111' })));
      const lab = label(`${i.code.slice(-4)}#${i.n}`); lab.position.set(0, h / 2 + 0.35, 0); m.add(lab);
      const tx = L - i.x / 1000 - l / 2, tz = i.y / 1000 + w / 2 - W / 2; const ty = d + h / 2;
      m.position.set(tx, ty + 8, tz); m.visible = false; g.add(m); A.boxes.push({ m, ty });
    }
    g.position.set(-L / 2 - 1.3, 0, z); return g;
  }
  function label(s) {
    const c = document.createElement('canvas'); c.width = 256; c.height = 64; const x = c.getContext('2d');
    x.fillStyle = 'rgba(15,23,36,.85)'; x.fillRect(0, 0, 256, 64); x.fillStyle = '#fff'; x.font = 'bold 34px sans-serif'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(s, 128, 33);
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false })); sp.scale.set(1.4, 0.35, 1); return sp;
  }
  function resize(A, el) { const w = el.clientWidth, h = el.clientHeight; if (A.w === w && A.h === h) return; A.w = w; A.h = h; A.r.setSize(w, h); A.cam.aspect = w / Math.max(h, 1); A.cam.updateProjectionMatrix(); }
  function view(k) {
    const A = st.anim; if (!A) return; const s = A.span || 10;
    if (k === 'top') A.cam.position.set(0.01, s * 1.9, 0.01); else A.cam.position.set(s * 0.75, s * 0.8, s * 1.15);
    const fx = A.fleet.position.x; A.cam.position.x += fx; A.ctl.target.set(fx, 1.2, 0); A.cam.lookAt(fx, 1.2, 0);
  }
  function playLoad() { const A = st.anim; if (!A) return; A.fleet.position.x = 0; A.dash.position.x = 0; A.mode = 'load'; A.t0 = performance.now(); A.boxes.forEach((b) => { b.m.visible = false; b.m.position.y = b.ty + 8; }); }
  function drive() { const A = st.anim; if (!A) return; if (A.mode === 'load') A.boxes.forEach((b) => { b.m.visible = true; b.m.position.y = b.ty; }); A.mode = 'drive'; A.t0 = performance.now(); A.v = 0; }
  const ease = (t) => 1 - Math.pow(1 - Math.min(Math.max(t, 0), 1), 3);
  function tick(A) {
    const t = (performance.now() - A.t0) / 1000;
    if (A.mode === 'load') {                                            // 吊装：一台一台落到车上
      A.boxes.forEach((b, i) => { const u = (t - i * 0.6) / 0.7; b.m.visible = u > 0; b.m.position.y = b.ty + 8 * (1 - ease(u)); });
      if (t > A.boxes.length * 0.6 + 1.6) drive();
    } else if (A.mode === 'drive') {                                    // 发车：车队加速，路面后退，轮子转
      const v = Math.min(t * 6, 18); const dt = 1 / 60;
      A.dash.position.x = (A.dash.position.x - v * dt) % 6; A.wheels.forEach((w) => (w.rotation.y += v * dt / 0.5));
      const nx = Math.min(t * t * 0.8, 40), dx = nx - A.fleet.position.x; A.fleet.position.x = nx;   // 镜头跟车
      A.cam.position.x += dx; A.ctl.target.x += dx;
      if (t > 7.5) { A.mode = 'idle'; }
    }
  }
  const CSS = `.shp{display:grid;grid-template-columns:470px 1fr;height:100%}.shp .sp{overflow:auto;padding:12px;background:var(--bg)}.shp h2{margin:2px 0 10px;font-size:17px}
    .shp .card{background:#fff;border:1px solid var(--ln);border-radius:8px;padding:10px 12px;margin-bottom:10px}.shp h3{margin:0 0 8px;font-size:14px}.shp table{width:100%;border-collapse:collapse}.shp th,.shp td{padding:4px 5px;border-bottom:1px solid #f0f2f5;text-align:left;vertical-align:middle}.shp td.n{text-align:right;white-space:nowrap}
    .shp input[type=number]{width:64px;padding:3px 5px;border:1px solid var(--ln);border-radius:5px;font:inherit}.shp .row{display:flex;gap:16px;flex-wrap:wrap}.shp .sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}
    .shp .big{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:8px}.shp .big>div{background:#f5f8ff;border-radius:8px;padding:8px}.shp .big em{display:block;font-style:normal;color:var(--mu);font-size:12px}.shp .big b{display:block;font-size:20px;color:var(--ac)}.shp .big span{font-size:11.5px;color:var(--mu)}
    .shp .trk{border-top:1px dashed var(--ln);padding-top:8px;margin-top:8px}.shp .trk .th{display:flex;justify-content:space-between;margin-bottom:4px}.shp .mute{color:var(--mu)}.shp summary{cursor:pointer}.shp details .btn{margin-top:6px}
    .shp .sv{position:relative;background:var(--dk);min-width:0}.shp .sv .cv{position:absolute;inset:0}.shp .sbar{position:absolute;left:10px;top:10px;display:flex;gap:6px;align-items:center;color:#c9d1de;font-size:12px}
    .shp .sbar button{background:rgba(20,26,38,.85);color:#dfe5ee;border:1px solid #344058;border-radius:5px;padding:4px 10px}.shp .sbar button.hot{background:#2f6fe4;border-color:#2f6fe4}
    @media (max-width:900px){.shp{grid-template-columns:1fr;grid-template-rows:auto 360px;overflow:auto}.shp .sp{overflow:visible}}`;
  window.RKSHIP = { page, plan, _st: st };
})();
