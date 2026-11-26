"""DXF (из DWG) -> по каждому листу/этажу: помещения (контуры+площади) и чистая подложка SVG без текста."""
import sys, re, json, time, collections, itertools, os
import ezdxf
from ezdxf import path as ezpath
from ezdxf.math import Vec3, BoundingBox2d
from ezdxf.addons.drawing import Frontend, RenderContext, svg, layout, config

src, outdir = sys.argv[1], sys.argv[2]
NO_SVG = '--no-svg' in sys.argv
MARGIN = 2.5
t = time.time(); doc = ezdxf.readfile(src); msp = doc.modelspace(); print('load', round(time.time() - t, 1), 's', flush=True)

def area(pts):
    a = 0
    for i in range(len(pts)):
        x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % len(pts)]; a += x1 * y2 - x2 * y1
    return a / 2
def pip(pts, x, y):
    c = False
    for i in range(len(pts)):
        a = pts[i]; b = pts[i - 1]
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]: c = not c
    return c
def centroid(pts):
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
def clean(pts):
    out = []
    for p in pts:
        if not out or abs(p[0] - out[-1][0]) > 1e-6 or abs(p[1] - out[-1][1]) > 1e-6: out.append((p[0], p[1]))
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < 1e-6 and abs(out[0][1] - out[-1][1]) < 1e-6: out.pop()
    return out
def anchor(e):
    t = e.dxftype()
    try:
        if t == 'LINE': return e.dxf.start
        if t == 'LWPOLYLINE':
            p = e.get_points('xy')[0]; return Vec3(p[0], p[1])
        if t in ('INSERT', 'TEXT', 'MTEXT'): return e.dxf.insert
        if t == 'POINT': return e.dxf.location
        if t in ('CIRCLE', 'ARC', 'ELLIPSE'): return e.dxf.center
        if t == 'HATCH':
            p = e.paths[0]
            if type(p).__name__ == 'PolylinePath':
                v = p.vertices[0]; return Vec3(v[0], v[1])
            ed = p.edges[0]
            if hasattr(ed, 'start'): return Vec3(ed.start[0], ed.start[1])
            if hasattr(ed, 'center'): return Vec3(ed.center[0], ed.center[1])
            cp = ed.control_points[0]; return Vec3(cp[0], cp[1])
        if t in ('SOLID', 'TRACE', '3DFACE'): return e.dxf.vtx0
        if t == 'SPLINE':
            p = (e.control_points or e.fit_points)[0]; return Vec3(p[0], p[1])
        if t == 'POLYLINE': return e.vertices[0].dxf.location
    except Exception:
        return None
    return None

SKIP_TYPES = {'TEXT', 'MTEXT', 'DIMENSION', 'ATTDEF', 'ATTRIB', 'LEADER', 'MULTILEADER', 'MLEADER', 'TOLERANCE', 'ACAD_TABLE', 'IMAGE', 'WIPEOUT', 'VIEWPORT', 'OLE2FRAME', 'POINT'}
EXC_LAYER = re.compile(r'^(TENANT-|FC-BHATCH|000 |ALAN$|DRAW$|PDF_FF-造型粗线|PDF_Text|LIFT_CODE|FF-Plants|FF-fur|FF-FURN|I-FURN|TEFRIS|MEBEL|家具|--CIHAZ|Defpoints|.*TEXT|.*YAZI|.*DIM)', re.I)

