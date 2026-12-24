"""檢視 / 剪輯視窗：看整場錄音的音量波形（可縮放到 0.1 秒）、試聽、看畫面，
選起點終點後「另存成新的片段」或「直接修改原始檔」。"""
import base64
import queue
import re
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
import pyaudiowpatch as pyaudio

import i18n
from i18n import mark, tr
import marker_ui
from dialogs import fit_window
import markers
import session
from recorder import FFMPEG, NO_WINDOW
from tooltip import tip

MEDIA_EXT = {".m4a", ".mp3", ".wav", ".mp4", ".mkv", ".webm", ".aac", ".flac", ".ogg", ".mov", ".wma"}
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov"}
BACKUP = mark("原始檔(未剪輯)")
ENV_RATE = 4000          # 分析音量用的取樣率
ENV_STEP = 0.1           # 波形解析度：每 0.1 秒一個點
ENV_HOP = int(ENV_RATE * ENV_STEP)
ENV_CACHE = "_wave10.npy"
MIN_SPAN = 2.0           # 最多放大到畫面寬度 = 2 秒
DEVNULL = subprocess.DEVNULL
FONT = i18n.FONT


def fmt(sec):
    sec = max(0, int(round(sec)))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def fmt_p(sec):
    """含 0.1 秒：01:02:03.4"""
    d = max(0, int(round(sec * 10)))
    s, t = divmod(d, 10)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}.{t}"


