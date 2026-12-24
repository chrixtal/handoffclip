"""文件輸出共用：HTML／Markdown 版面、唯一資料夾、圖片遮蔽、壓縮檔。

輸出的 HTML 不引用任何外部網址，圖片直接內嵌，沒有安裝本程式、沒有網路的電腦也能開。
"""
import base64
import html
import re
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

import i18n
from finalize import clock
from i18n import tr
from recorder import FFMPEG, NO_WINDOW
from version import APP_NAME

CSS = """
*{box-sizing:border-box}
body{font:16px/1.7 $FONTS;color:#222;background:#fff;
max-width:860px;margin:0 auto;padding:32px 24px}
h1{font-size:26px;line-height:1.4;margin:0 0 4px}
h2{font-size:18px;margin:28px 0 8px;padding-bottom:4px;border-bottom:1px solid #d5dbe1}
.meta{color:#5b6670;font-size:14px;margin:0 0 20px}
table{border-collapse:collapse;width:100%;margin:8px 0}
th,td{border:1px solid #d5dbe1;padding:7px 10px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th{background:#f1f4f7;font-weight:600}
.kv th{width:9em;white-space:nowrap}
.tbd{color:#a15c00}
blockquote{margin:6px 0;padding:4px 14px;border-left:3px solid #9db2c5;color:#444}
img,video{max-width:100%;height:auto;border:1px solid #d5dbe1;border-radius:4px;display:block;margin:8px 0}
audio{width:100%;margin:8px 0}
ol,ul{margin:6px 0;padding-left:1.6em}
footer{margin-top:36px;color:#7a858f;font-size:13px}
@media print{body{max-width:none;padding:0}h2{break-after:avoid}tr,img{break-inside:avoid}video,audio,.screen{display:none}}
"""


def esc(text):
    return html.escape(str(text)).replace("\n", "<br>")


def md_cell(text):
    """放進 Markdown 表格的文字：直線與換行會弄壞表格。"""
    return md_text(text).replace("|", "\\|").replace("\n", "<br>")


def md_text(text):
    """使用者輸入的文字放進 Markdown：角括號會被當成 HTML，行首的 # 會變標題。"""
    text = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"^(\s*)(#{1,6}\s)", r"\1\\\2", text, flags=re.M)


def page(title, body, footer=None):
    footer = tr("由{APP_NAME}產生", APP_NAME=APP_NAME) if footer is None else footer
    css = CSS.replace("$FONTS", i18n.meta("html_fonts", "sans-serif"))
    return (f'<!doctype html>\n<html lang="{i18n.LANG}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{esc(title)}</title><style>{css}</style></head>\n<body>\n{body}\n<footer>{esc(footer)}</footer>\n</body></html>\n")


def safe_name(text, fallback, limit=40):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", (text or "").strip())[:limit].strip().rstrip(". ")
    return name or fallback


def unique_dir(parent, name):
    """建立新資料夾；同名就加 _2、_3，絕不覆寫已經輸出（可能被人改過）的內容。"""
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        d = parent / (name if n == 1 else f"{name}_{n}")
        try:
            d.mkdir()
            return d
        except FileExistsError:
            n += 1


def zip_dir(folder):
    """把輸出資料夾壓成同名 zip，方便寄出。"""
    folder = Path(folder)
    dst = folder.with_name(folder.name + ".zip")
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f"{folder.name}/{f.relative_to(folder).as_posix()}")
    return dst


# ---------------- 圖片 ----------------
def frame(video, at_ms, width=None):
    """取影片在 at_ms 的一格畫面，回傳 PIL Image；取不到（例如超過結尾）回傳 None。"""
    vf = ["-vf", f"scale={width}:-2"] if width else []
    r = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{max(0, at_ms) / 1000:.3f}", "-i", str(video), "-frames:v", "1", *vf,
                        "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, stdin=subprocess.DEVNULL,
                       creationflags=NO_WINDOW)
    return Image.open(BytesIO(r.stdout)).convert("RGB") if r.returncode == 0 and r.stdout else None


def redact(img, boxes):
    """把 boxes（0～1 的比例座標 x0,y0,x1,y1）塗成實心黑。直接改像素，不是蓋一層，匯出後無法還原。"""
    out = Image.new("RGB", img.size)          # 新圖：不帶原圖的任何中繼資料
    out.paste(img)
    d = ImageDraw.Draw(out)
    w, h = img.size
    for x0, y0, x1, y1 in boxes:
        a, b = sorted((x0, x1)), sorted((y0, y1))
        # 往外多塗 2 像素，避免縮放後邊緣殘留
        d.rectangle([int(a[0] * w) - 2, int(b[0] * h) - 2, int(a[1] * w) + 2, int(b[1] * h) + 2], fill="black")
    return out


def png_bytes(img):
    buf = BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def data_uri(png):
    return "data:image/png;base64," + base64.b64encode(png).decode()


def value(text, tbd=None):
    """HTML：沒填的欄位明確寫「待確認」，不留白也不猜。"""
    return esc(text) if str(text or "").strip() else f'<span class="tbd">{esc(tbd or tr("待確認"))}</span>'
