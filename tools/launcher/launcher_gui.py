# -*- coding: utf-8 -*-
"""YOLOv4-Tiny 超声散斑 FPGA —— 图形化一键启动（仓库版）

设计原则：
  * 代码里没有任何本机绝对路径：仓库根目录由本文件位置推出，
    各动作的完整命令写在同目录 actions.json 里，用 {repo}/{py} 占位。
  * 底层只调用仓库自带脚本（board/scripts、build），不重复实现逻辑。
  * 换机器只要装好 Python / PowerShell，动作列表照旧可用；
    缺 Vivado / SDK 时对应动作会直接报错，其它动作不受影响。

用法：
  python launcher_gui.py                 # 打开窗口
  python launcher_gui.py --selftest      # 建窗 1.5 秒后自动关闭
  python launcher_gui.py --list          # 列出动作
  python launcher_gui.py --run selfcheck # 不开窗，命令行跑某个动作
    --run render --arg "log 图片目录 输出目录"
"""

import json
import os
import queue

import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
ACTIONS_FILE = os.path.join(HERE, 'actions.json')
LOG_DIR = os.path.join(REPO, 'board', 'logs')
RESULTS_DIR = os.path.join(REPO, 'rendered_results')

PY = sys.executable
PYW = os.path.join(os.path.dirname(PY), 'pythonw.exe')
if not os.path.isfile(PYW):
    PYW = PY
PWSH = 'powershell.exe'

FONT = ('Microsoft YaHei UI', 10)
FONT_T = ('Microsoft YaHei UI', 16, 'bold')
FONT_MONO = ('Consolas', 10)


def find_xsct():
    """按 环境变量 → PATH → 常见安装目录 的顺序找 xsct.bat（找不到返回空串）。"""
    for name in ('XILINX_XSCT', 'XILINX_SDK'):
        v = os.environ.get(name, '')
        if v:
            for cand in (v, os.path.join(v, 'bin', 'xsct.bat')):
                if os.path.isfile(cand):
                    return cand
    for base in (os.environ.get('XILINX_SDK', ''), r'C:\Xilinx\SDK'):
        if base and os.path.isdir(base):
            for sub in sorted(os.listdir(base), reverse=True):
                cand = os.path.join(base, sub, 'bin', 'xsct.bat')
                if os.path.isfile(cand):
                    return cand
    from shutil import which
    return which('xsct.bat') or which('xsct') or ''


def load_actions():
    with open(ACTIONS_FILE, encoding='utf-8') as fh:
        data = json.load(fh)
    return data.get('actions', [])


def split_args(text):
    """按空格切分参数，双引号内不切；保留反斜杠（Windows 路径）。"""
    out, cur, quoted = [], '', False
    for ch in text:
        if ch == '"':
            quoted = not quoted
            continue
        if ch.isspace() and not quoted:
            if cur:
                out.append(cur)
                cur = ''
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def build_argv(action, arg_text=''):
    """把 actions.json 里的 cmd 模板展开成真实参数列表。"""
    tokens = []
    for t in action.get('cmd', []):
        t = (t.replace('{repo}', REPO).replace('{py}', PY)
              .replace('{pythonw}', PYW).replace('{pysh}', PWSH))
        tokens.append(t)
    if '{arg}' in tokens:
        idx = tokens.index('{arg}')
        extra = split_args(arg_text) if arg_text.strip() else []
        tokens = tokens[:idx] + extra + tokens[idx + 1:]
    return tokens


