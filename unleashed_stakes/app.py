import contextlib
import hashlib
import os
import re
import shutil
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import install_all
import install_track
import make_trackart
from nfs5 import donors

TABLE = os.path.join(HERE, 'tracks.txt')
DONORS = os.path.join(HERE, 'donors.txt')
BACKUP = 'unleashed_stakes_backup'
OVERWRITTEN = ('FEData/Data/nfs5.trk', 'SaveData/nfs5.trk', 'FEData/Locale/festrings.loc', 'GameData/Sounds/track.viv')

class _Tee:

    def __init__(self, log):
        self.log, self.buf = log, ''

    def write(self, text):
        self.buf += text
        while '\n' in self.buf:
            line, self.buf = self.buf.split('\n', 1)
            if line.strip():
                self.log('    ' + line)

    def flush(self):
        if self.buf.strip():
            self.log('    ' + self.buf)
        self.buf = ''

def load_table():
    out = {}
    for line in open(TABLE):
        w = line.split('#', 1)[0].split()
        if len(w) >= 2:
            out[w[0]] = w[1]
    return out

def find_data(nfs4):
    nfs4 = os.path.abspath(nfs4)
    for cand in (nfs4, os.path.join(nfs4, 'DATA')):
        if os.path.isdir(os.path.join(cand, 'TRACKS')):
            return cand
    return None

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()

def read_string(path, index):
    d = open(path, 'rb').read()
    offs, o = [], 0
    while o + 4 <= len(d):
        v = struct.unpack_from('<I', d, o)[0]
        if v <= o or v >= len(d) or (offs and v <= offs[-1]):
            break
        offs.append(v)
        o += 4
    if index >= len(offs):
        return None
    a = offs[index]
    return d[a:d.index(b'\0', a)].decode('latin-1')

def cfg_entry(slug):
    for line in open(os.path.join(install_all.CFG_DIR, slug + '.cfg')):
        w = line.split('#', 1)[0].split()
        if len(w) >= 2 and w[0].lower() == 'entry':
            return int(w[1])
    return None

def scan(nfs4):
    data = find_data(nfs4)
    if data is None:
        return None, []
    table = load_table()
    found = {}
    for d in sorted(os.listdir(os.path.join(data, 'TRACKS'))):
        p = os.path.join(data, 'TRACKS', d)
        if os.path.isfile(os.path.join(p, 'TR.FRD')):
            slug = table.get(sha256_file(os.path.join(p, 'TR.FRD')))
            found[slug or d] = dict(slug=slug, folder=d, path=p, known=slug is not None)
    order = [r[0] for r in install_all.TRACKS]
    rows = [found[s] for s in order if s in found]
    rows += [found[k] for k in sorted(found) if not found[k]['known']]
    return data, rows

def check_nfs5(nfs5):
    nfs5 = os.path.abspath(nfs5)
    need = ['FEData/Data/nfs5.trk', 'FEData/Locale/festrings.loc', 'GameData/Sounds/track.viv']
    problems = [n for n in need if not os.path.isfile(os.path.join(nfs5, n))]
    problems += ['the stock file of role "%s" (%s)' % (role, folder) for role, _e, folder in donor_roles() if not find_donor(nfs5, role)]
    return problems

def donor_roles():
    out = []
    for line in open(DONORS):
        w = line.split('#', 1)[0].split()
        if len(w) >= 4:
            out.append((w[1], w[2], w[3]))
    return out

_FOUND = {}

def find_donor(nfs5, role):
    if not _FOUND.get(nfs5):
        table = {}
        for line in open(DONORS):
            w = line.split('#', 1)[0].split()
            if len(w) >= 4:
                table[(w[3], w[0])] = (w[1], w[2])
        for folder in sorted({d[2] for d in donor_roles()}):
            d = os.path.join(nfs5, *folder.split('/'))
            for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                p = os.path.join(d, f)
                if os.path.isfile(p):
                    hit = table.get((folder, sha256_file(p)))
                    if hit:
                        _FOUND.setdefault(nfs5, {}).setdefault(hit[0], p)
    return _FOUND.get(nfs5, {}).get(role)

