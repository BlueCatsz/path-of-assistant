$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PortFile = Join-Path $RootDir "backend\data\server_port.txt"
$Ports = @(8765..8775)
if (Test-Path $PortFile) {
    $saved = (Get-Content -Path $PortFile -Raw -ErrorAction SilentlyContinue).Trim()
    if ($saved -match '^\d+$') { $Ports = @([int]$saved) + $Ports }
}

# Only stop Path of Assistant's own uvicorn process — never a foreign service sharing port 8765.
$Stopped = @{}
foreach ($p in ($Ports | Select-Object -Unique)) {
    $conns = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        $procId = $c.OwningProcess
        if (-not $procId -or $Stopped.ContainsKey($procId)) { continue }
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
        if ($proc -and $proc.CommandLine -match 'uvicorn.*app\.main:app') {
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            $Stopped[$procId] = $true
        }
    }
}
Write-Output "Path of Assistant background server stopped."
