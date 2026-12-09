"""NEXUS-CHART-FINAL-FIX-01 — provenienza dell'autore: l'identita' autenticata dell'importatore e' registrata; l'autore dichiarato e' conservato a parte e NON e' presentato come autenticato;
l'hash di export garantisce solo l'integrita' del documento. Verifica del comportamento effettivo (store e API reali), senza modificare il codice applicativo."""
import copy
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import chart_discovery as cd  # noqa: E402
import chart_geometry as cg  # noqa: E402
import test_chart_geometry as tg  # noqa: E402

T0 = 1_760_000_000
H4 = 14400


def event_body(**kw):
    b = {"name": "Inversione", "dataset_id": "DS1", "source": "TEST", "symbol": "gold", "clock_basis": "TERMINAL_CLOCK", "timeframe_observation": "H4", "outcome": "REVERSAL",
         "pivot": {"t": T0 + 10 * H4, "price": 2700.0, "kind": "HIGH"}, "origin": {"t": T0, "price": 2600.0}, "destination": {"t": T0 + 20 * H4, "price": 2650.0},
         "units": {"pip_size": 0.1, "point": 0.01, "tick_size": 0.01}}
    b.update(kw)
    return b


@pytest.fixture()
def gs(tmp_path):
    return cg.GeometryStore(str(tmp_path / "p.db"))


@pytest.fixture()
def alice_doc(gs):
    sid = gs.create_session("alice", "ricerca", "GOLD")["session_id"]
    g = gs.create_object("alice", sid, tg.diag())["geometry_id"]
    cd.DiscoveryStore(gs).create_event("alice", sid, event_body(geometries=[{"geometry_id": g, "timing": "BEFORE_EVENT_OBSERVABLE"}]))
    return sid, gs.export_session("alice", sid)


def forged(doc, mutate):
    d = copy.deepcopy(doc)
    mutate(d)
    d["sha256"] = cg.sha256_of({k: v for k, v in d.items() if k != "sha256"})        # hash ricalcolato: il documento e' "integro" ma il contenuto e' stato scritto da altri
    return d


def objs(gs, owner, sid):
    return gs.list_objects(owner, sid, include_archived=True)


def evs(gs, owner, sid):
    return cd.DiscoveryStore(gs).list_events(owner, sid)


# ------------------------------------------------------------------ 1. identita' dell'importatore registrata, autore dichiarato separato
def test_importer_identity_is_recorded_and_declared_author_kept_separately(gs, alice_doc):
    _sid, doc = alice_doc
    n = gs.import_session("bob", copy.deepcopy(doc))["session_id"]
    for o in objs(gs, "bob", n):
        assert (o["author"], o["imported_by"], o["author_verified"]) == ("alice", "bob", False)
    for e in evs(gs, "bob", n):
        assert (e["author"], e["imported_by"], e["author_verified"]) == ("alice", "bob", False)


# ------------------------------------------------------------------ 2. l'hash garantisce l'integrita', NON l'autore
def test_hash_does_not_authenticate_the_author_a_forged_author_is_accepted_but_flagged_unverified(gs, alice_doc):
    _sid, doc = alice_doc
    f = forged(doc, lambda d: (d["geometries"][0].__setitem__("author", "ceo"), d["events"][0].__setitem__("author", "ceo")))
    n = gs.import_session("mallory", f)["session_id"]                         # il documento e' integro (hash valido): viene accettato
    o, e = objs(gs, "mallory", n)[0], evs(gs, "mallory", n)[0]
    assert o["author"] == "ceo" and e["author"] == "ceo"                      # e' solo l'autore DICHIARATO nel file
    assert o["imported_by"] == "mallory" and e["imported_by"] == "mallory"    # l'identita' autenticata e' quella dell'importatore
    assert o["author_verified"] is False and e["author_verified"] is False   # mai presentato come autenticato


def test_tampering_without_recomputing_the_hash_is_rejected_and_leaves_nothing(gs, alice_doc):
    _sid, doc = alice_doc
    t = copy.deepcopy(doc)
    t["geometries"][0]["author"] = "ceo"
    before = len(gs.list_sessions("mallory"))
    with pytest.raises(cg.GeometryError) as e:
        gs.import_session("mallory", t)
    assert e.value.code == "IMPORT_HASH_MISMATCH"
    assert len(gs.list_sessions("mallory")) == before


def test_export_document_makes_no_provenance_claim_the_hash_covers_integrity_only(alice_doc):
    _sid, doc = alice_doc
    assert set(doc) == {"schema", "session", "layers", "geometries", "events", "research", "sha256"}      # nessun campo "verificato/autenticato" a livello di documento
    assert len(doc["sha256"]) == 64
    assert doc["sha256"] == cg.sha256_of({k: v for k, v in doc.items() if k != "sha256"})


