$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
Write-Host "`n=== ASTRION one-click setup ===" -ForegroundColor Cyan
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { throw "Python Launcher missing. Install Python 3.12 (64-bit) from https://www.python.org/downloads/ and enable the Python Launcher." }
& py -3.12 --version
if ($LASTEXITCODE -ne 0) { throw "Python 3.12 (64-bit) is required. You already have Python 3.12 according to your version list; ensure the Python Launcher can see it using: py -0p" }
$venvPy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$rebuildVenv = $false
if (Test-Path $venvPy) {
  $ver = & $venvPy -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
  if ($ver.Trim() -ne '3.12') { $rebuildVenv = $true }
}
if ($rebuildVenv) {
  Write-Host "Removing only this package's incompatible Python environment. Database and .env are kept." -ForegroundColor Yellow
  Remove-Item '.venv' -Recurse -Force
}
if (-not (Test-Path '.venv\Scripts\python.exe')) {
  Write-Host "Creating a clean Python 3.12 environment..."
  & py -3.12 -m venv .venv
  if ($LASTEXITCODE -ne 0) { throw "Could not create Python 3.12 environment." }
}
$venvPy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
Write-Host "Updating pip tooling..."
& $venvPy -m pip install --upgrade pip setuptools wheel
if ($LASTEXITCODE -ne 0) { throw "Could not update pip. Check internet connection and run again." }
Write-Host "Installing prebuilt wheels only (no Rust compilation)..."
& $venvPy -m pip install --only-binary=:all: -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Package install failed. Confirm Python 3.12 is 64-bit and internet is working. No Rust build is attempted." }
if (-not (Test-Path '.env')) {
  Write-Host "`nGemini API key is optional. Press Enter to use offline dashboard/tracker only." -ForegroundColor Yellow
  $sec = Read-Host "Gemini API key (optional; saved only on this device)" -AsSecureString
  $key = ''
  if ($sec.Length -gt 0) {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try { $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
  }
  $bytes = New-Object byte[] 24
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes); $rng.Dispose()
  $password = [Convert]::ToBase64String($bytes).Replace('+','A').Replace('/','B').TrimEnd('=')
  @("GEMINI_API_KEY=$key", "GEMINI_MODEL=gemini-3.5-flash-lite", "TAVILY_API_KEY=", "ASTRION_USERNAME=astrion", "ASTRION_PASSWORD=$password", "ASTRION_DB_PATH=astrion.db") | Set-Content -Encoding ascii '.env'
  Write-Host "`nLocal login (save privately):" -ForegroundColor Green
  Write-Host "Username: astrion"
  Write-Host "Password: $password"
}
if (-not (Test-Path 'astrion.db') -and (Test-Path 'data\astrion-import.db')) {
  Copy-Item 'data\astrion-import.db' 'astrion.db'
  Write-Host "Imported the included database snapshot."
}
Write-Host "`nStarting ASTRION at http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Keep this window open. Press Ctrl+C to stop."
& $venvPy -m uvicorn app:app --host 0.0.0.0 --port 8000
