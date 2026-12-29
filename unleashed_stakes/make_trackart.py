#!/usr/bin/env python3
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from nfs5 import crp, sim, trackart, trk

def make(root, stock, name, title):
    c = crp.load(os.path.join(root, 'GameData', 'Track', name + '.crp'))
    s = sim.read_slices(c)
    xz = [(q[1], q[3]) for q in s]
    step = sorted(math.dist(xz[i], xz[i + 1]) for i in range(len(xz) - 1))[len(xz) // 2]
    closed = math.dist(xz[0], xz[-1]) < 3 * step
    art = trackart.build(xz, title, os.path.join(stock, 'FEData', 'TrackArt'), closed, os.path.join(stock, 'FEData', 'Art'))
    out = os.path.join(root, 'FEData', 'TrackArt')
    for suffix, bank in art.items():
        bank.save(os.path.join(out, name + suffix + '.fsh'), compress=False)
    for p in (os.path.join(root, 'FEData', 'Data', 'nfs5.trk'), os.path.join(root, 'SaveData', 'nfs5.trk')):
        if not os.path.exists(p):
            continue
        ents = trk.split(open(p, 'rb').read())
        for e in ents:
            if trk.cstr(e[8:28]).lower() == name:
                trk.put_str(e, 0x30, name)
                trk.put_str(e, 0x44, name + 'Sp')
                trk.put_str(e, 0x58, name + 'SpSm')
        open(p, 'wb').write(b''.join(bytes(e) for e in ents))

if __name__ == '__main__':
    make(*sys.argv[1:5])
