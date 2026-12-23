# 匯出可公開的 Community 原始碼：powershell -ExecutionPolicy Bypass -File tools\export_community.ps1 <全新資料夾>
# 只複製 tools\community_files.txt 列出、已經看過內容的檔案，不含版本庫歷史；接著逐檔確認可讀，再做公開前檢查。
# 只在本機產生資料夾，不會推送或發布任何東西。
#
# 刻意不用 Python 寫檔：有些公司的檔案加密軟體會把 Python 寫出的 .py 加密，自己看正常，別人拿到卻是亂碼。
param(
    [Parameter(Mandatory = $true)][string]$Dest,
    [string]$Python = ".\.venv\Scripts\python.exe",
    [string]$Words = ""                      # 選用：一行一個不可以公開的字詞
)
$ErrorActionPreference = 'Stop'
$Dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Dest)
if ($Words) { $Words = (Resolve-Path $Words).Path }
Set-Location (Split-Path $PSScriptRoot)
if ((Test-Path $Dest) -and (Get-ChildItem $Dest -Force)) { Write-Output "$Dest 不是空的，請指定全新的資料夾"; exit 2 }
$files = Get-Content tools\community_files.txt -Encoding UTF8 | Where-Object { $_.Trim() -and -not $_.StartsWith('#') } | ForEach-Object { $_.Trim() }
$missing = $files | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Leaf) }
if ($missing) { Write-Output "清單裡有、實際找不到：$($missing -join '、')"; exit 2 }

$utf8 = New-Object System.Text.UTF8Encoding($false, $true)       # 遇到不合法的位元組會丟出錯誤
$bad = @()
foreach ($f in $files) {
    $to = Join-Path $Dest $f
    New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null
    Copy-Item -LiteralPath $f $to
    if ($f -notmatch '\.(ico|png)$') {
        $bytes = [System.IO.File]::ReadAllBytes($to)
        try { $text = $utf8.GetString($bytes); if ($text.Contains([string][char]0)) { throw } } catch { $bad += $f }
    }
}
Write-Output "已匯出 $($files.Count) 個檔案到 $Dest"
if (Get-Command git -ErrorAction SilentlyContinue) {
    if (Test-Path .git) {
        [Console]::OutputEncoding = $utf8
        $extra = git -c core.quotepath=off ls-files -co --exclude-standard | Where-Object { $_ -notin $files }
        if ($extra) { Write-Output "沒有列入清單、因此沒有匯出：$($extra -join '、')" }
    }
}
if ($bad) { Write-Output "匯出的檔案不是一般文字，可能被加密軟體處理過，不可以公開：$($bad -join '、')"; exit 3 }
$opt = @(); if ($Words) { $opt = '--words', $Words }
& $Python -B tools\audit_release.py $Dest @opt
exit $LASTEXITCODE
