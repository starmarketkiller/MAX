#!/usr/bin/env python3
"""NEXUS TASK #0010 - workspace isolata per task: una copia temporanea e
scartabile dei SOLI file nell'allowlist, mai il repository reale. Nessuna
scrittura nel repository reale avviene mai in questo modulo."""
import os
import shutil
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_RUNTIME_STATE_DIR = os.path.join(os.path.dirname(__file__), "runtime_state", "workspaces")


class IsolatedWorkspace:
    """Context manager: crea una directory temporanea, copia dentro SOLO i
    file dell'allowlist che esistono gia' nel repo reale (read-only verso
    il repo), e la rimuove sempre all'uscita - nessuna persistenza fra task."""

    def __init__(self, task_id, allowed_paths, source_root=None):
        self.task_id = task_id
        self.allowed_paths = _normalize_allowlist(allowed_paths)
        self.source_root = source_root or ROOT  # parametrizzabile SOLO per i test
                                                 # (isolamento dal repo reale durante le prove)
        self.root = None

    def __enter__(self):
        os.makedirs(_RUNTIME_STATE_DIR, exist_ok=True)
        self.root = tempfile.mkdtemp(prefix=f"fcw_{self.task_id}_", dir=_RUNTIME_STATE_DIR)
        for rel_path in self.allowed_paths:
            src = os.path.join(self.source_root, rel_path)
            if not os.path.isfile(src):
                continue  # file non ancora esistente - un tier puo' crearlo ex-novo
            dst = os.path.join(self.root, rel_path)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.root and os.path.isdir(self.root):
            shutil.rmtree(self.root, ignore_errors=True)
        return False

    def path_for(self, rel_path):
        if rel_path not in self.allowed_paths:
            raise PermissionError(f"'{rel_path}' non e' nella allowlist di questo task")
        return os.path.join(self.root, rel_path)

    def read(self, rel_path):
        path = self.path_for(rel_path)
        if not os.path.isfile(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def write(self, rel_path, content):
        path = self.path_for(rel_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)


def _normalize_allowlist(allowed_paths):
    """Fail-closed: niente attraversamento di directory, niente path
    assoluti, niente file forbidden noti a priori (secrets/env)."""
    normalized = []
    for raw in allowed_paths or []:
        rel = raw.replace("\\", "/").lstrip("/")
        if ".." in rel.split("/"):
            raise PermissionError(f"path non ammesso (attraversamento directory): {raw}")
        if os.path.isabs(raw):
            raise PermissionError(f"path assoluto non ammesso: {raw}")
        lowered = rel.lower()
        if "secret" in lowered or lowered.endswith(".env") or "/.env" in lowered or lowered == ".env":
            raise PermissionError(f"path potenzialmente sensibile non ammesso: {raw}")
        normalized.append(rel)
    return normalized
