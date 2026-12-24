"""Blinded review of the results in the browser, on this computer only. See RULES.md.

axonproof review FOLDER                      check the lines of 120 random fibres, the doubtful axons and 3 random squares per nerve
axonproof review FOLDER --trace NAME NAME    also trace 30 fibres per named image, without seeing the pipeline's outlines
axonproof report FOLDER                      write the report and the corrected results (shows the real names, so do this last)
"""
import argparse, csv, datetime, functools, hashlib, json, os, random, re, shutil, sys, threading, webbrowser, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
from roifile import ImagejRoi
from scipy import ndimage as ndi
from skimage import draw, io, measure
from nerve import COLOURS, HERE, SAME, VERSION, listing, picture, places, read_rois

BASE = HERE; TOP, RES, OUT = places(BASE)
SIZES, TILE = ((0, 2), (2, 4), (4, 99)), 205  # um classes; review square in px (about 44 um)
PER_SIZE, PAGE, SQUARES = 40, 24, 3  # fibres to check per class, pictures per page, squares per nerve; the same for every nerve
FIELDS = ['time', 'reviewer', 'version', 'measurement', 'nerve', 'action', 'target', 'x', 'y', 'inner', 'outer']
ACTIONS = {'remove', 'keep', 'bad_outline', 'good_outline', 'add', 'unadd', 'lines', 'script_lines', 'approve_page', 'reopen_page',
           'approve_nerve', 'reopen_nerve', 'open_page', 'trace', 'skip_trace'}
FAST, BREAK = .5, 600  # under half a second per fibre is not a check; a longer pause than 10 minutes was a break
SKIP = {'blurry', 'cut or folded', 'not a fibre'}


def use(base):
    """Work on this study folder."""
    global BASE, TOP, RES, OUT
    BASE = base; TOP, RES, OUT = places(base)


def named(who):
    """A person's name as it is used in the file name of the decisions."""
    who = ' '.join(str(who).split()) or 'No name'
    if len(who) > 40 or re.search(r'[^\w .\'-]', who) or who[0] == '.': raise ValueError('A name can have letters, numbers and spaces, 40 at most')
    return who


def measurement(path):
    with open(path, 'rb') as h: return hashlib.sha256(h.read()).hexdigest()[:12]  # decisions belong to one measurement


def chosen(rows):
    """Which images are reviewed: name -> yes or no. Blurry and overexposed ones are not, and of images that share fibres only the best one
    is. What a person chose instead is kept in review/left_out.json."""
    path = os.path.join(OUT, 'left_out.json'); own = {}; yes = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as h: own = json.load(h)
    shares = lambda r, n: re.search(r'(^|; )' + re.escape(n) + r' \(\d+% of', r.get('shares_fibres_with', ''))
    for r in sorted(rows, key=lambda r: -int(r.get('normal') or 0)):
        n = r['image']; good = 'do not use' not in r.get('warning', '') and not any(shares(r, k) for k, v in yes.items() if v)
        yes[n] = own.get(n, good)
    return yes


def rows_of(path):
    with open(path, newline='', encoding='utf-8-sig') as h: return list(csv.DictReader(h))


