/* AI生产系统 v2 三维查看器：按 BOM 路径组织实例，单击选中、双击进入下一级部件 */
(function () {
  const MATC = { gen: 0xb9c0c8, ss: 0xd9dee4, zn: 0xc4cbd2, ny: 0x30343a, steel: 0xb9c0c8, perf: 0x3d7fd6, al: 0xdfe5ec, std: 0xd8b25a };
  const MATOP = { std: 0.45 };   // 标准件半透明(工程师 12-07)   // perf：冲孔板孔区（三维不开真孔，用蓝色表示）
  window.RK3D = function (host) {
    const ren = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    ren.setPixelRatio(Math.min(devicePixelRatio || 1, 2)); ren.setClearColor(0x1c2230); host.appendChild(ren.domElement);
    const scene = new THREE.Scene(); scene.add(new THREE.HemisphereLight(0xffffff, 0x3a4250, 0.95));
    const dl = new THREE.DirectionalLight(0xffffff, 0.75); dl.position.set(1, 1.6, 1.2); scene.add(dl);
    const dl2 = new THREE.DirectionalLight(0xffffff, 0.3); dl2.position.set(-1, 0.4, -1); scene.add(dl2);
    let undersideFill;
    const cam = new THREE.PerspectiveCamera(35, 1, 1, 1e6); const ctl = new THREE.OrbitControls(cam, ren.domElement); ctl.enableDamping = true; ctl.dampingFactor = 0.12;
    // 和 CAD 习惯一致：按住中键拖动 = 平移（右键也平移），滚轮缩放，左键旋转
    ctl.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN }; ctl.screenSpacePanning = true;
    const root = new THREE.Group(); scene.add(root); let anim = true, dirty = true;
    let geo = {}, gcache = {}, items = [], bb = null, ghost = false;
    const mats = {}, edgeMat = new THREE.LineBasicMaterial({ color: 0x1b2029, transparent: true, opacity: 0.55 });
    const matOf = (hex, op) => { const k = hex + ':' + (op || 1); return mats[k] || (mats[k] = new THREE.MeshStandardMaterial({ color: hex, metalness: 0.25, roughness: 0.6, transparent: !!op && op < 1, opacity: op || 1, depthWrite: !(op && op < 1) })); };
    const HL = new THREE.MeshStandardMaterial({ color: 0xffb020, emissive: 0x5a3a00, metalness: 0.2, roughness: 0.5 });
    let MESH = null, EX = null, reverseFront = false;
    // 分层爆炸的偏移量（每次显示/修正后算一次）
    function treeEx(base) {
      if (EX && EX.base === base) return EX;
      for (const it of items) it.obj.position.copy(it.bp);
      root.updateMatrixWorld(true);
      const ib = new Map(items.map((it) => [it, new THREE.Box3().setFromObject(it.obj)]));
      const all = new THREE.Box3(); ib.forEach((b) => all.union(b)); const C = all.getCenter(new THREE.Vector3());
      const sz = all.getSize(new THREE.Vector3()); const main = sz.x >= sz.y && sz.x >= sz.z ? new THREE.Vector3(1, 0, 0) : sz.z >= sz.y ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(0, 1, 0);
      const keyAt = (it, lv) => { if (lv >= 3) return 'i' + items.indexOf(it); const seg = it.p.split('.'); const dep = base + lv; return (it.o || '').split('|').filter((e) => e && e.split('#')[0].split('.').length <= dep).join('|') + '/' + seg.slice(0, dep).join('.'); };
      const groups = (arr, lv) => { const m = new Map(); for (const it of arr) { const k = keyAt(it, lv); (m.get(k) || m.set(k, []).get(k)).push(it); } return [...m.values()]; };
      const gbox = (arr) => { const b = new THREE.Box3(); arr.forEach((it) => b.union(ib.get(it))); return b; };
      const levels = []; const line = new Map();
      // 第 1 层：各总成离开整体中心
      const g1 = groups(items, 1);
      if (g1.length > 1) {
        const off = new Map();
        for (const g of g1) { const c = gbox(g).getCenter(new THREE.Vector3()); const d = c.clone().sub(C); const u = d.length() > 1e-6 ? d.clone().normalize() : main.clone(); g.forEach((it) => { off.set(it, d.clone().multiplyScalar(1.2)); line.set(it, u); }); }
        levels.push({ off });
      } else items.forEach((it) => line.set(it, main.clone()));
      // 第 2、3 层：在上一层的移动线上排开（只往外撑开，不往里挤）
      let parents = g1.length > 1 ? g1 : [items];
      for (const lv of [2, 3]) {
        const off = new Map(); let moved = false; const next = [];
        for (const P of parents) {
          const kids = groups(P, lv); next.push(...kids); if (kids.length < 2) continue;
          const u = line.get(P[0]) || main; const pc = gbox(P).getCenter(new THREE.Vector3());
          const info = kids.map((g) => { const b = gbox(g), c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3()); return { g, pr: c.clone().sub(pc).dot(u), h: (Math.abs(u.x) * s.x + Math.abs(u.y) * s.y + Math.abs(u.z) * s.z) / 2 }; }).sort((a, b) => a.pr - b.pr);
          const gap = Math.max(10, info.reduce((a, x) => a + x.h, 0) / info.length * 0.35); const t = [];
          info.forEach((x, i) => t.push(i ? Math.max(x.pr, t[i - 1] + info[i - 1].h + gap + x.h) : x.pr));
          const sh = t.reduce((a, b) => a + b, 0) / t.length - info.reduce((a, x) => a + x.pr, 0) / info.length;
          info.forEach((x, i) => { const d = (t[i] - sh - x.pr) * 1.15; if (Math.abs(d) > 0.5) moved = true; x.g.forEach((it) => off.set(it, u.clone().multiplyScalar(d))); });
        }
        if (moved) levels.push({ off });
        parents = next;
      }
      EX = { base, levels: levels.length ? levels : [{ off: new Map() }] };
      return EX;
    }               // v4 真实实体的三角网格：mesh.bin(坐标 float32 + 三角 uint32) + mesh.json 索引
    function shapeGeo(s) {
      if (s.type === 'mesh' || (s.m && MESH && MESH.parts[s.m])) {      // 多孔板导入时已预三角化(premesh.py)
        const ix = MESH && MESH.parts[s.m]; const g = new THREE.BufferGeometry();
        if (ix) {
          const pos = new Float32Array(MESH.buf, ix[0] * 4, ix[1] * 3); const idx = new Uint32Array(MESH.buf, MESH.posBytes + ix[2] * 4, ix[3] * 3);
          g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setIndex(new THREE.BufferAttribute(idx, 1)); g.computeVertexNormals();
        }
        return { g, e: new THREE.EdgesGeometry(g, 25) };
      }
      const sh = new THREE.Shape(); s.profile.forEach((p, i) => (i ? sh.lineTo(p[0], p[1]) : sh.moveTo(p[0], p[1])));
      for (const h of s.holes || []) {
        const pa = new THREE.Path();
        if (h.r) pa.absarc(h.c[0], h.c[1], h.r, 0, Math.PI * 2, true);
        else if (h.w) { pa.moveTo(h.x, h.y); pa.lineTo(h.x + h.w, h.y); pa.lineTo(h.x + h.w, h.y + h.h); pa.lineTo(h.x, h.y + h.h); pa.lineTo(h.x, h.y); }
        else if (h.pts) h.pts.forEach((p, i) => (i ? pa.lineTo(p[0], p[1]) : pa.moveTo(p[0], p[1])));
        sh.holes.push(pa);
      }
      const g = new THREE.ExtrudeGeometry(sh, { depth: Math.max(s.depth || 1, 0.3), bevelEnabled: false, curveSegments: 20 });
      return { g, e: new THREE.EdgesGeometry(g, 28) };
    }
    function part(key) {
      if (!gcache[key]) gcache[key] = (geo[key] || []).map((s) => ({ s, ...shapeGeo(s) }));
      const grp = new THREE.Group();
      for (const c of gcache[key]) {
        const m = new THREE.Mesh(c.g, matOf(MATC[c.s.mat] || MATC.gen, MATOP[c.s.mat])); m.userData.mat = c.s.mat;
        const l = new THREE.LineSegments(c.e, edgeMat); m.add(l);
        m.position.set(...(c.s.pos || [0, 0, 0])); m.rotation.set(...(c.s.rot || [0, 0, 0]).map((d) => d * Math.PI / 180)); grp.add(m);
      }
      return grp;
    }
    function resize() { const w = host.clientWidth || 1, h = host.clientHeight || 1; ren.setSize(w, h); cam.aspect = w / h; cam.updateProjectionMatrix(); dirty = true; }
    new ResizeObserver(resize).observe(host); resize();
    (function loop() { requestAnimationFrame(loop); if (!anim) return; const ch = ctl.update(); if (ch || dirty) { ren.render(scene, cam); dirty = false; } })();
    const mark = () => (dirty = true); ctl.addEventListener('change', mark);
    const api = {
      setGeo(g, mesh, front) { reverseFront = front === "-Z";
        if (reverseFront && !undersideFill) {
          undersideFill = new THREE.DirectionalLight(0xffffff, .92);
          undersideFill.position.set(-.25,-1,-.18); scene.add(undersideFill);
        }
        if (undersideFill) undersideFill.visible = reverseFront;
        geo = g; gcache = {}; MESH = mesh || null; },
      // list: [{k, p, o, t:[x,y,z], r:[rx,ry,rz], info}]
      show(list) {
        root.clear(); items = [];
        for (const it of list) {
          if (!geo[it.k]) continue; const g = part(it.k); g.position.set(...it.t); g.rotation.set(...it.r.map((d) => d * Math.PI / 180));
          g.userData.it = it; it.obj = g; root.add(g); items.push(it);
        }
        root.updateMatrixWorld(true); bb = new THREE.Box3().setFromObject(root); api.rebase(); dirty = true; return items.length;
      },
      items: () => items,
      partBox(key) { const g = part(key); g.updateMatrixWorld(true); return new THREE.Box3().setFromObject(g); },
      setOv(it, geom, M, ghost) {
        const keep = ghost ? it.obj.children.slice() : []; it.obj.clear();
        keep.forEach((c) => { c.material = matOf(0x9aa4b2, 0.18); if (c.children[0]) c.children[0].visible = false; c.userData.ghost = 1; it.obj.add(c); });
        const m = new THREE.Mesh(geom, matOf(0xd9a066)); m.matrixAutoUpdate = false; m.matrix.copy(M); m.userData.ov = 1;
        if (geom.attributes.position.count < 600000) m.add(new THREE.LineSegments(new THREE.EdgesGeometry(geom, 30), edgeMat));
        it.obj.add(m); it.ov = true; root.updateMatrixWorld(true); bb = new THREE.Box3().setFromObject(root); dirty = true;
      },
      bbox: () => bb,
      // 核对图纸用：H 隐藏选中的件（可连续隐藏多个），V 全部显示
      hide(list) { list.forEach((it) => { it.hid = 1; it.obj.visible = false; }); dirty = true; return items.filter((it) => it.hid).length; },
      unhideAll() { items.forEach((it) => (it.hid = 0)); dirty = true; },
      paint(colorFn, ghostFn) {
        for (const it of items) {
          const c = colorFn ? colorFn(it) : null, gh = ghostFn && ghostFn(it);
          it.obj.visible = gh !== 'hide' && !it.hid;
          const op = gh === 'ghost' ? 0.12 : gh === 'semi' ? 0.4 : typeof gh === 'number' ? gh : 1;          // semi：标准件/外购件半透明（RJ 11-01）
          it.obj.children.forEach((m) => { if (m.userData.ghost) return; m.material = c === 'hl' ? (op < 1 ? matOf(0xffb020, op) : HL) : matOf(c == null ? (m.userData.ov ? 0xd9a066 : MATC[m.userData.mat] || MATC.gen) : c, op || (c == null ? MATOP[m.userData.mat] : undefined)); if (m.children[0]) m.children[0].visible = gh !== 'ghost'; });
        }
        dirty = true;
      },
      view(v) {
        if (!bb || bb.isEmpty()) return; const c = bb.getCenter(new THREE.Vector3());
        const dir = { iso: [0.85, 0.62, 1], front: [0, 0, 1], top: [0, 1, 0.0001], bottom: [0,-1,0.0001], side: [-1, 0, 0], back: [0, 0, -1], rearIso: [0.85, 0.62, -1] }[v || 'iso'];
        if (reverseFront) { dir[0]*=-1; dir[2]*=-1; }
        const n = new THREE.Vector3(...dir).normalize(); const up = v === 'top' ? new THREE.Vector3(0, 0, -1) : new THREE.Vector3(0, 1, 0);
        const xr = new THREE.Vector3().crossVectors(up, n).normalize(), yr = new THREE.Vector3().crossVectors(n, xr);
        let w = 0, h = 0, dd = 0; for (const x of [bb.min.x, bb.max.x]) for (const y of [bb.min.y, bb.max.y]) for (const z of [bb.min.z, bb.max.z]) { const q = new THREE.Vector3(x, y, z).sub(c); w = Math.max(w, Math.abs(q.dot(xr))); h = Math.max(h, Math.abs(q.dot(yr))); dd = Math.max(dd, Math.abs(q.dot(n))); }
        const fv = cam.fov * Math.PI / 180, fh = 2 * Math.atan(Math.tan(fv / 2) * cam.aspect);
        const dist = Math.max(h / Math.tan(fv / 2), w / Math.tan(fh / 2)) * 1.12 + dd;
        cam.position.copy(c).addScaledVector(n, dist); cam.near = Math.max(1, dist / 500); cam.far = dist * 20; cam.updateProjectionMatrix(); ctl.target.copy(c); ctl.update(); dirty = true;
      },
      spin(on, speed) { ctl.autoRotate = !!on; ctl.autoRotateSpeed = speed || 1.2; dirty = true; },
      focus(objs) {
        const b = new THREE.Box3(); objs.forEach((o) => b.expandByObject(o)); if (b.isEmpty()) return;
        const c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3()).length(); const dir = cam.position.clone().sub(ctl.target).normalize();
        ctl.target.copy(c); cam.position.copy(c).addScaledVector(dir, s * 1.3 + 100); ctl.update();
      },
      pick(ev) {
        const r = ren.domElement.getBoundingClientRect(); const v = new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
        const rc = new THREE.Raycaster(); rc.setFromCamera(v, cam);
        const hit = rc.intersectObjects(root.children, true).find((h) => h.object.isMesh && h.object.visible && h.object.parent.visible && !(h.object.material.opacity < 0.3));          // 半透明的外购件也能点选，虚化(0.12)的不选
        if (!hit) return null; let o = hit.object; while (o && !o.userData.it) o = o.parent; return o ? o.userData.it : null;
      },
      // 当前姿态记为"原位"（爆炸从这里算；人工修正后要重记）
      rebase() { for (const it of items) { it.bp = it.obj.position.clone(); it.c0 = null; } EX = null; },
      // 人工微调：对一组件左乘变换矩阵（世界坐标）
      xform(list, M) { for (const it of list) { it.obj.applyMatrix4(M); it.obj.updateMatrixWorld(true); } bb = new THREE.Box3().setFromObject(root); dirty = true; },
      boxOf(list) { const b = new THREE.Box3(); list.forEach((it) => b.expandByObject(it.obj)); return b; },
      addMesh(g) { const m = new THREE.Mesh(g, matOf(0xb9c0c8)); m.add(new THREE.LineSegments(new THREE.EdgesGeometry(g, 30), edgeMat)); root.add(m); root.updateMatrixWorld(true); bb = new THREE.Box3().setFromObject(root); dirty = true; },
      // 爆炸：mode='all' 整体按中心炸开；mode='tree' 分层：先按总成炸开 → 各总成在自己的移动线上再炸开下一层 → 最后到单个零件
      explode(f, mode, base) {
        if (!bb || bb.isEmpty()) return;
        if (mode !== 'tree') {
          const C = bb.getCenter(new THREE.Vector3());
          for (const it of items) {
            if (!it.c0) { it.obj.position.copy(it.bp); it.obj.updateMatrixWorld(true); it.c0 = new THREE.Box3().setFromObject(it.obj).getCenter(new THREE.Vector3()); }
            const d = it.c0.clone().sub(C); it.obj.position.copy(it.bp).addScaledVector(d, f * 1.2);
          }
          dirty = true; return;
        }
        const T = treeEx(base || 0), L = T.levels.length;
        for (const it of items) {
          const p = it.bp.clone();
          T.levels.forEach((lv, k) => { const a = Math.max(0, Math.min(1, f * L - k)); const o = lv.off.get(it); if (o && a) p.addScaledVector(o, a); });
          it.obj.position.copy(p);
        }
        dirty = true;
      },
      canvas: ren.domElement,
      // 正投影出图：返回 {img, w, h, scale(mm/px), box:[minx,miny,maxx,maxy] mm(视图平面)}
      ortho(view, px) {
        if (!bb || bb.isEmpty()) return null; const c = bb.getCenter(new THREE.Vector3()), s = bb.getSize(new THREE.Vector3());
        const A = { front: { d: [0, 0, 1], u: [0, 1, 0], w: s.x, h: s.y }, top: { d: [0, 1, 0], u: [0, 0, -1], w: s.x, h: s.z }, side: { d: [-1, 0, 0], u: [0, 1, 0], w: s.z, h: s.y }, iso: { d: [0.85, 0.62, 1], u: [0, 1, 0] } }[view];
        let w = A.w, h = A.h;
        if (view === 'iso') { const pts = []; const n = new THREE.Vector3(...A.d).normalize(), up = new THREE.Vector3(0, 1, 0), xr = new THREE.Vector3().crossVectors(up, n).normalize(), yr = new THREE.Vector3().crossVectors(n, xr); for (const x of [bb.min.x, bb.max.x]) for (const y of [bb.min.y, bb.max.y]) for (const z of [bb.min.z, bb.max.z]) { const q = new THREE.Vector3(x, y, z).sub(c); pts.push([q.dot(xr), q.dot(yr)]); } w = Math.max(...pts.map((q) => q[0])) - Math.min(...pts.map((q) => q[0])); h = Math.max(...pts.map((q) => q[1])) - Math.min(...pts.map((q) => q[1])); }
        const m = Math.max(w, h) * 0.04 + 1, W = w + 2 * m, H = h + 2 * m; const k = px / Math.max(W, H); const iw = Math.max(2, Math.round(W * k)), ih = Math.max(2, Math.round(H * k));
        const oc = new THREE.OrthographicCamera(-W / 2, W / 2, H / 2, -H / 2, 0.1, 1e6); const n = new THREE.Vector3(...A.d).normalize(); const D = s.length() * 2 + 1000;
        oc.position.copy(c).addScaledVector(n, D); oc.up.set(...A.u); oc.lookAt(c); oc.far = D * 3; oc.updateProjectionMatrix();
        const prev = { cc: ren.getClearColor(new THREE.Color()).getHex(), w: ren.domElement.width, h: ren.domElement.height, pr: ren.getPixelRatio() };
        anim = false; ren.setPixelRatio(1); ren.setSize(iw, ih, false); ren.setClearColor(0xffffff);
        const save = []; root.traverse((o) => { if (o.isMesh) { save.push([o, o.material]); o.material = matOf(0xeef1f4); } if (o.isLineSegments) { save.push([o, o.material]); o.material = this._ink || (this._ink = new THREE.LineBasicMaterial({ color: 0x111111 })); } });
        ren.render(scene, oc); const img = ren.domElement.toDataURL('image/png');
        save.forEach(([o, mm]) => (o.material = mm)); ren.setClearColor(prev.cc); ren.setPixelRatio(Math.min(devicePixelRatio || 1, 2)); resize(); anim = true; dirty = true;
        return { img, iw, ih, mmW: W, mmH: H, w, h };
      },
      dispose() { anim = false; ren.dispose(); host.innerHTML = ''; },
    };
    return api;
  };
})();
