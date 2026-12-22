"""AI生产系统 · 塔臂(高空作业平台臂架)订单一键导入（本机离线）
用法: cadenv/bin/python3 tb_import.py <订单资料目录(塔臂 <代号>-<版>)>
资料(工厂整理的一个订单文件夹)：
  物料明细表 PDF(或 物料BOM.xlsx)：两层 —— 部件号(焊接件) → 零件号 + 数量 + 原材料规格 + 材质 + 下料长度/尺寸
  <代号>_<版>.pdf 总图(明细栏 = 部件英文名)、<部件号>_<版>.pdf 部件图(明细栏 = 零件英文名)、零件图、焊后机加工图、
  车间加尺的激光切管图、钢板切割 DXF、机加工(轴套)图
流程: 明细表 → BOM 树(塔臂 → 部件 → 零件 → 原材料) → 名称取图纸明细栏 → 原图挂到每个节点 → 工艺路线(工厂生产流程图)
      → 车间清单 → 系统数据(book) → 钢板 DXF 进生产图纸 → 问题清单 → 黑湖 BOM → 导入系统
所有尺寸、材质、数量都取自客户资料；资料之间对不上的地方写进问题清单，不自己改。"""
import math, os, sys, re, json, glob, shutil, subprocess, collections
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
RKM = os.path.dirname(HERE); PY = sys.executable
import fitz
fitz.TOOLS.mupdf_display_errors(False)

# 图纸明细栏英文名 → 中文(臂架通用叫法；新词先原样保留英文，写进问题清单请工程师给中文名)
ZH = {'BOOM, UPPER LINK': '上连杆臂', 'BOOM, LOWER LINK': '下连杆臂', 'BOOM, LOWER TOWER': '下塔臂', 'BOOM, UPPER TOWER': '上塔臂',          # 总图明细栏前面的 X 是 P/L 栏标记，已去掉
      'TUBE, UPPER TOWER LINK': '上连杆臂主管', 'TUBE, LOWER BOOM LINK': '下连杆臂主管', 'TUBE, LOWER TOWER': '下塔臂主管', 'TUBE, UPPER TOWER': '上塔臂主管',
      'TUBE, SPACER': '隔套管', 'TUBE, PIVOT BUSHING': '铰点轴套', 'BOOM, UPPER TOWER CROSS': '上塔臂横管',
      'BUSHING, BOOM PIVOT': '臂架铰点轴套', 'BUSHING, PIVOT': '铰点轴套', 'BUSHING, LIFT CYL ATTACH': '举升油缸铰点轴套', 'BUSHING, TIMING LINK ATTACH': '同步连杆铰点轴套',
      'ROD, HOSE GUIDE': '导管杆', 'PLATE, SWITCH CAM': '限位开关凸轮板', 'PLATE, BULKHEAD': '穿板接头板', 'PLATE, MANIFOLD': '阀块安装板',
      'BLOCK, M12 X 1.75 TAPPED': 'M12螺纹块', 'PLATE, LOWER TOWER BRACE': '下塔臂加强板', 'PLATE, END CAP': '封板', 'PLATE, HOSE GUIDE TAB': '导管耳板',
      'PLATE, CYL ATTACH, NO BEVEL': '油缸耳板(无坡口)', 'PLATE, CYL ATTACH,RIGHT': '油缸耳板(右)', 'PLATE, UPPER TOWER PIVOT': '上塔臂铰点板', 'PLATE, DOUBLER': '加强贴板'}
RHO = 7.85e-6                                                           # kg/mm³
SEC_ZH = {'plate': '钢板', 'tube': '矩形管', 'pipe': '圆管', 'bar': '圆钢'}

def num(s):
    m = re.match(r'\s*(\d+(?:\.\d+)?)', str(s or '')); return float(m.group(1)) if m else 0.0
def spec_of(sp, length):
    """'矩形管50*150*6' / '195*74*5' / '圆管Ø90*17' / '圆钢Ø12' / '钢板T=10' + 下料长度/尺寸 → sec, size, L, W, H, 单重"""
    s = sp.replace('×', '*').replace('φ', 'Ø').replace(' ', ''); ln = str(length or '').replace('×', '*').replace('＊', '*')
    m = re.search(r'T=(\d+(?:\.\d+)?)', s)
    if m:
        t = float(m.group(1)); d = [num(x) for x in ln.split('*')] if '*' in ln else []
        L, W = (max(d), min(d)) if len(d) == 2 else (0, 0)
        return 'plate', 't%g' % t, L, W, t, L * W * t * RHO
    m = re.search(r'Ø(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)', s)
    if m:
        D, t = float(m.group(1)), float(m.group(2)); L = num(ln)
        return 'pipe', 'Ø%g×%g' % (D, t), L, D, t, math.pi * t * (D - t) * L * RHO
    m = re.search(r'Ø(\d+(?:\.\d+)?)', s)
    if m:
        D = float(m.group(1)); L = num(ln); return 'bar', 'Ø%g' % D, L, D, D, math.pi / 4 * D * D * L * RHO
    m = re.search(r'(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)', s)
    if m:
        a, b, t = map(float, m.groups()); L = num(ln)
        return 'tube', '%g×%g×%g' % (a, b, t), L, max(a, b), t, (2 * t * (a + b) - 4 * t * t) * L * RHO
    return 'other', s, num(ln), 0, 0, 0

