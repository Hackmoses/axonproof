#!/bin/bash
# Opens the start screen as a user would, measures a study folder through it and asks for the review page.
set -e
study="$PWD/tmp study"; mkdir -p "$study/WT/batch é"; cp example/images/drawn_nerve.ome.tif "$study/WT/batch é/"
py=env/bin/python; [ -x "$py" ] || { py=env/Scripts/python.exe; study="$(cygpath -w "$study")"; }
BROWSER=true "$py" axonproof.py & id=$!; trap 'kill $id' EXIT
"$py" - "$study" <<'P'
import json, os, sys, time, urllib.request
def call(path, body=None):
    q = urllib.request.Request('http://127.0.0.1:8764' + path, None if body is None else json.dumps(body).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(q) as r: return json.loads(r.read())
for k in range(60):
    try: call('/state'); break
    except OSError: time.sleep(1)
call('/do', dict(action='folder', path=sys.argv[1])); call('/do', dict(action='measure'))
for k in range(900):
    s = call('/state')
    if not s['busy']: break
    time.sleep(1)
assert [(i['name'], i['note'], i['genotype']) for i in s['images']] == [('WT_batch é_drawn_nerve', 'Good', 'WT')], s
per = call('/do', dict(action='results'))['per']; assert len(per) == 1 and per[0]['genotype'] == 'WT', per
for f in ('Combined/per_mouse.csv', 'Combined/For graphs/all_axons.csv', 'Samples/WT_batch é_drawn_nerve/WT_batch é_drawn_nerve_axonmyelin.png', 'Working files/summary.csv'): assert os.path.exists(os.path.join(sys.argv[1], 'AxonProof', f)), f
with urllib.request.urlopen(call('/do', dict(action='review', who='Ada Test'))['url'] + '/overview') as r: o = json.loads(r.read())
assert len(o['nerves']) == 1 and o['home'], o
print('start screen ok: measured a study and opened its review')
P
