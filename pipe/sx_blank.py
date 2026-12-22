"""下料尺寸的依据。图纸或三维展开是真实尺寸，BOM 毛坯常取整，只用来检查有没有取错视图、比例或版次。

只有“毛坯是整数毫米、差值不超过半毫米”能用取整解释。客户批准改过的尺寸必须一致，只容浮点读写误差。
其他差值一律停发，人工核准后把实切长宽按图形实测值写进 process.json 的 cut_size，例如 {"1.16": [180, 59.0507]}。
"""
import math

EXACT = 0.0001   # mm，与 cut_output.compare_size 相同，只消除读写误差
ROUND = 0.5      # mm，整数毛坯的四舍五入误差上限


def valid(size):
    return (isinstance(size, (list, tuple)) and len(size) == 2 and
            all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 for v in size))


def settle(real, blank, signed=(False, False)):
    """返回 (下料尺寸, 最大差值)。signed 逐个说明 blank 的长、宽是否经过批准。

    尺寸保持真实几何的 X、Y 次序，绝不按毛坯缩放。依据残缺或差值不能解释时返回 None。
    """
    if not valid(tuple(real)) or not valid(blank):
        return None, math.inf
    pairs = [(abs(a - b), b, s) for a, (b, s) in zip(sorted(real), sorted(zip(blank, signed)))]
    ok = all(d <= (ROUND if not s and abs(b - round(b)) < 1e-6 else EXACT) + 1e-7 for d, b, s in pairs)
    return tuple(real) if ok else None, max(d for d, _, _ in pairs)


def text(size):
    return ' × '.join('%g' % round(v, 4) for v in size) if valid(size) else '登记不完整 %r' % (size,)


def check_split(process, path, stem, files):
    """只核同件逐片的 X、Y 和数量，不能反算母板或由实测值自证。"""
    sizes = {k:v for k,v in process.get('cut_size',{}).items() if k.startswith(path+'_')}
    if not sizes:
        return
    rows = [r for r in files if r.get('cut') and not r.get('nodxf')]
    expected = process.get('cut_qty',{})
    seen = set()
    for row in rows:
        key = path+row['f'][len(stem):]
        actual, ref = row.get('cutSize'), sizes.get(key)
        if (not row['f'].startswith(stem+'_') or key in seen or not valid(ref) or not valid(actual)
                or any(abs(x-y)>EXACT for x,y in zip(actual,ref)) or row['qty']!=expected.get(key)):
            raise ValueError('专用规则待复核：分片尺寸、方向或数量不符 '+key)
        seen.add(key)
    if seen!=set(sizes):
        raise ValueError('专用规则待复核：缺核准分片 '+','.join(sorted(set(sizes)-seen)))


def check_book(process,book):
    from import_check import nodes
    sizes = process.get('cut_size',{})
    for path in {key.split('_')[0] for key in sizes}:
        files = [f for node in nodes(book['tree']) if node.get('p')==path
                 for f in (node.get('prod') or {}).get('files',[]) if f.get('cut') and not f.get('nodxf')]
        if not files:
            raise ValueError('专用规则待复核：缺核准下料件 '+path)
        if path in sizes:
            if (len(files)!=1 or not valid(files[0].get('cutSize')) or not valid(sizes[path])
                    or any(abs(a-b)>EXACT for a,b in zip(files[0]['cutSize'],sizes[path]))):
                raise ValueError('专用规则待复核：实切尺寸不符 '+path)
        else:
            check_split(process,path,files[0]['f'].rsplit('_',1)[0],files)
