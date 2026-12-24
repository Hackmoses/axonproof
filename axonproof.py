"""AxonProof. Opens the start screen in the browser, or works from Terminal.

axonproof                     start screen
axonproof measure FOLDER      count axons and measure g-ratios in every image of a study folder
axonproof review FOLDER       check the result in the browser
axonproof report FOLDER       make the report
axonproof example             measure the drawn example nerve and compare it with the published result
axonproof test                self-check
"""
import contextlib, io, json, os, re, subprocess, sys, threading, time, urllib.parse, webbrowser
from http.server import ThreadingHTTPServer
import nerve, review
from PIL import Image

KEEP = os.path.join(os.path.expanduser('~'), '.axonproof.json')  # last folders and name
ABOUT = ('mouse', 'genotype', 'age')
NOTES = (('BLURRY', 'Blurry, no g-ratio'), ('OVEREXPOSED', 'Overexposed, no g-ratio'), ('many odd', 'Many odd axons'), ('outside the nerve', 'Part of the nerve may be left out'))


def pick(start):
    """The folder window of the computer. Returns '' if it was closed."""
    if sys.platform == 'darwin':
        cmd = ['osascript', '-e', 'tell current application to activate', '-e', 'POSIX path of (choose folder with prompt "Choose the folder with your images")']
    else:
        cmd = [sys.executable, '-c', 'import sys, tkinter, tkinter.filedialog as d; r = tkinter.Tk(); r.withdraw(); r.attributes("-topmost", True); print(d.askdirectory(initialdir=sys.argv[1], title="Choose the folder with your images"))', start]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode and 'User canceled' not in r.stderr: raise ValueError('The folder window did not open. Type or paste the folder instead')
    return r.stdout.strip()


def show(path):
    if sys.platform == 'win32': os.startfile(path)
    else: subprocess.run(['open' if sys.platform == 'darwin' else 'xdg-open', path])


def blocked(e):
    file = str(e.filename2 or e.filename or '')
    if file.endswith('.csv'): return f'{os.path.basename(file)} is open in another program. Close it and try again'
    where = 'Open System Settings, Privacy & Security, Files and Folders, switch the folder on for Terminal, then open AxonProof again' if sys.platform == 'darwin' else 'Choose a folder you may read and write'
    return f'This computer does not let AxonProof use {e.filename or "this folder"}. {where}'


def ahead(text):
    """How many images AxonDeepSeg has finished but not saved yet. It saves a whole batch at once and shows one bar per image."""
    now = ('\n' + text).rpartition('\nAxonDeepSeg ')[2]; bars = re.findall(r'(\d+)/(\d+) \[', now)
    if not bars or 'Successfully saved' in now: return 0
    return sum(a == '0' for a, _ in bars) - 1 + int(bars[-1][0]) / int(bars[-1][1])