def bom_rows(src, sheet_only=False):
    """物料明细表：[(部件号-版, 序号, 零件号(-版), 数量, 规格, 材质, 下料长度)]，PDF 用表格识别，没有 PDF 用 xlsx"""
    pdfs = [f for f in glob.glob(src + '/*.pdf') if re.search(r'物料(明细表|BOM)', os.path.basename(f))]
    out = []; title = ''; H = None
    if len(pdfs)>1: raise ValueError('多份塔臂物料明细 PDF，请确认本批版次')
    if pdfs and not sheet_only:
        for pg in fitz.open(pdfs[0]):
            title = title or next((l for l in pg.get_text().split('\n') if '物料明细' in l), '')
            for tb in pg.find_tables().tables:
                rows = [[(c or '').replace('\n', '').strip() for c in r] for r in tb.extract()]
                hdr = next((r for r in rows if '零件号' in r), None)
                if hdr: H = hdr
                for r in rows:
                    if not H or r is hdr or len(r) != len(H): continue
                    out.append(dict(zip(H[:4] + ['p' + h for h in H[4:]], r)))
        src_f = pdfs[0]
    else:
        import openpyxl
        xs = [f for f in glob.glob(src + '/*.xlsx') if '物料' in os.path.basename(f)]
        if len(xs) != 1: raise ValueError('请提供唯一的塔臂物料清单')
        ws = openpyxl.load_workbook(xs[0], data_only=True).worksheets[0]; H = None; src_f = xs[0]
        for r in ws.iter_rows(values_only=True):
            r = ['' if v is None else str(v).strip() for v in r]
            if '零件号' in r: H = r; continue
            if H and any(r): out.append(dict(zip(H[:4] + ['p' + h for h in H[4:]], r)))
            elif not H and any(r): title = r[0]
    rows, cur = [], None
    for d in out:
        if d.get('部件号'): cur = d['部件号']
        pn = d.get('p零件号', '')
        if not cur or not re.match(r'100\d{7}', pn): continue
        sp = d.get('p原材料规格') or d.get('p规格') or ''
        rows.append(dict(sub=cur, sub_qty=num(d.get('数量')) or 1, find=d.get('p序号'), part=pn, qty=num(d.get('p数量')), spec=sp, mat=d.get('p材质', ''), length=d.get('p下料长度', '')))
    if not rows: raise ValueError('塔臂物料表未读到零件，请检查部件号、零件号和表头')
    for r in rows:
        if r['qty'] <= 0: raise ValueError('塔臂零件 %s 缺有效数量' % r['part'])
    if pdfs and not sheet_only and any('物料' in os.path.basename(x) for x in glob.glob(src+'/*.xlsx')):
        other,_,_ = bom_rows(src,sheet_only=True)
        def vals(data):
            return collections.Counter((r['sub'],r['part'],r['qty'],r['sub_qty'],str(r['find'])) for r in data)
        if vals(rows)!=vals(other):
            raise ValueError('塔臂 PDF 与 Excel 部件、序号或数量不同，请先核对本批物料表')
    return rows, title, src_f

def parts_list(f):
    """图纸明细栏(PARTS LIST)：{零件号: 英文名}"""
    out = {}
    try: doc = fitz.open(f)
    except Exception: return out
    for pg in doc:
        tk = [t.strip() for t in pg.get_text().split('\n') if t.strip()]
        for i, t in enumerate(tk):
            if re.fullmatch(r'100\d{7}', t) and i + 1 < len(tk) and re.fullmatch(r'\d{1,3}', tk[i + 1]):
                j = i - 1; desc = []
                while j >= 0 and not re.fullmatch(r'\d+', tk[j]) and len(desc) < 4: desc.insert(0, tk[j]); j -= 1
                out[t] = re.sub(r'^X ', '', re.sub(r'\s+', ' ', ' '.join(desc)).replace(' ,', ',').strip(' ,'))
    return out

