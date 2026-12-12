param(
    [switch]$NoDesktop
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

$backendDir = Join-Path $projectRoot "backend"
$backendPython = Join-Path $backendDir ".venv\Scripts\python.exe"
$webAdminDir = Join-Path $projectRoot "web-admin"
$desktopDir = Join-Path $projectRoot "desktop-client"
$desktopPython = Join-Path $desktopDir ".venv\Scripts\python.exe"

$requiredPaths = @(
    (Join-Path $backendDir ".env"),
    $backendPython,
    (Join-Path $webAdminDir "package.json"),
    (Join-Path $webAdminDir "node_modules"),
    (Join-Path $desktopDir ".env"),
    $desktopPython
)
$missingPaths = @($requiredPaths | Where-Object { -not (Test-Path -LiteralPath $_) })
if ($missingPaths.Count -gt 0) {
    Write-Error ("Thiếu file/thư mục cần thiết:`n - " + ($missingPaths -join "`n - "))
}

$shell = Get-Command "pwsh.exe" -ErrorAction SilentlyContinue
if (-not $shell) {
    $shell = Get-Command "powershell.exe" -ErrorAction Stop
}
$shellPath = $shell.Source

function Start-ProjectTerminal {
    param(
        [Parameter(Mandatory = $true)][string]$Title,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][string]$Command
    )

    $safeDirectory = $WorkingDirectory.Replace("'", "''")
    $safeTitle = $Title.Replace("'", "''")
    $terminalScript = "`$Host.UI.RawUI.WindowTitle = '$safeTitle'; Set-Location -LiteralPath '$safeDirectory'; $Command"
    $encodedCommand = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($terminalScript))
    Start-Process -FilePath $shellPath -ArgumentList @("-NoExit", "-EncodedCommand", $encodedCommand) | Out-Null
}

Start-ProjectTerminal `
    -Title "AIO-TikAuto Backend API" `
    -WorkingDirectory $backendDir `
    -Command "& '.\.venv\Scripts\python.exe' -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

Start-ProjectTerminal `
    -Title "AIO-TikAuto Web Admin" `
    -WorkingDirectory $webAdminDir `
    -Command "npm run dev -- --host 127.0.0.1"

if (-not $NoDesktop) {
    Start-ProjectTerminal `
        -Title "AIO-TikAuto Desktop Client" `
        -WorkingDirectory $desktopDir `
        -Command "& '.\.venv\Scripts\python.exe' -m tikauto.main"
}

Write-Host "Đã khởi động Backend API, Web Admin$(if (-not $NoDesktop) { ' và Desktop Client' })."
Write-Host "Backend docs: http://127.0.0.1:8000/docs"
Write-Host "Web Admin:    http://127.0.0.1:5173"
Write-Host "Đóng cửa sổ terminal tương ứng để dừng từng thành phần."
