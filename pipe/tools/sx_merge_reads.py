"""读图结果(子模型输出) → 校验 → projects/<代号>/overrides/。python sx_merge_reads.py <out目录> <plates_todo.json> <输出根(含 <代号>/)>"""
import sys, json, os, glob
out, todo, dst = sys.argv[1:4]; T = json.load(open(todo)); n = 0
for code, rows in T.items():
    for r in rows:
        f = os.path.join(out, r['part_no'] + '.json')
        if not os.path.exists(f): continue
        try: g = json.load(open(f)); assert isinstance(g['segs'], list) and isinstance(g['circles'], list)
        except Exception as e: print('坏文件', f, e); continue
        xs = [p[0] for s in g['segs'] for p in s]; ys = [p[1] for s in g['segs'] for p in s]
        w, h = (max(xs) - min(xs), max(ys) - min(ys)) if xs else (0, 0)
        L, W = r['blank_L'], r['blank_W']; ok = abs(sorted([w, h])[0] - min(L, W)) <= max(20, .06 * min(L, W)) and abs(sorted([w, h])[1] - max(L, W)) <= max(20, .06 * max(L, W))
        cf = g.get('confidence', 'low'); cf = 'medium' if cf == 'high' else cf      # 子模型读图最高只算「中」，都要人工核
        flag = (g.get('flag') or '') + ('' if ok else '；外形 %dx%d 与 BOM 下料 %dx%d 不符' % (w, h, L, W))
        if cf == 'low' and not g['circles'] and len(g['segs']) <= 4 and not g.get('bends'): continue   # 什么也没读到 → 保留原来的「只有外形」
        g.update(confidence=cf, flag=flag.strip('；'), src=g.get('src') if str(g.get('src', '')).startswith('原图') else '原图读取 ' + str(g.get('src', '')))
        os.makedirs(os.path.join(dst, code, 'overrides'), exist_ok=True)
        json.dump(g, open(os.path.join(dst, code, 'overrides', r['part_no'] + '.json'), 'w'), ensure_ascii=False); n += 1
        print(code, r['find_no'], cf, 'OK' if ok else 'SIZE?', len(g['circles']), 'holes', len(g.get('bends', [])), 'bends')
print('合并', n)
