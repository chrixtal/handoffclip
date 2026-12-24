"""偵測會議是否正在進行。

做法：直接問 Windows 音訊系統（WASAPI 音訊工作階段）「現在有哪些程式正在從麥克風收音」。
這是公開、有文件的 API，不受 Windows 更新影響。

（v1.3 以前讀的是登錄檔 CapabilityAccessManager\\ConsentStore\\microphone 的 LastUsedTimeStop，
 但 2026-11 的 Windows 11 build 26300 更新後那裡不再更新，造成會議結束不會自動停止。）

只要清單中的會議軟體正在收音，就視為會議進行中。
瀏覽器 / WebView2（Google Meet、新版 Teams 等）另外要求有視窗標題看起來像會議，避免語音輸入之類的誤判。
"""
import ctypes
import ctypes.wintypes as wt
import os
from ctypes import HRESULT, POINTER, WINFUNCTYPE, byref, c_int, c_uint, c_ulong, c_ushort, c_ubyte, c_void_p

from i18n import tr

# 程式檔名（小寫）→ 顯示名稱
APPS = {
    "zoom.exe": "Zoom", "ms-teams.exe": "Teams", "teams.exe": "Teams",
    "webex.exe": "Webex", "ciscocollabhost.exe": "Webex", "atmgr.exe": "Webex", "webexmta.exe": "Webex",
    "slack.exe": "Slack", "discord.exe": "Discord", "skype.exe": "Skype",
    "linecall.exe": "LINE", "line.exe": "LINE",
    "voovmeetingapp.exe": tr("VooV 會議"), "wemeetapp.exe": tr("騰訊會議"),
    "dingtalk.exe": tr("釘釘"), "tblive.exe": tr("釘釘"), "feishu.exe": tr("飛書"), "lark.exe": "Lark",
    "gotomeeting.exe": "GoTo Meeting", "g2mcomm.exe": "GoTo Meeting",
    "weixin.exe": tr("微信"), "wechat.exe": tr("微信"), "telegram.exe": "Telegram", "whatsapp.exe": "WhatsApp",
}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe",
            "msedgewebview2.exe"}
SELF = {"python.exe", "pythonw.exe", "meetingrecorder.exe"}
# 瀏覽器視窗標題關鍵字 → 顯示名稱
WEB_MEETINGS = [("meet", "Google Meet"), ("teams", "Teams"), ("zoom", "Zoom"), ("webex", "Webex"),
                ("jitsi", "Jitsi"), ("whereby", "Whereby")] + [(w, tr("線上會議")) for w in ("會議", "会议", "会議", "ミーティング", "meeting")]

# ---------------- WASAPI（純 ctypes，不需額外套件） ----------------
ole32, kernel32 = ctypes.windll.ole32, ctypes.windll.kernel32
CLSCTX_ALL = 23
E_CAPTURE, DEVICE_STATE_ACTIVE, SESSION_ACTIVE = 1, 1, 1


class GUID(ctypes.Structure):
    _fields_ = [("Data1", c_ulong), ("Data2", c_ushort), ("Data3", c_ushort), ("Data4", c_ubyte * 8)]


def _guid(s):
    g = GUID()
    ole32.CLSIDFromString(ctypes.c_wchar_p("{" + s + "}"), byref(g))
    return g


CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioSessionManager2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")


def _m(ptr, index, *argtypes, restype=HRESULT):
    """取得 COM 物件 vtable 第 index 個方法（HRESULT 失敗時 ctypes 會自動丟 OSError）。"""
    vtbl = ctypes.cast(ptr, POINTER(POINTER(c_void_p))).contents
    return WINFUNCTYPE(restype, c_void_p, *argtypes)(vtbl[index])


def _release(p):
    if p and p.value:
        _m(p, 2, restype=c_ulong)(p)


