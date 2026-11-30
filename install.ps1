<#
.SYNOPSIS
  Installs MatControl for the current user (no administrator rights needed).

.DESCRIPTION
  Creates the virtual environment in .venv and installs the requirements, adds a Start menu entry
  and starts MatControl minimized to the tray at every login (Run key in the registry).

  Run it from the repository folder:
    powershell -ExecutionPolicy Bypass -File .\install.ps1

.PARAMETER NoAutostart
  Do not start MatControl at login.

.PARAMETER NoDeps
  Do not create the virtual environment or install the requirements.

.PARAMETER Uninstall
  Remove the Start menu entry and the autostart. The configuration in %APPDATA%\MatControl is kept.
#>
param(
    [switch]$NoAutostart,
    [switch]$NoDeps,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $here '.venv'
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$python = Join-Path $venv 'Scripts\python.exe'
$launcher = Join-Path $here 'MatControl.pyw'
$icon = Join-Path $here 'matcontrol\data\matcontrol.ico'
$startMenuEntry = Join-Path ([Environment]::GetFolderPath('Programs')) 'MatControl.lnk'
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runName = 'MatControl'

if ($Uninstall) {
    Remove-Item -LiteralPath $startMenuEntry -ErrorAction SilentlyContinue
    Remove-ItemProperty -Path $runKey -Name $runName -ErrorAction SilentlyContinue
    Write-Host 'MatControl entfernt. Die Konfiguration in %APPDATA%\MatControl bleibt erhalten.'
    exit 0
}

if (-not $NoDeps) {
    if (-not (Test-Path -LiteralPath $python)) {
        python -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'Virtuelle Umgebung konnte nicht erstellt werden (Python im PATH?).' }
    }
    & $python -m pip install --quiet --upgrade pip
    & $python -m pip install --quiet -r (Join-Path $here 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'pip install ist fehlgeschlagen.' }
}
if (-not (Test-Path -LiteralPath $pythonw)) {
    throw "Die virtuelle Umgebung fehlt ($venv). Ohne -NoDeps ausführen."
}

# Start menu entry (no console window: pythonw runs the .pyw launcher)
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($startMenuEntry)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$launcher`""
$shortcut.WorkingDirectory = $here
$shortcut.IconLocation = "$icon,0"
$shortcut.Description = 'Audio Split, Netzwerk und Claude-Nutzung im Tray'
$shortcut.Save()

# Autostart: minimized to the tray only
if ($NoAutostart) {
    Remove-ItemProperty -Path $runKey -Name $runName -ErrorAction SilentlyContinue
} else {
    if (-not (Test-Path -LiteralPath $runKey)) { New-Item -Path $runKey -Force | Out-Null }
    $command = "`"$pythonw`" `"$launcher`" --minimized"
    New-ItemProperty -Path $runKey -Name $runName -Value $command -PropertyType String -Force | Out-Null
}

Write-Host "MatControl installiert: Startmenü-Eintrag '$startMenuEntry'."
if ($NoAutostart) {
    Write-Host 'Kein Autostart eingerichtet.'
} else {
    Write-Host 'Autostart: MatControl startet beim Anmelden minimiert im Tray.'
}
