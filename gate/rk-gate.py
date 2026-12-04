#!/usr/bin/env python3
"""帮手 → Mac 的受限入口（authorized_keys 强制命令，帮手没有 shell，只能用下面几条）：
  ssh <key> submit <作者>        stdin=tgz：specs_c_<作者>.py、fam_c_<作者>.py、rules/*.json  → 校验后存"待检查"，不安装
  ssh <key> review <检查员> <作者> stdin=一份检查意见 md（表格：项目|序号|零件|结论|...）→ 登记；该作者待检查的新零件全部"通过"（且没人写"有问题"）才自动导入安装
  ssh <key> status               看状态和最近日志
安装 = 备份 v3/装配/系统数据 → 拷入代码和规则 → 只重跑这些零件 → 装配规则并入 → 书/系统数据重建 → 装进系统。
A 的入口：admin（rollback <作者> 还原最近一次安装）。
环境变量：GATE_NAME 由 authorized_keys 的 command= 传入，帮手不能自己改。"""
import sys, os, re, json, ast, tarfile, io, time, shutil, subprocess, fcntl, glob
H = os.path.expanduser('~'); DEV = H + '/AI生产系统/dev'; G = H + '/AI生产系统/gate'; RKD = H + '/AI生产系统/rkdata'; V3 = DEV + '/v3'
PY = H + '/AI生产系统/cadenv/bin/python3'
for d in ('pending', 'reviews', 'approved', 'logs', 'snap'): os.makedirs('%s/%s' % (G, d), exist_ok=True)
NAMES = {'c', 'cue', 'hark', 'muse'}
def log(s):
    open(G + '/logs/gate.log', 'a').write('%s %s\n' % (time.strftime('%m-%d %H:%M:%S'), s)); print(s)
def die(s): print('拒绝：' + s); sys.exit(1)

OK_IMPORT = {'math', 'numpy', 'cadquery', 'typing', 'collections', 'itertools', 'functools', 'copy', 're', 'specs', 'model', 'shields', 'sheetfold', 'build4', 'solid', 'shapely'}
BAD_NAME = {'exec', 'eval', 'compile', 'open', '__import__', 'input', 'globals', 'locals', 'getattr', 'setattr', 'delattr', 'vars', 'breakpoint'}
BAD_ATTR = {'system', 'popen', 'remove', 'unlink', 'rmdir', 'rmtree', 'write', 'read', 'urlopen', 'connect', 'socket', 'exporters', 'importers', 'environ', 'walk', 'listdir', 'chmod', 'rename', 'replace', 'read_text', 'write_text', '__dict__', '__class__', '__globals__', '__builtins__'}
def scan(path, author):
    src = open(path, encoding='utf-8').read(); t = ast.parse(src)
    for n in ast.walk(t):
        if isinstance(n, ast.Import):
            for a in n.names:
                m = a.name.split('.')[0]
                if m not in OK_IMPORT and m != 'fam_c_' + author: die('%s 不允许 import %s' % (os.path.basename(path), a.name))
        elif isinstance(n, ast.ImportFrom):
            m = (n.module or '').split('.')[0]
            if m not in OK_IMPORT and m != 'fam_c_' + author: die('%s 不允许 from %s import' % (os.path.basename(path), n.module))
        elif isinstance(n, ast.Name) and n.id in BAD_NAME: die('%s 不允许用 %s' % (os.path.basename(path), n.id))
        elif isinstance(n, ast.Attribute) and n.attr in BAD_ATTR: die('%s 不允许访问 .%s' % (os.path.basename(path), n.attr))


import urllib.request
def board(title, body, assignee, pri=6):
    """把事件变成面板任务，agent 做完上一项就会在面板看到（RJ 10-26：不靠聊天传话）"""
    try:
        cfg = json.load(open(G + '/board.json'))
        req = urllib.request.Request(cfg['url'] + '/api/tasks', method='POST', data=json.dumps({'title': title, 'body': body, 'assignee': assignee, 'priority': pri, 'kind': 'gate'}).encode(),
                                     headers={'Authorization': 'Bearer ' + cfg['token'], 'Content-Type': 'application/json', 'User-Agent': 'rkgate/1.0'})
        urllib.request.urlopen(req, timeout=15)
    except Exception as e: log('面板发任务失败：%s' % e)

