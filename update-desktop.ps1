param([switch]$Pull, [switch]$Auto, [switch]$NoLaunch, [string]$Python = '')
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if ($Auto -or $Pull) {
        $mutex = New-Object Threading.Mutex($false, 'Local\XiaoXiGitUpdate')
        if (-not $mutex.WaitOne(0)) { return }
        $locked = $true
        $env:GIT_TERMINAL_PROMPT = '0'
        $log = Join-Path $env:LOCALAPPDATA 'XiaoXi/update.log'
        $branch = & git branch --show-current
        if ($branch -ne 'main') { throw '自动更新仅跟踪 main。' }
        $remote = & git remote get-url origin
        if ($remote -notmatch '^https://github\.com/despaoy/xiaoxi-desktop-pet(?:\.git)?/?$') { throw 'GitHub 来源与项目不符。' }
        & git -c credential.interactive=never fetch --quiet origin main
        if ($LASTEXITCODE -ne 0) { throw 'GitHub 检查失败，将在下次启动重试。' }
        $latest = & git rev-parse FETCH_HEAD
        if ($LASTEXITCODE -ne 0) { throw '无法确定远端版本。' }
        $pending = Join-Path (& git rev-parse --absolute-git-dir) 'xiaoxi-install-pending'
        & git merge-base --is-ancestor $latest HEAD
        if ($LASTEXITCODE -eq 0 -and -not (Test-Path $pending)) {
            "暂无需更新 $(Get-Date) $latest" | Set-Content $log
            return
        }
        $dirty = & git status --porcelain
        if ($LASTEXITCODE -ne 0) { throw '无法读取 Git 项目状态。' }
        if ($dirty) { throw '项目有尚未提交的修改；请先保存代码版本，或不带 -Pull 直接打包本地修改。' }
        & git merge-base --is-ancestor HEAD $latest
        if ($LASTEXITCODE -ne 0 -and -not (Test-Path $pending)) { throw '本地与远端历史已分叉，保留当前版本。' }
        $latest | Set-Content $pending
        & git merge --ff-only $latest
        if ($LASTEXITCODE -ne 0) { throw '本地和远端都有修改，请先完成代码合并，再点击更新小汐。' }
    }
    & (Join-Path $PSScriptRoot 'build-desktop.ps1') -Python $Python
    & (Join-Path $PSScriptRoot 'install-desktop.ps1')
    if ($pending -and (Test-Path $pending)) { Remove-Item -LiteralPath $pending }
    if ($log) { "更新完成 $(Get-Date) $latest" | Set-Content $log }
    if (-not $NoLaunch) {
        Start-Process -FilePath (Join-Path $PSScriptRoot 'dist\XiaoXi\XiaoXi.exe') -ArgumentList '--home'
    }
    Write-Host '小汐更新完成。'
} catch {
    Write-Host ('更新未完成：' + $_.Exception.Message) -ForegroundColor Red
    if ($log) { $_.Exception.Message | Set-Content $log }
    if (-not $Auto) { Read-Host '按回车关闭' }
    exit 1
} finally { if ($locked) { $mutex.ReleaseMutex() }; if ($mutex) { $mutex.Dispose() }; Pop-Location }
