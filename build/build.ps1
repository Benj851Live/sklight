# Build the three Windows executables with PyInstaller.
#   pip install bleak pyinstaller
#   .\build\build.ps1
# Output: build\dist\sklight.exe, sklight-ui.exe, sklight-agent.exe
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
foreach ($t in @(@("sklight.py","sklight"), @("sklight_ui.py","sklight-ui"), @("sklight_agent.py","sklight-agent"))) {
    python -m PyInstaller --onefile --name $t[1] --distpath build\dist --workpath build\work --specpath build $t[0]
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for $($t[0])" }
}
Get-ChildItem build\dist
