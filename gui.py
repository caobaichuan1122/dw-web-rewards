"""Window for the free-reward claimer. Run: pythonw gui.py"""

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import dw_rewards as dw

STATUS_TEXT = {"ok": "有效", "expired": "已失效", "wrong": "账号不对"}
COLUMNS = (
    ("name", "别名", 100),
    ("nickname", "游戏昵称", 110),
    ("uid", "UID", 150),
    ("status", "登录（上次检查）", 120),
    ("last_run", "上次领取", 100),
)


class RemoteQr:
    """Used by the worker thread; the real window lives on the UI thread."""

    def __init__(self, events, name):
        self.events = events
        self.stop = threading.Event()
        events.put(("open", (name, self.stop)))

    def show(self, png_base64):
        self.events.put(("show", png_base64))

    def cancelled(self):
        time.sleep(0.2)
        return self.stop.is_set()

    def close(self):
        self.events.put(("close", None))


class App:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self.lines = queue.Queue()
        dw.listeners.append(self.lines.put)
        self.events = queue.Queue()
        self.qr = None
        dw.view_factory = lambda name: RemoteQr(self.events, name)

        root.title("Dark War 免费奖励")
        scale = root.winfo_fpixels("1i") / 96
        root.geometry(f"{int(700 * scale)}x{int(540 * scale)}")
        ttk.Style().configure("Treeview", rowheight=int(24 * scale))
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill="both", expand=True)

        self.table = ttk.Treeview(
            frame, columns=[c[0] for c in COLUMNS], show="headings", height=6
        )
        for key, title, width in COLUMNS:
            self.table.heading(key, text=title)
            self.table.column(key, width=int(width * scale), anchor="w")
        self.table.pack(fill="x")
        self.table.bind("<<TreeviewSelect>>", lambda _: self.show_summary())

        self.summary = ttk.Label(frame, justify="left", padding=(0, 6))
        self.summary.pack(fill="x")

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(2, 8))
        self.buttons = []
        for title, action in (
            ("添加账号", self.add),
            ("重新扫码", self.relogin),
            ("删除", self.delete),
            ("领取选中", self.claim_selected),
            ("全部领取", self.claim_all),
        ):
            button = ttk.Button(buttons, text=title, command=action)
            button.pack(side="left", padx=(0, 6))
            self.buttons.append(button)

        daily = ttk.Frame(frame)
        daily.pack(fill="x", pady=(0, 8))
        self.daily = tk.BooleanVar(value=dw.daily_installed())
        self.daily_box = ttk.Checkbutton(
            daily, text="每天自动领取，时间", variable=self.daily, command=self.toggle_daily
        )
        self.daily_box.pack(side="left")
        self.time = tk.StringVar(value="13:15")
        ttk.Entry(daily, textvariable=self.time, width=6).pack(side="left", padx=6)
        ttk.Label(daily, text="改时间后重新勾选一次").pack(side="left")

        self.status = ttk.Label(frame, text="就绪")
        self.status.pack(side="bottom", fill="x", pady=(6, 0))
        self.log = tk.Text(frame, height=8, state="disabled", wrap="word")
        bar = ttk.Scrollbar(frame, command=self.log.yview)
        self.log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.pump()

    # ---- display ----
    def refresh(self):
        selected = self.selected()
        self.table.delete(*self.table.get_children())
        for name, account in dw.load_accounts().items():
            self.table.insert(
                "",
                "end",
                iid=name,
                values=(
                    name,
                    account.get("nickname", ""),
                    account.get("uid", ""),
                    STATUS_TEXT.get(account.get("status"), "未检查"),
                    account.get("last_run", "—"),
                ),
            )
        if selected and self.table.exists(selected):
            self.table.selection_set(selected)
        elif self.table.get_children():
            self.table.selection_set(self.table.get_children()[0])
        self.show_summary()

    def show_summary(self):
        name = self.selected()
        if not name:
            self.summary.configure(text="还没有账号。点“添加账号”，然后用游戏扫码。")
            return
        lines = dw.load_accounts().get(name, {}).get("summary")
        self.summary.configure(text="\n".join(lines) if lines else f"{name}：还没有领取记录")

    def selected(self):
        selection = self.table.selection()
        return selection[0] if selection else None

    def pump(self):
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "open":
                name, stop = value
                self.qr = dw.QrWindow(name, self.root, on_close=stop.set)
            elif kind == "show" and self.qr:
                self.qr.show(value)
            elif kind == "close" and self.qr:
                self.qr.close()
                self.qr = None
        while not self.lines.empty():
            self.log.configure(state="normal")
            self.log.insert("end", self.lines.get() + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")
        self.root.after(200, self.pump)

    # ---- background jobs ----
    def start(self, description, job):
        """Run a browser job off the UI thread; widgets are only touched on the UI thread."""
        self.set_busy(True, description)
        result = {}

        def work():
            try:
                with dw.exclusive():
                    job()
            except Exception as error:
                result["error"] = str(error)
                dw.log(str(error))

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def watch():
            if thread.is_alive():
                self.root.after(300, watch)
                return
            self.set_busy(False, f"出错：{result['error']}" if result else "完成")
            self.refresh()

        watch()

    def set_busy(self, busy, text):
        self.busy = busy
        for widget in self.buttons:
            widget.state(["disabled"] if busy else ["!disabled"])
        self.status.configure(text=text)

    # ---- actions ----
    def add(self):
        name = simpledialog.askstring("添加账号", "给这个账号起个别名：", parent=self.root)
        if not name:
            return
        name = name.strip()
        if not dw.ALIAS_PATTERN.fullmatch(name):
            messagebox.showwarning("别名不可用", "只能用字母、数字、汉字、下划线和减号，最多 32 个字")
        elif name in dw.load_accounts():
            messagebox.showwarning("别名不可用", f"{name} 已经有了")
        else:
            self.start("请用游戏扫描弹出的二维码…", lambda: dw.login(name, new=True))

    def relogin(self):
        name = self.selected()
        if name:
            self.start("请用游戏扫描弹出的二维码…", lambda: dw.login(name, new=False))

    def delete(self):
        name = self.selected()
        if name and messagebox.askyesno("删除账号", f"删除 {name} 和它保存的登录状态？"):
            self.start("正在删除…", lambda: dw.remove(name))

    def claim_selected(self):
        name = self.selected()
        if name:
            self.start(f"正在领取 {name}…", lambda: dw.run([name]))

    def claim_all(self):
        if dw.load_accounts():
            self.start("正在领取全部账号…", lambda: dw.run([]))

    def toggle_daily(self):
        if self.daily.get():
            at = self.time.get().strip()
            try:
                done = dw.install_daily(at)
            except ValueError as error:
                messagebox.showwarning("时间格式不对", str(error))
                self.daily.set(False)
                return
            self.status.configure(text=f"已设置每天 {at} 自动领取" if done else "设置失败")
        else:
            dw.remove_daily()
            self.status.configure(text="已关闭每天自动领取")
        self.daily.set(dw.daily_installed())

    def close(self):
        if self.busy and not messagebox.askyesno("任务还没结束", "现在关闭会中断任务，确定关闭？"):
            return
        dw.kill_browsers()
        self.root.destroy()


def main():
    # The packaged exe is also what the Windows task starts, as "DWRewards.exe run".
    if len(sys.argv) > 1:
        dw.main()
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on scaled screens
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
