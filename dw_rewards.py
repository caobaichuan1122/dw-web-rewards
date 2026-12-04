"""Claim the free rewards on the Dark War: Survival web store, for several accounts.

Drives an invisible (headless) Microsoft Edge over the DevTools protocol; the
login QR code is shown in a small window of our own. Each account keeps its own
browser profile under profiles/, so one QR scan stays valid until the site
expires it. Only free buttons are ever clicked.

    python dw_rewards.py add main      # new account: scan the QR code once
    python dw_rewards.py login main    # re-login after expiry
    python dw_rewards.py run           # claim for every account
    python dw_rewards.py run main      # claim for one account
    python dw_rewards.py list
    python dw_rewards.py remove main
    python dw_rewards.py schedule 13:15   # run every day (Windows task)
    python dw_rewards.py unschedule
"""

import argparse
import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import websockets
from websockets.sync.client import connect

FROZEN = getattr(sys, "frozen", False)  # True inside the packaged exe
# Data lives next to the program, so the whole folder can be moved or copied.
ROOT = Path(sys.executable if FROZEN else __file__).resolve().parent
TASK_NAME = "DW web rewards"
# websockets 15+ honours the system proxy by default, which must not apply to localhost.
WS_OPTIONS = {"proxy": None} if int(websockets.__version__.split(".")[0]) >= 15 else {}
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PROFILES = ROOT / "profiles"
LOGS = ROOT / "logs"
ACCOUNTS = ROOT / "accounts.json"
BASE = "https://pay.darkwar-survival.com/"
LOGIN_TIMEOUT = 300
PROMPT_TIMEOUT_MS = 60 * 60 * 1000
ALIAS_PATTERN = re.compile(r"[\w\-]{1,32}")
listeners = []  # the window subscribes here to show log lines
live_browsers = set()  # so nothing invisible is left running when the window closes

# Helpers injected into the page. clickIf() is the only way anything gets clicked:
# it refuses elements that are hidden or show a price.
JS_LIB = r"""
window.__dw = {
  vis: e => !!e && e.getClientRects().length > 0,
  text: e => (e ? e.textContent : '').replace(/\s+/g, ' ').trim(),
  q: s => [...document.querySelectorAll(s)].filter(window.__dw.vis),
  clickIf(e) {
    const d = window.__dw;
    if (!d.vis(e) || /(A\$|US\$|NZ\$|[$¥€£])\s*\d/.test(d.text(e))) return false;
    e.click();
    return true;
  },
};
"""


