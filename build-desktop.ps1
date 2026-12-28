param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
if (-not $Python) {
    $candidates = @(
        (Join-Path $root '.venv\Scripts\python.exe'),
        (Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe')
    )
    $Python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $Python) { $Python = (Get-Command python -ErrorAction SilentlyContinue).Source }
}
if (-not $Python) { throw '找不到 Python；请使用 -Python 指定构建用解释器。' }
$tools = Join-Path $root '.build-tools'
foreach ($required in @('.build-tools\PyInstaller', '.runtime-live2d\PySide6', '.runtime\PIL',
                         '.runtime-live2d\PySide6\plugins\platforms\qwindows.dll',
                         '.runtime-live2d\PySide6\plugins\imageformats\qwebp.dll',
                         '.runtime-live2d\PySide6\plugins\imageformats\qsvg.dll',
                         'assets\character\idle-clean.webp')) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $required))) {
        throw "缺少构建资源：$required。请参阅 RESOURCES.md。"
    }
}
$savedPath = $env:PYTHONPATH
$savedUtf8 = $env:PYTHONUTF8
$savedExecutablePath = $env:PATH
$env:PATH = @((Split-Path $Python), (Join-Path $env:SystemRoot 'System32'), $env:SystemRoot) -join ';'
$env:PYTHONPATH = @($tools, (Join-Path $root '.runtime-live2d'), (Join-Path $root '.runtime')) -join ';'
$env:PYTHONUTF8 = '1'
function Assert-ProjectPath([string]$Path) {
    $absolute = [IO.Path]::GetFullPath($Path)
    $boundary = [IO.Path]::GetFullPath($root).TrimEnd('\') + '\'
    if (-not $absolute.StartsWith($boundary, [StringComparison]::OrdinalIgnoreCase)) {
        throw "构建路径不在项目目录内：$absolute"
    }
    return $absolute
}
Push-Location $root
try {
    $version = & $Python -c 'import sys; print(str(sys.version_info.major)+chr(46)+str(sys.version_info.minor))'
    if ($LASTEXITCODE -ne 0 -or $version -ne '3.12') {
        throw '当前本地运行库为 Python 3.12 构建，请用 -Python 指定 Python 3.12。'
    }
    $staging = Assert-ProjectPath (Join-Path $root 'build\package')
    $package = Assert-ProjectPath (Join-Path $staging 'XiaoXi')
    & $Python tools/release_safety.py $package
    if ($LASTEXITCODE -ne 0) { throw '构建暂存目录含个人数据或链接；请保留备份后选择干净目录。' }
    & $Python -m PyInstaller --noconfirm --clean --distpath $staging --workpath (Join-Path $root 'build\pyinstaller') XiaoXi.spec
    if ($LASTEXITCODE -ne 0) { throw "打包失败（exit $LASTEXITCODE），当前应用保持可用。" }
    $newHash = & $Python tools/release_safety.py $package --require-output --fingerprint
    if ($LASTEXITCODE -ne 0 -or $newHash -cnotmatch '^[0-9a-f]{64}$') { throw '新包发布检查失败，当前安装与个人数据保持原状。' }
    $target = Assert-ProjectPath (Join-Path $root 'dist\XiaoXi')
    $newExe = Join-Path $package 'XiaoXi.exe'
    if (-not (Test-Path -LiteralPath $newExe)) { throw '构建没有生成 XiaoXi.exe。' }
    $report = Join-Path $root 'build\runtime-check.json'
    # Never accept a stale report or an executable that silently ignores preflight.
    [IO.File]::WriteAllText($report, '')
    $check = Start-Process -FilePath $newExe -ArgumentList @('--check-runtime', ('"' + $report + '"')) -WindowStyle Hidden -PassThru
    if (-not $check.WaitForExit(20000)) { throw '新包运行库检查超时，当前应用保持可用。' }
    if ($check.ExitCode -ne 0) { throw ('新包运行库检查失败，请查看：' + $report) }
    $verified = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($verified.ok -ne $true -or $verified.platform -ne 'windows' -or -not $verified.animations.idle.frames) {
        throw "Native runtime verification failed: $report"
    }
    foreach ($folder in @((Join-Path $root 'dist'), (Join-Path $root 'dist\previous'))) {
        if ((Test-Path -LiteralPath $folder) -and ((Get-Item -LiteralPath $folder -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw '安装目录或备份目录为链接，已停止替换。'
        }
    }
    Start-Process -FilePath $newExe -ArgumentList '--quit' -WindowStyle Hidden -Wait
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    $oldExe = Join-Path $target 'XiaoXi.exe'
    do {
        $running = @(Get-Process -Name XiaoXi -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $oldExe })
        if ($running.Count -eq 0) { break }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($running.Count -gt 0) { throw '小汐尚未退出，请从托盘退出后再次更新。新包已保留在 build\package。' }
    New-Item -ItemType Directory -Force -Path (Join-Path $root 'dist') | Out-Null
    $backup = $null
    if (Test-Path -LiteralPath $target) {
        $backup = Assert-ProjectPath (Join-Path $root ('dist\previous\XiaoXi-' + (Get-Date -Format 'yyyyMMdd-HHmmss')))
        New-Item -ItemType Directory -Force -Path (Split-Path $backup) | Out-Null
        Move-Item -LiteralPath $target -Destination $backup
    }
    try { Move-Item -LiteralPath $package -Destination $target }
    catch {
        if ($backup -and -not (Test-Path -LiteralPath $target)) { Move-Item -LiteralPath $backup -Destination $target }
        throw
    }
    # Trust the staged package, never a directory first seen after users could edit it.
    try {
        $receipt = Join-Path $root 'dist\.managed-install.json'
        $stamp = $null
        if (Test-Path -LiteralPath $receipt) {
            if ((Get-Item -LiteralPath $receipt -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw '安装清单为链接'
            }
            $stamp = Get-Content -LiteralPath $receipt -Raw | ConvertFrom-Json
        }
        $next = @{installed=$newHash}
        if ($backup -and $stamp.installed -is [string] -and $stamp.installed -cmatch '^[0-9a-f]{64}$') {
            $hash = & $Python tools/release_safety.py $backup --fingerprint
            if ($LASTEXITCODE -eq 0 -and $hash -ceq $stamp.installed) {
                $next.name = Split-Path $backup -Leaf
                $next.hash = $hash
            }
        }
        $next | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
        if ($next.name -and $stamp.name -is [string] -and $stamp.name -cmatch '^XiaoXi-[0-9]{8}-[0-9]{6}$') {
            $prior = Assert-ProjectPath (Join-Path (Split-Path $backup) $stamp.name)
            if ($prior -ne $backup -and (Test-Path -LiteralPath $prior -PathType Container)) {
                $check = & $Python tools/release_safety.py $prior --fingerprint
                if ($LASTEXITCODE -eq 0 -and $check -ceq $stamp.hash) {
                    Add-Type -AssemblyName Microsoft.VisualBasic
                    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($prior, 'OnlyErrorDialogs', 'SendToRecycleBin')
                }
            }
        }
    } catch { Write-Warning "备份轮换已跳过：$_" }
    Write-Host "构建完成：$target\XiaoXi.exe"
    Write-Host '个人记录存放于 %LOCALAPPDATA%\XiaoXi\data，更新应用不会覆盖记录。'
} finally {
    Pop-Location
    $env:PYTHONPATH = $savedPath
    $env:PYTHONUTF8 = $savedUtf8
    $env:PATH = $savedExecutablePath
}
