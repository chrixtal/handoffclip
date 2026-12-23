"""會議錄音工具 — 錄系統聲音 + 麥克風（可選螢幕），轉逐字稿後送到 Claude / ChatGPT 做會議記錄。"""
import json
import os
import queue
import re
import shutil
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import sys

# 安裝版（無 console）沒有 stdout/stderr，部分套件寫入時會出錯，先接到空裝置
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w"))
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

import about
import dialogs
import editor
import finalize
import hotkey
import keyframes
import markers
import meetwatch
import monitor_ui
import notes_ui
import recorder
import session
import transcribe
import extensions
import winpaths
from tooltip import tip
from version import VERSION

APP_DIR = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)
EXE_DIR = Path(sys.executable).resolve().parent
# 隨身版：exe 旁邊有 portable.txt。設定、模型、錄音全部放在程式資料夾（隨身碟）裡，不寫入電腦
PORTABLE = FROZEN and (EXE_DIR / "portable.txt").exists()
if PORTABLE:
    DATA_DIR = EXE_DIR / "data"
    DEFAULT_OUT = EXE_DIR / "錄音"
elif FROZEN:  # 安裝版：設定與模型放使用者資料夾，錄音預設放「文件\會議錄音」
    DATA_DIR = winpaths.data_dir()
    DEFAULT_OUT = winpaths.special_folder(winpaths.CSIDL_PERSONAL) / "會議錄音"
else:
    DATA_DIR = APP_DIR
    DEFAULT_OUT = APP_DIR / "recordings"
DATA_DIR.mkdir(parents=True, exist_ok=True)
transcribe.MODELS_DIR = DATA_DIR / "models"
CONFIG_PATH = DATA_DIR / "config.json"
PROMPT_PATH = DATA_DIR / "prompt.txt"
MEDIA_EXT = {".m4a", ".mp3", ".wav", ".mp4", ".mkv", ".webm", ".aac", ".flac", ".ogg", ".mov", ".wma"}

DEFAULT_PROMPT = """你是專業的會議記錄秘書。以下是一場會議的逐字稿（由語音辨識產生，可能有錯字或同音字，請依上下文自行修正）。
請用繁體中文整理成會議記錄，包含：

1. 會議摘要（3～5 句）
2. 討論重點（依主題分段條列）
3. 決議事項
4. 待辦事項（表格：事項｜負責人｜期限；逐字稿沒提到的欄位填「未定」）
5. 待確認 / 未解決的問題

逐字稿中的 [時:分:秒] 是時間戳，重要結論請附上對應時間以便回查。不要編造逐字稿中沒有的內容。"""

SITES = {"Claude": "https://claude.ai/new", "ChatGPT": "https://chatgpt.com/"}
LANGS = {"中文": "zh", "English": "en", "自動偵測": "auto"}
MODELS = ["base", "small", "medium", "large-v3-turbo"]


END_GRACE = 20          # 會議軟體放開麥克風且喇叭無聲幾秒後，判定會議結束
SILENCE_ASK = 15 * 60   # 喇叭與麥克風都沒聲音幾秒後，跳出提示問要不要繼續錄
SILENCE_WAIT = 5 * 60   # 提示後多久沒回應才自動停止（手動錄製時，使用者還在操作電腦就不會停）
SILENCE_SNOOZE = 45 * 60  # 手動錄製按「繼續錄製」後，多久之內不再問（無聲示範常常很長）
SYS_SOUND = 0.01        # 喇叭聲音峰值超過此值視為「有聲音」（約 -40 dB）
MIC_SOUND = 0.03        # 麥克風峰值超過此值視為「有人說話」（避開一般環境底噪）
TITLE = f"{winpaths.APP_NAME} v{VERSION}" + ("（隨身版）" if PORTABLE else "")
ICON_PATH = Path(getattr(sys, "_MEIPASS", APP_DIR)) / "assets" / "icon.ico"


def set_icon(win):
    try:
        win.iconbitmap(default=str(ICON_PATH))   # default= 讓之後開的視窗（剪輯視窗等）也套用
    except Exception:
        pass


def load_config():
    cfg = {"output_dir": str(DEFAULT_OUT), "system": True, "mic": True,
           "screen": False, "auto_transcribe": True, "model": "small", "lang": "中文",
           "mic_name": "", "auto_meeting": True, "send_frames": True,
           "local_only": False, "mark_before": markers.BEFORE, "mark_after": markers.AFTER, "mark_key": hotkey.DEFAULT}
    if PORTABLE:   # 到客戶端錄螢幕操作：預設錄螢幕、不自動偵測會議
        cfg.update(screen=True, auto_meeting=False)
    try:
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except Exception:
        pass
    if PORTABLE and not Path(cfg["output_dir"]).is_absolute():
        cfg["output_dir"] = str(EXE_DIR / cfg["output_dir"])   # 隨身碟換電腦磁碟代號會變，存相對路徑
    return cfg


def portable_path(p):
    """隨身版：程式資料夾內的路徑存成相對路徑，換電腦（磁碟代號不同）也找得到。"""
    if PORTABLE:
        try:
            return str(Path(p).resolve().relative_to(EXE_DIR))
        except ValueError:
            pass
    return str(p)


