"""語言檔工具。

    python tools/translate.py check              檢查漏翻、多餘、欄位不符（有問題時結束碼 1）
    python tools/translate.py update             把程式裡新增的文字補進所有語言檔（留空白待翻），移除用不到的
    python tools/translate.py new ko 한국어      建立新語言檔 locales/ko.json，所有文字留空白待翻

翻譯時：{名稱} 是程式會填入的欄位，要原樣保留，位置可以調整；開頭與結尾的換行、空白也要保留。
擴充自己的文字另外放：加上 --root <擴充資料夾>，只處理核心沒有的文字，語言檔在該資料夾的 locales。
"""
import argparse
import ast
import json
import re
import string
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent
SOURCE = "zh-Hant"
SKIP = {"selftest.py", "check.py"}            # 自我檢查的報告只給開發者看，不翻譯
META = {"name": "", "order": 50, "windows": [], "font": "Segoe UI", "html_fonts": '"Segoe UI",sans-serif', "wrap": "word",
        "speech": {"name": "", "language": "", "prompt": "", "convert": ""}}


def keys(root):
    """程式裡所有 tr("…")、mark("…")、every("…") 的原文，依檔案與出現順序。"""
    out = {}
    for f in sorted(Path(root).glob("*.py")):
        if f.name in SKIP:
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("tr", "mark", "every") and n.args \
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                out.setdefault(n.args[0].value, f"{f.name}:{n.lineno}")
    return out


def fields(text):
    """[(欄位名稱, 格式)]；不是合法的格式字串時回傳 None。日期的寫法各語言可以不同，不比對。"""
    try:
        return sorted((name, "日期" if "%" in (spec or "") and not (spec or "").endswith("%") else spec or "", conv or "") for _, name, spec, conv in string.Formatter().parse(text) if name is not None)
    except ValueError:
        return None


def edges(text):
    return re.match(r"\s*", text).group().replace("\u3000", " "), re.search(r"\s*\Z", text).group().replace("\u3000", " ")


def problems(want, strings, code):
    out = [f"漏翻 {want[k]}　{k[:40]!r}" for k in want if not strings.get(k)]
    out += [f"多餘　{k[:40]!r}" for k in strings if k not in want]
    for k, v in strings.items():
        if not v or k not in want:
            continue
        if fields(k) and fields(k) != fields(v):
            out.append(f"欄位不符　{k[:40]!r} → {v[:60]!r}")
        a, b = edges(k), edges(v)
        if (a[0].count("\n"), a[1].count("\n")) != (b[0].count("\n"), b[1].count("\n")):
            out.append(f"開頭或結尾的換行不符　{k[:40]!r} → {v[:60]!r}")
        if code in ("en",) and re.search("[\u3040-\u30ff\u3400-\u9fff]", v):
            out.append(f"英文裡有中日文　{v[:60]!r}")
    return out


def load(f):
    return json.loads(f.read_text(encoding="utf-8"))


def save(f, data):
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["check", "update", "new"])
    p.add_argument("code", nargs="?")
    p.add_argument("name", nargs="?")
    p.add_argument("--root", default=str(CORE))
    p.add_argument("--src", action="append", default=[], help="另外還要收集的程式資料夾")
    a = p.parse_args()
    root = Path(a.root).resolve()
    want = keys(root)
    for d in a.src:
        want |= keys(d)
    if root != CORE:
        core = keys(CORE)
        want = {k: v for k, v in want.items() if k not in core}
    folder = root / "locales"
    files = [f for f in sorted(folder.glob("*.json")) if f.stem != SOURCE]
    if a.action == "new":
        f = folder / f"{a.code}.json"
        if not a.code or f.exists():
            sys.exit("請指定還不存在的語言代碼，例如 ko")
        meta = {**META, "name": a.name or a.code, "windows": [a.code], "speech": {**META["speech"], "name": a.name or a.code, "language": a.code}} if root == CORE else {}
        save(f, {**meta, "strings": dict.fromkeys(want, "")})
        print(f"已建立 {f}，共 {len(want)} 則。翻譯完執行 check")
        return
    bad = 0
    for f in files:
        data = load(f)
        if a.action == "update":
            old = data["strings"]
            data["strings"] = {k: old.get(k, "") for k in want}
            save(f, data)
            print(f"{f.stem}：新增 {sum(k not in old for k in want)} 則，移除 {sum(k not in want for k in old)} 則")
            continue
        found = problems(want, data["strings"], f.stem)
        bad += len(found)
        print(f"{f.stem}：{len(want)} 則，{len(found)} 個問題")
        for x in found[:200]:
            print("  " + x)
    if a.action == "check":
        sys.exit(1 if bad or not files else 0)


if __name__ == "__main__":
    main()
