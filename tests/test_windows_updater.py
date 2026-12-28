"""Offline contract tests for the Windows updater. No network or real installation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which('powershell.exe') or shutil.which('pwsh')
FAKE = r"""
$ErrorActionPreference = 'Stop'
$env:LOCALAPPDATA = $PSScriptRoot
$env:HTTPS_PROXY = 'http://127.0.0.1:1'
$env:GIT_TERMINAL_PROMPT = 'test'
$global:steps = [Collections.Generic.List[string]]::new()
$scenario = $env:XIAOXI_TEST_CASE
if ($scenario -in @('retry', 'retry-diverged')) {
    'pending' | Set-Content (Join-Path $PSScriptRoot 'xiaoxi-install-pending')
}
function git {
    $global:LASTEXITCODE = 0
    $global:steps.Add(($args -join ' '))
    switch ($args[0]) {
        'branch' {if ($scenario -eq 'branch') {'development'} else {'main'}}
        'remote' {if ($scenario -eq 'wrong') {'https://example.org/other'} else {'https://github.com/despaoy/xiaoxi-desktop-pet.git'}}
        '-c' {if ($scenario -eq 'offline') {$global:LASTEXITCODE = 1}}
        'rev-parse' {if ($args[1] -eq '--absolute-git-dir') {$PSScriptRoot} else {'1'*40}}
        'merge-base' {if (($args[2] -ne 'HEAD' -and $scenario -notin @('current', 'retry', 'retry-diverged')) -or ($scenario -in @('diverged', 'retry-diverged') -and $args[2] -eq 'HEAD')) {$global:LASTEXITCODE = 1}}
        'status' {if ($scenario -eq 'dirty') {' M edited.py'}}
        'merge' {if ($args[1] -ne '--ff-only') {throw 'unsafe merge'}}
        default {throw "unexpected command $args"}
    }
}
function Start-Process {
    param($FilePath, $WorkingDirectory, [switch]$PassThru)
    $global:steps.Add('launch')
    if ($scenario -eq 'launch-error') {throw 'launch error'}
    $fake = [PSCustomObject]@{ExitCode=11}
    $fake | Add-Member ScriptMethod WaitForExit {param($ms) $global:steps.Add("wait $ms"); return $env:XIAOXI_TEST_CASE -eq 'launch-exit'}
    return $fake
}
& (Join-Path $PSScriptRoot 'update-desktop.ps1') -Auto -NoLaunch:($scenario -notlike 'launch-*')
[ordered]@{steps=$global:steps;prompt=$env:GIT_TERMINAL_PROMPT} | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $PSScriptRoot 'steps.json')
"""


@unittest.skipUnless(os.name == 'nt' and SHELL, 'Windows PowerShell integration')
class UpdaterTests(unittest.TestCase):
    def simulate(self, scenario):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            script = (ROOT / 'update-desktop.ps1').read_text(encoding='utf-8-sig')
            # Isolate even the named mutex from an actual running updater.
            script = script.replace('XiaoXiGitUpdate', 'XiaoXiTest' + repo.name)
            (repo / 'update-desktop.ps1').write_text(script, encoding='utf-8-sig')
            (repo / 'simulate.ps1').write_text(FAKE, encoding='utf-8-sig')
            for name in ['build-desktop', 'install-desktop']:
                (repo / (name + '.ps1')).write_text(
                    f"param([string]$Python)\n$global:steps.Add('{name}')\n"
                    "if ($env:XIAOXI_TEST_CASE -eq 'failed') {throw 'build failed'}\n", encoding='utf-8-sig')
            result = subprocess.run(
                [SHELL, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                 '-File', str(repo / 'simulate.ps1')], cwd=repo,
                env={**os.environ, 'XIAOXI_TEST_CASE': scenario},
                capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertTrue((repo / 'steps.json').exists(), result.stderr)
            info = json.loads((repo / 'steps.json').read_text(encoding='utf-8-sig'))
            self.assertEqual(info['prompt'], 'test')
            log = (repo / 'XiaoXi/update.log').read_text(encoding='utf-8-sig')
            self.assertEqual((repo / 'xiaoxi-install-pending').exists(),
                             scenario in {'retry-diverged', 'failed', 'launch-error', 'launch-exit'})
            return info['steps'], log

    def test_guardrails(self):
        for scenario, notice in [('wrong','来源'),('branch','main'),('offline','检查失败'),
                                 ('dirty','尚未提交'),('diverged','分叉'),('current','暂无需更新')]:
            with self.subTest(scenario=scenario):
                steps, log = self.simulate(scenario)
                self.assertIn(notice, log)
                self.assertNotIn('build-desktop', steps)
                self.assertFalse(any(step.startswith('merge ') for step in steps))
                if scenario in ('wrong','branch'):
                    self.assertFalse(any('fetch' in step for step in steps))

    def test_fast_forward_and_local_install_only(self):
        steps, log = self.simulate('advance')
        self.assertIn('更新完成', log)
        self.assertEqual(steps[-2:], ['build-desktop', 'install-desktop'])
        self.assertTrue(any(step.startswith('merge --ff-only ') for step in steps))
        self.assertFalse(any('http.proxy=' in step for step in steps))

    def test_confirm_launch_before_success(self):
        for case, text in [('launch-error', 'launch error'), ('launch-exit', '提前退出'),
                           ('launch-success', '更新完成')]:
            with self.subTest(case=case):
                steps, log = self.simulate(case)
                self.assertIn('launch', steps)
                self.assertIn(text, log)
                if case != 'launch-error':
                    self.assertIn('wait 3000', steps)

    def test_pending_install(self):
        steps, log = self.simulate('failed')
        self.assertIn('build failed', log)
        self.assertNotIn('install-desktop', steps)
        steps, log = self.simulate('retry-diverged')
        self.assertIn('分叉', log)
        self.assertNotIn('build-desktop', steps)
        steps, log = self.simulate('retry')
        self.assertIn('更新完成', log)
        self.assertEqual(steps[-2:], ['build-desktop', 'install-desktop'])
