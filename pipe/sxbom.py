"""AI生产系统 · Teamcenter PL BOM(xls) → 系统 BOM 树 (与 bom.read 同格式)
用法: python3 sxbom.py <PL.xls> <项目代号> <输出json>
规则(来自工厂历史人工拆图学习, 2026-12-04):
- Plate EN10029-<t>A-EN10025-2-S235JR → 钢板 t<t>, 材质换 Q235B, 下料尺寸 = Raw Measure 1×2, 每块板一张下料图
- 下料图名: 平板型式 - <上级图号>A_<版本>-<Find No.> Q235B,<件数>件,t<板厚>.DXF
- 螺栓/垫圈/焊接螺母/接地端子/管接头 = 标准件(外购); 凡士林等 = 外购; 型材(扁钢/管/圆钢) = 原材料下料
"""
import sys, re, json
import import_source as inputs
ZH = [(r'^Cooling unit', '空冷器'), (r'^Air inlet cowl', '进风罩'), (r'^Enclosure W', '机壳(焊接)'), (r'^Cover cpl\. ?_?PURGING', '吹扫口盖板组件'),
      (r'^Cover cpl', '盖板组件'), (r'^Cover F _?for cleaning', '清理口盖板'), (r'^Cover F _?for balancing', '动平衡口盖板'), (r'^Cover F _?air inlet', '进风口盖板'),
      (r'^Cover with handle', '带把手盖板'), (r'^Cover F', '盖板'), (r'^Plate', '钢板'), (r'^Flat bar', '扁钢'), (r'^Tube', '钢管'), (r'^Pipe', '钢管'),
      (r'^Round', '圆钢'), (r'^Wire_?mesh', '钢丝网'), (r'^(WELD|Weld) nut', '焊接螺母'), (r'^Screw', '六角螺栓'), (r'^Washer', '垫圈'),
      (r'^Earthing terminal', '接地端子'), (r'^Socket', '焊接管接头'), (r'^(VASELINE|Vaseline)', '导电凡士林'), (r'^Text Position', '文字说明')]
def zh(n):
    if re.match(r'^Pipe nuts?\b',n,re.I): return '管螺母'
    for p, z in ZH:
        if re.match(p, n, re.I): return z
    return n
def num(v):
    try: return float(v)
    except Exception: return 0.0
def classify(name, uom):
    if re.match(r'^Pipe nuts?\b', name, re.I): return 'std', None
    if re.match(r'^Strip .*EN10131-',name,re.I): return 'raw','plate'
    if re.match(r'^Plate', name): return 'raw', 'plate'
    if re.match(r'^Flat bar', name): return 'raw', 'flat'
    if re.match(r'^(Tube|Pipe)', name): return 'raw', ('alu' if re.search(r'AW-?\d{4}|EN ?AW', name) else 'pipe')
    if re.match(r'^Round', name): return 'raw', 'bar'
    if re.match(r'^Wire', name): return 'buy', None
    if re.match(r'^(WELD|Weld) nut|^Screw|^Washer|^Earthing|^Socket', name, re.I): return 'std', None
    if re.match(r'^Text Position', name): return 'skip', None
    if re.match(r'^(VASELINE|Vaseline)', name, re.I) or uom == 'KG': return 'buy', None
    return 'drawing', None
def pdf_revs(folder):
    """客户图纸 PDF 名 <图号>A_<页/版次>_<版本>.pdf → {图号: 最高版本}；下料图名里的版本取图纸版本，不取 BOM 版本"""
    return {k: inputs.DRAWING.match(p.name)[3].upper() for k,p in inputs.select_drawings(folder).items()}
