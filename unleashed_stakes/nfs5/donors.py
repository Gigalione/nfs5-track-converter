import os

NAMES = {}

def stem(role):
    return NAMES.get(role, role)

def sky(role):
    return NAMES.get(role, role)

def set_names(names):
    NAMES.update(names)

def file(folder, name):
    p = os.path.join(folder, name)
    if os.path.exists(p):
        return p
    low = name.lower()
    try:
        for f in os.listdir(folder):
            if f.lower() == low:
                return os.path.join(folder, f)
    except OSError:
        pass
    return p
