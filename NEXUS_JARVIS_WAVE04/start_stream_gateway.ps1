# Replace only the identified JV-24R listener with the streaming gateway.
# The token stays in this process. It is not printed and not written to a file.
$ErrorActionPreference = "Stop"
$ExpectedPid = 7532
$ExpectedMarker = "MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
$EnvFile = "C:\Users\User\ClaudeWork\MAX\LocalBridge\.env"
$Python = "C:\Users\User\AppData\Local\Programs\Python\Python312\python.exe"
$Server = "C:\Users\User\ClaudeWork\MAX-wave01\server"
$Log = "C:\Users\User\ClaudeWork\jv23-pytest\jv38_live.log"
$OutLog = "C:\Users\User\ClaudeWork\jv23-pytest\jv38_live.out"
$ErrLog = "C:\Users\User\ClaudeWork\jv23-pytest\jv38_live.err"
$Rollback = "C:\Users\User\ClaudeWork\MAX-wave01\NEXUS_JARVIS_WAVE04\rollback_to_jv24r.ps1"

function Get-Listener {
    Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

$listen = Get-Listener
if (-not $listen) { Write-Host "Porta 8765 libera. Stop."; exit 9 }
if ($listen.OwningProcess -ne $ExpectedPid) {
    Write-Host "PID $($listen.OwningProcess) diverso da $ExpectedPid. Stop."
    exit 9
}
$proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ExpectedPid"
$cmd = [string]$proc.CommandLine
if ($cmd -match 'ollama') { Write-Host "Rifiuto: Ollama."; exit 3 }
if ($cmd -notlike "*$ExpectedMarker*") {
    Write-Host "Comando non riconosciuto. Stop."
    exit 9
}
$busy = Get-NetTCPConnection -LocalPort 8765 -State Established -ErrorAction SilentlyContinue
if ($busy) { Write-Host "Client connesso. Stop."; exit 8 }

Stop-Process -Id $ExpectedPid
for ($i = 0; $i -lt 20; $i++) {
    if (-not (Get-Listener)) { break }
    Start-Sleep -Milliseconds 500
}
if (Get-Listener) { Write-Host "Porta ancora occupata dopo lo stop."; exit 5 }

if (-not (Test-Path -LiteralPath $EnvFile)) { Write-Host "Configurazione autorizzata assente."; exit 1 }
Get-Content -LiteralPath $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $key, $value = $line.Split("=", 2)
        [System.Environment]::SetEnvironmentVariable($key.Trim(), $value.Trim(), "Process")
    }
}
$token = [string]$env:NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN
if ($token.Length -lt 32) { Write-Host "Token assente o troppo corto."; exit 1 }
$env:JV25S_SYNTHETIC_TOKEN = $token
$env:NEXUS_STREAM_ACTIVATE = "1"
$env:NEXUS_TEMP_STREAM_PORT = "8765"
$env:JV25S_LOG = $Log
$env:PYTHONPATH = $Server
Remove-Item -LiteralPath $Log, $OutLog, $ErrLog -ErrorAction SilentlyContinue

$gateway = Start-Process -FilePath $Python -ArgumentList @("-m", "jarvis_v1.performance.temp_stream_gateway") `
    -WorkingDirectory $Server -WindowStyle Hidden `
    -RedirectStandardOutput $OutLog -RedirectStandardError $ErrLog -PassThru
Write-Host "STREAM_PID=$($gateway.Id)"

$healthy = $false
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8765/v1/jarvis/health" -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200 -and $response.Content -match '"ok"\s*:\s*true' -and $response.Content -match '"port"\s*:\s*8765') {
            $healthy = $true
            break
        }
    } catch {}
}
if (-not $healthy) {
    Write-Host "Health assente. Rollback."
    & $Rollback
    exit 6
}
Write-Host "HEALTH_OK"
