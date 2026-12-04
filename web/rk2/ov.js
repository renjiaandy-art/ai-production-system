/* 人工模型导入替换：上传 STEP/IGES/STL/OBJ/GLB → 自动对齐到原 AI 模型位置 → 可按 90° 调方向 → 确认替换；可随时恢复 AI 模型 */
(function () {
  const C = {};
  async function list(code, force) {
    if (!C[code] || force) { let a = []; try { const r = await fetch('/api/ov/list?code=' + code, { cache: 'no-store' }); if (r.ok) a = await r.json(); } catch (e) {} C[code] = { by: Object.fromEntries(a.map((x) => [x.p, x])), mesh: (C[code] && C[code].mesh) || {} }; }
    return C[code];
  }
  const active = (code, p) => !!(C[code] && C[code].by[p] && C[code].by[p].xf);
  function flat(root) {
    const pos = []; const v = new THREE.Vector3(); root.updateMatrixWorld(true);
    root.traverse((m) => { if (!m.isMesh) return; const g = m.geometry.index ? m.geometry.toNonIndexed() : m.geometry; const a = g.attributes.position; for (let i = 0; i < a.count; i++) { v.fromBufferAttribute(a, i).applyMatrix4(m.matrixWorld); pos.push(v.x, v.y, v.z); } });
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.computeVertexNormals(); g.computeBoundingBox(); return g;
  }
  function mesh(code, p) {
    const c = C[code], m = c.by[p]; const k = p + '@' + m.ts; if (c.mesh[k]) return c.mesh[k];
    const url = `/api/ov/file?code=${code}&p=${encodeURIComponent(p)}&t=${m.ts}`; const ext = m.mesh.split('.').pop();
    return (c.mesh[k] = new Promise((res, rej) => {
      if (ext === 'stl') new THREE.STLLoader().load(url, (g) => res(flat(new THREE.Mesh(g))), undefined, rej);
      else if (ext === 'obj') new THREE.OBJLoader().load(url, (o) => res(flat(o)), undefined, rej);
      else new THREE.GLTFLoader().load(url, (g) => res(flat(g.scene)), undefined, rej);
    }));
  }
  // 自动对齐：在 24 种 90° 摆法里找外形尺寸最接近原模型的，再把中心对到原模型中心
  const ROTS = (() => { const out = [], seen = new Set(); for (const x of [0, 1, 2, 3]) for (const y of [0, 1, 2, 3]) for (const z of [0, 1, 2, 3]) { const m = new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(x * Math.PI / 2, y * Math.PI / 2, z * Math.PI / 2, 'XYZ')); const k = m.elements.map((e) => Math.round(e)).join(); if (!seen.has(k)) { seen.add(k); out.push(m); } } return out; })();
  function fit(g, aiBox, rot) {
    const bb = g.boundingBox, co = bb.getCenter(new THREE.Vector3()), so = bb.getSize(new THREE.Vector3()), sa = aiBox.getSize(new THREE.Vector3()), ca = aiBox.getCenter(new THREE.Vector3());
    if (!rot) { let best = null; for (const R of ROTS) { const d = so.clone().applyMatrix4(new THREE.Matrix4().extractRotation(R)); const e = Math.abs(Math.abs(d.x) - sa.x) + Math.abs(Math.abs(d.y) - sa.y) + Math.abs(Math.abs(d.z) - sa.z); if (!best || e < best.e - 1e-6) best = { e, R }; } rot = best.R; }
    const M = new THREE.Matrix4().makeTranslation(ca.x, ca.y, ca.z).multiply(rot).multiply(new THREE.Matrix4().makeTranslation(-co.x, -co.y, -co.z));
    return { M, rot, dims: so, ai: sa };
  }
  async function upload(code, p, file) {
    const ext = file.name.split('.').pop().toLowerCase();
    const r = await fetch(`/api/ov/upload?code=${code}&p=${encodeURIComponent(p)}&fmt=${ext}&name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file });
    if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || r.status); }
    return list(code, true);
  }
  async function saveXf(code, p, M) { const r = await fetch(`/api/ov/xf?code=${code}&p=${encodeURIComponent(p)}`, { method: 'POST', body: JSON.stringify({ xf: M.elements }) }); if (!r.ok) throw new Error('保存失败'); return list(code, true); }
  async function remove(code, p) { const r = await fetch(`/api/ov/del?code=${code}&p=${encodeURIComponent(p)}`, { method: 'POST', body: '{}' }); if (!r.ok) throw new Error('恢复失败'); delete C[code].by[p]; return list(code, true); }
  window.RKOV = { list, active, mesh, fit, upload, saveXf, remove };
})();
