$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$PythonwExe = Join-Path $BackendDir ".venv\Scripts\pythonw.exe"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$OverlayScript = Join-Path $BackendDir "overlay_app.py"

$Exe = if (Test-Path $PythonwExe) { $PythonwExe } else { $PythonExe }
if (-not (Test-Path $Exe)) {
    Write-Error "Backend virtual environment not found at $BackendDir\.venv. Run setup first."
    exit 1
}

# Note: do NOT pass -WindowStyle Hidden to pythonw.exe (it can hide the WebView2 GUI window)
Start-Process -FilePath $Exe `
    -ArgumentList "`"$OverlayScript`"" `
    -WorkingDirectory $BackendDir