def set_donors(nfs5):
    names = {}
    for role, ext, _folder in donor_roles():
        p = find_donor(nfs5, role)
        if p is None:
            raise RuntimeError('a stock file the build needs (role %s) was not found in this copy of the game' % role)
        f = os.path.basename(p)
        names[role] = f if ext == 'ffn' else f[:-(len(ext) + 1)]
    donors.set_names(names)

def walk(nfs5):
    out = set()
    for d, _dirs, files in os.walk(nfs5):
        rel_d = os.path.relpath(d, nfs5)
        if rel_d.split(os.sep)[0] == BACKUP:
            continue
        out.update(os.path.normpath(os.path.join(rel_d, f)).replace(os.sep, '/') for f in files)
    return out

def installed(nfs5):
    p = os.path.join(nfs5, BACKUP, 'tracks.txt')
    out = {}
    if os.path.isfile(p):
        for line in open(p):
            w = line.split()
            if len(w) == 2:
                out[w[0]] = w[1]
    return out

def restore(nfs5, log=print):
    for rel in OVERWRITTEN:
        src, dst = os.path.join(nfs5, BACKUP, rel), os.path.join(nfs5, rel)
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    log('restored the game\'s own files: ' + ', '.join(OVERWRITTEN))

def remove_files(nfs5, log=print):
    p = os.path.join(nfs5, BACKUP, 'files.txt')
    n = 0
    if os.path.isfile(p):
        for rel in open(p).read().split('\n'):
            f = os.path.join(nfs5, *rel.split('/'))
            if rel and os.path.isfile(f):
                os.remove(f)
                n += 1
    if n:
        log('removed %d track files' % n)
    return n

def uninstall(nfs5, log=print):
    nfs5 = os.path.abspath(nfs5)
    if not os.path.isdir(os.path.join(nfs5, BACKUP)):
        log('nothing to uninstall: this tool keeps no backup of that game folder')
        return False
    remove_files(nfs5, log)
    restore(nfs5, log)
    shutil.rmtree(os.path.join(nfs5, BACKUP))
    log('uninstalled')
    return True

def backup(nfs5):
    b = os.path.join(nfs5, BACKUP)
    made = []
    for rel in OVERWRITTEN:
        src, dst = os.path.join(nfs5, rel), os.path.join(b, rel)
        if os.path.isfile(src) and not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            made.append(rel)
    return made

def track_names(nfs4, slugs):
    data = find_data(nfs4)
    out = {}
    for slug in slugs:
        e = cfg_entry(slug)
        name = None
        for f in ('TEXT.ENG', 'TEXT.eng'):
            p = os.path.join(data, 'TEXT', f)
            if e is not None and os.path.isfile(p):
                name = read_string(p, e)
        out[slug] = name if name and 0 < len(name) <= 40 else slug
    return out

class AlreadyInstalled(RuntimeError):
    pass

