param(
    [switch]$NoDesktop,
    [switch]$NoWebAdmin,
    [switch]$Stop,
    [switch]$Restart,
    [switch]$Status,
    [switch]$Logs
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

$backendDir = Join-Path $projectRoot "backend"
$backendPython = Join-Path $backendDir ".venv\Scripts\python.exe"
$webAdminDir = Join-Path $projectRoot "web-admin"
$viteBin = Join-Path $webAdminDir "node_modules\vite\bin\vite.js"
$desktopDir = Join-Path $projectRoot "desktop-client"
$desktopPython = Join-Path $desktopDir ".venv\Scripts\python.exe"
$desktopPythonW = Join-Path $desktopDir ".venv\Scripts\pythonw.exe"

$logsDir = Join-Path $projectRoot "logs"
$pidsFile = Join-Path $logsDir "pids.json"
$backendOutLog = Join-Path $logsDir "backend.out.log"
$backendErrLog = Join-Path $logsDir "backend.err.log"
$webOutLog = Join-Path $logsDir "web-admin.out.log"
$webErrLog = Join-Path $logsDir "web-admin.err.log"
$desktopOutLog = Join-Path $logsDir "desktop.out.log"
$desktopErrLog = Join-Path $logsDir "desktop.err.log"

$backendHost = "127.0.0.1"
$backendPort = 8000
$webHost = "127.0.0.1"
$webPort = 5173

function Test-TcpPort {
    param(
        [string]$HostName,
        [int]$Port,
        [int]$TimeoutMs = 300
    )
    $client = $null
    try {
        $client = [System.Net.Sockets.TcpClient]::new()
        $async = $client.BeginConnect($HostName, $Port, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne($TimeoutMs, $false) -and $client.Connected) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        if ($client) { $client.Dispose() }
    }
}

function Load-Pids {
    if (-not (Test-Path -LiteralPath $pidsFile)) {
        return @{}
    }
    try {
        $raw = Get-Content -LiteralPath $pidsFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $map = @{}
        if ($raw) {
            foreach ($prop in $raw.PSObject.Properties) {
                $map[$prop.Name] = [int]$prop.Value
            }
        }
        return $map
    } catch {
        return @{}
    }
}

function Save-Pids {
    param([hashtable]$Map)
    if (-not (Test-Path -LiteralPath $logsDir)) {
        New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
    }
    if ($Map.Count -eq 0) {
        if (Test-Path -LiteralPath $pidsFile) {
            Remove-Item -LiteralPath $pidsFile -Force -ErrorAction SilentlyContinue
        }
        return
    }
    $Map | ConvertTo-Json | Set-Content -LiteralPath $pidsFile -Encoding UTF8
}

function Test-PidAlive {
    param([int]$ProcessId)
    if ($ProcessId -le 0) { return $false }
    try {
        $p = Get-Process -Id $ProcessId -ErrorAction Stop
        return (-not $p.HasExited)
    } catch {
        return $false
    }
}

function Stop-ProcessTree {
    param([int]$ProcessId)
    if (-not (Test-PidAlive -ProcessId $ProcessId)) {
        return $false
    }
    try {
        & taskkill.exe /PID $ProcessId /T /F 2>$null | Out-Null
        return $true
    } catch {
        try { Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue } catch {}
        return $true
    }
}

function Show-ServiceStatus {
    $pids = Load-Pids
    $items = @(
        @{ Name = "Backend API"; Key = "backend"; Port = $backendPort; Url = "http://${backendHost}:${backendPort}/docs"; Log = $backendErrLog },
        @{ Name = "Web Admin";   Key = "web";     Port = $webPort;     Url = "http://${webHost}:${webPort}";             Log = $webOutLog },
        @{ Name = "Desktop App"; Key = "desktop"; Port = 0;            Url = "-";                                        Log = $desktopErrLog }
    )
    Write-Host "=== Trạng thái AIO-TikAuto ==="
    foreach ($it in $items) {
        $savedPid = if ($pids.ContainsKey($it.Key)) { [int]$pids[$it.Key] } else { 0 }
        $pidAlive = Test-PidAlive -ProcessId $savedPid
        $portOpen = if ($it.Port -gt 0) { Test-TcpPort -HostName $backendHost -Port $it.Port } else { $false }

        if ($pidAlive) {
            $state = "RUNNING (PID $savedPid)"
        } elseif ($portOpen) {
            $state = "RUNNING (ngoài pids.json, cổng $($it.Port) đang mở)"
        } else {
            $state = "STOPPED"
        }
        Write-Host (" - {0,-12}: {1}  |  URL: {2}" -f $it.Name, $state, $it.Url)
    }
    Write-Host "Log dir: $logsDir"
}

function Stop-ManagedServices {
    $pids = Load-Pids
    $stoppedAny = $false
    foreach ($key in @("desktop", "web", "backend")) {
        if ($pids.ContainsKey($key)) {
            $targetPid = [int]$pids[$key]
            if (Stop-ProcessTree -ProcessId $targetPid) {
                Write-Host "Đã dừng $key (PID $targetPid)."
                $stoppedAny = $true
            }
            $pids.Remove($key)
        }
    }
    Save-Pids -Map $pids

    if (-not $stoppedAny) {
        Write-Host "Không có tiến trình nào được ghi trong $pidsFile để dừng."
    }

    if (Test-TcpPort -HostName $backendHost -Port $backendPort) {
        Write-Host "Lưu ý: cổng $backendPort vẫn đang mở (có thể được khởi chạy thủ công bên ngoài start-all.ps1)."
    }
    if (Test-TcpPort -HostName $webHost -Port $webPort) {
        Write-Host "Lưu ý: cổng $webPort vẫn đang mở (có thể được khởi chạy thủ công bên ngoài start-all.ps1)."
    }
}

function Show-LogsTail {
    if (-not (Test-Path -LiteralPath $logsDir)) {
        Write-Host "Chưa có thư mục log: $logsDir"
        return
    }
    $targets = @($backendOutLog, $backendErrLog, $webOutLog, $webErrLog, $desktopErrLog) |
        Where-Object { Test-Path -LiteralPath $_ }
    if ($targets.Count -eq 0) {
        Write-Host "Chưa có file log nào trong $logsDir"
        return
    }
    Write-Host "Đang theo dõi log (nhấn Ctrl+C để thoát xem, dịch vụ nền vẫn chạy):"
    Get-Content -Path $targets -Tail 20 -Wait
}

# Handle utility modes
if ($Status) {
    Show-ServiceStatus
    exit 0
}
if ($Logs) {
    Show-LogsTail
    exit 0
}
if ($Stop -and -not $Restart) {
    Stop-ManagedServices
    exit 0
}
if ($Restart) {
    Stop-ManagedServices
    Start-Sleep -Milliseconds 600
}

# Validate required paths
$requiredPaths = @(
    (Join-Path $backendDir ".env"),
    $backendPython
)
if (-not $NoWebAdmin) {
    $requiredPaths += @(
        (Join-Path $webAdminDir "package.json"),
        $viteBin
    )
}
if (-not $NoDesktop) {
    $requiredPaths += @(
        (Join-Path $desktopDir ".env"),
        $desktopPython
    )
}
$missingPaths = @($requiredPaths | Where-Object { -not (Test-Path -LiteralPath $_) })
if ($missingPaths.Count -gt 0) {
    Write-Error ("Thiếu file/thư mục cần thiết:`n - " + ($missingPaths -join "`n - "))
}

if (-not (Test-Path -LiteralPath $logsDir)) {
    New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
}

$nodeExe = $null
if (-not $NoWebAdmin) {
    $nodeCmd = Get-Command "node.exe" -ErrorAction SilentlyContinue
    if (-not $nodeCmd) {
        $nodeCmd = Get-Command "node" -ErrorAction Stop
    }
    $nodeExe = $nodeCmd.Source
}

$pids = Load-Pids

# 1. Backend API (hidden background process)
if (Test-TcpPort -HostName $backendHost -Port $backendPort) {
    Write-Host "Backend API đã đang chạy sẵn trên ${backendHost}:${backendPort} (bỏ qua khởi động mới)."
} else {
    $backendProc = Start-Process `
        -FilePath $backendPython `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--reload", "--host", $backendHost, "--port", "$backendPort") `
        -WorkingDirectory $backendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $backendOutLog `
        -RedirectStandardError $backendErrLog `
        -PassThru
    $pids["backend"] = $backendProc.Id
    Write-Host "Backend API đã chạy ẩn (PID $($backendProc.Id)) -> http://${backendHost}:${backendPort}/docs"
}

# 2. Web Admin (run vite directly via node.exe so zero cmd.exe flashes and exact PID tracked)
if (-not $NoWebAdmin) {
    if (Test-TcpPort -HostName $webHost -Port $webPort) {
        Write-Host "Web Admin đã đang chạy sẵn trên ${webHost}:${webPort} (bỏ qua khởi động mới)."
    } else {
        $webProc = Start-Process `
            -FilePath $nodeExe `
            -ArgumentList @($viteBin, "--host", $webHost, "--port", "$webPort") `
            -WorkingDirectory $webAdminDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $webOutLog `
            -RedirectStandardError $webErrLog `
            -PassThru
        $pids["web"] = $webProc.Id
        Write-Host "Web Admin đã chạy ẩn (PID $($webProc.Id)) -> http://${webHost}:${webPort}"
    }
}

# 3. Wait briefly for Backend port before opening Desktop Client
if (-not $NoDesktop) {
    $ready = $false
    $deadline = (Get-Date).AddSeconds(12)
    while ((Get-Date) -lt $deadline) {
        if (Test-TcpPort -HostName $backendHost -Port $backendPort) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 300
    }
    if (-not $ready) {
        Write-Host "Cảnh báo: Backend chưa phản hồi sau 12s, kiểm tra log tại: $backendErrLog"
    }

    $guiPython = if (Test-Path -LiteralPath $desktopPythonW) { $desktopPythonW } else { $desktopPython }
    $desktopArgs = @("-m", "tikauto.main")
    $desktopProc = Start-Process `
        -FilePath $guiPython `
        -ArgumentList $desktopArgs `
        -WorkingDirectory $desktopDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $desktopOutLog `
        -RedirectStandardError $desktopErrLog `
        -PassThru
    $pids["desktop"] = $desktopProc.Id
    Write-Host "Desktop Client đã mở (PID $($desktopProc.Id), không hiện cửa sổ console)."
}

Save-Pids -Map $pids

Write-Host ""
Write-Host "Lệnh quản lý:"
Write-Host "  .\start-all.ps1 -Status   # xem trạng thái & PID"
Write-Host "  .\start-all.ps1 -Logs     # xem live log nền (Ctrl+C chỉ thoát xem log)"
Write-Host "  .\stop-all.ps1            # dừng toàn bộ dịch vụ do script khởi động"
Write-Host "  .\start-all.ps1 -Restart  # khởi động lại toàn bộ"
