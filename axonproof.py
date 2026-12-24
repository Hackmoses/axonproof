"""AxonProof. Opens the start screen in the browser, or works from Terminal.

axonproof                     start screen
axonproof measure FOLDER      count axons and measure g-ratios in every image of a study folder
axonproof review FOLDER       check the result in the browser
axonproof report FOLDER       make the report
axonproof example             measure the drawn example nerve and compare it with the published result
axonproof test                self-check
"""
import contextlib, csv, io, json, os, re, subprocess, sys, threading, webbrowser
from http.server import ThreadingHTTPServer
import nerve, review

KEEP = os.path.join(os.path.expanduser('~'), '.axonproof.json')  # last folder and initials
ABOUT = ('mouse', 'genotype', 'age')
NOTES = (('BLURRY', 'Blurry, no g-ratio'), ('OVEREXPOSED', 'Overexposed, no g-ratio'), ('many odd', 'Many odd axons'))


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


class App:
    def __init__(self, keep=KEEP):
        self.keep, self.folder, self.who, self.job, self.page, self.lock = keep, '', '', None, None, threading.Lock()
        if os.path.exists(keep):
            with contextlib.suppress(ValueError, OSError), open(keep, encoding='utf-8') as h: d = json.load(h); self.folder, self.who = str(d.get('folder', '')), str(d.get('who', ''))
        if not os.path.isdir(self.folder): self.folder = ''

    def path(self, *p): return os.path.join(self.folder, *p)
    def busy(self): return self.job is not None and self.job.poll() is None

    def remember(self):
        with open(self.keep, 'w', encoding='utf-8') as h: json.dump(dict(folder=self.folder, who=self.who), h)

    def close(self):
        if self.page: self.page.shutdown(); self.page.server_close(); self.page = None

    def said(self):
        """What the last measurement printed, for the errors."""
        try:
            with open(self.path('results', 'last_run.txt'), encoding='utf-8', errors='replace') as h: return h.read()
        except OSError: return ''

    def images(self):
        """Every image with its state. Real names and no codes, so this screen does not unblind a review."""
        names = nerve.listing(self.folder)[2]; about, rows = review.mice(), []; out = []
        table = self.path('results', 'summary.csv')
        if os.path.exists(table): rows = review.rows_of(table)
        yes, same = review.chosen(rows), {r['image']: r.get('shares_fibres_with', '') for r in rows}; busy, text = self.busy(), self.said()
        for n in names:
            d = self.path('results', n); r = nerve.finished(d, n); error = re.search(r'^  ' + re.escape(n) + ': (.+)$', text, re.M); parts = [os.path.exists(os.path.join(d, *p)) for p in ((n + '_seg-myelin.png',), ('second', n + '_seg-myelin.png'))]
            if r:
                bad = [w for k, w in NOTES if k in r['warning']]; twin = 'ame area as ' + re.sub(r' \(\d+% of the axons\)', '', same[n]).replace('; ', ' and ') if same.get(n) else ''
                note = '. '.join(bad + ['S' + twin] * bool(twin)) if bad or twin and not yes.get(n) else 'Good' + (', s' + twin if twin else '')
            else: note = ('Measuring' if all(parts) else 'Finding axons' if any(parts) else 'Waiting') if busy else error[1][0].upper() + error[1][1:].replace('; run again with --pixel', '') if error else 'Not measured'
            out.append(dict(name=n, measured=bool(r), note=note, ok=note.startswith('Good'), review=bool(r) and n in yes and yes[n], **{k: about.get(n, {}).get(k, '') for k in ABOUT}))
        return out

    def progress(self):
        """How many of the nerves chosen for review this reviewer has approved, without opening the images."""
        key, log = (self.path('review', f) for f in ('key_do_not_open.json', f'decisions_{self.who}.csv'))
        if not (self.who and os.path.exists(key) and os.path.exists(log)): return 0
        with open(key) as h: code = {c: n for n, c in json.load(h)['codes'].items()}
        now, done = {}, set()
        for e in review.rows_of(log):
            if e['action'] not in ('approve_nerve', 'reopen_nerve') or e['nerve'] not in code: continue
            n = code[e['nerve']]; f = self.path('results', n, n + '_fibres.csv')
            if n not in now: now[n] = review.measurement(f) if os.path.exists(f) else ''
            if e['measurement'] == now[n]: (done.add if e['action'] == 'approve_nerve' else done.discard)(n)
        return done

    def state(self):
        s = dict(folder=self.folder, who=self.who, busy=self.busy(), version=nerve.VERSION, images=[], approved=0, problem='')
        if self.folder:
            review.use(self.folder); s['images'] = self.images(); done = self.progress() or set(); s['approved'] = sum(i['review'] and i['name'] in done for i in s['images'])
            if not s['images']: s['problem'] = 'There are no .tif, .tiff or .png images in this folder'
            elif len({i['name'] for i in s['images']}) < len(s['images']): s['problem'] = 'Two images have the same name. Rename one of them'
            elif self.job and not s['busy'] and self.job.returncode and not any(i['note'][0:1] and not i['measured'] and i['note'] != 'Not measured' for i in s['images']):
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
            self.close(); self.folder, self.job = path, None; self.remember(); return {}
        if a == 'who':
            who = str(d['who']).strip().upper()
            if not re.fullmatch(r'[A-Z0-9]{1,8}', who): raise ValueError('Initials are 1 to 8 letters or numbers')
            if who != self.who: self.close()
            self.who = who; self.remember(); return {}
        if not self.folder: raise ValueError('Choose a study folder first')
        review.use(self.folder); names = nerve.listing(self.folder)[2]
        if a in ('about', 'use') and d.get('name') not in names: raise ValueError('unknown image')
        if a == 'about':
            if d.get('field') not in ABOUT: raise ValueError('unknown field')
            m = review.mice(); m.setdefault(d['name'], dict.fromkeys(('image', *ABOUT), '') | {'image': d['name']})[d['field']] = str(d['value']).strip()[:60]
            review.write(self.path('mice.csv'), [m[n] for n in sorted(m)]); return {}
        if a == 'use':
            f = self.path('review', 'left_out.json'); own = {}; os.makedirs(self.path('review'), exist_ok=True)
            if os.path.exists(f):
                with open(f, encoding='utf-8') as h: own = json.load(h)
            own[d['name']] = bool(d['value']); self.close()
            with open(f, 'w', encoding='utf-8') as h: json.dump(own, h, indent=1)
            return {}
        if a == 'measure':
            if self.busy(): return {}
            self.close(); os.makedirs(self.path('results'), exist_ok=True); more = []
            if d.get('pixel'):
                px = float(d['pixel'])
                if not .01 < px < 10: raise ValueError('The pixel size is given in um, for example 0.21667')
                more = ['--pixel', str(px)]
            with open(self.path('results', 'last_run.txt'), 'w', encoding='utf-8') as h:
                self.job = subprocess.Popen([sys.executable, '-u', os.path.join(nerve.HERE, 'nerve.py'), '--folder', self.folder, *more], stdout=h, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUTF8='1'))
            return {}
        if self.busy(): raise ValueError('Wait until the images are measured')
        if a == 'review':
            if not self.who: raise ValueError('Enter your initials first')
            self.close(); study = review.Study(self.who); study.home = d['home']; self.page = review.serve(study); threading.Thread(target=self.page.serve_forever, daemon=True).start()
            return dict(url=f'http://127.0.0.1:{self.page.server_port}')
        if a == 'report':
            with contextlib.redirect_stdout(io.StringIO()) as text: counts, _ = review.report()
            show(self.path('review')); fast = sum('too fast' in r['note'] for r in counts); n = sum(r['approved'] == 'yes' for r in counts)
            return dict(said=f'Report saved in the review folder, {n} approved {"nerve" if n == 1 else "nerves"}' + (f', {fast} of them reviewed too fast to use' if fast else ''))
        if a == 'show': show(self.path('results')); return {}
        raise ValueError('unknown action')


