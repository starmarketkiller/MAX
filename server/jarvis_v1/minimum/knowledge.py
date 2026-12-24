"""Knowledge and Failure Memory for the minimum loop (append-only JSONL in the state dir) plus read-only access
to the authorized NEXUS-RESEARCH register deltas. Retrieval is deterministic keyword scoring (no embeddings)."""
import os
import re
from pathlib import Path

from . import common

RESEARCH_DIR = Path(os.environ.get("NEXUS_RESEARCH_DIR", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH"))
_WORD = re.compile(r"[a-zA-Z0-9_àèéìòù]{3,}")


def _kpath():
    return common.state_dir() / "knowledge.jsonl"


def _fpath():
    return common.state_dir() / "failure_memory.jsonl"


def add_knowledge(mission_id, kind, text, tags=(), **provenance):
    rec = {"at": common.now_iso(), "mission_id": mission_id, "kind": kind, "text": text, "tags": list(tags)}
    for k in ("source", "sha256", "status", "revision", "supersedes", "next_eligible",
              "microtask_id", "function", "code_sha256", "contract_sha256", "tests_sha256",
              "oracle_sha256", "receipt_mac", "spec_sha256"):
        if provenance.get(k) is not None:
            rec[k] = provenance[k]
    common.append_jsonl(_kpath(), rec)


def add_failure(mission_id, signature, lesson, tags=(), **provenance):
    rec = {"at": common.now_iso(), "mission_id": mission_id, "signature": signature, "lesson": lesson, "tags": list(tags)}
    for k in ("source", "sha256", "status", "revision", "supersedes"):
        if provenance.get(k) is not None:
            rec[k] = provenance[k]
    common.append_jsonl(_fpath(), rec)


def _score(query_words, text):
    words = set(w.lower() for w in _WORD.findall(text))
    return len(query_words & words)


def retrieve(query, tags=(), limit=4):
    q = set(w.lower() for w in _WORD.findall(query)) | set(t.lower() for t in tags)
    items = []
    for rec in common.read_jsonl(_fpath()):
        s = _score(q, rec.get("lesson", "") + " " + " ".join(rec.get("tags", []))) + 2 * len(q & set(t.lower() for t in rec.get("tags", [])))
        if s:
            items.append((s, "FAILURE", rec.get("lesson", "")))
    for rec in common.read_jsonl(_kpath()):
        s = _score(q, rec.get("text", "") + " " + " ".join(rec.get("tags", []))) + 2 * len(q & set(t.lower() for t in rec.get("tags", [])))
        if s:
            items.append((s, "KNOWLEDGE", rec.get("text", "")))
    items.sort(key=lambda x: -x[0])
    seen, out = set(), []
    for s, kind, text in items:
        if text not in seen:
            seen.add(text)
            out.append({"kind": kind, "score": s, "text": text[:300]})
        if len(out) >= limit:
            break
    return out


def search(query, limit=20):
    q = set(w.lower() for w in _WORD.findall(query or ""))
    recs = [dict(r, store="knowledge", source=r.get("source") or "knowledge") for r in common.read_jsonl(_kpath())] + [
        dict(r, store="failure_memory", source=r.get("source") or "failure_memory") for r in common.read_jsonl(_fpath())]
    if q:
        recs = [r for r in recs if _score(q, (r.get("text") or r.get("lesson") or "") + " " + " ".join(r.get("tags", [])))]
    return list(reversed(recs))[:limit]


def register_files(query="", limit=40):
    if not RESEARCH_DIR.is_dir():
        return []
    files = sorted(RESEARCH_DIR.glob("MASTER_REGISTER_DELTA_*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for p in files:
        if query and query.lower() not in p.name.lower():
            continue
        out.append({"name": p.name, "mtime": int(p.stat().st_mtime), "bytes": p.stat().st_size})
        if len(out) >= limit:
            break
    return out


def register_read(name):
    if not re.fullmatch(r"MASTER_REGISTER_DELTA_[A-Za-z0-9_\-]+\.md", name or ""):
        return None
    p = RESEARCH_DIR / name
    if not p.is_file():
        return None
    return p.read_text(encoding="utf-8-sig", errors="replace")[:20000]
