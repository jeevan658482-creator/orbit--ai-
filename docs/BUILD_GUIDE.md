# Orbit 0.1.0 Windows build

Use an isolated Windows x64 account with Python 3.14 x64, PowerShell and the official Inno Setup compiler (tested with 7.1.1). From a clean checkout open PowerShell in Orbit.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller==6.22.3
.venv\Scripts\python.exe -m unittest discover -s tests
.\scripts\clean-build.ps1
.\scripts\build.ps1
.\scripts\build-installer.ps1 -Compiler 'C:\Program Files\Inno Setup 7\ISCC.exe'
Get-Content dist\SHA256SUMS.txt
```

Stop on any test error. Close Orbit before cleaning. Cleaning removes generated Orbit outputs, leaving compiler files intact. Use a fresh environment because the spec collects installed dependency notices. Version metadata comes from pyproject.toml. Dependency ranges and native timestamps mean repeated builds can have different hashes.

If script execution is restricted, leave policy intact. Run the individual build commands from the reviewed scripts in a permitted shell. Inspect build/Orbit/warn-Orbit.txt, dist/Orbit/_internal/licenses and ThirdParty.txt. Archive the entire Orbit directory. The executable requires its siblings.

The manual Windows workflow uses a hosted x64 runner and expects Inno Setup on the image. The test artifact contains Setup, ZIP and hashes for three days. It never publishes a release. Private repositories can consume included minutes and artifact storage. Windows jobs can exhaust the allowance quickly. Check account quotas and block overages before dispatch. Use local builds for zero infrastructure cost.
