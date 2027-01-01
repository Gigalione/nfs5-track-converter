import os

def path(folder, name):
    low = name.lower()
    for f in os.listdir(folder) if os.path.isdir(folder) else []:
        if f.lower() == low:
            return os.path.join(folder, f)
    return os.path.join(folder, name)
