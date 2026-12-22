"""出表、复核与打包共用。保留内部工序键，只转换工人可见的工序。"""
import hashlib
import json
from pathlib import Path
import re
import zipfile

NAMES = {
    'BEVEL':'开坡口','EXPAND':'穿管胀管','PUNCH':'数控转塔冲','LEAK':'气密性试验',
    'PREP':'去漆打磨','WELD2':'补焊','GRIND2':'补焊打磨','PAINT2':'补漆','SEAL':'打密封胶',
    'SAW':'锯床下料','LASER':'激光下料','TUBE':'激光切管','FLAME':'火焰切割','PLASMA':'等离子切割',
    'BEND':'折弯','ROLL':'卷圆','WELD':'焊接','GRIND':'打磨','TAP':'攻丝','DRILL':'钻孔',
    'TURN':'车削','BORE':'焊后镗孔','MILL':'铣削','BLAST':'打砂','CLEAN':'清洗除油',
    'PAINT':'喷漆','ASSY':'组装','QC':'质检','PURCH':'外购','OUTS':'外协（按图）',
    'HARD':'淬火','QT':'调质','GALV':'镀锌','OXID':'发黑','STD':'标准件','LEVEL':'调平',
    'REVIEW':'核对工艺','PLATE':'表面镀层','FIT':'装调配作','REF':'试装对照'
}
REGISTRY = Path(__file__).resolve().parents[1]/'rkdata'/'blacklake'
_TOKEN = re.compile(r'[A-Za-z][A-Za-z0-9_]*')

def label(key, dictionary=None):
    key = str(key or '').strip()
    text = (dictionary or {}).get(key) or key
    def replace(m):
        code = m.group().upper()
        if code not in NAMES:
            raise ValueError('工序未对应中文，请核对后再导出 '+m.group())
        return NAMES[code]
    result = _TOKEN.sub(replace, text)
    if not re.search('[一-鿿]', result):
        raise ValueError('工序缺少中文名称 '+key)
    return result

def process_text(value):
    return label(value) if value and str(value).strip() else ''

def read_rows(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=False)
    try:
        return [list(row) for row in wb.active.values if any(x not in (None,'') for x in row)]
    finally:
        wb.close()

def validate_rows(rows, kind, source=''):
    fields = {'hh':'工序','bom':'工艺路线','route':'工艺路线'}
    hdr = fields[kind]
    if kind=='bom':
        hdr=next((name for name in ('工艺路线','工序复核','工序参考','拟定路线','工序') if any(name in r for r in rows[:6])),hdr)
    start = next((i for i,r in enumerate(rows[:6]) if hdr in r),None)
    if start is None:
        raise ValueError(f'{source} 未找到{hdr}列')
    idx=rows[start].index(hdr)
    seen=set()
    for num,r in enumerate(rows[start+1:],start+2):
        v=str(r[idx] or '').strip() if len(r)>idx else ''
        if v and (_TOKEN.search(v) or not re.search('[一-鿿]',v) or v.startswith('=')):
            raise ValueError(f'{source} 第{num}行工序含未翻译内容 {v[:72]}')
        if kind!='hh': continue
        lvl=str(r[0] or '').strip()
        if not lvl or lvl in seen:
            raise ValueError(f'{source} 第{num}行黑湖层级为空或重复 {lvl}')
        seen.add(lvl)
        if '本批取消' in ' '.join(str(s or '') for s in r) and len(r)>5 and r[5] not in (None,0,'0',''):
            raise ValueError(f'{source} 第{num}行取消件仍有用量')
    if len(rows)<=start+1:
        raise ValueError(f'{source} 工序表无记录')

def cell_digest(rows):
    # 核对业务值，忽略尾部空列、空行和格式变化。
    values=[]
    for row in rows:
        a=[None if x=='' else int(x) if isinstance(x,float) and x.is_integer() else x for x in row]
        while a and a[-1] is None:a.pop()
        if a:values.append(a)
    return hashlib.sha256(json.dumps(values,ensure_ascii=False,default=str).encode()).hexdigest()

def current(code):
    file=REGISTRY/(code+'.json')
    if not file.is_file():return {}
    record=json.loads(file.read_text(encoding='utf8'))
    if record.get('project')!=code or not record.get('approved'):
        raise ValueError('黑湖对照记录不完整 '+code)
    return record

def check_revision(code,rows,kind='hh'):
    validate_rows(rows,kind,code)
    ref=current(code).get('approved',{}).get(kind)
    if ref and cell_digest(rows)!=ref:
        raise ValueError(code+' 与黑湖复核记录不一致，请先按新批次校对用量、取消件、工序及下料尺寸并更新对照记录')

def check_export(d,code,archive=False):
    d=Path(d)
    records={}
    for name,kind in ((code+'_黑湖BOM_有层级.xlsx','hh'),('BOM_'+code+'.xlsx','bom'),(code+'_黑湖填报.xlsx','tpl')):
        f=d/name
        if not f.is_file():
            if kind=='tpl':continue
            raise ValueError('缺少导出表 '+name)
        rows=read_rows(f)
        if kind=='tpl':validate_rows(rows,'hh',name)
        else:check_revision(code,rows,kind)
        records[code+'/03_BOM/'+name]=f
    if not archive:return
    if not (d/(code+'_全部资料.zip')).exists() and (d/'archives.json').exists():return
    from io import BytesIO
    with zipfile.ZipFile(d/(code+'_全部资料.zip'))as z:
        names=z.namelist()
        for name,f in records.items():
            matches=[n for n in names if Path(n).name==f.name and '/00_客户原图/' not in n]
            if len(matches)!=1 or z.read(matches[0])!=f.read_bytes():
                raise ValueError('整包与当前工序表不一致 '+name)
        route=code+'/04_工艺路线.xlsx'
        for name in names:
            if name==route:
                validate_rows(read_rows(BytesIO(z.read(name))),'route',name)
            elif name.startswith(code+'/03_BOM/') and '黑湖' in name and name.endswith('.xlsx') and name not in records:
                validate_rows(read_rows(BytesIO(z.read(name))),'hh',name)
