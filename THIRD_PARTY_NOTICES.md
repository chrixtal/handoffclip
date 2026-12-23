# 第三方元件聲明（Third-Party Notices）

本專案以 [AGPL-3.0-or-later](LICENSE) 授權。以下是本專案使用或隨安裝程式一起散布的第三方元件及其授權。
各元件的完整授權條文收在成品的 `licenses` 資料夾，由 `tools/collect_licenses.py` 在打包時產生，缺少任何一份就不會打包成功。

> 授權資訊依各套件發布的中繼資料（METADATA）整理，版本以 `requirements.txt` 為準。
> 若發現錯誤，歡迎開 Issue 指正。

## Python 套件

| 套件 | 授權 | 用途 |
|---|---|---|
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | MIT | 本機語音辨識 |
| [CTranslate2](https://github.com/OpenNMT/CTranslate2) | MIT | faster-whisper 的推論引擎 |
| [huggingface_hub](https://github.com/huggingface/huggingface_hub) | Apache-2.0 | 下載語音模型 |
| [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) | BSD-2-Clause | 提供 ffmpeg 執行檔（見下方） |
| [NumPy](https://numpy.org/) | BSD-3-Clause（含 0BSD、MIT、Zlib、CC0-1.0 的部分元件） | 波形與影像運算 |
| [opencc-python-reimplemented](https://github.com/yichen0831/opencc-python) | Apache-2.0 | 簡體轉繁體 |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) | Apache-2.0 | WASAPI loopback 錄音 |
| [pywin32](https://github.com/mhammond/pywin32) | PSF | Windows API（捷徑、資料夾等） |
| [Pillow](https://python-pillow.org/) | MIT-CMU（HPND） | 關鍵畫面拼貼 |

上列套件的間接相依（onnxruntime、tokenizers、protobuf、PyYAML、httpx2 等）為 MIT、BSD、Apache-2.0、PSF 等寬鬆授權；
tqdm 為 MPL-2.0 與 MIT。完整清單與版本見成品的 `licenses/清單.txt`。

**PyAV（`av`）不隨成品散布。** faster-whisper 會相依它，但它附帶 GPL 授權的 libx264、libx265；
本程式改用獨立的 `ffmpeg.exe` 解碼，所以打包時排除，只有開發環境會安裝到。

faster-whisper 內附的語音偵測模型 [Silero VAD](https://github.com/snakers4/silero-vad) 採 MIT 授權。
程式也包含 [Python](https://www.python.org/) 執行環境（PSF 授權）與 Tcl/Tk（BSD 類授權）。

## 打包工具

| 工具 | 授權 | 說明 |
|---|---|---|
| [PyInstaller](https://pyinstaller.org/) | GPL-2.0-or-later，附特殊例外條款 | 例外條款允許用它打包並散布任何程式（含商業程式），不要求被打包的程式採 GPL。 |

## FFmpeg（隨安裝程式散布的執行檔）

安裝程式內含由 imageio-ffmpeg 提供的 `ffmpeg` 執行檔，用於錄製螢幕、合成與剪輯影音。

- 版本：9.0.2，`essentials_build-www.gyan.dev`（Windows x86-64 靜態建置）
- 授權：此建置以 `--enable-gpl --enable-version3` 編譯，整體適用 **GPL-3.0-or-later**
  （內含 libx264、libx265 等 GPL 元件）。
- 取得原始碼與建置資訊：
  - FFmpeg 原始碼：<https://ffmpeg.org/download.html>
  - 建置來源（gyan.dev）：<https://www.gyan.dev/ffmpeg/builds/>
- 使用方式：本程式以**獨立行程**呼叫 `ffmpeg.exe`（命令列），並未將 FFmpeg 的程式碼連結進本專案，
  兩者各自適用自己的授權。AGPL-3.0 與 GPL-3.0 彼此相容。
- 本專案**未修改** FFmpeg。

FFmpeg 是 FFmpeg 開發團隊的商標。
本專案與 FFmpeg 開發團隊、gyan.dev 無隸屬或背書關係。

## 語音辨識模型

免安裝隨身版內建 `small` 模型；安裝版不含模型，第一次轉逐字稿時會從 Hugging Face 下載 faster-whisper 格式的 Whisper 模型
（base、small、medium、large-v3-turbo）。這些模型衍生自 OpenAI 的 [Whisper](https://github.com/openai/whisper)，
原始專案採 **MIT** 授權（全文見 `licenses/whisper.txt`）。模型檔不在本專案的原始碼內。

## 圖示與字型

程式圖示由 `tools/make_icon.py` 繪製，沒有使用外部素材。程式不附帶字型，畫面使用 Windows 內建的微軟正黑體。

## 對 AI 服務的說明

「送到 Claude 或 ChatGPT」功能只是把內容複製到剪貼簿，並用瀏覽器開啟 claude.ai 或 chatgpt.com，
由使用者自己貼上、自己的帳號送出。本專案不內建任何 AI 服務的金鑰，也不直接呼叫其 API，
與 Anthropic、OpenAI 無隸屬關係。
Claude、ChatGPT 為其各自所有人的商標。