frames = []; rooms = []; polys = []; ents = []
for e in msp:
    t_ = e.dxftype(); L = e.dxf.layer
    if t_ == 'LWPOLYLINE':
        if L == '000 SHEET FRAME' and e.closed:
            p = [(q[0], q[1]) for q in e.get_points('xy')]; xs = [q[0] for q in p]; ys = [q[1] for q in p]
            frames.append((min(xs), min(ys), max(xs), max(ys)))
        elif e.closed and len(e) >= 3:
            try:
                has_b = any(abs(q[4]) > 1e-9 for q in e.get_points())
                pts = clean([(v.x, v.y) for v in ezpath.make_path(e).flattening(0.01)] if has_b else [(q[0], q[1]) for q in e.get_points('xy')])
                a = abs(area(pts))
                if a >= 1.5 and len(pts) >= 3: polys.append({'layer': L, 'kind': 'PL', 'area': a, 'pts': pts})
                # жирная замкнутая обводка зоны (контур арендатора на произвольном слое) — в подложку не идёт
                if a >= 20 and (e.dxf.get('const_width', 0) > 0.02 or any(q[2] > 0.02 or q[3] > 0.02 for q in e.get_points())): continue
            except Exception:
                pass
    elif t_ == 'HATCH' and (L.startswith('TENANT') or L.startswith('FC-BHATCH') or L in ('DRAW', 'ALAN', 'H')):
        try:
            for p in ezpath.from_hatch(e):
                pts = clean([(v.x, v.y) for v in p.flattening(0.01)])
                if len(pts) < 3: continue
                a = abs(area(pts))
                if a >= 1.5: polys.append({'layer': L, 'kind': 'H', 'area': a, 'pts': pts})
        except Exception:
            pass
    elif t_ == 'INSERT':
        at = {a.dxf.tag: a.dxf.text for a in e.attribs}
        if 'SHOPNO' in at or 'AREAGROSS' in at:
            rooms.append({'x': e.dxf.insert.x, 'y': e.dxf.insert.y, 'no': at.get('SHOPNO', '').strip(), 'area_txt': at.get('AREAGROSS', '').strip(),
                          'type': at.get('TYPE', '').strip(), 'status': at.get('STATUS', '').strip(), 'blayer': L})
            continue
    if t_ in SKIP_TYPES or EXC_LAYER.match(L): continue
    a = None
    if t_ == 'INSERT':
        try:
            for k, ve in enumerate(e.virtual_entities()):
                a = anchor(ve) if ve.dxftype() != 'INSERT' else None
                if a is not None or k > 40: break
        except Exception:
            a = None
        if a is None: a = anchor(e)
    else:
        a = anchor(e)
    if a is not None: ents.append((a.x, a.y, e))
frames = sorted(set(frames))
print('frames', len(frames), 'rooms', len(rooms), 'polys', len(polys), 'drawables', len(ents), flush=True)

class PlanFrontend(Frontend):
    def draw_text_entity(self, entity, properties): pass
    def draw_mtext_entity(self, entity, properties): pass