def drawing_index(src, conflicts=None):
    """零件号 → 原图(优先客户原版 <号>_<版>.pdf；没有才用车间加尺/工厂版)；部件号 → 焊后机加工图；激光切管(车间加尺)图"""
    best, post, tube = {}, collections.defaultdict(list), {}
    for f in sorted(glob.glob(src + '/**/*', recursive=True)):
        b = os.path.basename(f)
        if not b.lower().endswith('.pdf') or '全套' in b: continue
        m = re.match(r'^(100\d{7})', b)
        if not m: continue
        no = m.group(1)
        if '焊后' in b:
            if b.lower() not in [os.path.basename(x).lower() for x in post[no]]: post[no].append(f)   # 同一张图在几个文件夹里各放了一份
            continue
        if '加尺' in b: tube.setdefault(no, f)
        rank = 0 if re.match(r'^100\d{7}[_-][A-Z](_1_1_\d+)?\.pdf$', b, re.I) else 1 if '工厂' in b else 2 if '加尺' in b else 3
        if no in best and rank == best[no][0] == 0:
            import filecmp
            other=best[no][1]
            if not filecmp.cmp(f,other,shallow=False):
                def rev(path):
                    m=re.match(r'^100\d{7}[_-]([A-Z])(?:_1_1_(\d+))?',os.path.basename(path),re.I)
                    return m[1].upper(),m[2]
                aa,ea=rev(f)
                ab,eb=rev(other)
                if aa!=ab or (ea and eb and ea!=eb) or conflicts is None:
                    raise ValueError('同一塔臂图号有多份原图，请核版：'+os.path.relpath(other,src)+'、'+os.path.relpath(f,src))
                conflicts.append('同名原图内容不同，请对照两份工艺资料核实 '+os.path.relpath(other,src)+' 和 '+os.path.relpath(f,src))
        # 同名同版也可能有车间加尺副本。仅供准备区预览，优先使用全套图目录的版本。
        def priority(path):
            return (0 if re.search('全套图纸|PDF图纸',os.path.dirname(path)) else 1, path)
        if no not in best or (rank,priority(f)) < (best[no][0],priority(best[no][1])): best[no]=(rank,f)
    return {k: v[1] for k, v in best.items()}, post, tube

def dxf_index(src):
    """钢板切割 DXF：零件号 → (文件, 文件名里的材质, 板厚, 外形 长×宽)"""
    import ezdxf
    from ezdxf import recover, bbox
    out = {}
    for f in sorted(glob.glob(src + '/**/*.dxf', recursive=True) + glob.glob(src + '/**/*.DXF', recursive=True)):
        b = os.path.basename(f); m = re.match(r'^(100\d{7})', b)
        if not m or m.group(1) in out or any(k in b for k in ('验具', '检具', '工装')): continue   # 检具 DXF 不是零件下料图
        mt = re.search(r'(Q\d{3}[A-E]?)', b); tt = re.search(r'T=\s*(\d+(?:\.\d+)?)', b, re.I)
        try:
            doc, _ = recover.readfile(f); ents = [e for e in doc.modelspace() if e.dxftype() in ('LINE', 'ARC', 'CIRCLE', 'LWPOLYLINE', 'POLYLINE', 'SPLINE', 'ELLIPSE')]
            ext = bbox.extents(ents, fast=False); size = sorted([round(ext.size.x, 1), round(ext.size.y, 1)], reverse=True)
        except Exception: size = [0, 0]
        out[m.group(1)] = dict(f=f, name=b, mat=mt.group(1) if mt else '', t=float(tt.group(1)) if tt else 0, size=size, note=re.sub(r'^100\d{7}[-_A-Z]*|\.dxf$', '', b, flags=re.I).strip(' -'))
    return out

def drawing_stock(pdf):
    """零件图上的下料文字：“用Ø90*15的原材料加工 … 下料长度：86mm” → (外径, 壁厚, 下料长度)；没有返回 None"""
    try: t = ' '.join(fitz.open(pdf)[0].get_text().split())
    except Exception: return None
    m = re.search(r'(\d+(?:\.\d+)?)\s*[*×xX]\s*(\d+(?:\.\d+)?)\s*的原材料', t)
    if not m: return None
    n = re.search(r'下料长度[:：]?\s*(\d+(?:\.\d+)?)', t)
    return float(m.group(1)), float(m.group(2)), float(n.group(1)) if n else None

