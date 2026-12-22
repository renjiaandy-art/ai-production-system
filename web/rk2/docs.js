/* 文档区：原图(PDF)、生产图纸(下料图/客户原图，专业图纸，不再用三维简易视图)、加工工艺卡、明细、建模说明 */
(function () {
  const U = () => window.RKU;
  const pdfCache = {}, boxes = {};
  if (window.pdfjsLib) pdfjsLib.GlobalWorkerOptions.workerSrc = '/lib/pdfjs/pdf.worker.min.js';
  const fileUrl = (code, no) => '/api/file?key=' + encodeURIComponent(no.startsWith('prod/') ? no + '.pdf' : 'drawing/' + code + '/' + no + '.pdf') + (window.RK?.books?.[code]?.cutRelease && no.startsWith('prod/') ? '&rev='+encodeURIComponent(RK.books[code].cutRelease.revision) : (window.RKSITE||{})[code]?.fileRev && no.startsWith('prod/') ? '&rev=' + RKSITE[code].fileRev : '');
  // 大幅面原图(A0 矢量，几十万条线)在浏览器里逐笔重画很卡 → 优先用导入时预渲染的灰度图(dwprev)，要精确矢量点「打开 PDF」
  const prevs = {}, pdfPage = (url, k = 1) => (pdfCache[url] || (pdfCache[url] = pdfjsLib.getDocument({ url, cMapUrl: '/lib/pdfjs/cmaps/', cMapPacked: true }).promise.catch((e) => { delete pdfCache[url]; throw e; }))).then((doc) => doc.getPage(k).then((p) => ((p.__n = doc.numPages), p)));
  function imgPage(code, no, k = 1) {
    return (prevs[code] || (prevs[code] = fetch('/d/' + code + '/dwprev/index.json').then((r) => (r.ok ? r.json() : {})).catch(() => ({})))).then(async (ix) => {
      const q = ix[no]; const sz = q && (Array.isArray(q[0]) ? q : [q]); if (!sz || !sz[k - 1]) throw new Error('no preview');
      const bm = await createImageBitmap(await (await fetch('/d/' + code + '/dwprev/' + encodeURIComponent(k > 1 ? no + '_p' + k : no) + '.png')).blob());
      const W = sz[k - 1][0], H = sz[k - 1][1];
      return { __n: sz.length, getViewport: ({ scale, offsetX = 0, offsetY = 0 }) => ({ width: W * scale, height: H * scale, scale, offsetX, offsetY }),
        render: ({ canvasContext: c, viewport: v }) => { c.fillStyle = '#fff'; c.fillRect(0, 0, c.canvas.width, c.canvas.height); c.imageSmoothingQuality = 'high'; c.drawImage(bm, v.offsetX, v.offsetY, W * v.scale, H * v.scale); return { promise: Promise.resolve(), cancel() {} }; } };
    });
  }
  function pdfView(el, code, no, note) {
    const { esc } = U(); const url = fileUrl(code, no);
    el.innerHTML = `<div class="pdfbar">${note ? `<span class="nt">${note}</span>` : `<span class="nt">${no.startsWith('prod/') ? '生产图纸' : '原图 ' + esc(no)}</span>`}<span class="grow"></span><button data-z="-">－</button><button data-z="fit">适应</button><button data-z="+">＋</button><a class="btn sm ghost" href="${url}" target="_blank">打开 PDF</a></div><div class="pdfc"><div class="dsheet"><canvas></canvas></div><div class="ld">正在加载原图…</div></div>`;
    const box = el.querySelector('.pdfc'), cv = el.querySelector('canvas'), sheet = el.querySelector('.dsheet'); let pgNo = 1, obs = null, page = null, zoom = 1, fit = 1, tm = null, busy = null, cb = null;
    if (!no.startsWith('prod/')) (boxes[code] || (boxes[code] = fetch('/d/' + code + '/dwbox.json').then((r) => r.json()).catch(() => ({})))).then((bx) => { const q = bx[no]; if (q && !q[6]) { cb = q; if (page) render(); } });
    const render = async () => {
      if (!page) return; const v1 = page.getViewport({ scale: 1 }); const c0 = (pgNo === 1 && cb) || [0, 0, v1.width, v1.height]; const PW = c0[2] - c0[0], PH = c0[3] - c0[1];
      const SW = (box.clientWidth - 16) * zoom, SH = SW * 210 / 297; fit = Math.min(SW / PW, SH / PH) / zoom; const dpr = Math.min(devicePixelRatio || 1, 2);
      sheet.style.width = SW + 'px'; sheet.style.height = SH + 'px';
      let sc = fit * zoom * dpr; const maxPx = 7000; if (PW * sc > maxPx) sc = maxPx / PW;
      const vp = page.getViewport({ scale: sc, offsetX: -c0[0] * sc, offsetY: -c0[1] * sc }); cv.width = Math.round(PW * sc); cv.height = Math.round(PH * sc); cv.style.width = PW * fit * zoom + 'px'; cv.style.height = PH * fit * zoom + 'px';
      if (busy) { try { busy.cancel(); } catch (e) {} } busy = page.render({ canvasContext: cv.getContext('2d'), viewport: vp }); try { await busy.promise; } catch (e) {} busy = null;
    };
    const setZ = (z, cx, cy) => { const r = box.getBoundingClientRect(); cx = cx == null ? r.width / 2 : cx; cy = cy == null ? r.height / 2 : cy; const k = z / zoom; const sx = (box.scrollLeft + cx) * k - cx, sy = (box.scrollTop + cy) * k - cy; zoom = z; cv.style.width = parseFloat(cv.style.width) * k + 'px'; cv.style.height = parseFloat(cv.style.height) * k + 'px'; sheet.style.width = parseFloat(sheet.style.width) * k + 'px'; sheet.style.height = parseFloat(sheet.style.height) * k + 'px'; box.scrollLeft = sx; box.scrollTop = sy; clearTimeout(tm); tm = setTimeout(render, 180); };
    el.querySelector('.pdfbar').onclick = (e) => { const z = e.target.dataset.z; if (!z) return; if (z === 'fit') { zoom = 1; render(); box.scrollTo(0, 0); } else setZ(Math.max(0.3, Math.min(12, zoom * (z === '+' ? 1.5 : 1 / 1.5)))); };
    box.addEventListener('wheel', (e) => { e.preventDefault(); const r = box.getBoundingClientRect(); setZ(Math.max(0.3, Math.min(12, zoom * (e.deltaY < 0 ? 1.2 : 1 / 1.2))), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
    let dr = null; box.addEventListener('pointerdown', (e) => { dr = [e.clientX, e.clientY, box.scrollLeft, box.scrollTop]; box.setPointerCapture(e.pointerId); });
    box.addEventListener('pointermove', (e) => { if (!dr) return; box.scrollLeft = dr[2] - (e.clientX - dr[0]); box.scrollTop = dr[3] - (e.clientY - dr[1]); });
    box.addEventListener('pointerup', () => (dr = null));
    let pinch = null; box.addEventListener('touchstart', (e) => { if (e.touches.length === 2) pinch = [Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY), zoom]; }, { passive: true });
    box.addEventListener('touchmove', (e) => { if (pinch && e.touches.length === 2) { const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY); setZ(Math.max(0.3, Math.min(12, pinch[1] * d / pinch[0]))); } }, { passive: true });
    box.addEventListener('touchend', () => (pinch = null));
    // 多页原图(机壳图 3~4 页：展开、剖视、明细在后面几页) → 页码按钮
    const navUpd = (n) => { if (!n || n < 2) return; let nv = el.querySelector('.pgnav'); if (!nv) { nv = document.createElement('span'); nv.className = 'pgnav'; nv.innerHTML = ''; el.querySelector('.pdfbar .grow').before(nv); nv.onclick = (e) => { const d = +e.target.dataset.pg; if (d && d !== pgNo) load(d); }; } nv.innerHTML = '<i>页</i>' + Array.from({ length: n }, (_, i) => `<button data-pg="${i + 1}" title="第${i + 1}页" class="${i + 1 === pgNo ? 'on' : ''}">${i + 1}</button>`).join(''); };
    const load = (k) => (no.startsWith('prod/') ? pdfPage(url, k) : imgPage(code, no, k).catch(() => pdfPage(url, k))).then((pg) => { page = pg; pgNo = k; const ld = el.querySelector('.ld'); if (ld) ld.remove(); zoom = 1; box.scrollTo(0, 0); render(); navUpd(pg.__n); if (!obs) { obs = new ResizeObserver(() => { if (zoom === 1) render(); }); obs.observe(box); } });
    load(1)
      .catch((e) => { delete pdfCache[url]; el.querySelector('.ld').textContent = '原图读取失败：' + e.message; });
  }
  // ---------- 生产图纸 ----------
  function plateInfo(g) {
    if (!g || !g[0]?.profile?.length) return null; const s = g[0]; const xs = s.profile.map((q) => q[0]), ys = s.profile.map((q) => q[1]); const L = Math.max(...xs) - Math.min(...xs), W = Math.max(...ys) - Math.min(...ys), d = s.depth || 0;
    const holes = {}; let rect = 0, poly = 0; (s.holes || []).forEach((h) => { if (h.r) { const k = (h.r * 2).toFixed(1).replace(/\.0$/, ''); holes[k] = (holes[k] || 0) + 1; } else if (h.w) rect++; else poly++; });
    const kind = g.length === 1 && d <= Math.min(L, W) / 3 ? 'plate' : g.length === 1 && d > Math.max(L, W) ? 'bar' : g.length > 1 ? 'multi' : 'block';
    return { L, W, d, holes, rect, poly, kind, n: g.length, s };
  }
  // ---------- 加工工艺卡 ----------
  const OPS = {
    PURCH: (o) => ['到货验收', '核对名称、型号规格、数量；查验合格证/质保书；外观无损伤', '—', '目视/卡尺'],
    SAW: (o) => ['锯切下料', `按下料尺寸锯切 ${o.sp2 || o.sz || o.sp || ''}${o.dim_l ? '，L=' + o.dim_l + ' mm' : ''}；切口去毛刺，端面垂直度≤0.5 mm`, '带锯床/切割机', '卷尺、角尺'],
    LASER: (o) => ['激光切割', `${o.material || ''} t=${o.thickness || ''} mm 钢板，按生产图纸/DXF 切割外形和孔${o.dim_l ? '，外形 ' + o.dim_l + '×' + o.dim_w : ''}；切后去渣、去毛刺`, '光纤激光切割机', '卷尺、游标卡尺'],
    FLAME: (o) => ['火焰切割', `${o.material || ''} t=${o.thickness || ''} mm 厚板，按生产图纸/DXF 数控火焰切割外形和孔；留加工余量处按图，切后清渣、去氧化皮`, '数控火焰切割机', '卷尺、游标卡尺'],
    PLASMA: (o) => ['等离子切割', `${o.material || ''} t=${o.thickness || ''} mm 不锈钢板，按生产图纸/DXF 等离子切割；切后清渣去毛刺`, '数控等离子切割机', '卷尺、游标卡尺'],
    TUBE: (o) => ['切管机下料', `按生产图纸 ${o.sp2 || o.sz || ''}${o.dim_l ? '，L=' + o.dim_l + ' mm' : ''}；孔、腰孔和端口异形/斜口由切管机直接切出，切后去毛刺`, '激光切管机', '卷尺、游标卡尺'],
    BEND: (o) => ['折弯', '按生产图纸展开图上的折弯线（虚线）、方向（上折/下折）、角度和内R折弯；先试折首件，对照成品图确认', '数控折弯机', '角度尺、卷尺'],
    ROLL: (o) => ['围弯/卷圆', '按原图半径围弯成形，首件用样板检查', '卷圆机/弯管机', '样板、卷尺'],
    DRILL: (o) => ['钻孔/锪孔', '按原图钻孔、锪沉孔；孔位以生产图纸坐标为准，孔口倒角去毛刺', '摇臂钻/磁力钻', '游标卡尺'],
    TAP: (o) => ['攻丝', '螺纹底孔已在下料时切出（底孔按国标），按生产图纸标注的螺纹规格攻丝', '攻丝机/摇臂钻', '螺纹塞规'],
    BORE: (o) => ['焊后镗孔', '焊后按原图“焊后机加工”页镗销轴孔：以图示基准找正，保证孔径、同轴度、孔距及孔与基准面的位置公差；孔口倒角去毛刺', '镗床/镗铣床', '内径表、游标卡尺'],
    CLEAN: (o) => ['清洗/孔口防护', '清除镗孔切削液、油污和铁屑，整体除油；已加工孔和配合面涂防锈油并堵孔/贴保护，防止喷漆时进漆', '清洗设备、堵头/保护胶带', '目视'],
    MILL: (o) => ['铣削', '按原图铣键槽、平面、方头/扁位等，尺寸公差按图', '铣床/加工中心', '卡尺、千分尺'],
    QT: (o) => ['调质', '按原图技术要求调质处理（硬度见原图），处理后矫直', '热处理（可外协）', '硬度计'],
    HARD: (o) => ['淬火', '按原图要求淬火（硬度见原图）', '热处理（可外协）', '硬度计'],
    BLAST: (o) => ['喷砂', '焊后整体喷砂除锈，达到原图要求的清洁度', '喷砂房', '目视/比对样板'],
    GALV: (o) => ['镀锌', '按原图要求表面镀锌（外协），镀层均匀无漏镀', '外协', '目视/测厚仪'],
    OXID: (o) => ['发黑/氧化', '按原图要求表面发黑或氧化处理', '外协', '目视'],
    OUTS: (o) => ['外协/外购', '本件按客户原图整件外协加工或外购成品，到货按原图全尺寸检验', '—', '按原图量具'],
    TURN: (o) => ['车削', '按原图车削外圆、端面、台阶、倒角；配合尺寸按公差加工', '普通车床/数控车床', '千分尺、游标卡尺'],
    WELD: (o) => ['组对焊接', '按原图组对、点焊定位，复核尺寸与对角线后满焊；焊脚尺寸按图，焊后矫正', 'CO₂ 气保焊机、焊接平台', '卷尺、焊缝规'],
    GRIND: (o) => ['打磨', '清除焊渣、飞溅，打磨焊缝及锐边，表面无毛刺', '角磨机', '目视'],
    PAINT: (o) => ['喷漆', '表面除锈除油 → 底漆 → 面漆；颜色、漆膜厚度按技术要求', '喷涂设备', '漆膜测厚仪'],
    ASSY: (o) => ['装配', '按装配图装配；紧固件按规定拧紧，运动部件转动灵活无卡滞', '装配工具', '扭力扳手、卷尺'],
    PUNCH: (o) => ['数控转塔冲', `${o.material || ''} t=${o.thickness || ''} mm 密集孔板，按生产图纸/DXF 数控转塔冲外形和孔(激光切割热变形大，不用激光)；冲后去毛刺、校平`, '数控转塔冲床', '卷尺、游标卡尺'],
    BEVEL: (o) => ['开坡口', '按生产图纸坡口形式和角度开坡口(钝边按图)，去氧化皮', '坡口机/角磨机', '角度尺、卡尺'],
    EXPAND: (o) => ['穿管胀管', '冷却管逐根穿入两端管板孔，胀管器胀接固定，管口平齐，清理', '胀管器', '目视、卡尺'],
    PREP: (o) => ['去漆打磨', '后焊件相关焊边两侧打磨去漆，露出金属', '角磨机', '目视'],
    WELD2: (o) => ['补焊(后焊件)', '补焊后焊件，焊脚按焊接图', 'CO₂ 气保焊机', '焊缝规'],
    GRIND2: (o) => ['补焊打磨', '补焊焊缝清渣、打磨', '角磨机', '目视'],
    PAINT2: (o) => ['补漆', '补焊处补底漆、面漆', '喷涂设备', '漆膜测厚仪'],
    LEAK: (o) => ['气密性试验', '穿管胀管后管路试压检查气密性，压降按技术要求', '试压泵', '压力表'],
    SEAL: (o) => ['打密封胶', '按技术要求部位打密封胶，胶线连续均匀', '胶枪', '目视'],
    QC: (o) => ['检验', '按原图全尺寸检验，首件三检，填写检验记录；合格后标识入库/转序', '—', '卷尺、卡尺、角尺'],
  };
  function card(o, c) {
    const { esc, fmt, dno, matTxt, sizeTxt, KIND } = U(); const [kn] = KIND(o); const b = c.book; const par = o.par;
    const rt = (o.rt && o.rt.length) ? o.rt : (o.k === 'standard' || o.k === 'purchased' || o.c === 'std' || o.c === 'buy') ? ['PURCH'] : [];
    const blank = o.cut || (o.blank_l ? `${o.blank_l}×${o.blank_w}${o.thickness ? '×t' + o.thickness : ''}` : sizeTxt(o)) || (o.sp2 || '');
    const mtype = o.saw_pieces ? '冷拉扁钢' : o.thickness ? '钢板' : o.sec ? ({ tube: '方矩管', angle: '角钢', flat: '扁钢', bar: '圆/方钢', pipe: '无缝管', channel: '槽钢' }[o.sec] || '型材') : (o.sp2 && /管|角钢|扁钢|槽钢|圆钢/.test(o.sp2) ? o.sp2.split(' ')[0] : o.k === 'assembly' ? '组件' : '');
    const rows = rt.map((t, i) => { const f = OPS[t]; const r = o.pairDrill && t==='DRILL' ? ['两框配钻','','钻床或磁力钻、夹具','量具按图纸公差选用'] : f ? f(o) : [b.trades?.[t] || t, '', '', '']; if (b.training && ['TAP','DRILL','BEND','MILL','BORE','PLATE','TURN','WELD'].includes(t)) r[1]=o.mnote; if (o.ro && o.ro[t]) r[1] = o.ro[t];
    if(b.development){
      r[0]=b.trades[t]||t;
      r[1]=({SAW:'按建议备料 '+o.sp+' mm 复核加工余量，锯切后去毛刺。',TURN:'以回转中心定位，按轴向台阶和配合面留精加工余量。',MILL:'先加工基准，再核对定位面、方向和配合。',DRILL:'核孔位及攻丝深度，定位销孔按装调结果配铰。',QT:'调质要求待工艺签审，保留磨削余量。',GRIND:'按配合要求精磨基准面及定位面。',QC:'按评审图及校准卡检验，记录实测值。',ASSY:o.mnote,REF:o.mnote,STD:o.sp,PURCH:o.sp})[t]||o.mnote;
      r[2]='按签审工艺';r[3]='按检验卡';
    } return `<tr><td>${(i + 1) * 10}</td><td>${r[0]}</td><td class="l">${esc(r[1])}</td><td>${r[2]}</td><td>${r[3]}</td><td></td><td></td></tr>`; }).join('');
    return `<div class="pcard">${b.development?'<p style="color:#9e361a">工装开发 · 仅评审，未放行。'+esc(o.mnote)+'</p>':''}${b.training?'<p style="color:#9e361a">历史训练 · 依据图纸整理，工序和设备仅供复核。'+esc(o.mnote)+'</p>':''}<table class="ph"><tr><td rowspan="2" class="co">AI生产系统</td><td rowspan="2" class="tt">${o.k === 'assembly' ? '装配/焊接工艺过程卡片' : '机械加工工艺过程卡片'}</td><th>项目</th><td colspan="3">${esc(b.name)}</td></tr>
      <tr><th>所属部件</th><td colspan="3">${par ? esc((par.no ? par.no + ' ' : '') + par.n) : '—'}</td></tr>
      <tr><th>零件图号</th><td>${esc(dno(o))}</td><th>BOM序号</th><td>${o.p || '总装'}</td><th>零件名称</th><td>${esc(o.n)}</td></tr>
      <tr><th>材料牌号</th><td>${esc(matTxt(o) || '—')}</td><th>毛坯种类</th><td>${esc(mtype || '—')}</td><th>毛坯尺寸</th><td>${esc(blank || '—')}</td></tr>
      <tr><th>每台件数</th><td>${fmt(o.q)}</td><th>合计件数</th><td>${fmt(o.tq)}</td><th>单重(kg)</th><td>${o.uw ? fmt(o.uw) : '—'}</td></tr></table>
      <table class="ops"><thead><tr><th style="width:7%">工序号</th><th style="width:12%">工序名称</th><th>工序内容</th><th style="width:15%">设备/工装</th><th style="width:13%">量具</th><th style="width:8%">工时</th><th style="width:9%">检验</th></tr></thead><tbody>${rows || '<tr><td colspan="7" class="em">本项不需要加工工序</td></tr>'}</tbody></table>
      ${o.rw ? `<div class="pn">工艺依据：${esc(o.rw)}</div>` : ''}${o.x ? `<div class="pn warn">本项已确认不生产：${esc(o.rw || '')}</div>` : ''}${o.pr ? `<div class="pn">客户 BOM 工艺栏：${esc(o.pr)}</div>` : ''}${o.rm ? `<div class="pn">BOM 备注：${esc(o.rm)}</div>` : ''}
      <table class="sg"><tr><th>编制</th><td></td><th>审核</th><td></td><th>会签</th><td></td><th>批准</th><td></td><th>日期</th><td>${new Date().toLocaleDateString('zh-CN')}</td></tr></table>
      <div class="foot">${b.development?'工装设计评审 '+esc(o.rv||b.tree.rv||'')+' · 工装编号为内部设计序号，须签审后另行放行。':`依据：客户原图 ${esc(o.dw || o.dwr || '—')}、客户 BOM（序号 ${o.p || '总装'}）。工序内容为通用要求，具体尺寸公差以原图为准。`}</div></div>`;
  }
  function mx(o, c) {
    const { esc, fmt, KIND, matTxt, sizeTxt, chips, dno } = U();
    return `<table class="grid"><thead><tr><th>序号</th><th>图号</th><th>名称</th><th>类别</th><th>每台</th><th>合计</th><th>材料/规格</th><th>尺寸</th><th>单重</th><th>工艺</th></tr></thead><tbody>${(o.kids || []).map((k) => { const [kn, kc] = KIND(k); return `<tr data-p="${k.p}"><td class="mono">${k.p}</td><td>${esc(dno(k))}</td><td><b>${esc(k.n)}${k.fix ? `<i class="hfx" title="${esc('明细表已按图纸修正：' + k.fix.map((f) => f[1] + ' → ' + f[2] + '（' + f[3] + '）').join('；'))}">改</i>` : ''}${''}</b></td><td><span class="kd ${kc}">${kn}</span></td><td>${fmt(k.q)}</td><td>${fmt(k.tq)}</td><td>${esc(matTxt(k) || (k.sp || '').slice(0, 30))}</td><td>${esc(sizeTxt(k))}</td><td>${k.uw ? fmt(k.uw) : ''}</td><td>${chips(k.rt)}</td></tr>`; }).join('')}</tbody></table>`;
  }
  function notes(o, c) {
    const { esc, fmt } = U(); const b = c.book; const out = [];
    // 按图装配(asm3d)：整机写装配依据和待核项，每个零件写它的位置依据（图纸页/尺寸），逐件核对用
    if (!o.p && b.asm && b.asm.src) out.push(`<p><b>整机装配依据：</b>${esc(b.asm.src)}</p>` + (b.asm.note ? `<p class="warn"><b>装配待核：</b>${esc(b.asm.note)}</p>` : ''));
    if (o.aw) out.push(`<p><b>装配位置依据：</b>${esc(o.aw)}</p>`);
    if (o.ms === 'v3') out.push(`<p><b>零件实体（v3）：</b>${esc(o.mnote || '')}</p>`);
    else if (o.ms) out.push(`<p><b>零件实体：</b>${esc({ '合格': '外形、孔位取自原图 DXF，重量自检合格', '按下料尺寸': '按 BOM 下料尺寸建的毛坯外形（原图没找到对应轮廓）', '按下料尺寸(外形待核)': '按下料尺寸建，外形待核', '型材(BOM重量差)': '按型材截面和长度建，重量与 BOM 有差异', '车削毛坯': '按车削毛坯建（成品形状以原图为准）' }[o.ms] || o.ms)}${o.mkg ? `，模型算重 ${fmt(o.mkg)} kg` : ''}${o.uw ? `（BOM ${fmt(o.uw)} kg）` : ''}</p>`);
    const up = b.order.filter((k) => k.up && (k.p.startsWith(o.p ? o.p + '.' : '') || !o.p));
    if (o.tray) out.push('<p class="warn">这个部件还没有装配图数据，三维里子部件按顺序陈列，不是真实位置。</p>');
    if (up.length) out.push(`<p><b>没有按图装配进三维的零件（${up.length}）：</b>${up.slice(0, 40).map((k) => `<a href="#/n/${b.code}/${k.p}">${k.p} ${esc(k.n)}</a>`).join('、')}</p>`);
    if (o.iss && o.iss.length) out.push(`<p><b>装配说明 / 待确认（逐条核对）：</b></p><ol class="iss">${o.iss.map((x) => `<li>${esc(x)}</li>`).join('')}</ol>`);
    return out.join('') || '<div class="em">没有特别说明。</div>';
  }
  // 已有订单可能缺 CAD 标记。只探测当前项目、当前图号的配套文件，沿用下载权限。
  async function companionLinks(bar,key,f) {
    for (const [flag,ending,label] of [['cad','_图.dxf','制图 CAD'],['developed','_展开_图.dxf','展开 CAD']]) {
      if (flag in f || !bar.isConnected) continue;
      const path='/api/file?key='+encodeURIComponent(key+ending);
      try {
        const response=await fetch(path+'&info=1');
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) continue;
        if (!(await response.json()).available || !bar.isConnected) continue;
        const a=document.createElement('a');
        a.className='btn sm ghost'; a.target='_blank'; a.rel='noopener'; a.href=path;
        a.title='按本项目同名生产图找到的配套文件，请核对版次';
        a.textContent=label+' ↗';
        bar.appendChild(a);
      } catch (_) { /* 缺少配套文件不影响看原图 */ }
    }
  }

  function render(el, tab, o, c) {
    const { esc } = U();
    if (tab === '原图') {
      if (o.dw) return pdfView(el, c.code, o.dw);
      if (o.dwr && o.dwm) return pdfView(el, c.code, o.dwr, `客户没有提供整机总图，这里显示主要部件图 <b>${esc(o.dwr)}</b>；全部原图见左侧「图纸目录」`);
      if (o.dwr) return pdfView(el, c.code, o.dwr, `本件没有单独的零件图，见上级图 <b>${esc(o.dwr)}</b> 明细栏件号 <b>${esc((o.item || '').split('.').pop())}</b>`);
      el.innerHTML = '<div class="em">客户没有提供这一项的图纸（外购/标准件按规格采购）。</div>'; return;
    }
    const fit = (w) => { const wr = el.querySelector('.docwrap'); const f = () => { const z = Math.min(1, (wr.clientWidth - 24) / w); wr.firstElementChild.style.zoom = z > 0.2 ? z : 0.2; }; f(); new ResizeObserver(f).observe(wr); };
    if (tab === '生产图纸') {
      const pairFile='/d/'+encodeURIComponent(c.code)+'/match-drill.pdf', pairLink='<a class="btn sm" target="_blank" href="'+pairFile+'">配钻工艺卡 · A3 ↗</a>';
      if (o.pairNote && !o.prod?.files?.length) {
        el.innerHTML='<div class="pbar">'+pairLink+'</div><div class="pwarn">'+esc(o.pairNote)+'</div><iframe title="配钻工艺卡" style="width:100%;height:100%;border:none" src="'+pairFile+'"></iframe>';return;
      }
      if (c.book.mountedTraining && !o.prod?.files?.length) {
        el.innerHTML='<div class="em">此位置未单列工厂生产图。<a href="/d/'+c.code+'/records?tab=工厂全目录&p='+encodeURIComponent(o.p)+'" target="_blank">查看工厂对应资料 ↗</a></div>';return;
      }
      if (o.prod && o.prod.files && o.prod.files.length) {
        const P = o.prod, fs = P.files; let cur = c.book.training && fs[0].step ? Math.max(0,fs.findIndex((f,i)=>c.ws.occ===o.p+'#'+i)) : 0;
        const kindN = o.saw_pieces ? '冷拉扁钢（锯床下料）' : c.book.development ? (o.noDemand?'试装件':'工装评审图') : { plate: '板件（激光下料）', bent: '折弯件（展开图+成品图）', tube: '方矩管（切管机）', angle: '角钢（切管机）', channel: '槽钢（切管机）', bar: '车削件', pipe: '管件', assembly: '焊接部件（客户焊接图）' }[P.kind] || '';
        const show = () => {
          const f = fs[cur]; const key = 'prod/' + c.code + '/' + f.f;
          el.innerHTML = `<div class="pbar">${fs.length > 1 ? fs.map((x, i) => `<button class="btn sm ${i === cur ? '' : 'ghost'}" data-v="${i}">${esc(x.label || '变体' + (i + 1))}${x.qty && !/件/.test(x.label || '') ? ' · ' + x.qty + '件' : ''}</button>`).join('') : ''}
            <span class="nt">${esc(f.cad && P.kind==='assembly' ? '装配投影' : kindN)}${P.src ? ' · 依据 ' + esc(P.src) : ''}</span><span class="grow"></span>${f.step ? `<a class="btn sm ghost" href="/d/${c.code}/${f.step}" target="_blank">${c.book.development?'零件 STEP':'此孔型 STEP'}</a>` : ''}${f.cad ? `<a class="btn sm ghost"  href="/api/file?key=${encodeURIComponent(key+'_图.dxf')}${f.cadDigest ? '&cutDigest='+encodeURIComponent(f.cadDigest) : ''}" target="_blank" title="同名 PDF 对应的 1:1 标注 DXF，禁止直接切割">制图 CAD ↗</a>` : ''}${f.developed ? `<a class="btn sm ghost" href="/api/file?key=${encodeURIComponent(key+'_展开_图.dxf')}" target="_blank">展开 CAD ↗</a>` : ''}${f.nodxf || f.cut === false || o.blockCut || o.releaseExcluded ? '' : `<a class="btn sm" href="/api/file?key=${encodeURIComponent(key + '.dxf')}${(f.cutDigest || f.cutHash) ? '&cutDigest='+encodeURIComponent(f.cutHash || f.cutDigest) : ''}" target="_blank">${o.pairNote?'无对接孔 DXF':c.book.training?'历史下料 DXF':'查看下料 DXF ↗'}</a>`}</div>
            ${f.markNote ? '<div class="pwarn" style="padding:5px 10px;color:#9d281b;background:#fff2e8;flex-shrink:0">'+(f.cutSize ? '下料 '+esc(f.cutSize.slice().sort((a,b)=>b-a).join(' × '))+' mm。' : '')+esc(f.markNote)+'</div>' : ''}${o.pairNote?'<div class="pwarn" style="display:flex;align-items:center;gap:10px;flex-shrink:0">'+pairLink+'<b>'+esc(o.pairNote)+'</b></div>':''}${(P.warn && P.warn.length) ? `<div class="pwarn">${c.book.cutRelease && (o.releaseExcluded || P.warn.every(t=>t===o.aw)) ? '本批说明' : '待确认'}　${P.warn.map(esc).join('；')}</div>` : ''}<div class="pv"></div>`;
          el.querySelectorAll('[data-v]').forEach((b) => (b.onclick = () => { cur = +b.dataset.v;
            if(c.book.training && fs[cur].step && c.ws.node===o) { c.ws.occ=o.p+'#'+cur; c.show3d(); }
            show(); }));
          if (!c.book.cutRelease && !c.book.training && !c.book.development && !o.blockCut && f.f && !/[\\/]/.test(f.f)) {
            companionLinks(el.querySelector('.pbar'),key,f);
          }
          pdfView(el.querySelector('.pv'), c.code, key);
        };
        show(); return;
      }
      // 没有单独生产图纸：不再用三维简易视图代替(工程师 12-12)，按专业图纸走 ——
      // 原材料行 → 所属零件的下料图；有客户原图的(整机、焊接部件、零件) → 生产沿用原图；标准件/外购件 → 按规格采购
      if (o.par && o.par.prod && o.par.prod.files && !(o.kids && o.kids.length) && !['standard', 'purchased'].includes(o.k)) return render(el, tab, o.par, c);
      if (o.dw) return pdfView(el, c.code, o.dw, `生产沿用客户原图 <b>${esc(o.dw)}</b>${o.k === 'assembly' ? '（焊接图，焊后机加工页在后面）' : ''}`);
      if (['standard', 'purchased'].includes(o.k)) { el.innerHTML = '<div class="em">标准件 / 外购件：按明细规格采购，不出生产图纸。</div>'; return; }
      if (o.dwr) return pdfView(el, c.code, o.dwr, `本件没有单独的零件图，按上级图 <b>${esc(o.dwr)}</b> 件号 <b>${esc((o.item || '').split('.').pop())}</b> 生产`);
      el.innerHTML = '<div class="em warn">这个件还没有生产图纸（已列入问题清单）。</div>'; return;
    }
    if (tab === '工艺卡') { el.innerHTML = `<div class="dact"><button class="btn sm" data-a="print">打印 / 存 PDF</button></div><div class="docwrap">${card(o, c)}</div>`; el.querySelector('[data-a=print]').onclick = () => printHtml(el.querySelector('.docwrap').innerHTML, 'portrait'); fit(820); return; }
    if (tab === '明细') { el.innerHTML = `<div class="docwrap pad">${mx(o, c)}</div>`; el.querySelector('tbody').onclick = (e) => { const r = e.target.closest('tr'); if (r) location.hash = `#/n/${c.code}/${r.dataset.p}`; }; return; }
    if (tab === '建模说明') { el.innerHTML = `<div class="docwrap pad notes"><div id="nodeiss"></div>${notes(o, c)}</div>`; if (window.RKISS) RKISS.nodeList(el.querySelector('#nodeiss'), c.code, o.p); return; }
  }
  function printHtml(html, orient) {
    const w = window.open('', '_blank'); if (!w) return alert('浏览器拦截了打印窗口');
    html = html.replace(/ style="zoom:[^"]*"/g, '');
    w.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>打印</title><link rel="stylesheet" href="/rk2/style.css"><style>@page{size:A4 ${orient};margin:8mm}body{background:#fff;color:#111;overflow:auto}</style></head><body class="print">${html}<script>setTimeout(()=>print(),600)<\/script></body></html>`); w.document.close();
  }
  function overlay(tab, o, c) {
    const ov = document.getElementById('ov'); ov.innerHTML = `<div class="ovb"><div class="ovh"><b>${U().esc((o.no || '') + ' ' + o.n)} · ${tab}</b><span class="grow"></span><button class="btn sm" id="ovx">关闭 ✕</button></div><div class="ovc"></div></div>`; ov.style.display = 'block';
    ov.querySelector('#ovx').onclick = () => { ov.style.display = 'none'; ov.innerHTML = ''; };
    render(ov.querySelector('.ovc'), tab, o, c);
  }
  window.RKDOC = { render, overlay, plateInfo, fileUrl, pdfView, printHtml };
})();