def fmt_time(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.rec = None
        self.jobs = 0              # 背景工作數（合成 / 轉逐字稿）
        self.q = queue.Queue()     # 背景執行緒 → UI
        self.auto_rec = False      # 這次錄製是否由「偵測到會議」自動開始
        self.meeting_seen = False  # 錄製期間是否曾偵測到會議軟體在用麥克風
        self.suppress = False      # 使用者在會議中手動停止 → 這場會議不再自動開錄
        self.detect_hits = 0
        self.idle_since = None     # 會議軟體從何時開始不再收音
        self.last_sys_sound = self.last_any_sound = 0.0
        self.rec_has_audio = False
        self.silence = None        # 「還要繼續錄嗎」提示視窗
        self.silence_since = 0.0   # 提示開始倒數的時間
        self.alerts_seen = 0       # 已顯示過幾則錄製異常
        self.hotkey = None         # 標記快速鍵，只在錄製期間註冊
        self.marks = 0             # 這一場已標記幾個
        self.working = []          # 背景工作正在讀寫的會議資料夾
        self.poll_n = 0
        if not PROMPT_PATH.exists():
            PROMPT_PATH.write_text(DEFAULT_PROMPT, encoding="utf-8")

        root.title(TITLE)
        s = root.winfo_fpixels("1i") / 96.0  # 依螢幕縮放比例調整視窗大小
        root.geometry(f"{int(660 * s)}x{int(760 * s)}")
        root.minsize(int(620 * s), int(640 * s))
        set_icon(root)
        self.had_config = CONFIG_PATH.exists()
        menubar = tk.Menu(root)
        setm = tk.Menu(menubar, tearoff=0)
        setm.add_command(label="標記設定（前後秒數、快速鍵）…", command=self.mark_settings)
        menubar.add_cascade(label="設定", menu=setm)
        extensions.call("menu", self, menubar)
        helpm = tk.Menu(menubar, tearoff=0)
        helpm.add_command(label="本版更新內容", command=lambda: about.show_whats_new(root))
        helpm.add_command(label="完整更版紀錄（GitHub）", command=lambda: self.open_web(about.CHANGELOG_URL))
        helpm.add_command(label="使用說明與原始碼（GitHub）", command=lambda: self.open_web(about.GITHUB_URL))
        helpm.add_separator()
        helpm.add_command(label="關於會議錄音工具", command=lambda: about.show_about(root, self.open_web))
        menubar.add_cascade(label="說明", menu=helpm)
        root.config(menu=menubar)
        pad = dict(padx=12, pady=4)

        # ---- 錄製設定 ----
        box = ttk.LabelFrame(root, text="錄製")
        box.pack(fill="x", **pad)
        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=4)
        # name_var 只代表「下一場」的名稱：成功開錄就清空，當場名稱改以 rec.folder 為準（BUG-001）
        self.name_label = ttk.Label(row, text="會議名稱")
        self.name_label.pack(side="left")
        self.name_var = tk.StringVar()
        tip(ttk.Entry(row, textvariable=self.name_var),
            "這場會議的名稱，會用在資料夾名稱（例如 2026-11-19_1400_週會）。\n"
            "名稱只用一場：開始錄製後欄位會清空，錄製中輸入的是「下一場」的名稱。\n"
            "已經錄好的會議要改名，請在清單上按 F2。\n"
            "留白時自動錄製會用會議軟體名稱，手動錄製則叫「會議」。"
            ).pack(side="left", fill="x", expand=True, padx=6)

        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=2)
        self.sys_var = tk.BooleanVar(value=self.cfg["system"])
        self.mic_var = tk.BooleanVar(value=self.cfg["mic"])
        self.scr_var = tk.BooleanVar(value=self.cfg["screen"])
        tip(ttk.Checkbutton(row, text="會議聲音（電腦播放的聲音）", variable=self.sys_var),
            "錄下喇叭 / 耳機裡聽到的聲音，也就是其他與會者說的話。").pack(side="left")
        tip(ttk.Checkbutton(row, text="麥克風", variable=self.mic_var),
            "錄下你自己說的話。").pack(side="left", padx=10)
        tip(ttk.Checkbutton(row, text="錄螢幕", variable=self.scr_var),
            "同時錄下整個螢幕畫面（video.mp4）。\n之後可擷取「關鍵畫面」附給 AI，辨識誰在說話、簡報內容。").pack(side="left")

        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=2)
        ttk.Label(row, text="麥克風").pack(side="left")
        self.mic_combo = tip(ttk.Combobox(row, state="readonly"), "選擇要錄哪一支麥克風。")
        self.mic_combo.pack(side="left", fill="x", expand=True, padx=6)
        tip(ttk.Button(row, text="重新整理", width=8, command=self.refresh_mics),
            "插拔耳機或麥克風後，按這裡重新讀取清單。").pack(side="left")
        self.check_btn = tip(ttk.Button(row, text="錄製前檢查", width=10, command=self.precheck),
                             "實際試收兩秒聲音，確認喇叭、麥克風、螢幕擷取和儲存空間都正常。\n重要會議或到客戶端錄製前建議按一次。")
        self.check_btn.pack(side="left", padx=(4, 0))
        self.refresh_mics()

        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=6)
        self.rec_btn = tk.Button(row, text="●  開始錄製", font=("Microsoft JhengHei UI", 12, "bold"),
                                 bg="#c62828", fg="white", activebackground="#8e0000",
                                 activeforeground="white", relief="flat", width=14, height=2,
                                 command=self.toggle_record)
        tip(self.rec_btn, "開始 / 停止錄製。停止後會自動合成檔案，並依設定轉逐字稿。")
        self.rec_btn.pack(side="left")
        self.pause_btn = tk.Button(row, text="⏸  暫停", font=("Microsoft JhengHei UI", 11), relief="flat", width=8, height=2,
                                   bg="#cfd8dc", state="disabled", command=self.toggle_pause)
        tip(self.pause_btn, "暫停期間完全不錄聲音和畫面，按「繼續」後接在同一個檔案裡。\n計時和標記都以錄到的內容為準，不含暫停的時間。")
        self.pause_btn.pack(side="left", padx=(6, 0))
        self.mark_btn = tk.Button(row, text="⚑  標記", font=("Microsoft JhengHei UI", 11), relief="flat", width=8, height=2,
                                  bg="#cfd8dc", state="disabled", command=self.add_mark)
        tip(self.mark_btn, self._mark_help())
        self.mark_btn.pack(side="left", padx=(6, 0))
        self.timer_var = tk.StringVar(value="00:00:00")
        tip(ttk.Label(row, textvariable=self.timer_var, font=("Consolas", 22)),
            "已錄製的時間（不含暫停）。").pack(side="left", padx=12)
        meters = ttk.Frame(row); meters.pack(side="left", fill="x", expand=True)
        self.sys_meter = self._meter(meters, "會議", "會議聲音的音量。有人說話時應該會跳動，完全不動代表沒錄到。")
        self.mic_meter = self._meter(meters, "麥克風", "麥克風的音量。你說話時應該會跳動。")

        # 錄製異常（裝置中斷、空間不足…）固定顯示在這裡，直到停止錄製；平常不占位置
        self.alert_var = tk.StringVar()
        self.alert_label = tk.Label(box, textvariable=self.alert_var, bg="#fff3cd", fg="#7a4f01", anchor="w",
                                    justify="left", wraplength=int(600 * s), padx=8, pady=4)

        self.opt_row = row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=(0, 6))
        self.auto_var = tk.BooleanVar(value=self.cfg["auto_transcribe"])
        tip(ttk.Checkbutton(row, text="錄完自動轉逐字稿", variable=self.auto_var),
            "錄製結束後自動在這台電腦上轉成逐字稿（音檔不會上傳）。\n有錄螢幕的話也會一併擷取關鍵畫面。").pack(side="left")
        ttk.Label(row, text="語言").pack(side="left", padx=(14, 2))
        self.lang_combo = tip(ttk.Combobox(row, state="readonly", width=8, values=list(LANGS)),
                              "會議使用的語言。中英夾雜選「中文」即可。")
        self.lang_combo.set(self.cfg["lang"] if self.cfg["lang"] in LANGS else "中文")
        self.lang_combo.pack(side="left")
        ttk.Label(row, text="模型").pack(side="left", padx=(14, 2))
        self.model_combo = tip(ttk.Combobox(row, state="readonly", width=14, values=MODELS),
                               "語音辨識模型：越大越準但越慢。\nbase 最快、small 平衡（建議）、medium / large-v3-turbo 最準。\n第一次使用某個模型時會自動下載。")
        self.model_combo.set(self.cfg["model"] if self.cfg["model"] in MODELS else "small")
        self.model_combo.pack(side="left")

        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=(0, 6))
        self.meet_var = tk.BooleanVar(value=self.cfg["auto_meeting"])
        tip(ttk.Checkbutton(row, text="會議開始時自動錄製（並縮小視窗），會議結束自動停止",
                            variable=self.meet_var, command=self.save_config),
            "偵測到 Zoom、Teams、Google Meet、LINE 等會議軟體開始使用麥克風時自動開錄，\n"
            "會議軟體放開麥克風、而且喇叭 20 秒沒聲音時自動停止。\n"
            "喇叭和麥克風都連續 15 分鐘沒聲音時會跳出提示，5 分鐘內沒回應才停止並存檔；\n"
            "手動開始的錄製，只要你還在操作電腦（例如無聲示範）就不會停。\n"
            "程式要開著才偵測得到。").pack(side="left")
        self.boot_var = tk.BooleanVar(value=winpaths.startup_shortcut().exists())
        boot = tip(ttk.Checkbutton(row, text="開機時自動開啟", variable=self.boot_var, command=self.toggle_startup),
                   "開機後自動開啟並縮小到工作列，等會議開始就自動錄。" +
                   ("\n隨身版不提供（隨身碟拔掉後捷徑會失效，也不該在客戶電腦留下設定）。" if PORTABLE else ""))
        boot.pack(side="left", padx=10)
        if PORTABLE:
            boot.state(["disabled"])

        # ---- 錄製清單 ----
        box = ttk.LabelFrame(root, text="會議清單")
        box.pack(fill="both", expand=True, **pad)
        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=4)
        self.dir_var = tk.StringVar(value=self.cfg["output_dir"])
        tip(ttk.Label(row, textvariable=self.dir_var, foreground="#555"),
            "錄音檔儲存的資料夾。").pack(side="left", fill="x", expand=True)
        tip(ttk.Button(row, text="變更資料夾", command=self.change_dir),
            "改變錄音檔儲存的資料夾。").pack(side="left")
        tip(ttk.Button(row, text="匯入錄音檔", command=self.import_file),
            "把其他地方的錄音 / 錄影檔（mp3、m4a、mp4…）加進清單，\n就能用同樣的方式剪輯、轉逐字稿、做會議記錄。").pack(side="left", padx=4)

        lf = ttk.Frame(box); lf.pack(fill="both", expand=True, padx=8)
        self.listbox = tk.Listbox(lf, activestyle="none", font=("Microsoft JhengHei UI", 10))
        tip(self.listbox, "所有會議。[影片] = 有錄螢幕，[逐字稿] = 已轉好逐字稿，[關鍵畫面] = 已擷取畫面，\n[可復原] = 沒有正常結束的錄製，按右鍵「復原錄製」救回，[有缺口] = 錄製中有一段沒錄到。\n雙擊開啟「檢視 / 剪輯」，按 F2 或右鍵可重新命名。")
        self.listbox.bind("<Double-Button-1>", lambda e: self.open_editor())
        self.listbox.bind("<F2>", lambda e: self.rename_selected())
        self.listbox.bind("<Button-3>", self.list_menu)
        self.ctx = tk.Menu(root, tearoff=0)
        self.ctx.add_command(label="檢視 / 剪輯", command=self.open_editor)
        self.ctx.add_command(label="重新命名…　F2", command=self.rename_selected)
        self.ctx.add_command(label="開啟資料夾", command=self.open_folder)
        self.ctx.add_separator()
        self.ctx.add_command(label="錄製狀況（暫停與缺口）", command=self.show_record_info)
        self.ctx.add_command(label="復原錄製", command=self.recover_selected)
        sb = ttk.Scrollbar(lf, command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=(6, 2))
        tip(ttk.Button(row, text="檢視 / 剪輯", command=self.open_editor),
            "看波形、試聽、看畫面，剪掉多餘的部分或另存其中一段。").pack(side="left")
        tip(ttk.Button(row, text="轉逐字稿", command=self.transcribe_selected),
            "把選取的會議轉成帶時間戳的逐字稿（在這台電腦上處理）。").pack(side="left", padx=4)
        tip(ttk.Button(row, text="擷取關鍵畫面", command=self.keyframes_selected),
            f"從錄影中找出畫面有變化的時刻，每 4 個畫面拼成一張並標上時間，\n最多 {keyframes.DEFAULT_MAX_SHEETS} 張圖。"
            "送到 AI 時一起附上，可辨識發言者、簡報內容，又比直接上傳影片省很多 token。").pack(side="left")
        tip(ttk.Button(row, text="會議紀錄", command=self.open_notes),
            "把你標記過的地方整理成決議、待辦、問題，輸出 HTML 和 Markdown。\n在這台電腦上完成，不經過 AI，沒有網路也能用。").pack(side="left", padx=4)
        tip(ttk.Button(row, text="開啟資料夾", command=self.open_folder),
            "在檔案總管開啟選取的會議資料夾。").pack(side="right")
        tip(ttk.Button(row, text="重新命名", command=self.rename_selected),
            "修改選取會議的名稱（資料夾名稱），例如把「Zoom」改成「週會」。\n也可以在清單上按 F2 或按右鍵。").pack(side="right", padx=4)
        tip(ttk.Button(row, text="編輯提示詞", command=lambda: os.startfile(PROMPT_PATH)),
            "修改送給 AI 的指示（會議記錄的格式、要整理哪些項目）。").pack(side="right", padx=4)

        row = ttk.Frame(box); row.pack(fill="x", padx=8, pady=(2, 6))
        send_tip = ("複製「提示詞＋逐字稿」並開啟 {}，在輸入框按 Ctrl+V 貼上即可。\n"
                    "有關鍵畫面時會同時開啟圖片資料夾，把圖片拖進對話框一起送出。")
        self.send_btns = [tip(ttk.Button(row, text=f"送到 {site}", command=lambda s=site: self.send(s)), send_tip.format(site))
                          for site in SITES]
        for b in self.send_btns:
            b.pack(side="left", padx=(0, 4))
        self.frames_var = tk.BooleanVar(value=self.cfg["send_frames"])
        tip(ttk.Checkbutton(row, text="附上關鍵畫面", variable=self.frames_var, command=self.save_config),
            "有錄影的會議，送出時一併附上關鍵畫面拼貼圖（還沒擷取的話會先擷取）。").pack(side="left", padx=8)
        self.local_var = tk.BooleanVar(value=self.cfg["local_only"])
        tip(ttk.Checkbutton(row, text="僅本機模式", variable=self.local_var, command=self.apply_local_only),
            "處理機密會議時勾選：不開啟任何外部網站、不把逐字稿複製到剪貼簿、不下載語音模型。\n"
            "錄製、轉逐字稿、標記、問題單、會議紀錄都照常使用。").pack(side="right")

        extensions.call("buttons", self, row)

        # ---- 狀態列 ----
        row = ttk.Frame(root); row.pack(fill="x", padx=12)
        self.pct_var = tk.StringVar(value="")
        ttk.Label(row, textvariable=self.pct_var, width=5, anchor="e",
                  font=("Consolas", 11, "bold")).pack(side="right")
        self.progress = ttk.Progressbar(row, maximum=1.0)
        self.progress.pack(side="left", fill="x", expand=True, ipady=4)
        self.status_var = tk.StringVar(value="就緒")
        ttk.Label(root, textvariable=self.status_var, anchor="w", wraplength=int(610 * s)).pack(fill="x", padx=12, pady=(2, 8))

        self.apply_local_only(save=False)
        self.refresh_list()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.tick)
        root.after(800, self.maybe_whats_new)
        root.after(1500, self.offer_recovery)
        extensions.call("ready", self)

    def maybe_whats_new(self):
        """更新後第一次開啟時，跳出本版更新內容（全新安裝不跳）。"""
        if self.cfg.get("seen_version") == VERSION:
            return
        if not self.had_config:       # 全新安裝：直接記下版本，不打擾
            self.cfg["seen_version"] = VERSION
            self.save_config()
            return
        if self.root.state() == "iconic" or self.rec:   # 開機縮小待命 / 錄製中：等使用者打開視窗再說
            self.root.after(3000, self.maybe_whats_new)
            return
        self.cfg["seen_version"] = VERSION
        self.save_config()
        about.show_whats_new(self.root, first_time=True)

    # ---------- 小工具 ----------
    def _meter(self, parent, label, help_text):
        row = ttk.Frame(parent); row.pack(fill="x", pady=1)
        ttk.Label(row, text=label, width=6).pack(side="left")
        bar = tip(ttk.Progressbar(row, maximum=1.0), help_text)
        bar.pack(side="left", fill="x", expand=True)
        return bar

    def out_dir(self):
        d = Path(self.cfg["output_dir"])
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_config(self):
        self.cfg.update(system=self.sys_var.get(), mic=self.mic_var.get(), screen=self.scr_var.get(),
                        auto_transcribe=self.auto_var.get(), model=self.model_combo.get(),
                        lang=self.lang_combo.get(), mic_name=self.mic_combo.get(),
                        auto_meeting=self.meet_var.get(), send_frames=self.frames_var.get(), local_only=self.local_var.get())
        cfg = dict(self.cfg, output_dir=portable_path(self.cfg["output_dir"]))
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def apply_local_only(self, save=True):
        """僅本機模式：不開外部網站、不複製全文、不下載模型。"""
        on = self.local_var.get()
        transcribe.OFFLINE = on
        for b in self.send_btns:
            b.state(["disabled"] if on else ["!disabled"])
        if save:
            self.save_config()
            self.status("僅本機模式：不會開啟外部網站、複製逐字稿或下載模型" if on else "已關閉僅本機模式")

    def open_web(self, url):
        """程式裡所有開啟外部網站的動作都經過這裡。"""
        if self.local_var.get():
            messagebox.showinfo("僅本機模式", f"目前是僅本機模式，不開啟外部網站。\n\n需要的話請自行輸入網址：\n{url}")
            return False
        webbrowser.open(url)
        return True

    @property
    def busy(self):
        return self.jobs > 0

    def status(self, msg, frac=None):
        self.status_var.set(msg)
        if frac is not None:
            self.progress["value"] = frac
            self.pct_var.set(f"{frac * 100:.0f}%" if self.busy and 0 < frac <= 1 else "")

    def toggle_startup(self):
        lnk = winpaths.startup_shortcut()
        try:
            if self.boot_var.get():
                if FROZEN:
                    target, args = Path(sys.executable), "--minimized"
                else:
                    target = Path(sys.executable).with_name("pythonw.exe")
                    args = f'"{APP_DIR / "app.py"}" --minimized'
                winpaths.make_shortcut(lnk, target, args, workdir=APP_DIR)
            else:
                lnk.unlink(missing_ok=True)
        except Exception as e:
            self.boot_var.set(lnk.exists())
            messagebox.showerror("會議錄音工具", f"無法設定開機自動開啟：{e}")

    def refresh_mics(self):
        try:
            mics = recorder.list_microphones()
        except Exception as e:
            mics = []
            self.root.after(0, lambda: self.status(f"無法列出麥克風：{e}"))
        names = [m["name"] for m in mics]
        self.mic_combo["values"] = names
        saved = self.cfg.get("mic_name")
        default = next((m["name"] for m in mics if m["default"]), names[0] if names else "")
        self.mic_combo.set(saved if saved in names else default)

    def refresh_list(self, select=None):
        self.sessions = sorted((p for p in self.out_dir().iterdir() if p.is_dir() and p.name != extensions.RESERVED), reverse=True)
        self.listbox.delete(0, "end")
        for p in self.sessions:
            tags = self.state_tags(p)
            if (p / "video.mp4").exists():
                tags.append("影片")
            if (p / "transcript.txt").exists():
                tags.append("逐字稿")
            if (p / keyframes.OUT_DIR).exists():
                tags.append("關鍵畫面")
            self.listbox.insert("end", p.name + (f"   [{'、'.join(tags)}]" if tags else ""))
        if select in self.sessions:
            i = self.sessions.index(select)
            self.listbox.selection_set(i)
            self.listbox.see(i)

    def state_tags(self, folder):
        if self.rec and self.rec.folder == folder:
            return ["錄製中"]
        if finalize.raw_files(folder):
            return ["可復原"] if finalize.recoverable(folder) else ["處理中"]
        if (folder / session.META).exists() and session.load(folder)["gaps"]:
            return ["有缺口"]
        return []

    def selected(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showinfo("會議錄音工具", "請先在清單中選一場會議。")
            return None
        return self.sessions[sel[0]]

    @staticmethod
    def media_of(folder):
        for name in ("audio.m4a", "video.mp4"):
            if (folder / name).exists():
                return folder / name
        return next((f for f in sorted(folder.iterdir()) if f.suffix.lower() in MEDIA_EXT), None)

    # ---------- 錄製 ----------
    def toggle_record(self):
        if self.rec:
            if self.meeting_seen or self.auto_rec:
                self.suppress = True  # 會議還沒結束就手動停止 → 這場不要再自動開錄
            self.stop_record()
            return
        if not (self.sys_var.get() or self.mic_var.get() or self.scr_var.get()):
            messagebox.showinfo("會議錄音工具", "請至少勾選一種錄製來源。")
            return
        minutes = recorder.free_minutes(self.out_dir(), self.scr_var.get())
        if minutes < 5:
            messagebox.showerror("無法開始錄製", f"儲存空間不足，大約只能再錄 {minutes:.0f} 分鐘。\n請先清出空間，或按「變更資料夾」換一個位置。")
            return
        if minutes < 60 and not messagebox.askyesno(
                "儲存空間不多了", f"目前的儲存位置大約只能再錄 {minutes:.0f} 分鐘，空間用完時會自動停止並存檔。\n\n要繼續錄嗎？"):
            return
        self.start_record()

    def start_record(self, auto_name=None):
        typed = self.name_var.get()
        folder = None
        try:
            folder = session.create_folder(self.out_dir(), session.clean_name(typed) or auto_name)
            rec = recorder.Recorder(folder, system=self.sys_var.get(), mic=self.mic_var.get(),
                                    mic_name=self.mic_combo.get() or None, screen=self.scr_var.get(),
                                    source="auto" if auto_name else "manual")
            rec.start()
        except Exception as e:
            if folder:   # 這個資料夾是剛剛才建立的，裡面只有失敗的暫存檔；不刪會變成一場空會議
                shutil.rmtree(folder, ignore_errors=True)
            if auto_name:
                self.status(f"偵測到 {auto_name} 會議，但無法開始錄製：{e}")
            else:
                messagebox.showerror("無法開始錄製", str(e))
            return False
        # 成功開錄才算用掉這個名稱；當場名稱已固定在 rec.folder，之後欄位屬於下一場
        self.name_var.set("")
        self.name_label.config(text="下一場名稱")
        self.rec = rec
        self.auto_rec = bool(auto_name)
        self.meeting_seen = bool(auto_name)
        self.idle_since = None
        self.last_sys_sound = self.last_any_sound = time.monotonic()
        self.rec_has_audio = self.sys_var.get() or self.mic_var.get()
        self.alerts_seen = 0
        self.show_alert("")
        self.pause_btn.config(text="⏸  暫停", state="normal")
        self.marks = 0
        self.mark_btn.config(text="⚑  標記", state="normal")
        try:      # 記下按鍵當下的位置再交給主執行緒，主視窗忙碌時也不會差幾秒
            self.hotkey = hotkey.Hotkey(self.cfg["mark_key"], lambda: self.q.put(("mark", rec, rec.elapsed())))
            note = "" if self.hotkey.ok else f"。快速鍵 {self.hotkey.label} 被其他程式占用，請用「標記」按鈕"
        except ValueError:
            self.hotkey, note = None, "。快速鍵設定有誤，請到「設定」修改"
        self.save_config()
        self.rec_btn.config(text="■  停止錄製", bg="#37474f", activebackground="#102027")
        how = f"偵測到 {auto_name} 會議，自動錄製中" if auto_name else "錄製中"
        self.status(f"{how} → {folder.name}{note}", 0)
        return True

    # ---------- 標記 ----------
    def _mark_help(self):
        return (f"有重要的事就按一下，記住前 {self.cfg['mark_before']:g} 秒到後 {self.cfg['mark_after']:g} 秒。\n"
                f"視窗縮小時按 {self.cfg['mark_key']} 也可以。錄完在「檢視 / 剪輯」補上內容、開問題單，或整理成會議紀錄。")

    def add_mark(self, rec=None, at=None):
        by_key = at is not None
        rec = rec or self.rec
        if not rec or rec is not self.rec:
            return
        m = markers.new(session.ms(rec.elapsed() if at is None else at), self.cfg["mark_before"], self.cfg["mark_after"])
        try:
            markers.add(rec.folder, m)
        except OSError as e:
            self.show_alert(f"⚠ 標記沒有存成功：{e}")
            return
        self.marks += 1
        self.mark_btn.config(text=f"⚑  標記 {self.marks}")
        text = f"已標記 {finalize.clock(m['at_ms'])}（第 {self.marks} 個）"
        self.status(text)
        if by_key:       # 用快速鍵時主視窗通常不在前面，另外給提示
            monitor_ui.Toast(self.root, "⚑ " + text)

    def mark_settings(self):
        r = dialogs.MarkSettings(self.root, self.cfg["mark_before"], self.cfg["mark_after"], self.cfg["mark_key"]).show()
        if r:
            self.cfg["mark_before"], self.cfg["mark_after"], self.cfg["mark_key"] = r
            self.save_config()
            self.mark_btn.tooltip.text = self._mark_help()
            self.status("標記設定已儲存" + ("，快速鍵從下一場開始生效" if self.rec else ""))

    def open_notes(self):
        folder = self.selected()
        if folder:
            if self.rec and self.rec.folder == folder:
                messagebox.showinfo("會議錄音工具", "這場會議正在錄製中，停止錄製後再整理會議紀錄。")
                return
            notes_ui.NotesWindow(self.root, folder)

    def stop_record(self, reason=None):
        rec, self.rec = self.rec, None
        self.auto_rec = self.meeting_seen = False
        self.name_label.config(text="會議名稱")
        self.root.title(TITLE)
        self.rec_btn.config(text="●  開始錄製", bg="#c62828", activebackground="#8e0000")
        self.sys_meter["value"] = self.mic_meter["value"] = 0
        self.pause_btn.config(text="⏸  暫停", state="disabled")
        self.mark_btn.config(text="⚑  標記", state="disabled")
        self.release_hotkey()
        self.close_silence()
        self.show_alert("")
        self.status((reason + "，" if reason else "") + "合成檔案中…")
        auto = self.auto_var.get()
        self.run_bg(lambda: self._finish(rec, auto), rec.folder)

    def release_hotkey(self):
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None

    def toggle_pause(self):
        """暫停 / 繼續。開關裝置要一點時間，放背景做；聲音和畫面在按下的當下就截止。"""
        rec = self.rec
        if not rec:
            return
        self.pause_btn.config(state="disabled")
        going = not rec.paused

        def job():
            try:
                (rec.pause if going else rec.resume)()
            finally:
                self.q.put(("call", lambda: self._pause_changed(rec)))
        self.run_bg(job)

    def _pause_changed(self, rec):
        if self.rec is not rec:
            return             # 等待期間已經停止
        self.last_sys_sound = self.last_any_sound = time.monotonic()
        self.pause_btn.config(state="normal", text="▶  繼續" if rec.paused else "⏸  暫停")
        self.status("已暫停，目前沒有錄聲音和畫面。按「繼續」接著錄" if rec.paused else f"錄製中 → {rec.folder.name}")

    def show_alert(self, text):
        self.alert_var.set(text)
        if text:
            self.alert_label.pack(fill="x", padx=8, pady=(0, 6), before=self.opt_row)
        else:
            self.alert_label.pack_forget()

    def watch_recording(self):
        """每 0.1 秒看一次錄製引擎的回報：新的異常要提示，無法繼續錄就停止並存檔。"""
        new = self.rec.alerts[self.alerts_seen:]
        if new:
            self.alerts_seen += len(new)
            self.show_alert("⚠ " + "\n⚠ ".join(self.rec.alerts[-3:]))
            monitor_ui.flash(self.root)
        if self.rec.fault:
            reason = self.rec.fault
            if self.auto_rec or self.meeting_seen:
                self.suppress = True       # 問題還在，不要馬上又自動開錄
            self.stop_record(reason=reason)
            monitor_ui.flash(self.root)
            self.root.after(200, lambda: messagebox.showwarning(
                "錄製已停止", f"{reason}，錄製已停止。\n\n已經錄到的內容會保留並存檔，完成後請在會議清單確認。"))

    def precheck(self):
        if self._blocked():
            return
        args = (self.out_dir(), self.sys_var.get(), self.mic_var.get(), self.mic_combo.get() or None, self.scr_var.get())
        self.check_btn.config(state="disabled")
        self.status("檢查中，請對麥克風說幾句話…", 0)

        def job():
            try:
                result = recorder.precheck(*args)
                self.q.put(("call", lambda: self._show_precheck(result)))
            finally:
                self.q.put(("call", lambda: self.check_btn.config(state="normal")))
        self.run_bg(job)

    def _show_precheck(self, result):
        bad = sum(level != "ok" for level, _ in result)
        self.status("檢查完成，可以開始錄製" if not bad else f"檢查完成，有 {bad} 項需要注意", 0)
        text = "\n\n".join({"ok": "✔ ", "warn": "⚠ ", "fail": "✘ "}[level] + msg for level, msg in result)
        (messagebox.showwarning if bad else messagebox.showinfo)("錄製前檢查", text or "沒有勾選任何錄製來源。")

    # ---------- 太久沒聲音 ----------
    def check_silence(self, now):
        """太久沒聲音：先提示，沒回應才停。手動錄製時，只要使用者還在操作電腦就不停（無聲示範）。"""
        if not self.rec_has_audio or now - self.last_any_sound < SILENCE_ASK:
            self.close_silence()
            return
        if not self.silence:
            self.silence_since = now
            self.silence = monitor_ui.SilencePrompt(self.root, SILENCE_ASK // 60, self.keep_recording, self.stop_silent)
            monitor_ui.flash(self.root)
        meeting = self.auto_rec or self.meeting_seen
        quiet = now - self.silence_since if meeting else min(now - self.silence_since, monitor_ui.user_idle())
        if quiet >= SILENCE_WAIT:
            self.stop_record(reason=f"已連續 {(SILENCE_ASK + SILENCE_WAIT) // 60} 分鐘沒有聲音，提示後沒有回應，自動停止錄製")
        elif not meeting and monitor_ui.user_idle() < 60:
            self.silence.countdown(None)
        else:
            self.silence.countdown(SILENCE_WAIT - quiet)

    def close_silence(self):
        if self.silence:
            self.silence.destroy()
            self.silence = None

    def keep_recording(self):
        snooze = 0 if self.auto_rec or self.meeting_seen else SILENCE_SNOOZE
        self.last_any_sound = time.monotonic() + snooze
        self.close_silence()

    def stop_silent(self):
        if self.auto_rec or self.meeting_seen:
            self.suppress = True
        self.stop_record()

    # ---------- 復原 ----------
    def offer_recovery(self):
        """啟動時發現沒有正常結束的錄製就詢問；縮小待命或錄製中先不打擾，清單上一樣看得到 [可復原]。"""
        if self.root.state() == "iconic" or self.rec or self.busy:
            self.root.after(3000, self.offer_recovery)
            return
        found = [p for p in self.sessions if finalize.recoverable(p)]
        if found and messagebox.askyesno(
                "發現沒有正常結束的錄製", f"有 {len(found)} 場錄製上次沒有正常結束：\n\n" + "\n".join(p.name for p in found[:5])
                + ("\n…" if len(found) > 5 else "") + "\n\n要現在復原嗎？（之後也可以在清單按右鍵「復原錄製」）"):
            self.recover(found)

    def recover_selected(self):
        folder = self.selected()
        if not folder or self._blocked():
            return
        if not finalize.recoverable(folder):
            messagebox.showinfo("會議錄音工具", "這場會議沒有需要復原的內容。")
            return
        self.recover([folder])

    def recover(self, folders):
        auto = self.auto_var.get()

        def job():
            failed = []
            for i, folder in enumerate(folders, 1):
                self.q.put(("status", f"復原中（{i}/{len(folders)}）：{folder.name}", 0))
                try:
                    out = finalize.recover(folder)
                except Exception as e:
                    failed.append(f"{folder.name}：{e}")
                    continue
                self._after_media(folder, out, auto)
            if failed:
                raise RuntimeError("有錄製無法復原，原始片段都還在：\n\n" + "\n".join(failed))
        self.run_bg(job, *folders)

    def show_record_info(self):
        folder = self.selected()
        if folder:
            lines = finalize.describe(session.load(folder))
            messagebox.showinfo("錄製狀況", f"{folder.name}\n\n" + ("\n".join(lines) or "沒有暫停或缺口的紀錄。"))

    # ---------- 自動偵測會議 ----------
    def poll_meeting(self):
        if not self.meet_var.get():
            self.detect_hits = 0
            return
        if self.rec:
            now = time.monotonic()
            busy = meetwatch.mic_busy_by_meeting_app()   # None = 讀取失敗，當作不知道
            if busy:
                self.meeting_seen = True
                self.idle_since = None
            elif busy is False and self.meeting_seen:
                self.idle_since = self.idle_since or now
                # 會議軟體放開麥克風 20 秒，而且這 20 秒內喇叭也沒聲音 → 會議結束
                # （只看麥克風的話，靜音聽講時有些會議軟體會放開麥克風，會被誤停）
                if now - self.idle_since >= END_GRACE and (now - self.last_sys_sound >= END_GRACE or self.rec.paused):
                    self.stop_record(reason="會議已結束，自動停止錄製")
                    return
            self.check_silence(now)
            return
        if self.suppress:
            if meetwatch.mic_busy_by_meeting_app() is False:
                self.suppress = False
            return
        app = meetwatch.current_meeting()
        self.detect_hits = self.detect_hits + 1 if app else 0
        if app and self.detect_hits >= 2:   # 連續約 4 秒都在開會才開錄，避免測試麥克風之類的誤觸
            self.detect_hits = 0
            if self.start_record(auto_name=app):
                self.root.iconify()

    def _finish(self, rec, auto_transcribe):
        try:
            out = rec.stop()
        except Exception:
            self.q.put(("refresh", rec.folder))    # 清單標示 [可復原]
            raise
        self._after_media(rec.folder, out, auto_transcribe)

    def _after_media(self, folder, out, auto_transcribe):
        """成品完成（正常停止或復原）之後的自動處理。"""
        self.q.put(("refresh", folder))
        try:
            self._process(folder, out, auto_transcribe)
        finally:
            self.q.put(("call", lambda: extensions.call("recorded", self, folder)))

    def _process(self, folder, out, auto_transcribe):
        if auto_transcribe and out.get("video"):
            try:
                self._keyframes(folder)   # 很快（只讀關鍵影格），先做
            except Exception:
                pass
        if auto_transcribe and out["audio"]:
            self._transcribe(folder)
        else:
            self.q.put(("status", f"已儲存：{folder.name}", 0))
        n = len(session.load(folder)["gaps"])
        if n:
            self.q.put(("status", f"已儲存：{folder.name}。注意：有 {n} 段沒有錄到，按右鍵看「錄製狀況」", 0))

    # ---------- 關鍵畫面 ----------
    @staticmethod
    def video_of(folder):
        return next((f for f in sorted(folder.iterdir())
                     if f.suffix.lower() in editor.VIDEO_EXT and not f.name.startswith("_")), None)

    def _keyframes(self, folder):
        video = self.video_of(folder)
        if not video:
            raise RuntimeError("這場會議沒有錄影，無法擷取關鍵畫面。")
        sheets, _ = keyframes.extract(video, folder, duration=editor.probe_duration(video),
                                      progress=lambda frac, msg: self.q.put(("status", msg, frac)))
        self.q.put(("refresh", folder))
        return sheets

    def keyframes_selected(self):
        folder = self.selected()
        if not folder or self._blocked():
            return
        if not self.video_of(folder):
            messagebox.showinfo("會議錄音工具", "這場會議沒有錄影（錄製時沒有勾「錄螢幕」），無法擷取關鍵畫面。")
            return

        def job():
            sheets = self._keyframes(folder)
            self.q.put(("call", lambda: os.startfile(folder / keyframes.OUT_DIR)))
            self.q.put(("status", f"關鍵畫面完成：{len(sheets)} 張拼貼圖（已開啟資料夾）", 1.0))
        self.run_bg(job, folder)

    # ---------- 逐字稿 ----------
    def _transcribe(self, folder):
        media = self.media_of(folder)
        if not media:
            raise RuntimeError("這個資料夾裡沒有可轉逐字稿的音檔或影片。")
        partial = folder / "transcript.partial.txt"  # 邊辨識邊寫，完成才改名
        transcribe.transcribe(
            media, partial, model_name=self.model_combo.get(),
            language=LANGS[self.lang_combo.get()],
            progress=lambda frac, msg: self.q.put(("status", msg, frac)))
        partial.replace(folder / "transcript.txt")
        self.q.put(("refresh", folder))
        self.q.put(("status", f"逐字稿完成：{folder.name}　→ 可按「送到 Claude / ChatGPT」", 1.0))

    def transcribe_selected(self, then=None):
        folder = self.selected()
        if not folder or self._blocked():
            return

        def job():
            self._transcribe(folder)
            if then:
                self.q.put(("call", then))
        self.run_bg(job, folder)

    # ---------- 送到 AI ----------
    def send(self, site):
        folder = self.selected()
        if not folder:
            return
        if self.local_var.get():
            messagebox.showinfo("僅本機模式", "目前是僅本機模式，不會複製逐字稿，也不會開啟外部網站。\n要交給 AI 整理時，請先取消勾選「僅本機模式」。")
            return
        need_text = not (folder / "transcript.txt").exists()
        need_frames = (self.frames_var.get() and self.video_of(folder) is not None
                       and not keyframes.existing(folder)[0])
        if not (need_text or need_frames):
            self._send(site, folder)
            return
        if self._blocked():
            return
        todo = "、".join(x for x, n in (("轉逐字稿", need_text), ("擷取關鍵畫面", need_frames)) if n)
        if not messagebox.askyesno("會議錄音工具", f"這場會議要先{todo}，要現在開始嗎？\n（完成後會先讓你確認，再開啟 {site}）"):
            return

        def job():
            if need_frames:
                self._keyframes(folder)
            if need_text:
                self._transcribe(folder)
            self.q.put(("call", lambda: self._send(site, folder)))
        self.run_bg(job, folder)

    def _send(self, site, folder):
        if self.local_var.get():        # 轉逐字稿期間才勾選僅本機模式：不可以再往下做
            self.status("僅本機模式：已停止交給 AI 的動作，沒有複製任何內容", 0)
            return
        prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()
        transcript = (folder / "transcript.txt").read_text(encoding="utf-8").strip()
        sheets, index = keyframes.existing(folder) if self.frames_var.get() else ([], "")
        note = keyframes.prompt_note(sheets, index) if sheets else ""
        text = (f"{prompt}{note}\n\n會議：{folder.name}\n\n===== 逐字稿開始 =====\n{transcript}\n"
                "===== 逐字稿結束 =====")
        how = dialogs.Handoff(self.root, site, len(text), len(sheets)).show()
        if not how:
            self.status("已取消，沒有複製任何內容", 0)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()
        if how == "copy":
            self.status(f"提示詞＋逐字稿已複製（{len(text):,} 字），只在這台電腦的剪貼簿，還沒有傳出去", 0)
            return
        self.open_web(SITES[site])
        msg = f"提示詞＋逐字稿已複製（{len(text):,} 字）。在 {site} 的輸入框按 Ctrl+V 貼上"
        if sheets:
            os.startfile(folder / keyframes.OUT_DIR)
            msg += f"，再把剛開啟的資料夾裡 {len(sheets)} 張關鍵畫面圖片拖進對話框，一起送出。"
        else:
            msg += "後送出即可。"
        self.status(msg, 0)

    # ---------- 重新命名 ----------
    def list_menu(self, event):
        i = self.listbox.nearest(event.y)
        if 0 <= i < len(self.sessions):
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(i)
            self.ctx.tk_popup(event.x_root, event.y_root)

    def rename_selected(self):
        folder = self.selected()
        if not folder:
            return
        if self.rec and self.rec.folder == folder:
            messagebox.showinfo("會議錄音工具", "這場會議正在錄製中，停止錄製後才能改名。")
            return
        if self.busy:
            messagebox.showinfo("會議錄音工具", "目前有工作在處理中（合成、轉逐字稿或擷取畫面），完成後再改名。")
            return
        new = ask_name(self.root, folder.name)
        if not new or new == folder.name:
            return
        dest = folder.with_name(new)
        if dest.exists() and dest.resolve() != folder.resolve():
            messagebox.showerror("會議錄音工具", f"已經有一場叫「{new}」的會議了，請換個名稱。")
            return
        try:
            folder.rename(dest)
        except OSError as e:
            messagebox.showerror("會議錄音工具", f"無法改名：{e}\n\n請先關閉正在使用這場會議檔案的視窗"
                                 "（檢視 / 剪輯、播放器、檔案總管預覽）再試一次。")
            return
        self.refresh_list(select=dest)
        self.status(f"已改名：{folder.name} → {new}", 0)

    # ---------- 其他 ----------
    def open_editor(self):
        """轉逐字稿時也能開（可以先看畫面、開問題單），只有剪短原始檔會被擋下。"""
        folder = self.selected()
        if not folder:
            return
        if self.rec:
            messagebox.showinfo("會議錄音工具", "目前正在錄製，停止後再開啟，以免試聽的聲音被錄進去。")
            return
        if finalize.raw_files(folder):
            messagebox.showinfo("會議錄音工具", "這場會議還在合成檔案，請稍候。" if folder in self.working
                                else "這場會議沒有正常結束，請先按右鍵「復原錄製」。")
            return
        editor.Editor(self.root, folder, on_saved=lambda f: self.refresh_list(select=f), locked=lambda: folder in self.working,
                      mark_span=(self.cfg["mark_before"], self.cfg["mark_after"]))

    def open_folder(self):
        sel = self.listbox.curselection()
        os.startfile(self.sessions[sel[0]] if sel else self.out_dir())

    def change_dir(self):
        d = filedialog.askdirectory(initialdir=self.cfg["output_dir"], title="選擇錄音儲存資料夾")
        if d:
            self.cfg["output_dir"] = d
            self.dir_var.set(d)
            self.save_config()
            self.refresh_list()

    def import_file(self):
        f = filedialog.askopenfilename(
            title="選擇既有的會議錄音 / 錄影檔",
            filetypes=[("音訊 / 影片", " ".join("*" + e for e in sorted(MEDIA_EXT))), ("所有檔案", "*.*")])
        if not f:
            return
        src = Path(f)
        mtime = datetime.fromtimestamp(src.stat().st_mtime)
        folder = self.out_dir() / f"{mtime:%Y-%m-%d_%H%M}_{src.stem}"
        folder.mkdir(parents=True, exist_ok=True)
        self.status(f"複製 {src.name} 中…")
        self.run_bg(lambda: (shutil.copy2(src, folder / src.name),
                             self.q.put(("refresh", folder)),
                             self.q.put(("status", f"已匯入：{folder.name}", 0))))

    def _blocked(self):
        if self.busy or self.rec:
            messagebox.showinfo("會議錄音工具", "目前正在錄製或處理中，請稍候再試。")
            return True
        return False

    def run_bg(self, fn, *folders):
        self.jobs += 1
        self.working += folders

        def wrap():
            try:
                fn()
            except Exception as e:
                self.q.put(("error", str(e)))
            finally:
                self.q.put(("done", folders))
        threading.Thread(target=wrap, daemon=True).start()

    def tick(self):
        if self.rec:
            t = fmt_time(self.rec.elapsed())
            self.timer_var.set(t)
            # 縮小時在工作列也看得到；名稱用當場的資料夾名稱，不受欄位影響
            state = "⏸ 已暫停" if self.rec.paused else "● 錄製中"
            self.root.title(f"{state} {t}　{self.rec.folder.name} — {TITLE}")
            s, m = self.rec.levels()
            self.sys_meter["value"] = min(1.0, s ** 0.5)
            self.mic_meter["value"] = min(1.0, m ** 0.5)
            now = time.monotonic()
            if s > SYS_SOUND:
                self.last_sys_sound = now
            if s > SYS_SOUND or m > MIC_SOUND or self.rec.paused:      # 暫停中不算「沒聲音」
                self.last_any_sound = max(now, self.last_any_sound)      # 不可蓋掉「繼續錄製」設定的未來時間
            self.watch_recording()
        self.poll_n += 1
        if self.poll_n % 20 == 0:  # 每 2 秒檢查一次會議
            try:
                self.poll_meeting()
            except Exception as e:
                self.status(f"偵測會議時發生錯誤：{e}")
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "status":
                    self.status(msg[1], msg[2] if len(msg) > 2 else None)
                elif msg[0] == "refresh":
                    self.refresh_list(select=msg[1])
                elif msg[0] == "error":
                    self.status("發生錯誤", 0)
                    self.refresh_list()
                    messagebox.showerror("會議錄音工具", msg[1])
                elif msg[0] == "call":
                    msg[1]()
                elif msg[0] == "mark":
                    self.add_mark(msg[1], msg[2])
                elif msg[0] == "done":
                    self.jobs -= 1
                    for f in msg[1]:
                        self.working.remove(f)
                    if not self.jobs:
                        self.pct_var.set("")
        except queue.Empty:
            pass
        self.root.after(100, self.tick)

    def on_close(self):
        if self.rec:
            if not messagebox.askyesno("會議錄音工具", "正在錄製中，要停止並儲存後關閉嗎？"):
                return
            rec, self.rec = self.rec, None
            self.status("儲存中，請稍候…")
            self.root.update()
            try:
                rec.stop()
            except Exception as e:
                messagebox.showerror("會議錄音工具", str(e))
            self.release_hotkey()
        elif self.busy and not messagebox.askyesno("會議錄音工具", "還有工作在處理中（合成或轉逐字稿），確定要關閉嗎？"):
            return
        self.save_config()
        self.root.destroy()


BAD_CHARS = re.compile(r'[\\/:*?"<>|]')


def ask_name(master, current):
    """改名對話框：預先選取日期後面的會議名稱，直接打字就能取代。回傳新名稱或 None。"""
    win = tk.Toplevel(master)
    win.title("重新命名")
    win.transient(master)
    win.resizable(False, False)
    f = ttk.Frame(win, padding=16)
    f.pack()
    ttk.Label(f, text="新的名稱（建議保留開頭的日期，清單依日期排序）：").pack(anchor="w")
    var = tk.StringVar(value=current)
    ent = ttk.Entry(f, textvariable=var, width=48, font=("Microsoft JhengHei UI", 11))
    ent.pack(fill="x", pady=6)
    err = ttk.Label(f, text="", foreground="#c62828")
    err.pack(anchor="w")
    result = {}

    def ok(_=None):
        name = var.get().strip().rstrip(". ")
        if not name:
            err.config(text="名稱不能空白。")
            return
        if BAD_CHARS.search(name):
            err.config(text='名稱不能包含  \\ / : * ? " < > |')
            return
        result["name"] = name
        win.destroy()

    row = ttk.Frame(f)
    row.pack(fill="x", pady=(6, 0))
    ttk.Button(row, text="確定", command=ok).pack(side="right")
    ttk.Button(row, text="取消", command=win.destroy).pack(side="right", padx=6)
    win.bind("<Return>", ok)
    win.bind("<Escape>", lambda e: win.destroy())
    m = re.match(r"\d{4}-\d{2}-\d{2}_\d{4}_", current)

    def select_name():   # 視窗拿到焦點後再選取，否則選取範圍會被清掉
        ent.focus_force()
        ent.selection_range(m.end() if m else 0, "end")
        ent.icursor("end")
    win.update_idletasks()
    win.geometry(f"+{master.winfo_rootx() + 60}+{master.winfo_rooty() + 120}")
    win.grab_set()
    win.after(80, select_name)
    master.wait_window(win)
    return result.get("name")


def uninstall():
    import subprocess
    import tempfile
    import winreg
    root = tk.Tk()
    root.withdraw()
    if not messagebox.askyesno("解除安裝", f"要解除安裝「{winpaths.APP_NAME}」嗎？\n\n錄音檔、逐字稿和設定會保留，不會刪除。"):
        return
    for p in winpaths.shortcut_paths() + [winpaths.startup_shortcut()]:
        p.unlink(missing_ok=True)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, winpaths.UNINSTALL_KEY)
    except OSError:
        pass
    target = Path(sys.executable).parent
    subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & rmdir /s /q "{target}"',
                     creationflags=0x08000000, cwd=tempfile.gettempdir())
    messagebox.showinfo("解除安裝", "已解除安裝。")


if __name__ == "__main__":
    extensions.load()
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        import selftest
        selftest.run(sys.modules[__name__], sys.argv[2], sys.argv[3:])
        sys.exit()
    if FROZEN and "--uninstall" in sys.argv:
        uninstall()
        sys.exit()
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 高 DPI 螢幕不模糊
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    if "--minimized" in sys.argv:  # 開機自動開啟：縮小到工作列等會議開始
        root.iconify()
    root.mainloop()
