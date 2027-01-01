import collections
import os
import re
import struct

from nfs4 import source
from nfs5 import donors, refpack

BANK_OF = (12, 15, 10, 13, 16, 14, 11, 17, 17, 17, 0, 1, 2, 3, 4, 5, 6, 7, 8)

SIGNATURE = b'BNKl'
CODEC, RATE, COUNT, LOOP_START, LOOP_END, DATA_AT = 0x83, 0x84, 0x85, 0x86, 0x87, 0x88
XA_FLAG = 0x80
SOUND, SOUND_END, AGAIN, END = 0xFD, 0x8A, 0xFE, 0xFF
TABLE = 0x14
RATE_WHEN_UNTAGGED = 22050
XA_SAMPLES, XA_BYTES = 28, 15
ARCHIVE_MAGIC = b'BIGF'
TAG_SHARE, FREE_RUN = 0.1, 100

def _align(n, a=16):
    return (n + a - 1) // a * a

PREDICTORS = ((0, 0), (240, 0), (460, -208), (392, -220))
LOWEST_SHIFT, HIGHEST_SHIFT = 8, 23
HEADROOM = 6
TRIED = 2

class Xa:

    def __init__(self):
        self.before = (0, 0)

    def decoded(self, frame, c1, c2, shift, give_up=None):
        s1, s2 = self.before
        err = held = 0
        nibbles = bytearray()
        step = 1 << (28 - shift)
        for smp in frame:
            base = s1 * c1 + s2 * c2
            n = int(round((smp - (base >> 8)) * 256.0 / step))
            held += n < -8 or n > 7
            n = max(-8, min(7, n))
            s = max(-32768, min(32767, (n * step + base) >> 8))
            err += (s - smp) * (s - smp)
            if give_up is not None and err > give_up:
                return err, b'', 0, None
            nibbles.append(n & 15)
            s2, s1 = s1, s
        data = bytes(nibbles[i] << 4 | nibbles[i + 1] for i in range(0, XA_SAMPLES, 2))
        return err, data, held, (s1, s2)

    def shift_for(self, frame, c1, c2):
        s1, s2 = self.before
        peak = 0
        for smp in frame:
            peak = max(peak, abs(smp - ((s1 * c1 + s2 * c2) >> 8)))
            s2, s1 = s1, smp
        need = -(-peak * 256 // HEADROOM)
        return max(LOWEST_SHIFT, min(HIGHEST_SHIFT, 28 - (max(need, 1) - 1).bit_length()))

    @staticmethod
    def shifts(guess):
        return [s for s in (guess, guess + 1, guess - 1, guess + 2, guess + 3, guess + 4)
                if max(LOWEST_SHIFT, guess - 1) <= s <= min(HIGHEST_SHIFT, guess + TRIED)]

    def ways(self, frame):
        out = []
        for p, (c1, c2) in enumerate(PREDICTORS):
            best = None
            for shift in self.shifts(self.shift_for(frame, c1, c2)):
                way = self.decoded(frame, c1, c2, shift, None if best is None else best[0])
                if way[1] and (best is None or way[0] < best[0]):
                    best = (way[0], shift, way[1], way[3])
            out.append((best[0], p * 16 + best[1] - LOWEST_SHIFT, best[2], best[3]))
        return out

    def frame(self, samples):
        _err, head, data, self.before = min(self.ways(samples), key=lambda way: way[0])
        return bytes((head,)) + data

    def encode(self, samples):
        samples = list(samples)
        samples += [0] * (-len(samples) % XA_SAMPLES)
        return b''.join(self.frame(samples[at:at + XA_SAMPLES]) for at in range(0, len(samples), XA_SAMPLES))

    @staticmethod
    def play(frame, before):
        c1, c2 = PREDICTORS[frame[0] >> 4]
        step = 1 << (20 - (frame[0] & 15))
        s1, s2 = before
        out = []
        for i in range(XA_BYTES - 1):
            for nibble in (frame[1 + i] >> 4, frame[1 + i] & 15):
                out.append(((nibble - 16 * (nibble > 7)) * step + (s1 * c1 + s2 * c2)) >> 8)
                s2, s1 = s1, out[-1]
        return out, (s1, s2)

def _played(data, first, frames):
    out, before = [], (0, 0)
    for at in range(first * XA_BYTES, (first + frames) * XA_BYTES, XA_BYTES):
        samples, before = Xa.play(data[at:at + XA_BYTES], before)
        out += samples
    return out

def _loop_end(data, skip, frames, start):
    into = start // XA_SAMPLES
    behind = max(into - 3, 0)
    opening = _played(data, skip + behind, into - behind + 1)[start - behind * XA_SAMPLES]
    tail = _played(data, skip + frames - 6, 6)[4 * XA_SAMPLES:]
    return (frames - 2) * XA_SAMPLES + min(range(len(tail)), key=lambda i: (abs(tail[i] - opening), -i))

class Field:

    def __init__(self, bank, pos):
        self.bank, self.pos = bank, pos

    @property
    def tag(self):
        return self.bank.raw[self.pos]

    @property
    def value(self):
        return int.from_bytes(self.bank.raw[self.pos + 2:self.pos + 2 + self.bank.raw[self.pos + 1]], 'big')

    @property
    def end(self):
        return self.pos + 2 + self.bank.raw[self.pos + 1]

class Sound:

    def __init__(self, slot, number):
        self.slot, self.number = slot, number
        self.fields = []

    bank = property(lambda self: self.slot.bank)

    def value(self, tag):
        for f in self.fields:
            if f.tag == tag:
                return f.value
        return None

    count = property(lambda self: self.value(COUNT))
    rate = property(lambda self: RATE_WHEN_UNTAGGED if self.value(RATE) is None else self.value(RATE))

    @property
    def loop(self):
        start, end = self.value(LOOP_START), self.value(LOOP_END)
        if start is None and end is None:
            return None
        return (0 if start is None else start, self.count - 1 if end is None else end)

    @property
    def codec(self):
        codec = self.value(CODEC)
        if codec == 9:
            return 'mt'
        return 'xa' if codec == 7 or self.value(XA_FLAG) is not None else 'pcm'

    @property
    def data(self):
        size = {'xa': -(-self.count // XA_SAMPLES) * XA_BYTES, 'pcm': 2 * self.count}.get(self.codec, 0)
        at = self.value(DATA_AT)
        return bytes(self.bank.raw[at:at + size])

class Slot:

    def __init__(self, bank, number, pos):
        self.bank, self.number, self.pos = bank, number, pos
        raw = bank.raw
        assert raw[pos:pos + 2] == b'PT', raw[pos:pos + 4]
        p = pos + (8 if raw[pos + 3] & 2 else 4)
        self.own, self.sounds, opened = [], [], None
        while raw[p] != END:
            if raw[p] == SOUND:
                opened = Sound(self, len(self.sounds))
                p += 1
            elif raw[p] == AGAIN:
                opened = None
                p += 1
            else:
                f = Field(bank, p)
                p = f.end
                if opened is None:
                    self.own.append(f)
                else:
                    opened.fields.append(f)
                    if f.tag == SOUND_END:
                        self.sounds.append(opened)
                        opened = None

    def by_tag(self):
        out = {}
        for f in self.own:
            out[f.tag] = f.value
        return out

    def value(self, tag):
        return self.by_tag().get(tag)

    def carried(self, tags):
        return sorted((tag, value) for tag, value in self.by_tag().items() if tag in tags)

class Bank:

    @classmethod
    def from_raw(cls, raw):
        self = cls.__new__(cls)
        self._init(raw)
        return self

    def __init__(self, data):
        self._init(bytearray(refpack.decompress(data) if data[1:2] == b'\xfb' else data))

    def _init(self, raw):
        self.raw = raw
        assert raw[:4] == SIGNATURE, raw[:4]
        self.version = raw[4]
        self.nslots = int.from_bytes(raw[6:8], 'little')
        self.data_at, self.data_size = struct.unpack_from('<II', raw, 8)
        self.word10 = bytes(raw[0x10:0x14])
        table = TABLE if self.version >= 4 else TABLE - 8
        self.slots = []
        for number in range(self.nslots):
            at = table + 4 * number
            distance = int.from_bytes(raw[at:at + 4], 'little')
            self.slots.append(Slot(self, number, at + distance) if distance else None)

def load_bank(path):
    with open(path, 'rb') as f:
        return Bank(f.read())

def _item(tag, value, width=None):
    if width is None:
        width = 0 if value == 0 else value.bit_length() // 8 + 1
    return bytes((tag, width)) + value.to_bytes(width, 'big')

class NewSound:

    def __init__(self, count, rate, data, loop=None, rate_tagged=True):
        self.count, self.rate, self.data = count, rate, data
        self.loop, self.rate_tagged = loop, rate_tagged

    @classmethod
    def of(cls, sound, loop):
        if sound.codec == 'mt':
            raise ValueError('slot %d: MicroTalk speech, which no stock bank holds - it cannot go in as it is' % sound.slot.number)
        if sound.codec == 'pcm':
            data = Xa().encode(struct.unpack('<%dh' % sound.count, sound.data))
        else:
            data = sound.data
        return cls(sound.count, sound.rate, data, (sound.loop or (0, sound.count - 1)) if loop else None,
                   sound.value(RATE) is not None)

    def cut(self, frames):
        skip = 0
        if self.loop and self.loop[0] >= (frames - 1) * XA_SAMPLES:
            skip = (self.loop[0] - XA_SAMPLES) // XA_SAMPLES
        frames = min(frames, len(self.data) // XA_BYTES - skip)
        count = frames * XA_SAMPLES
        loop = None
        if self.loop:
            start, end = self.loop[0] - skip * XA_SAMPLES, self.loop[1] - skip * XA_SAMPLES
            loop = (start, _loop_end(self.data, skip, frames, start) if end >= count else end)
        return NewSound(count, self.rate, self.data[skip * XA_BYTES:(skip + frames) * XA_BYTES], loop,
                        self.rate_tagged)

class NewBank:

    def __init__(self, sound, slot=(), word10=b'\xff\xff\xff\xff'):
        self.sound, self.slot, self.word10 = sound, list(slot), word10

    @classmethod
    def of(cls, sound, loop, carried):
        return cls(NewSound.of(sound, loop), sound.slot.carried(carried), sound.bank.word10)

    def tobytes(self):
        pt = bytearray(b'PT\0\0')
        for tag, value in self.slot:
            pt += _item(tag, value)
        pt += bytes((SOUND,)) + _item(XA_FLAG, 1) + _item(COUNT, self.sound.count)
        if self.sound.rate_tagged:
            pt += _item(RATE, self.sound.rate)
        if self.sound.loop is not None:
            pt += _item(LOOP_START, self.sound.loop[0]) + _item(LOOP_END, self.sound.loop[1])
        offset_at = len(pt) + 2
        pt += _item(DATA_AT, 0, 4) + _item(SOUND_END, 0, 4) + bytes((END,))
        data_at = _align(TABLE + 4 + len(pt))
        struct.pack_into('>I', pt, offset_at, data_at)
        data = self.sound.data + b'\0' * (-len(self.sound.data) % 16)
        head = struct.pack('<4sBBHIIII', SIGNATURE, 4, 0, 1, data_at, len(data),
                           int.from_bytes(self.word10, 'little'), 4)
        return head + bytes(pt).ljust(data_at - TABLE - 4, b'\0') + data

    def within(self, limit):
        if len(self.tobytes()) <= limit:
            return self
        data_at = struct.unpack_from('<I', self.tobytes(), 8)[0]
        frames = (limit // 16 * 16 - data_at) // XA_BYTES
        bank = NewBank(self.sound.cut(frames), self.slot, self.word10)
        while len(bank.tobytes()) > limit:
            frames -= 1
            bank = NewBank(self.sound.cut(frames), self.slot, self.word10)
        return bank

class TramBanks:

    def __init__(self, folder):
        self.folder = folder
        self.banks = {}

    @classmethod
    def beside(cls, track_dir):
        folder = os.path.normpath(os.path.join(os.path.abspath(track_dir), '..', '..', 'AUDIO', 'SFX'))
        return cls(folder) if os.path.exists(donors.file(folder, 'TRAM%02d.BNK' % BANK_OF[0])) else None

    def bank(self, index):
        if index not in self.banks:
            path = donors.file(self.folder, 'TRAM%02d.BNK' % BANK_OF[index])
            self.banks[index] = load_bank(path) if os.path.exists(path) else None
        return self.banks[index]

    def sound(self, index, slot, variant=0):
        bank = self.bank(index)
        if bank is None or slot >= len(bank.slots) or bank.slots[slot] is None or variant >= len(bank.slots[slot].sounds):
            return None
        return bank.slots[slot].sounds[variant]

    def sound_for(self, key):
        track, slot, variant, _kind = key[1:].split('/')
        return self.sound(int(key[1:3]), int(slot[1:]), int(variant[1:]))

class Entry:

    def __init__(self, viv, pos):
        self.viv, self.pos = viv, pos

    start = property(lambda self: struct.unpack_from('>I', self.viv.raw, self.pos)[0])
    size = property(lambda self: struct.unpack_from('>I', self.viv.raw, self.pos + 4)[0])
    end = property(lambda self: self.viv.raw.index(b'\0', self.pos + 8) + 1)

    @property
    def name(self):
        return bytes(self.viv.raw[self.pos + 8:self.end - 1]).decode('latin1')

    @property
    def number(self):
        digits = re.search(r'(\d+)\.bnk$', self.name, re.I)
        return int(digits.group(1)) if digits else None

    data = property(lambda self: bytes(self.viv.raw[self.start:self.start + self.size]))

class Viv:

    @classmethod
    def from_raw(cls, raw):
        self = cls.__new__(cls)
        self._init(raw)
        return self

    def __init__(self, data):
        self._init(bytearray(data))

    def _init(self, raw):
        self.raw = raw
        assert raw[:4] == ARCHIVE_MAGIC, raw[:4]
        self.size, self.count, self.data_at = struct.unpack_from('>3I', raw, 4)
        self.entries = []
        pos = 16
        for _ in range(self.count):
            self.entries.append(Entry(self, pos))
            pos = self.entries[-1].end

    @classmethod
    def build(cls, entries):
        data_at = _align(16 + sum(9 + len(name.encode('latin1')) for name, _b in entries), 4)
        out = bytearray(ARCHIVE_MAGIC + struct.pack('>III', 0, len(entries), data_at))
        at = data_at
        for name, blob in entries:
            out += struct.pack('>II', at, len(blob)) + name.encode('latin1') + b'\0'
            at += len(blob)
        out += b'\0' * (data_at - len(out))
        for _name, blob in entries:
            out += blob
        struct.pack_into('>I', out, 4, len(out))
        return cls.from_raw(out)

    def tobytes(self):
        return bytes(self.raw)

    def names(self):
        return [e.name for e in self.entries]

    def __contains__(self, name):
        return name in self.names()

    def __getitem__(self, name):
        return next(e for e in self.entries if e.name == name).data

    def numbers(self):
        return {e.number for e in self.entries if e.number is not None}

    @property
    def largest(self):
        return max(e.size for e in self.entries)

    def banks(self):
        out = []
        for e in self.entries:
            data = e.data
            if data[1:2] == b'\xfb':
                data = refpack.decompress(data)
            if data[:4] == SIGNATURE:
                out.append((e.name, Bank.from_raw(bytearray(data))))
        return out

    def carried_slot_fields(self):
        census, slots = collections.Counter(), 0
        for _name, bank in self.banks():
            for slot in bank.slots:
                if slot is not None and slot.sounds:
                    slots += 1
                    census.update(f.tag for f in slot.own)
        return tuple(sorted(tag for tag, n in census.items() if n >= TAG_SHARE * slots))

def unused_runs(numbers, shortest=FREE_RUN):
    runs, first = [], None
    for n in range(1001):
        if n < 1000 and n not in numbers:
            first = n if first is None else first
            continue
        if first is not None and n - first >= shortest:
            runs.append((first, n - 1))
        first = None
    return runs

def load_viv(path):
    with open(path, 'rb') as f:
        return Viv(f.read())

def sound_key(index, slot, variant, loop):
    return 'T%02d/s%d/v%d/%s' % (index, slot, variant, 'loop' if loop else 'once')

def bank_file(key, number):
    _track, slot, variant, _kind = key[1:].split('/')
    return 'hs%ss%sv%s_%03d.bnk' % (key[1:3], slot[1:], variant[1:], number)

class BankNumbers:

    NAMED = re.compile(r'hs(\d+)s(\d+)v(\d+)_(\d+)\.bnk')

    def __init__(self, viv):
        self.viv = viv
        self.numbers = {}
        for e in viv.entries:
            m = self.NAMED.fullmatch(e.name)
            if m and e.data[:4] == SIGNATURE:
                sound = Bank.from_raw(bytearray(e.data)).slots[0].sounds[0]
                self.numbers[sound_key(int(m.group(1)), int(m.group(2)), int(m.group(3)), sound.loop is not None)] = int(m.group(4))
        self.held = set(viv.numbers())

    def give(self, keys):
        others = {e.number for e in self.viv.entries if not self.NAMED.fullmatch(e.name)}
        free = (n for first, last in unused_runs(others) for n in range(first, last + 1))
        for key in sorted(keys):
            if key not in self.numbers:
                self.numbers[key] = next(n for n in free if n not in self.held)
                self.held.add(self.numbers[key])
        return {key: self.numbers[key] for key in keys}

class Element:

    def __init__(self, position, bank, reach, full, label, wait=0, wait_rnd=0, vol=100, kind=0):
        self.position, self.bank, self.reach, self.full = position, bank, reach, full
        self.label, self.wait, self.wait_rnd, self.vol, self.kind = label, wait, wait_rnd, vol, kind

    def text(self):
        return ('AUDIO_ELEMENT 4\r\n%.6f %.6f %.6f\r\n%d %d %.6f %.6f %d %d 0 0 0 -1 %d 0\r\n%s\r\n'
                % (self.position[0], self.position[1], self.position[2], self.kind, self.bank, self.reach, self.full,
                   self.wait, self.wait_rnd, self.vol, self.label))

class Placed:

    def __init__(self, label, position, reach, full, index, sound, loop, wait=0, wait_rnd=0, vol=100):
        self.label, self.position, self.reach, self.full = label, position, reach, full
        self.index, self.sound, self.loop = index, sound, loop
        self.wait, self.wait_rnd, self.vol = wait, wait_rnd, vol

    key = property(lambda self: sound_key(self.index, self.sound.slot.number, self.sound.number, self.loop))

    def element(self, number):
        return Element(self.position, number, self.reach, self.full, self.label, self.wait, self.wait_rnd, self.vol)

ZONE_STEP_M, ZONE_REACH_M, ZONE_FULL_M = 45.0, 60.0, 30.0
SOURCE_REACH_M, SOURCE_FULL_M = 55.0, 27.0
PERIOD_WAIT = 16

def parse_sounds(lines):
    zones = []
    for line in lines:
        words = line.partition('#')[0].split()
        if len(words) >= 6 and words[0] == 'loop':
            first, last, slot, side, volume = (int(x) for x in words[1:6])
            zones.append({'start': first, 'end': last, 'slot': slot, 'side': side, 'volume': volume})
    return zones

def sound_sources(frd):
    def u32(at):
        return struct.unpack_from('<I', frd, at)[0]

    at = 28
    nblk = u32(at) + 1
    at += 8 + 84 * u32(at + 4)
    heads, at = at, at + 1512 * nblk
    out = []
    for b in range(nblk):
        h = heads + 1512 * b
        nvert, npolys, nxobj, npolyobj = u32(h + 88), u32(h + 1412), u32(h + 1448), u32(h + 1456)
        at += 16 * nvert + 24 * npolys + 20 * (nxobj + npolyobj)
        for _ in range(u32(h + 1464)):
            x, y, z, word = struct.unpack_from('<3iI', frd, at)
            at += 16
            out.append((x / 65536.0, y / 65536.0, z / 65536.0, word & 0xFFFF, word >> 16 == 1))
        at += 16 * u32(h + 1472)
        for i in range(11):
            at += 13 * u32(h + 4 * i)
        for i in range(4):
            n = u32(h + 1380 + 8 * i)
            objs = [(u32(at + 52 * j), u32(at + 52 * j + 32), u32(at + 52 * j + 44)) for j in range(n)]
            at += 52 * n
            for typ, nv, npoly in objs:
                if typ == 3:
                    at += 8 + 20 * struct.unpack_from('<H', frd, at + 4)[0]
                elif typ == 6:
                    at += 72
                at += 16 * nv + 13 * npoly
    return out

class TrackSounds:

    SLICE_M = 4.6

    def __init__(self, track_dir, trams, frame, vroad, zones, index):
        self.index = index
        self.sounds = {}
        for slot in sorted({z['slot'] for z in zones} | {s[3] for s in sound_sources(open(source.path(track_dir, 'TR.FRD'), 'rb').read())}):
            sound = trams.sound(index, slot)
            if sound is not None:
                self.sounds[slot] = sound
        self.placed = self._chains(frame, vroad, zones) + self._sources(track_dir, frame)

    def _chains(self, frame, vroad, zones):
        out = []
        for z in zones:
            if z['slot'] not in self.sounds:
                continue
            first, last = max(0, z['start']), min(len(vroad) - 1, z['end'])
            for i in range(first, last + 1, max(1, int(ZONE_STEP_M / self.SLICE_M))):
                v = vroad[i]
                p = (v.ref[0] + v.right[0] * z['side'] * 8.0, v.ref[1] + 2.0, v.ref[2] + v.right[2] * z['side'] * 8.0)
                out.append(Placed('loop s%d @%d' % (z['slot'], z['start']), frame.point(p), ZONE_REACH_M, ZONE_FULL_M,
                                  self.index, self.sounds[z['slot']], True, vol=min(100, z['volume'] * 100 // 127)))
        return out

    def _sources(self, track_dir, frame):
        out = []
        for x, y, z, slot, periodic in sound_sources(open(source.path(track_dir, 'TR.FRD'), 'rb').read()):
            if slot not in self.sounds:
                continue
            pos = frame.point((x, y + 1.0, z))
            if periodic:
                out.append(Placed('spot s%d' % slot, pos, SOURCE_REACH_M, SOURCE_FULL_M, self.index, self.sounds[slot], False,
                                  PERIOD_WAIT, PERIOD_WAIT))
            else:
                out.append(Placed('spot s%d lp' % slot, pos, SOURCE_REACH_M, SOURCE_FULL_M, self.index, self.sounds[slot], True))
        return out

    def keys(self):
        return {p.key for p in self.placed}

    def scene(self, numbers):
        return ''.join(p.element(numbers[p.key]).text() for p in self.placed)

def install_ambience(nfs4_dir, stock_root, mod_root, frame, vroad, scn_path, log=print, sound=None, loops=None):
    trams = TramBanks.beside(nfs4_dir)
    if trams is None:
        log('ambience: no NFS4 sound banks found - skipped')
        return
    if sound is None or sound < 0:
        log('ambience: skipped - the track\'s preset names no sound index')
        return
    track = TrackSounds(nfs4_dir, trams, frame, vroad, parse_sounds(loops or ()), sound)
    installed = load_viv(os.path.join(mod_root, 'GameData', 'Sounds', 'track.viv'))
    bank_numbers = BankNumbers(installed)
    numbers = bank_numbers.give(track.keys())
    viv = installed
    if bank_numbers.numbers or any(BankNumbers.NAMED.fullmatch(e.name) for e in installed.entries):
        stock = os.environ.get('US_STOCK_SOUNDS') or os.path.join(stock_root, 'GameData', 'Sounds', 'track.viv')
        viv = load_viv(stock)
    carried = viv.carried_slot_fields()
    limit = viv.largest
    banks = {key: NewBank.of(trams.sound_for(key), key.endswith('/loop'), carried) for key in bank_numbers.numbers}
    fitted = {key: bank.within(limit) for key, bank in banks.items()}
    added = [(bank_file(key, bank_numbers.numbers[key]), fitted[key].tobytes()) for key in sorted(fitted)]
    out = Viv.build([(e.name, e.data) for e in viv.entries] + added)
    with open(os.path.join(mod_root, 'GameData', 'Sounds', 'track.viv'), 'wb') as f:
        f.write(out.tobytes())
    if track.placed:
        with open(scn_path, 'a', newline='') as f:
            f.write(track.scene(numbers))
    chains = sum(1 for p in track.placed if p.loop and p.label.startswith('loop '))
    cut = sum(1 for key in fitted if fitted[key] is not banks[key])
    log('ambience: %d loop chains, %d sound sources; track.viv: %d banks of ours, %.1f MB%s' % (
        chains, len(track.placed) - chains, len(added), len(out.raw) / 1e6,
        ', %d cut to the stock cache' % cut if cut else ''))
