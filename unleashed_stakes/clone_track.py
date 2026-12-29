#!/usr/bin/env python3
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from nfs5 import loc, trk

def clone(root, src, new, nid, tbase, disp):
    trkdir = os.path.join(root, 'GameData', 'Track')

    p = os.path.join(root, 'FEData', 'Data', 'nfs5.trk')
    ents = trk.split(open(p, 'rb').read())
    assert not any(trk.cstr(e[8:28]).lower() == new.lower() for e in ents), 'already present'
    ents.append(trk.clone(ents, src, new, nid, tbase))
    open(p, 'wb').write(b''.join(bytes(e) for e in ents))
    sp = os.path.join(root, 'SaveData', 'nfs5.trk')
    if os.path.exists(sp):
        sents = trk.split(open(sp, 'rb').read())
        sents.append(ents[-1])
        open(sp, 'wb').write(b''.join(bytes(e) for e in sents))

    p = os.path.join(root, 'FEData', 'Locale', 'festrings.loc')
    ids, langs = loc.parse(open(p, 'rb').read())
    used = {i for i, _ in ids}
    for k, t in enumerate([disp, disp.upper(), disp, disp.upper()]):
        sid = tbase + 20 * k
        assert sid not in used, sid
        loc.add_string(ids, langs, sid, t.encode('latin1'))
    open(p, 'wb').write(loc.build(ids, langs))

    n = 0
    for sub in ('', 'Cops', 'Sky', 'racer/work'):
        d = os.path.join(trkdir, sub)
        for f in os.listdir(d):
            if re.match(re.escape(src), f, re.I) and os.path.isfile(os.path.join(d, f)):
                shutil.copyfile(os.path.join(d, f), os.path.join(d, new + f[len(src):]))
                n += 1
    print('copied', n, 'files')

def main():
    root, src, new, nid, tbase, disp = sys.argv[1:7]
    clone(root, src, new, int(nid), int(tbase), disp)

if __name__ == '__main__':
    main()