def serve(app, port=0):
    with open(os.path.join(nerve.HERE, 'start.html'), 'rb') as h: page = h.read()

    class Handler(review.Local):
        def do_GET(self):
            if not self.mine(): return
            if self.path == '/': self.send(page, 'text/html; charset=utf-8')
            elif self.path == '/state':
                with app.lock: self.send(app.state())
            else: self.send({'error': 'not found'}, code=404)

        def do_POST(self):
            d = self.asked('/do')
            if d is None: return
            try:
                d = json.loads(d); d['home'] = f'http://127.0.0.1:{self.server.server_port}'
                with app.lock: self.send(app.do(d))
            except (ValueError, KeyError, TypeError, OSError) as e: self.send({'error': str(e)}, code=400)
            except SystemExit as e: self.send({'error': str(e)}, code=400)  # the way nerve.py and review.py say what is missing
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def test():
    import tempfile, urllib.error, urllib.request
    with tempfile.TemporaryDirectory() as d:
        study = os.path.join(d, 'my study é'); os.makedirs(study); open(os.path.join(study, 'a.tif'), 'w').close(); open(os.path.join(study, 'b.ome.tif'), 'w').close()
        app = App(os.path.join(d, 'keep.json')); srv = serve(app); threading.Thread(target=srv.serve_forever, daemon=True).start(); url = f'http://127.0.0.1:{srv.server_port}'

        def call(path, body=None, **head):
            q = urllib.request.Request(url + path, None if body is None else json.dumps(body).encode(), {'Content-Type': 'application/json', **head})
            try:
                with urllib.request.urlopen(q) as r: return r.status, r.read()
            except urllib.error.HTTPError as e: return e.code, e.read()
        do = lambda **k: call('/do', k)[0]; state = lambda: json.loads(call('/state')[1])
        assert call('/')[0] == 200 and state()['folder'] == '' and do(action='measure') == 400, 'nothing chosen yet'
        assert [do(action='folder', path=os.path.join(d, 'no')), do(action='who', who='a b'), do(action='folder', path=study), do(action='who', who='mo')] == [400, 400, 200, 200]
        assert do(action='about', name='a', field='mouse', value='12') == 200 and do(action='about', name='z', field='mouse', value='1') == 400 and do(action='about', name='a', field='image', value='1') == 400
        s = state(); assert [(i['name'], i['note'], i['mouse']) for i in s['images']] == [('a', 'Not measured', '12'), ('b', 'Not measured', '')] and s['who'] == 'MO', s
        assert do(action='review') == 400 and do(action='report') == 400, 'nothing measured yet'
        assert call('/do', dict(action='show'), Host='evil.example')[0] == 403 and call('/do', dict(action='show'), **{'Content-Type': 'text/plain'})[0] == 403
        assert App(os.path.join(d, 'keep.json')).folder == study; srv.shutdown(); srv.server_close()
    print('start screen self-check ok: folder, initials, mouse list, and other websites are refused')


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
