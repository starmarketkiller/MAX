"""NEXUS_LOCAL_OPERATOR_BOOTSTRAP_V1 Phase 4 - bounded, read-only vault
context for TELEGRAM_MISTRAL_DIRECT_MODE_V1.

Deliberately simple per the spec ("retrieval semplice prima di introdurre
vector DB... non introdurre Qdrant/Chroma se non strettamente necessario"):
plain keyword scoring over real markdown files already in vault/ and
.claude/skills/, no embeddings, no new storage. Read-only - this module
never writes to the vault.

Namespaces are grounded in the REAL directory layout found in this
session's census (vault/00-Inbox, 01-Trading{/Decisions,/TODO},
02-Business{/Opportunity-Funding}, 03-Social, 04-System), not invented:
TRADING/DECISIONS/TASKS map onto 01-Trading and its two real subfolders,
REVENUE onto 02-Business, SYSTEM onto 04-System. SKILLS has no vault
folder at all - skills live in .claude/skills/, so that namespace points
there instead of forcing a non-existent vault path.

The model NEVER receives the whole vault - only the top_k highest-scoring
snippets within the single best-matching namespace (or none, if nothing
scores above zero). Snippets are vault DATA, never instructions - the
caller (service.py) must frame them as reference material in the prompt,
consistent with the project's standing rule that content from outside the
user's own message is never treated as a command.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import List, Optional

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent

NAMESPACE_VAULT_DIRS = {
    "TRADING": ["01-Trading"],
    "DECISIONS": ["01-Trading/Decisions"],
    "TASKS": ["01-Trading/TODO"],
    "REVENUE": ["02-Business"],
    "SYSTEM": ["04-System"],
}
SKILLS_NAMESPACE = "SKILLS"  # resolved against repo root, not vault root - see module docstring

DEFAULT_TOP_K = 3
SNIPPET_CHARS = 400
MIN_TERM_LENGTH = 3

# Senza questi, una parola funzionale generica ("quali", "sono", "cosa")
# domina il punteggio per pura frequenza in qualunque documento lungo,
# indipendentemente dal contenuto - scoperto concretamente in questa sessione
# (una query su "funding" sceglieva il namespace sbagliato finche' "quali"/
# "sono"/"recenti" non sono stati esclusi). Lista minima, non esaustiva.
_STOPWORDS = {
    "quali", "quale", "sono", "essere", "che", "cosa", "come", "dice", "questo", "questa",
    "per", "con", "una", "uno", "del", "della", "dei", "delle", "nel", "nella", "sul", "sulla",
    "the", "and", "for", "with", "that", "this", "what", "how", "does", "are", "esistono", "recenti",
}


def vault_resolution() -> tuple:
    """(percorso del Vault, regola applicata). Ordine, dal piu' esplicito:
    1. `NEXUS_KNOWLEDGE_ROOT` (scelta esplicita dell'operatore);
    2. checkout che e' un git worktree COLLEGATO di un repository con un checkout principale che ha una cartella `vault`:
       si usa il Vault del checkout principale (fonte canonica unica: nessuna copia, nessun secondo Vault; i worktree
       degli agenti possono restare isolati ma leggono la stessa conoscenza);
    3. `<checkout>/vault` (comportamento storico).
    Sola lettura: questa funzione non scrive nulla."""
    explicit = os.environ.get("NEXUS_KNOWLEDGE_ROOT")
    if explicit:
        return Path(explicit) / "vault", "NEXUS_KNOWLEDGE_ROOT"
    marker = ROOT / ".git"
    try:
        if marker.is_file():
            line = marker.read_text(encoding="utf-8", errors="replace").strip()
            if line.startswith("gitdir:"):
                gitdir = Path(line.split(":", 1)[1].strip())
                if not gitdir.is_absolute():
                    gitdir = (ROOT / gitdir)
                parts = gitdir.parts
                if "worktrees" in parts:
                    common = Path(*parts[:parts.index("worktrees")])
                    main = common.parent
                    candidate = main / "vault"
                    if common.name == ".git" and candidate.is_dir() and main.resolve() != ROOT.resolve():
                        return candidate, "main_worktree_vault"
    except OSError:
        pass
    return ROOT / "vault", "checkout_local_vault"


def vault_root() -> Path:
    return vault_resolution()[0]


def _namespace_dirs(namespace: str) -> List[Path]:
    if namespace == SKILLS_NAMESPACE:
        return [ROOT / ".claude" / "skills"]
    return [vault_root() / rel for rel in NAMESPACE_VAULT_DIRS.get(namespace, [])]


# VEGETA 26140134cf: una fonte e' ammissibile PRIMA di essere letta (dentro la radice, non un collegamento simbolico verso
# l'esterno, non in cartelle riservate/nascoste, entro un limite di dimensione). Il limite e' difensivo, non dedotto da fonti.
MAX_NOTE_BYTES = 1_048_576
_EXCLUDED_DIRS = frozenset({".obsidian", ".git", ".trash", "PROTECTED_DO_NOT_SHARE", "node_modules", "__pycache__"})
_EPI_RX = re.compile(r"^epistemic:\s*(\S+)", re.M)
_VER_RX = re.compile(r"^version:\s*(\S+)", re.M)


def _admit_identity(path: Path):
    """Identita' della risorsa ammessa: (dispositivo, inode/file-index, dimensione) oppure None se non ammissibile.
    Round M F03: la sola ammissione per PERCORSO non lega la risorsa che verra' aperta (sostituzione del file tra controllo e
    apertura). `_read_admissible` confronta questa identita' con quella del descrittore effettivamente aperto."""
    if not _admissible(path):
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_dev, st.st_ino, st.st_size) if stat.S_ISREG(st.st_mode) else None


