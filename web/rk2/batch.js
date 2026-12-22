/* 加工和请购分别选择项目。临时套数只用于本次汇总，不改原 BOM。 */
(function () {
  const memory = new Map();
  const valid = n => Number.isSafeInteger(n) && n >= 1;
  const defaults = p => valid(+p.sets) ? +p.sets : 1;
  function read(mode, projects, current) {
    const key = 'rk.projects.v1.' + mode;
    let cfg = memory.get(key);
    if (!cfg) {
      try { cfg = JSON.parse(localStorage.getItem(key)); } catch (_) {}
    }
    if (!cfg || !Array.isArray(cfg.selected)) cfg = { follow: true, overrides: {}, expanded: true };
    const ids = new Set(projects.map(p => p.code));
    const selected = new Set(cfg.follow ? [current] : cfg.selected.filter(c => ids.has(c)));
    const overrides = new Map(Object.entries(cfg.overrides || {}).filter(([c,n]) => ids.has(c) && valid(n)));
    const state = { selected, overrides, expanded: cfg.expanded !== false, follow: !!cfg.follow,
      count: p => overrides.get(p.code) || defaults(p),
      save() {
        const next = { selected: [...selected], overrides: Object.fromEntries(overrides), expanded: state.expanded, follow: state.follow };
        memory.set(key, next);
        try { localStorage.setItem(key, JSON.stringify(next)); } catch (_) {}
      }
    };
    return state;
  }
  function scaleBook(b, sets) {
    // tq1 已包含上级组件数量，tq 可能已乘过全局套数。
    const order = b.order.map(o => {
      const single = o.tq1 ?? (o.tq != null ? o.tq / (b.sets || 1) : o.q);
      const blockCut = /禁止下料|暂停下料|不提供加工 CAD/.test([o.aw,o.rw,o.mnote].join(' '));
      // 扁钢改钢带时，毛坯长宽来自工艺，厚度仍取原截面第二个尺寸。
      const strip = o.sec === 'flat' && o.blank_l && o.blank_w && o.rt?.includes('LASER') &&
        String(o.sz).match(/^\s*\d+(?:\.\d+)?\s*[xX×*]\s*(\d+(?:\.\d+)?)\s*$/);
      return { ...o, blockCut, thickness: o.thickness || (strip ? +strip[1] : o.thickness), code: b.code, batchSets: sets, tq: (single ?? 0) * sets };
    });
    return { code: b.code, name: b.name, training: b.training, cutRelease:b.cutRelease, development:b.development, sets, fabRev: b.fabRev, order };
  }
  const label = books => (books.some(x=>x.development)?'开发评审 · 不下单　':books.some(x=>x.training)?'历史训练 · 仅供复核　':'')+books.map(b => b.code + ' × ' + b.sets + ' 套').join('、');
  const grade = s => {
    const value = String(s || '').trim();
    const short = RKU.matN(value);
    return short.endsWith('…') ? value : short;
  };
  function mount(main, mode, current, render) {
    const { esc, book } = RKU;
    const training=!!RK.projects.find(p=>p.code===current)?.training;
    const development=!!RK.projects.find(p=>p.code===current)?.development;
    const projects=RK.projects.filter(p=>!!p.training===training && !!p.development===development);
    const state = read(development?mode+'.dev':training?mode+'.training':mode, projects, current);
    const name = mode === 'cls' ? '加工' : '请购';
    const route = location.hash;
    main.innerHTML = `<div class="batch">
      <section class="batch-box" aria-label="${name}项目">
        <div class="batch-head"><button class="batch-toggle" aria-controls="batch-list" type="button">${development?'工装评审 · ':training?'历史训练 · ':''}选择${name}项目</button>
          <strong class="batch-total" aria-live="polite"></strong><div class="batch-summary"></div>
          <button type="button" class="btn sm ghost" data-pick="current">只选当前</button>
          <button type="button" class="btn sm ghost" data-pick="all">全选</button>
          <button type="button" class="btn sm ghost" data-pick="none">清空</button>
        </div>
        <div id="batch-list"><div class="batch-tools"><input type="search" placeholder="搜索项目号或名称" aria-label="搜索项目">
          <span>套数仅用于本页${name}，不改项目总套数</span><button type="button" class="batch-reset">恢复项目套数</button></div>
          <div class="batch-grid">${projects.map((p,i) => {
            const title = p.short || p.name || p.code;
            return `<div class="batch-project" data-index="${i}">
              <label title="${esc(p.name || title)}"><input type="checkbox" value="${esc(p.code)}" aria-label="选择 ${esc(p.code)}">
              <span><b>${esc(p.code)}</b><small>${esc(title)}</small></span></label>
              <input aria-label="${esc(p.code)} 本次套数" type="number" step="1" min="1" required value="${state.count(p)}"><span>套</span></div>`;
          }).join('')}</div><div class="batch-none" hidden>没有匹配的项目</div>
        </div>
      </section>
      <div class="batch-result"></div>
    </div>`;
    const el = main.firstElementChild, find = s => el.querySelector(s);
    const tiles = [...el.querySelectorAll('.batch-project')];
    const toggle = find('.batch-toggle'), result = find('.batch-result');
    const search = find('input[type=search]');
    let run = 0, timer;
    const active = id => id === run && el.isConnected && location.hash === route;
    function update(defer = false) {
      const id = ++run;
      clearTimeout(timer);
      const picked = projects.filter(p => state.selected.has(p.code));
      let bad = false;
      tiles.forEach((tile,i) => {
        const selected = state.selected.has(projects[i].code);
        tile.classList.toggle('chosen', selected);
        tile.querySelector('[type=checkbox]').checked = selected;
        const input = tile.querySelector('[type=number]');
        input.disabled = !selected;
        const invalid = selected && !valid(input.valueAsNumber);
        input.setAttribute('aria-invalid', String(invalid));
        bad ||= invalid;
      });
      toggle.setAttribute('aria-expanded',String(state.expanded));
      find('#batch-list').hidden = !state.expanded;
      const text = picked.map(p => p.code + ' × ' + state.count(p)).join('　');
      find('.batch-summary').textContent = bad ? '' : text;
      find('.batch-summary').title = text;
      find('.batch-total').textContent = '已选 ' + picked.length + ' 项目' + (bad ? '' : ' · ' + picked.reduce((n,p) => n + state.count(p),0) + ' 套');
      state.save();
      const message = msg => { result.innerHTML = '<div class="em">' + esc(msg) + '</div>'; };
      if (!picked.length) return message('请勾选要一起' + name + '的项目。');
      if (bad) return message('请将已选项目的套数填写为正整数。');
      const rows = picked.map(p => ({ code: p.code, sets: state.count(p) }));
      result.innerHTML = '<div class="em">正在汇总所选项目…</div>';
      async function load() {
        try {
          const books = await Promise.all(rows.map(async p => {
            try { return scaleBook(await book(p.code), p.sets); }
            catch (_) { throw new Error(p.code + ' 的 BOM 加载失败，请重试或取消勾选该项目。'); }
          }));
          if (!active(id)) return;
          const view = document.createElement('div');
          view.className = 'batch-view';
          await render(view, books, () => update());
          if (active(id)) result.replaceChildren(view);
        } catch (e) {
          if (!active(id)) return;
          message('未生成汇总。' + e.message);
          const retry = document.createElement('button');
          retry.className = 'btn'; retry.textContent = '重试'; retry.onclick = () => update();
          result.firstElementChild.append(' ',retry);
        }
      }
      timer = setTimeout(load, defer ? 260 : 0);
    }
    toggle.onclick = () => {
      state.expanded = !state.expanded; state.save();
      toggle.setAttribute('aria-expanded',String(state.expanded));
      find('#batch-list').hidden = !state.expanded;
    };
    search.oninput = () => {
      const q = search.value.trim().toLowerCase();
      tiles.forEach((tile,i) => { tile.hidden = ![projects[i].name,tile.textContent].join(' ').toLowerCase().includes(q); });
      find('.batch-none').hidden = tiles.some(t => !t.hidden);
    };
    el.querySelectorAll('[data-pick]').forEach(btn => btn.onclick = () => {
      state.selected.clear(); state.follow = btn.dataset.pick === 'current';
      if (state.follow) state.selected.add(current);
      if (btn.dataset.pick === 'all') projects.forEach(p => state.selected.add(p.code));
      search.value = ''; search.oninput(); update();
    });
    find('.batch-reset').onclick = () => {
      state.overrides.clear();
      tiles.forEach((t,i) => { t.querySelector('[type=number]').value = defaults(projects[i]); });
      update();
    };
    tiles.forEach((tile,i) => {
      const p = projects[i], check = tile.querySelector('[type=checkbox]'), qty = tile.querySelector('[type=number]');
      check.onchange = () => {
        state.follow = false;
        if (check.checked) state.selected.add(p.code);
        else { state.selected.delete(p.code); qty.value = state.count(p); }
        update(true);
      };
      qty.oninput = () => {
        const n = qty.valueAsNumber;
        if (valid(n)) {
          if (n === defaults(p)) state.overrides.delete(p.code);
          else state.overrides.set(p.code,n);
        }
        update(true);
      };
    });
    update();
  }
  // 排版会逐件计算并显示切割结果，避免误输入超大套数导致整个页面失去响应。
  function checkSize(n) {
    if (!Number.isFinite(n) || n > 50000) throw Error('单组排版件数过多，请核对套数或分批汇总。');
  }
  // 同一个拼焊件只在锯床和材料用量中拆成定尺扁钢，其余工序按成框数计。
  function sawRows(o) {
    if(!o.saw_pieces?.length || !o.rt?.includes('SAW')) return [o];
    const total=o.saw_pieces.reduce((s,p)=>s+p.qty*p.l*p.w*p.t,0);
    return o.saw_pieces.map(p=>{
      const spec='冷拉扁钢 '+p.w+'×'+p.t;
      return {...o,n:o.n+' · '+p.tag,sp2:spec,sz:p.w+'×'+p.t,thickness:null,
        dim_l:p.l,dim_w:p.w,dim_h:p.t,cut:'L='+p.l,saw_pieces:null,
        q:o.q*p.qty,tq:o.tq*p.qty,uw:o.uw*p.l*p.w*p.t/total};
    });
  }
  window.RKBatch = { mount, label, grade, checkSize, sawRows };
})();
