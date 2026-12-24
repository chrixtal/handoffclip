"""從會議錄影擷取「關鍵畫面」，拼成少量幾張帶時間戳的拼貼圖，方便連同逐字稿一起丟給 ChatGPT / Claude。

為什麼要拼貼：AI 對話一次能上傳的圖片數量有限（通常 10～20 張），
而且每張圖都會吃 token。把 4 個畫面拼成一張、每格標上時間，
10 張圖就能帶 40 個關鍵畫面，AI 也能對照逐字稿的 [時:分:秒] 知道當時畫面上是誰在說話、簡報講到哪。

速度：只解碼影片的關鍵影格（-skip_frame nokey），2 小時的錄影通常 1 分鐘內處理完。
"""
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from i18n import tr
from recorder import FFMPEG, NO_WINDOW

TILE_W, TILE_H = 800, 450      # 每格大小（拼成 2×2 = 1600×900，接近 AI 會自動縮圖的上限，不浪費 token）
COLS, ROWS = 2, 2
SAMPLE_EVERY = 5               # 每 5 秒檢查一次畫面
CHANGE_PIXELS = 0.02           # 超過 2% 的像素明顯改變 → 視為新畫面
MAX_GAP = 300                  # 畫面都沒變時，至少每 5 分鐘留一張
DEFAULT_MAX_SHEETS = 10
OUT_DIR = "keyframes"


