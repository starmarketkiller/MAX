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

from jarvis_v1.principal_admission import AdmissionDenied, AdmittedPrincipal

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


# VEGETA 26140134cf / Round N F03: una fonte e' ammessa PRIMA di essere letta, in due tempi.
#  1. AUTORIZZAZIONE (lessicale, nessun I/O sul contenuto): chi chiede (soggetto/principal) puo' leggere quel TIPO di fonte, e il percorso sta
#     lessicalmente dentro la radice di quel tipo, fuori dalle cartelle riservate. Vale anche per le fonti di ripiego (indice storico).
#  2. CONFINAMENTO e INTEGRITA' (sull'handle aperto): il percorso FINALE dell'handle e' dentro la radice reale (copre symlink e junction),
#     file regolare con un solo collegamento fisico (copre l'hardlink verso l'esterno), stessa identita' di quella ammessa, contenuto
#     stabile (due letture identiche, metadati invariati) e limite di dimensione sulla lettura.
# I limiti numerici sono difensivi, non dedotti da fonti.
MAX_NOTE_BYTES = 1_048_576
_EXCLUDED_DIRS = frozenset({".obsidian", ".git", ".trash", "PROTECTED_DO_NOT_SHARE", "node_modules", "__pycache__"})
_EPI_RX = re.compile(r"^epistemic:\s*(\S+)", re.M)
_VER_RX = re.compile(r"^version:\s*(\S+)", re.M)

KIND_VAULT, KIND_SKILLS, KIND_LEGACY = "vault", "skills", "legacy_index"
SOURCE_KINDS = (KIND_VAULT, KIND_SKILLS, KIND_LEGACY)
# Round O F03 - CLASSE di soggetto -> tipi di fonte leggibili. La classe NON e' piu' dichiarata dal chiamante: deriva dall'AMMISSIONE
# (`principal_admission.AdmittedPrincipal`), cioe' da una prova verificata dal server (claim di missione o sessione). Non esiste piu' un
# soggetto predefinito ne' una variabile d'ambiente che lo imposti (erano etichette dichiarate: un chiamante senza identita' diventava
# `owner`). Fail-closed: senza prova non si legge nulla; l'agente remoto non riceve nulla (ottiene solo artefatti gia' ammessi).
# Oltre alla classe, l'ammissione lega le FONTI richieste e le eventuali alternative ammesse (`allows_source`).
# LIMITE DICHIARATO: vedi `principal_admission` (codice ostile nello stesso processo non e' coperto).
PRINCIPAL_POLICY = {
    "owner": frozenset(SOURCE_KINDS),
    "authenticated_user": frozenset(),
    "service_delegate": frozenset(SOURCE_KINDS),      # Round P: le fonti ammesse sono quelle DELEGATE (sottoinsieme verificato da allows_source)
}
PREREQUISITE = ("serve un'ammissione autenticata (principal_admission.admit_from_claim con il claim di una missione, oppure "
                "admit_from_session con una sessione verificata): un'identita' dichiarata non basta e non c'e' piu' un soggetto predefinito")


class SourceDenied(Exception):
    """Fonte o soggetto non autorizzati. `reason` e' un codice stabile, mai un valore sensibile."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def authorize_principal(principal, *, full: bool = True) -> str:
    """Ammissione AUTENTICATA valida ORA e con almeno un tipo di fonte consentito; altrimenti SourceDenied. Nessun I/O sulle fonti.
    `None` = nessuna identita' (nessun ripiego su `owner`); una stringa o altra etichetta = identita' dichiarata, non autenticata.
    `full=False` salta solo la riverifica della prova alla fonte (cicli interni di un'operazione gia' verificata per intero)."""
    if principal is None:
        raise SourceDenied("PRINCIPAL_UNAUTHENTICATED")
    if not isinstance(principal, AdmittedPrincipal):
        raise SourceDenied("PRINCIPAL_DECLARED_NOT_AUTHENTICATED")
    try:
        principal.check(full=full)
    except AdmissionDenied as exc:
        raise SourceDenied("PRINCIPAL_" + exc.reason)
    who = principal.policy_class
    if who not in PRINCIPAL_POLICY or not PRINCIPAL_POLICY[who]:
        raise SourceDenied("PRINCIPAL_NOT_AUTHORIZED")
    return who


def _lex(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _lex_inside(path: str, root: str) -> Optional[tuple]:
    rel = os.path.relpath(path, root)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
        return None
    return tuple(part for part in rel.split(os.sep) if part not in ("", "."))


def source_roots() -> dict:
    """Radici per tipo di fonte. Il Vault e' quello canonico risolto da `vault_resolution` (configurazione, non contenuto)."""
    return {KIND_VAULT: vault_root(), KIND_SKILLS: ROOT / ".claude" / "skills", KIND_LEGACY: ROOT / "knowledge"}


