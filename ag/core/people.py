"""人员花名册：Excel / 拍照 → 自动识别 → 按岗位自动配权限（像花名册一样管理）。
账号的创建和密码在网页接口(_worker.js /api/users/batch)里完成，这里只负责"认表 + 定权限"。"""
import io, re, json, urllib.request
from .llm import parse_json
from .util import log

# 权限点（和 _worker.js 的 PERMS 保持一致）
PERMS = [
    ('view_bom', '看 BOM/三维'), ('view_drawing', '看图纸'), ('download', '下载图纸/模型'), ('edit_model', '三维微调/替换模型'),
    ('import_project', '导入项目'), ('delete_project', '删除项目'), ('quote', '报价'), ('buy', '材料请购'), ('stock', '库存'),
    ('equip', '加工设备'), ('issues', '问题清单'), ('report', '报工'), ('progress', '看生产进度'), ('ai_chat', 'AI 助手对话'),
    ('ai_run', '启动 AI 任务'), ('users', '人员与权限'), ('settings', '系统设置/API'),
]
TPL = {
    'admin': [p for p, _ in PERMS],
    'boss': ['view_bom', 'view_drawing', 'download', 'quote', 'buy', 'stock', 'progress', 'issues', 'ai_chat'],
    'manager': ['view_bom', 'view_drawing', 'download', 'edit_model', 'import_project', 'quote', 'buy', 'stock', 'equip', 'issues', 'report', 'progress', 'ai_chat', 'ai_run', 'users'],
    'tech': ['view_bom', 'view_drawing', 'download', 'edit_model', 'import_project', 'quote', 'buy', 'equip', 'issues', 'progress', 'ai_chat', 'ai_run'],
    'buyer': ['view_bom', 'quote', 'buy', 'stock', 'progress', 'ai_chat'],
    'store': ['view_bom', 'buy', 'stock', 'progress'],
    'qc': ['view_bom', 'view_drawing', 'issues', 'report', 'progress', 'ai_chat'],
    'worker': ['view_bom', 'view_drawing', 'report'],
    'screen': ['view_bom', 'progress'],
}
ROLE_NAME = {'admin': '管理员', 'boss': '老板', 'manager': '厂长/主管', 'tech': '技术/设计', 'buyer': '采购', 'store': '仓管', 'qc': '质检', 'worker': '工人', 'screen': '车间大屏'}

# 岗位关键词 → 角色 + 工种
RULES = [
    (r'董事长|总经理|老板|总裁|法人', 'boss', []), (r'厂长|副总|生产经理|车间主任|主管|经理|主任|班长|组长', 'manager', []),
    (r'技术|设计|工艺|工程师|绘图|研发|技术员', 'tech', []), (r'采购', 'buyer', []), (r'仓管|仓库|库管|保管', 'store', ['STORE']),
    (r'质检|检验|品管|品质|QC|QA', 'qc', ['QC']), (r'激光', 'worker', ['LASER']), (r'等离子', 'worker', ['PLASMA']), (r'火焰|气割', 'worker', ['FLAME']),
    (r'折弯', 'worker', ['BEND']), (r'焊', 'worker', ['WELD']), (r'车工|车床|数控车', 'worker', ['TURN']), (r'铣|加工中心|CNC', 'worker', ['MILL']),
    (r'钻|摇臂', 'worker', ['DRILL']), (r'锯|下料', 'worker', ['SAW']), (r'切管', 'worker', ['TUBE']), (r'喷漆|油漆|涂装', 'worker', ['PAINT']),
    (r'打磨', 'worker', ['GRIND']), (r'装配|钳工', 'worker', ['ASSY']), (r'喷砂', 'worker', ['BLAST']), (r'卷圆|卷板', 'worker', ['ROLL']),
    (r'工人|操作工|学徒|普工|技工', 'worker', []),
]


def auto_role(title, dept=''):
    s = '%s %s' % (title or '', dept or '')
    role, trades = None, []
    for pat, r, t in RULES:
        if re.search(pat, s, re.I):
            if role is None:
                role = r
            if r == role or r == 'worker':
                trades += [x for x in t if x not in trades]
    role = role or 'worker'
    return role, trades, list(TPL[role])


