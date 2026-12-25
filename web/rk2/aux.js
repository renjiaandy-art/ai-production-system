/* AI生产系统：拍照识别(库存单/铭牌)、加工设备与能力检查、新建项目导入 —— 识别全部在本机离线完成 */
(function () {
  const U = () => window.RKU;
  const api = async (p, body, method) => { const r = await fetch('/api' + p, { method: method || (body !== undefined && body !== null ? 'POST' : 'GET'), headers: body instanceof Blob || body instanceof ArrayBuffer ? {} : { 'content-type': 'application/json' }, body: body instanceof Blob || body instanceof ArrayBuffer ? body : body != null ? JSON.stringify(body) : undefined }); const j = await r.json().catch(() => ({})); if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status)); return j; };
  // ---------- 拍照 → 文字行 ----------
  async function shrink(file, max = 2400) {
    const img = await new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = URL.createObjectURL(file); });
    const k = Math.min(1, max / Math.max(img.width, img.height)); const c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); return await new Promise((ok) => c.toBlob(ok, 'image/jpeg', 0.9));
  }
  async function ocr(file) { const b = await shrink(file); const j = await api('/svc/ocr?ext=jpg', b); return j.lines || []; }
  function rows(lines) {                     // 按行聚合（Vision 坐标：左下为原点、0~1）
    const ls = lines.filter((l) => l.t && l.t.trim()).map((l) => ({ ...l, cy: l.y + l.h / 2 })).sort((a, b) => b.cy - a.cy); const out = [];
    for (const l of ls) { const r = out.find((r) => Math.abs(r.cy - l.cy) < Math.max(r.h, l.h) * 0.6); if (r) { r.items.push(l); r.h = Math.max(r.h, l.h); } else out.push({ cy: l.cy, h: l.h, items: [l] }); }
    return out.map((r) => r.items.sort((a, b) => a.x - b.x).map((x) => x.t.trim()).join(' '));
  }
  const pick = (re, s) => { const m = s.match(re); return m ? m : null; };
  function parseStockRow(s0) {
    const s = s0.replace(/[×xX＊*]/g, '*').replace(/[Φφ∅]/g, 'Ø').replace(/，/g, ',').replace(/\s+/g, ' ');
    const grade = (pick(/(Q2\d{2}[A-E]?|Q3\d{2}[A-E]?|S?304L?|316L?|201|45#?|40Cr|65Mn|Q345[A-E]?)/i, s) || [])[1] || '';
    const qs = [...s.matchAll(/(\d+(?:\.\d+)?)\s*(张|块|根|支|件|个|套|kg|KG|吨)/g)]; const qm = qs.length ? qs[qs.length - 1] : null;
    let qty = qm ? +qm[1] : null, unit = qm ? qm[2] : '';
    const nums = (s.match(/\d+(?:\.\d+)?/g) || []).map(Number);
    let type = null, spec = '', L = 0, W = 0;
    if (/钢板|铁板|板材|中板|薄板|花纹板|δ|\bt\s*=?\s*\d/i.test(s) || /\d+(\.\d+)?\s*(mm)?\s*\*\s*\d{3,4}\s*\*\s*\d{3,5}/.test(s)) {
      type = 'plate'; const m = pick(/(?:δ|t\s*=?\s*)(\d+(?:\.\d+)?)/i, s) || pick(/(\d+(?:\.\d+)?)\s*(?:mm|MM)?\s*\*\s*(\d{3,4})\s*\*\s*(\d{3,5})/, s);
      if (m) spec = m[1]; if (!spec) { const t = [...s.matchAll(/(\d+(?:\.\d+)?)\s*(?:mm|MM|毫米|厚)/g)].map((x) => +x[1]).find((x) => x > 0 && x < 200); if (t) spec = String(t); }
      const d = pick(/(\d{3,5})\s*\*\s*(\d{3,5})/, s); if (d) { L = Math.max(+d[1], +d[2]); W = Math.min(+d[1], +d[2]); }
    } else if (/方管|矩管|矩形管|方矩管|角钢|槽钢|扁钢|工字钢|H型钢|圆管|无缝管|焊管|钢管/.test(s)) {
      type = 'profile'; const kind = (s.match(/方管|矩管|矩形管|方矩管|角钢|槽钢|扁钢|工字钢|H型钢|圆管|无缝管|焊管|钢管/) || [''])[0].replace(/矩形管|矩管|方管/, '方矩管');
      const d = pick(/(\d+(?:\.\d+)?(?:\*\d+(?:\.\d+)?){1,2})/, s); spec = (kind + ' ' + (d ? d[1].replace(/\*/g, 'X') : '')).trim();
      const l = nums.find((n) => n >= 1000 && n <= 12000); L = l || 6000;
    } else if (/圆钢|棒料|圆棒|方钢|Ø\s*\d/.test(s)) {
      type = 'bar'; const d = pick(/Ø\s*(\d+(?:\.\d+)?)/, s) || pick(/(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:圆钢|圆棒)/, s); spec = d ? 'Ø' + d[1] : ''; const l = nums.find((n) => n >= 1000 && n <= 12000); L = l || 6000;
    } else if (/螺栓|螺母|螺钉|垫圈|垫片|轴承|链条|链轮|电机|减速机|开关|接头|阀|密封|弹簧|销/.test(s)) {
      type = 'item'; const nm = (s.match(/[一-鿿]{2,}/) || [''])[0]; const sp = (pick(/(M\d+(?:\*\d+)?|\d{4,5}[A-Z0-9-]*)/, s) || ['', ''])[1];
      return { type, grade: nm, spec: sp, L: 0, W: 0, qty: qty || 0, unit: unit || '件', raw: s0 };
    }
    if (!type) return null;
    if (qty == null) { const q = nums.filter((n) => Number.isInteger(n) && n > 0 && n < 10000 && n !== +spec && n !== L && n !== W).pop(); qty = q || 0; }
    return { type, grade: grade.toUpperCase().replace('S304', '304'), spec, L, W, qty, unit: unit || { plate: '张', profile: '根', bar: '根' }[type], raw: s0 };
  }
  const norm = (s) => String(s || '').toUpperCase().replace(/[\s×*X]/g, 'X').replace(/MM/g, '').replace(/方矩管|方管|矩管/, 'TUBE');
  async function stockPhoto(main, rerender, S) {
    const inp = document.createElement('input'); inp.type = 'file'; inp.accept = 'image/*'; inp.multiple = true; inp.setAttribute('capture', 'environment');
    inp.onchange = async () => {
      const d = document.createElement('div'); d.className = 'mask'; d.innerHTML = '<div class="box wide"><h3>拍照导入库存</h3><p class="sm">正在本机识别图片里的文字…（不联网，一张约 10~20 秒）</p></div>'; document.body.appendChild(d);
      try {
        let all = [];
        for (const f of inp.files) { const ls = await ocr(f); all = all.concat(rows(ls)); }
        const recs = all.map(parseStockRow).filter(Boolean);
        const items = (S && S.items) || [];
        const match = (r) => items.find((s) => s.type === r.type && (r.type === 'plate' ? (String(s.spec) === String(r.spec) && (!r.grade || norm(s.grade) === norm(r.grade))) : norm(s.spec) === norm(r.spec) || (r.type === 'item' && norm(s.grade + s.spec) === norm(r.grade + r.spec))));
        const { esc } = U(); const TN = { plate: '钢板', profile: '型材', bar: '圆钢/棒料', item: '外购/标准件' };
        d.innerHTML = `<div class="box wide"><h3>拍照导入库存：识别到 ${recs.length} 行</h3><p class="sm">核对一下识别结果（可以直接改），勾选的行点「确认入库」。已有同规格库存的会累加数量，没有的新建一条。</p>
          <div style="max-height:60vh;overflow:auto"><table class="grid"><thead><tr><th></th><th>类别</th><th>名称/材质</th><th>规格(板厚)</th><th>长</th><th>宽</th><th>数量</th><th>单位</th><th>处理</th><th class="sm">原文</th></tr></thead><tbody>
          ${recs.map((r, i) => { const m = match(r); return `<tr data-i="${i}"><td><input type="checkbox" checked></td><td><select name="type">${Object.entries(TN).map(([k, v]) => `<option value="${k}" ${k === r.type ? 'selected' : ''}>${v}</option>`).join('')}</select></td><td><input name="grade" value="${esc(r.grade)}" size="8"></td><td><input name="spec" value="${esc(r.spec)}" size="10"></td><td><input name="L" value="${r.L || ''}" size="5"></td><td><input name="W" value="${r.W || ''}" size="5"></td><td><input name="qty" value="${r.qty}" size="4"></td><td><input name="unit" value="${esc(r.unit)}" size="2"></td><td class="sm">${m ? '入库到已有 #' + m.id : '新建'}</td><td class="sm">${esc(r.raw)}</td></tr>`; }).join('') || '<tr><td colspan="10" class="em">没有认出库存行。请拍清楚一点（正对、光线均匀），或者手动录入。</td></tr>'}
          </tbody></table></div>${all.length ? `<details><summary class="sm">识别出的全部文字（${all.length} 行）</summary><pre class="sm" style="white-space:pre-wrap">${esc(all.join('\n'))}</pre></details>` : ''}
          <div class="row"><span class="grow"></span><button class="btn sm ghost" id="x">取消</button><button class="btn sm" id="ok">确认入库</button></div></div>`;
        d.querySelector('#x').onclick = () => d.remove();
        d.querySelector('#ok').onclick = async () => {
          const add = [], mv = [];
          d.querySelectorAll('tbody tr[data-i]').forEach((tr) => {
            if (!tr.querySelector('input[type=checkbox]').checked) return; const v = Object.fromEntries([...tr.querySelectorAll('[name]')].map((x) => [x.name, x.value]));
            const r = { type: v.type, grade: v.grade, spec: v.spec, L: +v.L || 0, W: +v.W || 0, qty: +v.qty || 0, unit: v.unit }; const m = match(r);
            if (m) mv.push({ id: m.id, kind: 'in', qty: r.qty, note: '拍照导入' }); else add.push({ ...r, note: '拍照导入' });
          });
          for (const x of mv) await api('/stock/move', x);
          if (add.length) await api('/stock/batch', { items: add });
          d.remove(); rerender();
        };
      } catch (e) { d.innerHTML = `<div class="box"><h3>识别失败</h3><p>${U().esc(e.message)}</p><div class="row"><span class="grow"></span><button class="btn sm" onclick="this.closest('.mask').remove()">关闭</button></div></div>`; }
    };
    inp.click();
  }
  // ---------- 加工设备 ----------
  const EK = { LASER: '激光切割机', TUBE: '激光切管机', BEND: '折弯机', SAW: '锯床', TURN: '车床', MILL: '铣床/加工中心', DRILL: '钻床', WELD: '焊机', FLAME: '火焰/等离子切割', ROLL: '卷板机', OTHER: '其它' };
  // 光纤激光功率(kW) → 碳钢/不锈钢最大切割厚度(mm)，常见设备经验值（可在设备里手动改）
  const LASER_T = [[1, 10, 4], [1.5, 14, 5], [2, 16, 6], [3, 20, 8], [4, 22, 10], [6, 25, 16], [8, 30, 20], [10, 35, 25], [12, 40, 30], [15, 45, 35], [20, 50, 40], [30, 60, 50]];
  function parsePlate(text) {
    const s = text.replace(/[：:]/g, ':').replace(/\s+/g, ' '); const p = {}; let kind = 'OTHER';
    if (/切管|管材切割|TUBE|管切/i.test(s)) kind = 'TUBE'; else if (/激光|光纤|LASER|FIBER/i.test(s)) kind = 'LASER'; else if (/折弯|BRAKE|WE67|WC67|PSH|WE6\dK?/i.test(s)) kind = 'BEND';
    else if (/锯床|带锯|GB4\d{3}|GZ4\d{3}|SAW/i.test(s)) kind = 'SAW'; else if (/车床|CA61|CK61|CAK|LATHE/i.test(s)) kind = 'TURN'; else if (/铣床|加工中心|VMC|X6\d|X5\d|MILL/i.test(s)) kind = 'MILL';
    else if (/钻床|Z30|Z50|DRILL/i.test(s)) kind = 'DRILL'; else if (/焊机|NB-|MIG|TIG|WELD/i.test(s)) kind = 'WELD'; else if (/等离子|火焰|PLASMA/i.test(s)) kind = 'FLAME'; else if (/卷板|W11/i.test(s)) kind = 'ROLL';
    const model = (s.match(/(?:型号|MODEL|Model|规格)\s*:?\s*([A-Za-z0-9][A-Za-z0-9\-\/.]{2,})/) || [])[1] || (s.match(/\b([A-Z]{1,4}\d{2,5}[A-Z]?[-/]?\d{0,5}[A-Z]?)\b/) || [])[1] || '';
    const brand = (s.match(/(大族|邦德|宏山|百超|通快|TRUMPF|BYSTRONIC|迅镭|奔腾|嘉泰|亚威|金方圆|扬力|沃得|宏达|博威|上锻|天田|AMADA|济南|宁波|沈阳|大连|云南)/i) || [])[1] || '';
    const kw = s.match(/(\d+(?:\.\d+)?)\s*(?:kW|KW|千瓦)/); if (kw) p.power_kw = +kw[1];
    const ton = s.match(/(\d{2,4})\s*(?:T|吨|t)\b/); if (ton && kind === 'BEND') p.tonnage = +ton[1];
    const len = s.match(/(\d{4})\s*(?:mm)?/g); if (kind === 'BEND' && len) p.bend_len = Math.max(...len.map((x) => parseInt(x)));
    const mt = s.match(/(?:最大|max)[^0-9]{0,8}(\d+(?:\.\d+)?)\s*mm/i); if (mt) p.max_mm = +mt[1];
    const tube = s.match(/(?:管径|管材|tube)[^0-9]{0,8}(\d+)\s*[-~～]\s*(\d+)/i); if (tube) { p.tube_min = +tube[1]; p.tube_max = +tube[2]; }
    const tl = s.match(/(?:管长|长度|length)[^0-9]{0,8}(\d{4,5})/i); if (tl && kind === 'TUBE') p.tube_len = +tl[1];
    const fmt = s.match(/(\d{4})\s*[*×xX]\s*(\d{4,5})/); if (fmt && kind === 'LASER') { p.bed_w = Math.min(+fmt[1], +fmt[2]); p.bed_l = Math.max(+fmt[1], +fmt[2]); }
    if (kind === 'LASER' && p.power_kw && !p.max_t_cs) { const r = LASER_T.filter((x) => x[0] <= p.power_kw).pop(); if (r) { p.max_t_cs = r[1]; p.max_t_ss = r[2]; } }
    if (kind === 'SAW' && !p.max_dia) { const m = model.match(/G[BZ]?4\d(\d{2})/i); if (m) p.max_dia = +m[1] * 10; }
    return { kind, model, brand, params: p };
  }
  const PN = { power_kw: '功率 kW', max_t_cs: '碳钢最大厚度 mm', max_t_ss: '不锈钢最大厚度 mm', bed_l: '台面长 mm', bed_w: '台面宽 mm', tube_min: '管径下限 mm', tube_max: '管径/边长上限 mm', tube_len: '最大管长 mm', tonnage: '压力 吨', bend_len: '折弯长度 mm', max_dia: '最大锯切直径 mm', max_mm: '最大加工尺寸 mm' };
  const KP = { LASER: ['power_kw', 'max_t_cs', 'max_t_ss', 'bed_l', 'bed_w'], TUBE: ['power_kw', 'tube_min', 'tube_max', 'tube_len'], BEND: ['tonnage', 'bend_len'], SAW: ['max_dia'], TURN: ['max_mm'], MILL: ['max_mm'], DRILL: ['max_mm'], FLAME: ['max_t_cs'], ROLL: ['max_mm'], WELD: [], OTHER: ['max_mm'] };
  function capCheck(b, eq) {                 // 本项目零件 vs 本厂设备能力
    const by = (k) => eq.filter((e) => e.kind === k); const out = [];
    const L = by('LASER'); const tcs = Math.max(0, ...L.map((e) => +e.params.max_t_cs || 0)), tss = Math.max(0, ...L.map((e) => +e.params.max_t_ss || 0));
    const T = by('TUBE'); const tmax = Math.max(0, ...T.map((e) => +e.params.tube_max || 0)), tlen = Math.max(0, ...T.map((e) => +e.params.tube_len || 0));
    const Bd = by('BEND'); const blen = Math.max(0, ...Bd.map((e) => +e.params.bend_len || 0));
    const Sw = by('SAW'); const sdia = Math.max(0, ...Sw.map((e) => +e.params.max_dia || 0));
    for (const o of b.order) {
      if (!o.pn || o.k === 'assembly') continue; const rt = o.rt || []; const ss = /不锈|304|201|316/.test(o.material || '');
      if (rt.includes('LASER') && L.length && o.thickness && o.thickness > (ss ? tss : tcs)) out.push([o, `板厚 ${o.thickness} 超过本厂激光${ss ? '不锈钢' : '碳钢'}上限 ${ss ? tss : tcs}mm → 改${ss ? '等离子' : '火焰'}或外协`]);
      const nums = String(o.sz || '').toUpperCase().split(/X/).map(parseFloat).filter((x) => x > 0);
      if (rt.includes('TUBE') && T.length && nums.length && Math.max(...nums.slice(0, 2)) > tmax) out.push([o, `截面 ${o.sz} 超过切管机上限 ${tmax}mm`]);
      if (rt.includes('TUBE') && T.length && tlen && o.dim_l > tlen) out.push([o, `长度 ${o.dim_l} 超过切管机最大管长 ${tlen}mm`]);
      if (rt.includes('BEND') && Bd.length && blen && Math.min(o.dim_l || 0, o.dim_w || 1e9) > blen) out.push([o, `折弯长度可能超过折弯机 ${blen}mm（按下料短边估）`]);
      if (rt.includes('SAW') && Sw.length && nums.length && nums[0] > sdia && sdia) out.push([o, `直径 ${nums[0]} 超过锯床 ${sdia}mm`]);
    }
    return out;
  }
  async function equipPage(main, b) {
    const { esc, fmt } = U(); let E;
    try { E = await api('/equip'); } catch (e) { main.innerHTML = `<div class="page"><div class="em">读不到设备表：${esc(e.message)}</div></div>`; return; }
    const re = () => equipPage(main, b); const cap = capCheck(b, E.items);
    const groups = {}; E.items.forEach((e) => (groups[e.kind] = groups[e.kind] || []).push(e));
    main.innerHTML = `<div class="page"><h2>加工设备<small>拍铭牌自动识别型号和加工能力；系统按设备能力检查零件能不能本厂加工</small></h2>
      ${E.can ? '<div class="row"><button class="btn sm" id="ph">📷 拍铭牌添加</button><button class="btn sm ghost" id="ad">＋ 手动添加</button></div>' : ''}
      ${Object.keys(groups).length ? Object.entries(groups).map(([k, es]) => `<h3>${EK[k] || k}（${es.length}）</h3><table class="grid"><thead><tr><th>名称</th><th>品牌</th><th>型号</th><th>台数</th><th>加工能力</th><th>备注</th><th></th></tr></thead><tbody>${es.map((e) => `<tr data-id="${e.id}"><td><b>${esc(e.name || EK[e.kind])}</b></td><td>${esc(e.brand)}</td><td>${esc(e.model)}</td><td>${e.qty}</td><td class="sm">${Object.entries(e.params || {}).map(([pk, v]) => `${PN[pk] || pk} ${v}`).join('；')}</td><td class="sm">${esc(e.note)}</td><td>${E.can ? '<button class="btn sm ghost" data-ed="1">改</button>' : ''}</td></tr>`).join('')}</tbody></table>`).join('') : '<div class="em">还没有登记设备。点「拍铭牌添加」对着设备铭牌拍一张，系统会认出型号、功率和加工能力。</div>'}
      <h3>能力检查：${esc(b.name)}<small> ${cap.length ? cap.length + ' 个零件可能超出本厂设备能力' : E.items.length ? '已登记设备范围内的零件都能本厂加工' : '登记设备后自动检查'}</small></h3>
      ${(() => { const need = { LASER: '激光切割', TUBE: '切管机', BEND: '折弯', SAW: '锯床下料', TURN: '车削', MILL: '铣削' }; const miss = Object.entries(need).filter(([k]) => b.order.some((o) => (o.rt || []).includes(k)) && !E.items.some((e) => e.kind === k)); return miss.length ? `<p class="sm">本项目用到、但还没登记设备的工序：${miss.map(([k, n]) => `<b>${n}</b>（${b.order.filter((o) => (o.rt || []).includes(k)).length} 件）`).join('、')}——登记后才能检查这些零件。</p>` : ''; })()}
      ${cap.length ? `<table class="grid"><thead><tr><th>BOM序号</th><th>图号</th><th>名称</th><th>问题</th></tr></thead><tbody>${cap.map(([o, w]) => `<tr data-p="${o.p}"><td class="mono">${o.p}</td><td>${esc(U().dno(o))}</td><td>${esc(o.n)}</td><td>${esc(w)}</td></tr>`).join('')}</tbody></table>` : ''}
      <div id="edlg"></div></div>`;
    const pg = main.querySelector('.page');
    pg.querySelectorAll('tr[data-p]').forEach((tr) => (tr.onclick = () => (location.hash = `#/n/${b.code}/${tr.dataset.p}`)));
    const form = (e, ocrText) => {
      const { esc } = U(); const k = e.kind || 'OTHER'; const d = pg.querySelector('#edlg');
      const ks = [...new Set([...(KP[k] || []), ...Object.keys(e.params || {})])];
      d.innerHTML = `<div class="mask"><div class="box wide"><h3>${e.id ? '修改' : '添加'}设备</h3>
        <label>类别<select name="kind">${Object.entries(EK).map(([c, n]) => `<option value="${c}" ${c === k ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
        <label>名称<input name="name" value="${esc(e.name || '')}" placeholder="如 1号激光机"></label><label>品牌<input name="brand" value="${esc(e.brand || '')}"></label><label>型号<input name="model" value="${esc(e.model || '')}"></label><label>台数<input name="qty" type="number" value="${e.qty || 1}"></label>
        ${ks.map((pk) => `<label>${PN[pk] || pk}<input name="p_${pk}" type="number" step="any" value="${(e.params || {})[pk] ?? ''}"></label>`).join('')}
        <label>备注<input name="note" value="${esc(e.note || '')}"></label>${ocrText ? `<details><summary class="sm">铭牌识别原文</summary><pre class="sm" style="white-space:pre-wrap">${esc(ocrText)}</pre></details>` : ''}
        <div class="row">${e.id ? '<a class="red" id="dl" style="cursor:pointer">删除</a>' : ''}<span class="grow"></span><button class="btn sm ghost" id="x">取消</button><button class="btn sm" id="ok">保存</button></div></div></div>`;
      d.querySelector('#x').onclick = () => (d.innerHTML = '');
      d.querySelector('[name=kind]').onchange = (ev) => { const v = Object.fromEntries([...d.querySelectorAll('[name]')].map((x) => [x.name, x.value])); form({ ...e, ...v, kind: ev.target.value, params: e.params }, ocrText); };
      if (d.querySelector('#dl')) d.querySelector('#dl').onclick = async () => { if (confirm('删除这台设备？')) { await api('/equip?id=' + e.id, null, 'DELETE'); re(); } };
      d.querySelector('#ok').onclick = async () => {
        const v = Object.fromEntries([...d.querySelectorAll('[name]')].map((x) => [x.name, x.value])); const params = {};
        Object.keys(v).filter((x) => x.startsWith('p_')).forEach((x) => { if (v[x] !== '') params[x.slice(2)] = +v[x]; });
        await api('/equip', { id: e.id, kind: v.kind, name: v.name, brand: v.brand, model: v.model, qty: +v.qty || 1, note: v.note, params, ocr: ocrText || e.ocr || '' }); re();
      };
    };
    if (pg.querySelector('#ad')) pg.querySelector('#ad').onclick = () => form({ kind: 'LASER', params: {} });
    if (pg.querySelector('#ph')) pg.querySelector('#ph').onclick = () => {
      const inp = document.createElement('input'); inp.type = 'file'; inp.accept = 'image/*'; inp.setAttribute('capture', 'environment');
      inp.onchange = async () => { const d = pg.querySelector('#edlg'); d.innerHTML = '<div class="mask"><div class="box"><h3>正在识别铭牌…</h3><p class="sm">本机离线识别，约 10~20 秒</p></div></div>';
        try { const t = rows(await ocr(inp.files[0])).join('\n'); const r = parsePlate(t); form({ ...r, name: EK[r.kind] }, t); } catch (e) { d.innerHTML = ''; alert('识别失败：' + e.message); } };
      inp.click();
    };
    pg.querySelectorAll('[data-ed]').forEach((bt) => (bt.onclick = (ev) => { ev.stopPropagation(); const id = +bt.closest('tr').dataset.id; form(E.items.find((x) => x.id === id)); }));
  }
  // ---------- 新建项目：上传压缩包或整个文件夹 → 本机自动识别导入 ----------
  function checkDetails(target, report) {
    const {esc} = U();
    const group = (title, rows, open) => !rows.length ? '' :
      `<details ${open ? 'open' : ''} style="margin:9px 0"><summary style="cursor:pointer;font-weight:600">${title}（${rows.length}）</summary><ol style="line-height:1.8;overflow-wrap:anywhere">${rows.map(row => '<li>' + esc(row) + '</li>').join('')}</ol></details>`;
    target.innerHTML = `<div style="line-height:1.7;margin:10px 0">
      <b style="color:${report.missing.length ? '#a33b12' : '#154f83'}">${esc(report.summary)}</b>
      <div class="sm">核对本批文件和项目目录。请逐页打开核实，补齐后再检查。未签审不得投产。</div>
      ${(report.groups || []).map(g => `<div style="margin:6px 0;padding:7px 10px;background:#f6f8fb;border-left:3px solid #b8874a"><b>${esc(g.name)} · ${g.count} 条</b>　${esc(g.action)}<div class="sm">${esc(g.example)}</div></div>`).join('')}
      ${(report.groups||[]).length ? '<div class="sm">一件可能涉及多类问题，分类条数不能相加。</div>' : ''}
      ${group('需补齐',report.missing,report.missing.length<12)}${group('需确认',report.review,false)}
      ${group('逐项人工复核',report.manual,!report.missing.length)}</div>`;
  }
  async function checkProject(code) {
    const d = document.createElement('div'); d.className='mask';
    d.innerHTML = '<div class="box" style="width:min(780px,94vw)"><div class="row"><h3></h3><span class="grow"></span><button class="btn sm ghost">关闭</button></div><div class="sm" data-results>正在逐件核对…</div></div>';
    d.querySelector('h3').textContent = code + '　项目资料检查';
    d.querySelector('button').onclick = () => d.remove();
    document.body.appendChild(d);
    const pane=d.querySelector('[data-results]');
    try { checkDetails(pane, await api('/svc/proj/check?' + new URLSearchParams({code}), {})); }
    catch (e) { pane.textContent = '检查未完成，请重试。' + e.message; }
  }
  function newProject() {
    const {esc}=U(), d=document.createElement('div');
    d.className='mask';
    d.innerHTML=`<div class="box wide" style="max-height:92vh;overflow:auto">
      <div class="row"><h3>新建项目 · 试导入</h3><span class="grow"></span><button id="closeImport" class="btn sm ghost">关闭</button></div>
      <div id="importForm">
        <p class="sm">选一份订单的文件夹或 ZIP。有标准物料表（ERP 层级 BOM、PL 清单、塔臂物料表）的由脚本解析。没有的话，直接放客户原图（PDF、TIF、图片），由模型逐页读图，做完自动进系统，标为待签审、禁止投产。</p>
        <div class="row"><label class="btn sm" style="cursor:pointer">选整个文件夹<input type="file" id="fd" webkitdirectory directory multiple hidden></label>
          <label class="btn sm ghost" style="cursor:pointer">选压缩包或文件<input type="file" id="fz" multiple accept=".zip,.xls,.xlsx,.pdf,.dwg,.dxf,.step,.stp,.tif,.tiff,.png,.jpg,.jpeg" hidden></label></div>
        <p id="fn" class="sm">未选择资料</p>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:0 12px">
          <label>项目代号<input name="code" autocomplete="off" maxlength="80" placeholder="如 CAB420"></label>
          <label>项目名称（可选）<input name="name" maxlength="120" placeholder="默认沿用项目名称或代号"></label>
          <label>产品组<select name="family"><option value="">自动判断</option><option>空冷器</option><option>冷却器</option><option>进风罩</option></select></label>
          <label>塔臂版次（可选）<input name="rev" maxlength="1" placeholder="如 G，优先识别文件夹"></label>
        </div>
        <label class="sm"><input type="checkbox" name="replace" style="width:auto;vertical-align:middle"> 核对已有项目的新版本</label>
        <p id="capabilities" class="sm">正在核对本机导入服务…</p>
        <div class="row"><span class="grow"></span><button id="go" class="btn sm" disabled>开始试导入</button></div>
        <div id="recent" style="margin:12px 0"></div>
      </div>
      <div id="pg" class="sm" role="status" style="white-space:pre-line;overflow-wrap:anywhere"></div>
      <div class="row" id="actions" style="margin:10px 0;flex-wrap:wrap"></div>
      <div id="checks"></div>
      <details id="detail" hidden><summary style="cursor:pointer">批次目录与处理日志</summary><pre id="lg" class="sm" style="max-height:26vh;overflow:auto;white-space:pre-wrap"></pre></details>
      </div>`;
    document.body.appendChild(d);
    const $=q=>d.querySelector(q), form=$('#importForm'), go=$('#go'), pg=$('#pg'), actions=$('#actions');
    const field=k=>$('[name="'+k+'"]'), request=(op,q={},body)=>api('/svc/proj/'+op+'?'+new URLSearchParams(q),body);
    let files=[], timer, serial=0, uploading=false, available=false, suggested='';
    const action=(label,fn,primary=false)=>{
      const b=document.createElement('button'); b.className='btn sm'+(primary?'':' ghost');
      b.textContent=label; b.onclick=fn; actions.appendChild(b);
    };
    const reset=()=>{ serial++; clearTimeout(timer); d.remove(); newProject(); };
    $('#closeImport').onclick=()=>{
      if(uploading && !confirm('资料尚未上传完，关闭会中断本次上传。确定关闭吗？'))return;
      serial++; clearTimeout(timer); d.remove();
    };
    const error=(e,retry)=>{
      pg.textContent='未完成。'+e.message;
      actions.replaceChildren();
      if(retry)action('再试一次',retry,true);
      action('返回新建',reset);
    };
    const take=list=>{
      const all=[...list];
      files=all.filter(f=>f.size && !/(^|\/)(\.|~\$|__MACOSX)/.test(f.webkitRelativePath||f.name) && /\.(zip|xls[x]?|dwg|dxf|pdf|stp|step|tiff?|png|jpe?g|docx|txt)$/i.test(f.name));
      const types={};
      for(const f of files){const ext=f.name.split('.').pop().toUpperCase();types[ext]=(types[ext]||0)+1;}
      const raw=files.map(f=>f.webkitRelativePath||f.name);
      const codes=new Set(raw.map(n=>n.match(/(?:^|\/)([A-Z0-9]+)-PL-[^/]+\.xlsx?$/i)?.[1] || n.match(/(100\d{7})[-_][A-Z](?:\/|\.|$)/i)?.[1]).filter(Boolean));
      if(!field('code').value || field('code').value===suggested){
        // 没有标准物料表时，用文件夹或压缩包名字里的图号当代号，可以改
        const top=raw.length?raw[0].split('/')[0].replace(/\.[^.]+$/,''):'';
        suggested=codes.size===1?[...codes][0].toUpperCase():(top.match(/[A-Za-z0-9][A-Za-z0-9-]{3,39}/)?.[0]||'').replace(/-+$/,'');
        field('code').value=suggested;
      }
      $('#fn').textContent=`已选 ${files.length} 份 · ${(files.reduce((a,f)=>a+f.size,0)/1048576).toFixed(1)} MB　`+
        Object.entries(types).map(([k,n])=>k+' '+n).join('，')+
        (all.length>files.length?'。忽略 '+(all.length-files.length)+' 份空文件、隐藏文件或不支持的格式。':'')+
        (codes.size>1?' 检测到多个项目，请分批选择。':'');
      go.disabled=!available || !files.length || codes.size>1;
    };
    for(const id of ['#fd','#fz'])$(id).onchange=e=>take(e.target.files);
    const watch=async(job,op)=>{
      const run=++serial;
      clearTimeout(timer); form.hidden=true;
      actions.replaceChildren(); $('#checks').replaceChildren();
      pg.textContent=op==='commit'?'正在核对并写入本批…':'正在读取批次…';
      try{
        if(op)await request(op,{job},{});
        const s=await request('status',{job});
        if(run!==serial || !d.isConnected)return;
        const stages=(s.steps||[]).map((v,i)=>(i<s.step?'✓ ':i===s.step?'› ':'')+v).join('　');
        pg.textContent=[s.code+' · '+(s.kind||'识别中')+(s.revision?' · '+s.revision+' 版':''),s.bom,stages,
          s.found && Object.entries(s.found).map(([k,n])=>k+' '+n).join('　'),s.msg].filter(Boolean).join('\n');
        $('#lg').textContent=['批次 '+s.job,s.work,s.log].filter(Boolean).join('\n');
        $('#detail').hidden=false;
        if(s.state==='running'){timer=setTimeout(()=>watch(job),2000);return;}
        if(s.state==='ready'){
          action('确认入库',()=>{
            if(confirm('请确认已核对待确认项。将写入本机项目 '+s.code+(s.replace?'，已有版本会备份并更新':'')+'，并同步加工清单和图纸。继续吗？'))watch(job,'commit');
          },true);
        }
        if(['ready','review'].includes(s.state))action('重查本批',()=>watch(job,'recheck'),s.state==='review');
        if(s.state==='done')action('刷新项目列表',()=>location.reload(),true);
        if(s.state==='error')$('#detail').open=true;
        if(s.state==='error' && s.work)action('重查已生成资料',()=>watch(job,'recheck'));
        if(s.check)checkDetails($('#checks'),s.check);
        action('返回新建',reset);
      }catch(e){if(run===serial)error(e,()=>watch(job));}
    };
    go.onclick=async()=>{
      const code=field('code').value.trim();
      if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(code)){pg.textContent='请核对项目代号，应以字母或数字开头。';return;}
      if(!files.length){pg.textContent='请选择本批资料。';return;}
      const args={code,name:field('name').value.trim(),family:field('family').value,
        rev:field('rev').value.trim(),replace:field('replace').checked?'1':''};
      go.disabled=true; form.hidden=true; uploading=true;
      try{
        const {job}=await request('new',args,{});
        for(let i=0;i<files.length;i++){
          if(!d.isConnected)return;
          const f=files[i], path=f.webkitRelativePath||f.name;
          pg.textContent=`上传 ${i+1}/${files.length}　${path}`;
          await request('upload',{job,path},f);
        }
        if(d.isConnected)await watch(job,'start');
      }catch(e){error(e);}
      finally{uploading=false;}
    };
    (async()=>{
      try{
        const info=await request('capabilities');
        if(info.version!==2)throw new Error('本机服务还未加载新版');
        available=true;go.disabled=!files.length;
        $('#capabilities').textContent=info.oda?'本机支持 DWG 转换。':'本机未检测到 ODA。原图只有 DWG 时，请同时提供同图号 PDF 或 DXF。';
      }catch(e){
        $('#capabilities').textContent='试导入暂不可用，请确认本机导入服务已加载新版。'+e.message;
        return;
      }
      try{
        const {jobs}=await request('list');
        const rows=jobs.filter(s=>['running','ready','review','error','done'].includes(s.state)).slice(0,8);
        if(!rows.length)return;
        $('#recent').innerHTML='<b class="sm">最近批次</b>';
        const status={running:'进行中',review:'待补齐',ready:'待确认',error:'未完成',done:'已入库'};
        for(const s of rows){
          const b=document.createElement('button');b.className='btn sm ghost';b.style.cssText='display:block;margin:6px 0;text-align:left';
          b.textContent=s.code+' · '+status[s.state]+' · '+new Date(s.ts*1000).toLocaleString();
          b.onclick=()=>watch(s.job);$('#recent').appendChild(b);
        }
      }catch(e){$('#recent').textContent='最近批次读取失败。'+e.message;}
    })();
  }
  window.RKAUX = { checkProject, newProject, ocr, rows, parseStockRow, parsePlate, stockPhoto, equipPage, capCheck, api };
})();
