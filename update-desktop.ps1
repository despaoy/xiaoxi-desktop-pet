param([switch]$Pull, [switch]$Auto, [switch]$NoLaunch, [string]$Python = '')
$ErrorActionPreference = 'Stop'
$previousPrompt = $env:GIT_TERMINAL_PROMPT
$locked = $false
$mutex = $null
$log = $null
$pending = $null

function Get-XiaoXiProxyOption([string]$RemoteUrl) {
    # Never override an explicit Git setting, environment proxy or bypass list.
    if ($env:HTTPS_PROXY -or $env:ALL_PROXY -or $env:NO_PROXY) { return }
    $null = & git config --get-urlmatch http.proxy $RemoteUrl
    if ($LASTEXITCODE -eq 0) { return }
    $null = & git config --get remote.origin.proxy
    if ($LASTEXITCODE -eq 0) { return }
    $uri = [uri]$RemoteUrl
    $systemProxy = [System.Net.WebRequest]::GetSystemWebProxy()
    if ($null -eq $systemProxy -or $systemProxy.IsBypassed($uri)) { return }
    $proxy = $systemProxy.GetProxy($uri)
    if ($proxy -and $proxy -ne $uri -and $proxy.Scheme -in @('http','https') -and -not $proxy.UserInfo) {
        return "http.proxy=$($proxy.GetLeftPart([System.UriPartial]::Authority))"
    }
}

Push-Location $PSScriptRoot
try {
    if ($Auto -or $Pull) {
        $mutex = New-Object Threading.Mutex($false, 'Local\XiaoXiGitUpdate')
        try { $locked = $mutex.WaitOne(0) }
        catch [System.Threading.AbandonedMutexException] { $locked = $true }
        if (-not $locked) { return }
        $env:GIT_TERMINAL_PROMPT = '0'
        $logDir = Join-Path $env:LOCALAPPDATA 'XiaoXi'
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        $log = Join-Path $logDir 'update.log'
        $branch = & git branch --show-current
        if ($branch -ne 'main') { throw '自动更新仅跟踪 main。' }
        $remote = & git remote get-url origin
        if ($remote -notmatch '^https://github\.com/despaoy/xiaoxi-desktop-pet(?:\.git)?/?$') { throw 'GitHub 来源与项目不符。' }
        $options = @('-c','credential.interactive=never', '-c','http.lowSpeedLimit=128', '-c','http.lowSpeedTime=30')
        $proxyOption = Get-XiaoXiProxyOption $remote
        if ($proxyOption) { $options += @('-c', $proxyOption) }
        & git @options fetch --quiet origin 'refs/heads/main:refs/remotes/origin/main'
        if ($LASTEXITCODE -ne 0) { throw 'GitHub 检查失败，将在下次启动重试。' }
        $latest = & git rev-parse --verify 'refs/remotes/origin/main^{commit}'
        if ($LASTEXITCODE -ne 0) { throw '无法确定远端版本。' }
        $pending = Join-Path (& git rev-parse --absolute-git-dir) 'xiaoxi-install-pending'
        & git merge-base --is-ancestor $latest HEAD
        if ($LASTEXITCODE -eq 0 -and -not (Test-Path $pending)) {
            "暂无需更新 $(Get-Date) $latest" | Set-Content -LiteralPath $log -Encoding UTF8
            return
        }
        $dirty = & git status --porcelain
        if ($LASTEXITCODE -ne 0) { throw '无法读取 Git 项目状态。' }
        if ($dirty) { throw '项目有尚未提交的修改；请先保存代码版本，或不带 -Pull 直接打包本地修改。' }
        & git merge-base --is-ancestor HEAD $latest
        if ($LASTEXITCODE -ne 0) { throw '本地与远端历史已分叉，保留当前版本。' }
        $latest | Set-Content -LiteralPath $pending -Encoding ASCII
        & git merge --ff-only $latest
        if ($LASTEXITCODE -ne 0) { throw '本地和远端都有修改，请先完成代码合并，再点击更新小汐。' }
    }
    & (Join-Path $PSScriptRoot 'build-desktop.ps1') -Python $Python
    & (Join-Path $PSScriptRoot 'install-desktop.ps1')
    if (-not $NoLaunch) {
        $appDir = Join-Path $PSScriptRoot 'dist\XiaoXi'
        $process = Start-Process -FilePath (Join-Path $appDir 'XiaoXi.exe') -WorkingDirectory $appDir -PassThru
        if ($process.WaitForExit(3000)) {
            throw "新版本启动后提前退出，退出码 $($process.ExitCode)。请检查应用日志。"
        }
    }
    if ($pending -and (Test-Path $pending)) { Remove-Item -LiteralPath $pending }
    if ($log) { "更新完成 $(Get-Date) $latest" | Set-Content -LiteralPath $log -Encoding UTF8 }
    Write-Host '小汐更新完成。'
} catch {
    Write-Host ('更新未完成：' + $_.Exception.Message) -ForegroundColor Red
    if ($log) { $_.Exception.Message | Set-Content -LiteralPath $log -Encoding UTF8 }
    if (-not $Auto) { Read-Host '按回车关闭' }
    exit 1
} finally {
    $env:GIT_TERMINAL_PROMPT = $previousPrompt
    if ($locked) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
    Pop-Location
}
