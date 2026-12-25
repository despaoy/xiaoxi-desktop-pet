param([switch]$NoSandbox)
$ErrorActionPreference = 'Stop'
$petRoot = $PSScriptRoot
$petBundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\pythonw.exe'
$petPython = Join-Path $petRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $petPython -PathType Leaf)) { $petPython = $petBundled }
if (-not (Test-Path -LiteralPath $petPython -PathType Leaf)) {
    $petCommand = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if (-not $petCommand) { throw 'Python 3.12 with Tkinter is required. See README.md.' }
    $petPython = $petCommand.Source
}
$petArguments = '"' + (Join-Path $petRoot 'run.py') + '"'
if ($NoSandbox) { $petArguments += ' --webp-no-sandbox' }
$savedPath = $env:PYTHONPATH
try {
    $paths = @((Join-Path $petRoot '.runtime-live2d'), (Join-Path $petRoot '.runtime'))
    if ($savedPath) { $paths += $savedPath }
    $env:PYTHONPATH = $paths -join ';'
    Start-Process -FilePath $petPython -ArgumentList $petArguments -WorkingDirectory $petRoot -WindowStyle Hidden
} finally {
    $env:PYTHONPATH = $savedPath
}
