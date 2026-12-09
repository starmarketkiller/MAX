# Restore the original Local Inference Gateway on 127.0.0.1:8765.
# Stops only a listener whose command is the JV-24R worktree gateway.
# Does not print configuration values and does not edit .env files.
$ErrorActionPreference = "Stop"
$OriginalLauncher = "C:\Users\User\ClaudeWork\MAX\LocalBridge\start_gateway.ps1"
$NewMarker = "MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
$OldMarker = "C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py"

function Get-Listener {
    Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

if (-not (Test-Path -LiteralPath $OriginalLauncher)) {
    Write-Host "Launcher originale assente."
    exit 1
}

$listen = Get-Listener
if ($listen) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($listen.OwningProcess)"
    $cmd = [string]$proc.CommandLine
    if ($proc.Name -match 'ollama' -or $cmd -match 'ollama') {
        Write-Host "Rifiuto: il processo sulla porta 8765 non e' il gateway."
        exit 3
    }
    if ($cmd -like "*$OldMarker*" -and $cmd -notlike "*$NewMarker*") {
        Write-Host "Gateway originale gia' in ascolto. PID $($listen.OwningProcess)."
        exit 0
    }
    if ($cmd -notlike "*$NewMarker*") {
        Write-Host "Rifiuto: processo non riconosciuto sulla porta 8765. PID $($listen.OwningProcess)."
        exit 4
    }
    Stop-Process -Id $listen.OwningProcess
    for ($i = 0; $i -lt 20; $i++) {
        if (-not (Get-Listener)) { break }
        Start-Sleep -Milliseconds 500
    }
    if (Get-Listener) { Write-Host "Porta 8765 ancora occupata."; exit 5 }
}

Start-Process -FilePath "powershell.exe" -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $OriginalLauncher
) -WindowStyle Hidden | Out-Null

for ($i = 0; $i -lt 30; $i++) {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8765/v1/jarvis/health" -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $now = Get-Listener
            $cmd = [string](Get-CimInstance Win32_Process -Filter "ProcessId=$($now.OwningProcess)").CommandLine
            if ($cmd -notlike "*$OldMarker*") {
                Write-Host "Health 200 ma il processo non e' il gateway originale."
                exit 7
            }
            Write-Host "Rollback health 200. PID $($now.OwningProcess)."
            exit 0
        }
    } catch {}
    Start-Sleep -Seconds 1
}
Write-Host "Health assente dopo il rollback."
exit 6