def roles_of(R):
    """零件部位名：projects/<代号>/roles.json {路径: 名称}，否则取 asm.json 各件 why 的冒号前部分（去掉尺寸）"""
    import os
    f = os.path.join(R, 'roles.json')
    if os.path.exists(f): return json.load(open(f))
    f = os.path.join(R, 'asm.json'); out = {}
    if not os.path.exists(f): return out
    for k, v in json.load(open(f)).get('parts', {}).items():
        w = v.get('why') or ((v.get('inst') or [{}])[0].get('why') or '')
        head = re.split(r'[：:]', w)[0] if re.search(r'[：:]', w) else ''
        head = re.sub(r'\s*(Ø|D|t|长\s*)?\d[\d.x×X*]*(\s*t\d+)?', '', head).strip()
        head = re.split(r'[(（，,]', head)[0]
        head = re.sub(r'\s+', '', re.sub(r'(\s+[x×宽长高])+$', '', head))
        if head and len(head) <= 14: out[k] = head
    return out
def fixes_of(R):
    """projects/<代号>/bom_fix.json {路径: {"L": 2940, "note": "…"}}：确认过的客户 BOM 错误，按正确值生产并在 BOM 上标出"""
    import os; f = os.path.join(R, 'bom_fix.json')
    return json.load(open(f)) if os.path.exists(f) else {}
