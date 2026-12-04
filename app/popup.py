"""Floating window for Inkling · 点拨: check English written in any program.

Two ways in, both showing the lights, hints and two-line check in a small window. Nothing is written back:
the learner fixes the sentence where it is.
  - Copy (Ctrl+C) an English sentence anywhere: the window shows it. Can be switched off in the window
    ("复制即检查"; remembered in logs/popup.json). Only text that looks like English sentences is taken;
    clipboard content that password managers mark as private is never read.
  - Select without copying and press the hotkey (default Ctrl+Alt+H): the helper sends Ctrl+C itself, reads
    the text, then puts back what was on the clipboard before (all formats that live in plain memory; bitmaps
    are kept through their CF_DIB copy).

Needs the server (app/server.py) running; 启动.bat starts both. The helper quits by itself about 30 s after
the server stops, or from "退出浮窗" in the window. Windows only.

Hotkey: config.json -> "popup": {"hotkey": "ctrl+alt+h"}  (modifiers ctrl/alt/shift/win + a letter, digit, F1-F12 or space)
Run by hand:  .venv\\Scripts\\pythonw.exe app\\popup.py      (output goes to logs\\popup.log)
"""
import ctypes, json, re, sys, threading, time, urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = ctypes.c_void_p
_mutex = _k32.CreateMutexW(None, False, "inkling-write-popup")   # held until this process ends
if ctypes.get_last_error() == 183:                                # ERROR_ALREADY_EXISTS: one helper is enough
    sys.exit(0)                                                   # (checked before the log is opened, so its log stays)
if sys.stdout is None or sys.executable.lower().endswith("pythonw.exe"):   # no console: write to a log file
    sys.stdout = sys.stderr = open(LOGS / "popup.log", "w", encoding="utf-8", buffering=1)

URL = "http://127.0.0.1:8765"
WIDTH, MIN_H, MAX_H = 500, 150, 660

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
H = wintypes.HANDLE
user32.GetClipboardData.restype = H
user32.SetClipboardData.argtypes = [wintypes.UINT, H]
user32.SetClipboardData.restype = H
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.MonitorFromPoint.restype = H
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
kernel32.GlobalAlloc.restype = H
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [H]
kernel32.GlobalUnlock.argtypes = [H]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalSize.argtypes = [H]

WM_HOTKEY, WM_CLIPBOARDUPDATE, WM_COPIED = 0x0312, 0x031D, 0x8001   # WM_COPIED = WM_APP + 1, posted to ourselves
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
MOD = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
NOT_MEMORY = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}   # bitmap/metafile/palette/owner-display handles: not plain memory
VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN, VK_C = 0x11, 0x12, 0x10, 0x5B, 0x5C, 0x43
KEYUP = 0x2


def load_hotkey():
    spec = "ctrl+alt+h"
    try:
        spec = json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("popup", {}).get("hotkey", spec)
    except (OSError, ValueError):
        pass
    mods, vk = 0, None
    for part in spec.lower().replace(" ", "").split("+"):
        if part in MOD:
            mods |= MOD[part]
        elif part == "space":
            vk = 0x20
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part[:1] == "f" and part[1:].isdigit() and 1 <= int(part[1:]) <= 12:
            vk = 0x6F + int(part[1:])
    if vk is None or not mods:
        print(f"hotkey {spec!r} not understood, using ctrl+alt+h", flush=True)
        return MOD["ctrl"] | MOD["alt"], ord("H"), "Ctrl+Alt+H"
    label = "+".join(p.capitalize() if len(p) > 1 else p.upper() for p in spec.lower().replace(" ", "").split("+"))
    return mods, vk, label


# ---------- clipboard ----------
def open_clipboard(hwnd):
    for _ in range(25):          # another program may hold it for a moment
        if user32.OpenClipboard(hwnd):
            return True
        time.sleep(0.02)
    return False


def clip_save(hwnd):
    saved = []
    if not open_clipboard(hwnd):
        return None
    try:
        fmt = 0
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt in NOT_MEMORY:
                continue
            h = user32.GetClipboardData(fmt)
            if not h:
                continue
            p = kernel32.GlobalLock(h)
            if not p:
                continue
            try:
                saved.append((fmt, ctypes.string_at(p, kernel32.GlobalSize(h))))
            finally:
                kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()
    return saved


def clip_put(hwnd, items):
    if not open_clipboard(hwnd):
        return False
    try:
        user32.EmptyClipboard()
        for fmt, data in items:
            h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(len(data), 1))
            p = kernel32.GlobalLock(h)
            ctypes.memmove(p, data, len(data))
            kernel32.GlobalUnlock(h)
            user32.SetClipboardData(fmt, h)   # the clipboard owns h from here on
        return True
    finally:
        user32.CloseClipboard()


