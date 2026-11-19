"""偵測會議是否正在進行。

做法：Windows 會記錄每個程式「目前是否正在使用麥克風」
(HKCU\\...\\CapabilityAccessManager\\ConsentStore\\microphone，LastUsedTimeStop == 0 代表使用中)。
只要清單中的會議軟體正在用麥克風，就視為會議進行中；會議軟體在靜音時通常仍保持麥克風開啟。
瀏覽器（Google Meet / Teams 網頁版等）另外要求有視窗標題看起來像會議，避免語音輸入之類的誤判。
"""
import ctypes
import ctypes.wintypes as wt
import winreg

KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

# 程式檔名（小寫）→ 顯示名稱
APPS = {
    "zoom.exe": "Zoom", "ms-teams.exe": "Teams", "teams.exe": "Teams",
    "webex.exe": "Webex", "ciscocollabhost.exe": "Webex", "atmgr.exe": "Webex", "webexmta.exe": "Webex",
    "slack.exe": "Slack", "discord.exe": "Discord", "skype.exe": "Skype",
    "linecall.exe": "LINE", "line.exe": "LINE",
    "voovmeetingapp.exe": "VooV 會議", "wemeetapp.exe": "騰訊會議",
    "dingtalk.exe": "釘釘", "tblive.exe": "釘釘", "feishu.exe": "飛書", "lark.exe": "Lark",
    "gotomeeting.exe": "GoTo Meeting", "g2mcomm.exe": "GoTo Meeting",
    "weixin.exe": "微信", "wechat.exe": "微信", "telegram.exe": "Telegram", "whatsapp.exe": "WhatsApp",
}
PACKAGES = {"msteams_": "Teams", "microsoftteams_": "Teams", "5319275a.whatsappdesktop_": "WhatsApp",
            "zoom.": "Zoom"}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
# 瀏覽器視窗標題關鍵字 → 顯示名稱
WEB_MEETINGS = [("meet", "Google Meet"), ("teams", "Teams"), ("zoom", "Zoom"), ("webex", "Webex"),
                ("jitsi", "Jitsi"), ("whereby", "Whereby"), ("會議", "線上會議"), ("meeting", "線上會議")]


def _active_users():
    """回傳 [(程式檔名或套件名, 是否為封裝 App)]，只列出目前正在使用麥克風的。"""
    found = []

    def scan(path, packaged):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        with k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if sub == "NonPackaged":
                    continue
                try:
                    with winreg.OpenKey(k, sub) as s:
                        stop, _ = winreg.QueryValueEx(s, "LastUsedTimeStop")
                        start, _ = winreg.QueryValueEx(s, "LastUsedTimeStart")
                except OSError:
                    continue
                if stop == 0 and start:
                    found.append((sub.split("#")[-1].lower() if not packaged else sub.lower(), packaged))

    scan(KEY, True)
    scan(KEY + r"\NonPackaged", False)
    return found


def _window_titles():
    user32 = ctypes.windll.user32
    titles = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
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


def current_meeting(exclude=("python.exe", "pythonw.exe", "meetingrecorder.exe")):
    """會議進行中時回傳會議軟體名稱（例如 "Zoom"），否則回傳 None。"""
    try:
        users = _active_users()
    except Exception:
        return None
    browser = False
    for name, packaged in users:
        if packaged:
            for prefix, label in PACKAGES.items():
                if name.startswith(prefix):
                    return label
        elif name in exclude:
            continue
        elif name in APPS:
            return APPS[name]
        elif name in BROWSERS:
            browser = True
    if browser:
        return web_meeting_name()
    return None


def mic_busy_by_meeting_app():
    """自動停止用：只看會議軟體 / 瀏覽器是否還在用麥克風（不看視窗標題，切換分頁也不會誤停）。"""
    try:
        users = _active_users()
    except Exception:
        return True  # 讀不到就當作還在開會，避免誤停
    for name, packaged in users:
        if packaged and any(name.startswith(p) for p in PACKAGES):
            return True
        if not packaged and (name in APPS or name in BROWSERS):
            return True
    return False


if __name__ == "__main__":
    print("active mic users:", _active_users())
    print("meeting:", current_meeting(), "| still busy:", mic_busy_by_meeting_app())
