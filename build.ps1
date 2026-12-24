# 重新打包：在此資料夾執行  powershell -ExecutionPolicy Bypass -File build.ps1
# 產出：dist\交付錄_安裝程式.exe、dist\交付錄_隨身版.zip（名稱與程式檔名讀自 version.py）
# 上一版的成品會先移到 dist\archive\v<版本>，不會直接刪掉。
param(
    [string]$Python = ".\.venv\Scripts\python.exe",   # 也可以指定其他虛擬環境
    [string]$SmallModel = "models\small",               # 內建到隨身版的語音模型；找不到就不內建
    [string]$Edition = "",                              # 接在成品檔名後面
    [string[]]$ExtraArgs = @()                          # 額外的 PyInstaller 參數
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = $Python
$info = [IO.File]::ReadAllText("$PSScriptRoot\version.py", [Text.Encoding]::UTF8)
function Read-Info($pattern) { $m = [regex]::Match($info, "(?m)$pattern"); if (-not $m.Success) { throw "version.py 找不到 $pattern" }; $m.Groups[1].Value }
$version = Read-Info '^VERSION = "(.+?)"'
$exe = Read-Info '^EXE = "(.+?)"'
$name = (Read-Info '^NAME = mark\("(.+?)"\)') + $Edition
$setup = "dist\${name}_安裝程式.exe"
$port = "dist\${name}_隨身版"
$pzip = "$port.zip"

# 0) 保留上一版成品（同版本重新打包則直接取代）
$stamp = "dist\VERSION.txt"
$old = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { "previous" }
if ($old -ne $version) {
    foreach ($f in Get-ChildItem dist -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '_安裝程式\.exe$|_隨身版\.zip$|^SHA256SUMS\.txt$' }) {      # 改名前的成品也要收
        New-Item -ItemType Directory -Force "dist\archive\v$old" | Out-Null
        Move-Item $f.FullName "dist\archive\v$old\" -Force
    }
}

# 1) 主程式（資料夾形式）
& $py tools\make_icon.py
& $py -m PyInstaller --noconfirm --clean --windowed --name $exe `
    --icon assets\icon.ico --add-data "assets;assets" --add-data "CHANGELOG.md;." --add-data "locales;locales" `
    --collect-all ctranslate2 --collect-all onnxruntime --collect-all imageio_ffmpeg `
    --collect-data faster_whisper --collect-data opencc `
    --exclude-module pytest --exclude-module IPython --exclude-module av `
    @ExtraArgs --log-level WARN app.py
if ($LASTEXITCODE -ne 0) { throw "app build failed" }
# 授權條款與第三方元件的授權全文要跟著成品走
Copy-Item LICENSE "dist\$exe\LICENSE.txt"
Copy-Item THIRD_PARTY_NOTICES.md "dist\$exe\"
& $py tools\collect_licenses.py "dist\$exe\licenses"
if ($LASTEXITCODE -ne 0) { throw "collect licenses failed" }

# 2) 準備隨身版資料夾：程式＋portable.txt＋內建 small 模型
if (Test-Path $port) {
    # 有人直接在這裡錄過：搬走，不可刪除。錄音資料夾的名稱隨介面語言而不同，所以看程式以外的資料夾有沒有內容
    $own = Get-ChildItem $port -Directory | Where-Object { $_.Name -notin "_internal", "licenses", "data" }
    if ($own | Get-ChildItem) {
        $keep = "$port`_有錄音_$(Get-Date -Format yyyyMMdd_HHmmss)"
        Move-Item $port $keep
        Write-Warning "隨身版資料夾裡有錄音，已保留在 $keep"
    } else { Remove-Item $port -Recurse -Force }
}
Copy-Item "dist\$exe" $port -Recurse
Set-Content "$port\portable.txt" "有這個檔案就是隨身版：設定、模型、錄音都存在這個資料夾裡。" -Encoding utf8
Copy-Item tools\portable_readme.txt "$port\使用說明.txt"
foreach ($f in Get-ChildItem tools -Filter "portable_readme.*.txt" | Where-Object { $_.BaseName -match "\.(.+)$" }) {      # 每種語言一份
    Copy-Item $f.FullName "$port\README$($f.BaseName.Substring(15)).txt"
}
if (Test-Path "$SmallModel\model.bin") {
    New-Item -ItemType Directory -Force "$port\data\models" | Out-Null
    Copy-Item $SmallModel "$port\data\models\small" -Recurse
    Set-Content "$port\data\models\small\.complete" "" -Encoding ascii
} else { Write-Warning "找不到 $SmallModel，隨身版第一次轉逐字稿需要上網下載模型。要內建請先執行 tools\get_model.py small" }

# 3) 隨身版 zip 與安裝程式互不相依，同時進行
$zipJob = Start-Process $py -ArgumentList "tools\make_zip.py", $port, $pzip, "--root", "${name}_隨身版" -NoNewWindow -PassThru
$null = $zipJob.Handle      # 先取得 handle，結束後才讀得到 ExitCode
& $py tools\make_zip.py "dist\$exe" build\payload.zip
if ($LASTEXITCODE -ne 0) { throw "zip failed" }
& $py -m PyInstaller --noconfirm --clean --windowed --onefile --name "${exe}Setup" --icon assets\icon.ico `
    --add-data "build\payload.zip;." --add-data "locales;locales" --log-level WARN installer.py
if ($LASTEXITCODE -ne 0) { throw "installer build failed" }
Move-Item "dist\${exe}Setup.exe" $setup -Force
$zipJob.WaitForExit()
if ($zipJob.ExitCode -ne 0) { throw "portable zip failed" }

Set-Content $stamp $version -Encoding ascii
Get-Item $setup, $pzip | Select-Object Name, @{n='MB';e={[int]($_.Length/1MB)}}, @{n='SHA256';e={(Get-FileHash $_.FullName).Hash}} | Format-List
$sums = Get-Item $setup, $pzip | ForEach-Object { "$((Get-FileHash $_.FullName).Hash.ToLower()) *$($_.Name)`n" }
[IO.File]::WriteAllText("$PSScriptRoot\dist\SHA256SUMS.txt", -join $sums)      # 不含 BOM，sha256sum -c 才讀得懂
