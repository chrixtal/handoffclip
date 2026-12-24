"""問題單：從一個標記整理成別人不用問就能重現的單子，輸出 HTML 與 Markdown。

資料存在會議資料夾的 issues/<編號>.json，可以重開再改。每次輸出都是新的資料夾，不覆寫之前輸出的版本。
輸出內容只有這一張單：一張圖（已遮蔽）、一小段節錄，不含整場錄音錄影，也不寫出本機路徑。
"""
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import i18n
from i18n import mark, tr
import editor
import export_doc as doc
import markers
import session
from version import APP_NAME

DIR = "issues"
OUT = mark("問題單")
FIELDS = [("env", tr("環境與版本")), ("steps", tr("重現步驟")), ("expected", tr("預期結果")), ("actual", tr("實際結果"))]
FOLLOW = [("owner", tr("負責人")), ("due", tr("期限")), ("next", tr("後續處理"))]
CLIP_NONE, CLIP_AUDIO, CLIP_VIDEO = "none", "audio", "video"


def new(folder, marker=None, at_ms=0):
    """由標記建立一張新的單（還沒存檔）。"""
    meta = session.load(folder)
    m = marker or markers.new(at_ms)
    return {"schema": 1, "id": session.new_id(), "meeting_id": meta["id"], "marker_id": marker["id"] if marker else None,
            "at_ms": m["at_ms"], "before_ms": m["before_ms"], "after_ms": m["after_ms"], "title": m.get("text", ""),
            "env": "", "steps": "", "expected": "", "actual": "", "owner": m.get("owner", ""), "due": m.get("due", ""), "next": "",
            "quote": m.get("quote", ""), "image_ms": m["at_ms"], "use_image": True, "boxes": [], "clip": None,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S")}


def save(folder, data):
    d = Path(folder) / DIR
    d.mkdir(exist_ok=True)
    if not data["meeting_id"]:       # 舊會議：第一次真的要存東西時才給它穩定 ID
        data["meeting_id"] = session.update(folder, lambda m: None)["id"]
    data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    session.write_json(d / f"{data['id']}.json", data)


def load_all(folder):
    out = []
    for f in sorted((Path(folder) / DIR).glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return sorted(out, key=lambda d: (d["at_ms"], d["created"]))


def shift(folder, start_ms, end_ms, backup=None):
    """原始檔被剪成 start～end 之後，把既有問題單的時間一起平移。圖片時間落在剪掉的部分時，不再附圖。"""
    for data in load_all(folder):
        f = Path(folder) / DIR / f"{data['id']}.json"
        if backup and not (backup / DIR / f.name).exists():
            (backup / DIR).mkdir(exist_ok=True)
            shutil.copy2(f, backup / DIR / f.name)
        if not start_ms <= data["image_ms"] <= end_ms:
            data["use_image"] = False
        for k in ("at_ms", "image_ms"):
            data[k] = min(max(data[k] - start_ms, 0), end_ms - start_ms)
        session.write_json(f, data)


def default_clip(data, has_video):
    """節錄的預設值：有遮蔽圖片時不附影片（影片還不能遮蔽，附上去等於把遮掉的內容又放出來）。"""
    if not has_video or data["boxes"]:
        return CLIP_AUDIO
    return CLIP_VIDEO


def clip_mode(data, has_video):
    mode = data["clip"] or default_clip(data, has_video)
    return CLIP_AUDIO if mode == CLIP_VIDEO and not has_video else mode


def steps_of(data):
    """重現步驟一行一步；使用者自己打的「1.」「2、」去掉，輸出時重新編號。"""

    return [s for s in (re.sub(r"^\s*(\d+[.、)）]|[-•])\s*", "", x).strip() for x in data["steps"].splitlines()) if s]


def export(folder, data, dest_parent=None, make_zip=True):
    """輸出成 <會議>/問題單/<標題>/。回傳 (資料夾, 提醒事項清單)。"""
    folder = Path(folder)
    files = editor.media_files(folder)
    audio = next((f for f in files if f.name == "audio.m4a"), files[0] if files else None)
    video = next((f for f in files if f.suffix.lower() in editor.VIDEO_EXT), None)
    notes = []
    out = doc.unique_dir(dest_parent or i18n.folder(folder, OUT), doc.safe_name(data["title"], tr("問題單")))
    img = None
    if data["use_image"] and video:
        raw = doc.frame(video, data["image_ms"])
        if raw:
            img = doc.png_bytes(doc.redact(raw, data["boxes"]))
            (out / tr("畫面.png")).write_bytes(img)
        else:
            notes.append(tr("這個時間點沒有畫面，沒有附上圖片"))
    clip = None
    mode = clip_mode(data, video is not None)
    src = video if mode == CLIP_VIDEO else audio
    length = session.ms(editor.probe_duration(src)) if src else 0
    start, end, cut = markers.span(data, length)
    if mode != CLIP_NONE and src and end - start > 200:
        clip = out / (tr("節錄.mp4") if mode == CLIP_VIDEO else tr("節錄.m4a"))
        _cut_clip(src, clip, start / 1000, end / 1000, mode == CLIP_VIDEO)
        if cut:
            notes.append(tr("節錄{cut}", cut=cut))
    title = data["title"].strip() or tr("（未命名的問題）")
    source = tr("{title_of}，{time}", title_of=session.title_of(folder), time=doc.clock(data['at_ms']))
    (out / tr("問題單.html")).write_text(_html(data, title, source, img, clip, cut), encoding="utf-8")
    (out / tr("問題單.md")).write_text(_md(data, title, source, img, clip, cut), encoding="utf-8")
    if make_zip:
        doc.zip_dir(out)
    return out, notes


def _cut_clip(src, dst, start, end, video):
    """節錄一律重新編碼：起訖精準，而且不會把範圍外的畫面留在檔案裡（直接複製會從前一個關鍵影格開始）。"""

    cmd = [doc.FFMPEG, "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{end - start:.3f}", "-map_metadata", "-1"]
    cmd += (["-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p"]
            if video else ["-vn"])
    r = subprocess.run(cmd + ["-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(dst)], capture_output=True,
                       stdin=subprocess.DEVNULL, creationflags=doc.NO_WINDOW)
    if r.returncode:
        dst.unlink(missing_ok=True)
        raise RuntimeError(tr("節錄片段失敗：\n") + r.stderr.decode("utf-8", "replace")[-300:])


def _clip_label(data, cut):
    return tr("標記前 {before_ms:g} 秒到後 {after_ms:g} 秒", before_ms=data['before_ms'] / 1000, after_ms=data['after_ms'] / 1000) + (tr("；{cut}", cut=cut) if cut else "")


def _html(data, title, source, img, clip, cut):
    b = [f"<h1>{doc.esc(title)}</h1>", f'<p class="meta">{tr("來源：{source}", source=doc.esc(source))}</p>', '<table class="kv">']
    b.append(f'<tr><th>{tr("環境與版本")}</th><td>{doc.value(data['env'])}</td></tr></table>')
    steps = steps_of(data)
    b.append(f'<h2>{tr("重現步驟")}</h2>' + ("<ol>" + "".join(f"<li>{doc.esc(s)}</li>" for s in steps) + "</ol>" if steps
                                   else f"<p>{doc.value('')}</p>"))
    b.append(f'<h2>{tr("結果比對")}</h2><table class="kv">')
    b += [f"<tr><th>{label}</th><td>{doc.value(data[k])}</td></tr>" for k, label in FIELDS[2:]]
    b.append("</table>")
    if img:
        b.append(f'<h2>{tr("畫面（{time}）", time=doc.clock(data["image_ms"]))}</h2><img src="{doc.data_uri(img)}" alt="{tr("問題發生時的畫面")}">')
    if clip:
        tag = "video" if clip.suffix == ".mp4" else "audio"
        b.append(f'<h2>{tr("節錄片段")}</h2><p class="meta">{doc.esc(_clip_label(data, cut))}</p><{tag} controls preload="metadata" src="{clip.name}"></'
                 f'{tag}><p class="screen"><a href="{clip.name}">{tr("開啟 {clip}", clip=clip.name)}</a>{tr("（要和這份文件放在同一個資料夾）")}</p>')
    if data["quote"].strip():
        b.append(f'<h2>{tr("現場原話")}</h2><blockquote>{doc.esc(data['quote'])}</blockquote>')
    b.append(f'<h2>{tr("後續")}</h2><table class="kv">')
    b += [f"<tr><th>{label}</th><td>{doc.value(data[k])}</td></tr>" for k, label in FOLLOW]
    b.append("</table>")
    return doc.page(title, "\n".join(b), tr("問題單編號 {id}，由{APP_NAME}產生", APP_NAME=APP_NAME, id=data['id'][:8]))


def _md(data, title, source, img, clip, cut):
    v = lambda x: doc.md_text(x) if str(x or "").strip() else markers.TBD
    c = lambda x: doc.md_cell(x) if str(x or "").strip() else markers.TBD
    steps = steps_of(data)
    b = [f"# {doc.md_text(title)}", "", tr("來源：{source}", source=doc.md_text(source)), "", ("## " + tr("環境與版本")), "", v(data["env"]), "", ("## " + tr("重現步驟")), ""]
    b += [f"{i}. {doc.md_text(s)}" for i, s in enumerate(steps, 1)] or [markers.TBD]
    for k, label in FIELDS[2:]:
        b += ["", f"## {label}", "", v(data[k])]
    if img:
        b += ["", ("## " + tr("畫面（{time}）", time=doc.clock(data['image_ms']))), "", tr("![問題發生時的畫面](畫面.png)")]
    if clip:
        b += ["", ("## " + tr("節錄片段")), "", tr("[{clip}]({clip})（{clip_label}）", clip=clip.name, clip_label=_clip_label(data, cut))]
    if data["quote"].strip():
        b += ["", ("## " + tr("現場原話")), ""] + [f"> {doc.md_text(x)}" for x in data["quote"].splitlines()]
    b += ["", ("## " + tr("後續")), "", tr("| 項目 | 內容 |"), "| --- | --- |"] + [f"| {label} | {c(data[k])} |" for k, label in FOLLOW]
    return "\n".join(b + ["", tr("問題單編號 {id}", id=data['id'][:8]), ""])
