"""滑鼠停在按鈕 / 欄位上時顯示的說明浮動視窗。"""
import tkinter as tk

import i18n

DELAY_MS = 450


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.win = self.job = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _enter(self, _):
        self._cancel()
        self.job = self.widget.after(DELAY_MS, self._show)

    def _cancel(self):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None

    def _show(self):
        self.job = None
        if self.win or not self.text:
            return
        w = self.widget
        x = w.winfo_rootx() + 12
        y = w.winfo_rooty() + w.winfo_height() + 6
        self.win = tw = tk.Toplevel(w)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        tk.Label(tw, text=i18n.flow(self.text), justify="left", background="#fffbe6", foreground="#333",
                 relief="solid", borderwidth=1, padx=8, pady=5, wraplength=420,
                 font=(i18n.FONT, 9)).pack()
        tw.update_idletasks()
        # 不要超出螢幕右邊 / 下面
        sw, sh = tw.winfo_screenwidth(), tw.winfo_screenheight()
        x = min(x, sw - tw.winfo_width() - 4)
        if y + tw.winfo_height() > sh - 40:
            y = w.winfo_rooty() - tw.winfo_height() - 6
        tw.geometry(f"+{x}+{y}")

    def _hide(self, _=None):
        self._cancel()
        if self.win:
            self.win.destroy()
            self.win = None


def tip(widget, text):
    """幫 widget 加上說明，回傳 widget 本身方便串接。"""
    widget.tooltip = Tooltip(widget, text)      # 內容會變的說明，之後可改 widget.tooltip.text
    return widget
