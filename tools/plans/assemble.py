"""out/f*.json (final) + png -> building.json (формат window.BUILDING) + отчёт об изменениях."""
import sys, os, json, re, base64, glob
out, old_json, dst = sys.argv[1], sys.argv[2], sys.argv[3]
old = {f['floor']: f for f in json.load(open(old_json))['floors']}
floors = []; rep = []
for p in sorted(glob.glob(out + '/f*.json'), key=lambda p: int(re.search(r'f(\d+)\.json', p).group(1))):
    d = json.load(open(p)); fl = str(d['floor'])
    if 'ppm' not in d or 'final' not in d or not os.path.exists('%s/png/f%s.png' % (out, fl)): print('skip (not ready)', fl); continue
    ppm = d['ppm']
    px = lambda pts: [[round(q[0] * ppm, 1), round(q[1] * ppm, 1)] for q in pts]
    offices = []; aux = []
    for r in d['final']:
        shape = {'area': r['area'], 'poly': px(r['poly'])}
        if r['holes']: shape['holes'] = [px(h) for h in r['holes']]
        if r['kind'] == 'unit': offices.append({'id': r['id'], **shape})
        else: aux.append({'id': r['id'], 'kind': 'corridor' if r['kind'] == 'corridor' else 'tech', **shape})
    offices.sort(key=lambda o: [int(x) for x in o['id'].split('.')])
    f = {'floor': fl, 'w': d['w'], 'h': d['h'], 'ppm': ppm, 'offices': offices, 'aux': aux}
    if d.get('merge'):
        f['merge'] = {'%d.%d' % tuple(int(x) for x in k.split('.')): '%d.%d' % tuple(int(x) for x in v.split('.')) for k, v in d['merge'].items()}
    f['png'] = 'data:image/png;base64,' + base64.b64encode(open('%s/png/f%s.png' % (out, fl), 'rb').read()).decode()
    floors.append(f)
    for n in d.get('notes', []): rep.append((fl, 'DWG', n))
    o = old.get(fl)
    oa = {x['id']: x['area'] for x in o['offices']} if o else {}
    na = {x['id']: x['area'] for x in offices}
    for k in sorted(set(oa) | set(na)):
        if k not in na: rep.append((fl, k, 'было на сайте (%.2f м²), в DWG отдельного помещения нет' % oa[k]))
        elif k not in oa: rep.append((fl, k, 'новое помещение из DWG: %.2f м²' % na[k]))
        elif abs(oa[k] - na[k]) > 0.005: rep.append((fl, k, 'площадь %.2f -> %.2f м² (%+.2f)' % (oa[k], na[k], na[k] - oa[k])))
json.dump({'building': 'SUMMIT', 'floors': floors}, open(dst, 'w'), ensure_ascii=False, separators=(',', ':'))
print('floors', len(floors), 'bytes', os.path.getsize(dst), 'units', sum(len(f['offices']) for f in floors), 'aux', sum(len(f['aux']) for f in floors))
for r in rep: print('  этаж %-3s %-6s %s' % r)
missing = sorted(set(old) - {f['floor'] for f in floors}, key=int)
if missing: print('нет готовых этажей:', missing)
