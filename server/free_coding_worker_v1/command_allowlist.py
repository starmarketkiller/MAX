#!/usr/bin/env python3
"""NEXUS TASK #0010 - test command allowlist: nessuna shell generica, mai
una stringa passata a shell=True, solo argv espliciti presi da una lista
chiusa di comandi noti. Qualunque cosa non riconosciuta e' rifiutata."""
import subprocess
import sys

# Solo pytest, invocato come modulo del Python corrente - mai un binario
# arbitrario, mai una shell. Niente redirezioni/pipe/operatori per
# costruzione (argv, non una stringa di shell).
_ALLOWED_PREFIXES = (("pytest",), (sys.executable, "-m", "pytest"))

_FORBIDDEN_CHARS = set(";&|`$<>\n")


def is_allowed_command(argv: list[str]) -> tuple[bool, str]:
    if not isinstance(argv, list) or not argv:
        return False, "comando vuoto o non in forma argv"
    for token in argv:
        if any(c in token for c in _FORBIDDEN_CHARS):
            return False, f"carattere non ammesso nel token '{token}'"
    for prefix in _ALLOWED_PREFIXES:
        if tuple(argv[:len(prefix)]) == prefix:
            return True, "OK"
    return False, f"comando non in allowlist (ammessi solo: {_ALLOWED_PREFIXES})"


def run_allowlisted(argv: list[str], *, cwd, timeout=120):
    """Esegue SOLO se in allowlist, SEMPRE con shell=False, SEMPRE con cwd
    fissato alla workspace isolata - mai il repository reale."""
    ok, reason = is_allowed_command(argv)
    if not ok:
        return {"ran": False, "returncode": None, "stdout": "", "stderr": reason}
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                             timeout=timeout, shell=False)
    except subprocess.TimeoutExpired:
        return {"ran": False, "returncode": None, "stdout": "", "stderr": f"timeout dopo {timeout}s"}
    return {"ran": True, "returncode": proc.returncode, "stdout": proc.stdout[-4000:],
           "stderr": proc.stderr[-2000:]}
