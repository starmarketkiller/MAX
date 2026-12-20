# Avvia Jarvis Mobile sulla rete di casa (HTTPS, porta 8790). Non espone Ollama, gateway, terminale o file.
param([int]$Port = 8790, [switch]$LocalOnly)
. (Join-Path $PSScriptRoot "_env.ps1")
$listen = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listen) { Write-Host "Porta $Port gia' in uso (PID $($listen.OwningProcess)). Non avvio un secondo server."; exit 2 }
if (-not (Test-Path (Join-Path $State "mobile_auth.json"))) {
    Write-Host "Password non ancora impostata: la imposto ora."
    & (Join-Path $PSScriptRoot "Set-JarvisMobilePassword.ps1")
    if (-not (Test-Path (Join-Path $State "mobile_auth.json"))) { Write-Host "Password non impostata. Esco."; exit 1 }
}
$bind = if ($LocalOnly) { "127.0.0.1" } else { "0.0.0.0" }
New-Item -ItemType Directory -Force -Path $State | Out-Null
$out = Join-Path $State "mobile_server.out.log"; $err = Join-Path $State "mobile_server.err.log"
$p = Start-Process -FilePath $Python -ArgumentList "-m","jarvis_v1.minimum.mobile_server","--host",$bind,"--port",$Port -WorkingDirectory $Server -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
Start-Sleep -Seconds 3
if ($p.HasExited) { Write-Host "Avvio fallito. Vedi $err"; exit 1 }
$info = Get-Content (Join-Path $State "mobile_server.json") -Raw | ConvertFrom-Json
Write-Host "Jarvis Mobile attivo. PID $($p.Id)"
Write-Host "Indirizzo da aprire in Safari: $($info.urls -join ', ')"
Write-Host "Impronta del certificato (SHA-256): $($info.cert_sha256)"
