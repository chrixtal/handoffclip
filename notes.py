"""基本會議紀錄：依標記整理成決議、待辦、問題與重點。完全離線，不經過 AI。

只放使用者標記過、寫過的內容；沒填的欄位寫「待確認」，不猜負責人也不猜期限。
"""
from pathlib import Path

from i18n import tr
import export_doc as doc
import markers
import session
from version import APP_NAME

OUT = tr("會議紀錄")
SECTIONS = [("決議", tr("決議事項")), ("待辦", tr("待辦事項")), ("問題", tr("待解決問題")), ("重點", tr("其他重點"))]
COLUMNS = {"待辦": [("text", tr("事項")), ("owner", tr("負責人")), ("due", tr("期限"))],
           "決議": [("text", tr("決議")), ("owner", tr("負責人")), ("due", tr("期限"))],
           "問題": [("text", tr("問題")), ("owner", tr("負責人")), ("due", tr("期限"))],
           "重點": [("text", tr("重點"))]}


def collect(folder):
    """回傳 {類別: [標記…]}，沒填內容的標記用原句當參考，但內容欄仍標「待確認」。"""
    lines = markers.transcript(folder)
    out = {k: [] for k, _ in SECTIONS}
    for m in session.load(folder)["markers"]:
        q = m["quote"].strip()
        at = m["at_ms"]
        if not q:
            found = markers.quote_at(lines, at)
            if found:
                at, q = found
        out[m["kind"] if m["kind"] in out else "重點"].append(dict(m, quote=q, quote_ms=at))
    return out


def summary(folder, items):
    meta = session.load(folder)
    name = Path(folder).name
    when = f"{name[:10]} {name[11:13]}:{name[13:15]}" if name[:4].isdigit() and len(name) > 15 else ""
    length = doc.clock(meta["duration_ms"]) if meta["duration_ms"] else ""
    rows = [(tr("會議"), session.title_of(folder)), (tr("時間"), when), (tr("錄音長度"), length)]
    rows.append((tr("整理項目"), tr("、").join(tr("{label} {n} 項", label=label, n=len(items[k])) for k, label in SECTIONS if items[k]) or tr("沒有標記")))
    return [(k, v) for k, v in rows if v]


def to_html(folder):
    items = collect(folder)
    title = tr("{title_of} 會議紀錄", title_of=session.title_of(folder))
    b = [f"<h1>{doc.esc(title)}</h1>", '<table class="kv">'] + [f"<tr><th>{k}</th><td>{doc.esc(v)}</td></tr>" for k, v in summary(folder, items)]
    b.append("</table>")
    for kind, label in SECTIONS:
        if not items[kind] and kind in ("問題", "重點"):
            continue
        b.append(f"<h2>{label}</h2>")
        if not items[kind]:
            b.append(f'<p>{tr("這場會議沒有標記這類項目。")}</p>')
            continue
        cols = COLUMNS[kind]
        b.append("<table><tr>" + "".join(f"<th>{t}</th>" for _, t in cols) + f'<th>{tr("原句與時間")}</th></tr>')
        for m in items[kind]:
            quote = f"[{doc.clock(m['quote_ms'])}] " + (tr("「{quote}」", quote=doc.esc(m['quote'])) if m["quote"] else f'<span class="tbd">{tr("尚無逐字稿")}</span>')
            b.append("<tr>" + "".join(f"<td>{doc.value(m[k])}</td>" for k, _ in cols) + f"<td>{quote}</td></tr>")
        b.append("</table>")
    return doc.page(title, "\n".join(b), tr("由{APP_NAME}依標記整理，原句為語音辨識結果，請以錄音為準", APP_NAME=APP_NAME))


def to_md(folder):
    items = collect(folder)
    c = lambda x: doc.md_cell(x) if str(x or "").strip() else markers.TBD
    b = [("# " + tr("{title_of} 會議紀錄", title_of=doc.md_text(session.title_of(folder)))), ""] + [tr("- {k}：{v}", k=k, v=doc.md_text(v)) for k, v in summary(folder, items)]
    for kind, label in SECTIONS:
        if not items[kind] and kind in ("問題", "重點"):
            continue
        b += ["", f"## {label}", ""]
        if not items[kind]:
            b.append(tr("這場會議沒有標記這類項目。"))
            continue
        heads = [t for _, t in COLUMNS[kind]] + [tr("原句與時間")]
        b += ["| " + " | ".join(heads) + " |", "|" + " --- |" * len(heads)]
        for m in items[kind]:
            quote = f"[{doc.clock(m['quote_ms'])}] " + (tr("「{quote}」", quote=doc.md_cell(m['quote'])) if m["quote"] else tr("尚無逐字稿"))
            b.append("| " + " | ".join([c(m[k]) for k, _ in COLUMNS[kind]] + [quote]) + " |")
    return "\n".join(b + ["", tr("由{APP_NAME}依標記整理，原句為語音辨識結果，請以錄音為準。", APP_NAME=APP_NAME), ""])


def export(folder):
    """輸出成 <會議>/會議紀錄/會議紀錄.html 與 .md；已經有就另開新資料夾。"""
    out = doc.unique_dir(Path(folder), OUT)
    (out / tr("會議紀錄.html")).write_text(to_html(folder), encoding="utf-8")
    (out / tr("會議紀錄.md")).write_text(to_md(folder), encoding="utf-8")
    return out
