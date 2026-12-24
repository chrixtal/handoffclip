# 交付錄 HandoffClip — 開發備忘

- 使用者介面、訊息、註解一律用繁體中文。
- 執行：`.\.venv\Scripts\pythonw.exe app.py`；打包：`powershell -ExecutionPolicy Bypass -File build.ps1`。
- 安裝版自我檢查：`dist\HandoffClip\HandoffClip.exe --selftest <輸出檔>`（錄 3 秒→轉逐字稿→關鍵畫面→另存片段→剪輯）。
- `recordings/`、`models/`、`config.json`、`prompt.txt` 是使用者資料，**不可提交、不可修改**；測試請複製到暫存資料夾。
- 安裝版（frozen）設定與模型放 `%LOCALAPPDATA%\MeetingRecorder`，錄音預設放「文件\會議錄音」；開發版放在專案資料夾。
- 隨身版：exe 旁有 `portable.txt` 就是隨身版，設定與模型放 `data\`、錄音放 `錄音\`，`output_dir` 存相對路徑。`build.ps1` 第 4 步產生 `dist\交付錄_隨身版.zip`（內建 `models\small`）。
- 多語系：畫面文字直接寫繁體中文並用 `tr("…")` 包起來（變數用 `{名稱}`，不可用 f-string）；會存進檔案的固定值用 `mark("…")`，顯示時才 `tr()`；變數不可取名 `tr`。
  - 改完文字執行 `tools\translate.py update` 補進 `locales\*.json`，翻完跑 `check`。
  - `tests\test_i18n.py` 會用每種語言開過每個視窗，檢查漏翻與放不下的文字；新視窗要加進 `tests\i18n_windows.py`。
- 每次更版：
  1. 改 `version.py` 的 `VERSION`（標題列、關於、安裝程式都讀這裡）
  2. 更新 `CHANGELOG.md`，標題格式維持 `## vX.Y — 日期`：程式啟動時會讀這一段當作「本版更新內容」跳出；`locales\CHANGELOG.<語言>.md` 也各寫一段
  3. 在 Notion「會議錄音工具 開發紀錄」新增更版紀錄（含動機、做法、遇到的問題，供日後寫開發心得與行銷影片）
  4. 重新打包並跑 `--selftest`（結果要有 `changelog ok: vX.Y`）
- 公司的檔案加密軟體會把 venv python 寫出的 `.py` 加上 `%TSD-Header-###%` 加密；改程式碼用 Edit/Write 工具或 shell，不要用 Python 腳本寫 `.py`。
