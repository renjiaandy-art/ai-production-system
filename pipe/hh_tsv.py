import sys, json
sys.path.insert(0, '.'); import heihu_tpl as T, heihu_bom as B
d = json.load(open(sys.argv[1])); r1 = T.rows(d['root']); r2 = B.rows(d['root'])
assert len(r1) == len(r2)
out = []
for a, b in zip(r1, r2):
    lvl, name, mat, tuh, _, qty, proc, attr, unit, route, code, _ = a
    spec = ' '.join(x for x in (b['规格/材质'], b['下料尺寸']) if x)
    own = attr == '自制'
    row = [lvl, code, name, spec, attr, unit, '', '', '', '', 1, 1 if qty is None else qty, '', '物料号 %s' % mat if mat else '', '', '', route if own else '', proc if own else '']
    out.append('\t'.join('' if v is None else str(v) for v in row))
open(sys.argv[2], 'w', encoding='utf-8-sig').write('\r\n'.join(out))
print(len(out)); print(out[0]); print(out[3]); print(out[-1])
