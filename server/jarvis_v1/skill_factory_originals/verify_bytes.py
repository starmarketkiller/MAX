"""Experimental pure-byte verifier. Caller owns admission and filesystem safety."""
import hashlib
import json
import re

def unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("DUPLICATE_KEY")
        out[key] = value
    return out

def verify(manifest, expected_digest, allowed, payloads):
    def fail(reason):
        return {"status": "FAIL", "reason": reason}
    if not isinstance(manifest, bytes) or len(manifest) > 65536:
        return fail("MANIFEST_LIMIT")
    if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):
        return fail("EXPECTED_DIGEST")
    if hashlib.sha256(manifest).hexdigest() != expected_digest:
        return fail("MANIFEST_DIGEST")
    if not isinstance(allowed, (tuple, list)) or not isinstance(payloads, dict) or len(allowed) > 32 or len(payloads) > 32:
        return fail("INVENTORY_LIMIT")
    if any(not isinstance(n, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", n) or ".." in n or n.endswith(".") or n.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))} for n in allowed):
        return fail("NAME")
    if len(set(n.casefold() for n in allowed)) != len(allowed) or set(payloads) != set(allowed):
        return fail("INVENTORY")
    if any(not isinstance(v, bytes) for v in payloads.values()) or sum(map(len, payloads.values())) > 2_000_000:
        return fail("PAYLOAD_LIMIT")
    try:
        obj = json.loads(manifest.decode("utf-8-sig"), object_pairs_hook=unique_pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("CONSTANT")))
        if not isinstance(obj, dict):
            return fail("SCHEMA")
        rows = obj.get("files")
        if not isinstance(rows, list) or type(obj.get("file_count")) is not int or obj["file_count"] != len(rows) or len(rows) != len(allowed):
            return fail("COUNT")
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                return fail("SCHEMA")
            name = row.get("path")
            if not isinstance(name, str) or name not in payloads or name in seen:
                return fail("ENTRY_NAME")
            seen.add(name)
            digest = row.get("sha256")
            size = row.get("bytes")
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                return fail("ENTRY_DIGEST")
            if type(size) is not int or size < 0 or size != len(payloads[name]):
                return fail("ENTRY_SIZE")
            if hashlib.sha256(payloads[name]).hexdigest() != digest:
                return fail("PAYLOAD_DIGEST")
        if seen != set(allowed):
            return fail("INVENTORY")
    except (ValueError, UnicodeError, RecursionError):
        return fail("PARSE")
    return {"status": "PASS", "reason": "BYTE_INTEGRITY_ONLY", "files": len(seen)}
