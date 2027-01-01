"""把轉逐字稿放到獨立的行程執行。

放在主程式裡跑時，一段 30 秒的音訊開始算就停不下來，而且和錄音搶同一個程式的資源。
獨立之後，開會時可以立刻凍結（pacer.py），算到一半的進度不會丟；用掉的記憶體也會在轉完時還給電腦。

同一個程式加上 --transcribe 就是這個行程，由 app.py 最前面轉進 main()。它用標準輸出一行一個 JSON 回報進度。
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import i18n
import speech_models
import transcribe
from i18n import tr
from places import APP_DIR, FROZEN

FLAG = "--transcribe"
FLAGS = 0x08000000 | 0x00004000      # 不開 console 視窗、優先權低於一般程式


def run(pacer, media, out, model, language, progress):
    """在獨立行程轉逐字稿，做完才返回。呼叫前要先用 pacer.turn() 排到隊。"""
    import recorder                  # 只有主程式需要；放在上面的話，轉逐字稿的行程也會載入音訊套件
    transcribe.ensure_model(model, progress)             # 下載留在主程式，不會因為凍結而斷線
    job = {"media": str(media), "out": str(out), "model": model, "language": language, "models": str(transcribe.MODELS_DIR),
           "custom": speech_models.CUSTOM, "speed": str(speech_models.SPEED_PATH)}
    proc = subprocess.Popen([sys.executable] + ([] if FROZEN else [str(APP_DIR / "app.py")]) + [FLAG, json.dumps(job)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=FLAGS,
                            env={**os.environ, i18n.ENV: i18n.LANG, "PYTHONIOENCODING": "utf-8"})
    recorder._die_with_me(proc)
    done, error, tail = False, "", ""
    try:
        for line in proc.stdout:
            line = line.decode("utf-8", "replace")
            try:
                msg = json.loads(line)
                kind = msg["kind"]
            except (ValueError, TypeError, KeyError):    # 套件自己印的訊息，出錯時才有用
                tail = (tail + line)[-600:]
                continue
            if kind == "start":                          # 用它自己回報的編號：虛擬環境的 python.exe 會再開一個真正的行程
                pacer.attach(msg["pid"])
            elif kind == "progress":
                progress(msg["frac"], msg["text"])
            elif kind == "error":
                error = msg["text"]
            elif kind == "done":
                done = True
    finally:
        if not done:
            proc.kill()
        proc.stdout.close()
        proc.wait()
    if not done:
        raise RuntimeError(error or tr("轉逐字稿的程序意外結束，請再試一次。") + ("\n\n" + tail.strip() if tail.strip() else ""))


class ActiveClock:
    """只計算真正在跑的時間。被凍結或電腦睡眠時不算，否則預估時間會把整場會議也算進去。"""
    STEP = 0.5

    def __init__(self):
        self.lost, self.last = 0.0, time.monotonic()
        threading.Thread(target=self._beat, daemon=True).start()

    def _beat(self):
        while True:
            time.sleep(self.STEP)
            now = time.monotonic()
            if now - self.last > self.STEP + 2:
                self.lost += now - self.last - self.STEP
            self.last = now

    def __call__(self):
        return time.monotonic() - self.lost


def main(text):
    def send(kind, **more):
        print(json.dumps({"kind": kind, **more}), flush=True)

    send("start", pid=os.getpid())
    try:
        job = json.loads(text)
        transcribe.MODELS_DIR, transcribe.OFFLINE = Path(job["models"]), True
        speech_models.SPEED_PATH = Path(job["speed"])
        speech_models.CUSTOM.update(job["custom"])
        transcribe.transcribe(job["media"], job["out"], model_name=job["model"], language=job["language"],
                              progress=lambda frac, msg: send("progress", frac=frac, text=msg), clock=ActiveClock())
        send("done")
        return 0
    except Exception as e:
        send("error", text=str(e) or type(e).__name__)
        return 1
