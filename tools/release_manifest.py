"""整理一次發行的成品清單：版本、大小、SHA-256、更新說明。用法：python tools/release_manifest.py [dist 資料夾] [--words 字詞檔]

會先確認安裝程式與隨身版裡面的版本都和 version.py 相同，再做公開前檢查。
結果寫到 <dist>/release/，只是本機檔案；是否發行、放在哪裡由維護者決定。
"""
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import audit_release  # noqa: E402
import i18n  # noqa: E402
from about import changelog_section  # noqa: E402
from edition import EDITION  # noqa: E402
from version import EXE, NAME, VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = f"{NAME} {EDITION}".strip()          # 成品檔名固定用中文原名，和這台電腦的介面語言無關
FILE = APP_NAME.replace(" ", "")
NAMES = {"安裝版": f"{FILE}_安裝程式.exe", "免安裝隨身版": f"{FILE}_隨身版.zip"}
ENTRY = "_internal/CHANGELOG.md"
BLOCKED = {"1997df163ba129b98831c9880ee68dfefb87537e8111af39a8c1bf54e03b3f5c"}      # 2026-11 的舊安裝檔，不可再散布


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def version_inside(path):
    """從成品本身讀出版本（內附的 CHANGELOG 第一節），不看檔名。"""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith(ENTRY))
            text = z.read(name).decode("utf-8")
    else:
        from PyInstaller.archive.readers import CArchiveReader
        with zipfile.ZipFile(io.BytesIO(CArchiveReader(str(path)).extract("payload.zip"))) as z:
            text = z.read(ENTRY).decode("utf-8")
    return re.search(r"^## v([\d.]+)", text, re.M).group(1)


def source():
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, encoding="utf-8", check=True).stdout.strip()
    try:
        return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    except (OSError, subprocess.CalledProcessError):
        return "", True


def build(dist, words=()):
    dist, files = Path(dist), []
    for kind, name in NAMES.items():
        p = dist / name
        inside, digest = version_inside(p), sha256(p)
        if inside != VERSION:
            raise SystemExit(f"{name} 裡面是 v{inside}，不是 v{VERSION}，請重新打包")
        if digest in BLOCKED:
            raise SystemExit(f"{name} 是已封鎖的舊檔")
        files.append({"kind": kind, "name": name, "bytes": p.stat().st_size, "sha256": digest})
    commit, dirty = source()
    problems = audit_release.audit_build(dist / EXE, words)
    title, notes = changelog_section(VERSION, i18n.SOURCE)
    return {"app": APP_NAME, "version": VERSION, "title": title, "date": date.today().isoformat(), "commit": commit,
            "uncommitted_changes": dirty, "audit_problems": len(problems), "status": "候選版，尚未核准發行", "files": files, "notes": notes}, problems


def markdown(m):
    rows = "\n".join(f"| {f['kind']} | {f['name']} | {f['bytes'] / 1e6:,.0f} MB | `{f['sha256']}` |" for f in m["files"])
    src = (m["commit"] or "（沒有版本庫資訊）") + ("，另有尚未提交的修改" if m["uncommitted_changes"] else "")
    return f"""# {m['app']} v{m['version']}

狀態：{m['status']}　整理日期：{m['date']}
原始碼：{src}

| 版本 | 檔名 | 大小 | SHA-256 |
| --- | --- | --- | --- |
{rows}

下載後可在 PowerShell 用 `Get-FileHash 檔名` 核對 SHA-256。

## 更新內容

{m['notes']}
"""


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    words = audit_release.read_words(sys.argv)
    if words:
        args.remove(sys.argv[sys.argv.index("--words") + 1])
    dist = Path(args[0]) if args else ROOT / "dist"
    m, problems = build(dist, words)
    audit_release.report(problems)
    out = dist / "release"
    out.mkdir(exist_ok=True)
    (out / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "發行說明.md").write_text(markdown(m), encoding="utf-8")
    print(f"v{m['version']}：已寫入 {out}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