def clip_text(hwnd):
    if not open_clipboard(hwnd):
        return ""
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else ""
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


NO_HISTORY = None   # registered format that keeps a clipboard write out of Win+V history


def read_selection(hwnd, hotkey_vk):
    """Copy the selection of the foreground program and give the clipboard back. Returns '' if nothing was copied."""
    for _ in range(150):         # wait until the hotkey is released, or the program would see Ctrl+Alt+C
        if not any(user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN, hotkey_vk)):
            break
        time.sleep(0.01)
    before = clip_save(hwnd)
    seq = user32.GetClipboardSequenceNumber()
    own_changes[0] = seq
    for vk, flag in ((VK_CONTROL, 0), (VK_C, 0), (VK_C, KEYUP), (VK_CONTROL, KEYUP)):
        user32.keybd_event(vk, 0, flag, 0)
    for _ in range(60):
        if user32.GetClipboardSequenceNumber() != seq:
            break
        time.sleep(0.01)
    else:
        return ""                # nothing selected, or the program does not copy on Ctrl+C
    time.sleep(0.03)             # some programs write several formats one after another
    text = clip_text(hwnd)
    if before is not None:
        clip_put(hwnd, before + [(NO_HISTORY, b"\0\0\0\0")])
    own_changes[1] = user32.GetClipboardSequenceNumber()   # the copy and the restore are not "the learner copied"
    return text


own_changes = [0, 0]   # clipboard sequence numbers (from, to] caused by read_selection


def is_private(hwnd):
    """Password managers mark what they copy so clipboard history and viewers leave it alone; so do we."""
    for name in ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore"):
        if user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(name)):
            return True
    fmt = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
    if user32.IsClipboardFormatAvailable(fmt) and open_clipboard(hwnd):
        try:
            h = user32.GetClipboardData(fmt)
            p = kernel32.GlobalLock(h) if h else None
            if p:
                try:
                    return ctypes.c_uint32.from_address(p).value == 0
                finally:
                    kernel32.GlobalUnlock(h)
        finally:
            user32.CloseClipboard()
    return False


def looks_english(t):
    """Copied text worth checking: English prose, not a link, code, numbers, a single word or a whole file."""
    t = t.strip()
    if not 8 <= len(t) <= 3000 or re.search(r"[一-鿿]", t) or re.fullmatch(r"\S+", t):
        return False
    if len(re.findall(r"[A-Za-z]+", t)) < 3:
        return False
    visible = re.sub(r"\s", "", t)
    if sum(c.isascii() and c.isalpha() for c in visible) < 0.75 * len(visible):
        return False
    return sum(t.count(c) for c in "{}<>=;_\\|$#@`") <= 0.03 * len(t)


# ---------- window ----------
import webview

window = None
prev_fg = None
shown = False
page_ready = threading.Event()
STATE_FILE = LOGS / "popup.json"


