# =========================================================
# ESPHome Local Compiler Script (Forced Python 3.11)
# =========================================================
$ErrorActionPreference = "Stop"

Write-Host "=========================================" -ForegroundColor Cyan
Write-Host "[*] Starting ESPHome build process (Python 3.11)..." -ForegroundColor Cyan
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host ""

# 1. Check if ESPHome is installed in Python 3.11 environment
$esphomeInstalled = $false
try {
    # Using the Windows Python Launcher (py) to force version 3.11
    $null = py -3.11 -m esphome version 2>$null
    if ($LASTEXITCODE -eq 0) { $esphomeInstalled = $true }
} catch { }

if (-not $esphomeInstalled) {
    Write-Host "[!] ESPHome module not found in Python 3.11. Installing via pip..." -ForegroundColor Yellow
    py -3.11 -m pip install esphome
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[!] Error installing ESPHome. Installation failed." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[+] ESPHome CLI is ready (Python 3.11)." -ForegroundColor Green
}

# 2. Determine the path to ha-roro-controller.yaml
$mainYamlPath = Join-Path $PSScriptRoot "..\ha-roro-controller.yaml"
$projectDir = Join-Path $PSScriptRoot ".."

if (-Not (Test-Path $mainYamlPath)) {
    Write-Host "[!] Error: ha-roro-controller.yaml could not be found at: $mainYamlPath" -ForegroundColor Red
    exit 1
}

# 3. Change to the project directory and compile
Set-Location $projectDir
Write-Host "[*] Compiling $mainYamlPath ... Please wait." -ForegroundColor Yellow
Write-Host ""

# 4. The actual ESPHome command using the Python 3.11 launcher
py -3.11 -m esphome compile ha-roro-controller.yaml

# 5. Evaluate the compilation result
if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "=========================================" -ForegroundColor Green
    Write-Host "[+] COMPILATION SUCCESSFUL!" -ForegroundColor Green
    Write-Host "The C++ firmware was built without errors." -ForegroundColor Green
    Write-Host "=========================================" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "=========================================" -ForegroundColor Red
    Write-Host "[-] COMPILATION FAILED!" -ForegroundColor Red
    Write-Host "Please check the console errors above." -ForegroundColor Red
    Write-Host "=========================================" -ForegroundColor Red
}