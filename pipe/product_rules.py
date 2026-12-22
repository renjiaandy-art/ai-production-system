"""产品族工艺规则。保留客户名义规格，单独记录钢带激光工艺。"""
import re
def family(root):
    return root.get('zh') or root.get('n') or ''
def applies(root):
    return family(root) in ('空冷器','冷却器') and not root.get('training')
def walk(node):
    yield node
    for child in node.get('kids',[]):yield from walk(child)
def annotate(root):
    if not applies(root):return
    for node in walk(root):
        if node.get('sec')=='flat' and node.get('cls')=='raw':
            node['laser_strip']=True
def route(rt):
    return ['LASER']+[s for s in rt if s not in ('SAW','LASER','FLAME','PUNCH','PLASMA','TUBE')]
def convert(row,section):
    row['route']=route(row.get('route') or [])
    row['spec']='钢带激光切割 · 成品截面 '+section
    row['material']=re.sub('^S235JR','Q235B',row.get('material') or '')
    msg='按钢带激光切割外形，按项目工艺确认下料余量。'
    row.setdefault('op_notes',{}).setdefault('LASER',msg)
    row['route_why']='；'.join(dict.fromkeys(filter(None,[msg]+(row.get('route_why') or '').split('；'))))
    wh=re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*',section)
    if wh:
        w,t=map(float,wh.groups())
        row.update(thickness=t,dim_h=t,dim_w=w)
        if not row.get('blank_l') and row.get('dim_l'):
            found=re.search(r'坡口焊接下料长\s*(\d+(?:\.\d+)?)',row.get('note') or '')
            row['blank_l']=float(found.group(1)) if found else row['dim_l']
        if not row.get('blank_w'):row['blank_w']=w
def update(root,pays):
    if not applies(root):return
    idx={}
    for node in walk(root):
        if node.get('sec')=='flat':idx[node['path']]=node
        kids=node.get('kids') or []
        if len(kids)==1 and kids[0].get('sec')=='flat':idx[node['path']]=kids[0]
    for group in pays:
        for r in group['parts']:
            n=idx.get(r['part_no'].rsplit('-',1)[-1])
            if n and r.get('kind')=='part':
                convert(r,n.get('size') or '')

