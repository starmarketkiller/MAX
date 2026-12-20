# Esegue il ciclo locale su un massimo di N missioni approvate (default 3). Solo modelli locali, test in AppContainer.
param([int]$Max = 3)
. (Join-Path $PSScriptRoot "_env.ps1")
Remove-Item (Join-Path $State "STOP") -ErrorAction SilentlyContinue
Push-Location $Server
& $Python -m jarvis_v1.minimum.loop run --max $Max
Pop-Location
