# Imposta (o cambia) la password di Jarvis Mobile. Va eseguito dal proprietario sul PC. Revoca tutte le sessioni.
. (Join-Path $PSScriptRoot "_env.ps1")
Push-Location $Server
& $Python -m jarvis_v1.minimum.auth
Pop-Location
