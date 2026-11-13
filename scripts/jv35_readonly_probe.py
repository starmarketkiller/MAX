"""Read-only isolation facts. This script does not create users or change ACLs."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "NEXUS_JARVIS_WAVE03" / "jv35_readonly.json"

SCRIPT = r"""
$ErrorActionPreference = "Continue"
function Try-Json($name, $script) {
  try {
    $value = & $script
    [pscustomobject]@{ name = $name; ok = $true; value = $value }
  } catch {
    [pscustomobject]@{ name = $name; ok = $false; error = $_.Exception.Message }
  }
}
$items = @()
$items += Try-Json "whoami" { whoami }
$items += Try-Json "local_users" {
  Get-CimInstance Win32_UserAccount -Filter "LocalAccount=True" |
    Select-Object Name, Disabled, Lockout |
    ConvertTo-Json -Compress
}
$items += Try-Json "computer" {
  Get-CimInstance Win32_ComputerSystem |
    Select-Object TotalPhysicalMemory, HypervisorPresent, Manufacturer, Model |
    ConvertTo-Json -Compress
}
$items += Try-Json "cpu" {
  Get-CimInstance Win32_Processor |
    Select-Object Name, NumberOfLogicalProcessors, VirtualizationFirmwareEnabled |
    ConvertTo-Json -Compress
}
$items += Try-Json "vm_services" {
  Get-Service vmms, vmcompute -ErrorAction SilentlyContinue |
    Select-Object Name, Status, StartType |
    ConvertTo-Json -Compress
}
$items += Try-Json "ollama" {
  Get-CimInstance Win32_Process -Filter "Name='ollama.exe'" |
    Select-Object ProcessId, ExecutablePath |
    ConvertTo-Json -Compress
}
$paths = @(
  "C:\Users\User\ClaudeWork\MAX",
  "C:\Users\User\ClaudeWork\MAX-jv23",
  "C:\Users\User\ClaudeWork\MAX-wave01",
  "C:\Users\User\ClaudeWork\MAX\vault",
  "C:\Users\User\ClaudeWork\jv35-aider-pilot"
)
$items += Try-Json "paths" {
  $paths | ForEach-Object { [pscustomobject]@{ path = $_; exists = (Test-Path $_) } } |
    ConvertTo-Json -Compress
}
$items += Try-Json "acl_counts" {
  @(
    "C:\Users\User\ClaudeWork\MAX",
    "C:\Users\User\ClaudeWork\MAX-wave01",
    "C:\Users\User\ClaudeWork\jv35-aider-pilot"
  ) | ForEach-Object {
    if (Test-Path $_) {
      $acl = Get-Acl $_
      [pscustomobject]@{ path = $_; owner = $acl.Owner; access_entries = @($acl.Access).Count }
    } else {
      [pscustomobject]@{ path = $_; owner = $null; access_entries = $null; exists = $false }
    }
  } | ConvertTo-Json -Compress
}
$items | ConvertTo-Json -Depth 4
"""


def main():
    raw = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", SCRIPT],
        text=True, errors="replace")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(raw, encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
