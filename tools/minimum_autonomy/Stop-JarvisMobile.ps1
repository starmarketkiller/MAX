# Ferma solo il processo di Jarvis Mobile (riconosciuto dalla riga di comando).
$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "jarvis_v1\.minimum\.mobile_server" }
if (-not $procs) { Write-Host "Jarvis Mobile non e' in esecuzione."; exit 0 }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Host "Fermato PID $($p.ProcessId)" }
