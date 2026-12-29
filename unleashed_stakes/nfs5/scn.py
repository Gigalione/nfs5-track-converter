import re

_HEAD = re.compile(r'^[A-Z]+_ELEMENT\b')

def split_elements(text):
    lines = text.split('\r\n')
    pre, els = [], []
    for ln in lines:
        if _HEAD.match(ln):
            els.append((ln.split('_ELEMENT')[0], [ln]))
        elif els:
            els[-1][1].append(ln)
        else:
            pre.append(ln)
    return pre, els

def drop_kinds(text, kinds):
    pre, els = split_elements(text)
    out = list(pre)
    for kind, lines in els:
        if kind not in kinds:
            out += lines
    return '\r\n'.join(out)
