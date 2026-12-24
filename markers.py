"""標記：錄製中按一下，記住「這裡有事」。時間是成品檔案裡的位置（毫秒），不含暫停。

存在會議資料夾的 meeting.json。舊會議第一次加標記時才會建立這個檔案。
"""
import re
import time
from pathlib import Path

from i18n import mark, tr
import session

KINDS = [mark("重點"), mark("問題"), mark("決議"), mark("待辦")]      # 存檔用原文，顯示時再用 tr()
BEFORE, AFTER = 30, 15        # 預設往前 30 秒、往後 15 秒
TBD = tr("待確認")


def new(at_ms, before=BEFORE, after=AFTER, kind="重點", **fields):
    return {"id": session.new_id(), "at_ms": max(0, int(at_ms)), "before_ms": int(before * 1000), "after_ms": int(after * 1000),
            "kind": kind, "text": "", "owner": "", "due": "", "quote": "",
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"), **fields}


def add(folder, marker):
    session.update(folder, lambda m: m["markers"].append(marker) or m["markers"].sort(key=lambda x: x["at_ms"]))
    return marker


def change(folder, marker_id, **fields):
    def do(m):
        for x in m["markers"]:
            if x["id"] == marker_id:
                x.update(fields)
        m["markers"].sort(key=lambda x: x["at_ms"])
    return session.update(folder, do)


def remove(folder, marker_id):
    def do(m):
        m["markers"] = [x for x in m["markers"] if x["id"] != marker_id]
    return session.update(folder, do)


def span(marker, duration_ms):
    """片段範圍 (起, 訖, 說明)，單位毫秒。超出錄音頭尾時截短，說明會寫出短了多少；沒有截短則為空字串。"""
    at = min(marker["at_ms"], duration_ms)
    start, end = at - marker["before_ms"], at + marker["after_ms"]
    note = []
    if start < 0:
        note.append(tr("前面少 {x:.0f} 秒（已到開頭）", x=-start / 1000))
    if end > duration_ms:
        note.append(tr("後面少 {end:.0f} 秒（已到結尾）", end=(end - duration_ms) / 1000))
    return max(0, start), min(end, duration_ms), tr("、").join(note)


def transcript(folder):
    """逐字稿 → [(毫秒, 文字)]；還沒轉錄時回傳空清單。"""
    try:
        text = (Path(folder) / "transcript.txt").read_text(encoding="utf-8")
    except OSError:
        return []
    return [((int(h) * 3600 + int(m) * 60 + int(s)) * 1000, t.strip())
            for h, m, s, t in re.findall(r"^\[(\d+):(\d+):(\d+)\] ?(.*)$", text, re.M) if t.strip()]


def lines_between(lines, start_ms, end_ms):
    """範圍內的句子。時間戳是句子的開頭，所以範圍起點之前那一句（可能還沒講完）也算進來。"""
    before = [x for x in lines if x[0] < start_ms]
    inside = [x for x in lines if start_ms <= x[0] <= end_ms]
    return ([before[-1]] if before and start_ms - before[-1][0] <= 10000 else []) + inside


def quote_at(lines, at_ms):
    """標記當下最可能指的那一句：按下標記時通常話剛講完，取標記前最近的一句。回傳 (毫秒, 文字) 或 None。"""
    before = [x for x in lines if x[0] <= at_ms + 1000]
    if before and at_ms - before[-1][0] <= 30000:
        return before[-1]
    after = [x for x in lines if at_ms < x[0] <= at_ms + 15000]
    return after[0] if after else None