def authorize_source(principal, path, *, full: bool = True) -> tuple:
    """(classe del soggetto, tipo di fonte, radice). Controllo lessicale, PRIMA di qualunque apertura o stat della fonte. Anche la
    fonte alternativa (indice storico) deve essere fra quelle ammesse dall'ammissione."""
    who = authorize_principal(principal, full=full)
    target = _lex(path)
    for kind, root in source_roots().items():
        parts = _lex_inside(target, _lex(root))
        if parts is None:
            continue
        if any(part in {_x.lower() if os.name == "nt" else _x for _x in _EXCLUDED_DIRS} or part in _EXCLUDED_DIRS for part in parts[:-1]):
            raise SourceDenied("SOURCE_IN_EXCLUDED_DIRECTORY")
        if kind not in PRINCIPAL_POLICY[who]:
            raise SourceDenied("SOURCE_KIND_NOT_ALLOWED_FOR_PRINCIPAL")
        if not principal.allows_source(kind, target):
            raise SourceDenied("SOURCE_NOT_IN_ADMISSION")           # fonte richiesta o alternativa non coperta dall'ammissione
        return who, kind, root
    raise SourceDenied("SOURCE_OUTSIDE_AUTHORIZED_ROOTS")


def _handle_final_path(fh) -> Optional[str]:
    """Percorso reale e FINALE del file aperto, ricavato dall'handle (segue symlink e junction): None se il sistema non lo consente."""
    try:
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
            k.GetFinalPathNameByHandleW.restype = wintypes.DWORD
            buf = ctypes.create_unicode_buffer(32768)
            n = k.GetFinalPathNameByHandleW(msvcrt.get_osfhandle(fh.fileno()), buf, len(buf), 0)
            if not n or n >= len(buf):
                return None
            out = buf.value
            if out.startswith("\\\\?\\UNC\\"):
                return "\\\\" + out[8:]
            return out[4:] if out.startswith("\\\\?\\") else out
        link = "/proc/self/fd/%d" % fh.fileno()
        return os.readlink(link) if os.path.exists(link) else None
    except (OSError, ValueError):
        return None


def _confined(final: Optional[str], root) -> bool:
    if final is None:
        return False
    return _lex_inside(os.path.normcase(os.path.abspath(final)), os.path.normcase(os.path.realpath(str(root)))) is not None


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