def read(xls, code, pdfdir=None, roles=None, fixes=None, family='', project_root=None):
    REV = pdf_revs(pdfdir or __import__('os').path.dirname(xls))
    rows, h, _ = inputs.table(xls, inputs.PL)
    C = {inputs.text(k): j for j,k in enumerate(rows[h])}
    if not ('Item Name(ML)' in C or 'BOM Line' in C):
        raise ValueError('PL 缺少 Item Name(ML) 或 BOM Line 名称列')
    def g(r, k):
        return r[C[k]] if k in C and C[k] < len(r) and r[C[k]] is not None else ''
    root = None; stack = {}; seen=set()
    for i, r in enumerate(rows[h+1:], h+2):
        if not any(inputs.text(x) for x in r): continue
        level = inputs.text(g(r,'Level'))
        if not re.fullmatch(r'\d+', level):
            raise ValueError('PL 第 %d 行层级为空或非法' % i)
        lv = int(level)
        item = inputs.component(g(r,'Item Id'), 'PL 第 %d 行物料号' % i)
        name = inputs.text(g(r, 'Item Name(ML)'))
        if not name:
            name = re.sub(r'^.+?/\d+;\d+-','',inputs.text(g(r,'BOM Line')))
            name = re.sub(r'\s+x\s+\d+(?:\.\d+)?$', '', name, flags=re.I)
        if not name: raise ValueError('PL 第 %d 行缺名称' % i)
        rev = inputs.text(g(r,'Revision State'))
        fn = inputs.text(g(r,'Find No.'))
        uom = inputs.text(g(r,'Unit Of Measure'))
        qty = inputs.positive(g(r,'Quantity'),'PL 第 %d 行用量'%i) if lv else 1
        if lv and (lv-1 not in stack or not fn or '.' in fn):
            raise ValueError('PL 第 %d 行缺少上级或有效件号，请检查 Level / Find No.' % i)
        if lv: inputs.component(fn, 'PL 件号')
        ptx = str(g(r, 'Position Text EN') or g(r, 'Position Text DE')).strip()
        if re.match(r'^Text Position', name) and ptx and classify(ptx, uom)[0] in ('std', 'buy', 'raw'):   # 文字行写的是实物(如 Weld nut DIN929-M12)：按实物进 BOM，不能跳过(客户三维里有)
            name = ptx
        mat = str(g(r, 'Material Data [Part]')).strip(); L, W = num(g(r, 'Raw Measure 1')), num(g(r, 'Raw Measure 2'))
        mass = num(g(r, 'Mass (net)') or g(r, 'Mass[CP]'))
        if lv == 0:
            if root or item.upper() != code.upper():
                raise ValueError('PL 根节点重复或物料号 %s 与项目 %s 不符' % (item,code))
            group = inputs.family(code, name, family)
            root = {'path': '', 'code': item, 'rev': rev, 'name': name, 'zh': group or zh(name), 'qty': 1, 'cls': 'drawing', 'kids': [], 'uw': mass}
            stack = {0: root}; continue
        c, sec = classify(name, uom)
        par = stack.get(lv - 1, root)
        n = {'path': (par['path'] + '.' if par['path'] else '') + fn, 'find': fn, 'mcode': item, 'rev': rev, 'name': name, 'zh': zh(name), 'spec': '', 'qty': qty,
             'L': 0.0, 'W': 0.0, 'H': 0.0, 'tw': 0.0, 'uw': mass, 'proc': '', 'cls': c, 'remark': '', 'kids': [], 'uom': uom}
        if n['path'] in seen: raise ValueError('PL 第 %d 行件号重复：%s' % (i,n['path']))
        seen.add(n['path'])
        if c == 'drawing':
            n['code'] = item
            docs = ' '.join(str(g(r, k)) for k in ('Represented By', 'Documentation'))
            revs = re.findall(re.escape(item) + r'A/RS-([A-Z]{2})/', docs)
            n['dno'] = item
            if not revs:   # 没有自己的图：用「Represented By」里代表它的那张图（工厂下料图按那张图的图号命名，库里已核实）
                stem = name.split()[0].lower()
                reps = [(c, rv) for c, rv, desc in re.findall(r'([A-Z0-9]{8,})A/RS-([A-Z]{2})/\d+;\d+-([^,]+)', docs)
                        if desc.lower().startswith(stem) and 'add.' not in desc.lower() and c != item]
                if reps: n['dno'], revs = reps[0][0], [reps[0][1]]; n['rep_by'] = reps[0][0]
            n['drev'] = REV.get(n['dno']) or (max(revs) if revs else rev)
        if c == 'raw':
            n['sec'] = sec
            if sec == 'plate':
                t = re.search(r'EN10029-(\d+(?:[.,]\d+)?)A', name) or re.search(r'^(\d+(?:[.,]\d+)?)A', mat)
                t = t or re.search(r'EN10131-(\d+(?:[.,]\d+)?)[xX×]',name)
                t = float(t.group(1).replace(',', '.')) if t else num(g(r,'Raw Measure 3'))
                if min(L,W,t) <= 0: raise ValueError('PL 件 %s 缺有效长、宽或板厚，请核对毛坯数据' % n['path'])
                n.update(H=t, L=L, W=W, size=str(t).rstrip('0').rstrip('.'))
                n['uw'] = round(L * W * t * 7.85e-6, 2) if L and W and t else mass
            else:
                rd = re.search(r'EN ?10060-(\d+(?:\.\d+)?)', name) if sec == 'bar' else None
                if rd: n.update(L=L, size='Ø' + rd.group(1))
                else: n.update(L=L, size=(re.search(r'(\d+(?:\.\d+)?[xX×]\d+(?:\.\d+)?)', name) or re.search(r'(OD\d+x\d+)', name) or re.search(r'(\d+)', name)).group(1))
            src = ' '.join([name, mat, str(g(r, 'Additional Name[Part]'))])
            m_ = re.search(r'(S\d{3}J[R0-2]\w*|E\d{3}\+?\w*|EN ?AW-?\d{4}(?:-T\d+)?)', src)
            n['spec'] = 'EN,' + (m_.group(1).replace('EN AW', 'EN AW-').replace('AW--', 'AW-') if m_ else src[-20:])
            if sec == 'alu': n.update(zh='冷却铝管 ' + n['size'], uom='根', spec='EN,EN AW-6060')   # 铝管：按长度切管(工程师 12-07：要有生产图)
        else:
            n['spec'] = mat
        if c == 'raw' and sec == 'plate': n['zh'] = ('钢板 t%g %d×%d' % (n['H'], max(L, W), min(L, W))) if L and W else '钢板 t%g' % n['H']
        elif n['cls'] == 'raw' and n.get('size') and sec != 'alu': n['zh'] = '%s %s' % (n['zh'], n['size'])
        rl = (roles or {}).get(n['path'])
        if rl and c == 'raw':       # 工程师 12-07：BOM 名称先显示部位，不能一排“钢板 t4”
            n['role'] = rl; n['zh'] = '%s %s' % (rl, ('t%g' % n['H']) if sec == 'plate' else n.get('size', ''))
            n['zh'] = n['zh'].strip()
        fx = (fixes or {}).get(n['path'])
        if fx and fx.get('drop'):                                    # 客户批准取消的零件(技术问题追踪表)：不进 BOM
            stack[lv] = n; [stack.pop(k) for k in [k for k in stack if k > lv]]; continue
        if fx:
            for k in ('L', 'W', 'H', 'qty'):
                if k in fx: n[k] = fx[k]
            if fx.get('chg'): n['size_signed'] = ['L' in fx, 'W' in fx]     # 客户批准改过的那一边，几何必须一致；BOM 更正值仍按取整核对
            if n.get('sec') in ('flat', 'pipe', 'alu', 'bar') and 'L' in fx and n.get('uw') and n['L']: pass
            if fx.get('chg'): n['remark'] = '【客户批准变更】' + fx['chg']
            else: n['bom_err'] = fx.get('note', ''); n['remark'] = '【客户BOM错误】' + fx.get('note', '')
        n['tw'] = round((n['uw'] or 0) * n['qty'], 2)
        par['kids'].append(n); stack[lv] = n
        for k in [k for k in stack if k > lv]: del stack[k]
    if not root or not root['kids']: raise ValueError('PL 没有可用的 BOM 明细')
    import site_rules
    site_rules.verify(code,project_root,inputs_only=True)
    site_rules.hook('bom', code, root, project_root=project_root)
    import product_rules
    product_rules.annotate(root)
    return root