def write(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', newline='', encoding='utf-8') as h: w = csv.DictWriter(h, rows[0]); w.writeheader(); w.writerows(rows)
    os.replace(path + '.tmp', path)


def ring(m, at):
    c = max(measure.find_contours(np.pad(m, 1).astype(float), .5), key=len) - 1 + at
    return [[round(float(x) + .5, 2), round(float(y) + .5, 2)] for y, x in c[:-1]]  # x, y with pixel corners at whole numbers


def area(c): c = np.asarray(c, float); return abs(np.dot(c[:, 0], np.roll(c[:, 1], 1)) - np.dot(c[:, 1], np.roll(c[:, 0], 1))) / 2


def g_of(inner, outer, shape):
    """g-ratio of two outlines, counted in pixels like the pipeline does."""
    m = [len(draw.polygon(*(np.asarray(c, float)[:, ::-1] - .5).T, shape)[0]) for c in (inner, outer)]; return float(np.sqrt(m[0] / max(m[1], 1)))


def on_fibre(c, x, y):
    """True if a mark lies in a fibre or on its line. The centre of a missed axon is never that close to a neighbour."""
    c = np.asarray(c, float); return bool(measure.points_in_poly([[x, y]], c)[0]) or np.hypot(*(c - [x, y]).T).min() < 2.5


class Nerve:
    """One measured image. The browser only ever sees its code."""
    def __init__(self, name, code, px):
        self.name, self.code, self.px = name, code, px
        self.file = lambda s: os.path.join(RES, name, name + s)
        self.id = measurement(self.file('_fibres.csv'))
        self.rows = {r['id']: r for r in rows_of(self.file('_fibres.csv'))}
        self.region = io.imread(self.file('_region.png')) > 0; self.h, self.w = self.region.shape
        with open(self.file('_doubtful.json'), encoding='utf-8') as h: self.doubt = json.load(h)
        self.theirs = {f'm{i}': d for i, d in enumerate(self.doubt['theirs'])}
        rng = random.Random(self.id); self.sample = []  # the same fibres and squares for every reviewer of this measurement
        for lo, hi in SIZES:
            c = [i for i, r in self.rows.items() if r['status'] in ('normal', 'check') and lo <= float(r['axon_diameter_um']) < hi]; self.sample += rng.sample(c, min(PER_SIZE, len(c)))
        size = lambda i: float(self.rows[i]['fibre_diameter_um']) if i in self.rows else 2 * np.sqrt(area(self.theirs[i]['inner']) / np.pi) * self.px
        boxes = [[x, y, min(TILE, self.w - x), min(TILE, self.h - y)] for y in range(0, self.h, TILE) for x in range(0, self.w, TILE)]
        full = [b for b in boxes if b[2] > TILE / 2 < b[3] and self.region[b[1]:b[1] + b[3], b[0]:b[0] + b[2]].mean() > .6] or boxes
        self.pages = []
        split = [i for i, r in self.rows.items() if ('split myelin' in r.get('why', '') or 'narrow middle' in r.get('why', '')) and r['status'] == 'check' and i not in self.sample]
        for kind, ids in (('lines', self.sample), ('split', split), ('doubt', [str(i) for i in self.doubt['ours']] + list(self.theirs))):
            ids = sorted(ids, key=size); self.pages += [dict(kind=kind, items=ids[k:k + PAGE]) for k in range(0, len(ids), PAGE)]  # similar sizes together, so they share one scale
        self.pages += [dict(kind='square', box=b) for b in rng.sample(full, min(SQUARES, len(full)))]

    def polygons(self):
        out = {}
        for part, s in (('inner', '_axons.zip'), ('outer', '_outer.zip'), ('other', '_other.zip')):
            if part == 'other' and not zipfile.ZipFile(self.file(s)).namelist(): continue
            r = ImagejRoi.fromfile(self.file(s))
            for q in r if isinstance(r, list) else [r]: out.setdefault(str(int(q.name)), {})[part] = np.asarray(q.coordinates(), float).round(2).tolist()
        return {i: o for i, o in out.items() if i in self.rows and 'inner' in o and 'outer' in o}

    def outlines(self):
        lab = measure.label(self.region)
        edge = [ring(self.region[s] & (lab[s] == i), [s[0].start, s[1].start]) for i, s in enumerate(ndi.find_objects(lab), 1)]
        axons = [dict(id=i, x=float(self.rows[i]['x']) + .5, y=float(self.rows[i]['y']) + .5, **o) for i, o in self.polygons().items()]
        return dict(axons=axons + [dict(id=i, **d) for i, d in self.theirs.items()], edge=edge, pages=self.pages)

    def fibres(self):
        """30 fibres to trace, 10 per axon size, random but always the same ones."""
        core = ndi.binary_erosion(read_rois(self.file('_axons.zip'), (self.h, self.w)) > 0)
        good = [r for r in self.rows.values() if r['status'] == 'normal' and core[int(r['y']), int(r['x'])]]; rng = random.Random(1); pick = []
        for lo, hi in SIZES:
            c = [r for r in good if lo <= float(r['axon_diameter_um']) < hi]; pick += rng.sample(c, min(10, len(c)))
        return [[int(r['x']) + .5, int(r['y']) + .5] for r in pick]


class Study:
    def __init__(self, who, trace=(), tell=None):
        self.outlines = functools.lru_cache(3)(lambda code: self.nerves[code].outlines())  # a few nerves in memory, however many there are
        self.who, self.lock, self.home = who, threading.Lock(), ''; os.makedirs(OUT, exist_ok=True)
        if not os.path.exists(os.path.join(RES, 'summary.csv')): sys.exit('Nothing measured yet. Measure the images first')
        rows = rows_of(os.path.join(RES, 'summary.csv')); yes = chosen(rows); self.left_out = [n for n, y in yes.items() if not y]; rows = [r for r in rows if yes[r['image']]]
        if not rows: sys.exit('No usable image to review')
        old = [r['image'] for r in rows if r.get('version') not in SAME or not os.path.exists(os.path.join(RES, r['image'], r['image'] + '_doubtful.json'))]
        if old: sys.exit('Measured with an older version. Measure again: ' + ', '.join(old))
        path = os.path.join(OUT, 'key_do_not_open.json'); key = {'codes': {}, 'trace': {}}
        if os.path.exists(path):
            with open(path, encoding='utf-8') as h: key = json.load(h)
        new = [r['image'] for r in rows if r['image'] not in key['codes']]; random.SystemRandom().shuffle(new)
        for n in new: key['codes'][n] = f"Nerve {len(key['codes']) + 1:02d}"
        self.nerves = {}
        for k, r in enumerate(rows, 1):
            if tell: tell(k, len(rows))
            c = key['codes'][r['image']]; self.nerves[c] = Nerve(r['image'], c, float(r['pixel_um']))
        unknown = set(trace) - set(key['codes'])
        if unknown: sys.exit('No results for ' + ', '.join(sorted(unknown)))
        for n in trace:  # the places are fixed once, so every reviewer and later version traces the same fibres
            if n not in key['trace']: key['trace'][n] = self.nerves[key['codes'][n]].fibres()
        with open(path + '.tmp', 'w', encoding='utf-8') as h: json.dump(key, h, indent=1)
        os.replace(path + '.tmp', path)
        self.targets = {f"{c}/{i}": (c, x, y) for c, n in self.nerves.items() for i, (x, y) in enumerate(key['trace'].get(n.name, []), 1)}
        self.path = os.path.join(OUT, f'decisions_{who}.csv')
        self.log = rows_of(self.path) if os.path.exists(self.path) else []

    def state(self, code):
        """Replay the log. Decisions made on an older measurement of the image stay in the file but do not count."""
        s = dict(removed=set(), bad=set(), added={}, lines={}, done=set(), approved=False); n = self.nerves[code]
        for e in self.log:
            if e['nerve'] != code or e['measurement'] != n.id: continue
            a, t = e['action'], e['target']
            if a == 'remove': s['removed'].add(t)
            elif a == 'keep': s['removed'].discard(t)
            elif a == 'bad_outline': s['bad'].add(t)
            elif a == 'good_outline': s['bad'].discard(t)
            elif a == 'add': s['added'][t] = [float(e['x']), float(e['y'])]
            elif a == 'unadd': s['added'].pop(t, None)
            elif a == 'lines': s['lines'][t] = dict(inner=json.loads(e['inner']), outer=json.loads(e['outer']))
            elif a == 'script_lines': s['lines'].pop(t, None)
            elif a == 'approve_page': s['done'].add(int(t))
            elif a == 'reopen_page': s['done'].discard(int(t))
            elif a in ('approve_nerve', 'reopen_nerve'): s['approved'] = a == 'approve_nerve'
        return s

    def seconds(self, code):
        """Time spent on each page, from opening it to the next page. Pages approved before AxonProof 1.6 have no time."""
        n, spent, page, since = self.nerves[code], {}, None, None
        for e in self.log:
            if e['action'] not in ('open_page', 'approve_page', 'approve_nerve'): continue
            now = datetime.datetime.fromisoformat(e['time'])
            if page is not None: spent[page] = spent.get(page, 0) + min((now - since).total_seconds(), BREAK)
            page = int(e['target']) if e['action'] == 'open_page' and e['nerve'] == code and e['measurement'] == n.id else None; since = now
        return spent

    def traces(self):
        return {e['target']: e for e in self.log if e['action'] in ('trace', 'skip_trace') and e['target'] in self.targets}

    def save(self, d):
        a, code, t = d.get('action'), d.get('nerve'), str(d.get('target', '')); e = dict.fromkeys(FIELDS, '')
        if a not in ACTIONS or code not in self.nerves: raise ValueError('unknown action or nerve')
        n = self.nerves[code]
        if a in ('remove', 'keep', 'bad_outline', 'good_outline', 'lines', 'script_lines') and t not in n.rows: raise ValueError('unknown axon')
        if a in ('approve_page', 'reopen_page', 'open_page') and not (t.isdigit() and int(t) < len(n.pages)): raise ValueError('unknown page')
        if a == 'approve_nerve' and len(self.state(code)['done']) < len(n.pages): raise ValueError('Some pages of this nerve are not approved yet')
        if a in ('add', 'unadd') and not (t in n.theirs or re.fullmatch(r'n\d{1,6}', t)): raise ValueError('unknown mark')
        if a == 'add':
            x, y = float(d['x']), float(d['y'])
            if not (0 <= x < n.w and 0 <= y < n.h and n.region[int(y), int(x)]): raise ValueError('That is outside the nerve edge, so it does not count')
            s = self.state(code)
            if any(q['id'] in n.rows and q['id'] not in s['removed'] and np.hypot(q['x'] - x, q['y'] - y) < 150 and on_fibre(s['lines'].get(q['id'], q)['outer'], x, y) for q in self.outlines(code)['axons']): raise ValueError('That belongs to a fibre that is already counted')
            e.update(x=round(x, 2), y=round(y, 2))
        if a in ('trace', 'skip_trace') and (t not in self.targets or self.targets[t][0] != code): raise ValueError('unknown fibre')
        if a == 'skip_trace':
            if d.get('reason') not in SKIP: raise ValueError('unknown reason')
            e['inner'] = d['reason']
        if a in ('trace', 'lines'):
            i, o = (np.asarray(d[k], float) for k in ('inner', 'outer'))
            if any(c.ndim != 2 or c.shape[1] != 2 or not 3 <= len(c) <= 5000 or not np.isfinite(c).all() for c in (i, o)): raise ValueError('The outline is not complete')
            if a == 'trace' and not measure.points_in_poly([self.targets[t][1:]], i)[0]: raise ValueError('The inner line has to go around the dot')
            if a == 'lines' and not measure.points_in_poly([[float(n.rows[t]['x']) + .5, float(n.rows[t]['y']) + .5]], o)[0]: raise ValueError('The outer line has left this fibre')
            if area(o) <= area(i) or measure.points_in_poly(i, o).mean() < .9: raise ValueError('The outer line has to go around the inner line')
            e.update(inner=json.dumps(i.round(2).tolist()), outer=json.dumps(o.round(2).tolist()))
        e.update(time=datetime.datetime.now().astimezone().isoformat(timespec='seconds'), reviewer=self.who, version=VERSION, measurement=n.id, nerve=code, action=a, target=t)
        with self.lock:  # one line per decision, never rewritten
            fresh = not os.path.exists(self.path)
            with open(self.path, 'a', newline='', encoding='utf-8') as h:
                w = csv.DictWriter(h, FIELDS)
                if fresh: w.writeheader()
                w.writerow(e); h.flush(); os.fsync(h.fileno())
            self.log.append({k: str(v) for k, v in e.items()})

    def overview(self):
        order = list(self.targets); random.Random(self.who).shuffle(order); done = self.traces()  # nerves mixed, so the genotype is harder to guess
        return dict(reviewer=self.who, home=self.home, nerves=[dict(code=c, w=n.w, h=n.h, px=n.px, pages=len(n.pages), done=sorted(s['done']), approved=s['approved']) for c, n in sorted(self.nerves.items()) for s in [self.state(c)]],
                    fibres=[dict(target=t, nerve=self.targets[t][0], x=self.targets[t][1], y=self.targets[t][2], done=t in done) for t in order])


# ---------------------------------------------------------------- the local page
class Local(BaseHTTPRequestHandler):
    """Answers this computer only."""
    def log_message(self, *a): pass

    def send(self, body, kind='application/json', code=200):
        if not isinstance(body, bytes): body = json.dumps(body).encode()
        self.send_response(code); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body)

    def mine(self):  # other websites open in the browser must not reach this page
        ok = self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')
        if not ok: self.send({'error': 'not allowed'}, code=403)
        return ok

    def asked(self, path):
        """The body of a request from our own page. Another website cannot send this content type."""
        if not self.mine(): return
        size = int(self.headers.get('Content-Length') or 0)
        if self.path != path or self.headers.get('Content-Type') != 'application/json' or size > 2_000_000: self.send({'error': 'not allowed'}, code=403); return
        return self.rfile.read(size)