def log(message):
    line = f"{datetime.now():%H:%M:%S} {message}"
    if sys.stdout:
        print(line, flush=True)
    for listener in listeners:
        listener(line)
    LOGS.mkdir(exist_ok=True)
    with open(LOGS / f"{datetime.now():%Y-%m-%d}.log", "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def ask(title, message):
    """Topmost yes/no box. Returns True only on an explicit yes."""
    flags = 0x4 | 0x30 | 0x40000  # YESNO, warning icon, topmost
    result = ctypes.windll.user32.MessageBoxTimeoutW(
        None, message, title, flags, 0, PROMPT_TIMEOUT_MS
    )
    return result == 6


def tell(title, message):
    ctypes.windll.user32.MessageBoxTimeoutW(
        None, message, title, 0x30 | 0x40000, 0, PROMPT_TIMEOUT_MS
    )


def load_accounts():
    if ACCOUNTS.exists():
        return json.loads(ACCOUNTS.read_text(encoding="utf-8"))
    return {}


def save_accounts(accounts):
    ACCOUNTS.write_text(
        json.dumps(accounts, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def update_account(name, **fields):
    # Re-read first so a long run does not overwrite changes made meanwhile.
    accounts = load_accounts()
    if name in accounts:
        accounts[name].update(fields)
        save_accounts(accounts)


class Busy(RuntimeError):
    pass


@contextlib.contextmanager
def exclusive():
    """One browser job at a time across the window and the scheduled task."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.CreateMutexW(None, False, "Local\\dw-web-rewards")
    already_running = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    try:
        if already_running:
            raise Busy("另一个领取或登录任务正在运行，等它结束再试")
        yield
    finally:
        kernel32.CloseHandle(handle)


def find_edge():
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        path = Path(os.environ.get(base, "")) / "Microsoft/Edge/Application/msedge.exe"
        if path.exists():
            return str(path)
    raise RuntimeError("Microsoft Edge not found")


def kill_browsers():
    for browser in list(live_browsers):
        browser.process.kill()


class QrWindow:
    """The login QR code in a small window. Call every method on one thread."""

    def __init__(self, name, parent=None, on_close=None):
        import tkinter as tk

        self.tk = tk
        self.closed = False
        self.on_close = on_close
        self.window = tk.Toplevel(parent) if parent else tk.Tk()
        self.window.title(f"扫码登录 - {name}")
        self.window.configure(bg="white", padx=20, pady=16)
        self.window.resizable(False, False)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self._cancel)
        self.picture = tk.Label(self.window, bg="white", text="正在获取二维码…")
        self.picture.pack()
        tk.Label(self.window, bg="white", text="打开游戏扫描二维码，并在游戏里确认").pack(pady=(10, 0))
        self.window.update()

    def _cancel(self):
        self.closed = True
        if self.on_close:
            self.on_close()
        self.window.withdraw()

    def show(self, png_base64):
        zoom = 2 if self.window.winfo_fpixels("1i") >= 144 else 1
        self.image = self.tk.PhotoImage(master=self.window, data=png_base64).zoom(zoom)
        self.picture.configure(image=self.image, text="")

    def cancelled(self):
        self.window.update()  # keeps a standalone window responsive between polls
        return self.closed

    def close(self):
        self.window.destroy()


# The main window replaces this with a view that is safe to use from its worker thread.
view_factory = QrWindow


class Browser:
    def __init__(self, profile):
        profile.mkdir(parents=True, exist_ok=True)
        port_file = profile / "DevToolsActivePort"
        port_file.unlink(missing_ok=True)
        self.process = subprocess.Popen(
            [
                find_edge(),
                "--headless=new",
                f"--user-data-dir={profile}",
                "--remote-debugging-port=0",
                "--no-first-run",
                "--no-default-browser-check",
                "--lang=en-US",
                "--accept-lang=en-US,en",
                "--window-size=1280,900",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows",
                "about:blank",
            ]
        )
        live_browsers.add(self)
        self.ws = None
        self.message_id = 0
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                port = int(port_file.read_text().splitlines()[0])
                with LOCAL.open(f"http://127.0.0.1:{port}/json", timeout=10) as reply:
                    pages = [t for t in json.load(reply) if t["type"] == "page"]
                if pages:
                    self.ws = connect(pages[0]["webSocketDebuggerUrl"], max_size=None, **WS_OPTIONS)
                    return
            except (OSError, ValueError, IndexError):
                pass
            time.sleep(0.5)
        self.process.kill()
        raise RuntimeError("Could not connect to Edge (is this profile already open?)")

    def send(self, method, params=None):
        self.message_id += 1
        self.ws.send(
            json.dumps({"id": self.message_id, "method": method, "params": params or {}})
        )
        while True:
            reply = json.loads(self.ws.recv(timeout=60))
            if reply.get("id") == self.message_id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error'].get('message')}")
                return reply.get("result", {})

    def js(self, expression):
        code = JS_LIB + f"\n(async () => {{ const d = window.__dw; {expression} }})()"
        result = self.send(
            "Runtime.evaluate",
            {"expression": code, "awaitPromise": True, "returnByValue": True},
        )
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("text", "script error"))
        return result["result"].get("value")

    def wait(self, expression, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = self.js(expression)
                if value:
                    return value
            except RuntimeError:
                pass  # the page is navigating
            time.sleep(0.5)
        return None

    def open(self, route):
        # The changing query string forces a real reload; a hash change alone would not.
        self.send("Page.navigate", {"url": f"{BASE}?v={int(time.time() * 1000)}#/{route}"})
        time.sleep(2)
        self.wait("return !!document.querySelector('header');", 30)
        time.sleep(3)
        self.close_popups()

    def close_popups(self):
        for _ in range(4):
            closed = self.js(
                "const b = d.q('.base-dialog__modal .close')[0];"
                "return b ? d.clickIf(b) : false;"
            )
            if not closed:
                return
            time.sleep(1)

    def close(self):
        live_browsers.discard(self)
        # A graceful exit makes Edge flush the login data to disk.
        try:
            self.send("Browser.close")
        except Exception:
            pass
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.kill()
        try:
            self.ws.close()
        except Exception:
            pass


def current_user(browser, timeout=15):
    """Return {uid, name} when logged in, else None."""
    return browser.wait(
        "const u = document.querySelector('header .userInfo .uid');"
        "const uid = u && (d.text(u).match(/\\d{6,}/) || [])[0];"
        "return uid ? {uid, name: d.text(document.querySelector('header .userInfo .name'))} : null;",
        timeout,
    )


def show_login(browser):
    return browser.js(
        "const b = d.q('header .logout.login .loginBg')[0] || d.q('header .logout.login')[0];"
        "return b ? d.clickIf(b) : false;"
    )


def remove_profile(name):
    # Edge's helper processes can hold files for a moment after it exits.
    for _ in range(10):
        shutil.rmtree(PROFILES / name, ignore_errors=True)
        if not (PROFILES / name).exists():
            return
        time.sleep(0.5)


def wait_for_scan(name):
    """Show the site's QR code, wait for the scan, return the logged-in user."""
    browser = view = None
    try:
        browser = Browser(PROFILES / name)
        browser.open("order")
        user = current_user(browser, 5)
        if user:
            return user
        view = view_factory(name)
        show_login(browser)
        log(f"[{name}] 请用游戏扫描二维码（{LOGIN_TIMEOUT // 60} 分钟内）")
        shown = None
        started = time.time()
        while time.time() - started < LOGIN_TIMEOUT and not view.cancelled():
            source = browser.js(
                "const i = d.q('img.qr-img')[0]; return i && i.complete ? i.src : null;"
            )
            if source and source != shown and source.startswith("data:image/png;base64,"):
                view.show(source.split(",", 1)[1])
                shown = source
            if not shown and time.time() - started > 30:
                log(f"[{name}] 拿不到二维码，网站可能改版了")
                break
            user = current_user(browser, 0.2)
            if user:
                time.sleep(5)  # let the site store the session
                return user
        return None
    except Exception as error:
        log(f"[{name}] 扫码中断：{error}")
        return None
    finally:
        if view:
            view.close()
        if browser:
            browser.close()


def login(name, new):
    if not ALIAS_PATTERN.fullmatch(name):
        raise ValueError("账号别名只能用字母、数字、汉字、下划线和减号")
    accounts = load_accounts()
    if new and name in accounts:
        raise ValueError(f"{name} 已存在，重新登录请用: login {name}")
    if not new and name not in accounts:
        raise ValueError(f"没有 {name}，新账号请用: add {name}")

    user = wait_for_scan(name)
    if not user:
        log(f"[{name}] 没有登录成功")
        if new:
            remove_profile(name)
        return False

    expected = accounts.get(name, {}).get("uid")
    if expected and expected != user["uid"]:
        log(f"[{name}] 扫码的账号不对：应为 UID {expected}，实际 {user['uid']}。没有保存")
        remove_profile(name)
        return False
    duplicate = [n for n, a in accounts.items() if n != name and a["uid"] == user["uid"]]
    if duplicate:
        log(f"[{name}] 这个游戏号已经用别名 {duplicate[0]} 添加过了")
        remove_profile(name)
        return False

    accounts = load_accounts()
    accounts.setdefault(name, {}).update(uid=user["uid"], nickname=user["name"], status="ok")
    save_accounts(accounts)
    log(f"[{name}] 登录成功：{user['name']} UID {user['uid']}")
    return True


def claim_check_in(browser):
    browser.open("order")
    today = "document.querySelector('.clockin-v2 .clockin-col.is-today')"
    state = browser.wait(
        f"const c = {today}; return c ? (c.classList.contains('is-done') ? 'done' : 'open') : null;",
        10,
    )
    if state is None:
        return "签到：没找到签到区（活动可能结束了）"
    if state == "done":
        return "签到：今天已签过"
    clicked = browser.js(
        f"const b = [...{today}.querySelectorAll('*')].reverse()"
        ".find(e => /^check[ -]?in$/i.test(d.text(e)));"
        "return b ? d.clickIf(b) : false;"
    )
    if not clicked:
        return "签到：失败，没找到 Check In 按钮"
    time.sleep(4)
    browser.open("order")
    done = browser.wait(f"return !!{today}?.classList.contains('is-done');", 10)
    return "签到：成功" if done else "签到：点了但没确认成功"


def claim_value_pass(browser):
    browser.open("order")
    opened = browser.js(
        "const t = d.q('.goodsCategory').find(e => d.text(e) === 'Value Pass');"
        "return t ? d.clickIf(t) : false;"
    )
    if not opened or not browser.wait("return d.q('.passport .reward-cell-free').length > 0;", 10):
        return "通行证：没找到 Value Pass"
    count = "return d.q('.reward-cell-free.status-claimed').length;"
    before = browser.js(count)
    browser.js("const b = d.q('.passport-getall')[0]; return b ? d.clickIf(b) : false;")
    time.sleep(4)
    after = browser.js(count)
    if after > before:
        return f"通行证：新领了 {after - before} 档免费奖励"
    return f"通行证：没有可领的（免费档已领 {after}）"


def open_rewards(browser, tab="Daily"):
    browser.open("order")
    browser.js("const b = d.q('.boxTool img.box')[0] || d.q('.boxTool')[0]; return b ? d.clickIf(b) : false;")
    if not browser.wait("return d.q('.prize-modal .prize-task').length > 0;", 10):
        return False
    if tab != "Daily":
        browser.js(
            f"const t = d.q('.prize-tab').find(e => d.text(e) === '{tab}');"
            "return t ? d.clickIf(t) : false;"
        )
        time.sleep(3)
    return True


def read_tasks(browser):
    return browser.js(
        "return d.q('.prize-modal .prize-task').map(t => ({"
        "title: d.text(t.querySelector('.prize-task-title')),"
        "progress: d.text(t.querySelector('.prize-task-progress')),"
        "button: d.text(t.querySelector('.btn'))}));"
    )


def press_task_button(browser, index):
    return browser.js(
        f"const t = d.q('.prize-modal .prize-task')[{index}];"
        "return t ? d.clickIf(t.querySelector('.btn')) : false;"
    )


# The only tasks whose "Go Complete" may be pressed: each one is just a page visit.
FREE_VISIT_TASKS = ("log in and visit", "visit the member center", "visit the points shop")
CLAIM_LABELS = ("claim", "claimable")


def claim_tasks(browser):
    results = []
    for title_part in FREE_VISIT_TASKS:
        for _ in range(3):
            if not open_rewards(browser):
                return ["任务：打不开 Rewards 面板"]
            tasks = read_tasks(browser)
            match = next(
                ((i, t) for i, t in enumerate(tasks) if title_part in t["title"].lower()), None
            )
            if not match:
                results.append(f"任务「{title_part}」：没找到")
                break
            index, task = match
            label = task["button"].lower()
            if label == "claimed":
                results.append(f"任务「{title_part}」：已完成")
                break
            if label in CLAIM_LABELS or label == "go complete":
                press_task_button(browser, index)
                time.sleep(5)
                continue
            results.append(f"任务「{title_part}」：按钮是 {task['button']!r}，没处理")
            break
        else:
            results.append(f"任务「{title_part}」：试了 3 次还没完成")

    for tab in ("Weekly", "Achievements"):
        claimed = 0
        for _ in range(10):
            if not open_rewards(browser, tab):
                break
            tasks = read_tasks(browser)
            index = next(
                (i for i, t in enumerate(tasks) if t["button"].lower() in CLAIM_LABELS), None
            )
            if index is None:
                if tab == "Weekly":
                    for t in tasks:
                        if "log in" in t["title"].lower():
                            results.append(f"每周登录进度：{t['progress']}")
                break
            if not press_task_button(browser, index):
                break
            claimed += 1
            time.sleep(4)
        if claimed:
            results.append(f"{tab}：点领了 {claimed} 个奖励")
    return results


def claim_member_center(browser):
    browser.open("vip")
    if not browser.wait("return d.q('.vipContainer .gift-con').length > 0;", 15):
        return "会员中心：页面没加载出来"
    clicked = browser.js(
        "let n = 0; for (const b of d.q('.vipContainer .gift-con .btn')) "
        "if (/^(free|claim)$/i.test(d.text(b)) && d.clickIf(b.querySelector('span') || b)) n++;"
        "return n;"
    )
    if clicked:
        time.sleep(4)
        return f"会员中心：点领了 {clicked} 个免费礼包"
    return "会员中心：没有可领的"


def claim_account(name, account):
    """Return False when the login has expired."""
    browser = Browser(PROFILES / name)
    try:
        browser.open("order")
        user = current_user(browser)
        if not user:
            # Only a visible Login button means expired; anything else is a load failure.
            if not browser.js("return d.q('header .logout.login').length > 0;"):
                raise RuntimeError("页面没正常加载，检查网络或网站是否改版")
            update_account(name, status="expired")
            return False
        if user["uid"] != account["uid"]:
            log(f"[{name}] 账号不对（实际 UID {user['uid']}），什么都没领")
            update_account(name, status="wrong")
            return True
        log(f"[{name}] 已登录 {user['name']} UID {user['uid']}")
        summary = []
        for step in (claim_check_in, claim_value_pass, claim_tasks, claim_member_center):
            try:
                result = step(browser)
            except Exception as error:
                result = f"{step.__name__} 出错：{error}"
            for line in result if isinstance(result, list) else [result]:
                log(f"[{name}] {line}")
                summary.append(line)
        update_account(
            name, status="ok", last_run=f"{datetime.now():%m-%d %H:%M}", summary=summary
        )
        return True
    finally:
        browser.close()


def run(names):
    accounts = load_accounts()
    if not accounts:
        raise ValueError("还没有账号，先添加账号")
    unknown = [n for n in names if n not in accounts]
    if unknown:
        raise ValueError(f"没有这些账号：{', '.join(unknown)}")

    expired, failed = [], []
    for name in names or accounts:
        try:
            if not claim_account(name, accounts[name]):
                log(f"[{name}] 登录已失效")
                expired.append(name)
        except Exception as error:
            log(f"[{name}] 运行失败：{error}")
            failed.append(f"{name}：{error}")

    # Ask only after every account had its turn, so one expired login blocks nobody.
    for name in expired:
        nickname = accounts[name].get("nickname", "")
        if ask(
            "Dark War 登录失效",
            f"账号 {name}（{nickname}）需要重新登录。\n\n现在打开窗口扫码吗？",
        ):
            if login(name, new=False):
                claim_account(name, load_accounts()[name])
        else:
            log(f"[{name}] 未重新登录。稍后可运行: login {name}")
    if failed:
        tell("Dark War 领取失败", "\n".join(failed))
    return not failed


def remove(name):
    accounts = load_accounts()
    if accounts.pop(name, None) is None:
        return False
    save_accounts(accounts)
    remove_profile(name)
    return True


def powershell(script, **env):
    # Values go through environment variables so paths never need quoting.
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, **env},
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def daily_command():
    """The program and arguments the Windows task should start."""
    if FROZEN:
        return sys.executable, "run"
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    # Store Python lives in a versioned folder that moves on update; use the stable alias.
    alias = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WindowsApps/pythonw.exe"
    if "WindowsApps" in python.parts and os.path.lexists(alias):
        pythonw = alias
    elif not pythonw.exists():
        pythonw = python
    script = ROOT / "dw_rewards.py"
    return str(pythonw), f'"{script}" run'


def daily_installed():
    return (
        subprocess.run(
            ["schtasks", "/query", "/tn", TASK_NAME],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).returncode
        == 0
    )


def install_daily(at):
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", at):
        raise ValueError("时间请写成 13:15 这样")
    program, arguments = daily_command()
    result = powershell(
        "$ErrorActionPreference = 'Stop';"
        "$a = New-ScheduledTaskAction -Execute $env:DW_PROGRAM -Argument $env:DW_ARGS"
        " -WorkingDirectory $env:DW_ROOT;"
        "$t = New-ScheduledTaskTrigger -Daily -At $env:DW_AT;"
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries"
        " -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3);"
        "Register-ScheduledTask -TaskName $env:DW_TASK -Action $a -Trigger $t -Settings $s -Force",
        DW_PROGRAM=program,
        DW_ARGS=arguments,
        DW_ROOT=str(ROOT),
        DW_AT=at,
        DW_TASK=TASK_NAME,
    )
    return result.returncode == 0


def remove_daily():
    subprocess.run(
        ["schtasks", "/delete", "/tn", TASK_NAME, "/f"],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return not daily_installed()


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream:  # both are None under pythonw
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Dark War web store free rewards")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("add", "login", "remove"):
        commands.add_parser(command).add_argument("name")
    commands.add_parser("run").add_argument("names", nargs="*")
    commands.add_parser("list")
    commands.add_parser("schedule").add_argument("time", nargs="?", default="13:15")
    commands.add_parser("unschedule")
    args = parser.parse_args()

    try:
        if args.command == "list":
            for name, account in load_accounts().items():
                print(f"{name}  {account.get('nickname', '')}  UID {account['uid']}")
            ok = True
        elif args.command == "schedule":
            ok = install_daily(args.time)
            print(f"每天 {args.time} 自动领取" if ok else "设置失败")
        elif args.command == "unschedule":
            ok = remove_daily()
        else:
            with exclusive():
                if args.command in ("add", "login"):
                    ok = login(args.name, new=args.command == "add")
                elif args.command == "run":
                    ok = run(args.names)
                else:
                    ok = remove(args.name)
                    print("已删除" if ok else "没有这个账号")
    except (ValueError, Busy) as error:
        log(str(error))
        ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
