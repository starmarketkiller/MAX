# Start the JV-24R gateway on 127.0.0.1:8765.
# Loads the authorized main configuration without printing any value.
$ErrorActionPreference = "Stop"
$EnvFile = "C:\Users\User\ClaudeWork\MAX\LocalBridge\.env"
$Gateway = "C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
$Python = "C:\Users\User\AppData\Local\Programs\Python\Python312\python.exe"
$Log = Join-Path $env:TEMP "nexus-jv24t-gateway.log"

if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Porta 8765 gia' in ascolto. Non avvio un secondo gateway."
    exit 2
}
if (-not (Test-Path -LiteralPath $EnvFile)) { Write-Host "Configurazione autorizzata assente."; exit 1 }
if (-not (Test-Path -LiteralPath $Gateway)) { Write-Host "Gateway JV-24R assente."; exit 1 }
if (-not (Test-Path -LiteralPath $Python)) { Write-Host "Python del gateway originale assente."; exit 1 }

Get-Content -LiteralPath $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $key, $value = $line.Split("=", 2)
        [System.Environment]::SetEnvironmentVariable($key.Trim(), $value.Trim(), "Process")
    }
}
$token = [string]$env:NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN
if ($token.Length -lt 32) { Write-Host "Token assente o troppo corto."; exit 1 }
$env:NEXUS_LOCAL_INFERENCE_GATEWAY_PORT = "8765"
$ErrorLog = Join-Path $env:TEMP "nexus-jv24t-gateway.err"
$gateway = Start-Process -FilePath $Python -ArgumentList $Gateway -WorkingDirectory "C:\Users\User\ClaudeWork\MAX-jv23" -WindowStyle Hidden -RedirectStandardOutput $Log -RedirectStandardError $ErrorLog -PassThru
Wait-Process -Id $gateway.Id
exit $gateway.ExitCode