def serve(study, port=0):
    with open(os.path.join(HERE, 'review.html'), 'rb') as h: page = h.read()

    class Handler(Local):
        def do_GET(self):
            if not self.mine(): return
            kind, _, code = self.path.strip('/').partition('/'); n = study.nerves.get(code.replace('%20', ' '))
            if self.path == '/': self.send(page, 'text/html; charset=utf-8')
            elif self.path == '/overview': self.send(study.overview())
            elif kind == 'image' and n:
                with open(n.file('.png'), 'rb') as h: self.send(h.read(), 'image/png')
            elif kind == 'outlines' and n:
                s = study.state(n.code); self.send(dict(study.outlines(n.code), removed=sorted(s['removed']), bad=sorted(s['bad']), added=s['added'], lines=s['lines'], done=sorted(s['done']), approved=s['approved']))
            else: self.send({'error': 'not found'}, code=404)

        def do_POST(self):
            d = self.asked('/save')
            if d is None: return
            try: study.save(json.loads(d)); self.send({'ok': True})
            except (ValueError, KeyError, TypeError) as e: self.send({'error': str(e)}, code=400)
            except OSError as e: self.send({'error': f'Not saved, {e.strerror}'}, code=500)
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


# ---------------------------------------------------------------- report
def summarise(n, st, who, stale, spent):
    """One nerve before and after the review. The random sample says how far off the script is; other fixes are only listed."""
    script, polys = len(n.rows), n.polygons(); gone, bad, fixed = st['removed'], st['bad'], st['lines']; done = st['approved']
    change = {i: g_of(polys[i]['inner'], polys[i]['outer'], (n.h, n.w)) - g_of(l['inner'], l['outer'], (n.h, n.w)) for i, l in fixed.items()}  # script minus person
    normal = {i: r for i, r in n.rows.items() if r['status'] == 'normal'}; diam = lambda i: float(n.rows[i]['axon_diameter_um'])
    out = dict(image=n.name, nerve=n.code, reviewer=who, approved='yes' if done else 'no', pages_done=len(st['done']), pages=len(n.pages),
               split_myelin=sum('split myelin' in r.get('why', '') for r in n.rows.values()), joined=sum('narrow middle' in r.get('why', '') for r in n.rows.values()), script_axons=script, removed=len(gone), added=len(st['added']), reviewed_axons=script - len(gone) + len(st['added']))
    # axons both models missed, or both got wrong, seen in the random squares and carried over to the whole nerve
    ours = set(map(str, n.doubt['ours'])); base = [[float(r['x']), float(r['y'])] for i, r in n.rows.items() if not (i in gone and i in ours)] + [q for i, q in st['added'].items() if i[0] == 'm']
    true = [[float(r['x']), float(r['y'])] for i, r in n.rows.items() if i not in gone] + list(st['added'].values())
    boxes = [p['box'] for p in n.pages if p['kind'] == 'square']; count = lambda pts: sum(any(x <= u < x + w and y <= v < y + h for x, y, w, h in boxes) for u, v in pts)
    seen, real = count(base), count(true); total = len(base) * real / seen if seen else len(true)
    out.update(axons_in_squares=real, script_in_squares=seen, estimated_axons=round(total) if done else '',
               estimated_axons_per_mm2=round(total / (n.region.sum() * n.px ** 2 / 1e6)) if done else '')
    sample = [i for i in n.sample if i not in gone]
    out.update(fibres_checked=len(n.sample), lines_fixed=sum(i in fixed for i in sample), left_out=sum(i in bad for i in sample), not_axons=len(n.sample) - len(sample),
               extra_lines_fixed=sum(i not in n.sample for i in fixed))
    for k, (lo, hi) in zip(('under2', '2to4', 'over4'), SIZES):
        g = [float(r['g_ratio']) for i, r in normal.items() if lo <= diam(i) < hi]; err = [change.get(i, 0.) for i in sample if i in normal and i not in bad and lo <= diam(i) < hi]
        own = [float(n.rows[i]['g_ratio']) - change.get(i, 0.) for i in sample if i not in bad and lo <= diam(i) < hi]; show = done and g and err
        out.update({f'script_median_g_{k}um': round(float(np.median(g)), 3) if g else '', f'script_error_{k}um': round(float(np.mean(err)), 3) if show else '',
                    f'corrected_median_g_{k}um': round(float(np.median(g) - np.mean(err)), 3) if show else '', f'checked_median_g_{k}um': round(float(np.median(own)), 3) if done and own else ''})
    time = [(spent[i], FAST * len(p.get('items', '1' * 6))) for i, p in enumerate(n.pages) if i in st['done'] and i in spent]; fast = sum(t < least for t, least in time)  # a square needs at least 3 s
    note = 'measured again since the review, check it again' if stale and not done else 'reviewed too fast, do not use script_error' if fast > .25 * len(time) else ''
    out.update(median_seconds_per_page=round(float(np.median([t for t, _ in time]))) if time else '', pages_too_fast=fast if time else '', note=note, measurement=n.id, version=VERSION)
    if done: approved(n, st, who, polys, change)
    return out