COLS = {'name': ['姓名', '名字', '员工姓名'], 'emp_no': ['工号', '编号', '员工编号', '工卡号'], 'dept': ['部门', '车间', '班组'],
        'title': ['岗位', '职位', '职务', '工种', '岗位名称'], 'phone': ['电话', '手机', '联系方式', '手机号']}


def _norm_rows(rows):
    out = []
    for r in rows:
        name = str(r.get('name') or '').strip()
        if not name or len(name) > 12 or re.search(r'姓名|合计|签字', name):
            continue
        role, trades, perms = auto_role(r.get('title'), r.get('dept'))
        eno = re.sub(r'\D', '', str(r.get('emp_no') or ''))[:12]
        out.append({'name': name, 'emp_no': eno, 'dept': str(r.get('dept') or '').strip()[:20], 'title': str(r.get('title') or '').strip()[:20],
                    'phone': re.sub(r'[^\d]', '', str(r.get('phone') or ''))[:11], 'role': role, 'role_name': ROLE_NAME[role], 'trades': trades, 'perms': perms})
    for i, r in enumerate(out):
        r['username'] = ('u' + r['emp_no']) if r['emp_no'] else ('u%03d' % (i + 1))
    return out


def from_table(cells_rows):
    """二维表 → 人员（找表头行）"""
    hr, cm = None, {}
    for i, row in enumerate(cells_rows[:30]):
        m = {}
        for j, v in enumerate(row):
            s = str(v or '').strip()
            for k, kws in COLS.items():
                if k not in m and any(kw == s or (len(s) <= 6 and kw in s) for kw in kws):
                    m[k] = j
        if 'name' in m and len(m) >= 2:
            hr, cm = i, m; break
    if hr is None:
        return []
    rows = []
    for row in cells_rows[hr + 1:]:
        rows.append({k: (row[j] if j < len(row) else '') for k, j in cm.items()})
    return _norm_rows(rows)


def parse_xlsx(data):
    if data[:4] == b'\xd0\xcf\x11\xe0':
        import xlrd
        b = xlrd.open_workbook(file_contents=data); s = b.sheet_by_index(0)
        return from_table([[c.value for c in s.row(r)] for r in range(s.nrows)])
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    return from_table([list(r) for r in wb.worksheets[0].iter_rows(values_only=True)])


def parse_lines(lines):
    """OCR 文字行（每行一个字符串，空格分隔）→ 人员"""
    return from_table([re.split(r'\s+', l.strip()) for l in lines if l.strip()])


def _ocr_rows(img):
    r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8791/svc/ocr?ext=jpg', data=img, method='POST'), timeout=150)
    ls = [l for l in json.load(r).get('lines', []) if (l.get('t') or '').strip()]
    for l in ls:
        l['cy'] = l['y'] + l['h'] / 2
    ls.sort(key=lambda l: -l['cy']); rows = []
    for l in ls:
        hit = next((r for r in rows if abs(r['cy'] - l['cy']) < max(r['h'], l['h']) * 0.6), None)
        if hit:
            hit['items'].append(l); hit['h'] = max(hit['h'], l['h'])
        else:
            rows.append({'cy': l['cy'], 'h': l['h'], 'items': [l]})
    return [' '.join(x['t'].strip() for x in sorted(r['items'], key=lambda x: x['x'])) for r in rows]


def parse_image(img):
    """拍照：有视觉模型就让识图员读表；没有就用本机离线 OCR"""
    try:
        from . import roster
        txt, _, by = roster.ask('reader', [{'role': 'user', 'content': '这是工厂人员花名册的照片。把每个人读出来，只输出 JSON：{"rows":[{"name":"姓名","emp_no":"工号","dept":"部门","title":"岗位/工种","phone":"电话"}]}，看不清的字段留空，不要编造。'}],
                                images=[img], max_tokens=3000, json_mode=True, timeout=180)
        j = parse_json(txt) or {}
        rows = j.get('rows') if isinstance(j, dict) else j
        if rows:
            return _norm_rows(rows), '识图员（%s）' % by['model']
    except Exception as e:
        log('花名册视觉识别失败，改用离线 OCR：%s' % e)
    return parse_lines(_ocr_rows(img)), '本机离线文字识别'