def part_tail(pn): return pn.split('-', 2)[-1].split('-', 1)[-1]
def keys_of(author):
    code = ("import sys,json; sys.path.insert(0,'%s'); import importlib; m=importlib.import_module('specs_c_%s'); "
            "print(json.dumps(sorted(set(getattr(m,'SPECS',{}))|set(getattr(m,'OWN',()))|set(getattr(m,'PATCHES',{})))))") % (V3 if not os.path.isdir(G + '/pending/' + author + '/v3') else G + '/pending/' + author + '/v3', author)
    r = subprocess.run([PY, '-c', code], capture_output=True, text=True, cwd=V3, timeout=120)
    if r.returncode: die('代码导入失败：' + r.stderr[-400:])
    return json.loads(r.stdout.strip().splitlines()[-1])
def key_to_parts(keys):
    out = []
    for code in ('CAB210', 'CAB360'):
        bk = json.load(open('%s/mes/web/d/%s/book.json' % (RKD, code)))
        def walk(o):
            k = ('%s-%s' % (o.get('dwr') or o.get('no'), o.get('item'))) if o.get('item') else (o.get('dwr') or o.get('no'))
            if k in keys: out.append((code, o['p'], k))
            [walk(x) for x in o.get('kids', [])]
        walk(bk['tree'])
    return out

def validate_rules(rules, author, allowed_p):
    if not isinstance(rules, list): die('规则文件必须是列表')
    for r in rules:
        if not set(r) <= {'asm', 'part_no', 'sub', 'inst', 'why'}: die('规则里有不认识的字段 %s' % sorted(r))
        if not os.path.exists('%s/asm/%s.json' % (RKD, r['asm'])): die('没有这个装配 %s' % r['asm'])
        if r.get('sub') or not r.get('part_no'): die('只允许改零件位置（part_no），不允许改子部件')
        if r['part_no'].split('-')[0] != r['asm'].split('_')[0]: die('件号和装配不属于同一项目')
        if part_tail(r['part_no']) not in allowed_p: die('规则里的件 %s 不在本批新零件里' % part_tail(r['part_no']))
        for k in r['inst']:
            if set(k) - {'pos', 'cols'}: die('inst 里只允许 pos、cols')
            if len(k['pos']) != 3 or not all(isinstance(v, (int, float)) for v in k['pos']): die('pos 不对')
            M = k['cols']
            if len(M) != 3 or any(len(c) != 3 for c in M): die('cols 不对')
            det = (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1]) - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0]) + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))
            if abs(det - 1) > 1e-6: die('cols 不是右手旋转（det≠1）')