def parse(text):
    parts = [float(p) for p in text.strip().split(":")]
    if not 1 <= len(parts) <= 3:
        raise ValueError(text)
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def probe_duration(path):
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True,
                       stdin=DEVNULL, creationflags=NO_WINDOW)
    m = re.search(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        raise RuntimeError(tr("讀不到檔案長度：{path}", path=Path(path).name))
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def media_files(folder):
    return [f for f in sorted(Path(folder).iterdir())
            if f.is_file() and f.suffix.lower() in MEDIA_EXT and not f.name.startswith("_")]


# ---------------- 剪輯 ----------------
def _cut(src, dst, start, end, precise=False):
    """precise=False：直接複製（很快，但影片只能從關鍵影格切，起點可能提早幾秒）。
    precise=True：影片重新編碼，起訖精準到影格（較慢，片段越長越久）。"""
    is_video = Path(src).suffix.lower() in VIDEO_EXT
    # 精準模式下影片內的聲音也要重新編碼：直接複製的話會跟著從較早的關鍵影格開始
    codec = (["-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-g", "30", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "64k"]
             if precise and is_video else ["-c", "copy"])
    cmd = [FFMPEG, "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src),
           "-t", f"{end - start:.3f}", "-map", "0:v?", "-map", "0:a?", *codec,
           "-avoid_negative_ts", "make_zero"]
    if Path(src).suffix.lower() in (".mp4", ".m4a", ".mov"):
        cmd += ["-movflags", "+faststart"]
    r = subprocess.run(cmd + [str(dst)], capture_output=True, stdin=DEVNULL, creationflags=NO_WINDOW)
    if r.returncode != 0 or not Path(dst).exists():
        Path(dst).unlink(missing_ok=True)
        raise RuntimeError(tr("剪輯 {src} 失敗：\n", src=Path(src).name) + r.stderr.decode("utf-8", "replace")[-400:])


def _shift_transcript(src, dst, start, end):
    out = []
    for line in Path(src).read_text(encoding="utf-8").splitlines():
        m = re.match(r"\[(\d+):(\d+):(\d+)\] ?(.*)", line)
        if not m:
            continue
        sec = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
        if start <= sec < end:
            out.append(f"[{fmt(sec - start)}] {m[4]}")
    Path(dst).write_text("\n".join(out) + "\n", encoding="utf-8")


def export_clip(folder, start, end, dest, progress=None, precise=False):
    """把 start~end 另存到新資料夾 dest（原始檔完全不動）。"""
    folder, dest = Path(folder), Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise RuntimeError(tr("「{dest}」已存在而且不是空的，請換一個名稱。", dest=dest))
    dest.mkdir(parents=True, exist_ok=True)
    files = media_files(folder)
    try:
        for i, f in enumerate(files):
            if progress:
                progress(i / len(files), tr("另存 {f} 中…", f=f.name))
            _cut(f, dest / f.name, start, end, precise)
        if (folder / "transcript.txt").exists():
            _shift_transcript(folder / "transcript.txt", dest / "transcript.txt", start, end)
        if (folder / session.META).exists():
            data = session.load(folder)
            source = {"id": data["id"], "folder": folder.name, "start_ms": session.ms(start), "end_ms": session.ms(end)}
            session.crop(data, source["start_ms"], source["end_ms"])
            data.update(id=session.new_id(), clip_of=source)       # 新片段是另一場會議：新 ID，並記住來源位置
            session.write_json(dest / session.META, data)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return dest


def trim_folder(folder, start, end, progress=None, backup=True, precise=False):
    """直接修改原始檔：只保留 start~end。backup=True 時原始檔移到備份子資料夾。"""
    folder = Path(folder)
    bdir = i18n.folder(folder, BACKUP)
    if backup:
        bdir.mkdir(exist_ok=True)
    files = media_files(folder)
    for i, f in enumerate(files):
        if progress:
            progress(i / len(files), tr("剪輯 {f} 中…", f=f.name))
        tmp = folder / ("_trim_" + f.name)
        _cut(f, tmp, start, end, precise)
        if backup and not (bdir / f.name).exists():
            shutil.move(str(f), str(bdir / f.name))
        else:
            f.unlink()       # 不備份，或最原始的版本已經備份過
        tmp.replace(f)

    t = folder / "transcript.txt"
    if t.exists():
        if backup and not (bdir / t.name).exists():
            shutil.copy2(t, bdir / t.name)
        _shift_transcript(t, t, start, end)
    meta = folder / session.META
    if meta.exists():
        if backup and not (bdir / meta.name).exists():
            shutil.copy2(meta, bdir / meta.name)
        session.update(folder, lambda m: session.crop(m, session.ms(start), session.ms(end)))
    import issue
    issue.shift(folder, session.ms(start), session.ms(end), bdir if backup else None)
    for c in ("_waveform.npy", ENV_CACHE):
        (folder / c).unlink(missing_ok=True)
    kf = folder / "keyframes"
    if kf.exists():
        shutil.rmtree(kf, ignore_errors=True)   # 時間已經對不上，需要重新擷取


# ---------------- 播放 ----------------
class Player:
    """用 ffmpeg 解碼、PyAudio 播放，可從任意位置開始。"""
    RATE = 44100

    def __init__(self):
        self.p = pyaudio.PyAudio()
        self.proc = self.thread = None
        self.playing = False
        self.pos = 0.0
        self._gen = 0

    def play(self, path, pos):
        self.stop()
        self._gen += 1
        gen = self._gen
        self.pos, self.playing = pos, True
        proc = subprocess.Popen(
            [FFMPEG, "-v", "error", "-ss", f"{pos:.2f}", "-i", str(path), "-vn",
             "-ac", "2", "-ar", str(self.RATE), "-f", "s16le", "-"],
            stdout=subprocess.PIPE, stdin=DEVNULL, stderr=DEVNULL, creationflags=NO_WINDOW)
        self.proc = proc

        def run():
            stream = None
            try:
                stream = self.p.open(format=pyaudio.paInt16, channels=2, rate=self.RATE, output=True)
                while self._gen == gen:
                    data = proc.stdout.read(self.RATE // 10 * 4)
                    if not data:
                        break
                    stream.write(data)
                    self.pos += len(data) / (self.RATE * 4)
            except Exception:
                pass
            finally:
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass
                proc.kill()
                if self._gen == gen:
                    self.playing = False

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self):
        self._gen += 1
        self.playing = False
        if self.proc:
            self.proc.kill()
        if self.thread:
            self.thread.join(timeout=1.5)

    def close(self):
        self.stop()
        try:
            self.p.terminate()
        except Exception:
            pass


# ---------------- 儲存選項對話框 ----------------
class SaveDialog(tk.Toplevel):
    def __init__(self, master, folder, start, end, has_video=True):
        super().__init__(master)
        self.title(tr("儲存剪輯"))
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both")
        ttk.Label(f, text=tr("選取範圍：{fmt_p} ～ {fmt_p2}（共 {fmt_p3}）", fmt_p=fmt_p(start), fmt_p2=fmt_p(end), fmt_p3=fmt_p(end - start)),
                  font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 10))

        self.mode = tk.StringVar(value="copy")
        tip(ttk.Radiobutton(f, text=tr("另存成新的片段（原始檔完全不動）"), value="copy",
                            variable=self.mode, command=self._sync), tr("把選取範圍剪出來，存成一個新的會議資料夾。\n原本的錄音、錄影、逐字稿都不會被修改。")).pack(anchor="w")
        box = ttk.Frame(f); box.pack(fill="x", padx=(24, 0), pady=(4, 10))
        ttk.Label(box, text=tr("位置")).grid(row=0, column=0, sticky="w")
        self.loc = tk.StringVar(value=str(Path(folder).parent))
        self.loc_entry = ttk.Entry(box, textvariable=self.loc, width=48)
        self.loc_entry.grid(row=0, column=1, padx=4, pady=2)
        self.browse = ttk.Button(box, text=tr("瀏覽…"), command=self._browse)
        self.browse.grid(row=0, column=2)
        tip(self.loc_entry, tr("新片段要存到哪個資料夾。預設是會議清單的資料夾，存完會直接出現在清單裡。"))
        ttk.Label(box, text=tr("名稱")).grid(row=1, column=0, sticky="w")
        tag = f"{fmt(start).replace(':', '')}-{fmt(end).replace(':', '')}"
        self.name = tk.StringVar(value=tr("{folder}_片段{tag}", folder=Path(folder).name, tag=tag))
        self.name_entry = ttk.Entry(box, textvariable=self.name, width=48)
        self.name_entry.grid(row=1, column=1, padx=4, pady=2)
        tip(self.name_entry, tr("新片段的資料夾名稱。"))

        tip(ttk.Radiobutton(f, text=tr("直接修改原始檔（只保留選取範圍，其餘剪掉）"), value="inplace",
                            variable=self.mode, command=self._sync),
            tr("原本的錄音、錄影會被剪短，逐字稿時間會一起平移。")).pack(anchor="w")
        self.backup = tk.BooleanVar(value=True)
        self.backup_chk = ttk.Checkbutton(f, text=tr("保留原始檔備份（移到「{BACKUP}」資料夾）", BACKUP=tr(BACKUP)),
                                          variable=self.backup, command=self._sync)
        self.backup_chk.pack(anchor="w", padx=(24, 0), pady=(4, 0))
        tip(self.backup_chk, tr("取消勾選會直接覆蓋原始檔，剪掉的部分無法復原，但比較省空間。"))
        self.warn = ttk.Label(f, text="", foreground="#c62828")
        self.warn.pack(anchor="w", padx=(24, 0))

        ttk.Separator(f).pack(fill="x", pady=8)
        self.precise = tk.BooleanVar(value=end - start <= 20 * 60)
        self.precise_chk = tip(ttk.Checkbutton(f, text=tr("影片精準剪輯（重新編碼，較慢）"), variable=self.precise),
                               tr("不勾：直接複製，幾秒就完成，但影片只能從「關鍵影格」切，開頭可能多出幾秒～30 秒畫面。\n"
                               "勾選：影片重新編碼，起訖精準到每一格畫面；片段越長越久（約為片段長度的 1/5～1/2）。\n"
                               "錄音檔一律精準，不受影響。"))
        self.precise_chk.pack(anchor="w")
        if not has_video:
            self.precise_chk.state(["disabled"])

        row = ttk.Frame(f); row.pack(fill="x", pady=(14, 0))
        ttk.Button(row, text=tr("確定"), command=self._ok).pack(side="right")
        ttk.Button(row, text=tr("取消"), command=self.destroy).pack(side="right", padx=6)
        self._sync()
        self.grab_set()
        self.bind("<Escape>", lambda e: self.destroy())

    def _sync(self):
        copy = self.mode.get() == "copy"
        for w in (self.loc_entry, self.name_entry, self.browse):
            w.state(["!disabled"] if copy else ["disabled"])
        self.backup_chk.state(["disabled"] if copy else ["!disabled"])
        self.warn.config(text="" if copy or self.backup.get() else tr("注意：剪掉的部分會永久刪除，無法復原。"))

    def _browse(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.loc.get(), title=tr("選擇另存位置"))
        if d:
            self.loc.set(d)

    def _ok(self):
        if self.mode.get() == "copy":
            name = re.sub(r'[\\/:*?"<>|]+', "_", self.name.get().strip())
            if not name or not self.loc.get().strip():
                messagebox.showinfo(tr("儲存剪輯"), tr("請填寫位置和名稱。"), parent=self)
                return
            self.result = ("copy", Path(self.loc.get().strip()) / name, self.precise.get())
        else:
            self.result = ("inplace", self.backup.get(), self.precise.get())
        self.destroy()


