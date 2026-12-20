# Richiede l'arresto del ciclo: si ferma alla fine del passo in corso, senza perdere lo stato (riprende al prossimo avvio).
. (Join-Path $PSScriptRoot "_env.ps1")
New-Item -ItemType Directory -Force -Path $State | Out-Null
Set-Content -Path (Join-Path $State "STOP") -Value (Get-Date -Format o)
Write-Host "STOP registrato."
