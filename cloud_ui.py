"""雲端輔助 UI：設定對話框＋發言翻譯視窗。邏輯在 cloud_ai.py，這裡只管畫面。"""
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import cloud_ai
from i18n import tr
from tooltip import tip

class CloudSettings(tk.Toplevel):
    """設定 → 雲端輔助設定。on_save(cfg_updates) 由 app 存檔。"""

    def __init__(self, parent, cfg, on_save):
        super().__init__(parent)
        self.title(tr("雲端輔助設定"))
        self.transient(parent)
        self.on_save = on_save
        s = cloud_ai.settings(cfg)
        self.enabled = tk.BooleanVar(value=s["enabled"])
        self.base_url = tk.StringVar(value=s["base_url"])
        self.model = tk.StringVar(value=s["model"])
        self.api_key = tk.StringVar(value="")   # 不回填明文；留空=不變更
        self._had_key = bool(cfg.get("cloud_api_key"))
        pad = dict(padx=12, pady=4)
        ttk.Label(self, text=tr("雲端輔助預設關閉。開啟後，只有你按下按鈕當下選定的文字（逐字稿英文句／發言翻譯輸入的中文）會送到你指定的雲端服務，錄音檔不會上傳。費用由你的 API 帳戶負擔。「僅本機模式」開啟時，雲端輔助一律不會連網。"), wraplength=460, justify="left").pack(anchor="w", **pad)
        tip(ttk.Checkbutton(self, text=tr("開啟雲端輔助（opt-in）"), variable=self.enabled),
            tr("關閉時完全不連網。開啟後仍要每次按下功能按鈕才會送出文字。")).pack(anchor="w", **pad)
        for label, var, help_text in (
                (tr("服務位址 base_url（OpenAI 相容）"), self.base_url,
                 tr("例如 https://api.openai.com/v1；可換 Groq、OpenRouter 或自架相容服務。")),
                (tr("模型 model"), self.model, tr("依供應商填寫，費用與品質由模型決定。")),
                (tr("API key（你自己的）"), self.api_key,
                 tr("只存在這台電腦的設定檔，不會顯示明文。留空表示不變更；"
                    "也可改用環境變數 HANDOFFCLIP_AI_API_KEY，設定檔就不必存 key。"))):
            ttk.Label(self, text=label).pack(anchor="w", **pad)
            tip(ttk.Entry(self, textvariable=var, width=56,
                          show="•" if var is self.api_key else ""), help_text).pack(fill="x", **pad)
        if self._had_key:
            ttk.Label(self, text=tr("（已儲存一組 API key，輸入新的會取代）"),
                      foreground="#555").pack(anchor="w", **pad)
        row = ttk.Frame(self); row.pack(fill="x", padx=12, pady=10)
        ttk.Button(row, text=tr("儲存"), command=self._save).pack(side="right")
        ttk.Button(row, text=tr("取消"), command=self.destroy).pack(side="right", padx=6)
        self.grab_set()

    def _save(self):
        updates = {"cloud_enabled": self.enabled.get(),
                   "cloud_base_url": self.base_url.get().strip() or cloud_ai.DEFAULT_BASE_URL,
                   "cloud_model": self.model.get().strip() or cloud_ai.DEFAULT_MODEL}
        if self.api_key.get().strip():
            updates["cloud_api_key"] = self.api_key.get().strip()
        self.on_save(updates)
        self.destroy()


class SpeechTranslate(tk.Toplevel):
    """發言翻譯文字版：中文輸入 → 英文稿（可複製、一般 TTS 播放，非聲音克隆）。"""

    def __init__(self, parent, cfg, local_only):
        super().__init__(parent)
        self.title(tr("發言翻譯（文字版）"))
        self.transient(parent)
        self.cfg, self.local_only = cfg, local_only
        pad = dict(padx=12, pady=4)
        ttk.Label(self, text=tr("輸入你想講的中文，按「翻成英文稿」；英文稿可照著唸、複製或播放。"),
                  wraplength=460, justify="left").pack(anchor="w", **pad)
        self.src = tk.Text(self, height=4, width=58, wrap="word")
        self.src.pack(fill="x", **pad)
        self.dst = tk.Text(self, height=4, width=58, wrap="word", state="disabled")
        self.dst.pack(fill="x", **pad)
        self.status = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.status, foreground="#555").pack(anchor="w", **pad)
        row = ttk.Frame(self); row.pack(fill="x", padx=12, pady=10)
        self.go = ttk.Button(row, text=tr("翻成英文稿"), command=self._translate)
        self.go.pack(side="left")
        ttk.Button(row, text=tr("複製英文稿"), command=self._copy).pack(side="left", padx=6)
        tip(ttk.Button(row, text=tr("播放（一般語音）"), command=self._speak),
            tr("用 Windows 內建語音唸英文稿，不是你的聲音克隆。")).pack(side="left")
        ttk.Button(row, text=tr("關閉"), command=self.destroy).pack(side="right")
        self.src.focus_set()

    def _set_dst(self, text):
        self.dst.config(state="normal")
        self.dst.delete("1.0", "end")
        self.dst.insert("1.0", text)
        self.dst.config(state="disabled")

    def _translate(self):
        zh = self.src.get("1.0", "end").strip()
        self.go.state(["disabled"])
        self.status.set(tr("翻譯中…（文字會送到你設定的雲端服務）"))

        def job():
            try:
                en = cloud_ai.translate_speech(self.cfg, zh, self.local_only)
                self.after(0, lambda: (self._set_dst(en), self.status.set(tr("完成"))))
            except Exception as e:
                self.after(0, lambda: self.status.set(str(e)))
            finally:
                self.after(0, lambda: self.go.state(["!disabled"]))
        threading.Thread(target=job, daemon=True).start()

    def _copy(self):
        text = self.dst.get("1.0", "end").strip()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.status.set(tr("英文稿已複製"))

    def _speak(self):
        text = self.dst.get("1.0", "end").strip()
        if not text:
            return
        # Windows SAPI 一般語音；文字經 stdin 傳入，不拼進指令列
        script = ("Add-Type -AssemblyName System.Speech; "
                  "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$s.Speak([Console]::In.ReadToEnd())")
        try:
            subprocess.Popen(["powershell", "-NoProfile", "-Command", script],
                             stdin=subprocess.PIPE).communicate(
                                 text.encode("utf-8"), timeout=120)
        except Exception as e:
            messagebox.showinfo(tr("發言翻譯（文字版）"),
                                tr("無法播放語音：{e}", e=e), parent=self)
