"""读客户原图(DWG→DXF)里的文字：技术要求、热处理、表面处理、螺纹/孔标注、明细栏。→ JSON
python3 drawtext.py <原图DXF目录> out.json"""
import sys, os, glob, json, re, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dxfsem as S, threads as T

def surface(txt):
    s = ' '.join(txt)
    r = {}
    if re.search(r'调质|淬火|回火|HRC|HB\s*\d|RC\s*\d|热处理', s): r['heat'] = re.search(r'(调质[^；;。\n]*|热处理[^；;。\n]*|淬火[^；;。\n]*|\d+\s*[-~]\s*\d+\s*HRC|HRC\s*\d+[^；;。\n]*|RC\s*\d+\s*-\s*\d+)', s).group(0)[:40]
    if re.search(r'镀锌|镀铬|发黑|氧化|钝化', s): r['coat'] = re.search(r'(表面[^；;。\n]*?(镀锌|镀铬|发黑|氧化|钝化)[^；;。\n]*|镀锌|镀铬|发黑|氧化)', s).group(0)[:40]
    if re.search(r'漆', s): r['paint'] = re.search(r'([^；;。\n/]*漆[^；;。\n/]*)', s).group(0).strip()[:40]
    if re.search(r'焊', s): r['weld'] = True
    return r

def main(src, outf):
    res = {}
    for f in sorted(glob.glob(src + '/*.dxf')):
        no = os.path.basename(f).split(' ')[0]
        try: ents = S.load(f)
        except Exception as e: res[no] = {'err': str(e)[:100]}; continue
        txt = [e.text.replace('\n', ' / ') for e in ents if e.t in ('TEXT', 'MTEXT') and e.text]
        dims = [T.norm_dim_text(e.text, e.meas) for e in ents if e.t == 'DIMENSION']
        tech = [t for t in txt if '技术要求' in t or re.match(r'^\s*\d\s*[、.．]\s*[一-鿿]', t)]
        res[no] = {'tech': tech[:12], 'surface': surface(tech or txt), 'callouts': T.parse_callouts(txt + dims), 'n_text': len(txt)}
        print(no, res[no]['surface'], flush=True)
    json.dump(res, open(outf, 'w'), ensure_ascii=False, indent=0)

if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
