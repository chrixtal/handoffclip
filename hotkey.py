"""全域快速鍵（RegisterHotKey）：錄製中不必切回主視窗就能標記。只在錄製期間註冊，不長期占用按鍵。"""
import ctypes
import re
import threading
from ctypes import wintypes

from i18n import tr

MODS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
NOREPEAT = 0x4000            # 按住不放只算一次
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
DEFAULT = "Ctrl+Alt+M"


def parse(text):
    """「Ctrl+Alt+M」→ (修飾鍵, 虛擬鍵碼, 整理後的寫法)；格式不對時丟出 ValueError（訊息可直接顯示）。"""
    parts = [p.strip() for p in str(text).split("+") if p.strip()]
    mods, key = 0, None
    for p in parts:
        if p.lower() in MODS:
            mods |= MODS[p.lower()]
        elif key is None and re.fullmatch(r"[A-Za-z0-9]|F([1-9]|1[0-2])", p, re.I):
            key = p.upper()
        else:
            raise ValueError(tr("看不懂「{p}」。請用 Ctrl、Alt、Shift、Win 加上英文字母、數字或 F1～F12。", p=p))
    if not key:
        raise ValueError(tr("少了主要按鍵，例如 Ctrl+Alt+M 的 M。"))
    if not mods & (1 | 2 | 8) and len(key) == 1:
        raise ValueError(tr("至少要搭配 Ctrl、Alt 或 Win，否則會影響平常打字。"))
    vk = 0x6F + int(key[1:]) if len(key) > 1 else ord(key)
    label = "+".join([n.capitalize() for n in ("ctrl", "alt", "shift", "win") if mods & MODS[n]] + [key])
    return mods, vk, label


class Hotkey:
    """開一條執行緒等按鍵。on_press 在那條執行緒裡執行，要更新畫面請自己轉回主執行緒。"""

    def __init__(self, combo, on_press):
        self.mods, self.vk, self.label = parse(combo)
        self.on_press = on_press
        self.ok = False
        self._tid = None
        ready = threading.Event()
        self._thread = threading.Thread(target=self._loop, args=(ready,), daemon=True)
        self._thread.start()
        ready.wait(3)

    def _loop(self, ready):
        user32 = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # 先建立訊息佇列，stop() 才送得到
        self.ok = bool(user32.RegisterHotKey(None, 1, self.mods | NOREPEAT, self.vk))
        ready.set()
        if not self.ok:
            return             # 被其他程式占用
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.on_press()
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.ok and self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(2)
            self.ok = False