def open_folder(path):
    """打开文件夹；壳层 API 被拒时退回 explorer 子进程。返回 (ok, detail)。"""
    import ctypes
    path = os.path.normpath(path)
    try:
        os.makedirs(path, exist_ok=True)
    except Exception as exc:
        return False, '目录不可用：%s' % exc
    try:
        from ctypes import wintypes
        shell32 = ctypes.WinDLL('shell32', use_last_error=True)
        ole32 = ctypes.WinDLL('ole32')
        shell32.ILCreateFromPathW.restype = ctypes.c_void_p
        shell32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
        shell32.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, wintypes.UINT,
                                                       ctypes.c_void_p, wintypes.DWORD]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        try:
            ole32.CoInitialize(None)
        except Exception:
            pass
        pidl = shell32.ILCreateFromPathW(path)
        if pidl:
            try:
                if shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0) == 0:
                    return True, 'SHOpenFolderAndSelectItems'
            finally:
                ole32.CoTaskMemFree(pidl)
    except Exception:
        pass
    try:
        flags = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
        subprocess.Popen(['explorer.exe', path], creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True, 'explorer.exe'
    except Exception as exc:
        return False, str(exc)


class Runner(object):
    def __init__(self):
        self.q = queue.Queue()
        self.proc = None

    def start(self, argv, cwd):
        env = dict(os.environ)
        env['PYTHONIOENCODING'] = 'utf-8'
        self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=0x08000000)
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def _pump(self, proc):
        try:
            for raw in iter(proc.stdout.readline, b''):
                self.q.put(('out', raw))
        except Exception:
            pass
        try:
            proc.wait()
        except Exception:
            pass
        self.q.put(('end', proc.returncode))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            subprocess.call(['taskkill', '/PID', str(self.proc.pid), '/T', '/F'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def decode(raw):
    return raw.decode('utf-8', 'replace').rstrip('\r\n')


class App(object):
    def __init__(self, root):
        self.root = root
        self.actions = load_actions()
        self.runner = Runner()
        self.busy = False
        self.cur = self.actions[0] if self.actions else None
        root.title('YOLOv4-Tiny 超声散斑 · 一键启动（仓库版）')
        root.geometry('1040x680+40+20')
        root.minsize(900, 560)
        self._top()
        self._bottom()
        body = ttk.Frame(root, padding=(10, 0))
        body.pack(fill='both', expand=True)
        self._left(body)
        self._right(body)

    # ---------- 布局 ----------
    def _top(self):
        bar = ttk.Frame(self.root, padding=(12, 10, 12, 6))
        bar.pack(fill='x')
        ttk.Label(bar, text='一键启动', font=FONT_T).pack(side='left')
        ttk.Label(bar, text='动作由 actions.json 描述 · 全部命令相对仓库根目录',
                  font=FONT).pack(side='left', padx=12)
        ttk.Button(bar, text='刷新', width=8, command=self.reload).pack(side='right')
        info = '仓库：%s     Python：%s' % (REPO, PY)
        xsct = find_xsct()
        info += '\nJTAG/SDK：%s' % (xsct or '未找到（JTAG 动作不可用，SD 启动不受影响）')
        ttk.Label(self.root, text=info, font=FONT, justify='left',
                  padding=(14, 0, 14, 6)).pack(fill='x')

    def _left(self, parent):
        box = ttk.LabelFrame(parent, text='选择动作', padding=6)
        box.pack(side='left', fill='y', padx=(0, 10))
        self.lb = tk.Listbox(box, width=34, font=FONT, activestyle='none', exportselection=False)
        self.lb.pack(fill='both', expand=True)
        for i, a in enumerate(self.actions):
            self.lb.insert('end', '%d) %s' % (i + 1, a.get('title', a.get('key'))))
        self.lb.bind('<<ListboxSelect>>', self._on_pick)
        self.lb.bind('<Double-1>', lambda e: self.start_run())
        self.lb.selection_set(0)

    def _right(self, parent):
        box = ttk.Frame(parent)
        box.pack(side='left', fill='both', expand=True)
        self.lbl_desc = ttk.Label(box, text='', font=FONT, wraplength=620, justify='left')
        self.lbl_desc.pack(fill='x', pady=(0, 6))
        row = ttk.Frame(box)
        row.pack(fill='x', pady=(0, 6))
        ttk.Label(row, text='参数（动作里带 {arg} 时填这里）：', font=FONT).pack(side='left')
        self.ent_arg = ttk.Entry(row, font=FONT)
        self.ent_arg.pack(side='left', fill='x', expand=True, padx=6)
        btns = ttk.Frame(box)
        btns.pack(fill='x', pady=(0, 6))
        self.btn_run = ttk.Button(btns, text='▶ 运行', width=10, command=self.start_run)
        self.btn_run.pack(side='left')
        self.btn_stop = ttk.Button(btns, text='■ 停止', width=10, command=self.stop_run, state='disabled')
        self.btn_stop.pack(side='left', padx=6)
        ttk.Button(btns, text='打开日志目录', width=14, command=self.open_logs).pack(side='left', padx=6)
        ttk.Button(btns, text='打开结果目录', width=14, command=self.open_results).pack(side='left')
        self.txt = tk.Text(box, wrap='none', background='#1e1e1e', foreground='#d4d4d4',
                           insertbackground='#d4d4d4', font=FONT_MONO, height=22)
        sb = ttk.Scrollbar(box, orient='vertical', command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.txt.tag_configure('ok', foreground='#4ec9b0')
        self.txt.tag_configure('warn', foreground='#dcdcaa')
        self.txt.tag_configure('err', foreground='#f48771')
        self.txt.configure(state='disabled')
        self._on_pick()

    def _bottom(self):
        bar = ttk.Frame(self.root, padding=(12, 6))
        bar.pack(fill='x', side='bottom')
        self.pb = ttk.Progressbar(bar, mode='indeterminate', length=180)
        self.pb.pack(side='left')
        self.lbl_status = ttk.Label(bar, text='就绪', font=FONT)
        self.lbl_status.pack(side='left', padx=10)
        ttk.Label(bar, text='双击左侧动作也可以直接运行', font=FONT).pack(side='right')

    # ---------- 交互 ----------
    def reload(self):
        self.actions = load_actions()
        self.lb.delete(0, 'end')
        for i, a in enumerate(self.actions):
            self.lb.insert('end', '%d) %s' % (i + 1, a.get('title', a.get('key'))))
        if self.actions:
            self.lb.selection_set(0)
            self._on_pick()

    def _on_pick(self, _evt=None):
        sel = self.lb.curselection()
        if not sel or sel[0] >= len(self.actions):
            return
        self.cur = self.actions[sel[0]]
        self.lbl_desc.configure(text='%s —— %s' % (self.cur.get('title', ''), self.cur.get('desc', '')))
        need = self.cur.get('needs', '')
        if need and not find_xsct():
            self.lbl_status.configure(text='缺少 %s：该动作会失败，别的动作不受影响' % need)
        else:
            self.lbl_status.configure(text='就绪')

    def append(self, text, tag=None):
        self.txt.configure(state='normal')
        self.txt.insert('end', text, tag or ())
        self.txt.see('end')
        self.txt.configure(state='disabled')

    def start_run(self):
        if self.busy or not self.cur:
            return
        key = self.cur.get('key', '')
        if self.cur.get('internal'):
            self.run_internal(key)
            return
        argv = build_argv(self.cur, self.ent_arg.get())
        if not argv:
            self.append('[ERROR] 这个动作没有命令\n', 'err')
            return
        self.append('\n> %s\n' % ' '.join('"%s"' % a if ' ' in a else a for a in argv))
        self.busy = True
        self.btn_run.configure(state='disabled')
        self.btn_stop.configure(state='normal')
        self.pb.start(40)
        self.lbl_status.configure(text='运行中…')
        self.runner.start(argv, REPO)
        self.root.after(120, self._poll)

    def stop_run(self):
        self.runner.stop()
        self.append('\n[INFO] 已请求停止\n', 'warn')

    def _poll(self):
        try:
            while True:
                kind, payload = self.runner.q.get_nowait()
                if kind == 'out':
                    line = decode(payload)
                    tag = 'err' if ('ERROR' in line or 'FAIL' in line or 'Traceback' in line) else (
                        'ok' if ('[PASS]' in line or 'OK' in line) else (
                            'warn' if ('WARN' in line or 'warning' in line.lower()) else None))
                    self.append(line + '\n', tag)
                elif kind == 'end':
                    self._on_end(payload)
                    return
        except queue.Empty:
            pass
        self.root.after(120, self._poll)

    def _on_end(self, code):
        self.busy = False
        self.btn_run.configure(state='normal')
        self.btn_stop.configure(state='disabled')
        self.pb.stop()
        ok = (code == 0)
        self.append('\n=== 结束：退出码 %s ===\n' % code, 'ok' if ok else 'err')
        self.lbl_status.configure(text='完成' if ok else '失败（退出码 %s）' % code)

    def run_internal(self, key):
        if key == 'open_logs':
            ok, detail = open_folder(LOG_DIR)
            self.append('[OK] 已打开日志目录（%s）\n' % detail if ok else
                        '[WARN] 打不开（%s），路径：%s\n' % (detail, LOG_DIR), 'ok' if ok else 'warn')
        elif key == 'open_results':
            ok, detail = open_folder(RESULTS_DIR)
            self.append('[OK] 已打开结果目录（%s）\n' % detail if ok else
                        '[WARN] 打不开（%s），路径：%s\n' % (detail, RESULTS_DIR), 'ok' if ok else 'warn')
        elif key == 'preview':
            self.preview()

    def preview(self):
        files = []
        if os.path.isdir(RESULTS_DIR):
            files = sorted((os.path.join(RESULTS_DIR, n) for n in os.listdir(RESULTS_DIR)
                            if n.startswith('result_img') and n.lower().endswith('.png')),
                           key=lambda p: int(''.join(c for c in os.path.basename(p) if c.isdigit()) or 0))
        if not files:
            messagebox.showinfo('预览', '还没有结果图：先跑一次渲染（动作 6）')
            return
        win = tk.Toplevel(self.root)
        win.title('结果预览 —— %s' % RESULTS_DIR)
        win.geometry('880x700+120+30')
        photo = {}
        state = {'i': 0}
        canvas = tk.Canvas(win, background='#1f1f1f', highlightthickness=0)
        canvas.pack(fill='both', expand=True, padx=8, pady=8)
        lbl = ttk.Label(win, text='', font=FONT)
        lbl.pack()

        def show():
            try:
                from PIL import Image, ImageTk
            except Exception:
                lbl.configure(text='没装 Pillow，无法预览')
                return
            p = files[state['i']]
            img = Image.open(p).convert('RGB')
            w = max(canvas.winfo_width() - 20, 400)
            h = max(canvas.winfo_height() - 20, 300)
            img.thumbnail((w, h), Image.LANCZOS)
            photo['img'] = ImageTk.PhotoImage(img)
            canvas.delete('all')
            canvas.create_image(w / 2, h / 2, image=photo['img'])
            lbl.configure(text='%d / %d   %s' % (state['i'] + 1, len(files), os.path.basename(p)))

        def nav(step):
            state['i'] = (state['i'] + step) % len(files)
            show()

        nav_bar = ttk.Frame(win)
        nav_bar.pack(fill='x', padx=8, pady=(0, 8))
        ttk.Button(nav_bar, text='◀ 上一张', command=lambda: nav(-1)).pack(side='left')
        ttk.Button(nav_bar, text='下一张 ▶', command=lambda: nav(1)).pack(side='left', padx=6)
        ttk.Button(nav_bar, text='关闭', command=win.destroy).pack(side='right')
        win.bind('<Left>', lambda e: nav(-1))
        win.bind('<Right>', lambda e: nav(1))
        win.after(80, show)

    def open_logs(self):
        ok, detail = open_folder(LOG_DIR)
        self.append('[OK] 已打开日志目录（%s）：%s\n' % (detail, LOG_DIR) if ok else
                    '[WARN] 日志目录打不开（%s）：%s\n' % (detail, LOG_DIR), 'ok' if ok else 'warn')

    def open_results(self):
        ok, detail = open_folder(RESULTS_DIR)
        self.append('[OK] 已打开结果目录（%s）：%s\n' % (detail, RESULTS_DIR) if ok else
                    '[WARN] 结果目录打不开（%s）：%s\n' % (detail, RESULTS_DIR), 'ok' if ok else 'warn')


def cli_run(argv):
    actions = load_actions()
    if '--list' in argv:
        for i, a in enumerate(actions):
            print('%2d) %-12s %s' % (i + 1, a.get('key'), a.get('title')))
        return 0
    if '--run' not in argv:
        print('usage: --run <key> [--arg "..."] | --list | --selftest')
        return 2
    key = argv[argv.index('--run') + 1]
    arg = ''
    if '--arg' in argv:
        arg = ' '.join(argv[argv.index('--arg') + 1:])
    act = next((a for a in actions if a.get('key') == key), None)
    if not act:
        print('[ERROR] 没有这个动作：%s' % key, file=sys.stderr)
        return 2
    cmd = build_argv(act, arg)
    print('> ' + ' '.join(cmd))
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    return subprocess.call(cmd, cwd=REPO, env=env)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    argv = sys.argv[1:]
    if '--run' in argv or '--list' in argv:
        return cli_run(argv)
    root = tk.Tk()
    app = App(root)
    if '--autorun' in argv:
        i = argv.index('--autorun')
        keys = [a.get('key') for a in app.actions]
        if i + 1 < len(argv) and argv[i + 1] in keys:
            app.lb.selection_clear(0, 'end')
            app.lb.selection_set(keys.index(argv[i + 1]))
            app._on_pick()
        root.after(400, app.start_run)
    if '--selftest' in argv:
        root.after(1500, root.destroy)
    root.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
