# 會議錄音工具（MeetingRecorder）

Windows 桌面程式：錄下線上會議的聲音與麥克風（可選擇錄螢幕），剪輯後在本機轉成逐字稿，
再連同關鍵畫面一鍵送到 Claude 或 ChatGPT 製作會議記錄。

- **不用讓機器人加入會議**：直接錄電腦播放的聲音，Zoom、Teams、Google Meet、LINE 都適用。
- **會議開始自動錄、結束自動停**：偵測會議軟體使用麥克風。
- **錄音不離開電腦**：語音辨識在本機執行（faster-whisper）。
- **剪輯**：波形可縮放到 0.1 秒，剪掉多餘部分或另存其中一段。
- **關鍵畫面**：從錄影挑出畫面變化的時刻，拼成最多 10 張帶時間戳的圖，讓 AI 看得到誰在說話、簡報內容，又不會吃掉大量 token。

## 安裝（一般使用者）

執行 `會議錄音工具_安裝程式.exe`，不需要系統管理員權限。第一次轉逐字稿時會自動下載語音模型（需要網路）。

## 開發

需要 Windows 10/11、Python 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe app.py
```

打包安裝檔（產出 `dist\會議錄音工具_安裝程式.exe`）：

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

## 檔案結構

| 檔案 | 用途 |
|---|---|
| `app.py` | 主視窗、設定、自動錄製、送到 AI |
| `recorder.py` | 錄音（WASAPI loopback＋麥克風）與錄螢幕（ffmpeg gdigrab），合成 audio.m4a / video.mp4 |
| `transcribe.py` | 本機語音辨識（分段、進度、簡轉繁） |
| `editor.py` | 檢視 / 剪輯視窗、另存片段、直接修改 |
| `keyframes.py` | 關鍵畫面擷取與拼貼 |
| `meetwatch.py` | 偵測會議軟體是否在用麥克風 |
| `tooltip.py` | 滑鼠停留說明 |
| `winpaths.py` | Windows 特殊資料夾、捷徑 |
| `installer.py` | 安裝程式 |
| `tools/make_icon.py` | 產生程式圖示 |

每場會議一個資料夾：`audio.m4a`、`video.mp4`（有錄螢幕時）、`transcript.txt`、`keyframes/`。

更版紀錄見 [CHANGELOG.md](CHANGELOG.md)。

## 使用前請注意

- **錄音前請先告知並取得與會者同意。** 各地對錄音、錄影有不同法律規定，
  未經同意錄製他人對話可能違法。請自行確認並負責。
- **隱私：** 錄音與逐字稿都存在你的電腦。語音辨識在本機執行，不上傳。
  只有你按「送到 Claude / ChatGPT」時，內容才會複製到剪貼簿並開啟該網站，由你自己貼上送出。
- **不提供任何保證：** 辨識結果可能有錯，重要內容請人工核對。見 [LICENSE](LICENSE) 的免責條款。

## 授權

Copyright (C) 2026 [chrixtal](https://github.com/chrixtal)

本程式是自由軟體，以 **[GNU Affero General Public License v3.0 或更新版本（AGPL-3.0-or-later）](LICENSE)** 授權。

白話說明（非法律意見，以 [LICENSE](LICENSE) 全文為準）：

- 你可以自由使用、研究、修改、散布本程式，包括商業用途。
- 如果你散布修改後的版本，或把它做成網路服務提供給他人使用，必須以同一授權（AGPL-3.0）公開你的完整原始碼，並保留原作者的版權聲明。
- 不得把本程式改成閉源後販售。

「會議錄音工具」名稱與圖示不包含在授權內，請勿用來標示你修改後的版本使其被誤認為官方版本。

第三方元件（含隨安裝程式散布的 FFmpeg）的授權見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 貢獻

歡迎開 Issue 或 Pull Request。提交貢獻即表示你同意以 AGPL-3.0-or-later 授權你的貢獻，
並同意作者日後可能調整本專案的授權方式（例如提供另外的商業授權）。