def load_state():
    try:
        return {"watch": True, **json.loads(STATE_FILE.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return {"watch": True}


state = load_state()


class Api:
    def hide(self):
        global shown
        window.hide()
        shown = False
        if prev_fg:
            user32.SetForegroundWindow(prev_fg)

    def get_state(self):
        return state

    def set_watch(self, on):
        state["watch"] = bool(on)
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
        print("copy-to-check", "on" if on else "off", flush=True)

    def quit(self):
        print("quit from the window", flush=True)
        window.destroy()

    def fit(self, h):
        h = max(MIN_H, min(MAX_H, int(h) + 4))
        if abs(h - getattr(self, "_h", 0)) > 3:
            self._h = h
            window.resize(WIDTH, h + 40)          # + title bar


def place_near_cursor():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    mon = user32.MonitorFromPoint(pt, 2)
    class MI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    mi = MI(); mi.cbSize = ctypes.sizeof(MI)
    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    w, h = WIDTH, getattr(api, "_h", 300) + 40
    x = min(max(pt.x + 16, mi.rcWork.left), mi.rcWork.right - w)
    y = pt.y + 24
    if y + h > mi.rcWork.bottom:                  # no room below the cursor: open above it
        y = max(mi.rcWork.top, pt.y - h - 24)
    window.move(x, y)


def page_ok():
    try:
        return window.evaluate_js("typeof check") == "function"
    except Exception:
        return False


def server_up():
    try:
        urllib.request.urlopen(URL + "/", timeout=2).close()
        return True
    except OSError:
        return False


def ours(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == kernel32.GetCurrentProcessId()


def show(text, trigger, label, activate):
    """Put text into the window. A window already on screen stays where the learner left it."""
    global shown
    if not page_ok():
        if not server_up():
            if trigger == "copy":
                return                            # copying should not pop up complaints
            window.load_html("<body style='font:15px system-ui,Microsoft YaHei;padding:16px;background:#fafaf7'>"
                             "本机服务没有在运行。请双击 <b>启动.bat</b>，等页面打开后再按快捷键。</body>")
            place_near_cursor(); window.show(); shown = True
            return
        page_ready.clear()
        window.load_url(URL + "/popup.html")
        page_ready.wait(10)
    if not shown:
        place_near_cursor()
    window.show()
    window.restore()
    shown = True
    if not activate and prev_fg:                  # after a copy the learner keeps typing where they were
        user32.SetForegroundWindow(prev_fg)
    if text is not None:
        window.evaluate_js(f"check({json.dumps(text)}, {json.dumps({'hotkey': label, 'trigger': trigger})})")


def on_hotkey(hwnd, vk, label):
    global prev_fg
    prev_fg = user32.GetForegroundWindow()
    if ours(prev_fg):                             # pressed inside the popup: just keep it up
        prev_fg = None
        show(None, "hotkey", label, True)
        return
    show(read_selection(hwnd, vk), "hotkey", label, True)


last_seq = 0


def on_copied(hwnd, label):
    global prev_fg, last_seq
    time.sleep(0.05)                              # let the program finish writing all its formats
    seq = user32.GetClipboardSequenceNumber()
    if seq == last_seq or own_changes[0] < seq <= own_changes[1]:
        return                                    # already handled, or caused by the hotkey's own Ctrl+C
    last_seq = seq
    if not state["watch"]:
        return
    fg = user32.GetForegroundWindow()
    if ours(fg) or is_private(hwnd):              # copied from the popup itself, or a password
        return
    text = clip_text(hwnd)
    if not looks_english(text):
        return
    prev_fg = fg
    show(text, "copy", label, False)


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


@WNDPROC
def wndproc(hwnd, msg, wp, lp):
    if msg == WM_CLIPBOARDUPDATE:                 # handled from the message loop, not inside this notification
        user32.PostMessageW(hwnd, WM_COPIED, 0, 0)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON), ("hCursor", H), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


def listen_thread(mods, vk, label):
    global NO_HISTORY
    NO_HISTORY = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
    wc = WNDCLASS(lpfnWndProc=wndproc, lpszClassName="inkling-popup")
    user32.RegisterClassW(ctypes.byref(wc))
    hwnd = user32.CreateWindowExW(0, "inkling-popup", "inkling-popup", 0, 0, 0, 0, 0, wintypes.HWND(-3), None, None, None)  # message-only window
    if not user32.AddClipboardFormatListener(hwnd):
        print("could not listen to the clipboard; only the hotkey works", flush=True)
    if not user32.RegisterHotKey(hwnd, 1, mods | MOD_NOREPEAT, vk):
        print(f"could not register {label}: another program already uses it. Set another one in config.json "
              f'("popup": {{"hotkey": "ctrl+alt+j"}}). Copying still works.', flush=True)
        label = ""
    print(f"ready: copy English anywhere (copy-to-check {'on' if state['watch'] else 'off'})"
          + (f", or select it and press {label}" if label else ""), flush=True)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        try:
            if msg.message == WM_HOTKEY:
                on_hotkey(hwnd, vk, label)
            elif msg.message == WM_COPIED:
                on_copied(hwnd, label)
            else:
                user32.TranslateMessage(ctypes.byref(msg)); user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            import traceback; traceback.print_exc()


def watch_server():
    """Quit when the server has been gone for about 30 s, so closing the inkling-write window stops this too."""
    seen, down = False, 0
    while True:
        time.sleep(5)
        if server_up():
            seen, down = True, 0
        elif seen:
            down += 1
            if down >= 6:
                print("server stopped, quitting", flush=True)
                window.destroy()
                return


def on_closing():
    api.hide()
    return False                                    # the close button hides; "退出浮窗" quits


if __name__ == "__main__":
    mods, vk, label = load_hotkey()
    api = Api()
    window = webview.create_window("Inkling · 点拨", URL + "/popup.html", js_api=api, width=WIDTH, height=340,
                                   on_top=True, hidden=True, min_size=(360, MIN_H))
    window.events.loaded += page_ready.set
    window.events.closing += on_closing

    def start():
        threading.Thread(target=listen_thread, args=(mods, vk, label), daemon=True).start()
        threading.Thread(target=watch_server, daemon=True).start()

    webview.start(start)
