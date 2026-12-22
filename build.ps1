#requires -Version 7.0
<#
Use CPython 3.11.9 x64 on Windows, in a clean environment:
  python -m pip install -r .\windows_build\requirements.lock
  python -B .\scripts\prepare_core.py
  pwsh -NoProfile -File .\build.ps1 -OutputParent .\Windows重建
The output parent may already exist. The application, ZIP and MSI must be new.
The build prints the exact isolated temporary directory for subsequent inspection.
#>
[CmdletBinding()]
param(
    [string] $Python = 'python',
    [string] $OutputParent = ''
)
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw '需要在 Windows x64 环境构建。' }
$baseName = 'AI网络管理'
$versionLine = Select-String -LiteralPath (Join-Path $PSScriptRoot 'claude_net\__init__.py') -Pattern '^__version__ = "(\d+\.\d+\.\d+)"$'
if (@($versionLine).Count -ne 1) { throw '应用版本号无效。' }
$appVersion = $versionLine.Matches[0].Groups[1].Value
if (-not $OutputParent) { $OutputParent = Join-Path $PSScriptRoot "Windows-$appVersion" }
$OutputParent = [IO.Path]::GetFullPath($OutputParent, $PWD.Path)
$target = Join-Path $OutputParent $baseName
$assetName = "AI-Network-Manager-$appVersion-Windows-x64"
$archive = Join-Path $OutputParent "$assetName.zip"
$installer = Join-Path $OutputParent "$assetName.msi"
if (Test-Path -LiteralPath $target) { throw '目标目录已存在。请用 -OutputParent 指定一个新的输出位置。' }
if (Test-Path -LiteralPath $archive) { throw '发行压缩包已存在。请选择其他输出位置。' }
if (Test-Path -LiteralPath $installer) { throw '安装包已存在。请选择其他输出位置。' }
$pythonExe = (Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$work = (New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('AINetBuild-' + [guid]::NewGuid().ToString('N')))).FullName
Write-Host "构建临时目录 $work"
$envBackup = @{}
foreach ($key in 'PYTHONDONTWRITEBYTECODE','PYINSTALLER_CONFIG_DIR','AINET_BUILD','PYTHONHASHSEED') {
    $envBackup[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONHASHSEED = '1'
    $env:PYINSTALLER_CONFIG_DIR = $work
    $env:AINET_BUILD = $work
    & $pythonExe -B -c "import sys,struct; assert sys.version_info[:3] == (3,11,9) and struct.calcsize('P')==8, 'Use CPython 3.11.9 x64'"
    if ($LASTEXITCODE) { throw '请核对 Python 版本。' }
    & $pythonExe -B .\packaging_support.py $work
    if ($LASTEXITCODE) { throw '生成图标或版本资源失败。' }
    & $pythonExe -B -m PyInstaller --log-level WARN --workpath "$work\work" --distpath "$work\dist" ".\windows_build\$baseName.spec"
    if ($LASTEXITCODE) { throw 'PyInstaller 构建失败。' }
    $stage = Join-Path $work "dist\$baseName"
    $pe = (Get-Item -LiteralPath (Join-Path $stage "$baseName.exe")).VersionInfo
    if ($pe.FileVersion -cne $appVersion -or $pe.ProductVersion -cne $appVersion -or
        $pe.ProductName -cne 'AI 网络管理' -or $pe.FileDescription -cne 'AI 网络管理' -or
        $pe.OriginalFilename -cne "$baseName.exe" -or $pe.InternalName -cne $baseName) {
        throw '发行程序的名称与 Windows 版本资源不一致。'
    }
    & $pythonExe -B .\packaging_support.py finish $stage
    if ($LASTEXITCODE) { throw '打包许可或敏感文件检查失败。' }
    [IO.Directory]::CreateDirectory($OutputParent) | Out-Null
    if ((Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath $archive) -or (Test-Path -LiteralPath $installer)) {
        throw '构建过程中目标位置已被占用。'
    }
    Copy-Item -LiteralPath $stage -Destination $target -Recurse -ErrorAction Stop
    $files = Get-ChildItem -LiteralPath $stage -Recurse -File
    foreach ($file in $files) {
        $copy = Join-Path $target ([IO.Path]::GetRelativePath($stage, $file.FullName))
        if ((Get-FileHash -LiteralPath $copy).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
            throw '发行目录校验失败。'
        }
    }
    & $pythonExe -B .\packaging_support.py archive $target $archive
    if ($LASTEXITCODE) { throw '压缩包创建或逐文件核验失败。' }
    & $pythonExe -B .\windows_build\build_msi.py $target $installer
    if ($LASTEXITCODE) { throw 'MSI 安装包创建失败。' }
    Get-FileHash -LiteralPath (Join-Path $target "$baseName.exe"),(Join-Path $target 'core\mihomo.exe'),$archive,$installer | Format-List
} finally {
    Pop-Location
    foreach ($pair in $envBackup.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($pair.Key, $pair.Value, 'Process')
    }
}