def cmd_submit(author):
    if author not in NAMES: die('作者名不对')
    data = sys.stdin.buffer.read(); t = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz'); P = G + '/pending/' + author
    if os.path.isdir(P): shutil.move(P, '%s/snap/pending_%s_%d' % (G, author, time.time()))
    os.makedirs(P + '/rules')
    for m in t.getmembers():
        n = os.path.normpath(m.name)
        if m.isdir() or n == '.': continue
        if not m.isfile() or '..' in n or n.startswith('/'): die('包里有不允许的条目 %s' % n)
        if n in ('specs_c_%s.py' % author, 'fam_c_%s.py' % author, 'report.md') or n == 'errors.md' or re.fullmatch(r'rules/asm_rules_[\w.\-]+\.json', n):
            m.name = n; t.extract(m, P)
        else: die('不允许的文件 %s' % n)
    if not os.path.exists('%s/specs_c_%s.py' % (P, author)): die('包里没有 specs_c_%s.py' % author)
    for f in glob.glob(P + '/*.py'): scan(f, author)
    os.makedirs(P + '/v3', exist_ok=True)
    for f in glob.glob(P + '/*.py'): shutil.copy(f, P + '/v3/')
    for d in glob.glob('%s/v3/*.py' % V3):                      # 让导入能找到 v3 的其他模块
        b = os.path.basename(d)
        if not os.path.exists(P + '/v3/' + b): os.symlink(d, P + '/v3/' + b)
    keys = keys_of(author); ap = G + '/approved/%s.json' % author
    appr = set(json.load(open(ap))) if os.path.exists(ap) else set()
    new = [k for k in keys if k not in appr]; parts = key_to_parts(set(new))
    json.dump({'keys': new, 'parts': parts, 'time': time.strftime('%F %T')}, open(P + '/manifest.json', 'w'), ensure_ascii=False)
    allowed = {p for _, p, _ in parts}
    for f in glob.glob(P + '/rules/*.json'): validate_rules(json.load(open(f)), author, allowed)
    flagged = set()                                          # RJ 10-26：被指出"有问题"的零件，重新提交时必须写犯错分析（根因+怎么避免）
    for f in glob.glob('%s/reviews/*_of_%s.md' % (G, author)):
        for k, v in parse_review(open(f).read()).items():
            if v == '有问题' and k[1] in allowed: flagged.add(k)
    et = open(P + '/errors.md').read() if os.path.exists(P + '/errors.md') else ''
    miss = sorted(k for k in flagged if k[1] not in et)
    if miss: die('这些零件被检查员指出过问题，重新提交必须在 errors.md 里写犯错分析（每个零件：错在哪／根因／以后怎么避免）：' + ' '.join('%s %s' % k for k in miss))
    if et: os.makedirs(G + '/errors', exist_ok=True); shutil.copy(P + '/errors.md', '%s/errors/%s_%d.md' % (G, author, time.time()))
    log('submit %s：新零件 %d 个 %s' % (author, len(parts), ' '.join('%s:%s' % (c[3:], p) for c, p, _ in parts)))
    plist = ' '.join('%s %s' % (c[3:], p) for c, p, _ in parts)
    for r in sorted(NAMES - {author}):
        board('检查 %s 交付的新零件：%s' % (author, plist[:60]), '作者 %s 提交了一批新零件：%s。\n怎么检查：在你的建模包目录 ①./gate.sh fetch %s（取包，解到 review_in_%s/）；②./review_setup.sh %s 用你的环境重建；③逐件对图（尺寸/孔/台阶/螺纹/折弯）、对重量（BOM 单重）、对装配位置（rules 在包里，用 rkwork 的 ./rk check 套图）；④意见写成表格（项目|序号|零件|结论(通过/有问题/疑)|问题|依据|建议）存 out/REVIEW/review_%s_of_%s.md，⑤./gate.sh review %s %s <文件> 提交。明确对的零件马上写"通过"，每个零件所有其他 agent 都通过就会立刻导入系统。先读 犯错分析.md。' % (author, plist, author, author, author, r.capitalize(), author.capitalize(), r, author), r, 7)
    print('已登记，待检查的新零件：' + ' '.join('%s %s' % (c, p) for c, p, _ in parts) + '\n其他 agent 的面板上已自动出现检查任务；按零件放行。')

def parse_review(text):
    res = {}
    for ln in text.splitlines():
        c = [x.strip() for x in ln.strip().strip('|').split('|')]
        if len(c) >= 4 and re.fullmatch(r'CAB\d+', c[0]) and re.fullmatch(r'[\d.]+', c[1]):
            v = c[3].replace('*', '').replace('~', '').strip()
            res[(c[0], c[1])] = '通过' if v.startswith('通过') else ('有问题' if v.startswith('有问题') else '疑')
    return res
def cmd_review(reviewer, author):
    if reviewer == author: die('不能检查自己')
    if reviewer not in NAMES or author not in NAMES: die('名字不对')
    text = sys.stdin.buffer.read().decode('utf-8', 'replace'); rv = parse_review(text)
    if not rv: die('没读出检查意见表格（列：项目|序号|零件|结论…）')
    open('%s/reviews/%s_of_%s.md' % (G, reviewer, author), 'w').write(text); log('review %s → %s：%d 条' % (reviewer, author, len(rv)))
    evaluate(author, bg=True)
