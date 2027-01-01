"""雲端輔助（opt-in，預設關閉）：會後英文文法建議＋發言翻譯文字版。

設計原則：
- 預設完全關閉；使用者在設定明確開啟、填自己的 API key 後才會連網。
- 「僅本機模式」開啟時一律拒絕（由呼叫端檢查，這裡也再擋一次）。
- API key 只從使用者設定或環境變數讀取，不寫死、不寫進 log、不回傳給 UI 明文顯示。
- 只送使用者按下按鈕當下選定的文字（逐字稿英文句／輸入框中文），不送錄音檔。
- 供應商採 OpenAI 相容 Chat Completions 介面，base_url / model 由使用者決定，
  可換 Groq、OpenRouter、自架相容服務等。
"""
import json
import os
import re
import urllib.error
import urllib.request

ENV_KEY = "HANDOFFCLIP_AI_API_KEY"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"          # 只是預填值，實際供應商/模型由使用者決定
MAX_GRAMMAR_CHARS = 12000              # 單次送出的英文句總長上限，避免意外大額費用
TIMEOUT = 60


class CloudDisabled(RuntimeError):
    """雲端輔助未開啟或被僅本機模式擋下。"""


class CloudError(RuntimeError):
    """雲端呼叫失敗（訊息不含 API key）。"""


def settings(cfg):
    """從 app 設定 dict 取雲端設定；缺欄位一律視為關閉。"""
    return {
        "enabled": bool(cfg.get("cloud_enabled", False)),
        "base_url": (cfg.get("cloud_base_url") or DEFAULT_BASE_URL).rstrip("/"),
        "model": cfg.get("cloud_model") or DEFAULT_MODEL,
        "api_key": os.environ.get(ENV_KEY) or cfg.get("cloud_api_key") or "",
    }


def require_enabled(cfg, local_only=False):
    s = settings(cfg)
    if local_only:
        raise CloudDisabled("目前是僅本機模式，雲端輔助不會連網。請先取消「僅本機模式」。")
    if not s["enabled"]:
        raise CloudDisabled("雲端輔助尚未開啟。請到「設定 → 雲端輔助設定」開啟並填入自己的 API key。")
    if not s["api_key"]:
        raise CloudDisabled("尚未填入 API key。請到「設定 → 雲端輔助設定」填入，或設定環境變數 " + ENV_KEY + "。")
    return s


def _chat(s, system, user, transport=None):
    """呼叫 OpenAI 相容 /chat/completions，回傳助理文字。transport 可注入供測試。"""
    payload = {"model": s["model"], "temperature": 0.2,
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": user}]}
    if transport is not None:
        return transport(s, payload)
    req = urllib.request.Request(
        s["base_url"] + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + s["api_key"]},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise CloudError(f"雲端服務回應 HTTP {e.code}，請檢查 API key、模型名稱與額度。") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise CloudError(f"連不上雲端服務（{type(e).__name__}），請檢查網路與 base_url。") from None
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise CloudError("雲端服務回應格式不符預期（非 OpenAI 相容格式？）。") from None


# ---------- A. 會後英文文法建議 ----------

_EN_WORD = re.compile(r"[A-Za-z][A-Za-z']*")


def english_lines(transcript_text):
    """從逐字稿擷取以英文為主的句子（目前逐字稿未分我/對方，見模組說明）。

    回傳 [(時間戳字串或 '', 句子)]。判準：英文單字 >= 3 且英文單字數 > 中文字數。
    """
    out = []
    for raw in transcript_text.splitlines():
        m = re.match(r"^\[(\d+:\d+:\d+)\]\s*(.*)$", raw.strip())
        stamp, text = (m.group(1), m.group(2)) if m else ("", raw.strip())
        if not text:
            continue
        en = len(_EN_WORD.findall(text))
        zh = len(re.findall(r"[一-鿿]", text))
        if en >= 3 and en > zh:
            out.append((stamp, text))
    return out


GRAMMAR_SYSTEM = (
    "你是英文文法教練。使用者是台灣 PM，以下句子來自會議逐字稿（語音辨識產生，"
    "可能有辨識錯誤、同音字誤判）。只挑真正有文法或用字問題的句子，"
    "辨識錯誤造成的假問題請標示「疑似辨識錯誤」不要硬改。"
    "輸出繁體中文 Markdown 表格，欄位：時間｜原句｜修正｜說明。"
    "沒有問題就只回「未發現明顯文法問題」。不要編造逐字稿沒有的句子。"
)


def grammar_advice(cfg, transcript_text, local_only=False, transport=None):
    """回傳 Markdown 文法建議。沒有英文句時不連網、直接說明。"""
    lines = english_lines(transcript_text)
    if not lines:
        return ("# 英文文法建議\n\n這場逐字稿沒有擷取到以英文為主的句子，未送出雲端。\n"
                "（目前逐字稿尚未分「我／對方」，擷取的是全場英文句。）\n")
    s = require_enabled(cfg, local_only)
    body, used = [], 0
    for stamp, text in lines:
        line = f"[{stamp}] {text}" if stamp else text
        if used + len(line) > MAX_GRAMMAR_CHARS:
            body.append("（以下句子因長度上限未送出，可分段再跑）")
            break
        body.append(line)
        used += len(line)
    answer = _chat(s, GRAMMAR_SYSTEM, "\n".join(body), transport)
    return ("# 英文文法建議（雲端 AI 產生，僅供參考）\n\n"
            "> 逐字稿由語音辨識產生，辨識錯誤可能被誤判為文法問題；"
            "目前逐字稿尚未分「我／對方」，以下涵蓋全場英文句。\n\n" + answer + "\n")


# ---------- B. 發言翻譯文字版 ----------

TRANSLATE_SYSTEM = (
    "把使用者輸入的繁體中文翻成自然、禮貌、適合會議口說的英文。"
    "只輸出英文稿本身，不要解釋、不要加引號。專有名詞保留原文。"
)


def translate_speech(cfg, zh_text, local_only=False, transport=None):
    zh_text = (zh_text or "").strip()
    if not zh_text:
        raise CloudError("請先輸入要講的中文。")
    s = require_enabled(cfg, local_only)
    return _chat(s, TRANSLATE_SYSTEM, zh_text, transport)