def cut_sheet(f, out, P, raw, S, code):
    """激光下料图：工厂车间图图框 + 排版要用的尺寸(外形、孔径孔位、圆角、板厚)；没有图框模板时退回原样渲染"""
    import sxdraw
    g = LIB.get(P['code'], {})
    note = None
    ds = sorted([raw.get('L') or 0, raw.get('W') or 0], reverse=True)
    extra = [x for x in (P.get('remark') or '').split('；') if x.startswith(('尺寸不闭合', '板厚按零件图'))]
    if g.get('type') == 'box': note = '小件，用边角料开料：DXF 由系统按零件图 %s 补出%s；切后攻丝' % (P['code'], '(孔为螺纹底孔)' if g.get('holes') else '')
    if g.get('type') == 'sheet': note = '展开料：激光切割，导入 DXF 按 1:1 下料，板厚 %g；切割后按零件图折弯(%s)' % (raw['H'], g.get('bend', ''))
    elif g.get('bore') or g.get('cuts') or g.get('hole_cone'): note = '毛坯料：激光/火焰切割，导入 DXF 按 1:1 下料，板厚 %g；成品机加工见零件图' % raw['H']
    base = note or '激光切割，导入 DXF 按 1:1 下料，板厚 %g；外形以 DXF 为准' % raw['H']
    note = '；'.join(['下料尺寸 %s×%g' % ('×'.join('%g' % v for v in ds if v) or raw.get('size', ''), raw['H'])] + extra + [base])
    if sxdraw.available():
        sxdraw.plate_sheet(f, out, dict(dno=P['code'], name='%s %s' % (P['zh'], P['name']), mat=raw['spec'].split(',')[-1], qty=P['qty'], t=raw['H'],
                                        used='%s塔臂%s子件用' % (code, S['code']), note=note))
    else: render_dxf(f, out, '%s  %s  %s %s  ×%g件/部件' % (P['code'], P['zh'], raw['spec'].split(',')[-1], raw['size'], P['qty']))

def render_dxf(f, out, title):
    """客户切割 DXF → 生产图纸 PDF：原样画出轮廓(黑线白底)，上方标零件号/材质/板厚/数量/外形"""
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from ezdxf import recover, bbox
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
    matplotlib.rcParams['pdf.fonttype'] = 42; matplotlib.rcParams['font.sans-serif'] = ['PingFang SC', 'Heiti SC', 'Arial Unicode MS', 'SimHei']
    doc, _ = recover.readfile(f); msp = doc.modelspace(); ext = bbox.extents(msp, fast=True)
    w, h = max(ext.size.x, 1), max(ext.size.y, 1); W = 11.69; H = min(max(W * h / w * 0.9 + 1.2, 4.5), 16.5)
    fig = plt.figure(figsize=(W, H)); ax = fig.add_axes([0.04, 0.04, 0.92, 0.86 - 0.5 / H])
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)).draw_layout(msp, finalize=True)
    ax.set_aspect('equal'); ax.axis('off'); fig.text(0.04, 0.97, title, fontsize=12, va='top')
    fig.text(0.04, 0.925, '外形 %.1f × %.1f mm（客户切割 DXF 原样，下料按 DXF）' % (w, h), fontsize=9, va='top', color='#555')
    fig.savefig(out); plt.close(fig)

LIB = json.load(open(os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + '/projects/_cfg/tb_parts.json')) if os.path.exists(os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + '/projects/_cfg/tb_parts.json') else {}

