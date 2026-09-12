# Build the three Windows executables with PyInstaller.
#   pip install bleak pyinstaller
#   .\build\build.ps1
# Output: build\dist\sklight.exe, sklight-ui.exe, sklight-agent.exe
#
# PyInstaller logs to stderr, which Windows PowerShell 5.1 turns into a
# terminating error when $ErrorActionPreference is Stop; so judge each build
# by its exit code instead.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$targets = @(@("sklight.py", "sklight"), @("sklight_ui.py", "sklight-ui"), @("sklight_agent.py", "sklight-agent"))
foreach ($t in $targets) {
    Write-Host "== building $($t[1]).exe"
    python -m PyInstaller --onefile --name $t[1] --distpath build\dist --workpath build\work --specpath build $t[0] 2>&1 |
        Where-Object { $_ -match "completed successfully|ERROR|WARNING: .*(missing|not found)" } | ForEach-Object { "   $_" }
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for $($t[0]) (exit $LASTEXITCODE)" }
}
Get-ChildItem build\dist | Select-Object Name, Length, LastWriteTime
