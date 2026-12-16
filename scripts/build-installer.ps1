param([string]$Compiler)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot)
try {
    if (!$Compiler) {
        $Compiler = @('build\compiler\ISCC.exe', "$env:ProgramFiles\Inno Setup 7\ISCC.exe",
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") |
            Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
    if (!$Compiler) { throw 'Supply -Compiler with the full path to ISCC.exe' }
    & .\.venv\Scripts\python.exe scripts\audit_bundle.py
    if ($LASTEXITCODE) { throw 'Build and review Orbit first' }
    & $Compiler /Qp installer\Orbit.iss
    if ($LASTEXITCODE) { throw 'Inno Setup failed' }
    & .\.venv\Scripts\python.exe -m zipfile -c dist\Orbit-Portable.zip dist\Orbit
    if ($LASTEXITCODE) { throw 'Portable ZIP failed' }
    Push-Location dist
    try {
        'Orbit/Orbit.exe','Orbit-Setup.exe','Orbit-Portable.zip' | ForEach-Object {
            (Get-FileHash -Algorithm SHA256 -LiteralPath $_).Hash.ToLowerInvariant() + '  ' + $_
        } | Set-Content SHA256SUMS.txt -Encoding ascii
    } finally { Pop-Location }
} finally { Pop-Location }