def approved(n, st, who, polys, change):
    """The outlines after the review, for Fiji and for training: the script's lines, with yours where you fixed them."""
    d = os.path.join(OUT, 'approved', n.name); os.makedirs(d, exist_ok=True); rows = []; f = lambda s: os.path.join(d, f'{n.name}_{who}{s}')
    with zipfile.ZipFile(f('_axons.zip'), 'w', zipfile.ZIP_DEFLATED) as a, zipfile.ZipFile(f('_outer.zip'), 'w', zipfile.ZIP_DEFLATED) as o:
        for i, r in n.rows.items():
            if i in st['removed']: continue
            l = st['lines'].get(i, polys[i])
            for z, c in ((a, l['inner']), (o, l['outer'])): z.writestr(f'{int(i):04d}.roi', ImagejRoi.frompoints(np.asarray(c, float), name=f'{int(i):04d}').tobytes())
            rows.append(dict(id=i, x=r['x'], y=r['y'], axon_diameter_um=round(float(2 * np.sqrt(area(l['inner']) / np.pi) * n.px), 3) if i in st['lines'] else r['axon_diameter_um'],
                             g_ratio=round(float(r['g_ratio']) - change.get(i, 0.), 3), script_g_ratio=r['g_ratio'], script_status=r['status'],
                             lines='person' if i in st['lines'] else 'script', left_out='yes' if i in st['bad'] else 'no', in_random_sample='yes' if i in n.sample else 'no'))
    for i, (x, y) in st['added'].items(): rows.append(dict(dict.fromkeys(rows[0], ''), id=i, x=x, y=y, lines='none, count only', in_random_sample='no'))
    write(f('_fibres.csv'), rows)


