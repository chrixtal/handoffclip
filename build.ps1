# 重新打包安裝檔：在此資料夾執行  powershell -ExecutionPolicy Bypass -File build.ps1
# 產出：dist\會議錄音工具_安裝程式.exe
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"

# 1) 主程式（資料夾形式）
& $py tools\make_icon.py
& $py -m PyInstaller --noconfirm --clean --windowed --name MeetingRecorder `
    --icon assets\icon.ico --add-data "assets;assets" --add-data "CHANGELOG.md;." `
    --collect-all ctranslate2 --collect-all onnxruntime --collect-all imageio_ffmpeg `
    --collect-data faster_whisper --collect-data opencc `
    --exclude-module pytest --exclude-module IPython `
    --log-level WARN app.py
if ($LASTEXITCODE -ne 0) { throw "app build failed" }

# 2) 壓成 payload.zip
$zip = "build\payload.zip"
if (Test-Path $zip) { Remove-Item $zip }
& $py -c "import shutil; shutil.make_archive(r'build\payload', 'zip', r'dist\MeetingRecorder')"
if ($LASTEXITCODE -ne 0) { throw "zip failed" }

# 3) 安裝程式（單一 exe，內含 payload.zip）
& $py -m PyInstaller --noconfirm --clean --windowed --onefile --name MeetingRecorderSetup --icon assets\icon.ico `
    --add-data "build\payload.zip;." --log-level WARN installer.py
if ($LASTEXITCODE -ne 0) { throw "installer build failed" }

Copy-Item dist\MeetingRecorderSetup.exe "dist\會議錄音工具_安裝程式.exe" -Force
Remove-Item dist\MeetingRecorderSetup.exe
Get-Item "dist\會議錄音工具_安裝程式.exe" | Select-Object Name, @{n='MB';e={[int]($_.Length/1MB)}}

# 4) 隨身版：程式資料夾＋portable.txt＋內建 small 模型，壓成 zip
$port = "dist\會議錄音工具_隨身版"
if (Test-Path $port) { Remove-Item $port -Recurse -Force }
Copy-Item dist\MeetingRecorder $port -Recurse
Set-Content "$port\portable.txt" "有這個檔案就是隨身版：設定、模型、錄音都存在這個資料夾裡。" -Encoding utf8
Copy-Item tools\portable_readme.txt "$port\使用說明.txt"
if (Test-Path models\small\model.bin) {
    New-Item -ItemType Directory -Force "$port\data\models" | Out-Null
    Copy-Item models\small "$port\data\models\small" -Recurse
    Set-Content "$port\data\models\small\.complete" "" -Encoding ascii
} else { Write-Warning "找不到 models\small，隨身版第一次轉逐字稿需要上網下載模型" }
$pzip = "dist\會議錄音工具_隨身版.zip"
if (Test-Path $pzip) { Remove-Item $pzip }
& $py -c "import shutil; shutil.make_archive(r'dist\會議錄音工具_隨身版', 'zip', r'dist', '會議錄音工具_隨身版')"
if ($LASTEXITCODE -ne 0) { throw "portable zip failed" }
Get-Item $pzip | Select-Object Name, @{n='MB';e={[int]($_.Length/1MB)}}
