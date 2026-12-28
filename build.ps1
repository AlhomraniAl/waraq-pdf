# Builds "dist\Waraq PDF\Waraq PDF.exe" and dist\WaraqPDF-Setup-<version>.exe on Windows 10/11 x64.
param([switch]$SkipTests, [string]$Python = "py -3.13")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
function Run { param([scriptblock]$Cmd, [string]$What) Write-Host "`n== $What" -ForegroundColor Cyan; & $Cmd; if ($LASTEXITCODE) { throw "$What failed" } }

if (-not (Test-Path .venv)) { Run { Invoke-Expression "$Python -m venv .venv" } "Create the build environment" }
$py = ".\.venv\Scripts\python.exe"
Run { & $py -m pip install --disable-pip-version-check -q -r requirements-dev.txt } "Install dependencies"

# The OCR engine is copied into the app, so the target computer needs nothing extra.
$dest = "packaging\tesseract"
if (-not (Test-Path "$dest\tesseract.exe")) {
  $src = @("$env:ProgramFiles\Tesseract-OCR", "$env:LOCALAPPDATA\Programs\Tesseract-OCR") | Where-Object { Test-Path "$_\tesseract.exe" } | Select-Object -First 1
  if (-not $src) { throw "Tesseract was not found. Install it once on this build computer:  winget install UB-Mannheim.TesseractOCR" }
  New-Item -ItemType Directory -Force $dest | Out-Null
  Copy-Item "$src\*.dll", "$src\tesseract.exe" $dest
  Get-ChildItem $src -File | Where-Object { $_.Name -match "LICENSE|AUTHORS" } | Copy-Item -Destination $dest
}
if (-not $SkipTests) {
  Run { & $py -m playwright install chromium } "Install the test browser"
  Run { & $py -m pytest tests -q } "Run the tests"
}
Run { & $py -m PyInstaller packaging\waraq.spec --noconfirm --clean } "Build the application"

Write-Host "`n== Check the finished application" -ForegroundColor Cyan
$report = Join-Path $env:TEMP "waraq-selftest.json"; Remove-Item $report -ErrorAction Ignore
$p = Start-Process "dist\Waraq PDF\Waraq PDF.exe" -ArgumentList "--self-test", "`"$report`"" -Wait -PassThru
if (Test-Path $report) { Get-Content $report -Encoding UTF8 }
if ($p.ExitCode) { throw "The built application failed its self-test" }

$ver = & $py -c "import waraq; print(waraq.__version__)"
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) { Run { & $iscc /Qp "/DVersion=$ver" packaging\installer.iss } "Build the installer"; Write-Host "`nDone: dist\WaraqPDF-Setup-$ver.exe" -ForegroundColor Green }
else { Write-Warning "Inno Setup 6 was not found, so no installer was made. Install it with:  winget install JRSoftware.InnoSetup" ; Write-Host "The portable application is in 'dist\Waraq PDF'." }