# ---------------- 主視窗 ----------------
class Editor(tk.Toplevel):
    def __init__(self, master, folder, on_saved=None, locked=None, mark_span=(markers.BEFORE, markers.AFTER)):
        super().__init__(master)
        self.folder = Path(folder)
        self.on_saved = on_saved
        self.locked = locked or (lambda: False)      # 這場會議正在轉逐字稿等處理時，不可剪掉原始檔
        self.title(tr("檢視 / 剪輯 — {folder}", folder=self.folder.name))
        s = self.winfo_fpixels("1i") / 96.0

        self.q = queue.Queue()
        self.player = Player()
        self.env = None
        self.env_frac = 0.0
        self.duration = 0.0
        self.start = self.end = self.cursor = 0.0
        self.v0 = self.v1 = 0.0       # 目前顯示的時間範圍
        self.drag = None
        self.busy = False
        self.closed = False
        self._frame_req = 0
        self._frame_job = None
        self._last_frame_t = -99
        self._redraw_job = None
        self._photo = None

        top = ttk.Frame(self)
        self.top = top
        self.panel = marker_ui.MarkerPanel(top, self, *mark_span)
        self.panel.pack(side="right", fill="y", padx=(8, 0))
        self.preview = ttk.Label(top, anchor="center", text="")
        self.preview.pack(side="left", fill="both", expand=True)

        # 下面的波形與按鈕先排，視窗縮小時壓縮的是畫面預覽，不會把按鈕擠掉
        foot = ttk.Frame(self)
        foot.pack(side="bottom", fill="x")
        top.pack(side="top", fill="both", expand=True, padx=10, pady=(8, 2))

        # 縮放列
        row = ttk.Frame(foot); row.pack(fill="x", padx=10, pady=(4, 0))
        ttk.Label(row, text=tr("顯示範圍")).pack(side="left")
        tip(ttk.Button(row, text=tr("全段"), width=i18n.cells(5, tr("全段")), command=self.view_all), tr("顯示整場錄音。")).pack(side="left", padx=(6, 1))
        tip(ttk.Button(row, text=tr("選取範圍"), width=i18n.cells(8, tr("選取範圍")), command=self.view_selection),
            tr("放大到起點～終點這一段（前後各留一點空間）。")).pack(side="left", padx=1)
        for label, span in ((tr("1小時"), 3600), (tr("10分"), 600), (tr("1分"), 60), (tr("10秒"), 10)):
            tip(ttk.Button(row, text=label, width=i18n.cells(5, label), command=lambda sp=span: self.view_span(sp)),
                tr("以目前位置（橘線）為中心，畫面寬度顯示 {label}。", label=label)).pack(side="left", padx=1)
        tip(ttk.Button(row, text=tr("＋"), width=3, command=lambda: self.zoom(0.5)),
            tr("放大（也可以在波形上滾動滑鼠滾輪）。")).pack(side="left", padx=(8, 1))
        tip(ttk.Button(row, text=tr("－"), width=3, command=lambda: self.zoom(2)), tr("縮小。")).pack(side="left", padx=1)
        self.view_var = tk.StringVar()
        ttk.Label(row, textvariable=self.view_var, foreground="#555").pack(side="right")

        self.canvas = tk.Canvas(foot, height=int(160 * s), bg="white", highlightthickness=1,
                                highlightbackground="#bbb", cursor="hand2")
        self.canvas.pack(fill="x", padx=10, pady=(4, 0))
        tip(self.canvas, tr("點一下跳到該處；拖曳綠線 = 起點、紅線 = 終點。\n"
                         "滾輪：放大 / 縮小（以滑鼠位置為中心）　Shift＋滾輪：左右移動\n"
                         "鍵盤：← → 移動 1 秒，Shift＋← → 移動 0.1 秒，空白鍵 播放 / 停止，[ ] 設定起點 / 終點，M 加標記\n"
                         "紫旗 = 標記，紅底 = 沒錄到，灰色虛線 = 暫停"))
        self.canvas.bind("<Configure>", lambda e: self._schedule_redraw())
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Shift-MouseWheel>", self._wheel_pan)
        self.scroll = ttk.Scrollbar(foot, orient="horizontal", command=self._scrollbar)
        self.scroll.pack(fill="x", padx=10)

        row = ttk.Frame(foot); row.pack(fill="x", padx=10, pady=(6, 2))
        self.play_btn = tip(ttk.Button(row, text=tr("▶ 播放"), width=i18n.cells(9, tr("▶ 播放"), tr("■ 停止")), command=self.toggle_play),
                            tr("從目前位置（橘線）開始播放 / 停止。快捷鍵：空白鍵"))
        self.play_btn.pack(side="left")
        for label, delta in ((tr("−5分"), -300), (tr("−30秒"), -30), (tr("−1秒"), -1), ("−0.1", -0.1),
                             ("+0.1", 0.1), (tr("+1秒"), 1), (tr("+30秒"), 30), (tr("+5分"), 300)):
            tip(ttk.Button(row, text=label, width=6, command=lambda d=delta: self.seek(self.cursor + d)),
                tr("目前位置往{x}移 {abs:g} 秒。", x=tr('前') if delta < 0 else tr('後'), abs=abs(delta))).pack(side="left", padx=1)
        self.pos_var = tk.StringVar(value="00:00:00.0")
        ttk.Label(row, text=tr("  目前位置")).pack(side="left")
        ttk.Label(row, textvariable=self.pos_var, font=("Consolas", 14, "bold")).pack(side="left", padx=4)

        row = ttk.Frame(foot); row.pack(fill="x", padx=10, pady=4)
        self.start_var, self.end_var = tk.StringVar(), tk.StringVar()
        ttk.Label(row, text=tr("起點"), foreground="#2e7d32").pack(side="left")
        e1 = tip(ttk.Entry(row, textvariable=self.start_var, width=11, font=("Consolas", 11)),
                 tr("可直接輸入時間，例如 1:23:45.5 或 83:20，按 Enter 套用。"))
        e1.pack(side="left", padx=3)
        tip(ttk.Button(row, text=tr("設為目前位置"), command=lambda: self.set_range(start=self.cursor)),
            tr("把起點設在橘線的位置。快捷鍵：[")).pack(side="left")
        ttk.Label(row, text=tr("    終點"), foreground="#c62828").pack(side="left")
        e2 = tip(ttk.Entry(row, textvariable=self.end_var, width=11, font=("Consolas", 11)),
                 tr("可直接輸入時間，例如 1:23:45.5 或 83:20，按 Enter 套用。"))
        e2.pack(side="left", padx=3)
        tip(ttk.Button(row, text=tr("設為目前位置"), command=lambda: self.set_range(end=self.cursor)),
            tr("把終點設在橘線的位置。快捷鍵：]")).pack(side="left")
        for e in (e1, e2):
            e.bind("<Return>", self._entries_changed)
            e.bind("<FocusOut>", self._entries_changed)
        self.len_var = tk.StringVar()
        ttk.Label(row, textvariable=self.len_var).pack(side="left", padx=12)

        row = ttk.Frame(foot); row.pack(fill="x", padx=10, pady=(2, 4))
        self.save_btn = tip(ttk.Button(row, text=tr("✂ 儲存剪輯…"), command=self.save),
                            tr("選擇要「另存成新的片段」或「直接修改原始檔」。"))
        self.save_btn.pack(side="left")
        tip(ttk.Button(row, text=tr("試聽選取範圍"), command=self.play_selection),
            tr("從起點開始播放，方便確認剪輯點。")).pack(side="left", padx=6)
        ttk.Button(row, text=tr("關閉"), command=self.close).pack(side="right")
        self.status_var = tk.StringVar()
        ttk.Label(foot, textvariable=self.status_var, foreground="#555", anchor="w",
                  wraplength=int(940 * s)).pack(fill="x", padx=10, pady=(0, 8))

        for seq, fn in (("<Left>", lambda e: self._key_seek(e, -1)), ("<Right>", lambda e: self._key_seek(e, 1)),
                        ("<Shift-Left>", lambda e: self._key_seek(e, -0.1)), ("<Shift-Right>", lambda e: self._key_seek(e, 0.1)),
                        ("<space>", self._key_play), ("<bracketleft>", lambda e: self._key_set(e, "start")),
                        ("<bracketright>", lambda e: self._key_set(e, "end")), ("m", self._key_mark), ("M", self._key_mark)):
            self.bind(seq, fn)

        # 先放進最長的樣子再量寬度，載入後就會換成實際內容
        self.view_var.set(tr("畫面寬度 {fmt_p}　（{fmt} ～ {fmt2}）", fmt_p="00:00:00.0", fmt="00:00:00.0", fmt2="00:00:00.0"))
        self.len_var.set(tr("選取長度 {fmt_p}（全長 {fmt}）", fmt_p="00:00:00.0", fmt="00:00:00.0"))
        fit_window(self, 980, 700, 760, 480)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.load()
        self.after(100, self.tick)

    # ---------- 載入 ----------
    def load(self):
        files = media_files(self.folder)
        if not files:
            messagebox.showinfo(tr("檢視 / 剪輯"), tr("這個資料夾裡沒有錄音或錄影檔。"), parent=self)
            self.close()
            return
        self.audio = next((f for f in files if f.name == "audio.m4a"), files[0])
        self.video = next((f for f in files if f.suffix.lower() in VIDEO_EXT), None)
        try:
            self.duration = probe_duration(self.audio)
        except Exception as e:
            messagebox.showerror(tr("檢視 / 剪輯"), str(e), parent=self)
            self.close()
            return
        self.meta = session.load(self.folder)
        self.panel.reload()
        self.start, self.end, self.cursor = 0.0, self.duration, 0.0
        self.v0, self.v1 = 0.0, self.duration
        self.env = None
        self.env_frac = 0.0
        self._sync_labels()
        self.status_var.set(tr("在波形上點一下可跳到該處；拖曳綠線（起點）或紅線（終點）選擇範圍。"
                            "要精準選點時，用滑鼠滾輪或上方的「10分 / 1分 / 10秒」放大。"))
        if not self.video:
            self.preview.config(image="", text=tr("（這場只有錄音，沒有畫面）"), foreground="#888")
        self.request_frame(0)
        threading.Thread(target=self._load_env, daemon=True).start()

    def _load_env(self):
        cache = self.folder / ENV_CACHE
        try:
            if cache.exists() and cache.stat().st_mtime >= self.audio.stat().st_mtime:
                self.q.put(("env", np.load(cache)))
                return
        except Exception:
            pass
        proc = subprocess.Popen(
            [FFMPEG, "-v", "error", "-i", str(self.audio), "-vn", "-ac", "1",
             "-ar", str(ENV_RATE), "-f", "s16le", "-"],
            stdout=subprocess.PIPE, stdin=DEVNULL, stderr=DEVNULL, creationflags=NO_WINDOW)
        peaks = []
        block = ENV_RATE * 2 * 30  # 一次讀 30 秒（ENV_HOP 的整數倍）
        while not self.closed:
            data = proc.stdout.read(block)
            if not data:
                break
            a = np.abs(np.frombuffer(data[:len(data) // 2 * 2], dtype=np.int16).astype(np.int32))
            k = len(a) // ENV_HOP
            if k:
                peaks.append(a[:k * ENV_HOP].reshape(k, ENV_HOP).max(axis=1))
            if len(a) % ENV_HOP:
                peaks.append(np.array([a[k * ENV_HOP:].max()]))
            done = sum(len(p) for p in peaks) * ENV_STEP
            self.q.put(("env_progress", min(done / max(self.duration, 1), 1.0)))
        proc.kill()
        if self.closed:
            return
        env = (np.concatenate(peaks) if peaks else np.zeros(1)).astype(np.float32) / 32768.0
        try:
            np.save(cache, env)
            (self.folder / "_waveform.npy").unlink(missing_ok=True)   # 舊版快取
        except Exception:
            pass
        self.q.put(("env", env))

    # ---------- 座標與縮放 ----------
    def t2x(self, t):
        w = max(self.canvas.winfo_width(), 2)
        span = self.v1 - self.v0
        return (t - self.v0) / span * (w - 1) if span > 0 else 0

    def x2t(self, x):
        w = max(self.canvas.winfo_width(), 2)
        t = self.v0 + x / (w - 1) * (self.v1 - self.v0)
        return min(max(t, 0.0), self.duration)

    def set_view(self, v0, v1):
        if not self.duration:
            return
        span = min(max(v1 - v0, min(MIN_SPAN, self.duration)), self.duration)
        v0 = min(max(v0, 0.0), self.duration - span)
        self.v0, self.v1 = v0, v0 + span
        self.scroll.set(self.v0 / self.duration, self.v1 / self.duration)
        self.view_var.set(tr("畫面寬度 {fmt_p}　（{fmt} ～ {fmt2}）", fmt_p=fmt_p(span) if span < 60 else fmt(span), fmt=fmt(self.v0), fmt2=fmt(self.v1)))
        self._schedule_redraw(10)

    def view_all(self):
        self.set_view(0, self.duration)

    def view_selection(self):
        pad = max((self.end - self.start) * 0.05, 0.5)
        self.set_view(self.start - pad, self.end + pad)

    def view_span(self, span, center=None):
        c = self.cursor if center is None else center
        self.set_view(c - span / 2, c + span / 2)

    def zoom(self, factor, anchor=None):
        span = self.v1 - self.v0
        if anchor is None:
            anchor = self.cursor if self.v0 <= self.cursor <= self.v1 else (self.v0 + self.v1) / 2
        r = (anchor - self.v0) / span if span else 0.5
        new = span * factor
        self.set_view(anchor - r * new, anchor - r * new + new)

    def pan(self, dt):
        self.set_view(self.v0 + dt, self.v1 + dt)

    def _wheel(self, e):
        if self.env is not None:
            self.zoom(0.8 if e.delta > 0 else 1.25, anchor=self.x2t(e.x))

    def _wheel_pan(self, e):
        self.pan(-(self.v1 - self.v0) * 0.1 * (1 if e.delta > 0 else -1))

    def _scrollbar(self, *args):
        span = self.v1 - self.v0
        if args[0] == "moveto":
            self.set_view(float(args[1]) * self.duration, float(args[1]) * self.duration + span)
        elif args[0] == "scroll":
            step = span * (0.9 if args[2] == "pages" else 0.1)
            self.pan(int(args[1]) * step)

    # ---------- 畫面 ----------
    def _schedule_redraw(self, delay=60):
        if self._redraw_job:
            self.after_cancel(self._redraw_job)
        self._redraw_job = self.after(delay, self.redraw)

    def redraw(self):
        self._redraw_job = None
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self.env is None:
            c.create_text(w / 2, h / 2, text=tr("分析整場錄音的音量中… {env_frac:.0f}%", env_frac=self.env_frac * 100),
                          font=(FONT, 11), fill="#555")
            return
        n = len(self.env)
        axis = 16
        mid = (h - axis) / 2
        # 每個像素欄位取該時間範圍內的最大音量
        ts = self.v0 + np.arange(w + 1) / max(w, 1) * (self.v1 - self.v0)
        idx = np.clip((ts / ENV_STEP).astype(int), 0, n - 1)
        sub = self.env[:idx[-1] + 1]
        vals = np.maximum.reduceat(sub, np.minimum(idx[:-1], len(sub) - 1))
        half = np.maximum(1.0, np.sqrt(vals) * (mid - 3))
        xs = np.arange(w)
        top = np.column_stack([xs, mid - half]).ravel()
        bot = np.column_stack([xs[::-1], (mid + half)[::-1]]).ravel()
        c.create_polygon(*np.concatenate([top, bot]).tolist(), fill="#1976d2", outline="#1976d2")
        # 時間刻度
        span = self.v1 - self.v0
        step = next((st for st in (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200)
                     if span / st <= 10), 14400)
        t = np.ceil(self.v0 / step) * step
        while t <= self.v1 + 1e-6:
            x = self.t2x(t)
            c.create_line(x, h - axis, x, h - axis + 4, fill="#888")
            c.create_text(x + 2, h - 2, text=fmt_p(t) if step < 1 else fmt(t), anchor="sw",
                          font=("Consolas", 8), fill="#666")
            t += step
        self.draw_breaks()
        self.draw_overlay()

    def draw_breaks(self):
        """在波形上標出沒錄到的區段（紅底）與暫停的位置（灰色虛線）。"""
        c = self.canvas
        h, w = c.winfo_height(), c.winfo_width()
        for g in self.meta["gaps"]:
            x0, x1 = self.t2x(g["start_ms"] / 1000), self.t2x((g["end_ms"] or g["start_ms"]) / 1000)
            if x1 >= 0 and x0 <= w:
                c.create_rectangle(x0, 0, max(x1, x0 + 2), h - 16, fill="#ef9a9a", outline="", stipple="gray50")
                c.create_text(max(x0, 0) + 4, h - 30, text=tr("沒錄到"), anchor="w", fill="#b71c1c", font=(FONT, 8))
        for p in self.meta["pauses"]:
            x = self.t2x(p["at_ms"] / 1000)
            if 0 <= x <= w:
                c.create_line(x, 0, x, h - 16, fill="#757575", dash=(4, 3))
                c.create_text(x + 4, h - 30, text=tr("暫停"), anchor="w", fill="#616161", font=(FONT, 8))
        for m in self.meta["markers"]:
            x = self.t2x(m["at_ms"] / 1000)
            if 0 <= x <= w:
                c.create_line(x, 0, x, h - 16, fill="#6a1b9a")
                c.create_polygon(x, 0, x + 11, 5, x, 10, fill="#6a1b9a")

    def reload_meta(self):
        self.meta = session.load(self.folder)
        self.redraw()

    def show_span(self, start, end, note=""):
        """選取 start～end 並放大；note 說明有沒有被頭尾截短。"""
        self.start, self.end = 0.0, self.duration
        self.set_range(end=end)
        self.set_range(start=start)
        self.view_selection()
        self.status_var.set(tr("已選取 {fmt_p} ～ {fmt_p2}", fmt_p=fmt_p(start), fmt_p2=fmt_p(end)) + (tr("。{note}", note=note) if note else "") + tr("。可以試聽，或按「儲存剪輯」另存。"))

    def draw_overlay(self):
        c = self.canvas
        c.delete("ov")
        if self.env is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        xs, xe, xc = self.t2x(self.start), self.t2x(self.end), self.t2x(self.cursor)
        if xs > 0:
            c.create_rectangle(0, 0, min(xs, w), h, fill="#000", stipple="gray50", outline="", tags="ov")
        if xe < w - 1:
            c.create_rectangle(max(xe, 0), 0, w, h, fill="#000", stipple="gray50", outline="", tags="ov")
        if 0 <= xs <= w:
            c.create_line(xs, 0, xs, h, fill="#2e7d32", width=3, tags="ov")
            c.create_text(xs + 4, 2, text=tr("起點"), anchor="nw", fill="#2e7d32", tags="ov", font=(FONT, 9, "bold"))
        if 0 <= xe <= w:
            c.create_line(xe, 0, xe, h, fill="#c62828", width=3, tags="ov")
            c.create_text(xe - 4, 2, text=tr("終點"), anchor="ne", fill="#c62828", tags="ov", font=(FONT, 9, "bold"))
        if 0 <= xc <= w:
            c.create_line(xc, 0, xc, h, fill="#ff9800", width=2, tags="ov")

    def _sync_labels(self):
        self.start_var.set(fmt_p(self.start))
        self.end_var.set(fmt_p(self.end))
        self.pos_var.set(fmt_p(self.cursor))
        self.len_var.set(tr("選取長度 {fmt_p}（全長 {fmt}）", fmt_p=fmt_p(self.end - self.start), fmt=fmt(self.duration)))

    # ---------- 操作 ----------
    def _press(self, e):
        if self.env is None:
            return
        near = lambda t: abs(e.x - self.t2x(t)) <= 7
        self.drag = "end" if near(self.end) else "start" if near(self.start) else None
        if not self.drag:
            self.seek(self.x2t(e.x))

    def _motion(self, e):
        if self.env is None:
            return
        t = self.x2t(e.x)
        if self.drag == "start":
            self.set_range(start=t)
        elif self.drag == "end":
            self.set_range(end=t)
        else:
            self.seek(t, restart=False)

    def _release(self, e):
        if self.drag is None and self.player.playing:
            self.player.play(self.audio, self.cursor)
        self.drag = None

    def _typing(self):
        return isinstance(self.focus_get(), (ttk.Entry, tk.Entry))

    def _key_seek(self, e, d):
        if not self._typing():
            self.seek(self.cursor + d)
            return "break"

    def _key_play(self, e):
        if not self._typing():
            self.toggle_play()
            return "break"

    def _key_mark(self, e):
        if not self._typing():
            self.panel.add()
            return "break"

    def _key_set(self, e, which):
        if not self._typing():
            self.set_range(**{which: self.cursor})
            return "break"

    def set_range(self, start=None, end=None):
        if start is not None:
            self.start = min(max(start, 0.0), max(self.end - 0.2, 0.0))
        if end is not None:
            self.end = max(min(end, self.duration), self.start + 0.2)
        self._sync_labels()
        self.draw_overlay()

    def _entries_changed(self, _=None):
        try:
            s, e = parse(self.start_var.get()), parse(self.end_var.get())
        except ValueError:
            self._sync_labels()
            return
        self.start, self.end = 0.0, self.duration
        self.set_range(start=min(s, self.duration), end=e)
        self.set_range(start=s)

    def seek(self, t, restart=True):
        self.cursor = min(max(t, 0.0), self.duration)
        self.pos_var.set(fmt_p(self.cursor))
        if not self.v0 <= self.cursor <= self.v1:      # 跑出畫面就跟著捲動
            span = self.v1 - self.v0
            self.set_view(self.cursor - span * 0.1, self.cursor + span * 0.9)
        self.draw_overlay()
        self.request_frame(self.cursor)
        if restart and self.player.playing:
            self.player.play(self.audio, self.cursor)

    def toggle_play(self):
        if self.player.playing:
            self.player.stop()
        elif self.duration:
            if self.cursor >= self.duration - 0.5:
                self.cursor = 0.0
            self.player.play(self.audio, self.cursor)

    def play_selection(self):
        self.seek(self.start, restart=False)
        self.player.play(self.audio, self.start)

    def request_frame(self, t):
        if not self.video:
            return
        if self._frame_job:
            self.after_cancel(self._frame_job)
        self._frame_job = self.after(150, lambda: self._fetch_frame(t))

    def _fetch_frame(self, t):
        self._frame_job = None
        self._frame_req += 1
        req = self._frame_req
        self._last_frame_t = t
        height = max(120, min(self.preview.winfo_height() - 4, 720))

        def run():
            r = subprocess.run(
                [FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", str(self.video), "-frames:v", "1",
                 "-vf", f"scale=-2:{height // 2 * 2}", "-f", "image2pipe", "-c:v", "png", "-"],
                capture_output=True, stdin=DEVNULL, creationflags=NO_WINDOW)
            if r.returncode == 0 and r.stdout and req == self._frame_req:
                self.q.put(("frame", r.stdout))
        threading.Thread(target=run, daemon=True).start()

    # ---------- 儲存 ----------
    def save(self):
        if self.busy or self.env is None:
            return
        if self.start <= 0.05 and self.end >= self.duration - 0.05:
            messagebox.showinfo(tr("檢視 / 剪輯"), tr("目前選的是整場錄音。\n請先拖曳綠線（起點）或紅線（終點），或用「設為目前位置」。"), parent=self)
            return
        dlg = SaveDialog(self, self.folder, self.start, self.end, has_video=self.video is not None)
        self.wait_window(dlg)
        if not dlg.result:
            return
        self.player.stop()
        self.busy = True
        self.save_btn.state(["disabled"])
        start, end = self.start, self.end
        mode, arg, precise = dlg.result
        if mode == "inplace" and self.locked():
            self.busy = False
            self.save_btn.state(["!disabled"])
            messagebox.showinfo(tr("檢視 / 剪輯"), tr("這場會議正在轉逐字稿或處理中，完成後才能直接修改原始檔。\n可以先用「另存成新的片段」。"), parent=self)
            return
        report = lambda f, m: self.q.put(("status", m + (tr("（影片精準剪輯中，請稍候）") if precise and self.video else "")))

        def run():
            try:
                if mode == "copy":
                    dest = export_clip(self.folder, start, end, arg, report, precise=precise)
                    self.q.put(("saved_copy", dest))
                else:
                    trim_folder(self.folder, start, end, report, backup=arg, precise=precise)
                    self.q.put(("saved_inplace", arg))
            except Exception as e:
                self.q.put(("error", str(e)))
        threading.Thread(target=run, daemon=True).start()

    def tick(self):
        if self.closed:
            return
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "env_progress":
                    self.env_frac = msg[1]
                    if self.env is None:
                        self.redraw()
                elif msg[0] == "env":
                    self.env = msg[1]
                    self.set_view(self.v0, self.v1)
                    self.redraw()
                elif msg[0] == "frame":
                    self._photo = tk.PhotoImage(data=base64.b64encode(msg[1]))
                    self.preview.config(image=self._photo, text="")
                elif msg[0] == "status":
                    self.status_var.set(msg[1])
                elif msg[0] == "saved_copy":
                    self.busy = False
                    self.save_btn.state(["!disabled"])
                    self.status_var.set(tr("已另存新片段：{msg}（原始檔未變動）", msg=msg[1]))
                    if self.on_saved:
                        self.on_saved(msg[1])
                elif msg[0] == "saved_inplace":
                    self.busy = False
                    self.save_btn.state(["!disabled"])
                    self.load()
                    self.status_var.set(tr("剪輯完成。原始檔已移到「{BACKUP}」資料夾。", BACKUP=tr(BACKUP)) if msg[1]
                                        else tr("剪輯完成（未保留原始檔）。"))
                    if self.on_saved:
                        self.on_saved(self.folder)
                elif msg[0] == "error":
                    self.busy = False
                    self.save_btn.state(["!disabled"])
                    messagebox.showerror(tr("檢視 / 剪輯"), msg[1], parent=self)
        except queue.Empty:
            pass
        if self.player.playing:
            self.cursor = min(self.player.pos, self.duration)
            self.pos_var.set(fmt_p(self.cursor))
            if self.cursor > self.v1:
                span = self.v1 - self.v0
                self.set_view(self.cursor - span * 0.1, self.cursor + span * 0.9)
            self.draw_overlay()
            if abs(self.cursor - self._last_frame_t) >= 2:
                self.request_frame(self.cursor)
        self.play_btn.config(text=tr("■ 停止") if self.player.playing else tr("▶ 播放"))
        self.after(100, self.tick)

    def close(self):
        if self.busy:
            messagebox.showinfo(tr("檢視 / 剪輯"), tr("正在儲存剪輯，請稍候。"), parent=self)
            return
        self.closed = True
        self.player.close()
        self.destroy()
