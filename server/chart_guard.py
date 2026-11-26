"""CHART-REAL-DATA-V1 - guardia FAIL-CLOSED sulle finestre di dati accessibili al Chart.

Regole (decisione D2 del proprietario, 2026-11-27):
 * si possono mostrare SOLO partizioni esplicitamente classificate e AUTORIZZATE; l'autorizzazione e' un record (`chart_authorization.json`) legato per hash ai manifest canonici;
 * nessuna finestra e' autorizzata "per esclusione" (es. perche' precede il 2026-02-04);
 * le finestre sigillate (`final_holdout_seal_v1.json`), le finestre consumate e la validazione bloccata (`locked_validation`) non sono mai autorizzabili da questo record;
 * qualunque anomalia (file mancante, hash diverso, JSON illeggibile, dataset sconosciuto) = nessun accesso;
 * il controllo avviene a livello di segmento dello store (non solo di API), quindi vale anche per paginazione, aggregazioni multitimeframe, cache e replay;
 * le fonti restano separate: ogni dataset ha la propria voce; l'autorizzazione di un dataset non vale per un altro.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
from pathlib import Path

AUTH_FILE = Path(__file__).with_name("chart_authorization.json")
DEFAULT_CANON_DIR = Path(__file__).with_name("research_scripts") / "phase7"
CANON_FILES = ("partition_manifest_v1.json", "final_holdout_seal_v1.json", "partition_contract_v2.json")
NEVER_AUTHORIZABLE_SEGMENTS = {"final_holdout", "locked_validation"}


class PartitionDenied(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code + (": " + detail if detail else ""))
        self.code, self.detail = code, detail


def _day_start(s: str) -> int:
    return int(_dt.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=_dt.timezone.utc).timestamp())


def _iso(s: str) -> int:
    return int(_dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def _sha(p: Path) -> str:
    # normalizzazione dei fine riga: l'hash non deve dipendere da CRLF/LF (checkout Windows vs immagine Linux)
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class Guard:
    def __init__(self, auth_path: str | Path | None = None, canon_dir: str | Path | None = None):
        self.auth_path = Path(auth_path or os.environ.get("NEXUS_CHART_AUTH_FILE") or AUTH_FILE)
        self.canon_dir = Path(canon_dir or os.environ.get("NEXUS_CHART_PARTITION_DIR") or DEFAULT_CANON_DIR)
        self._windows: dict[str, list[tuple[int, int]]] = {}
        self._error: str | None = None
        self._load()

    # --------------------------------------------------------------- caricamento
    def _load(self) -> None:
        try:
            auth = json.loads(self.auth_path.read_text(encoding="utf-8"))
            if auth.get("schema") != "NEXUS_CHART_AUTHORIZATION_V1" or auth.get("authorized_by") != "owner":
                raise ValueError("AUTHORIZATION_RECORD_INVALID")
            ds = auth.get("datasets") or {}
            canon_cache: dict | None = None
            for dsid, rule in ds.items():
                kind = rule.get("kind")
                if kind == "EXPLICIT_WINDOWS":                       # dataset non soggetto a partizioni di ricerca (es. export XM gia' autorizzato)
                    self._windows[dsid] = [(_iso(a), _iso(b)) for a, b in rule["windows_utc"]]
                elif kind == "PHASE7_PARTITIONS":
                    if canon_cache is None:
                        canon_cache = self._canonical(auth)
                    wins = []
                    for name in rule["allowed_segment_names"]:
                        if name in NEVER_AUTHORIZABLE_SEGMENTS:
                            raise ValueError("SEGMENT_NEVER_AUTHORIZABLE:" + name)
                        seg = canon_cache["segments"].get(name)
                        if seg is None:
                            raise ValueError("SEGMENT_UNKNOWN:" + name)
                        a, b = _day_start(seg["declared_start"]), _day_start(seg["declared_end"]) + 86400
                        if a < canon_cache["seal_end"] and b > canon_cache["seal_start"]:
                            raise ValueError("SEGMENT_INTERSECTS_SEAL:" + name)
                        wins.append((a, b))
                    self._windows[dsid] = wins
                else:
                    raise ValueError("RULE_KIND_UNKNOWN:" + str(kind))
        except Exception as ex:                                       # fail-closed: nessuna finestra
            self._windows = {}
            self._error = "%s: %s" % (type(ex).__name__, ex)

    def _canonical(self, auth: dict) -> dict:
        bound = auth.get("bound_manifests") or {}
        for f in CANON_FILES:
            p = self.canon_dir / f
            if not p.is_file() or bound.get(f) != _sha(p):
                raise ValueError("CANONICAL_MANIFEST_MISSING_OR_CHANGED:" + f)
        pm = json.loads((self.canon_dir / "partition_manifest_v1.json").read_text(encoding="utf-8"))["payload"]
        seal = json.loads((self.canon_dir / "final_holdout_seal_v1.json").read_text(encoding="utf-8"))["payload"]
        seal = json.loads(seal) if isinstance(seal, str) else seal
        segs = {s["name"]: s for s in pm["segments"]}
        return {"segments": segs, "seal_start": _day_start(seal["date_range"]["start"]), "seal_end": _day_start(seal["date_range"]["end"]) + 86400}

    # --------------------------------------------------------------- API
    @property
    def error(self) -> str | None:
        return self._error

    def windows(self, dataset_id: str) -> list[tuple[int, int]]:
        return list(self._windows.get(dataset_id, []))

    def check(self, dataset_id: str, t0: int, t1: int) -> None:
        """Ammesso solo se [t0, t1) e' interamente dentro UNA finestra autorizzata. Altrimenti PartitionDenied (mai dati)."""
        if self._error:
            raise PartitionDenied("AUTHORIZATION_UNAVAILABLE", self._error)
        wins = self._windows.get(dataset_id)
        if not wins:
            raise PartitionDenied("DATASET_NOT_AUTHORIZED", dataset_id)
        if not any(a <= t0 and t1 <= b for a, b in wins):
            raise PartitionDenied("PARTITION_NOT_AUTHORIZED", "%s [%s,%s)" % (dataset_id, t0, t1))

    def clamp(self, dataset_id: str, t0: int, t1: int) -> tuple[int, int] | None:
        """Intersezione con la finestra autorizzata che contiene l'ultimo istante richiesto; None se vuota. Non serve a leggere: serve a dichiarare i limiti disponibili."""
        for a, b in self._windows.get(dataset_id, []):
            lo, hi = max(a, t0), min(b, t1)
            if lo < hi:
                return lo, hi
        return None
