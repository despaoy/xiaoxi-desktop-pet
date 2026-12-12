param(
    [string]$AppDir = (Join-Path $PSScriptRoot 'dist\XiaoXi'),
    [string]$Name = '小汐桌宠'
)
$ErrorActionPreference = 'Stop'
$exe = Join-Path ([IO.Path]::GetFullPath($AppDir)) 'XiaoXi.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw "找不到应用：$exe，请先构建。" }
$desktop = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $desktop ($Name + '.lnk')))
$shortcut.TargetPath = $exe
$shortcut.Arguments = '--home'
$shortcut.WorkingDirectory = (Split-Path $exe)
$shortcut.IconLocation = "$exe,0"
$shortcut.Description = '打开小汐桌宠和功能小屋'
$shortcut.Save()
$updateLink = $shell.CreateShortcut((Join-Path $desktop '更新小汐.lnk'))
$updateLink.TargetPath = (Get-Command powershell.exe).Source
$updateLink.Arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $PSScriptRoot 'update-desktop.ps1') + '" -Pull'
$updateLink.WorkingDirectory = $PSScriptRoot
$updateLink.IconLocation = "$exe,0"
$updateLink.Description = '将当前项目代码重新打包并更新小汐，保留个人数据'
$updateLink.Save()
$startupKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$existing = Get-ItemProperty -LiteralPath $startupKey -Name XiaoXi -ErrorAction SilentlyContinue
if ($existing) {
    Set-ItemProperty -LiteralPath $startupKey -Name XiaoXi -Value ('"' + $exe + '" --background')
}
Write-Host "桌面入口已创建：$Name、更新小汐"
