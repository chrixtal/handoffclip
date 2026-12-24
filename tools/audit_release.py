"""公開前檢查：原始碼或打包後的成品裡，有沒有不該公開的東西。

用法：
    python tools/audit_release.py <原始碼資料夾>
    python tools/audit_release.py --build <打包後的程式資料夾，裡面有 HandoffClip.exe>
    兩者都可以加 --words <文字檔>：一行一個客戶名稱、專案代號或私有模組名稱（這份檔案本身不要放進專案）

會檢查：錄音、影像、逐字稿、設定等使用者資料；個人資料夾路徑；Email；金鑰；指定的字詞；
以及成品裡是否混入 Community 原始碼與公開套件以外的模組。查不出內容是否經過授權，這部分仍需人工確認。
"""
import marshal
import os
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from version import EXE  # noqa: E402

USER_FILES = {".m4a", ".mp4", ".wav", ".mp3", ".mkv", ".npy", ".bin", ".pem", ".key", ".pfx", ".p12", ".env", ".zip", ".exe", ".db", ".log"}
USER_NAMES = {"config.json", "prompt.txt", "speed.json", "transcript.txt", "meeting.json", "credentials.json", "claude.md"}
TEXT = {".py", ".md", ".txt", ".ps1", ".bat", ".json", ".toml", ".yml", ".yaml", ".html", ".css", ".js", ""}
PATTERNS = [
    ("個人資料夾路徑", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!Public\b|Default\b|<|\{|%|\$)[^\\/\s\"'<>|]+", re.I)),
    ("Email", re.compile(r"[\w.+-]+@(?!example\.(?:com|org)\b|users\.noreply\.github\.com\b)[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")),
    ("金鑰", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}"
                      r"|AIza[\w-]{30,}|AKIA[0-9A-Z]{16}|xox[abprs]-[\w-]{10,}|ntn_\w{30,}|secret_\w{30,})")),
]


def here():
    """這台電腦特有、不應該出現在成品裡的字串：使用者資料夾與專案所在位置。"""
    return [str(p) for p in {Path.home(), ROOT} if len(str(p)) > 6]


def read_words(argv):
    if "--words" not in argv:
        return []
    lines = Path(argv[argv.index("--words") + 1]).read_text(encoding="utf-8-sig").splitlines()
    return [x.strip() for x in lines if x.strip() and not x.startswith("#")]


def _text_problems(where, text, words, email=True):
    out = [(where, label, m.group(0)[:60]) for label, pat in PATTERNS if email or label != "Email" for m in [pat.search(text)] if m]
    low = text.lower()
    out += [(where, "指定的字詞", w) for w in words if w.lower() in low]
    out += [(where, "這台電腦的路徑", p) for p in here() if p.lower() in low or p.replace("\\", "/").lower() in low]
    return out


def audit_source(folder, words=()):
    folder, problems = Path(folder), []
    for f in sorted(folder.rglob("*")):
        rel = f.relative_to(folder).as_posix()
        if f.is_dir():
            continue
        if rel.startswith(".git/"):
            problems.append((".git", "版本庫歷史", "匯出內容不應包含歷史"))
            break
        if f.suffix.lower() in USER_FILES or f.name.lower() in USER_NAMES:
            problems.append((rel, "使用者資料或執行檔", f.name))
        elif f.suffix.lower() in TEXT:
            try:
                text = f.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                problems.append((rel, "讀不出文字", "不是 UTF-8，可能被加密"))
                continue
            problems += _text_problems(rel, text, words, email=not rel.startswith("tools/licenses/") and rel != "LICENSE")
        problems += [(rel, "指定的字詞", w) for w in words if w.lower() in rel.lower()]
    return problems


def _constants(code):
    yield code.co_filename
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            yield from _constants(c)
        elif isinstance(c, str):
            yield c
        elif isinstance(c, (tuple, frozenset)):
            yield from (x for x in c if isinstance(x, str))


def known_modules():
    """可以出現在成品裡的最上層模組：標準函式庫、已安裝的公開套件、Community 清單上的程式。"""
    from importlib import metadata
    listed = (ROOT / "tools" / "community_files.txt").read_text(encoding="utf-8").splitlines()
    own = {x[:-3] for x in listed if x.endswith(".py") and "/" not in x}
    pywin = {p.split(".")[0] for f in metadata.files("pywin32") or [] for p in f.parts[:3]}      # 它的模組分散在幾個子資料夾
    return own, pywin | own | set(sys.stdlib_module_names) | set(metadata.packages_distributions()) | {"tcl", "tk"}


def audit_build(folder, words=()):
    from PyInstaller.archive.readers import CArchiveReader
    folder, problems = Path(folder), []
    own, known = known_modules()
    exe = CArchiveReader(str(folder / f"{EXE}.exe"))
    codes = {}
    for name, entry in exe.toc.items():
        if entry[-1] == "s":
            codes[name] = marshal.loads(exe.extract(name))
    pyz = exe.open_embedded_archive("PYZ.pyz")
    for name in pyz.toc:
        top = name.split(".")[0]
        if top not in known and not top.startswith(("_pyi", "pyi", "_distutils_hack", "__")):
            problems.append((name, "不明的模組", "不在 Community 清單，也不屬於任何公開套件"))
        code = pyz.extract(name)
        if isinstance(code, types.CodeType):
            codes[name] = code
    for name, code in codes.items():
        mine = name.split(".")[0] in own
        for p in _text_problems(f"程式碼 {name}", "\n".join(_constants(code)), words, email=mine):
            if mine or p[1] in ("指定的字詞", "這台電腦的路徑"):
                problems.append(p)
    needles = [(w, "指定的字詞") for w in words] + [(p, "這台電腦的路徑") for p in here()]
    needles = [(x.encode(enc).lower(), x, label) for x, label in needles for enc in ("utf-8", "utf-16-le")]
    for f in folder.rglob("*"):
        rel = f.relative_to(folder).as_posix()
        if f.is_dir():
            continue
        if f.name.lower() in USER_NAMES and "/models/" not in "/" + rel or f.suffix.lower() in {".m4a", ".mp4", ".wav", ".pem", ".key", ".pfx"}:
            problems.append((rel, "使用者資料", f.name))
        if f.stat().st_size < 200e6 and f.suffix.lower() != ".zip":
            data = f.read_bytes().lower()
            problems += [(rel, label, x) for raw, x, label in needles if raw in data]
    return problems


def report(problems):
    if not problems:
        print("公開前檢查：沒有發現問題")
    for where, label, what in problems:
        print(f"  {label}：{where}（{what}）")
    if problems:
        print(f"公開前檢查：{len(problems)} 個問題要處理")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        raise SystemExit(__doc__)
    words = read_words(sys.argv)
    if "--words" in sys.argv:
        args.remove(sys.argv[sys.argv.index("--words") + 1])
    problems = (audit_build if "--build" in sys.argv else audit_source)(args[0], words)
    report(problems)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
