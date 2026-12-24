"""把錄製片段合成為 audio.m4a / video.mp4，以及復原沒有正常結束的錄製。

正常停止與復原走同一條路：依 meeting.json 的時間軸把片段接起來，缺少的時間補靜音（畫面則停在前一格）。
成品先寫到暫存檔，確認長度正確才換上去並刪除原始片段；任何一步失敗，原始片段都會保留。
"""
import re
import struct
import subprocess
import time
from pathlib import Path

import imageio_ffmpeg

from i18n import tr
import session

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
NO_WINDOW = 0x08000000
RATE = 44100
RAW = re.compile(r"_(system|mic|screen)(_\d{3})?\.(wav|mkv)$")     # v1.5 以前沒有編號
TOLERANCE = 2.0          # 成品比預期短超過幾秒視為合成失敗


def clock(ms):
    s = max(0, int(ms // 1000))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _run(cmd, cwd=None):
    r = subprocess.run([FFMPEG, "-hide_banner", "-y"] + [str(c) for c in cmd], capture_output=True, cwd=cwd,
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if r.returncode != 0:
        tail = r.stderr.decode("utf-8", "replace")[-600:]
        raise RuntimeError(tr("ffmpeg 處理失敗（原始片段已保留，可在會議清單按右鍵「復原錄製」重試）：\n{tail}", tail=tail))
    return r.stderr


def media_length(path):
    """影音檔長度（秒）。沒有正常關閉的 mkv 檔頭沒有長度，要實際讀過一遍。"""
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True,
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    m = re.search(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path), "-c", "copy", "-f", "null", "-"],
                           capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        found = re.findall(rb"time=(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
        if not found:
            return 0.0
        m = (None, *found[-1])
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def _video_size(path):
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True,
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    m = re.search(rb"Video:.*?(\d{2,5})x(\d{2,5})", r.stderr)
    return (int(m[1]), int(m[2])) if m else None


def _wav_length(path):
    """依實際檔案大小計算，不看檔頭的長度欄位（被強制結束時檔頭還沒更新）。"""
    with open(path, "rb") as f:
        head = f.read(44)
    if len(head) < 44 or head[:4] != b"RIFF":
        return 0.0
    channels, rate = struct.unpack("<HL", head[22:28])
    return (path.stat().st_size - 44) // (channels * 2) / rate


def raw_files(folder):
    try:
        return [f for f in sorted(Path(folder).iterdir()) if RAW.search(f.name)]
    except OSError:
        return []


def recoverable(folder):
    """有留下原始片段，而且沒有其他程式正在寫入（例如另一個視窗還在錄）。"""
    raw = raw_files(folder)
    lock = Path(folder) / "_recording.lock"
    return bool(raw) and not any(session.in_use(f) for f in raw + ([lock] if lock.exists() else []))


def _collect(folder, meta):
    """整理出各來源的片段（含長度，單位秒），讀不到內容的片段略過。"""
    known = {c["file"]: c for c in meta["clips"]}
    clips = []
    for f in raw_files(folder):
        c = known.get(f.name)
        track = c["track"] if c else RAW.search(f.name).group(1)
        length = media_length(f) if track == "screen" else _wav_length(f)
        if length > 0.05:
            clips.append({"track": track, "file": f.name, "start": c["start_ms"] / 1000 if c else 0.0, "len": length})
    return sorted(clips, key=lambda c: (c["track"], c["start"]))


def _audio(folder, clips, total, dst):
    """每個來源：片段之間補靜音接成一軌；再把各軌混在一起。"""
    inputs, graph, mixed = [], [], []
    fmt = f"aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=mono,asetpts=PTS-STARTPTS"
    for track in ("system", "mic"):
        mine = [c for c in clips if c["track"] == track]
        if not mine:
            continue
        labels, pos = [], 0.0
        for i, c in enumerate(mine):
            end = min(c["start"] + c["len"], mine[i + 1]["start"] if i + 1 < len(mine) else total)
            if end - c["start"] < 0.01:
                continue
            if c["start"] - pos > 0.01:
                lab = f"g{len(graph)}"
                graph.append(f"anullsrc=r={RATE}:cl=mono,atrim=duration={c['start'] - pos:.4f},{fmt}[{lab}]")
                labels.append(lab)
            lab = f"c{len(graph)}"
            n = len(inputs) // 4
            inputs += ["-ignore_length", "1", "-i", c["file"]]
            graph.append(f"[{n}:a]atrim=duration={end - c['start']:.4f},{fmt}[{lab}]")
            labels.append(lab)
            pos = end
        graph.append("".join(f"[{x}]" for x in labels) + f"concat=n={len(labels)}:v=0:a=1[{track}]")
        mixed.append(track)
    if len(mixed) == 2:
        graph.append("[system][mic]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95,apad[out]")
    else:
        graph.append(f"[{mixed[0]}]apad[out]")
    _run(inputs + ["-filter_complex", ";".join(graph), "-map", "[out]", "-t", f"{total:.3f}",
                   "-ac", "1", "-ar", RATE, "-c:a", "aac", "-b:a", "64k", dst.name], cwd=folder)


def _video(folder, clips, total, audio, dst):
    mine = [c for c in clips if c["track"] == "screen"]
    temps = []
    try:
        if len(mine) == 1 and mine[0]["start"] < 0.02:
            src = ["-i", mine[0]["file"]]
        else:
            size = _video_size(folder / mine[0]["file"])
            lines = ["ffconcat version 1.0"]
            for i, c in enumerate(mine):
                f = folder / c["file"]
                if i and size and _video_size(f) != size:     # 中途換了螢幕解析度：轉成一樣大才能接
                    w, h = size
                    norm = folder / f"_norm_{i:03d}.mkv"
                    temps.append(norm)
                    _run(["-i", f, "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                          "-g", "16", "-tune", "zerolatency", "-pix_fmt", "yuv420p", norm])
                    f = norm
                begin = 0.0 if i == 0 else c["start"]          # 開頭缺畫面時由第一格往前補
                slot = (mine[i + 1]["start"] if i + 1 < len(mine) else total) - begin
                if slot <= 0:
                    continue
                lines += [f"file '{f.name}'", f"outpoint {min(slot, c['len'] + 1):.4f}", f"duration {slot:.4f}"]
            lst = folder / "_concat.txt"
            lst.write_text("\n".join(lines) + "\n", encoding="utf-8")
            temps.append(lst)
            src = ["-f", "concat", "-safe", "0", "-i", lst.name]
        cmd = src + (["-i", audio.name, "-map", "0:v", "-map", "1:a"] if audio else [])
        _run(cmd + ["-c", "copy", "-t", f"{total:.3f}", "-movflags", "+faststart", dst.name], cwd=folder)
    finally:
        for t in temps:
            t.unlink(missing_ok=True)


def _swap_in(tmp, dst, expected, keep_old=False):
    got = media_length(tmp)
    if got < expected - TOLERANCE:
        raise RuntimeError(tr("合成後的 {dst} 只有 {time}，預期 {time2}。原始片段已保留。", dst=dst.name, time=clock(got * 1000), time2=clock(expected * 1000)))
    if keep_old and dst.exists():        # v1.5 以前的會議，成品和片段同時存在時分不出哪個完整，兩個都留
        dst.replace(dst.with_name(f"{dst.stem}{tr("_復原前")}{dst.suffix}"))
    tmp.replace(dst)


def build(folder, recovered=False):
    """合成成品。回傳 {'audio': Path|None, 'video': Path|None}。"""
    folder = Path(folder)
    meta = session.load(folder)
    clips = _collect(folder, meta)
    if not clips:
        raise RuntimeError(tr("沒有錄到任何可用的內容。"))
    reach = max(c["start"] + c["len"] for c in clips)
    total = (meta["duration_ms"] or 0) / 1000 or reach
    audio = video = None
    legacy = meta["source"] == "legacy"
    has = {c["track"] for c in clips}
    tmp_a, tmp_v = folder / "_tmp_audio.m4a", folder / "_tmp_video.mp4"
    try:
        if has & {"system", "mic"}:
            audio = folder / "audio.m4a"
            _audio(folder, clips, total, tmp_a)
            _swap_in(tmp_a, audio, total, legacy)
        if "screen" in has:
            video = folder / "video.mp4"
            _video(folder, clips, total, audio, tmp_v)
            last = max(c["start"] + c["len"] for c in clips if c["track"] == "screen")
            _swap_in(tmp_v, video, min(total, last), legacy)
    finally:
        for t in (tmp_a, tmp_v):
            t.unlink(missing_ok=True)

    def done(m):
        m["state"] = "recovered" if recovered else "done"
        m["duration_ms"] = session.ms(total)
        m["clips"] = [{"track": c["track"], "start_ms": session.ms(c["start"]), "len_ms": session.ms(c["len"])} for c in clips]
        m.pop("beat_ms", None)
        for g in m["gaps"]:
            if g["end_ms"] is None:
                g["end_ms"] = session.ms(total)
        if recovered:
            m["gaps"] += _missing(clips, total, meta)
    session.update(folder, done)
    # 成品確認無誤才刪原始片段
    for f in raw_files(folder) + sorted(folder.glob("_screen*.log")) + [folder / "_recording.lock"]:
        try:
            f.unlink()
        except OSError:
            pass
    return {"audio": audio, "video": video}


def _missing(clips, total, meta):
    """復原時找出缺失的區間：有來源比其他來源早結束，以及中斷之後的部分。"""
    out = []
    for track in sorted({c["track"] for c in clips}):
        end = max(c["start"] + c["len"] for c in clips if c["track"] == track)
        if total - end > TOLERANCE:
            out.append({"track": track, "start_ms": session.ms(end), "end_ms": session.ms(total),
                        "reason": tr("中斷前來不及寫入")})
    beat = meta.get("beat_ms") or 0
    at = session.ms(total)
    if beat - at > TOLERANCE * 1000:
        out.append({"track": "all", "start_ms": at, "end_ms": at, "wall_seconds": (beat - at) // 1000,
                    "reason": tr("中斷前來不及寫入")})
    out.append({"track": "all", "start_ms": at, "end_ms": at, "reason": tr("錄製異常中斷，之後的內容沒有錄到")})
    return out


def recover(folder):
    """復原沒有正常結束的錄製，回傳 build() 的結果。"""
    folder = Path(folder)
    if not recoverable(folder):
        raise RuntimeError(tr("這場會議沒有可復原的片段，或檔案正被其他程式使用中。"))
    return build(folder, recovered=session.load(folder)["state"] != "processing")


TRACK = {"system": tr("會議聲音"), "mic": tr("麥克風"), "screen": tr("畫面"), "all": tr("全部來源")}


def describe(meta):
    """把暫停、缺口寫成使用者看得懂的幾行文字；沒有異常時回傳空清單。"""
    lines = []
    for p in meta["pauses"]:
        sec = p.get("seconds")
        lines.append((p["at_ms"], tr("{time}　手動暫停", time=clock(p['at_ms'])) + (f" {clock(sec * 1000)}" if sec else tr("，之後沒有再繼續"))))
    for g in meta["gaps"]:
        span = clock(g["start_ms"])
        if g["end_ms"] and g["end_ms"] - g["start_ms"] >= 1000:
            span += tr(" ～ {time}", time=clock(g['end_ms']))
        sec = g.get("wall_seconds") or 0
        extra = tr("（約 {sec} 分鐘）", sec=sec // 60) if sec >= 60 else tr("（約 {sec} 秒）", sec=sec) if sec else ""
        lines.append((g["start_ms"], tr("{span}　{TRACK}沒有錄到：{reason}{extra}", span=span, TRACK=TRACK.get(g['track'], g['track']), reason=g['reason'], extra=extra)))
    return [t for _, t in sorted(lines, key=lambda x: x[0])]