# ---------------------------------------------------------------- results
SIZE = {'g_ratio_under2um': 'under2um', 'g_ratio_2to4um': '2to4um', 'g_ratio_over4um': 'over4um'}
VALUES = ('axons_per_image', 'axons_per_mm2', 'axon_diameter_um', 'g_ratio', *SIZE)


def mice():
    """The mouse, genotype and age a person typed for an image, from mice.csv next to the results."""
    path = os.path.join(TOP, 'mice.csv')
    return {r['image']: r for r in rows_of(path)} if os.path.exists(path) else {}


def about():
    """Mouse, genotype and age of every image: what a person typed, otherwise what the folders say, as in WT/Mouse 3/001.tif."""
    typed = mice(); out = {}; _, files, names = listing(BASE)
    for f, n in zip(files, names):
        inside = f.split(os.sep)[:-1]; mouse = [m[1] for d in inside if (m := re.fullmatch(r'mouse[ _#-]*(.+)', d, re.I))]
        out[n] = {k: typed[n].get(k) or '' for k in ('mouse', 'genotype', 'age')} if n in typed else dict(mouse=mouse[0] if mouse else '', genotype=inside[0] if inside and not re.match('mouse|batch', inside[0], re.I) else '', age='')
    return out


def checked():
    """The finished reviews of the measurement in use, per image. A review that was too fast does not count."""
    path = os.path.join(OUT, 'report.csv'); out = {}
    for r in rows_of(path) if os.path.exists(path) else []:
        f = os.path.join(RES, r['image'], r['image'] + '_fibres.csv')
        if r['approved'] == 'yes' and 'too fast' not in r['note'] and os.path.exists(f) and r.get('measurement') == measurement(f): out.setdefault(r['image'], []).append(r)
    return out


mean = lambda v: round(float(np.mean(v)), 3) if (v := [float(x) for x in v if x != '']) else ''
sd = lambda v: round(float(np.std(v, ddof=1)), 3) if len(v := [float(x) for x in v if x != '']) > 1 else ''


def numbers(r, reviews):
    """The values of one image, r is its row in the summary. After a review they are the script's with its error taken away."""
    out = dict(axons_per_image=r['axons'], axons_per_mm2=r['axons_per_mm2'], axon_diameter_um=r['median_axon_um'], g_ratio=r['median_g'], **{k: r['median_g_' + s] for k, s in SIZE.items()})
    if not reviews: return out
    all_ = lambda k: mean([v[k] for v in reviews]); out.update(axons_per_image=all_('estimated_axons'), axons_per_mm2=all_('estimated_axons_per_mm2'))
    for k, s in SIZE.items(): out[k] = all_('corrected_median_g_' + s) or out[k]
    n = [int(r['n_' + s] or 0) for s in SIZE.values()]
    if out['g_ratio'] != '' and sum(n): out['g_ratio'] = round(float(out['g_ratio']) - sum(k * (all_('script_error_' + s) or 0) for k, s in zip(n, SIZE.values())) / sum(n), 3)
    return out


def axons_of(name, reviews):
    """One row per axon of an image, with a person's lines where there are any. With several reviewers, the first one by name."""
    out = []
    for r in rows_of(os.path.join(OUT, 'approved', name, f"{name}_{reviews[0]['reviewer']}_fibres.csv") if reviews else os.path.join(RES, name, name + '_fibres.csv')):
        d, g, who = r['axon_diameter_um'], r['g_ratio'], r.get('lines', 'script'); D = float(d) / float(g) if g else ''
        good = bool(g) and r.get('left_out') != 'yes' and (who == 'person' or r.get('script_status', r.get('status')) == 'normal')
        out.append(dict(axon=r['id'], x=r['x'], y=r['y'], axon_diameter_um=d, fibre_diameter_um=round(D, 3) if g else '', myelin_thickness_um=round((D - float(d)) / 2, 3) if g else '', g_ratio=g,
                        in_g_ratio='yes' if good else 'no', lines={'script': 'computer'}.get(who, who)))
    return out


def tables():
    """Combined: one table per level, from every axon up to the mouse, which is the sample."""
    rows = rows_of(os.path.join(RES, 'summary.csv')); use_, who, seen = chosen(rows), about(), checked(); every, single, animals, groups = [], [], {}, {}
    for r in rows:
        n = r['image']; a = who.get(n) or dict(mouse='', genotype='', age=''); used = 'yes' if use_[n] else 'no'; v = seen.get(n)
        s = dict(image=n, **a, used=used, values='corrected' if v else 'computer', **numbers(r, v), note='; '.join(filter(None, (r['warning'], r.get('shares_fibres_with') and 'same area as ' + r['shares_fibres_with']))))
        every.append(s); single += [dict(image=n, **a, used=used, **x) for x in axons_of(n, v)]
        if use_[n]: animals.setdefault((a['mouse'] or n, a['genotype'], a['age']), []).append(s)
    per = [dict(mouse=m, genotype=g, age=t, images=len(v), values=v[0]['values'] if len({s['values'] for s in v}) == 1 else 'partly corrected', **{k: mean([s[k] for s in v]) for k in VALUES},
                note='' if v[0]['mouse'] else 'no mouse number, counted as its own mouse') for (m, g, t), v in sorted(animals.items(), key=lambda q: (q[0][1], q[0][2], q[0][0]))]
    for p in per: groups.setdefault((p['genotype'], p['age']), []).append(p)
    group = [dict(genotype=g, age=t, mice=len(v), **{f'{w}_{k}': f([p[k] for p in v]) for k in VALUES for w, f in (('mean', mean), ('sd', sd))}) for (g, t), v in groups.items()]
    for f, q in (('all_samples.csv', every), ('per_mouse.csv', per), ('per_group.csv', group), (os.path.join('For graphs', 'all_axons.csv'), single)):
        f = os.path.join(TOP, 'Combined', f)
        if q: write(f, q)
        elif os.path.exists(f): os.remove(f)
    return per


