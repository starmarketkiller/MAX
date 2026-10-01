#!/usr/bin/env python3
"""NEXUS TASK #0010 - patch bounded: limiti espliciti e non superabili dal
chiamante, non una convenzione documentata e basta."""
import difflib

MAX_FILES_CHANGED = 3
MAX_TOTAL_LINE_DELTA = 120


def check_patch_bounds(changes: dict[str, tuple[str, str]]):
    """changes: {rel_path: (old_content, new_content)}. Ritorna (bool ok,
    list[str] violations, dict stats) - mai applica silenziosamente una
    patch fuori limite."""
    violations = []
    if len(changes) > MAX_FILES_CHANGED:
        violations.append(f"{len(changes)} file modificati > limite {MAX_FILES_CHANGED}")

    total_delta = 0
    per_file = {}
    for rel_path, (old, new) in changes.items():
        diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm=""))
        changed_lines = sum(1 for line in diff if line.startswith(("+", "-"))
                           and not line.startswith(("+++", "---")))
        per_file[rel_path] = changed_lines
        total_delta += changed_lines

    if total_delta > MAX_TOTAL_LINE_DELTA:
        violations.append(f"{total_delta} righe modificate in totale > limite "
                         f"{MAX_TOTAL_LINE_DELTA}")

    return (len(violations) == 0), violations, {"files_changed": len(changes),
                                                "total_line_delta": total_delta,
                                                "per_file_line_delta": per_file}