def dxf_name(parent, n, qty, single=False, sep='-'):
    """工厂人工拆图命名。sep: '-'(2026-12 新包) 或 '_'(库里较早的写法)。单板部件不带序号。"""
    rev = parent.get('drev') or parent.get('rev') or 'AA'
    head = '%sA%s%s' % (parent.get('dno') or parent['code'], sep, rev) + ('' if single else '-' + n['find'])
    return '平板型式 - %s Q235B,%g件,t%g.DXF' % (head, qty, n['H'])
def plate_list(root):
    """所有要出下料图的钢板：[(父部件, 板, 每台件数, 下料图名)]"""
    import site_rules
    code = root.get('code','')
    spec = site_rules.verify(code)
    out = []
    def walk(n, mult):
        plates = [k for k in n['kids'] if k.get('sec') == 'plate']
        for k in n['kids']:
            if k.get('sec') == 'plate' or k.get('strip_cut'):
                name = k.get('dxf') or dxf_name(n, k, k['qty'], single=len(plates)==1 and len(n['kids'])<=2)
                qty = k['qty'] * mult
                stem = code+'-'+n['code']+'-'+k['path']
                out.append((n,k,qty,site_rules.cut_name(spec,stem,name,qty)))
            elif k['cls'] == 'drawing': walk(k, mult * k['qty'])
    walk(root, 1); return out
if __name__ == '__main__':
    xls, code, out = sys.argv[1:4]; root = read(xls, code)
    json.dump({'project': code, 'name': root['code'] + ' ' + root['zh'] + ' ' + root['name'], 'root': root}, open(out, 'w'), ensure_ascii=False, indent=0)
    import collections; c = collections.Counter()
    def walk(n, d=0):
        for k in n['kids']: c[k['cls'] + ('/' + k.get('sec') if k.get('sec') else '')] += 1; walk(k, d + 1)
    walk(root); print(code, root['code'], root['zh'], dict(c))