def sample(name, reviews):
    """Samples/NAME: everything about one image, with the lines that count now."""
    old, d = os.path.join(RES, name, name), os.path.join(TOP, 'Samples', name); new = os.path.join(d, name); os.makedirs(d, exist_ok=True)
    src = os.path.join(OUT, 'approved', name, f"{name}_{reviews[0]['reviewer']}") if reviews else old; rows = axons_of(name, reviews); write(new + '_axons.csv', rows)
    inside = lambda f: [(i.filename, i.CRC) for i in zipfile.ZipFile(f).infolist()] if os.path.exists(f) else None; pairs = [(src + a, new + b) for a, b in (('_axons.zip', '_inner_lines.zip'), ('_outer.zip', '_outer_lines.zip'))]
    if all(inside(a) == inside(b) for a, b in pairs): return  # drawn before, and a whole nerve takes a while
    img = io.imread(old + '.png'); inner, outer = (read_rois(a, img.shape, named=True) for a, _ in pairs); ax = inner > 0
    for k, m in (('axon', ax * 255), ('myelin', ((outer > 0) & ~ax) * 255), ('axonmyelin', np.where(ax, 255, (outer > 0) * 127))): io.imsave(f'{new}_{k}.png', m.astype(np.uint8), check_contrast=False)
    if not reviews and os.path.exists(old + '_overlay.png'): shutil.copy(old + '_overlay.png', new + '_lines.png')
    else:
        col = np.zeros((inner.max() + 1, 3), np.uint8); col[1:] = COLOURS['check']
        for r in rows:
            if r['in_g_ratio'] == 'yes': col[int(r['axon'])] = COLOURS['normal']
        io.imsave(new + '_lines.png', picture(img, inner, outer, io.imread(old + '_region.png') > 0, col), check_contrast=False)
    for a, b in pairs: shutil.copy(a, b)  # last, they say that the rest is done


def results(tell=None):
    """Combined and Samples, from the measurements and the last report. Returns the rows per mouse."""
    per, seen = tables(), checked(); names = [r['image'] for r in rows_of(os.path.join(RES, 'summary.csv'))]
    for k, n in enumerate(names, 1):
        if tell: tell(k, len(names))
        sample(n, seen.get(n))
    return per


def report():
    files = sorted(f[10:-4] for f in os.listdir(OUT) if re.fullmatch(r'decisions_.+\.csv', f)) if os.path.isdir(OUT) else []
    if not files: sys.exit('No decisions yet. Review a nerve first')
    counts, traced = [], []; same = {r['image']: r.get('shares_fibres_with', '') for r in rows_of(os.path.join(RES, 'summary.csv'))}
    for who in files:
        s = Study(who)
        for code, n in sorted(s.nerves.items(), key=lambda v: v[1].name):
            st = s.state(code); stale = any(e['nerve'] == code and e['measurement'] != n.id and 'trace' not in e['action'] and e['action'] != 'open_page' for e in s.log)
            if not st['done'] and not stale: continue
            counts.append(dict(summarise(n, st, who, stale, s.seconds(code)), shares_fibres_with=same[n.name]))
        for t, e in s.traces().items():
            code, x, y = s.targets[t]; n = s.nerves[code]; base = dict(image=n.name, nerve=code, reviewer=who, fibre=t.split('/')[1])
            if e['action'] == 'skip_trace': traced.append(dict(base, hand_axon_um='', auto_axon_um='', hand_g='', auto_g='', difference='', note='skipped, ' + e['inner'])); continue
            i, o = area(json.loads(e['inner'])), area(json.loads(e['outer']))
            lab = read_rois(n.file('_axons.zip'), (n.h, n.w))[int(y), int(x)]; near = min(n.rows.values(), key=lambda r: np.hypot(float(r['x']) - x, float(r['y']) - y))
            g = round(float(np.sqrt(i / o)), 3); auto = float(near['g_ratio']) if lab else ''
            traced.append(dict(base, hand_axon_um=round(float(2 * np.sqrt(i / np.pi) * n.px), 3), auto_axon_um=float(near['axon_diameter_um']) if lab else '', hand_g=g, auto_g=auto,
                               difference=round(auto - g, 3) if lab else '', note='' if lab else 'the pipeline has no axon here'))
    if counts:
        write(os.path.join(OUT, 'report.csv'), counts); print('saved ' + os.path.join(OUT, 'report.csv'))
        for r in counts:
            print(f"{r['image']} ({r['reviewer']}): " + (f"{r['script_axons']} axons by the script, {r['reviewed_axons']} after your check, about {r['estimated_axons']} in the whole nerve; "
                  f"{r['lines_fixed']} of {r['fibres_checked']} fibres fixed, g-ratio of the script off by {r['script_error_under2um']} / {r['script_error_2to4um']} / {r['script_error_over4um']}"
                  if r['approved'] == 'yes' else f"not finished, {r['pages_done']} of {r['pages']} pages") + (f"  <-- {r['note']}" if r['note'] else ''))
            if r['shares_fibres_with']: print(f"    SAME AREA as {r['shares_fibres_with']}, do not count them as separate samples")
    if traced:
        write(os.path.join(OUT, 'traced_fibres.csv'), traced); print('saved ' + os.path.join(OUT, 'traced_fibres.csv'))
        for key in sorted({(r['image'], r['reviewer']) for r in traced}):
            q = [r for r in traced if (r['image'], r['reviewer']) == key and r['difference'] != '']; d = np.array([r['difference'] for r in q])
            if len(d) < 2: continue
            ci = 1.96 * d.std(ddof=1) / np.sqrt(len(d))
            print(f'{key[0]} ({key[1]}): g-ratio, pipeline minus hand {d.mean():+.3f} (95% CI {d.mean() - ci:+.3f} to {d.mean() + ci:+.3f}), n = {len(d)} fibres')
            for lo, hi in SIZES:
                v = [r['difference'] for r in q if lo <= r['hand_axon_um'] < hi]
                if v: print(f"    axons {f'{lo} to {hi}' if hi < 99 else f'over {lo}'} um: {np.mean(v):+.3f} (n = {len(v)})")
    return counts, traced