report = []
for fr in frames:
    x0, y0, x1, y1 = fr
    rs = [r for r in rooms if x0 <= r['x'] <= x1 and y0 <= r['y'] <= y1]
    if not rs: continue
    fl = collections.Counter()
    for r in rs:
        m = re.match(r'^(\d+)\.\d+$', r['no'])
        if m: fl[int(m.group(1))] += 1
    if not fl: continue
    floor = fl.most_common(1)[0][0]
    # --- polygons of this sheet, deduplicated (border + hatch повторяют друг друга) ---
    seen = {}; ps = []
    for p in polys:
        if not (x0 <= p['pts'][0][0] <= x1 and y0 <= p['pts'][0][1] <= y1) or p['area'] > 4000: continue
        c = centroid(p['pts']); k = (round(p['area'], 1), round(c[0], 0), round(c[1], 0))
        pr = 0 if p['layer'].startswith('TENANT-BORDER') else 1 if p['kind'] == 'PL' else 2
        if k not in seen or pr < seen[k][0]: seen[k] = (pr, p)
    ps = [v[1] for v in seen.values()]
    for p in ps: p['c'] = centroid(p['pts']); p['used'] = False
    # --- rooms: parse ---
    for r in rs:
        m = re.search(r'(\d+(?:[.,]\d+)?)', r['area_txt'].replace(' ', ''))
        r['area'] = float(m.group(1).replace(',', '.')) if m else None
        no = r['no']
        r['kind'] = 'unit' if re.match(r'^\d+\.\d+$', no) else ('tech' if no.upper().startswith('T') else 'corridor' if (r['type'].upper() == 'CORRIDOR' or not no) else 'other')
        r['poly'] = None; r['holes'] = []; r['note'] = ''
    # --- matching by area (unique, nearest first) ---
    pairs = []
    for ri, r in enumerate(rs):
        if not r['area']: continue
        for pi, p in enumerate(ps):
            d = abs(p['area'] - r['area'])
            if d <= 0.016:
                dist = 0 if pip(p['pts'], r['x'], r['y']) else ((p['c'][0] - r['x']) ** 2 + (p['c'][1] - r['y']) ** 2) ** .5
                pairs.append((dist, d, ri, pi))
    for dist, d, ri, pi in sorted(pairs):
        if rs[ri]['poly'] is None and not ps[pi]['used']:
            rs[ri]['poly'] = ps[pi]; ps[pi]['used'] = True
    # --- outer minus holes (полноэтажные помещения с вырезом ядра) ---
    for r in rs:
        if r['poly'] is not None or not r['area']: continue
        best = None
        for p in ps:
            if p['used'] or p['area'] <= r['area']: continue
            inner = [h for h in ps if h is not p and h['area'] < p['area'] and pip(p['pts'], h['c'][0], h['c'][1]) and all(pip(p['pts'], q[0], q[1]) for q in h['pts'][::max(1, len(h['pts']) // 6)])]
            for n in (1, 2, 3):
                for comb in itertools.combinations(inner, n):
                    if abs(p['area'] - sum(h['area'] for h in comb) - r['area']) <= 0.05:
                        best = (p, comb); break
                if best: break
            if best: break
        if best:
            r['poly'] = best[0]; best[0]['used'] = True; r['holes'] = [h['pts'] for h in best[1]]; r['note'] = 'outer-minus-holes'
    OUTL = lambda p: p['layer'].startswith('TENANT-') or p['layer'] in ('PDF_FF-造型粗线', 'DRAW')
    for r in rs:
        if r['poly'] is not None or r['kind'] != 'corridor' or not r['area']: continue
        best = None
        for p in ps:                                   # 1) одиночный контур с близкой площадью
            if p['used'] or len(p['pts']) <= 4 or not OUTL(p): continue
            d = abs(p['area'] - r['area'])
            if d < 25 and (best is None or d < best[0]): best = (d, p, ())
        if best is None:                               # 2) контур минус вырезы
            for p in ps:
                if p['used'] or len(p['pts']) <= 4 or not OUTL(p): continue
                inner = [h for h in ps if h is not p and h['area'] < p['area'] and pip(p['pts'], h['c'][0], h['c'][1])]
                for n in (1, 2):
                    for comb in itertools.combinations(inner, n):
                        d = abs(p['area'] - sum(h['area'] for h in comb) - r['area'])
                        if d < 25 and (best is None or d < best[0]): best = (d, p, comb)
        if best:
            r['poly'] = best[1]; best[1]['used'] = True; r['holes'] = [h['pts'] for h in best[2]]
            r['note'] = 'label %.2f != geometry %.2f' % (r['area'], best[1]['area'] - sum(h['area'] for h in best[2])) if best[0] > 0.05 else 'outer-minus-holes'
    # --- fallback: подпись не совпала с геометрией -> ближайший свободный контур, в который попадает подпись ---
    for r in rs:
        if r['poly'] is not None or r['kind'] != 'unit': continue
        cand = [p for p in ps if not p['used'] and p['layer'].startswith('TENANT-') and p['area'] > 5]
        cand.sort(key=lambda p: (0 if pip(p['pts'], r['x'], r['y']) else 1, (p['c'][0] - r['x']) ** 2 + (p['c'][1] - r['y']) ** 2))
        if cand and ((cand[0]['c'][0] - r['x']) ** 2 + (cand[0]['c'][1] - r['y']) ** 2) ** .5 < 12:
            r['poly'] = cand[0]; cand[0]['used'] = True; r['note'] = 'label %.2f != geometry %.2f' % (r['area'], cand[0]['area'])
    # --- plan region ---
    hh = y1 - y0
    top = [e for ax, ay, e in ents if x0 + 0.3 <= ax <= x1 - 0.3 and y0 <= ay <= y1]
    def walk(e, parent_layer, depth):
        t2 = e.dxftype()
        if t2 in SKIP_TYPES: return
        L2 = e.dxf.layer
        if L2 == '0' and parent_layer: L2 = parent_layer
        if EXC_LAYER.match(L2): return
        if t2 == 'INSERT' and depth < 8:
            try:
                for ve in e.virtual_entities(): yield from walk(ve, L2, depth + 1)
            except Exception:
                return
        else:
            yield e, L2
    ctx = RenderContext(doc); backend = svg.SVGBackend()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.BLACK, color_policy=config.ColorPolicy.COLOR)
    fe = PlanFrontend(ctx, backend, config=cfg); nerr = 0; lay = collections.Counter()
    xs = []; ys = []
    for te in top:
        for e, L2 in walk(te, None, 0):
            a = anchor(e)
            if a is None or not (x0 + 0.3 <= a.x <= x1 - 0.3 and y0 + 0.19 * hh <= a.y <= y1 - 0.3): continue
            try:
                if not NO_SVG: fe.draw_entities([e])
                lay[L2] += 1; xs.append(a.x); ys.append(a.y)
            except Exception:
                nerr += 1
    xs.sort(); ys.sort()
    lo = int(len(xs) * 0.001); hi = max(lo, len(xs) - 1 - lo)
    bx0, bx1, by0, by1 = xs[lo], xs[hi], ys[lo], ys[hi]
    for r in rs:
        if r['poly']:
            for q in r['poly']['pts']:
                bx0 = min(bx0, q[0]); bx1 = max(bx1, q[0]); by0 = min(by0, q[1]); by1 = max(by1, q[1])
    bx0 -= MARGIN; by0 -= MARGIN; bx1 += MARGIN; by1 += MARGIN
    bx0 = max(bx0, x0); bx1 = min(bx1, x1); by0 = max(by0, y0 + 0.17 * hh); by1 = min(by1, y1)
    page = layout.Page(0, 0, layout.Units.mm, margins=layout.Margins.all(0))
    s = ''
    if not NO_SVG:
        s = backend.get_string(page, settings=layout.Settings(scale=1, fit_page=False), render_box=BoundingBox2d([(bx0, by0), (bx1, by1)]))
        open(os.path.join(outdir, 'f%d.svg' % floor), 'w').write(s)
    def out_poly(pts): return [[round(q[0] - bx0, 3), round(by1 - q[1], 3)] for q in pts]
    data = {'floor': floor, 'bbox': [bx0, by0, bx1, by1], 'w_m': bx1 - bx0, 'h_m': by1 - by0, 'src': os.path.basename(src), 'rooms': []}
    print('=== floor %d  plan %.1f x %.1f m  entities %d  errors %d  svg %.1f MB' % (floor, bx1 - bx0, by1 - by0, sum(lay.values()), nerr, len(s) / 1e6))
    for r in sorted(rs, key=lambda r: (r['kind'], r['no'])):
        p = r['poly']
        geo = (p['area'] - sum(abs(area(h)) for h in r['holes'])) if p else None
        print('  %-8s %-9s %-9s label=%-9s geom=%-9s n=%-3s %s %s' % (r['kind'], r['no'], r['type'], r['area'], ('%.2f' % geo) if p else 'NO POLY', len(p['pts']) if p else '', (p['layer'][13:40] if p and p['layer'].startswith('TENANT') else (p['layer'][:20] if p else '')), r['note']))
        data['rooms'].append({'kind': r['kind'], 'no': r['no'], 'type': r['type'], 'status': r['status'], 'area_label': r['area'], 'area_geom': round(geo, 2) if p else None,
                              'poly': out_poly(p['pts']) if p else None, 'holes': [out_poly(h) for h in r['holes']], 'note': r['note'], 'layer': p['layer'] if p else ''})
    left = [p for p in ps if not p['used'] and p['layer'].startswith('TENANT-BORDER') and p['area'] > 3]
    for p in left: print('  UNLABELLED %s a=%.2f n=%d' % (p['layer'], p['area'], len(p['pts'])))
    data['layers'] = dict(lay.most_common(60))
    data['labels'] = [{'no': r['no'], 'type': r['type'], 'status': r['status'], 'area': r['area'], 'kind': r['kind'], 'x': round(r['x'] - bx0, 3), 'y': round(by1 - r['y'], 3)} for r in rs]
    data['cands'] = [{'layer': p['layer'], 'kind': p['kind'], 'area': round(p['area'], 3), 'pts': out_poly(p['pts'])} for p in ps if p['area'] < 2500 and (p['layer'].startswith('TENANT-') or p['layer'].startswith('FC-BHATCH') or p['layer'] in ('PDF_FF-造型粗线', 'DRAW', 'ALAN', 'H', '0'))]
    json.dump(data, open(os.path.join(outdir, 'f%d.json' % floor), 'w'))
    sys.stdout.flush()
