$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Split-Path $PSScriptRoot)).Path
foreach ($folder in 'build','dist') {
    $base = Join-Path $root $folder
    if (!(Test-Path -LiteralPath $base)) { continue }
    if ((Get-Item -LiteralPath $base).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked $base" }
    $names = if ($folder -eq 'build') { 'Orbit','ThirdParty.txt','Orbit.ico' } else { 'Orbit','Orbit-Setup.exe','Orbit-Portable.zip','SHA256SUMS.txt' }
    foreach ($name in $names) {
        $target = Join-Path $base $name
        if (!(Test-Path -LiteralPath $target)) { continue }
        if ((Resolve-Path -LiteralPath $target).Path -ne $target -or
            ((Get-Item -LiteralPath $target).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-ChildItem -LiteralPath $target -Recurse -Force -Attributes ReparsePoint)) { throw "Unsafe path $target" }
        Remove-Item -LiteralPath $target -Force -Recurse
    }
}
