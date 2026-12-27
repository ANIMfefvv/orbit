# Orbit 轨道 v0.1.5 · Windows 一键打包脚本
# 用法（在 v0.1.5 目录下，PowerShell 7+）：
#   pwsh -File build\build_windows.ps1            # 生成 onedir + 安装包
#   pwsh -File build\build_windows.ps1 -SkipInstaller
# 依赖：Python 3.13 + requirements.txt + requirements-dev.txt；Inno Setup 6（ISCC.exe）
param(
    [string]$Python = "",
    [string]$Iscc = "",
    [switch]$SkipInstaller
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot            # v0.1.5
$Build = Join-Path $Root "build"
Set-Location $Root

if (-not $Python) {
    $candidates = @(
        (Join-Path (Split-Path -Parent $Root) ".venv\Scripts\python.exe"),
        (Join-Path $Root ".venv\Scripts\python.exe")
    )
    $Python = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Python) { $Python = "python" }
}
if (-not $Iscc) {
    $Iscc = @(
        "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
}

Write-Host "[1/3] 生成应用图标 ..."
& $Python (Join-Path $Build "make_icon.py")

Write-Host "[2/3] PyInstaller 打包 onedir ..."
$env:PYTHONDONTWRITEBYTECODE = "1"
& $Python -m PyInstaller --noconfirm --clean --distpath (Join-Path $Build "dist") --workpath (Join-Path $Build "work") (Join-Path $Build "Orbit.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败" }
$exe = Join-Path $Build "dist\Orbit\Orbit.exe"
if (-not (Test-Path $exe)) { throw "未找到 $exe" }
Write-Host "  -> $exe"

$installer = $null
if (-not $SkipInstaller) {
    if (-not $Iscc) {
        Write-Warning "未找到 Inno Setup 6 (ISCC.exe)，跳过安装包。可安装后重跑：winget install JRSoftware.InnoSetup"
    } else {
        Write-Host "[3/3] Inno Setup 生成安装包 ..."
        & $Iscc (Join-Path $Build "orbit.iss")
        if ($LASTEXITCODE -ne 0) { throw "ISCC 失败" }
        $installer = Get-ChildItem (Join-Path $Build "dist-installer") -Filter "Orbit-Setup-*.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($installer) { Write-Host "  -> $($installer.FullName) ($([math]::Round($installer.Length / 1MB, 1)) MB)" }
    }
}

# 清理中间目录（保留成品 dist/ 与 dist-installer/）
foreach ($tmp in @("work", "tmp-home", "tmp-install")) {
    $p = Join-Path $Build $tmp
    if (Test-Path $p) { Remove-Item -Recurse -Force $p }
}
Write-Host "完成。产物：build\dist\Orbit\ 与 build\dist-installer\Orbit-Setup-*.exe"