# One-command release pipeline for FRIDAY (DIMISI TECHNOLOGIES PVT LTD)
# Usage: .\scripts\build_release.ps1 [-DistDir dist_release]

param(
    [string]$DistDir = "dist"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = ".\.venv\Scripts\python.exe"
$PyI = ".\.venv\Scripts\pyinstaller.exe"

Write-Host "1) Running automated tests..." -ForegroundColor Cyan
& $Py -m unittest discover -s tests -p "test_*.py" -q
if ($LASTEXITCODE -ne 0) { throw "Unit tests failed." }

Write-Host "2) Checking for running FRIDAY.exe..." -ForegroundColor Cyan
$running = Get-Process -Name "F.R.I.D.A.Y." -ErrorAction SilentlyContinue
if ($running -and $DistDir -eq "dist") {
    Write-Host "FRIDAY.exe is running (PID $($running.Id -join ', ')); building into dist_release instead." -ForegroundColor Yellow
    $DistDir = "dist_release"
}

Write-Host "3) Building FRIDAY.exe + FridayNativeHost.exe via PyInstaller..." -ForegroundColor Cyan
& $PyI --noconfirm --distpath $DistDir FRIDAY.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$OutApp = Join-Path $Root "$DistDir\FRIDAY"
$HostExe = Join-Path $Root "$DistDir\FridayNativeHost.exe"
if (Test-Path $HostExe) {
    Copy-Item $HostExe (Join-Path $OutApp "FridayNativeHost.exe") -Force
}

Write-Host "4) Mirroring runtime assets (excluding secrets & DBs)..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "$OutApp\config", "$OutApp\core", "$OutApp\dashboard" | Out-Null
Copy-Item ".\config\__init__.py"  "$OutApp\config\__init__.py" -Force
Copy-Item ".\config\friday.ico"    "$OutApp\config\friday.ico" -Force
Copy-Item ".\assets"              "$OutApp\assets" -Recurse -Force
Copy-Item ".\core\face_model.obj" "$OutApp\core\face_model.obj" -Force
Copy-Item ".\core\prompt.txt"     "$OutApp\core\prompt.txt" -Force
Copy-Item ".\actions"             "$OutApp\actions" -Recurse -Force
Copy-Item ".\plugins"             "$OutApp\plugins" -Recurse -Force
Copy-Item ".\dashboard\static"    "$OutApp\dashboard\static" -Recurse -Force
Copy-Item ".\extensions"          "$OutApp\extensions" -Recurse -Force

Write-Host "5) Refreshing Desktop shortcut & icon cache..." -ForegroundColor Cyan
& $Py -c "import sys, ctypes; sys.path.insert(0,'.'); from core.desktop_lifecycle import create_or_repair_desktop_shortcut; print(create_or_repair_desktop_shortcut(assistant_name='F.R.I.D.A.Y.', icon_path=r'$OutApp\config\friday.ico', target_override=(r'$OutApp\FRIDAY.exe', '--fullscreen', r'$OutApp'))); ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)"
ie4uinit.exe -show

$Iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if ((Test-Path $Iscc) -and $DistDir -eq "dist") {
    Write-Host "6) Compiling Inno Setup installer..." -ForegroundColor Cyan
    & $Iscc "installer\FridayInstaller.iss"
} else {
    Write-Host "6) Skipped Inno Setup compile (ISCC.exe missing or non-default DistDir '$DistDir')." -ForegroundColor Yellow
}

Write-Host "RELEASE BUILD COMPLETE: $OutApp\FRIDAY.exe" -ForegroundColor Green