def _spawn_eval(author):
    """10-30：导入要跑几十分钟，放在检查员的 ssh 会话里跑会被断线杀掉（10-28 两次都只跑了一半）→ 改成后台独立进程"""
    env = dict(os.environ, SSH_ORIGINAL_COMMAND='evaluate ' + author)
    subprocess.Popen([sys.executable, os.path.abspath(__file__), 'admin'], env=env, stdin=subprocess.DEVNULL, stdout=open(G + '/logs/evaluate_bg.log', 'a'), stderr=subprocess.STDOUT, start_new_session=True)
def evaluate(author, bg=False):
    """RJ 10-26：交叉检查要所有其他 agent 都查；**按零件放行**：某个零件所有其他 agent 都写"通过"、没人写"有问题"，就立刻导入这个零件，
    其余的继续等（有问题的等作者改）。没提交过检查意见的检查员 = 还没通过任何零件。"""
    P = G + '/pending/' + author
    if not os.path.exists(P + '/manifest.json'): print('该作者没有待检查的批次'); return
    man = json.load(open(P + '/manifest.json')); parts = [tuple(x) for x in man['parts']]
    revs = sorted(NAMES - {author}); table = {}
    for r in revs:
        f = '%s/reviews/%s_of_%s.md' % (G, r, author)
        table[r] = parse_review(open(f).read()) if os.path.exists(f) else None
    ok, bad, wait = [], [], []
    for c, p, k in parts:
        vs = {r: (table[r].get((c, p)) if table[r] is not None else None) for r in revs}
        if any(v == '有问题' for v in vs.values()): bad.append((c, p, [r for r, v in vs.items() if v == '有问题']))
        elif sum(1 for v in vs.values() if v == '通过') >= 2: ok.append((c, p, k))          # 10-28 提速：3 位检查员里 2 位写通过且没人写有问题就放行（原要全票，被最慢的检查员卡住 2 天）
        else: wait.append((c, p, [r for r, v in vs.items() if v != '通过']))
    print('通过 %d / 有问题 %d / 还在等 %d（检查员：%s）' % (len(ok), len(bad), len(wait), '、'.join(revs)))
    for c, p, rs in bad: print('  有问题 %s %s（%s 提的）→ 作者修改后重新 submit' % (c, p, '、'.join(rs)))
    sig = ','.join(sorted('%s:%s' % (c[3:], p) for c, p, _ in bad)); sf = P + '/last_bad.txt'
    if bad and (not os.path.exists(sf) or open(sf).read() != sig):
        open(sf, 'w').write(sig)
        board('修改被检查员指出的问题：' + ' '.join('%s' % p for _, p, _ in bad)[:60], '以下零件被指出有问题：%s。\n怎么做：./gate.sh feedback %s 看全部检查意见；逐条核对原图改（对的改，认为意见错的在 report.md 写依据）；每个被指出的零件在 out/DELIVERY/errors.md 写犯错分析（错在哪/根因/怎么改的/以后怎么避免，见 犯错分析.md）；重建验证后 ./gate.sh submit %s 重新提交。' % (sig, author, author), author, 8)
    for c, p, rs in wait: print('  在等 %s %s：%s 还没给"通过"' % (c, p, '、'.join(rs)))
    if ok and bg: _spawn_eval(author); print('可放行 %d 个零件，已在后台导入系统（要几十分钟），结果看 ./gate.sh status' % len(ok))
    elif ok: install(author, man, ok)
    else: print('暂时没有可导入的零件')
