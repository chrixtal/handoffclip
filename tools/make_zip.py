"""打包用：把資料夾壓成 zip。用法：python tools/make_zip.py <資料夾> <輸出.zip> [--root 名稱]

語音模型、ffmpeg 之類的二進位檔幾乎壓不小，直接存放可省下大半壓縮時間。
"""
import sys
import zipfile
from pathlib import Path

STORED = {".bin", ".zip", ".pyz", ".jpg", ".png"}


def main():
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    root = sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv else ""
    tmp = dst.with_name(dst.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for f in sorted(src.rglob("*")):
            arc = (Path(root) / f.relative_to(src)).as_posix()
            if f.is_dir():
                z.write(f, arc + "/")
            else:
                z.write(f, arc, zipfile.ZIP_STORED if f.suffix.lower() in STORED else None)
    tmp.replace(dst)      # 完整寫好才換上去，中途失敗不會留下壞的 zip
    print(f"{dst.name}: {dst.stat().st_size / 1e6:,.0f} MB")


if __name__ == "__main__":
    main()