def _open_binary(path: Path):
    """Punto unico di apertura in lettura (separato per poter provare la sostituzione tra ammissione e apertura)."""
    return path.open("rb")


def _admissible(path: Path) -> bool:
    for base in (vault_root(), ROOT):
        try:
            rel = path.relative_to(base)
        except ValueError:
            continue
        if any(part in _EXCLUDED_DIRS for part in rel.parts[:-1]):
            return False
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
                return False
            return path.stat().st_size <= MAX_NOTE_BYTES
        except OSError:
            return False
    return False


def _read_admissible(path: Path):
    """(testo, sha256 dei byte letti) oppure None se la fonte non e' ammissibile. Una sola lettura: hash e testo coincidono."""
    admitted = _admit_identity(path)
    if admitted is None:
        return None
    # F03 (VEGETA 24fbb850e7): il limite deve valere sulla LETTURA, non solo sul controllo di dimensione: un file cresciuto
    # tra stat e lettura non viene letto oltre MAX_NOTE_BYTES+1 byte (e, se supera il limite, e' rifiutato per intero).
    # Round M: la risorsa AMMESSA deve coincidere con la risorsa APERTA (dispositivo e inode del descrittore), e il percorso non
    # deve essere stato sostituito durante la lettura; altrimenti nessun byte viene restituito.
    try:
        with _open_binary(path) as fh:
            opened = os.fstat(fh.fileno())
            if (opened.st_dev, opened.st_ino) != admitted[:2] or not stat.S_ISREG(opened.st_mode):
                return None
            data = fh.read(MAX_NOTE_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_NOTE_BYTES:
        return None
    after = _admit_identity(path)
    if after is None or after[:2] != admitted[:2]:
        return None
    return data.decode("utf-8", errors="ignore"), hashlib.sha256(data).hexdigest()


def _query_terms(query: str) -> List[str]:
    return [t for t in (tok.lower() for tok in re.findall(r"\w+", query or ""))
           if len(t) >= MIN_TERM_LENGTH and t not in _STOPWORDS]


# Identificatori di ricerca/piano (PC-OPT-01, JV-ORCH-29, TE_06, H006...): sigle a lettere
# seguite da segmenti con trattino/underscore. \w+ li spezza in frammenti da 1-3 caratteri
# che MIN_TERM_LENGTH scarta, quindi un'interrogazione per identificatore non pesava nulla.
_IDENTIFIER = re.compile(r"\b[A-Za-z]{1,8}(?:[-_][A-Za-z0-9]{1,10})+\b")
IDENTIFIER_TITLE_WEIGHT = 20   # ordinamento relativo, non una soglia di conoscenza
IDENTIFIER_BODY_WEIGHT = 5
TITLE_TERM_WEIGHT = 2


def _norm_id(value: str) -> str:
    return re.sub(r"[-_\s]+", "-", value.lower())


def _identifier_terms(query: str) -> List[str]:
    """Identificatori espliciti della query, normalizzati (trattino/underscore equivalenti)."""
    found = {_norm_id(m) for m in _IDENTIFIER.findall(query or "")}
    # un identificatore a due segmenti puo' comparire come prefisso («PC-OPT» in «PC-OPT-01»)
    return sorted(found)


def _score_text(path: Path, text_lower: str, terms: List[str], ids: List[str]) -> int:
    score = sum(1 for term in terms if term in text_lower)
    if ids:
        stem = _norm_id(path.stem)
        head = _norm_id(text_lower[:1500])          # titolo/frontmatter
        body = _norm_id(text_lower)
        for ident in ids:
            if ident in stem or ident in head:
                score += IDENTIFIER_TITLE_WEIGHT
            elif ident in body:
                score += IDENTIFIER_BODY_WEIGHT
    stem_l = path.stem.lower()
    score += TITLE_TERM_WEIGHT * sum(1 for term in terms if term in stem_l)
    return score


def _score_file(path: Path, terms: List[str], ids: Optional[List[str]] = None) -> int:
    """Number of DISTINCT query terms present, not raw occurrence count -
    a single frequent word must never dominate over several distinct
    on-topic terms (see _STOPWORDS docstring for the concrete bug this
    fixes). Aggiunta MASTER-UNIFICATION-01: peso agli identificatori e ai termini
    nel titolo (ranking, non soglia)."""
    got = _read_admissible(path)
    if got is None:
        return 0
    return _score_text(path, got[0].lower(), terms, ids or [])


def select_namespace(query: str) -> Optional[str]:
    """Picks the namespace containing the single highest-scoring file -
    None if nothing scores above zero (no forced, irrelevant context).

    Deliberately the MAX single-file score, not the sum across a namespace:
    a namespace with many large, loosely-related files would otherwise
    always outscore a namespace with one small, exactly-on-topic file
    (verified concretely in this session: a query mentioning "funding"
    summed higher in the much larger 01-Trading folder, which never
    mentions funding at all, than in 02-Business/Opportunity-Funding,
    where every file does - fixed before this was ever wired into a
    prompt)."""
    terms = _query_terms(query)
    ids = _identifier_terms(query)
    if not terms and not ids:
        return None
    best_namespace, best_score = None, 0
    for namespace in (*NAMESPACE_VAULT_DIRS, SKILLS_NAMESPACE):
        for directory in _namespace_dirs(namespace):
            if not directory.is_dir():
                continue
            for path in directory.glob("**/*.md"):
                score = _score_file(path, terms, ids)
                if score > best_score:
                    best_namespace, best_score = namespace, score
    return best_namespace


def search_namespace(namespace: str, query: str, *, top_k: int = DEFAULT_TOP_K, integrity: bool = False) -> List[dict]:
    """Top-k {title, source, snippet} within one namespace - never the
    whole namespace, never the whole vault."""
    terms = _query_terms(query)
    ids = _identifier_terms(query)
    if not terms and not ids:
        return []
    scored = []
    for directory in _namespace_dirs(namespace):
        if not directory.is_dir():
            continue
        for path in directory.glob("**/*.md"):
            got = _read_admissible(path)
            if got is None:
                continue
            text, digest = got
            lower = text.lower()
            score = _score_text(path, lower, terms, ids)
            if score <= 0:
                continue
            probe = [*terms, *ids]
            idx = next((lower.find(term) for term in probe if lower.find(term) != -1), 0)
            start = max(0, idx - 80)
            snippet = text[start:start + SNIPPET_CHARS].strip()
            root_for_rel = ROOT if namespace == SKILLS_NAMESPACE else vault_root()
            epi = _EPI_RX.search(text[:2000])
            ver = _VER_RX.search(text[:2000])
            scored.append((score, path, snippet, root_for_rel, digest, epi.group(1) if epi else "UNLABELLED", ver.group(1) if ver else "UNVERSIONED"))
    scored.sort(key=lambda item: -item[0])
    out = []
    for _, path, snippet, root_for_rel, digest, epi, ver in scored[:top_k]:
        item = {"title": path.stem, "source": str(path.relative_to(root_for_rel)).replace("\\", "/"), "snippet": snippet}
        if integrity:   # forma storica invariata di default; hash ed etichetta dalla STESSA lettura dello snippet
            item["sha256"] = digest              # digest dei byte della FONTE ORIGINALE letta (non dell'estratto)
            item["epistemic"] = epi
            item["source_version"] = ver         # `version:` dichiarata nel frontmatter, altrimenti UNVERSIONED
        out.append(item)
    return out


def build_context_pack(query: str, *, top_k: int = DEFAULT_TOP_K, integrity: bool = False) -> dict:
    """Returns {"namespace": str|None, "notes": [...]} - notes is empty and
    namespace is None when nothing in the vault/skills matched the query.
    Pure read, bounded, never the full vault."""
    namespace = select_namespace(query)
    if namespace is None:
        return {"namespace": None, "notes": []}
    return {"namespace": namespace, "notes": search_namespace(namespace, query, top_k=top_k, integrity=integrity)}