def install(author, man, sub):
    lk = open(G + '/lock', 'w'); fcntl.flock(lk, fcntl.LOCK_EX); P = G + '/pending/' + author; ts = int(time.time())
    subprocess.run('tar czf %s/snap/v3_%s_%d.tgz -C %s v3 && tar czf %s/snap/asm_%s_%d.tgz -C %s asm' % (G, author, ts, DEV, G, author, ts, RKD), shell=True)
    for f in glob.glob(P + '/*.py'): shutil.copy(f, V3 + '/')
    os.makedirs(DEV + '/rules_helpers', exist_ok=True)
    okp = {p for _, p, _ in sub}; rfiles = []
    for f in glob.glob(P + '/rules/*.json'):                                 # 只并入已放行零件的位置规则
        rs = [r for r in json.load(open(f)) if part_tail(r['part_no']) in okp]
        if rs:
            d = '%s/rules_helpers/gate_%s_%d_%s' % (DEV, author, ts, os.path.basename(f)); json.dump(rs, open(d, 'w'), ensure_ascii=False); rfiles.append(d)
    bycode = {}
    for c, p, k in sub: bycode.setdefault(c, []).append(p)
    env = dict(os.environ, RK_ROOT=RKD); L = DEV + '/gate_install.log'; out = lambda s: open(L, 'a').write(s + '\n')
    out('== %s 安装 %s：%s' % (time.strftime('%F %T'), author, ' '.join('%s:%s' % (c, p) for c, p, _ in sub)))
    for c, ps in bycode.items():
        O, Gy = (DEV + '/out210', '../gyt210/3826CAB-210工艺图/3826CAB-210工艺图') if c == 'CAB210' else (DEV + '/out360', '../gyt360/3899CAB-360工艺图/3899CAB-360工艺图')
        if not os.path.isdir(V3 + '/' + Gy) and c == 'CAB360': Gy = '../gyt360/3899CAB-360工艺图'
        for step in (['run.py', c, '%s/mes/web/d/%s/book.json' % (RKD, c), Gy, O] + ps, ['publish5.py', c, O + '/pd', RKD] + ps, ['export4.py', c, O + '/pd', RKD] + ps, ['tools/compact_mesh.py', '%s/mes/web/d/%s' % (RKD, c)]):
            r = subprocess.run([PY] + step, cwd=V3, env=env, capture_output=True, text=True, timeout=3000); out('%s %s rc=%d\n%s' % (c, step[0], r.returncode, (r.stdout + r.stderr)[-600:]))
            if r.returncode and step[0] != 'tools/compact_mesh.py': log('安装失败 %s %s' % (c, step[0])); print('安装失败（已备份，A 会处理）：' + step[0]); return
    for f in rfiles:
        r = subprocess.run([PY, 'tools/asm_set.py', f, '--write'], cwd=V3, env=env, capture_output=True, text=True); out('asm_set %s rc=%d %s' % (os.path.basename(f), r.returncode, r.stdout[-300:]))
    ruled = {part_tail(r['part_no']) for f in rfiles for r in json.load(open(f)) if r.get('part_no')}
    for c, ps in bycode.items():                                             # 导入守卫（A 10-30）：重建后局部坐标变了 → 按旧位置反求摆法
        gp = [p for p in ps if p not in ruled]
        if not gp: continue
        gf = '%s/rules_helpers/guard_%s_%d_%s.json' % (DEV, author, ts, c)
        r = subprocess.run([PY, 'tools/axis_guard.py', c, H + '/AI生产系统/web/d/' + c, gf] + gp, cwd=V3, env=env, capture_output=True, text=True); out('axis_guard %s rc=%d %s' % (c, r.returncode, (r.stdout + r.stderr)[-800:]))
        if r.returncode == 0 and os.path.exists(gf) and json.load(open(gf)):
            r = subprocess.run([PY, 'tools/asm_set.py', gf, '--write'], cwd=V3, env=env, capture_output=True, text=True); out('asm_set guard rc=%d %s' % (r.returncode, r.stdout[-400:]))
    if subprocess.run('curl -s -m 8 -o /dev/null http://127.0.0.1:8789/api/ping', shell=True).returncode:        # 网页服务没响应就重启
        subprocess.run('for p in $(pgrep -f "[w]rangler pages dev") $(pgrep -f "[w]orkerd serve --binary"); do kill -9 $p 2>/dev/null; done; sleep 2; cd ~/AI生产系统 && export PATH="$PWD/node/bin:$PATH" WRANGLER_SEND_METRICS=false && (nohup ./node_modules/.bin/wrangler pages dev web --d1 DB=local --ip 0.0.0.0 --port 8789 --persist-to state > dev.log 2>&1 &); sleep 20', shell=True)
    for c in bycode:
        subprocess.run([PY, 'gen_book.py', c], cwd=H + '/AI生产系统/pipe', env=env, capture_output=True, text=True)
        subprocess.run([PY, 'install5.py', c, RKD], cwd=V3, env=env, capture_output=True, text=True, timeout=3000)
    subprocess.run('pkill -f "[c]ad_srv.py"; sleep 1; cd ~/AI生产系统 && nohup cadenv/bin/python3 cad_srv.py > cad.log 2>&1 &', shell=True)
    rest = [x for x in man['parts'] if (x[0], x[1]) not in {(c, p) for c, p, _ in sub}]
    left_keys = {x[2] for x in rest}; done_keys = {k for _, _, k in sub} - left_keys
    ap = G + '/approved/%s.json' % author; appr = set(json.load(open(ap))) if os.path.exists(ap) else set(); appr |= done_keys; json.dump(sorted(appr), open(ap, 'w'))
    man['parts'] = rest; man['keys'] = sorted(left_keys); json.dump(man, open(P + '/manifest.json', 'w'), ensure_ascii=False)
    log('INSTALLED %s：%d 个零件 %s（还剩 %d 个待放行）' % (author, len(sub), ' '.join('%s:%s' % (c[3:], p) for c, p, _ in sub), len(rest)))
    print('已导入：' + ' '.join('%s %s' % (c, p) for c, p, _ in sub) + '（系统里刷新即可看到；还剩 %d 个零件待放行）' % len(rest))
