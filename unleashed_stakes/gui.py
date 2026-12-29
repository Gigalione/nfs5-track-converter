import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import app

class Window:
    def __init__(self, master):
        self.master = master
        self.rows, self.names, self.vars = [], {}, {}
        master.title('Unleashed Stakes - NFS4 to NFS5 track converter')
        master.geometry('760x560')
        master.minsize(640, 460)
        self.nfs4 = tk.StringVar()
        self.nfs5 = tk.StringVar()
        top = ttk.Frame(master, padding=10)
        top.pack(fill='x')
        for i, (label, var) in enumerate((('Need For Speed 4 (High Stakes) folder (install or CD):', self.nfs4),
                                          ('Need For Speed 5 (Porsche Unleashed) folder (the game must be closed):', self.nfs5))):
            ttk.Label(top, text=label).grid(row=i, column=0, sticky='w', pady=3)
            ttk.Entry(top, textvariable=var, width=60).grid(row=i, column=1, padx=6, sticky='we')
            ttk.Button(top, text='Browse...', command=lambda v=var: self.browse(v)).grid(row=i, column=2)
        ttk.Button(top, text='Scan', command=self.scan).grid(row=2, column=1, sticky='w', padx=6, pady=4)
        top.columnconfigure(1, weight=1)
        mid = ttk.Frame(master, padding=(10, 0))
        mid.pack(fill='both', expand=True)
        self.list = tk.Listbox(mid, selectmode='multiple', activestyle='none', height=10)
        self.list.pack(side='left', fill='both', expand=True)
        self.list.insert('end', 'Choose the two folders above, then Scan.')
        bb = ttk.Frame(mid, padding=(8, 0))
        bb.pack(side='left', fill='y')
        ttk.Button(bb, text='All', command=lambda: self.list.selection_set(0, 'end')).pack(fill='x', pady=2)
        ttk.Button(bb, text='None', command=lambda: self.list.selection_clear(0, 'end')).pack(fill='x', pady=2)
        ttk.Button(bb, text='Install', command=self.start).pack(fill='x', pady=10)
        ttk.Button(bb, text='Uninstall', command=self.remove).pack(fill='x', pady=2)
        ttk.Label(bb, text='Pristine copies of the game\nfiles it replaces are kept in\n"unleashed_stakes_backup";\nUninstall puts them back.',
                  justify='left', wraplength=150).pack(fill='x', pady=6)
        self.status = tk.StringVar(value='')
        ttk.Label(master, textvariable=self.status, padding=(10, 0)).pack(fill='x')
        self.out = tk.Text(master, height=12, wrap='word', state='disabled', font=('Consolas', 9))
        self.out.pack(fill='both', expand=True, padx=10, pady=10)
        self.q = queue.Queue()
        master.after(100, self.poll)

    def browse(self, var):
        d = filedialog.askdirectory(title='Choose a folder')
        if d:
            var.set(d)
            if var is self.nfs4:
                self.scan()

    def log(self, line):
        self.q.put(line)

    def scan(self):
        self.rows, self.vars, self.names = [], {}, {}
        self.list.delete(0, 'end')
        if not self.nfs4.get():
            return
        data, rows = app.scan(self.nfs4.get())
        if data is None:
            messagebox.showerror('Unleashed Stakes', 'No TRACKS folder found under\n%s\n\nGive the game\'s install folder or the CD root.' % self.nfs4.get())
            return
        self.rows = rows
        known = [r for r in rows if r['known']]
        self.names = app.track_names(self.nfs4.get(), [r['slug'] for r in known])
        if not rows:
            self.list.insert('end', 'No tracks found.')
        for r in rows:
            name = self.names.get(r['slug'], r['folder'])
            self.list.insert('end', '%s   (%s)%s' % (name, r['folder'], '' if r['known'] else '   - not recognised'))
            if r['known']:
                self.list.selection_set('end')
        self.status.set('%d of %d tracks recognised' % (len(known), len(rows)))

    def start(self):
        if not self.nfs5.get() or not os.path.isdir(self.nfs5.get()):
            messagebox.showerror('Unleashed Stakes', 'Choose the Need For Speed 5 folder first.')
            return
        sel = [i for i in self.list.curselection() if i < len(self.rows) and self.rows[i]['known']]
        if not sel:
            messagebox.showerror('Unleashed Stakes', 'Scan first, then select at least one recognised track.')
            return
        missing = app.check_nfs5(self.nfs5.get())
        if missing:
            messagebox.showerror('Unleashed Stakes', 'That does not look like a Need For Speed 5 (Porsche Unleashed) folder. Missing:\n  ' + '\n  '.join(missing))
            return
        todo = [self.rows[i] for i in sel]
        again = False
        had = app.installed(os.path.abspath(self.nfs5.get()))
        if {r['slug'] for r in todo} & set(had.values()):
            if not messagebox.askyesno('Unleashed Stakes', 'Some of these tracks are already installed.\n\nThe game\'s own files are restored from the backup first, then every\ninstalled track goes in again (selected or not).\n\nContinue?'):
                return
            again = True
        if not messagebox.askyesno('Unleashed Stakes', 'Install %d track(s) into\n%s\n\nClose the game before you continue.' % (len(todo), self.nfs5.get())):
            return
        self.out.configure(state='normal')
        self.out.delete('1.0', 'end')
        self.out.configure(state='disabled')
        self.status.set('installing ...')
        threading.Thread(target=self.run, args=(todo, again), daemon=True).start()

    def remove(self):
        if not self.nfs5.get() or not os.path.isdir(self.nfs5.get()):
            messagebox.showerror('Unleashed Stakes', 'Choose the Need For Speed 5 folder first.')
            return
        if not messagebox.askyesno('Unleashed Stakes', 'Remove the installed tracks from\n%s\n\nThe game\'s own files are put back from the backup.\nClose the game before you continue.' % self.nfs5.get()):
            return
        self.status.set('uninstalling ...')
        threading.Thread(target=self.run_remove, daemon=True).start()

    def run_remove(self):
        try:
            app.uninstall(self.nfs5.get(), log=self.log)
        except Exception as e:
            self.log('FAILED: %s' % e)
        self.q.put(None)

    def run(self, todo, again):
        try:
            ok, failed = app.install(self.nfs5.get(), todo, self.names, log=self.log, again=again,
                                     known=[r for r in self.rows if r['known']])
            self.log('installed %d of %d tracks%s' % (len(ok), len(todo), ', %d FAILED' % len(failed) if failed else ''))
        except Exception as e:
            self.log('FAILED: %s' % e)
        self.q.put(None)

    def poll(self):
        done = False
        try:
            while True:
                item = self.q.get_nowait()
                if item is None:
                    done = True
                    continue
                self.out.configure(state='normal')
                self.out.insert('end', item + '\n')
                self.out.see('end')
                self.out.configure(state='disabled')
        except queue.Empty:
            pass
        if done:
            self.status.set('finished')
        self.master.after(100, self.poll)

def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use('vista')
    except tk.TclError:
        pass
    Window(root)
    root.mainloop()

if __name__ == '__main__':
    main()
