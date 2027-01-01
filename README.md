# 交付錄 HandoffClip

會議錄音與問題單工具（v1.8 以前叫「會議錄音工具 MeetingRecorder」）。

給需要到現場、需要把會議交代清楚的人用的 Windows 桌面程式。
錄下會議或操作畫面，在自己的電腦上轉成逐字稿，再把重點變成**別人看得懂的問題單和會議紀錄**。

| 取得方式 | 適合 |
|---|---|
| **[自行建置](#自行建置)** | 看得懂指令、想自己打包或修改的人。不用填表、不用帳號。 |
| **[下載官方 Windows 版](https://bugfree.com.tw/apps/handoffclip/)** | 想直接使用的人。填一份約 30 秒的問卷，送出後就能下載安裝版或免安裝隨身版。 |

## 可以做什麼

- **錄得穩**：電腦聲音、麥克風、螢幕任選；可暫停。裝置斷線、空間不足會提醒，程式意外中斷後重新開啟就能復原已錄好的部分。
- **不用讓機器人加入會議**：直接錄電腦播放的聲音，Zoom、Teams、Google Meet、LINE 都適用，也能偵測會議自動開始與停止。
- **一鍵標記**：會議中按 `Ctrl+Alt+M`，記住前 30 秒到後 15 秒（可調整），事後直接跳到那一段。
- **問題單**：從標記做出一張附畫面、節錄與重現步驟的問題單，輸出 HTML、Markdown 與 zip，對方不需要安裝本程式。畫面上的敏感資訊可以塗黑。
- **會議紀錄**：把標記整理成決議、待辦與問題，附原句和時間。不需要網路，也不經過 AI。
- **逐字稿與剪輯**：本機語音辨識（faster-whisper），先看各模型要多久再選，也能加入自己的模型；可縮放到 0.1 秒的波形、另存片段、關鍵畫面拼貼。
- **交給 AI 由你決定**：可以把逐字稿複製給 Claude 或 ChatGPT，由你自己貼上送出；開啟「僅本機模式」就完全不開外部網站。

## 自行建置

需要 Windows 10/11（64 位元）、[Python 3.12](https://www.python.org/downloads/)、約 3 GB 空間。只有第一次安裝套件與下載模型時需要網路。

在專案資料夾開啟 PowerShell，依序執行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints.txt
.\.venv\Scripts\python.exe tools\get_model.py small
```

直接執行：

```powershell
.\.venv\Scripts\pythonw.exe app.py
```

打包安裝版與免安裝隨身版（約 5～10 分鐘）：

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

| 產出 | 說明 |
|---|---|
| `dist\交付錄_安裝程式.exe` | 安裝版，不需要系統管理員權限。第一次轉逐字稿時下載語音模型。 |
| `dist\交付錄_隨身版.zip` | 解壓縮就能用，已內建 small 模型，可離線轉逐字稿。設定與錄音都存在同一個資料夾。 |

- **FFmpeg** 由 `imageio-ffmpeg` 套件提供，安裝套件時就會一起取得，不用另外下載。
- **語音模型** 由 `tools\get_model.py` 從 Hugging Face 下載到 `models\`。不先下載也能打包，只是隨身版不會內建模型。
- 自行打包的程式沒有數位簽章，第一次執行時 Windows 可能會提醒，按「其他資訊」→「仍要執行」。

### 確認建置結果

```powershell
.\.venv\Scripts\python.exe tools\run_tests.py
dist\HandoffClip\HandoffClip.exe --selftest 結果.txt
```

第一行跑自動化測試，不需要音訊裝置。第二行會用真實的喇叭與螢幕錄幾秒，檢查錄製、復原、逐字稿、剪輯與問題單，結果寫在 `結果.txt`。
加上 `device` 可以跑需要真實裝置的測試，執行時請讓電腦閒置。

## 介面語言

目前有繁體中文、English、简体中文、日本語，在「設定 → 介面語言」切換。要增加一種語言，只要多一個翻譯檔，不用改程式：

```powershell
.\.venv\Scripts\python.exe tools\translate.py new ko "한국어"    # 產生 locales\ko.json，列出所有要翻的句子
.\.venv\Scripts\python.exe tools\translate.py check              # 檢查有沒有漏翻、{欄位} 寫錯、多餘的句子
```

- 翻譯檔開頭可以指定字型、對應哪些 Windows 語言，以及語音辨識的語言（`speech`）。
- 還沒翻的句子會先顯示英文，所以可以分批翻。安裝版的使用者把翻譯檔放進 `%LOCALAPPDATA%\MeetingRecorder\locales`，重開程式就能試用。
- 選用：`locales\CHANGELOG.ko.md`（更新內容）、`tools\portable_readme.ko.txt`（隨身版說明）。
- 改程式時，畫面文字直接寫繁體中文並用 `tr("…")` 包起來，再執行 `tools\translate.py update`，各語言檔就會補上新的句子。

## 檔案放在哪裡

| 版本 | 錄音 | 設定與語音模型 |
|---|---|---|
| 安裝版 | 文件\會議錄音 | `%LOCALAPPDATA%\MeetingRecorder` |
| 隨身版 | 程式資料夾裡的「錄音」 | 程式資料夾裡的 `data` |
| 從原始碼執行 | 專案裡的 `recordings` | 專案資料夾 |

每場會議一個資料夾：`audio.m4a`、`video.mp4`（有錄螢幕時）、`transcript.txt`、`meeting.json`（標記、暫停與缺口的位置）、
`issues/`（問題單草稿），以及輸出的 `問題單/`、`會議紀錄/`、`keyframes/`。舊版的錄音可以直接開啟。

## 使用前請注意

- **錄音前請先告知並取得與會者同意。** 各地對錄音、錄影有不同法律規定，
  未經同意錄製他人對話可能違法。請自行確認並負責。
- **隱私：** 錄音與逐字稿都存在你的電腦，語音辨識在本機執行，程式沒有使用追蹤。
  只有你按「送到 Claude / ChatGPT」並同意後，內容才會複製到剪貼簿並開啟該網站，由你自己貼上送出。
- **影片不能遮蔽。** 問題單的圖片可以塗黑，節錄影片不行，所以圖片有遮蔽時預設不附影片。分享前請再看一次內容。
- **不提供任何保證：** 辨識結果可能有錯，重要內容請人工核對。見 [LICENSE](LICENSE) 的免責條款。

## 回報問題

請到 [Issues](https://github.com/chrixtal/handoffclip/issues) 說明版本、Windows 版本、操作步驟，以及預期和實際的結果。
**請不要附上真實會議的錄音、畫面或逐字稿**，可以用自己錄的測試內容重現。

## 原始碼導覽

| 檔案 | 用途 |
|---|---|
| `app.py` | 主視窗、設定、自動錄製 |
| `recorder.py`、`finalize.py` | 錄製（WASAPI loopback＋麥克風＋ffmpeg 錄螢幕）；合成成品與中斷復原 |
| `session.py`、`markers.py` | 會議資料夾與 `meeting.json`；標記 |
| `transcribe.py`、`keyframes.py` | 本機語音辨識；關鍵畫面 |
| `worker.py`、`pacer.py` | 在獨立行程轉逐字稿；排隊，開會或電腦忙碌時暫停 |
| `speech_models.py`、`model_ui.py` | 語音模型清單、預估時間、自訂模型；選擇模型的視窗 |
| `editor.py`、`marker_ui.py` | 檢視 / 剪輯視窗；標記清單 |
| `issue.py`、`issue_ui.py` | 問題單 |
| `notes.py`、`notes_ui.py`、`export_doc.py` | 會議紀錄；HTML / Markdown 輸出 |
| `i18n.py`、`locales/`、`tools/translate.py` | 多語系；各語言的翻譯檔；檢查與新增語言 |
| `meetwatch.py`、`monitor_ui.py`、`hotkey.py` | 偵測會議；錄製中的提醒；快速鍵 |
| `installer.py`、`build.ps1`、`tools/` | 安裝程式、打包、發行前檢查 |
| `tests/` | 自動化測試，內容都是合成的 |

更版紀錄見 [CHANGELOG.md](CHANGELOG.md)。

## 授權

Copyright (C) 2026 [chrixtal](https://github.com/chrixtal)

本程式是自由軟體，以 **[GNU Affero General Public License v3.0 或更新版本（AGPL-3.0-or-later）](LICENSE)** 授權。

白話說明（非法律意見，以 [LICENSE](LICENSE) 全文為準）：

- 你可以自由使用、研究、修改、散布本程式，包括商業用途。
- 如果你散布修改後的版本，或把它做成網路服務提供給他人使用，必須以同一授權（AGPL-3.0）公開你的完整原始碼，並保留原作者的版權聲明。
- 不得把本程式改成閉源後販售。

「交付錄」「HandoffClip」名稱與圖示不包含在授權內，請勿用來標示你修改後的版本使其被誤認為官方版本。

第三方元件（含隨安裝程式散布的 FFmpeg）的授權見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 貢獻

歡迎開 Issue 或 Pull Request，做法見 [CONTRIBUTING.md](CONTRIBUTING.md)。

送出 Pull Request 時要勾選同意[貢獻條款](CONTRIBUTING.md#貢獻條款)。重點是：著作權仍是你的；你的貢獻以 AGPL-3.0-or-later 公開，
並另外授權維護者用在其他版本，包括收費的 Business 版；已經公開的 Community 內容不會收回。