def read_source(path: Path, principal=None, *, _full: bool = True) -> dict:
    """Legge UNA fonte autorizzata e ne restituisce testo e provenienza: {text, sha256 (byte della FONTE ORIGINALE), bytes, source_kind,
    principal, confined, stable}. Solleva SourceDenied(reason) se la fonte non e' autorizzata, ammissibile, confinata o stabile.
    Ordine: autorizzazione lessicale (nessun I/O) -> ammissione -> apertura -> verifiche sull'handle -> due letture -> riverifica."""
    who, kind, root = authorize_source(principal, path, full=_full)     # 1. prima di qualunque I/O sulla fonte (e prova riverificata)
    admitted = _admit_identity(path)
    if admitted is None:
        raise SourceDenied("SOURCE_NOT_ADMISSIBLE")
    try:
        with _open_binary(path) as fh:
            before = os.fstat(fh.fileno())
            if (before.st_dev, before.st_ino) != admitted[:2] or not stat.S_ISREG(before.st_mode):
                raise SourceDenied("SOURCE_IDENTITY_CHANGED")            # la risorsa aperta non e' quella ammessa
            if before.st_nlink != 1:
                raise SourceDenied("SOURCE_HARDLINKED")                  # un secondo nome fisico puo' puntare fuori dalla radice
            if not _confined(_handle_final_path(fh), root):
                raise SourceDenied("SOURCE_NOT_CONFINED")                # percorso finale dell'handle fuori dalla radice (symlink, junction)
            first = fh.read(MAX_NOTE_BYTES + 1)
            if len(first) > MAX_NOTE_BYTES:
                raise SourceDenied("SOURCE_TOO_LARGE")
            fh.seek(0)
            second = fh.read(MAX_NOTE_BYTES + 1)
            after = os.fstat(fh.fileno())
    except SourceDenied:
        raise
    except OSError:
        raise SourceDenied("SOURCE_UNREADABLE")
    if first != second or len(first) != before.st_size or (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
        raise SourceDenied("SOURCE_UNSTABLE")                            # modificata durante la lettura
    again = _admit_identity(path)
    if again is None or again[:2] != admitted[:2]:
        raise SourceDenied("SOURCE_REPLACED_DURING_READ")
    authorize_principal(principal, full=_full)                           # 2. la prova vale ancora DOPO la lettura: se e' stata revocata il contenuto non esce
    return {"text": first.decode("utf-8", errors="ignore"), "sha256": hashlib.sha256(first).hexdigest(), "bytes": len(first),
            "source_kind": kind, "principal": who, "subject": principal.subject, "admission": principal.describe(),
            "confined": True, "stable": True}


def _read_admissible(path: Path, principal=None):
    """(testo, sha256 dei byte letti) oppure None se la fonte non e' autorizzata/ammissibile. Una sola lettura logica: hash e testo coincidono."""
    try:
        got = read_source(path, principal, _full=False)
    except SourceDenied:
        return None
    return got["text"], got["sha256"]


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


def _score_file(path: Path, terms: List[str], ids: Optional[List[str]] = None, principal=None) -> int:
    """Number of DISTINCT query terms present, not raw occurrence count -
    a single frequent word must never dominate over several distinct
    on-topic terms (see _STOPWORDS docstring for the concrete bug this
    fixes). Aggiunta MASTER-UNIFICATION-01: peso agli identificatori e ai termini
    nel titolo (ranking, non soglia)."""
    got = _read_admissible(path, principal)
    if got is None:
        return 0
    return _score_text(path, got[0].lower(), terms, ids or [])


def select_namespace(query: str, principal=None) -> Optional[str]:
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
    authorize_principal(principal)               # soggetto non autorizzato: nessuna scansione del filesystem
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
                score = _score_file(path, terms, ids, principal)
                if score > best_score:
                    best_namespace, best_score = namespace, score
    return best_namespace


def _relevant_passage(text: str, lower: str, terms: List[str]) -> str:
    """Keep the existing snippet length. Choose the window that contains the most query terms."""
    hits = []
    for term in terms:
        start = 0
        while True:
            found = lower.find(term, start)
            if found < 0:
                break
            hits.append(found)
            start = found + max(1, len(term))
    best_start = 0
    best_count = -1
    for index in hits or [0]:
        start = max(0, index - 80)
        window = lower[start:start + SNIPPET_CHARS]
        count = sum(1 for term in terms if term in window)
        if count > best_count:
            best_count = count
            best_start = start
    return text[best_start:best_start + SNIPPET_CHARS].strip()


def search_namespace(namespace: str, query: str, *, top_k: int = DEFAULT_TOP_K, integrity: bool = False, principal=None) -> List[dict]:
    """Top-k {title, source, snippet} within one namespace - never the
    whole namespace, never the whole vault."""
    authorize_principal(principal)
    terms = _query_terms(query)
    ids = _identifier_terms(query)
    if not terms and not ids:
        return []
    scored = []
    for directory in _namespace_dirs(namespace):
        if not directory.is_dir():
            continue
        for path in directory.glob("**/*.md"):
            try:
                got = read_source(path, principal, _full=False)         # la prova e' stata verificata per intero all'ingresso e lo sara' alla fine
            except SourceDenied:
                continue
            text, digest = got["text"], got["sha256"]
            lower = text.lower()
            score = _score_text(path, lower, terms, ids)
            if score <= 0:
                continue
            snippet = _relevant_passage(text, lower, [*terms, *ids])
            root_for_rel = ROOT if namespace == SKILLS_NAMESPACE else vault_root()
            epi = _EPI_RX.search(text[:2000])
            ver = _VER_RX.search(text[:2000])
            scored.append((score, path, snippet, root_for_rel, digest, epi.group(1) if epi else "UNLABELLED", ver.group(1) if ver else "UNVERSIONED", got))
    scored.sort(key=lambda item: -item[0])
    out = []
    for _, path, snippet, root_for_rel, digest, epi, ver, got in scored[:top_k]:
        item = {"title": path.stem, "source": str(path.relative_to(root_for_rel)).replace("\\", "/"), "snippet": snippet}
        if integrity:   # forma storica invariata di default; hash ed etichetta dalla STESSA lettura dello snippet
            item["sha256"] = digest              # digest dei byte della FONTE ORIGINALE letta (non dell'estratto)
            item["epistemic"] = epi
            item["source_version"] = ver         # `version:` dichiarata nel frontmatter, altrimenti UNVERSIONED
            item["excerpt_sha256"] = hashlib.sha256(snippet.encode("utf-8")).hexdigest()   # digest dell'ESTRATTO, distinto da `sha256`
            item["source_bytes"] = got["bytes"]
            item["source_kind"] = got["source_kind"]
            item["principal"] = got["principal"]
            item["subject"] = got["subject"]
            item["admission"] = got["admission"]          # provenienza: prova, missione, impronta della prova (mai il token)
            item["confined"], item["stable"] = got["confined"], got["stable"]
        out.append(item)
    authorize_principal(principal)                         # la prova vale ancora alla fine: se e' stata revocata nessun contenuto viene restituito
    return out


def build_context_pack(query: str, *, top_k: int = DEFAULT_TOP_K, integrity: bool = False, principal=None) -> dict:
    """Returns {"namespace": str|None, "notes": [...]} - notes is empty and
    namespace is None when nothing in the vault/skills matched the query.
    Pure read, bounded, never the full vault."""
    authorize_principal(principal)
    namespace = select_namespace(query, principal)
    if namespace is None:
        return {"namespace": None, "notes": []}
    return {"namespace": namespace, "notes": search_namespace(namespace, query, top_k=top_k, integrity=integrity, principal=principal)}