def _proc_name(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wt.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def capturing_processes():
    """回傳 {程式檔名(小寫)} — 目前正在從任何麥克風收音的程式（不含本程式自己）。"""
    ole32.CoInitializeEx(None, 2)   # 已初始化過也沒關係
    me = os.getpid()
    names = set()
    en, coll = c_void_p(), c_void_p()
    if ole32.CoCreateInstance(byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                              byref(IID_IMMDeviceEnumerator), byref(en)) < 0:
        raise OSError(tr("無法建立 MMDeviceEnumerator"))
    try:
        _m(en, 3, c_int, wt.DWORD, POINTER(c_void_p))(en, E_CAPTURE, DEVICE_STATE_ACTIVE, byref(coll))
        n = c_uint()
        _m(coll, 3, POINTER(c_uint))(coll, byref(n))
        for i in range(n.value):
            dev, mgr, se = c_void_p(), c_void_p(), c_void_p()
            try:
                _m(coll, 4, c_uint, POINTER(c_void_p))(coll, i, byref(dev))
                _m(dev, 3, POINTER(GUID), wt.DWORD, c_void_p, POINTER(c_void_p))(
                    dev, byref(IID_IAudioSessionManager2), CLSCTX_ALL, None, byref(mgr))
                _m(mgr, 5, POINTER(c_void_p))(mgr, byref(se))
                cnt = c_int()
                _m(se, 3, POINTER(c_int))(se, byref(cnt))
                for j in range(cnt.value):
                    ctl, ctl2 = c_void_p(), c_void_p()
                    try:
                        _m(se, 4, c_int, POINTER(c_void_p))(se, j, byref(ctl))
                        state = c_int()
                        _m(ctl, 3, POINTER(c_int))(ctl, byref(state))
                        if state.value != SESSION_ACTIVE:
                            continue
                        _m(ctl, 0, POINTER(GUID), POINTER(c_void_p))(ctl, byref(IID_IAudioSessionControl2), byref(ctl2))
                        pid = wt.DWORD()
                        _m(ctl2, 14, POINTER(wt.DWORD))(ctl2, byref(pid))
                        if pid.value and pid.value != me:
                            name = _proc_name(pid.value)
                            if name:
                                names.add(name)
                    except OSError:
                        pass
                    finally:
                        _release(ctl2)
                        _release(ctl)
            except OSError:
                pass
            finally:
                _release(se)
                _release(mgr)
                _release(dev)
    finally:
        _release(coll)
        _release(en)
    return names


def _device_id(dev):
    """IMMDevice::GetId（字串由 COM 配置，用完要釋放）。"""
    p = c_void_p()
    _m(dev, 5, POINTER(c_void_p))(dev, byref(p))
    try:
        return ctypes.wstring_at(p.value)
    finally:
        ole32.CoTaskMemFree(p)


def endpoints():
    """(目前可用的音訊裝置 ID 集合, 預設喇叭 ID)。錄製中用來發現耳機 / 麥克風插拔與預設喇叭改變。
    PortAudio 只在初始化時讀一次裝置清單，錄製中看不到變化，所以直接問 Windows。"""
    ole32.CoInitializeEx(None, 2)
    en, coll, dev = c_void_p(), c_void_p(), c_void_p()
    if ole32.CoCreateInstance(byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                              byref(IID_IMMDeviceEnumerator), byref(en)) < 0:
        raise OSError(tr("無法建立 MMDeviceEnumerator"))
    ids, default = set(), None
    try:
        _m(en, 3, c_int, wt.DWORD, POINTER(c_void_p))(en, 2, DEVICE_STATE_ACTIVE, byref(coll))   # 2 = 喇叭＋麥克風
        n = c_uint()
        _m(coll, 3, POINTER(c_uint))(coll, byref(n))
        for i in range(n.value):
            d = c_void_p()
            _m(coll, 4, c_uint, POINTER(c_void_p))(coll, i, byref(d))
            try:
                ids.add(_device_id(d))
            finally:
                _release(d)
        try:
            _m(en, 4, c_int, c_int, POINTER(c_void_p))(en, 0, 0, byref(dev))     # 預設播放裝置
            default = _device_id(dev)
        except OSError:
            pass            # 沒有任何喇叭
    finally:
        _release(dev)
        _release(coll)
        _release(en)
    return frozenset(ids), default


# ---------------- 視窗標題（判斷瀏覽器是不是在開會） ----------------
def _window_titles():
    user32 = ctypes.windll.user32
    titles = []

    @WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                titles.append(buf.value)
        return True

    user32.EnumWindows(cb, 0)
    return titles


def web_meeting_name():
    for t in _window_titles():
        low = t.lower()
        for kw, name in WEB_MEETINGS:
            if kw in low:
                return name
    return None


# ---------------- 對外介面 ----------------
def current_meeting():
    """會議進行中時回傳會議軟體名稱（例如 "Zoom"），否則回傳 None。"""
    try:
        names = capturing_processes() - SELF
    except Exception:
        return None
    for n in names:
        if n in APPS:
            return APPS[n]
    if names & BROWSERS:
        return web_meeting_name()
    return None


def mic_busy_by_meeting_app():
    """自動停止用：會議軟體 / 瀏覽器是否還在收音（不看視窗標題，切換分頁也不會誤停）。
    讀取失敗時回傳 None（呼叫端不要因此停止錄製）。"""
    try:
        names = capturing_processes() - SELF
    except Exception:
        return None
    return bool(names & (set(APPS) | BROWSERS))


if __name__ == "__main__":
    print("capturing:", capturing_processes())
    print("meeting:", current_meeting(), "| still busy:", mic_busy_by_meeting_app())
