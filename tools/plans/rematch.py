"""Сопоставление подписей помещений (блоки TENANT-ROOMID) с контурами из DWG. Работает по out/f*.json (labels + cands).
Пишет в json поле 'final' и печатает отчёт."""
import sys, json, re, glob, itertools, math
from shapely.geometry import Polygon, Point
from shapely.ops import unary_union
out, old_json = sys.argv[1], sys.argv[2]
only = set(sys.argv[3:])
old = {f['floor']: {o['id']: o['area'] for o in f['offices']} for f in json.load(open(old_json))['floors']}
OUTL = lambda c: c['layer'].startswith('TENANT-') or c['layer'].startswith('FC-BHATCH') or c['layer'] in ('PDF_FF-造型粗线', 'DRAW') or (c['layer'] == '0' and c['area'] >= 20)
def uid(no):
    a, b = no.split('.'); return '%d.%02d' % (int(a), int(b))
def rings(g):
    g = g if g.geom_type == 'Polygon' else max(g.geoms, key=lambda x: x.area)
    r = lambda cs: [[round(x, 3), round(y, 3)] for x, y in list(cs)[:-1]]
    return r(g.exterior.coords), [r(i.coords) for i in g.interiors]
for path in sorted(glob.glob(out + '/f*.json'), key=lambda p: int(re.search(r'f(\d+)\.json', p).group(1))):
    d = json.load(open(path)); fl = str(d['floor'])
    if only and fl not in only: continue
    if 'cands' not in d: print('floor', fl, ': no cands yet'); continue
    C = []
    for c in d['cands']:
        if c['area'] < 1.5 or len(c['pts']) < 3: continue
        g = Polygon(c['pts'])
        if not g.is_valid: g = g.buffer(0)
        if g.is_empty or g.geom_type != 'Polygon': continue
        C.append({'layer': c['layer'], 'area': c['area'], 'g': g, 'n': len(c['pts']), 'used': False})
    L = [dict(l) for l in d['labels'] if l['area']]
    notes = []; merge = {}
    # --- нормализация номеров ---
    for l in L:
        l['g'] = None; l['how'] = ''; l['pt'] = Point(l['x'], l['y'])
        m = re.match(r'^(\d+\.\d+)(?:\s*,\s*\d+\.\d+)+$', l['no'])
        if m:                                            # «9.01,9.02,9.03,9.04» — объединённое помещение
            ids = [uid(x.strip()) for x in l['no'].split(',')]
            l['kind'] = 'unit'; l['id'] = ids[0]; l['merged'] = ids
        elif l['kind'] == 'unit': l['id'] = uid(l['no'])
        else: l['id'] = l['no']
    units = [l for l in L if l['kind'] == 'unit']
    seen = {}
    for l in units: seen.setdefault(l['id'], []).append(l)
    for k, ls in seen.items():
        if len(ls) < 2: continue                         # два помещения с одним номером -> по старым площадям сайта
        have = {l['id'] for l in units} | set(merge)
        missing = [i for i in old.get(fl, {}) if i not in have]
        for l in ls:
            for mi in missing:
                if abs(old[fl][mi] - l['area']) < 0.5 and abs(old[fl].get(k, -1) - l['area']) > 0.5:
                    notes.append('%s: в чертеже два помещения с номером %s; помещение %.2f м² — это %s (как было на сайте)' % (mi, k, l['area'], mi))
                    l['id'] = mi; missing.remove(mi); break
    def dist(l, c): return 0 if c['g'].contains(l['pt']) else c['g'].centroid.distance(l['pt'])
    # 1) точное совпадение площади
    pairs = [(dist(l, c), abs(c['area'] - l['area']), li, ci) for li, l in enumerate(L) for ci, c in enumerate(C) if abs(c['area'] - l['area']) <= 0.016]
    for _, _, li, ci in sorted(pairs):
        if L[li]['g'] is None and not C[ci]['used']: L[li]['g'] = C[ci]['g']; C[ci]['used'] = True; L[li]['how'] = 'exact'
    # 2) контур минус вырезы
    for l in L:
        if l['g'] is not None: continue
        for c in C:
            if c['used'] or c['area'] <= l['area']: continue
            inner = [h for h in C if h is not c and h['area'] < c['area'] and c['g'].buffer(0.05).contains(h['g'])]
            hit = None
            for n in (1, 2, 3):
                for comb in itertools.combinations(inner, n):
                    if abs(c['area'] - sum(h['area'] for h in comb) - l['area']) <= 0.05: hit = comb; break
                if hit: break
            if hit:
                l['g'] = c['g'].difference(unary_union([h['g'] for h in hit])); c['used'] = True; l['how'] = 'outer-holes'; break
    # 3) объединение нескольких контуров (сумма площадей = подпись)
    for l in L:
        if l['g'] is not None or l['kind'] != 'unit': continue
        pool = [c for c in C if not c['used'] and OUTL(c) and c['area'] >= 3 and c['area'] < l['area'] and c['g'].distance(l['pt']) < 40]
        hit = None
        for n in range(2, 7):
            for comb in itertools.combinations(pool, n):
                if abs(sum(c['area'] for c in comb) - l['area']) <= 0.06:
                    u = unary_union([c['g'].buffer(0.06) for c in comb]).buffer(-0.06)
                    if u.geom_type == 'Polygon' and abs(u.area - sum(c['area'] for c in comb)) < 0.01 * u.area: hit = (comb, u); break
            if hit: break
        if hit:
            l['g'] = hit[1]; l['how'] = 'union of %d' % len(hit[0]); l['parts'] = list(hit[0])
            for c in hit[0]: c['used'] = True
    # 4) коридоры/террасы: подпись расходится с геометрией
    for l in L:
        if l['g'] is not None or l['kind'] == 'unit': continue
        best = None
        for c in C:
            if c['used'] or c['n'] <= 4 or not OUTL(c): continue
            dd = abs(c['area'] - l['area'])
            if dd < 25 and (best is None or dd < best[0]): best = (dd, c)
        if best: l['g'] = best[1]['g']; best[1]['used'] = True; l['how'] = 'approx'
    # 5) помещения: подпись расходится с геометрией -> лучший из: одиночный контур рядом с подписью / объединение соседних
    for l in L:
        if l['g'] is not None or l['kind'] != 'unit': continue
        single = None
        pool = sorted([c for c in C if not c['used'] and OUTL(c) and c['area'] > 5], key=lambda c: (dist(l, c), abs(c['area'] - l['area'])))
        if pool and dist(l, pool[0]) < 10:
            c = pool[0]; g = c['g']
            holes = [h for h in C if h is not c and not h['used'] and c['area'] > 600 and h['layer'].startswith('TENANT-BORDER') and h['area'] > 150 and g.buffer(0.05).contains(h['g'])]   # ядро внутри полноэтажного контура
            if holes: g = g.difference(unary_union([h['g'] for h in holes]))
            single = (abs(g.area - l['area']), g, [c] + holes)
            if holes and abs(c['area'] - l['area']) < single[0]: single = (abs(c['area'] - l['area']), g, [c] + holes)   # подпись считает площадь вместе с ядром
        union = None
        pool2 = [c for c in C if not c['used'] and OUTL(c) and 3 <= c['area'] < l['area'] and c['g'].distance(l['pt']) < 40]
        for n in range(2, 7):
            for comb in itertools.combinations(pool2, n):
                dd = abs(sum(c['area'] for c in comb) - l['area'])
                if dd < 0.015 * l['area'] and (union is None or dd < union[0]):
                    u = unary_union([c['g'].buffer(0.06) for c in comb]).buffer(-0.06)
                    if u.geom_type == 'Polygon' and abs(u.area - sum(c['area'] for c in comb)) < 0.01 * u.area: union = (dd, u, list(comb))
        if single and single[0] < 0.015 * l['area'] and single[2][0]['g'].contains(l['pt']): union = None   # подпись стоит внутри подходящего контура
        if union and union[1].distance(l['pt']) > 3: union = None
        pick = min([x for x in (single, union) if x], key=lambda x: x[0], default=None)
        if pick:
            l['g'] = pick[1]; l['how'] = 'approx' if pick is single else 'approx-union of %d' % len(pick[2])
            for c in pick[2]: c['used'] = True
    # --- итог ---
    # объединённый в чертеже блок («9.01,9.02,9.03,9.04»): на сайте помещения остаются отдельными (на них ссылаются сделки),
    # части блока раздаются номерам по прежним площадям; лишняя часть (присоединённый кусок коридора) — вспомогательная зона
    for l in list(L):
        if not l.get('merged') or not l.get('parts'): continue
        ids = list(l['merged']); parts = list(l['parts']); oldf = old.get(fl, {}); got = {}
        for i in list(ids):
            m = [c for c in parts if abs(c['area'] - oldf.get(i, -1)) < 0.05]
            if m: got[i] = m[0]; parts.remove(m[0]); ids.remove(i)
        for i in list(ids):
            if not parts: break
            c = min(parts, key=lambda c: abs(c['area'] - oldf.get(i, 0))); got[i] = c; parts.remove(c); ids.remove(i)
        L.remove(l)
        for i, c in got.items():
            a_ = oldf[i] if i in oldf and abs(oldf[i] - c['area']) < 0.02 else round(c['area'], 2)
            L.append({'kind': 'unit', 'id': i, 'no': i, 'area': a_, 'g': c['g'], 'how': 'exact', 'type': l['type'], 'status': l['status']})
        for c in parts:
            L.append({'kind': 'corridor', 'id': '', 'no': '', 'area': round(c['area'], 2), 'g': c['g'], 'how': 'exact', 'type': 'CORRIDOR', 'status': l['status']})
        notes.append('%s: в чертеже объединены в один блок %.2f м²%s; на сайте оставлены отдельными помещениями' % (', '.join(l['merged']), l['area'], (' (вместе с частью коридора %s м²)' % ', '.join('%.2f' % c['area'] for c in parts)) if parts else ''))
    final = []
    for l in sorted(L, key=lambda l: (l['kind'] != 'unit', l['id'])):
        if l['g'] is None:
            notes.append('%s (%s): контур не найден, подпись %.2f м²' % (l['id'] or l['kind'], l['kind'], l['area'])); continue
        geo = round(l['g'].area, 2); area = l['area']
        if l['how'].startswith('approx') and abs(geo - l['area']) > 0.02:
            oldv = old.get(fl, {}).get(l['id'])
            if abs(geo - l['area']) < 1.0: verdict = 'оставлена подпись'
            elif oldv is not None and abs(oldv - geo) < 0.05: area = oldv; verdict = 'взята площадь контура (%.2f, как было на сайте)' % oldv
            elif l['kind'] != 'unit': area = geo; verdict = 'взята площадь контура'
            else: verdict = 'оставлена подпись — проверить у проектировщиков'
            notes.append('%s: подпись %.2f м², контур %.2f м² -> %s' % (l['id'] or 'коридор', l['area'], geo, verdict))
        ext, holes = rings(l['g'])
        final.append({'kind': l['kind'], 'id': l['id'], 'area': area, 'geom': geo, 'poly': ext, 'holes': holes, 'how': l['how'], 'type': l['type'], 'status': l['status']})
    d['final'] = final; d['merge'] = merge; d['notes'] = notes
    json.dump(d, open(path, 'w'))
    us = [f for f in final if f['kind'] == 'unit']
    print('floor %-2s units %d (%.2f м²) aux %d  %s' % (fl, len(us), sum(u['area'] for u in us), len(final) - len(us), ' | '.join('%s:%s' % (f['id'], f['how']) for f in final if f['how'] != 'exact')))
    for n in notes: print('     !', n)
    left = [c for c in C if not c['used'] and c['layer'].startswith('TENANT-BORDER') and c['area'] > 3]
    if left: print('     неиспользованные контуры TENANT-BORDER:', ', '.join('%.2f' % c['area'] for c in left))