def test():
    """Drawn results, a real local server and one reviewer who does a bit of everything."""
    import contextlib, io as text, tempfile, urllib.error, urllib.request
    from skimage import draw
    from nerve import write_rois
    global BASE, TOP, RES, OUT
    with tempfile.TemporaryDirectory() as d:
        BASE = TOP = d; RES, OUT = os.path.join(d, 'results'), os.path.join(d, 'review'); os.makedirs(os.path.join(RES, 'secret_WT'))
        f = os.path.join(RES, 'secret_WT', 'secret_WT'); a, o = np.zeros((300, 300), int), np.zeros((300, 300), int); rows = []
        for i, (y, x) in enumerate([(y, x) for y in range(30, 280, 40) for x in range(30, 280, 40)], 1):
            o[draw.disk((y + .5, x + .5), 12)] = i; a[draw.disk((y + .5, x + .5), 6)] = i
            rows.append(dict(id=i, x=x, y=y, status='normal', axon_diameter_um=2.6, fibre_diameter_um=5.2, g_ratio=.5))
        for s, m in (('_axons.zip', a), ('_outer.zip', o), ('_other.zip', o * (o == 5))): write_rois(f + s, m, set(range(1, 50)))
        write(f + '_fibres.csv', rows); circle = lambda x, y, r: (np.c_[np.cos(ang), np.sin(ang)] * r + [x, y]).tolist(); ang = np.linspace(0, 2 * np.pi, 60, endpoint=False)
        with open(f + '_doubtful.json', 'w', encoding='utf-8') as h: json.dump(dict(ours=[7, 8], theirs=[dict(x=50., y=50., inner=circle(50, 50, 4))]), h)
        region = np.zeros((300, 300), np.uint8); region[10:290, 10:290] = 255
        io.imsave(f + '_region.png', region, check_contrast=False); io.imsave(f + '.png', region, check_contrast=False)
        write(os.path.join(RES, 'summary.csv'), [dict(image='secret_WT', pixel_um=.2167, version=VERSION, normal=49, axons=49, axons_per_mm2=100, median_axon_um=2.6, median_g=.5, warning='', median_g_under2um='', median_g_2to4um=.5, median_g_over4um='', n_under2um=0, n_2to4um=49, n_over4um=0)])
        srv = serve(Study('AB', ['secret_WT'])); threading.Thread(target=srv.serve_forever, daemon=True).start(); url = f'http://127.0.0.1:{srv.server_port}'

        def call(path, body=None, **head):
            q = urllib.request.Request(url + path, None if body is None else json.dumps(body).encode(), {'Content-Type': 'application/json', **head})
            try:
                with urllib.request.urlopen(q) as r: return r.status, r.read()
            except urllib.error.HTTPError as e: return e.code, e.read()
        act = lambda action, target, **k: call('/save', dict(nerve='Nerve 01', action=action, target=target, **k))[0]
        view = call('/overview')[1] + call('/outlines/Nerve%2001')[1]; assert b'secret' not in view, 'the page must not show names'
        assert b'g_ratio' not in view and b'normal' not in view, 'the page must not show measurements'
        shape = json.loads(call('/outlines/Nerve%2001')[1])['axons'][0]; assert abs(area(shape['inner']) / (a == int(shape['id'])).sum() - 1) < .06, 'outline position'
        assert abs(np.mean(shape['inner'], 0) - [shape['x'], shape['y']]).max() < .6, 'outline position'
        view = json.loads(call('/outlines/Nerve%2001')[1]); kinds = [p['kind'] for p in view['pages']]; assert kinds == ['lines', 'lines', 'doubt', 'square'][:len(kinds)] or set(kinds) == {'lines', 'doubt', 'square'}
        ids = [i for p in view['pages'] if p['kind'] == 'lines' for i in p['items']]; one, two, three = ids[:3]; assert len(ids) == 40 and any('other' in q for q in view['axons'])
        at = lambda i: next((q['x'], q['y']) for q in view['axons'] if q['id'] == i)
        assert [act('remove', '7'), act('remove', '8'), act('keep', '8'), act('bad_outline', two), act('add', 'm0', x=50, y=50), act('add', 'n1', x=90, y=50), act('unadd', 'n1')] == [200] * 7
        assert [act('add', 'n3', x=70, y=70), act('add', 'n3', x=84, y=70)] == [400] * 2, 'a counted fibre must not be counted twice'
        assert act('lines', one, inner=circle(*at(one), 6), outer=circle(*at(one), 15)) == 200 and act('lines', three, inner=circle(*at(three), 6), outer=circle(*at(three), 9)) == 200 and act('script_lines', three) == 200
        assert [act('add', 'n2', x=2, y=2), act('remove', '999'), act('delete_all', '1'), act('approve_page', '99'), act('approve_nerve', ''), act('add', 'm9', x=50, y=50),
                act('lines', one, inner=circle(*at(one), 12), outer=circle(*at(one), 6)), act('lines', one, inner=circle(9, 9, 3), outer=circle(9, 9, 6))] == [400] * 8
        assert call('/save', dict(nerve='Nerve 01', action='remove', target='4'), Host='evil.example')[0] == 403
        assert call('/save', dict(nerve='Nerve 01', action='remove', target='4'), **{'Content-Type': 'text/plain'})[0] == 403
        assert call('/../nerve.py')[0] == 404
        for k in range(len(kinds)): assert act('open_page', str(k)) == 200 and act('approve_page', str(k)) == 200
        assert act('approve_nerve', '') == 200; t = json.loads(call('/overview')[1])['fibres'][0]
        assert act('trace', t['target'], inner=circle(t['x'], t['y'], 12), outer=circle(t['x'], t['y'], 6)) == 400 and act('trace', t['target'], inner=circle(t['x'], t['y'], 6), outer=circle(t['x'], t['y'], 12)) == 200
        srv.shutdown(); srv.server_close()
        again = Study('AB').state('Nerve 01'); assert again['removed'] == {'7'} and again['bad'] == {two} and list(again['added']) == ['m0'] and list(again['lines']) == [one] and again['approved'], 'decisions survive a restart'
        with contextlib.redirect_stdout(text.StringIO()): c, tr = report()
        c = c[0]; assert (c['script_axons'], c['reviewed_axons'], c['lines_fixed'], c['left_out']) == (49, 49, 1, 1) and abs(tr[0]['hand_g'] - .5) < .01 and abs(tr[0]['difference']) < .01
        assert c['pages_too_fast'] == len(kinds) and 'too fast' in c['note'], 'pages approved within a second'
        n = 40 - (two in ids) - ('7' in ids); assert abs(c['script_error_2to4um'] - .1 / n) < .001, ('one of the fibres is .5 by the script and .4 by hand', c['script_error_2to4um'])
        done = {r['id']: r for r in rows_of(os.path.join(OUT, 'approved', 'secret_WT', 'secret_WT_AB_fibres.csv'))}; assert abs(float(done[one]['g_ratio']) - .4) < .01 and done[one]['lines'] == 'person' and '7' not in done and len(done) == 49
        # results: the review was too fast, so the computer's values stay until it is a proper one
        table = lambda k: rows_of(os.path.join(d, 'Combined', *k.split('/'))); per = results(); assert (per[0]['mouse'], per[0]['values'], per[0]['axons_per_image'], per[0]['g_ratio']) == ('secret_WT', 'computer', 49, .5) and 'own mouse' in per[0]['note'], per
        ours = os.path.join(d, 'Samples', 'secret_WT', 'secret_WT_'); clean = io.imread(ours + 'axonmyelin.png'); assert ((clean == 255) == (a > 0)).mean() > .99 and ((clean == 127) == ((o > 0) & (a == 0))).mean() > .99 and len(table('For graphs/all_axons.csv')) == 49
        c['note'] = ''; write(os.path.join(OUT, 'report.csv'), [c]); per = results(); assert per[0]['values'] == 'corrected' and abs(per[0]['g_ratio'] - (.5 - .1 / n)) < .002 and per[0]['axons_per_image'] == 49, per
        x = {r['axon']: r for r in table('For graphs/all_axons.csv')}; assert '7' not in x and x[one]['lines'] == 'person' and x[two]['in_g_ratio'] == 'no' and x['m0']['g_ratio'] == '' and all(os.path.exists(ours + e) for e in ('lines.png', 'axon.png', 'myelin.png', 'inner_lines.zip', 'outer_lines.zip', 'axons.csv'))
        rows[0]['g_ratio'] = .6; write(f + '_fibres.csv', rows); assert not Study('AB').state('Nerve 01')['removed'], 'old decisions must not count for a new measurement'
        assert results()[0]['values'] == 'computer', 'an old review must not correct a new measurement'
        # folders name the mouse, typing wins, and the mouse is the sample
        q = rows_of(os.path.join(RES, 'summary.csv'))[0]; who = {}
        for m, g in (('WT/Mouse 1/a', .4), ('WT/Mouse 1/b', .6), ('WT/Mouse 2/c', .8), ('Batch 1/d', .5)):
            os.makedirs(os.path.join(d, 'images', os.path.dirname(m)), exist_ok=True); open(os.path.join(d, 'images', m + '.tif'), 'w').close(); n = m.replace('/', '_'); os.makedirs(os.path.join(RES, n)); who[n] = dict(q, image=n, median_g=g); write(os.path.join(RES, n, n + '_fibres.csv'), rows)
        write(os.path.join(RES, 'summary.csv'), list(who.values())); write(os.path.join(d, 'mice.csv'), [dict(image='Batch 1_d', mouse='9', genotype='het', age='3')])
        assert [(p['mouse'], p['genotype'], p['images'], p['g_ratio']) for p in tables()] == [('1', 'WT', 2, .5), ('2', 'WT', 1, .8), ('9', 'het', 1, .5)], tables()
        assert [(g['genotype'], g['mice'], g['mean_g_ratio']) for g in table('per_group.csv')] == [('WT', '2', '0.65'), ('het', '1', '0.5')]
    q = lambda n, w='', s='', k=9: dict(image=n, warning=w, shares_fibres_with=s, normal=k)
    assert chosen([q('a', s='b (90% of the axons)', k=5), q('b', s='a (80% of the axons); c (1) (50% of the axons)'), q('c', 'BLURRY, do not use the g-ratio'), q('d')]) == {'a': False, 'b': True, 'c': False, 'd': True}
    print('review self-check ok: blinding, saving, undo, restart, report and results')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--folder', default=HERE); ap.add_argument('--trace', nargs='+', default=[], metavar='NAME'); ap.add_argument('--reviewer'); ap.add_argument('--report', action='store_true')
    ap.add_argument('--test', action='store_true'); ap.add_argument('--port', type=int, default=8765); ap.add_argument('--no-browser', action='store_true'); a = ap.parse_args()
    if a.test: return test()
    use(os.path.abspath(a.folder))
    if a.report: report(); results(); return print('saved ' + os.path.join(TOP, 'Combined'))
    try: who = named(a.reviewer or input('Your name (optional): '))
    except ValueError as e: sys.exit(str(e))
    study = Study(who, a.trace)
    if study.left_out: print('Left out, blurry, overexposed or the same area as another image: ' + ', '.join(study.left_out))
    try: srv = serve(study, a.port)
    except OSError: srv = serve(study)  # port in use, take any free one
    url = f'http://127.0.0.1:{srv.server_port}'; print(f'Review page: {url}\nKeep this window open. Press Ctrl+C to stop. Everything is saved as you go.')
    if not a.no_browser: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: print('\nStopped. Type the same command to carry on.')


if __name__ == '__main__':
    main()
