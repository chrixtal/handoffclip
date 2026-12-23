"""打包用：把成品裡第三方元件的授權全文收進一個資料夾。用法：python tools/collect_licenses.py <輸出資料夾>

套件自帶授權檔的直接複製；沒有附的（例如 ctranslate2、tokenizers）用 tools/licenses/ 裡從官方原始碼取得的版本。
有任何一個套件找不到授權全文就中止，避免做出缺漏的成品。
"""
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTRA = ROOT / "tools" / "licenses"
BUILD_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes", "pip", "setuptools", "wheel"}
NOT_SHIPPED = {"av"}              # 不打包，原因見 transcribe.py
BUNDLED = {"GPL-3.0.txt": "FFmpeg（ffmpeg.exe）", "whisper.txt": "Whisper 語音模型", "silero-vad.txt": "Silero VAD（faster-whisper 內附）"}
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()


def runtime():
    """從 requirements.txt 開始，找出執行時需要的所有套件。"""
    todo = [norm(re.split(r"[=<>;\[ ]", x)[0]) for x in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if x.strip() and not x.startswith("#")]
    found = {}
    while todo:
        name = todo.pop()
        if name in found or name in BUILD_ONLY or name in NOT_SHIPPED:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue                  # 其他平台或選用的相依，沒有安裝
        found[name] = dist
        for r in dist.requires or []:
            if "extra ==" not in r:
                todo.append(norm(re.split(r"[=<>;!~\[( ]", r)[0]))
    return found


def main():
    out = Path(sys.argv[1])
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    rows, missing = [], []
    for name, dist in sorted(runtime().items()):
        files = [f for f in dist.files or [] if re.search(r"licen[sc]e|notice|copying", f.name, re.I) and f.suffix.lower() in ("", ".txt", ".md", ".rst")]
        dest = out / name
        for f in files:
            src = Path(dist.locate_file(f))
            if src.is_file():
                to = dest / "_".join(p for p in f.parts if not p.endswith(".dist-info") and p != "licenses")
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, to)
        if not dest.exists() and (EXTRA / f"{name}.txt").exists():
            dest.mkdir()
            shutil.copyfile(EXTRA / f"{name}.txt", dest / "LICENSE.txt")
        if not dest.exists():
            missing.append(name)
        meta = dist.metadata
        rows.append(f"{dist.metadata['Name']} {dist.version}　{(meta.get('License-Expression') or meta.get('License') or '見全文').splitlines()[0][:60]}")
    for f, what in BUNDLED.items():
        shutil.copyfile(EXTRA / f, out / f)
        rows.append(f"{what}　見 {f}")
    py = Path(sys.base_prefix) / "LICENSE.txt"
    if py.exists():
        shutil.copyfile(py, out / "Python.txt")
        rows.append(f"Python {sys.version.split()[0]}　見 Python.txt")
    (out / "清單.txt").write_text("本成品包含的第三方元件\n\n" + "\n".join(rows) + "\n", encoding="utf-8")
    if missing:
        sys.exit("找不到授權全文：" + "、".join(missing) + "。請從官方原始碼取得後放進 tools/licenses/<套件名>.txt")
    print(f"授權全文 {len(rows)} 項 → {out}")


if __name__ == "__main__":
    main()
