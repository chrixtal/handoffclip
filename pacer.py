"""決定背景的轉逐字稿現在該跑還是該停，不和正在開的會議搶電腦。

- 一次只轉一場，其他的排隊。
- 正在錄製，或會議軟體正在用麥克風：立刻停住，會議結束自動接著轉。
- 其他程式把 CPU 用得很滿：先停住，空下來再接著轉。

停住的方法是把轉逐字稿的行程（worker.py）整個凍結，進度都在，解凍就從同一個地方繼續。
只用 Windows 公開的 API。萬一偵測或凍結失敗，那個行程的優先權本來就比較低，會議軟體仍然先用 CPU。
"""
import ctypes
import threading
import time
from collections import deque
from contextlib import contextmanager
from ctypes import byref, wintypes

WINDOW = 10              # CPU 用量看最近幾秒的平均，瞬間衝高不算
BUSY = 0.60              # 其他程式用掉這麼多就停（轉逐字稿自己用的不算）
CALM = 0.40              # 降到這裡才算空下來。和 BUSY 隔開，避免在門檻附近一直停停走走
CALM_FOR = 20            # 空下來多久才接著轉

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
for _name, _res, _args in (
        ("OpenProcess", wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)),
        ("OpenThread", wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)),
        ("CreateToolhelp32Snapshot", wintypes.HANDLE, (wintypes.DWORD, wintypes.DWORD)),
        ("Thread32First", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("Thread32Next", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_void_p)),
        ("SuspendThread", wintypes.DWORD, (wintypes.HANDLE,)),
        ("ResumeThread", wintypes.DWORD, (wintypes.HANDLE,)),
        ("CloseHandle", wintypes.BOOL, (wintypes.HANDLE,)),
        ("GetSystemTimes", wintypes.BOOL, (ctypes.c_void_p,) * 3),
        ("GetProcessTimes", wintypes.BOOL, (wintypes.HANDLE,) + (ctypes.c_void_p,) * 4)):
    _f = getattr(k32, _name)
    _f.restype, _f.argtypes = _res, _args
FAILED = 0xFFFFFFFF      # SuspendThread / ResumeThread 失敗


class _ThreadEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("tid", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("tpBasePri", wintypes.LONG), ("tpDeltaPri", wintypes.LONG), ("dwFlags", wintypes.DWORD)]


def _threads(pid):
    snap = k32.CreateToolhelp32Snapshot(4, 0)            # TH32CS_SNAPTHREAD
    if snap in (None, ctypes.c_void_p(-1).value):
        return []
    try:
        e, out = _ThreadEntry(dwSize=ctypes.sizeof(_ThreadEntry)), []
        more = k32.Thread32First(snap, byref(e))
        while more:
            if e.pid == pid:
                out.append(e.tid)
            more = k32.Thread32Next(snap, byref(e))
        return out
    finally:
        k32.CloseHandle(snap)


def freeze(pid):
    """凍結別的行程，回傳解凍要用的 handle 清單。凍到一半可能又冒出新的執行緒，所以重複到沒有新的為止。"""
    held = {}
    for _ in range(5):
        new = [t for t in _threads(pid) if t not in held]
        if not new:
            break
        for tid in new:
            h = k32.OpenThread(2, False, tid)            # THREAD_SUSPEND_RESUME
            if not h:
                continue                                 # 剛好結束了
            if k32.SuspendThread(h) == FAILED:
                k32.CloseHandle(h)
            else:
                held[tid] = h
    return list(held.values())


def thaw(handles):
    for h in handles:
        k32.ResumeThread(h)
        k32.CloseHandle(h)


def _ticks(ft):
    return ft.dwHighDateTime << 32 | ft.dwLowDateTime


class Load:
    """其他程式的 CPU 用量（0～1）。總用量扣掉轉逐字稿自己的，否則它一開始跑就會把自己停掉。"""

    def __init__(self):
        self.samples = deque()
        self.handle, self.past = None, 0                 # past：已經結束的轉逐字稿行程用掉的時間

    def _mine(self):
        if not self.handle:
            return self.past
        t = [wintypes.FILETIME() for _ in range(4)]
        k32.GetProcessTimes(self.handle, *map(byref, t))
        return self.past + _ticks(t[2]) + _ticks(t[3])

    def watch(self, pid):
        """改看另一個行程；None 代表沒有在轉。"""
        self.past = self._mine()
        if self.handle:
            k32.CloseHandle(self.handle)
        self.handle = k32.OpenProcess(0x1000, False, pid) if pid else None     # PROCESS_QUERY_LIMITED_INFORMATION

    def others(self, now):
        idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
        if not k32.GetSystemTimes(byref(idle), byref(kernel), byref(user)):
            return 0.0
        total = _ticks(kernel) + _ticks(user)            # kernel 已經包含 idle
        self.samples.append((now, total, total - _ticks(idle) - self._mine()))
        while len(self.samples) > 2 and now - self.samples[1][0] >= WINDOW:
            self.samples.popleft()
        first, last = self.samples[0], self.samples[-1]
        if last[0] - first[0] < WINDOW / 2 or last[1] <= first[1]:
            return 0.0                                   # 資料還不夠，先不判斷
        return min(1.0, max(0.0, (last[2] - first[2]) / (last[1] - first[1])))


class Pacer:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.cond = threading.Condition()
        self.line = []               # 正在轉與排隊中的工作，第一個輪到
        self.hold = None             # 現在為什麼要停："meeting"、"cpu"；None 代表可以跑
        self.load = Load()
        self.calm_since = None
        self.pid = None
        self.frozen = []

    def check(self, meeting, watch_cpu=True):
        """定期由主視窗呼叫，更新並回傳 hold。"""
        now = self.clock()
        with self.cond:
            others = self.load.others(now)
            if meeting:
                why = "meeting"
            elif not watch_cpu:
                why = None
            elif self.hold == "cpu":
                self.calm_since = None if others > CALM else self.calm_since or now
                why = None if self.calm_since and now - self.calm_since >= CALM_FOR else "cpu"
            else:
                why = "cpu" if others >= BUSY else None
            if why != self.hold:
                self.hold, self.calm_since = why, None
                self._apply()
                self.cond.notify_all()
            return why

    def _apply(self):
        if self.hold and self.pid and not self.frozen:
            self.frozen = freeze(self.pid)
        elif not self.hold and self.frozen:
            thaw(self.frozen)
            self.frozen = []

    @contextmanager
    def turn(self, waiting):
        """輪到自己、而且可以跑的時候才進入。等待時用 waiting("line" / "meeting" / "cpu") 說明原因。"""
        me, told = object(), None
        with self.cond:
            self.line.append(me)
        try:
            with self.cond:
                while self.line[0] is not me or self.hold:
                    why = self.hold if self.line[0] is me else "line"
                    if why != told:
                        told = why
                        waiting(why)
                    self.cond.wait()
            yield
        finally:
            with self.cond:
                self._release()
                self.line.remove(me)
                self.cond.notify_all()

    def attach(self, pid):
        """轉逐字稿的行程開始了。如果這時剛好要停，馬上凍結。"""
        with self.cond:
            self.pid = pid
            self.load.watch(pid)
            self._apply()

    def _release(self):
        thaw(self.frozen)
        self.frozen, self.pid = [], None
        self.load.watch(None)

    def wait_meeting(self):
        """等到沒有在開會。用在很快就做完、不需要排隊的工作。"""
        with self.cond:
            self.cond.wait_for(lambda: self.hold != "meeting")
