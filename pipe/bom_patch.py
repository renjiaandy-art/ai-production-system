"""AI生产系统 · 客户批准的 BOM 变更落到已导入的项目上(不整套重新导入)
用法: python3 bom_patch.py <项目代号>
读 projects/<代号>/bom_fix.json：{"1.14": {"drop": true, "chg": "原因"}, "1.7": {"L": 1369, "chg": "原因"}}
- drop：从 BOM 树(work/<代号>.json)、系统三维(inst.json)、装配三维(asm.json)里去掉该件及其子件
- L/W/H/qty：改 BOM 上的值，备注写【客户批准变更】
之后跑 redraw.py <代号> <件号> --route --asm 重出图、重生成 BOM 表和工艺路线"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__)); RKM = os.path.dirname(HERE)

def main(code):
    R = '%s/projects/%s' % (RKM, code); fx = json.load(open(R + '/bom_fix.json'))
    drop = {p for p, v in fx.items() if v.get('drop')}
    under = lambda p: any(p == d or p.startswith(d + '.') for d in drop)
    wf = '%s/work/%s.json' % (R, code); T = json.load(open(wf)); n_drop = n_chg = 0
    def walk(n):
        nonlocal n_drop, n_chg
        keep = []
        for k in n.get('kids', []):
            if under(k.get('path', '')): n_drop += 1; continue
            v = fx.get(k.get('path'))
            if v and not v.get('drop'):
                for f in ('L', 'W', 'H', 'qty'):
                    if f in v and k.get(f) != v[f]: k[f] = v[f]; n_chg += 1
                if v.get('chg'): k['remark'] = '【客户批准变更】' + v['chg']
            walk(k); keep.append(k)
        n['kids'] = keep
    walk(T['root']); json.dump(T, open(wf, 'w'), ensure_ascii=False, indent=0)
    D = '%s/mes/web/d/%s/inst.json' % (R, code)
    if os.path.exists(D) and drop:
        I = json.load(open(D)); n0 = len(I['inst']); I['inst'] = [r for r in I['inst'] if not under(r[1])]; json.dump(I, open(D, 'w'))
        print('inst.json 去掉', n0 - len(I['inst']))
    A = R + '/asm.json'
    if os.path.exists(A) and drop:
        J = json.load(open(A)); ps = J.get('parts', {}); [ps.pop(p) for p in [p for p in ps if under(p)]]; J['order'] = [p for p in J.get('order', []) if not under(p)]; json.dump(J, open(A, 'w'), ensure_ascii=False, indent=0)
    print(code, 'BOM 去掉', n_drop, '件，改', n_chg, '处')

if __name__ == '__main__': main(sys.argv[1])
