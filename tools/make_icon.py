"""產生程式圖示 assets/icon.ico（麥克風 + 紅色錄音燈）。執行：python tools/make_icon.py"""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024  # 先畫大圖再縮小，邊緣比較平滑
OUT = Path(__file__).resolve().parent.parent / "assets"


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # 背景：深藍色圓角方塊（上亮下暗）
    bg = Image.new("RGBA", (S, S))
    bd = ImageDraw.Draw(bg)
    for y in range(S):
        k = y / S
        bd.line([(0, y), (S, y)], fill=(int(38 - 14 * k), int(70 - 30 * k), int(140 - 50 * k), 255))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, S - 40, S - 40), radius=210, fill=255)
    img.paste(bg, (0, 0), mask)

    white = (255, 255, 255, 255)
    cx = S // 2 - 40
    # 麥克風頭
    d.rounded_rectangle((cx - 150, 190, cx + 150, 610), radius=150, fill=white)
    # 麥克風頭上的格紋
    for y in (300, 370, 440):
        d.line([(cx - 90, y), (cx + 90, y)], fill=(38, 70, 140, 255), width=22)
    # 支架 U 形
    d.arc((cx - 230, 330, cx + 230, 740), start=0, end=180, fill=white, width=52)
    d.line([(cx, 740), (cx, 840)], fill=white, width=52)
    d.rounded_rectangle((cx - 140, 820, cx + 140, 870), radius=25, fill=white)
    # 紅色錄音燈（右上）
    r = 135
    ox, oy = S - 225, 230
    d.ellipse((ox - r - 22, oy - r - 22, ox + r + 22, oy + r + 22), fill=(255, 255, 255, 255))
    d.ellipse((ox - r, oy - r, ox + r, oy + r), fill=(229, 57, 53, 255))
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    img = draw()
    img.resize((256, 256), Image.LANCZOS).save(
        OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    img.resize((512, 512), Image.LANCZOS).save(OUT / "icon.png")
    print("saved", OUT / "icon.ico")