# ------------------------------------------------------------------ 3. i campi di provenienza nel file non possono essere imposti
def test_provenance_fields_claimed_inside_the_file_are_ignored(gs, alice_doc):
    _sid, doc = alice_doc
    def claim(d):
        d["geometries"][0].update({"imported_by": "someone-else", "author_verified": True})
        d["events"][0].update({"imported_by": "someone-else", "author_verified": True})
    n = gs.import_session("bob", forged(doc, claim))["session_id"]
    for x in (objs(gs, "bob", n)[0], evs(gs, "bob", n)[0]):
        assert x["imported_by"] == "bob" and x["author_verified"] is False


def test_importing_ones_own_export_is_still_marked_unverified_conservative(gs, alice_doc):
    _sid, doc = alice_doc
    n = gs.import_session("alice", copy.deepcopy(doc))["session_id"]
    o = objs(gs, "alice", n)[0]
    assert o["imported_by"] == "alice" and o["author_verified"] is False


def test_re_export_and_re_import_keeps_original_declared_author_but_not_the_intermediate_importer(gs, alice_doc):
    """LIMITE DICHIARATO: la catena di custodia non e' conservata oltre l'ultimo importatore; l'autore originale dichiarato resta, e non e' mai verificato."""
    _sid, doc = alice_doc
    n_bob = gs.import_session("bob", copy.deepcopy(doc))["session_id"]
    doc2 = gs.export_session("bob", n_bob)
    n_carol = gs.import_session("carol", doc2)["session_id"]
    o = objs(gs, "carol", n_carol)[0]
    assert o["author"] == "alice" and o["imported_by"] == "carol" and o["author_verified"] is False


# ------------------------------------------------------------------ 4. la provenienza sopravvive alle modifiche
def test_provenance_survives_edit_lock_archive_and_restore(gs, alice_doc):
    _sid, doc = alice_doc
    n = gs.import_session("bob", copy.deepcopy(doc))["session_id"]
    o = objs(gs, "bob", n)[0]
    u = gs.update_object("bob", n, o["geometry_id"], {"name": "rinominata"}, o["revision"])
    assert (u["author"], u["imported_by"], u["author_verified"]) == ("alice", "bob", False)
    a = gs.archive_object("bob", n, o["geometry_id"], u["revision"])
    assert (a["author"], a["imported_by"]) == ("alice", "bob")
    e = evs(gs, "bob", n)[0]
    e2 = cd.DiscoveryStore(gs).update_event("bob", n, e["event_id"], {"name": "rinominato"}, e["revision"])
    assert (e2["author"], e2["imported_by"], e2["author_verified"]) == ("alice", "bob", False)


# ------------------------------------------------------------------ 5. gli oggetti creati localmente sono autenticati e il client non puo' dichiarare la provenienza
def test_locally_created_objects_are_authenticated_and_client_cannot_set_provenance(gs):
    sid = gs.create_session("alice", "s", "GOLD")["session_id"]
    ok = gs.create_object("alice", sid, tg.diag())
    assert (ok["author"], ok["imported_by"], ok["author_verified"]) == ("alice", None, True)
    for field in ("author", "imported_by", "author_verified"):
        with pytest.raises(cg.GeometryError) as e:
            gs.create_object("alice", sid, dict(tg.diag(), **{field: "x"}))
        assert e.value.code in ("UNKNOWN_FIELD", "INVALID_FIELD"), field
    for field in ("author", "imported_by", "author_verified"):
        with pytest.raises(cg.GeometryError):
            cd.DiscoveryStore(gs).create_event("alice", sid, event_body(**{field: "x"}))


# ------------------------------------------------------------------ 6. API reali: l'importatore e' l'utente AUTENTICATO della richiesta
def test_api_importer_is_the_authenticated_user_and_forged_author_is_never_verified():
    B = "/api/chart/geometry"
    steps = [
        {"m": "POST", "p": B + "/sessions", "b": {"name": "A1", "symbol": "XAUUSD"}, "save": {"sid": "session_id"}},
        {"m": "POST", "p": B + "/sessions/{sid}/objects", "b": tg.diag(semantic={"class": "DIAG_BUY"})},
        {"m": "GET", "p": B + "/sessions/{sid}/export"},
    ]
    doc = tg.run_api(steps)[2][1]
    f = forged(doc, lambda d: d["geometries"][0].__setitem__("author", "ceo@example.invalid"))
    r = tg.run_api(steps + [
        {"m": "POST", "p": B + "/import", "b": f, "as": "other", "save": {"nsid": "session_id"}},
        {"m": "GET", "p": B + "/sessions/{nsid}", "as": "other"},
        {"m": "GET", "p": B + "/sessions/{sid}"},
    ])
    assert r[3][0] == 200
    imported = r[4][1]["geometries"][0]
    assert imported["author"] == "ceo@example.invalid"                          # dichiarato dal file
    assert imported["imported_by"] == "other-user@local"                        # autenticato: il token della richiesta, non il file
    assert imported["author_verified"] is False
    original = r[5][1]["geometries"][0]
    assert original["author_verified"] is True and original["imported_by"] is None