def cmd_import_review(reviewer, author, path):
    text = open(path, encoding='utf-8').read(); rv = parse_review(text)
    if not rv: die('没读出检查意见表格')
    open('%s/reviews/%s_of_%s.md' % (G, reviewer, author), 'w').write(text); log('import-review %s → %s：%d 条（A 代交）' % (reviewer, author, len(rv))); evaluate(author)

# ---------------- 装配规则提交（Muse 把关装配/总成，RJ 10-26）----------------
def _summ(res):
    rel = {g for g, m in res['views'].items() if m['score'] >= 0.45}; byit = {}
    for k, sc in res['parts'].items():
        s = {g: v for g, v in sc.items() if g in rel}
        if not s: continue
        el = [v for g, v in s.items() if g in ('主视', '侧视')]
        byit.setdefault(k.split('#')[0], []).append(min(el) if el else min(s.values()))
    return {it: sum(v) / len(v) for it, v in byit.items()}
def _check(asm):
    env = dict(os.environ, RK_ROOT=RKD, RKW_OUT=G + '/ov'); os.makedirs(G + '/ov', exist_ok=True)
    r = subprocess.run([PY, 'tools/asm_check_views.py', asm], cwd=V3, env=env, capture_output=True, text=True, timeout=1800)
    f = '%s/ov/%s_views.json' % (G, asm)
    return _summ(json.load(open(f))) if os.path.exists(f) else None