def _fmt(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _font(size):
    for name in ("consolab.ttf", "consola.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _gray_small(rgb):
    """800×450 RGB → 160×90 灰階，用來比較畫面差異。"""
    return rgb.reshape(TILE_H // 5, 5, TILE_W // 5, 5, 3).mean(axis=(1, 3, 4))


def _select(cands, budget):
    """挑出 budget 個畫面：先把時間軸平均切成 budget 段，每段取變化最大的一張（照顧到整場），
    空出來的名額再給其餘變化最大的畫面。"""
    end = cands[-1][0] + 1
    chosen = set()
    for b in range(budget):
        lo, hi = end * b / budget, end * (b + 1) / budget
        inside = [i for i, c in enumerate(cands) if lo <= c[0] < hi]
        if inside:
            chosen.add(max(inside, key=lambda i: cands[i][1]))
    rest = sorted((i for i in range(len(cands)) if i not in chosen), key=lambda i: -cands[i][1])
    chosen.update(rest[:budget - len(chosen)])
    return [cands[i] for i in sorted(chosen)]


def extract(video, folder=None, max_sheets=DEFAULT_MAX_SHEETS, duration=None, progress=None):
    """擷取關鍵畫面並輸出拼貼圖。回傳 (拼貼圖路徑清單, 索引文字)。"""
    video = Path(video)
    out = Path(folder or video.parent) / OUT_DIR
    if out.exists():
        shutil.rmtree(out)
    cand_dir = out / "_cand"
    cand_dir.mkdir(parents=True)
    say = progress or (lambda frac, msg: None)
    say(0.0, tr("擷取關鍵畫面中…"))

    vf = (f"fps=1/{SAMPLE_EVERY},scale={TILE_W}:{TILE_H}:force_original_aspect_ratio=decrease,"
          f"pad={TILE_W}:{TILE_H}:(ow-iw)/2:(oh-ih)/2")
    proc = subprocess.Popen(
        [FFMPEG, "-v", "error", "-skip_frame", "nokey", "-i", str(video), "-an", "-vf", vf,
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    size = TILE_W * TILE_H * 3
    cands = []          # (秒, 變化分數, 檔案)
    last_small, last_t = None, -1e9
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            t = i * SAMPLE_EVERY
            i += 1
            rgb = np.frombuffer(buf, dtype=np.uint8).reshape(TILE_H, TILE_W, 3)
            small = _gray_small(rgb)
            if last_small is None:
                score = 1.0
            else:
                score = float((np.abs(small - last_small) > 25).mean())
            if score >= CHANGE_PIXELS or t - last_t >= MAX_GAP:
                f = cand_dir / f"{len(cands):05d}.jpg"
                Image.fromarray(rgb).save(f, quality=85)
                cands.append((t, score, f))
                last_small, last_t = small, t
            if duration:
                say(min(t / duration, 0.99), tr("擷取關鍵畫面中… {time} / {time2}（已找到 {n} 個畫面）", time=_fmt(t), time2=_fmt(duration), n=len(cands)))
    finally:
        proc.kill()
    if not cands:   # 很短的影片：fps 濾鏡可能一張都不輸出，改抓第一格
        r = subprocess.run(
            [FFMPEG, "-v", "error", "-i", str(video), "-an", "-frames:v", "1", "-vf", vf.split(",", 1)[1],
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if len(r.stdout) >= size:
            f = cand_dir / "00000.jpg"
            Image.fromarray(np.frombuffer(r.stdout[:size], dtype=np.uint8).reshape(TILE_H, TILE_W, 3)).save(f)
            cands.append((0, 1.0, f))
    if not cands:
        shutil.rmtree(out, ignore_errors=True)
        raise RuntimeError(tr("讀不到影片畫面。"))

    # 超過可上傳的數量：保留變化最大的（第一張一定保留），再依時間排序
    per_sheet = COLS * ROWS
    budget = max_sheets * per_sheet
    if len(cands) > budget:
        cands = _select(cands, budget)

    font = _font(26)
    sheets, index = [], []
    for s in range(0, len(cands), per_sheet):
        group = cands[s:s + per_sheet]
        n = s // per_sheet + 1
        sheet = Image.new("RGB", (TILE_W * COLS, TILE_H * ROWS), "black")
        d = ImageDraw.Draw(sheet)
        for k, (t, _, f) in enumerate(group):
            x, y = (k % COLS) * TILE_W, (k // COLS) * TILE_H
            sheet.paste(Image.open(f), (x, y))
            label = f" {n}-{k + 1}  {_fmt(t)} "
            box = d.textbbox((x + 8, y + 8), label, font=font)
            d.rectangle((box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4), fill=(200, 30, 30))
            d.text((x + 8, y + 8), label, font=font, fill="white")
            d.rectangle((x, y, x + TILE_W - 1, y + TILE_H - 1), outline=(90, 90, 90), width=2)
            index.append(tr("圖{n}-{k}　[{time}]", n=n, k=k + 1, time=_fmt(t)))
        path = out / f"{n:02d}_{_fmt(group[0][0]).replace(':', '')}-{_fmt(group[-1][0]).replace(':', '')}.jpg"
        sheet.save(path, quality=82)
        sheets.append(path)
    shutil.rmtree(cand_dir, ignore_errors=True)
    text = "\n".join(index)
    (out / "index.txt").write_text(text + "\n", encoding="utf-8")
    say(1.0, tr("關鍵畫面完成：{n} 個畫面 → {n2} 張拼貼圖", n=len(cands), n2=len(sheets)))
    return sheets, text


def existing(folder):
    """回傳資料夾內已擷取的 (拼貼圖清單, 索引文字)；沒有則回傳 ([], "")。"""
    out = Path(folder) / OUT_DIR
    sheets = sorted(out.glob("*.jpg")) if out.exists() else []
    idx = out / "index.txt"
    return sheets, (idx.read_text(encoding="utf-8").strip() if idx.exists() and sheets else "")


def prompt_note(sheets, index):
    return (tr("\n\n"
               "另外附上 {n} 張會議畫面截圖拼貼（每張 {COLS}×{ROWS} 格，每格左上角紅底白字是「圖號 + 時間」）。請對照逐字稿的時間戳使用這些畫面：辨識發言者姓名（例如視訊會議畫面上標示正在說話的人）、簡報 / 螢幕分享的內容、數字與圖表，並在會議記錄中引用對應的圖號。\n"
               "畫面索引：\n", n=len(sheets), COLS=COLS, ROWS=ROWS) + index)