class App:
    def __init__(self, keep=KEEP):
        self.keep, self.folder, self.who, self.recent, self.job, self.page, self.lock, self.now = keep, '', '', [], None, None, threading.Lock(), ''
        if os.path.exists(keep):
            with contextlib.suppress(ValueError, OSError), open(keep, encoding='utf-8') as h: d = json.load(h); self.folder, self.who, self.recent = str(d.get('folder', '')), str(d.get('who', '')), [str(f) for f in d.get('recent', [])]
        if not os.path.isdir(self.folder): self.folder = ''

    def path(self, *p): return os.path.join(nerve.places(self.folder)[1], *p)  # the working files
    def tell(self, k, n): self.now = f'{k} of {n}'
    def busy(self): return self.job is not None and self.job.poll() is None

    def remember(self):
        with open(self.keep, 'w', encoding='utf-8') as h: json.dump(dict(folder=self.folder, who=self.who, recent=self.recent), h)

    def close(self):
        if self.page: self.page.shutdown(); self.page.server_close(); self.page = None

    def said(self):
        """What the last measurement printed, for the errors."""
        try:
            with open(self.path('last_run.txt'), encoding='utf-8', errors='replace') as h: return h.read()
        except OSError: return ''

    def images(self):
        """Every image with its state. Real names and no codes, so this screen does not unblind a review."""
        _, files, names = nerve.listing(self.folder); about, rows, out, early = review.about(), [], [], 0
        table = self.path('summary.csv')
        if os.path.exists(table): rows = review.rows_of(table)
        yes, same = review.chosen(rows), {r['image']: r.get('shares_fibres_with', '') for r in rows}; busy, text = self.busy(), self.said(); now = int(ahead(text))
        for f, n in zip(files, names):
            d = self.path(n); r = nerve.finished(d, n); error = re.search(r'^  ' + re.escape(n) + ': (.+)$', text, re.M); parts = sum(os.path.exists(os.path.join(d, *p)) for p in ((n + '_seg-myelin.png',), ('second', n + '_seg-myelin.png')))
            if r:
                bad = [w for k, w in NOTES if k in r['warning']]; twin = 'ame area as ' + re.sub(r' \(\d+% of the axons\)', '', same[n]).replace('; ', ' and ') if same.get(n) else ''
                note = '. '.join(bad + ['S' + twin] * bool(twin)) if bad or twin and not yes.get(n) else 'Good' + (', s' + twin if twin else '')
            elif busy and re.search(r'^measuring ' + re.escape(n) + '$', text, re.M): at = int((re.findall('^' + re.escape(n) + r' (\d+)%$', text, re.M) or [0])[-1]); note = f'Measuring {at}%'; parts += at / 50
            elif busy: note = 'Finding axons' if parts < 2 and early == now else 'Waiting'; early += parts < 2
            else: note = error[1][0].upper() + error[1][1:].replace('; run again with --pixel', '') if error else 'Not measured'
            out.append(dict(name=n, measured=bool(r), done=4 if r else parts, note=note, ok=note.startswith('Good'), review=bool(r) and n in yes and yes[n], **{k: about[n][k] for k in ABOUT}))
        return out

    def step(self, images):
        """What the measurement is doing, in words."""
        text = '\n' + self.said(); now = text.rpartition('\nAxonDeepSeg ')[2]
        if all(i['measured'] for i in images): return 'Making the tables'
        at = next((f'Image {k} of {len(images)}, ' + w for w, a in (('finding axons', 'Finding'), ('measuring', 'Measuring')) for k, i in enumerate(images, 1) if i['note'].startswith(a) and (a == 'Measuring' or re.search(r'\d+/\d+ \[', now) and 'Successfully saved' not in now)), '')
        return at or ('Loading the AI' if '\nAxonDeepSeg ' in text else 'Downloading the AI models, only this once' if '\ndownloading ' in text else 'Reading the images')

    def left(self, images):
        """Share done, and the time to go. Measuring takes about as long as both AI models together."""
        done, all_ = sum(i['done'] for i in images) + ahead(self.said()), 4 * len(images); new = done - self.since[1]
        if new < 3: return done / all_, ''  # the first image is slower, a guess from it would be far off
        m = (time.time() - self.since[0]) / new * (all_ - done) / 60
        return done / all_, 'less than a minute left' if m < 1 else f'about {m:.0f} min left'

    def picture(self, name):
        """The picture with the lines, or the plain image if it is not measured yet."""
        src, files, names = nerve.listing(self.folder)
        if name not in names: raise ValueError('unknown image')
        done = self.path(name, name + '_overlay.png')
        if os.path.exists(done):
            with open(done, 'rb') as h: return h.read()
        h = io.BytesIO(); Image.fromarray(nerve.load(os.path.join(src, files[names.index(name)]))[0]).save(h, 'PNG'); return h.getvalue()

    def progress(self):
        """How many of the nerves chosen for review this reviewer has approved, without opening the images."""
        key, log = (os.path.join(review.OUT, f) for f in ('key_do_not_open.json', f'decisions_{self.who}.csv'))
        if not (os.path.exists(key) and os.path.exists(log)): return set()
        with open(key, encoding='utf-8') as h: code = {c: n for n, c in json.load(h)['codes'].items()}
        now, done = {}, set()
        for e in review.rows_of(log):
            if e['action'] not in ('approve_nerve', 'reopen_nerve') or e['nerve'] not in code: continue
            n = code[e['nerve']]; f = self.path(n, n + '_fibres.csv')
            if n not in now: now[n] = review.measurement(f) if os.path.exists(f) else ''
            if e['measurement'] == now[n]: (done.add if e['action'] == 'approve_nerve' else done.discard)(n)
        return done

    def state(self):
        s = dict(folder=self.folder, who=self.who, recent=self.recent, busy=self.busy(), images=[], approved=0, left='', step='', problem='')
        if self.folder:
            review.use(self.folder)
            try: s['images'] = self.images()
            except PermissionError as e: s['problem'] = blocked(e); return s
            if s['busy']: (s['share'], s['left']), s['step'] = self.left(s['images']), self.step(s['images'])
            done = self.progress(); s['approved'] = sum(i['review'] and i['name'] in done for i in s['images'])
            if not s['images']: s['problem'] = 'There are no .tif, .tiff or .png images in this folder or in the folders in it'
            elif len({i['name'] for i in s['images']}) < len(s['images']): s['problem'] = 'Two images would get the same name. Rename one of them'
            elif self.job and not s['busy'] and self.job.returncode and not any(not i['measured'] and i['note'] != 'Not measured' for i in s['images']):
                s['problem'] = 'Measuring stopped. ' + (self.said().strip().splitlines() or ['No reason was given'])[-1]
            s['pixel'] = any('pixel size' in i['note'] for i in s['images'])
        return s

    def do(self, d):
        a = d.get('action')
        if a in ('choose', 'folder'):
            if self.busy(): raise ValueError('Wait until the images are measured')
            path = pick(self.folder or os.path.expanduser('~')) if a == 'choose' else str(d['path']).strip().strip('"\'')
            if not path: return {}
            path = os.path.abspath(os.path.expanduser(path))
            if not os.path.isdir(path): raise ValueError('This folder does not exist')
            if path in (os.path.expanduser('~'), os.path.dirname(path)): raise ValueError('This folder holds everything on your computer. Choose the folder with your images')
            self.close(); self.folder, self.job = path, None; self.recent = [path, *(f for f in self.recent if f != path and os.path.isdir(f))][:6]; self.remember(); return {}
        if not self.folder: raise ValueError('Choose a study folder first')
        review.use(self.folder); _, files, names = nerve.listing(self.folder)
        if a in ('about', 'use') and d.get('name') not in names: raise ValueError('unknown image')
        if a == 'about':
            if d.get('field') not in ABOUT: raise ValueError('unknown field')
            m = review.mice(); m.setdefault(d['name'], dict(image=d['name'], **review.about()[d['name']]))[d['field']] = str(d['value']).strip()[:60]
            review.write(os.path.join(review.TOP, 'mice.csv'), [m[n] for n in sorted(m)]); return {}
        if a == 'use':
            f = os.path.join(review.OUT, 'left_out.json'); own = {}; os.makedirs(review.OUT, exist_ok=True)
            if os.path.exists(f):
                with open(f, encoding='utf-8') as h: own = json.load(h)
            own[d['name']] = bool(d['value']); self.close()
            with open(f, 'w', encoding='utf-8') as h: json.dump(own, h, indent=1)
            return {}
        if a == 'measure':
            if self.busy(): return {}
            self.close(); os.makedirs(self.path(), exist_ok=True); more = []
            if d.get('pixel'):
                px = float(d['pixel'])
                if not .01 < px < 10: raise ValueError('The pixel size is given in um, for example 0.21667')
                more = ['--pixel', str(px)]
            self.since = time.time(), sum(i['done'] for i in self.images())
            with open(self.path('last_run.txt'), 'w', encoding='utf-8') as h:
                self.job = subprocess.Popen([sys.executable, '-u', os.path.join(nerve.HERE, 'nerve.py'), '--folder', self.folder, *more], stdout=h, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUTF8='1'))
            return {}
        if self.busy(): raise ValueError('Wait until the images are measured')
        if a == 'review':
            self.who = review.named(d.get('who', '')); self.remember(); self.close(); study = review.Study(self.who, tell=self.tell); study.home = d['home']; self.page = review.serve(study); threading.Thread(target=self.page.serve_forever, daemon=True).start()
            return dict(url=f'http://127.0.0.1:{self.page.server_port}')
        if a == 'results':
            if any(f.startswith('decisions_') for f in os.listdir(review.OUT)) if os.path.isdir(review.OUT) else False:
                with contextlib.redirect_stdout(io.StringIO()): fast = [r['image'] for r in review.report()[0] if 'too fast' in r['note']]
            else: fast = []
            return dict(per=review.results(self.tell), fast=fast)
        if a == 'show': show(review.TOP); return {}
        raise ValueError('unknown action')


