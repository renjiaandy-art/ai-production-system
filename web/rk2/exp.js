/* 三维导出：STEP/IGES(CAD 实体，服务器预先生成) + STL/OBJ/GLB/PLY(网格，浏览器直接生成) + PNG 截图 */
(function () {
  const FMT = [
    ['step', 'STEP (.step)', 'CAD 通用实体：SolidWorks / UG NX / Creo / CATIA / Inventor / CAXA 3D'],
    ['step203', 'STEP AP203 · SolidWorks 2020 以下', '老版本 SolidWorks / UG / Pro-E 打不开时用：AP203 格式、纯英文编码、英文文件名'],
    ['iges', 'IGES (.igs)', '老版本 CAD 交换格式'],
    ['stl', 'STL (.stl)', '3D 打印、通用网格'],
    ['obj', 'OBJ (.obj)', '渲染、通用网格（3ds Max / Blender / SketchUp）'],
    ['glb', 'GLB (.glb)', '网页/手机三维、Blender，带颜色和零件名'],
    ['ply', 'PLY (.ply)', '点云/网格软件'],
    ['png', '图片 (.png)', '当前视角截图'],
  ];
  const save = (blob, name) => { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); };
  const toast = (t) => { const d = document.createElement('div'); d.className = 'toast'; d.textContent = t; document.body.appendChild(d); return d; };
  const safe = (s) => String(s || '').replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 60);
  function group(V, book, zup) {
    const g = new THREE.Group(); const R = zup ? new THREE.Matrix4().makeRotationX(Math.PI / 2) : new THREE.Matrix4();
    for (const it of V.items()) {
      if (!it.obj.visible) continue; it.obj.updateMatrixWorld(true); const o = book.by[it.p]; const gg = new THREE.Group(); gg.name = (it.p || '') + ' ' + (o ? (o.no || '') + ' ' + o.n : '');
      it.obj.traverse((m) => { if (!m.isMesh || !m.visible) return; const mm = new THREE.Mesh(m.geometry, m.userData.base || m.material); mm.name = gg.name; mm.matrixAutoUpdate = false; mm.matrix.copy(R).multiply(m.matrixWorld); gg.add(mm); });
      g.add(gg);
    }
    g.updateMatrixWorld(true); return g;
  }
  async function run(kind, ctx) {
    const { V, book, node, code, occ } = ctx; const base = `${code}_${node.p || '总装'}_${safe(node.no || '')}_${safe(node.n)}`.replace(/_+/g, '_');
    if (kind === 'step' && node.libId && !node.kids?.length && V.items().length) {
      const part = RK.models[code]?.geo?.[V.items()[0].k]?.[0];
      if (part?.referenceOnly && part.step) {
        const r = await fetch('/d/' + part.step, {cache: 'no-store'});
        if (!r.ok) throw Error('读取标准件参考实体失败');
        return save(await r.blob(), base + '_参考模型.step');
      }
    }
    if(book.training && node.q>1 && !node.kids?.length && V.items().length===1 && ['step','step203','iges'].includes(kind)){
      const it=V.items()[0], rel=RK.models[code]?.geo?.[it.k]?.[0]?.step;
      if(!rel)throw Error('未找到当前实例的实体文件');
      if(kind!=='step' && !it.o.endsWith('#0'))throw Error('该实例请选用 STEP 格式导出');
      if(kind==='step'){
        const result=await fetch('/d/'+rel,{cache:'no-store'});if(!result.ok)throw Error('读取实体失败');
        return save(await result.blob(),base+'_'+it.k.replace('~','_')+'.step');
      }
    }
    if (kind === 'png') { V.canvas.toBlob((b) => save(b, base + '.png')); return; }
    if (kind === 'step' || kind === 'iges' || kind === 'step203') {
      const ext = kind === 'iges' ? 'igs' : 'step'; const fmt = kind === 'iges' ? 'igs' : kind;
      // 老版本 CAD：文件名也只用英文和数字(图号、序号)，避免中文路径打不开
      const nm = kind === 'step203' ? `${code}_${(node.p || 'ASM').replace(/\./g, '-')}_${(node.no || '').replace(/[^A-Za-z0-9_-]/g, '') || 'part'}_AP203` : base;
      const tip = toast('正在生成 ' + (kind === 'step203' ? 'STEP AP203' : kind.toUpperCase()) + ' 实体文件，整机可能要半分钟…');
      try {
        const r = await fetch(`/api/cad?code=${code}&p=${encodeURIComponent(node.p)}&fmt=${fmt}&name=${encodeURIComponent(nm + '.' + ext)}`, { cache: 'no-store' });
        if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || r.status); }
        save(await r.blob(), nm + '.' + ext);
      } finally { tip.remove(); }
      return;
    }
    const g = group(V, book, kind === 'stl' || kind === 'ply'); if (!g.children.length) return alert('当前没有可导出的三维模型');
    if (kind === 'stl') save(new Blob([new THREE.STLExporter().parse(g, { binary: true })], { type: 'model/stl' }), base + '.stl');
    if (kind === 'obj') save(new Blob([new THREE.OBJExporter().parse(g)], { type: 'text/plain' }), base + '.obj');
    if (kind === 'ply') new THREE.PLYExporter().parse(g, (res) => save(new Blob([res], { type: 'application/octet-stream' }), base + '.ply'), { binary: true });
    if (kind === 'glb') new THREE.GLTFExporter().parse(g, (res) => save(new Blob([res], { type: 'model/gltf-binary' }), base + '.glb'), (e) => alert('导出失败：' + e), { binary: true });
  }
  function menu(btn, ctx) {
    const previous = document.getElementById('expm');
    if (previous) { previous.dismiss(); return; }
    const target = ctx(), { V, book, node } = target;
    const items = V.items();
    if (!items.length) return;
    const m = document.createElement('div');
    m.id = 'expm'; m.className = 'expm';
    m.setAttribute('role', 'group'); m.setAttribute('aria-label', '模型导出格式');
    const header = document.createElement('div'); header.className = 'eh';
    header.textContent = [node.p ? '件 ' + node.p : '总装', node.no, node.n].filter(Boolean).join(' · ');
    const help = document.createElement('small');
    const ref = node.libId && !node.kids?.length && RK.models[target.code]?.geo?.[items[0].k]?.[0]?.referenceOnly;
    const single = book.training && node.q > 1 && !node.kids?.length && items.length === 1;
    const stepOnly = ref || (single && !(items[0].o || '').endsWith('#0'));
    help.textContent = (ref ? 'STEP 为标准件参考模型。' : book.mountedTraining ? '训练装配仅提供网格和截图。' :
      '实体按当前总装、部件或零件导出。') + '网格按当前可见模型导出。';
    header.append(help); m.append(header);
    for (const [kind, label, description] of FMT) {
      const cad = ['step', 'step203', 'iges'].includes(kind);
      if (cad && book.mountedTraining && !(kind === 'step' && ref)) continue;
      if (cad && stepOnly && kind !== 'step') continue;
      const option = document.createElement('button');
      option.type = 'button'; option.dataset.k = kind;
      const title = document.createElement('b'), hint = document.createElement('span');
      title.textContent = label; hint.textContent = description;
      option.append(title, hint); m.append(option);
    }
    const foot = document.createElement('small');
    foot.textContent = '单位 mm · STEP、IGES、STL、PLY 为 Z 轴向上，OBJ、GLB 为 Y 轴向上';
    m.append(foot);
    const listeners = new AbortController(), options = { signal: listeners.signal };
    function close() {
      listeners.abort(); m.remove(); btn.setAttribute('aria-expanded', 'false');
      btn.removeAttribute('aria-controls');
    }
    m.dismiss = close;
    btn.setAttribute('aria-expanded', 'true'); btn.setAttribute('aria-controls', m.id);
    document.body.append(m);
    // 工具栏会换行，窄屏下菜单可跨出三维窗口并独立滚动。
    const r = btn.getBoundingClientRect();
    const below = innerHeight - r.bottom - 14, above = r.top - 14;
    const up = below < m.offsetHeight && above > below;
    m.style.maxHeight = Math.max(0, up ? above : below) + 'px';
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + 'px';
    m.style.top = (up ? r.top - m.offsetHeight - 6 : r.bottom + 6) + 'px';
    m.onclick = (e) => {
      const option = e.target.closest('[data-k]'); if (!option) return;
      close(); btn.focus({preventScroll: true});
      run(option.dataset.k, target).catch(er => alert('导出失败，' + er.message));
    };
    document.addEventListener('click', e => { if (!m.contains(e.target) && !btn.contains(e.target)) close(); }, options);
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') { close(); btn.focus({preventScroll: true}); }
    }, options);
    window.addEventListener('hashchange', close, options);
    window.addEventListener('resize', close, options);
    if (btn.matches(':focus-visible')) m.querySelector('button')?.focus({preventScroll: true});
  }
  window.RKEXP = { menu, run };
})();
