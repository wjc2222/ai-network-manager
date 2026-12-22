#requires -Version 7.0
[CmdletBinding()]
param(
    [string] $Python = 'python'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
# Resolve a relative interpreter path before changing the working directory.
$pythonExe = (Get-Command -Name $Python -CommandType Application | Select-Object -First 1).Source
$previousPlatform = $env:QT_QPA_PLATFORM
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    & $pythonExe -B -m unittest discover -v -s tests -p 'test_*.py'
    $pythonExit = $LASTEXITCODE

    & node --test tests/test_browser_extension.cjs
    $nodeExit = $LASTEXITCODE
    if ($pythonExit -ne 0 -or $nodeExit -ne 0) {
        throw "测试失败，Python 退出码 $pythonExit，Node.js 退出码 $nodeExit。"
    }
}
finally {
    $env:QT_QPA_PLATFORM = $previousPlatform
    Pop-Location
}