def serve(app, port=0):
    with open(os.path.join(nerve.HERE, 'start.html'), 'rb') as h: page = h.read()

    class Handler(review.Local):
        def do_GET(self):
            if not self.mine(): return
            if self.path == '/': self.send(page, 'text/html; charset=utf-8')
            elif self.path == '/state':
                with app.lock: self.send(app.state())
            elif self.path == '/now': self.send({'now': app.now})  # without the lock, it is asked for while something runs
            elif self.path.startswith('/picture?'):
                try: self.send(app.picture(urllib.parse.unquote(self.path[9:])), 'image/png')
                except (ValueError, OSError) as e: self.send({'error': str(e)}, code=404)
            else: self.send({'error': 'not found'}, code=404)

        def do_POST(self):
            d = self.asked('/do')
            if d is None: return
            try:
                d = json.loads(d); d['home'] = f'http://127.0.0.1:{self.server.server_port}'
                with app.lock: app.now = ''; self.send(app.do(d))
            except PermissionError as e: self.send({'error': blocked(e)}, code=400)
            except (ValueError, KeyError, TypeError, OSError) as e: self.send({'error': str(e)}, code=400)
            except SystemExit as e: self.send({'error': str(e)}, code=400)  # the way nerve.py and review.py say what is missing
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def test():
    import tempfile, urllib.error, urllib.request
    with tempfile.TemporaryDirectory() as d:
        study = os.path.join(d, 'my study é'); os.makedirs(study); open(os.path.join(study, 'a.tif'), 'w', encoding='utf-8').close(); open(os.path.join(study, 'b.ome.tif'), 'w', encoding='utf-8').close()
        app = App(os.path.join(d, 'keep.json')); srv = serve(app); threading.Thread(target=srv.serve_forever, daemon=True).start(); url = f'http://127.0.0.1:{srv.server_port}'

        def call(path, body=None, **head):
            q = urllib.request.Request(url + path, None if body is None else json.dumps(body).encode(), {'Content-Type': 'application/json', **head})
            try:
                with urllib.request.urlopen(q) as r: return r.status, r.read()
            except urllib.error.HTTPError as e: return e.code, e.read()
        do = lambda **k: call('/do', k)[0]; state = lambda: json.loads(call('/state')[1])
        assert call('/')[0] == 200 and state()['folder'] == '' and do(action='measure') == 400, 'nothing chosen yet'
        assert [do(action='folder', path=os.path.join(d, 'no')), do(action='folder', path='~'), do(action='folder', path=study)] == [400, 400, 200]
        assert do(action='about', name='a', field='mouse', value='12') == 200 and do(action='about', name='z', field='mouse', value='1') == 400 and do(action='about', name='a', field='image', value='1') == 400
        s = state(); assert [(i['name'], i['note'], i['mouse']) for i in s['images']] == [('a', 'Not measured', '12'), ('b', 'Not measured', '')] and s['recent'] == [study], s
        os.makedirs(os.path.join(study, 'WT', 'batch 1')); Image.new('L', (9, 9)).save(os.path.join(study, 'WT', 'batch 1', 'a.png'))
        i = state()['images'][2]; assert (i['name'], i['genotype']) == ('WT_batch 1_a', 'WT') and do(action='about', name=i['name'], field='mouse', value='3') == 200 and state()['images'][2]['genotype'] == 'WT', i
        assert call('/picture?WT_batch%201_a')[1][:4] == b'\x89PNG' and call('/picture?..')[0] == 404 and review.named(' Ada  O\'Neil ') == "Ada O'Neil" and review.named('') == 'No name'
        for bad in ('../x', 'a/b'):
            with contextlib.suppress(ValueError): review.named(bad); raise AssertionError(bad)
        def refuse(*a): raise PermissionError(13, 'no', study)
        was, nerve.listing = nerve.listing, refuse; assert 'does not let' in state()['problem'] and call('/do', dict(action='measure'))[0] == 400; nerve.listing = was
        head = '\nAxonDeepSeg x: 0 of 3 image(s) done\n'; bar = ' 0/4 [\r 1/4 [\r 4/4 [\r 4/4 [\n'
        assert [ahead(t) for t in ('', head, head + bar, head + bar + ' 0/4 [\r 2/4 [', head + bar + 'Successfully saved', head + bar + 'Successfully saved' + head)] == [0, 0, 1, 1.5, 0, 0]
        assert do(action='review') == 400 and do(action='results') == 400, 'nothing measured yet'
        assert call('/do', dict(action='show'), Host='evil.example')[0] == 403 and call('/do', dict(action='show'), **{'Content-Type': 'text/plain'})[0] == 403
        assert App(os.path.join(d, 'keep.json')).folder == study; srv.shutdown(); srv.server_close()
    print('start screen self-check ok: folders, names, mouse list, pictures, a blocked folder, and other websites are refused')


def main():
    what, *rest = sys.argv[1:] or ['']; here = lambda f, *a: sys.exit(subprocess.run([sys.executable, os.path.join(nerve.HERE, f), *a]).returncode)
    if what == 'test': return test()
    if what == 'example': return here('nerve.py', '--example')
    if what in ('measure', 'review', 'report'):
        if not rest or not os.path.isdir(rest[0]): sys.exit(f'Give the study folder, for example: axonproof {what} "{os.path.join(os.path.expanduser("~"), "Documents", "my study")}"')
        return here('nerve.py' if what == 'measure' else 'review.py', '--folder', rest[0], *(['--report'] if what == 'report' else []), *rest[1:])
    if what: sys.exit(__doc__)
    app = App()
    try: srv = serve(app, 8764)
    except OSError: srv = serve(app)  # port in use, take any free one
    url = f'http://127.0.0.1:{srv.server_port}'; print(f'AxonProof is open at {url}\nKeep this window open while you work. Close it or press Ctrl+C to stop. Everything is saved as you go.', flush=True); webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: print('\nStopped.')
    finally:
        if app.busy(): app.job.terminate()


if __name__ == '__main__':
    main()
