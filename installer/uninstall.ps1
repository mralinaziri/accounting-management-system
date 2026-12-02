param([switch]$PurgeData)

$ErrorActionPreference = "SilentlyContinue"
$appName = "حساب‌درای شخصی"
$installDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$dataDir = Join-Path $env:LOCALAPPDATA "Hesabdar"

Get-Process Hesabdar -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 500

$desktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "$appName.lnk"
Remove-Item $desktopShortcut -Force

$startMenu = Join-Path ([Environment]::GetFolderPath("Programs")) $appName
Remove-Item $startMenu -Recurse -Force

Remove-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Hesabdar" -Recurse -Force

if ($PurgeData) {
    Remove-Item $dataDir -Recurse -Force
}

# حذف پوشه برنامه بعد از بسته شدن این اسکریپت
$cmd = 'timeout /t 2 >nul & rmdir /s /q "' + $installDir + '"'
Start-Process -FilePath cmd.exe -ArgumentList "/c", $cmd -WindowStyle Hidden

Write-Host "برنامه حذف شد. داده‌ها در مسیر زیر باقی ماند (مگر با -PurgeData):"
Write-Host $dataDir