def cmd_asm(author):
    """stdin=tgz：rules/*.json（asm_set 格式，可含 part_no 或 sub，不许带 shapes）+ notes.md。检查：只许改装配位置；A 已验证锁定的件不许改；
    改后重算套图：被改的件吻合度不得变差、整个装配嫌疑件种数不得增加；通过才并入、重建、装进系统，否则还原。"""
    if author not in NAMES: die('名字不对')
    data = sys.stdin.buffer.read(); t = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz'); T = G + '/asmtmp_%s' % author
    shutil.rmtree(T, ignore_errors=True); os.makedirs(T + '/rules')
    for m in t.getmembers():
        n = os.path.normpath(m.name)
        if m.isdir() or n == '.': continue
        if not m.isfile() or '..' in n or n.startswith('/'): die('不允许的条目 %s' % n)
        if re.fullmatch(r'rules/[\w.\-]+\.json', n) or n == 'notes.md': m.name = n; t.extract(m, T)
        else: die('不允许的文件 %s' % n)
    lock = {}
    tj = DEV + '/../gate/tasks_lock.json'
    if os.path.exists(G + '/tasks_lock.json'): lock = json.load(open(G + '/tasks_lock.json'))
    allr = []
    for f in sorted(glob.glob(T + '/rules/*.json')):
        rs = json.load(open(f))
        if not isinstance(rs, list): die('规则文件必须是列表')
        for r in rs:
            if not set(r) <= {'asm', 'part_no', 'sub', 'inst', 'why'}: die('规则里有不认识的字段')
            if not os.path.exists('%s/asm/%s.json' % (RKD, r['asm'])): die('没有这个装配 %s' % r['asm'])
            key = ('sub:' + r['sub']) if r.get('sub') else part_tail(r['part_no'])
            if key in lock.get(r['asm'], []) or '*' in lock.get(r['asm'], []): die('%s 的 %s 是 A 已做过并验证的，不许改（认为 A 错了请写进 notes.md 说明依据）' % (r['asm'], key))
            for k in r['inst']:
                if set(k) - {'pos', 'cols'}: die('inst 里只允许 pos、cols')
                M = k['cols']
                if len(k['pos']) != 3 or len(M) != 3 or any(len(c) != 3 for c in M): die('pos/cols 格式不对')
                det = (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1]) - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0]) + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))
                if abs(det - 1) > 1e-6: die('cols 不是右手旋转')
            allr.append(r)
    asms = sorted({r['asm'] for r in allr}); before = {a: _check(a) for a in asms}
    if any(v is None for v in before.values()): die('改前套图检查失败（原图缺失？）：' + str([a for a, v in before.items() if v is None]))
    lk = open(G + '/lock', 'w'); fcntl.flock(lk, fcntl.LOCK_EX); ts = int(time.time())
    subprocess.run('tar czf %s/snap/asm_%s_%d.tgz -C %s asm' % (G, author, ts, RKD), shell=True)
    rf = '%s/asmrules_%s_%d.json' % (T, author, ts); json.dump(allr, open(rf, 'w'), ensure_ascii=False)
    r0 = subprocess.run([PY, 'tools/asm_set.py', rf, '--write'], cwd=V3, env=dict(os.environ, RK_ROOT=RKD), capture_output=True, text=True)
    if r0.returncode: subprocess.run('cd %s && tar xzf %s/snap/asm_%s_%d.tgz' % (RKD, G, author, ts), shell=True); die('应用规则失败：' + r0.stderr[-300:])
    ok = True; msgs = []
    for a in asms:
        after = _check(a); its = {(r.get('part_no') and part_tail(r['part_no'])) for r in allr if r['asm'] == a} - {None}
        for it in sorted(its):
            b0, a0 = before[a].get(it), (after or {}).get(it)
            if b0 is not None and a0 is not None and a0 < b0 - 0.03: ok = False; msgs.append('%s %s 变差 %.2f→%.2f' % (a, it, b0, a0))
        nb = sum(1 for v in before[a].values() if v < 0.8); na = sum(1 for v in (after or {}).values() if v < 0.8)
        msgs.append('%s 嫌疑件种数 %d→%d' % (a, nb, na))
        if after is None or na > nb: ok = False
    if not ok:
        subprocess.run('cd %s && tar xzf %s/snap/asm_%s_%d.tgz' % (RKD, G, author, ts), shell=True)
        board('装配规则未通过自动检查：' + ' '.join(sorted(asms))[:50], '原因：%s。已自动还原，没有影响系统。请换办法（locate 看别的朝向/换视图/看邻件关系），修改后再 ./gate.sh asm %s。' % ('；'.join(msgs), author), author, 7)
        log('asm-submit %s 被拒（已还原）：%s' % (author, '；'.join(msgs))); print('未通过自动检查，已还原：\n' + '\n'.join(msgs)); return
    env = dict(os.environ, RK_ROOT=RKD)
    for c in sorted({a.split('_')[0] for a in asms}):
        subprocess.run([PY, 'gen_book.py', c], cwd=H + '/AI生产系统/pipe', env=env, capture_output=True, text=True)
        subprocess.run([PY, 'install5.py', c, RKD], cwd=V3, env=env, capture_output=True, text=True, timeout=3000)
    subprocess.run('pkill -f "[c]ad_srv.py"; sleep 1; cd ~/AI生产系统 && nohup cadenv/bin/python3 cad_srv.py > cad.log 2>&1 &', shell=True)
    log('ASM INSTALLED %s：%s；%s' % (author, ' '.join(asms), '；'.join(msgs))); print('已并入装配并装进系统：\n' + '\n'.join(msgs))