def main(src):
    import import_check
    import_check.start()
    src = os.path.abspath(src)
    m = re.search(r'(100\d{7})-([A-Z])', os.path.basename(src))
    if not m: raise ValueError('塔臂目录名应包含项目代号和版次，例如 1000000067-A')
    code, rev = m.group(1), m.group(2)
    if os.environ.get('RK_STAGE_ONLY') != '1':
        import rkpipe
        return rkpipe.local(src,code,rev=rev)
    R = '%s/projects/%s' % (RKM, code); env = {'RK_ROOT': R, 'MPLBACKEND': 'Agg'}
    for sub in ('work', 'out/drawing/' + code, 'out/prod/' + code, 'out/dxf', 'mes/web/d/' + code, 'issues', 'asm', 'src'): os.makedirs('%s/%s' % (R, sub), exist_ok=True)
    rows, title, bom_f = bom_rows(src)
    conflicts=[]
    dwg, post, tube_dw = drawing_index(src,conflicts); dxfs = dxf_index(src)
    import site_rules
    from pathlib import Path
    signed = {}
    for rel,row in site_rules.verify(code).get('source_drawings',{}).items():
        target = Path(rel)
        no = target.stem
        if no not in dwg or post.get(no) or Path(row['source']).stem.split('-')[0].split('_')[0]!=no:
            raise site_rules.ReviewRequired('专用规则待复核：原图归属或附页有变 '+target.name)
        dwg[no] = str(Path(src)/row['source'])
        signed[no] = Path(R)/'work/signed'/target.name
    if conflicts:
        with open(R+'/source-review.json','w') as out: json.dump(conflicts,out,ensure_ascii=False)
    for o in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(src)), '塔臂 *'))):   # 本订单缺的切割 DXF：借用别的订单同零件号的
        if os.path.abspath(o) == os.path.abspath(src): continue
        for k, v in dxf_index(o).items(): dxfs.setdefault(k, dict(v, borrowed=os.path.basename(o)))
    for pno_, g_ in LIB.items():                                         # 小件(螺纹块等)客户不给 DXF：边角料开料，系统按零件图补 DXF
        if pno_ in dxfs or g_.get('type') != 'box': continue
        f_ = '%s/projects/_cfg/tb_dxf/%s--T=%gMM(系统按零件图补).dxf' % (RKM, pno_, g_['t'])
        if not os.path.exists(f_):
            from cut_scale import new_cut_drawing
            os.makedirs(os.path.dirname(f_), exist_ok=True); d_ = new_cut_drawing(); m_ = d_.modelspace()
            m_.add_lwpolyline([(0, 0), (g_['L'], 0), (g_['L'], g_['W']), (0, g_['W'])], close=True)
            for h_ in g_.get('holes') or []: m_.add_circle((h_['x'], h_['y']), h_['d'] / 2)
            d_.saveas(f_)
        dxfs[pno_] = dict(f=f_, name=os.path.basename(f_), mat='', t=g_['t'], size=sorted([g_['L'], g_['W']], reverse=True), note='系统按零件图补', made=True)
    machined = set()                                                    # 机加工(轴套)件：机加工轴套/机加工件 文件夹里的图
    for f in glob.glob(src + '/*机加工*/*.pdf') + glob.glob(src + '/*/*机加工*/*.pdf'):
        mm = re.match(r'^(100\d{7})', os.path.basename(f))
        if mm: machined.add(mm.group(1))
    en = {}                                                             # 名称：总图、部件图的明细栏
    for no, f in dwg.items(): en.update({k: v for k, v in parts_list(f).items() if k not in en})
    NF = RKM + '/projects/_cfg/tb_partnames.json'                       # 名称库：同一客户零件号在各订单通用；有的部件图明细栏读不出，用别的订单读到的名称
    lib = json.load(open(NF)) if os.path.exists(NF) else {}
    en = {k: v for k, v in en.items() if v}; lib = {k: v for k, v in lib.items() if v}
    lib.update(en); os.makedirs(os.path.dirname(NF), exist_ok=True); json.dump(lib, open(NF, 'w'), ensure_ascii=False, indent=0, sort_keys=True)
    for k, v in lib.items(): en.setdefault(k, v)
    issues = []
    def iss(no, title_, text): issues.append([no, title_, text])
    root_fix = []
    marker = re.search(r'(100\d{7})[-_]([A-Z])', title)
    if marker and marker.groups()!=(code,rev):
        reason = '按本批目录登记，请对照客户总图确认清单对应的订单和版次'
        root_fix = [['title',title,code+'-'+rev,reason]]
        iss(code,'物料表标题和订单版次不一致',title+' / '+code+'-'+rev+'，'+reason)
    # ---- BOM 树 ----
    subs = collections.OrderedDict()
    for r in rows: subs.setdefault(r['sub'], []).append(r)
    root = {'path': '', 'code': code, 'rev': rev, 'name': 'X BOOM %s-%s' % (code, rev), 'zh': '塔臂', 'qty': 1, 'cls': 'drawing', 'dno': code, 'drev': rev, 'kids': []}
    root['fold_raw'] = True                                            # 工程师 12-12：原材料不单独成行，规格/下料尺寸并到零件行(黑湖 BOM 仍带原材料)
    if root_fix: root['fix'] = root_fix
    top_list = parts_list(dwg[code]) if code in dwg else {}
    RANK = {'BOOM, LOWER LINK': 0, 'BOOM, UPPER LINK': 1, 'BOOM, LOWER TOWER': 2, 'BOOM, UPPER TOWER': 3}   # 工程师 12-12：各订单统一按 下连杆臂→上连杆臂→下塔臂→上塔臂
    subs = collections.OrderedDict(sorted(subs.items(), key=lambda kv: RANK.get(en.get(kv[0].split('-')[0], ''), 9)))
    for i, (sub, prs) in enumerate(subs.items(), 1):
        sno, srev = (sub.split('-') + [''])[:2]
        if top_list and sno not in top_list: iss(sno, '部件不在总图明细栏', '明细表有部件 %s，总图 %s 明细栏里没有。' % (sub, code))
        dw_rev = re.search(r'%s[_-]([A-Z])' % sno, os.path.basename(dwg.get(sno, '')))
        sfix = []
        if dw_rev and srev and dw_rev.group(1) != srev:                # 工程师 12-12：按图纸版本，明细表跟着改，改了的位置做标记
            sfix.append(['rev', srev, dw_rev.group(1), '明细表 %s 版，图纸 %s 版（%s），按图纸版本' % (srev, dw_rev.group(1), os.path.basename(dwg[sno]))]); srev = dw_rev.group(1)
        sen = en.get(sno, ''); szh = ZH.get(sen, sen or sno)
        S = {'path': str(i), 'find': str(i), 'mcode': sno, 'code': sno, 'dno': sno, 'rev': srev, 'drev': srev, 'name': sen or sno, 'zh': szh, 'spec': '', 'qty': prs[0]['sub_qty'],
             'L': 0, 'W': 0, 'H': 0, 'proc': '', 'cls': 'drawing', 'remark': '', 'uom': 'ST', 'kids': [],
             'route': ['WELD', 'GRIND', 'BLAST'] + (['BORE', 'CLEAN'] if post.get(sno) else []) + ['PAINT', 'QC']}   # RJ 12-14：镗孔后不再二次喷砂，改清洗除油+孔口防护
        if sfix: S['fix'] = sfix
        sub_list = parts_list(dwg[sno]) if sno in dwg else {}
        for j, r in enumerate(prs, 1):
            pno, prev = (r['part'].split('-') + [''])[:2]
            sec, size, L, W, H, kg = spec_of(r['spec'], r['length'])
            mat = r['mat'] or ''
            pen = en.get(pno, ''); pzh = ZH.get(pen, pen)
            if not pen: iss(pno, '零件没有名称', '部件图 %s 明细栏里没找到零件 %s，名称暂用规格。' % (sno, pno))
            elif pen not in ZH: iss(pno, '零件英文名没有中文对照：%s' % pen, '请工程师给出中文名，加进 tb_import.py 的 ZH 对照表。')
            if sub_list and pno in sub_list: pass
            elif sub_list: iss(pno, '零件不在部件图明细栏', '明细表的部件 %s 有零件 %s，部件图明细栏里没有（可能是版本不同）。' % (sub, r['part']))
            tol = re.sub(r'^\s*\d+(\.\d+)?', '', str(r['length'] or '')).strip() if sec != 'plate' else ''   # 钢板的“下料长度”是 长*宽，不是公差
            dx = dxfs.get(pno); note = []; rfix = []
            stock_ref = [L, W] if L and W else None
            if sec == 'plate':
                if dx and dx['size'][0]:
                    # 禁止把待验证 DXF 外形反写为尺寸依据。
                    if not stock_ref or sorted(stock_ref) != sorted(dx['size']):
                        note.append('明细与图纸外形需复核，未自动覆盖原尺寸')
                    if dx['t'] and abs(dx['t'] - H) > 0.1: note.append('板厚按零件图 T=%g(DXF 文件名写 T%g，图纸经过审核、尺寸闭环，以图纸为准)' % (H, dx['t']))
                    if dx['mat'] and mat and dx['mat'] != mat and not mat.startswith(dx['mat']): iss(pno, '材质不一致：明细表 %s，DXF %s' % (mat, dx['mat']), 'DXF 文件名「%s」。' % dx['name'])
                elif not L: iss(pno, '钢板没有下料尺寸也没有切割DXF', '明细表 %s %s 没写下料尺寸，资料里也没有这个件的 DXF。' % (pno, r['spec']))
                else: iss(pno, '钢板没有切割DXF', '%s %s %s 资料里没有切割 DXF，需要按零件图出下料图。' % (pno, r['spec'], r['length']))
            if not re.search(r'[A-Z]', r['spec'][:2] or 'X') and sec == 'tube' and not r['spec'].startswith('矩形管'): note.append('明细表规格只写了 %s，按矩形管处理' % r['spec'])
            route = (['LASER'] + (['TAP'] if 'TAPPED' in pen else []) if H <= 35 else ['FLAME']) if sec == 'plate' else \
                    (['TUBE'] if pno in tube_dw else ['SAW']) if sec == 'tube' else (['SAW', 'TURN'] if pno in machined or 'BUSHING' in pen else ['SAW'])
            if sec == 'plate' and LIB.get(pno, {}).get('type') == 'sheet': route = route[:1] + ['BEND'] + route[1:]; note.append('折弯件：' + LIB[pno].get('bend', '按零件图折弯'))
            route = route + ['QC']
            if sec == 'pipe' and pno in dwg:                                # 工程师 12-12：零件图文字写的是下料尺寸，用这个料去加工
                stock = drawing_stock(dwg[pno])
                if stock:
                    od_, wl_, ln_ = stock; m_ = re.match(r'Ø?(\d+(?:\.\d+)?)×(\d+(?:\.\d+)?)', size or '')
                    if m_ and (abs(float(m_.group(1)) - od_) > 0.01 or abs(float(m_.group(2)) - wl_) > 0.01):
                        rfix.append(['size', size, 'Ø%g×%g' % (od_, wl_), '明细表 %s，零件图写用 Ø%g×%g 原材料加工' % (r['spec'], od_, wl_)])
                    if ln_ and abs((L or 0) - ln_) > 0.01: rfix.append(['L', L, ln_, '明细表下料 %s，零件图写下料长度 %g' % (r['length'], ln_)])
                    if rfix:
                        size = 'Ø%g×%g' % (od_, wl_); L = ln_ or L; kg = math.pi / 4 * (od_ ** 2 - (od_ - 2 * wl_) ** 2) * L * RHO
                        r = dict(r, spec='圆管Ø%g*%g' % (od_, wl_)); note.append('原材料按零件图：用 Ø%g×%g 管料，下料长度 %g' % (od_, wl_, L))
            raw = {'path': '%d.%d.1' % (i, j), 'find': '1', 'mcode': '%s-M' % pno, 'name': r['spec'], 'zh': SEC_ZH.get(sec, '') + (size if sec != 'plate' else ' ' + size),
                   'spec': '%s,%s' % (SEC_ZH.get(sec, ''), mat), 'qty': 1, 'L': L, 'W': W if sec == 'plate' else 0, 'H': H if sec == 'plate' else 0,
                   'tw': round(kg, 3), 'uw': round(kg, 3), 'proc': '激光切割' if 'LASER' in route else '', 'cls': 'raw', 'remark': tol, 'uom': 'ST', 'sec': sec, 'size': size, 'kids': []}
            if dx and sec == 'plate':
                raw['dxf'] = dx['name']
                raw['stock_ref'] = stock_ref
            if rfix: raw['fix'] = rfix
            P = {'path': '%d.%d' % (i, j), 'find': r['find'] or str(j), 'mcode': pno, 'code': pno, 'dno': pno, 'rev': prev, 'drev': prev, 'name': pen or r['spec'], 'zh': pzh or SEC_ZH.get(sec, r['spec']),
                 'spec': '', 'qty': r['qty'], 'L': 0, 'W': 0, 'H': 0, 'tw': round(kg * r['qty'], 3), 'uw': round(kg, 3), 'proc': '', 'cls': 'drawing',
                 'remark': '；'.join(note + (['下料长度公差 ' + tol] if tol else [])), 'uom': 'ST', 'route': route, 'kids': [raw]}
            if pno not in dwg: P.setdefault('fix', []).append(['drawing', '无零件图', '系统补图', '通用件，客户资料省略了零件图，按部件图补出零件图(工程师 12-12)'])
            S['kids'].append(P)
        S['uw'] = round(sum(k['tw'] for k in S['kids']), 2); S['tw'] = round(S['uw'] * S['qty'], 2); root['kids'].append(S)
    root['uw'] = round(sum(k['tw'] for k in root['kids']), 2); root['tw'] = root['uw']
    for no, sub_files in post.items():
        if no not in subs and no != code and not any(s.startswith(no) for s in subs): pass
    # ---- 原图：部件图后面接焊后机加工图(同一个 PDF)；零件只有车间加尺图的用加尺图 ----
    D = '%s/out/drawing/%s' % (R, code)
    for f in glob.glob(D + '/*.pdf'): os.remove(f)
    def put(no):
        if no not in dwg: return
        if no in signed:
            shutil.copyfile(signed[no],Path(D)/signed[no].name)
            return
        out = fitz.open(); out.insert_pdf(fitz.open(dwg[no]))
        for f in post.get(no, []): out.insert_pdf(fitz.open(f))
        out.save('%s/%s.pdf' % (D, no))
    put(code)
    for S in root['kids']:
        put(S['code']); [put(P['code']) for P in S['kids']]
    if code not in dwg: iss(code, '没有塔臂总图', '资料里没有 %s 的总图。' % code)
    name = '%s 塔臂（X BOOM %s-%s）' % (code, code, rev)
    json.dump({'project': code, 'name': name, 'root': root}, open('%s/work/%s.json' % (R, code), 'w'), ensure_ascii=False, indent=0)
    json.dump({code: issues}, open(R + '/issues/seed.json', 'w'), ensure_ascii=False, indent=0)
    # ---- 钢板切割 DXF → 生产图纸(激光下料)；激光切管图(车间加尺) → 生产图纸(切管) ----
    PD = '%s/out/prod/%s' % (R, code)
    for f in glob.glob(PD + '/*'): os.remove(f)
    for f in glob.glob(R + '/out/dxf/*'): os.remove(f)
    prod = {}
    for S in root['kids']:
        for P in S['kids']:
            pn = '%s-%s-%s' % (code, S['code'], P['path']); raw = P['kids'][0]; dx = dxfs.get(P['code'])
            if raw['sec'] == 'plate' and dx:
                import ezdxf
                from cut_output import save_cut, digest
                output_dxf = '%s/%s.dxf' % (PD, pn)
                try:
                    if not raw.get('stock_ref'):
                        raise ValueError('缺独立的下料尺寸依据')
                    save_cut(ezdxf.readfile(dx['f']), output_dxf, raw['stock_ref'], external=True)
                except Exception as exc:
                    issue = pn+' 下料 DXF 待核，未进入下料包 '+str(exc)[:220]
                    reviews = os.path.join(R, 'source-review.json')
                    prior = json.load(open(reviews)) if os.path.exists(reviews) else []
                    with open(reviews,'w') as review:
                        json.dump(list(dict.fromkeys(prior+[issue])),review,ensure_ascii=False)
                    iss(P['code'], '下料 DXF 待核，未进入下料包', str(exc)[:220])
                    continue
                cut_sheet(dx['f'], '%s/%s.pdf' % (PD, pn), P, raw, S, code)
                shutil.copy(output_dxf, '%s/out/dxf/%s' % (R, dx['name'].rsplit('.', 1)[0] + '.DXF'))
                prod[pn] = {'files': [{'f': pn, 'label': '切割图 %s' % raw['size'], 'cutSize': raw['stock_ref'], 'cutName': dx['name'].rsplit('.', 1)[0]+'.DXF', 'cutDigest': digest(output_dxf), 'qty': P['qty'], 'scale': '', 'size': '', 'cut': True}], 'kind': 'plate', 'notes': ['客户切割 DXF：' + dx['name'] + ('(本订单资料里没有，借用 %s 同零件号的)' % dx['borrowed'] if dx.get('borrowed') else '')], 'warn': [], 'src': dx['name'], 'v': 1}
                g = LIB.get(P['code'], {})
                if (g.get('type') == 'sheet' or g.get('bore') or g.get('cuts') or g.get('hole_cone')) and P['code'] in dwg:   # 折弯件/机加工件：第二页附客户零件图(折弯、镗孔、倒角按原图)
                    import sxdraw; sxdraw.own_copy(dwg[P['code']], '%s/%s-2.pdf' % (PD, pn), code, S['code'], P['qty'])   # 一项目一号
                    prod[pn]['files'].append({'f': pn + '-2', 'label': ('折弯图' if g.get('type') == 'sheet' else '机加工图') + '(客户零件图)', 'qty': P['qty'], 'scale': '', 'size': '', 'cut': False, 'nodxf': True})
                    prod[pn]['notes'].append(('激光下料后按客户零件图折弯' if g.get('type') == 'sheet' else '下料后按客户零件图机加工(成品尺寸见第二页)'))
            elif raw['sec'] == 'tube' and P['code'] in tube_dw:
                import sxdraw; sxdraw.own_copy(tube_dw[P['code']], '%s/%s.pdf' % (PD, pn), code, S['code'], P['qty'])   # 一项目一号：图上别的订单的用量去掉
                prod[pn] = {'files': [{'f': pn, 'label': '激光切管图(车间加尺)', 'qty': P['qty'], 'scale': '', 'size': '', 'cut': True, 'nodxf': True}], 'kind': 'tube', 'notes': ['车间用图：' + os.path.basename(tube_dw[P['code']])], 'warn': [], 'src': os.path.basename(tube_dw[P['code']]), 'v': 1}
    json.dump(prod, open('%s/work/%s_prod.json' % (R, code), 'w'), ensure_ascii=False, indent=0)
    def sh(args):
        r = subprocess.run(args, cwd=HERE, env=dict(os.environ, **env), capture_output=True, text=True)
        print('$', ' '.join(os.path.basename(a) for a in args[:2]), (r.stdout + r.stderr).strip()[-400:])
        if r.returncode: raise SystemExit('失败: %s' % args[1])
    import tb_model                                                     # 三维：按图建模(零件几何库 + 部件装配规格)；缺生产图纸的件补图(客户零件图 / 三维投影)
    governed = site_rules.verify(code,R,root)
    stp, items = (None, None)
    try: stp, items = tb_model.main(code)
    except Exception as e:
        if governed: raise
        print('三维建模失败', repr(e)[:200])
    sh([PY, 'to_mes.py', code]); sh([PY, 'gen_book.py', code])
    if items: tb_model.publish(code, items, live=False)
    for s in ('gen_issues.py', 'gen_bomxls.py'):
        try: sh([PY, s, code])
        except SystemExit as e:
            if governed: raise
            print('跳过', s, e)
    import heihu_bom, zipfile
    out = '%s/mes/web/d/%s' % (R, code)
    heihu_bom.write(root, '%s/%s_黑湖BOM_有层级.xlsx' % (out, code))
    pl = [{'parent': S['code'], 'drawing': P['code'], 'rev': P['rev'], 'find': P['find'], 't': P['kids'][0]['H'], 'qty_per_parent': P['qty'], 'qty_per_unit': P['qty'] * S['qty'],
           'blank': [P['kids'][0]['L'], P['kids'][0]['W']], 'mat': P['kids'][0]['spec'].split(',')[-1], 'dxf': P['kids'][0].get('dxf', ''), 'kg': P['uw']}
          for S in root['kids'] for P in S['kids'] if P['kids'][0]['sec'] == 'plate']
    json.dump(pl, open(out + '/plates.json', 'w'), ensure_ascii=False, indent=0)
    sh([PY, 'export_all.py', code])
    print('准备区生成完成',code,name)

if __name__ == '__main__': main(*sys.argv[1:])