def install(nfs5, rows, names, log=print, again=False, known=None):
    nfs5 = os.path.abspath(nfs5)
    problems = check_nfs5(nfs5)
    if problems:
        raise RuntimeError('not a Need For Speed 5 (Porsche Unleashed) folder, missing:\n  ' + '\n  '.join(problems))
    by = {r[0]: r for r in install_all.TRACKS}
    prev = installed(nfs5)
    had = dict(prev)
    if had and not {r['slug'] for r in rows} & set(had.values()):
        had = {}
    if had and not again:
        raise AlreadyInstalled('already installed here: ' + ', '.join(sorted(had)) + ' - uninstall first, or install again')
    todo = list(rows)
    if had:
        log('installing again: the game\'s own files are restored first, then every track goes in again')
        found = {r['slug']: r for r in (known if known is not None else rows)}
        todo += [found[s_] for s_ in had.values() if s_ in found and s_ not in {r['slug'] for r in rows}]
        for n_, s_ in sorted(had.items()):
            if s_ not in found:
                log('    "%s" is not among the tracks found in this Need For Speed 4 folder: removed, not installed again' % n_)
        remove_files(nfs5, log)
        restore(nfs5, log)
        shutil.rmtree(os.path.join(nfs5, BACKUP))
        prev = {}
    before = walk(nfs5)
    made = backup(nfs5)
    if made:
        log('backed up (first install): ' + ', '.join(made))
    set_donors(nfs5)
    os.environ['US_STOCK_SOUNDS'] = os.path.join(nfs5, BACKUP, 'GameData', 'Sounds', 'track.viv')
    ok, failed = [], []
    for row in todo:
        slug = row['slug']
        _slug, _folder, tid, _disp, base, snow, band, preset = by[slug]
        t0 = time.time()
        try:
            opts = install_all.with_cfg(preset, install_all.load_cfg(slug))
            display = names.get(slug) or slug
            iname = re.sub('[^a-z0-9]', '', display.lower())
            if iname not in prev and any(os.path.isfile(os.path.join(nfs5, 'GameData', 'Track', iname + '.' + n)) for n in ('crp', 'trk')):
                raise RuntimeError('its name "%s" is already the name of a file of this game - not installed over it' % iname)
            log('%s (%s) ...' % (display, row['folder']))
            real = sys.stdout
            tee = _Tee(lambda l: print(l, file=real) if log is print else log)
            with contextlib.redirect_stdout(tee):
                install_track.install(nfs5, nfs5, row['path'], iname, tid, 0, display, base, snow, band, **opts)
                make_trackart.make(nfs5, nfs5, iname, display)
            tee.flush()
            log('    done in %.0f s' % (time.time() - t0))
            ok.append(slug)
        except Exception as e:
            log('    FAILED: %s: %s' % (type(e).__name__, e))
            failed.append((slug, e))
    if ok:
        old_files = os.path.join(nfs5, BACKUP, 'files.txt')
        kept = set(open(old_files).read().split('\n')) if os.path.isfile(old_files) else set()
        with open(old_files, 'w') as f:
            f.write(''.join(rel + '\n' for rel in sorted(kept | (walk(nfs5) - before))))
        with open(os.path.join(nfs5, BACKUP, 'tracks.txt'), 'w') as f:
            f.write(''.join('%s %s\n' % (n_, s_) for n_, s_ in sorted({**prev, **{re.sub('[^a-z0-9]', '', (names.get(s_) or s_).lower()): s_ for s_ in ok}}.items())))
    return ok, failed

def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='Install Need For Speed 4 tracks into Need For Speed 5, or remove them again.')
    ap.add_argument('--nfs4', help='where Need For Speed 4 is: its install folder, or the root of the CD')
    ap.add_argument('--nfs5', required=True, help='where Need For Speed 5 (Porsche Unleashed) is installed; close the game before installing')
    ap.add_argument('--tracks', default='', help='the tracks to install, separated by commas; every recognised one when not given')
    ap.add_argument('--list', action='store_true', help='print the tracks that were found and stop there')
    ap.add_argument('--reinstall', action='store_true', help='with tracks of this tool already in the folder: put the saved original files back first, then install everything again')
    ap.add_argument('--uninstall', action='store_true', help='take the tracks out again: the saved original files go back, the added files are deleted')
    a = ap.parse_args(argv)
    if a.uninstall:
        uninstall(a.nfs5)
        return 0
    if not a.nfs4:
        ap.error('--nfs4 is required')
    data, rows = scan(a.nfs4)
    if data is None:
        sys.exit('no TRACKS folder found under %s (give the game\'s install or CD root)' % a.nfs4)
    known = [r for r in rows if r['known']]
    names = track_names(a.nfs4, [r['slug'] for r in known])
    for r in rows:
        print('%-16s %-10s %s' % (names.get(r['slug'], r['folder']), r['folder'], 'supported' if r['known'] else 'not recognised'))
    unknown = [r for r in rows if not r['known']]
    if unknown:
        print('not recognised (their data is not in this version\'s table): ' + ', '.join(r['folder'] for r in unknown))
    had = installed(os.path.abspath(a.nfs5))
    if had:
        print('already installed here: ' + ', '.join(sorted(had)) + ' (--reinstall installs again over it, --uninstall removes it)')
    if a.list:
        return 0
    want = set(w.strip() for w in a.tracks.split(',') if w.strip())
    todo = [r for r in known if not want or r['slug'] in want or names.get(r['slug']) in want]
    if not todo:
        sys.exit('nothing to install')
    try:
        ok, failed = install(a.nfs5, todo, names, again=a.reinstall, known=known)
    except AlreadyInstalled as e:
        sys.exit(str(e))
    print('installed %d of %d tracks' % (len(ok), len(todo)))
    return 1 if failed else 0

if __name__ == '__main__':
    sys.exit(main())
