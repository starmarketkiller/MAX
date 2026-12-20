$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Server = Join-Path $Root "server"
$Python = "C:\Users\User\AppData\Local\Programs\Python\Python312\python.exe"
$State = Join-Path $env:LOCALAPPDATA "NEXUS\minimum_autonomy"
$env:PYTHONIOENCODING = "utf-8"
