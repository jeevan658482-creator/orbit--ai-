$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot)
try {
    $python = '.\.venv\Scripts\python.exe'
    & $python -c "import PyInstaller,platform; assert platform.machine()=='AMD64' and platform.architecture()[0]=='64bit'"
    if ($LASTEXITCODE) { throw 'Install x64 Python and PyInstaller in .venv' }
    & $python -m PyInstaller --noconfirm --clean installer\Orbit.spec
    if ($LASTEXITCODE) { throw 'Orbit packaging failed' }
    & $python scripts\audit_bundle.py
    if ($LASTEXITCODE) { throw 'Bundle audit failed' }
} finally { Pop-Location }