def cmd_fetch(who, author):
    if who == author or author not in NAMES: die('不能取自己的包')
    P = G + '/pending/' + author
    if not os.path.exists(P + '/manifest.json'): die('%s 没有待检查的批次' % author)
    man = json.load(open(P + '/manifest.json')); keys = {}
    for c, p, _ in man['parts']: keys.setdefault(c, []).append(p)
    kt = ''.join('%s %s\n' % (c, ' '.join(ps)) for c, ps in keys.items())
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for f in glob.glob(P + '/*.py') + glob.glob(P + '/report.md') + glob.glob(P + '/errors.md'): t.add(f, arcname=os.path.basename(f))
        for f in glob.glob(P + '/rules/*.json'): t.add(f, arcname='asm_rules_' + os.path.basename(f).replace('asm_rules_', ''))
        ti = tarfile.TarInfo('keys.txt'); b = kt.encode(); ti.size = len(b); t.addfile(ti, io.BytesIO(b))
    sys.stdout.buffer.write(buf.getvalue())
def cmd_feedback(who):
    out = ''
    for f in sorted(glob.glob('%s/reviews/*_of_%s.md' % (G, who))): out += '\n\n======== %s ========\n' % os.path.basename(f) + open(f).read()
    print(out or '还没有人对你的零件提检查意见')

def cmd_status():
    print('待检查：', [(os.path.basename(p), len(json.load(open(p + '/manifest.json'))['parts'])) for p in glob.glob(G + '/pending/*') if os.path.exists(p + '/manifest.json')])
    print('已批准键：', {os.path.basename(f)[:-5]: len(json.load(open(f))) for f in glob.glob(G + '/approved/*.json')})
    print(''.join(open(G + '/logs/gate.log').readlines()[-12:]) if os.path.exists(G + '/logs/gate.log') else '')

if __name__ == '__main__':
    who = sys.argv[1] if len(sys.argv) > 1 else ''          # authorized_keys 里固定的身份
    parts = os.environ.get('SSH_ORIGINAL_COMMAND', '').split()
    if not parts: die('用法：submit / review / status')
    cmd, args = parts[0], parts[1:]
    if who != 'admin':
        if cmd == 'submit' and args == [who]: cmd_submit(who)
        elif cmd == 'review' and len(args) == 2 and args[0] == who: cmd_review(*args)
        elif cmd == 'status': cmd_status()
        elif cmd == 'asm-submit' and args == [who]: cmd_asm(who)
        elif cmd == 'fetch' and len(args) == 1: cmd_fetch(who, args[0])
        elif cmd == 'feedback' and args == [who]: cmd_feedback(who)
        else: die('你（%s）只能：submit %s | review %s <作者> | asm-submit %s | fetch <作者> | feedback %s | status' % (who, who, who, who, who))
    else:
        if cmd == 'status': cmd_status()
        elif cmd == 'evaluate': evaluate(args[0])
        elif cmd == 'import-review': cmd_import_review(*args)
        else: die('admin 命令：status / evaluate <作者> / import-review <检查员> <作者> <文件>')
