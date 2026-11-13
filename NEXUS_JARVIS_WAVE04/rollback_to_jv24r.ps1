# Return port 8765 to the JV-24R gateway.
# Wave 04 prepared this script and did not run it.
# If the listener is already the JV-24R process, the script exits without stopping it.
$ErrorActionPreference = "Stop"
$Jv24rMarker = "MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
$Launcher = "C:\Users\User\ClaudeWork\MAX-jv23\NEXUS_JV24T_GATEWAY_ACTIVATION\start_jv24r_gateway.ps1"

function Get-Listener {
    Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

if (-not (Test-Path -LiteralPath $Launcher)) {
    Write-Host "Launcher JV-24R assente."
    exit 1
}

$listen = Get-Listener
if (-not $listen) {
    Write-Host "Porta 8765 libera. Avvio JV-24R."
} else {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($listen.OwningProcess)"
    $cmd = [string]$proc.CommandLine
    if ($proc.Name -match 'ollama' -or $cmd -match 'ollama') {
        Write-Host "Rifiuto: il processo sulla porta 8765 non e' il gateway."
        exit 3
    }
    if ($cmd -like "*temp_stream_gateway*" -or $cmd -like "*nexus_stream_gateway*") {
        Stop-Process -Id $listen.OwningProcess
        for ($i = 0; $i -lt 20; $i++) {
            if (-not (Get-Listener)) { break }
            Start-Sleep -Milliseconds 500
        }
        if (Get-Listener) { Write-Host "Porta 8765 ancora occupata."; exit 5 }
    } elseif ($cmd -like "*$Jv24rMarker*") {
        Write-Host "Gateway JV-24R gia' in ascolto. PID $($listen.OwningProcess)."
        exit 0
    } else {
        Write-Host "Rifiuto: processo non riconosciuto sulla porta 8765. PID $($listen.OwningProcess)."
        exit 4
    }
}

Start-Process -FilePath "powershell.exe" -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $Launcher
) -WindowStyle Hidden | Out-Null

for ($i = 0; $i -lt 30; $i++) {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8765/v1/jarvis/health" -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $now = Get-Listener
            $cmd = [string](Get-CimInstance Win32_Process -Filter "ProcessId=$($now.OwningProcess)").CommandLine
            if ($cmd -notlike "*$Jv24rMarker*") {
                Write-Host "Health 200 ma il processo non e' JV-24R."
                exit 7
            }
            Write-Host "Rollback health 200. PID $($now.OwningProcess)."
            exit 0
        }
    } catch {}
    Start-Sleep -Seconds 1
}
Write-Host "Health assente dopo il ritorno a JV-24R."
exit 6
