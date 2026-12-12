"""Round R - qualificazione ISOLATA della delega di servizio (VEGETA Round Q: «nessuna costruzione produttiva trovata; credenziale al portatore;
deposito/autenticazione del servizio non attestati»). Questo file NON attiva nulla: prova che l'attivazione NON esiste nel codice di produzione
e che il confine di non-attivazione e' osservabile, cosi' una futura attivazione sara' un cambiamento visibile e non silenzioso."""
import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SERVER = Path(__file__).resolve().parents[1]
DEFINITION = SERVER / "jarvis_v1" / "service_credential.py"


def scan_activation(source: str) -> list:
    """Cerca nel sorgente: costruzione di `ServiceCredential(...)`, chiamata di `attach_service_credential(...)`, o un argomento
    `service_credential=<non None>` in una chiamata. Un default `=None` in una DEFINIZIONE di funzione non e' un'attivazione."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
        if name == "ServiceCredential":
            out.append(("construct", node.lineno))
        elif name == "attach_service_credential":
            out.append(("attach", node.lineno))
        for kw in node.keywords:
            if kw.arg == "service_credential" and not (isinstance(kw.value, ast.Constant) and kw.value.value is None):
                out.append(("inject", node.lineno))
    return out


def production_files():
    for p in SERVER.rglob("*.py"):
        rel = p.relative_to(SERVER).parts
        if "tests" in rel or "__pycache__" in rel or p == DEFINITION:
            continue
        yield p


# ----------------------------------------------------------------- l'analizzatore stesso (positivi e negativi sintetici)
@pytest.mark.parametrize("src,kind", [
    ("c = ServiceCredential(store, 's')", "construct"),
    ("import m\nc = m.ServiceCredential(store, 's')", "construct"),
    ("svc.attach_service_credential(c)", "attach"),
    ("OperationalCycle(a, service_credential=cred)", "inject"),
    ("OperationalCycle(a, service_credential=make())", "inject"),
])
def test_r_deleg_the_scanner_flags_every_form_of_activation(src, kind):
    assert [k for k, _ in scan_activation(src)] == [kind]


@pytest.mark.parametrize("src", [
    "def f(service_credential=None):\n    return service_credential",
    "class C:\n    def __init__(self, service_credential=None):\n        self._service_credential = service_credential",
    "OperationalCycle(a, service_credential=None)",
    "x = self._service_credential",
])
def test_r_deleg_the_scanner_ignores_definitions_defaults_and_reads(src):
    assert scan_activation(src) == []


# ----------------------------------------------------------------- il codice di produzione
def test_r_deleg_no_production_module_constructs_attaches_or_injects_a_service_credential():
    found = {}
    scanned = 0
    for p in production_files():
        scanned += 1
        hits = scan_activation(p.read_text(encoding="utf-8", errors="replace"))
        if hits:
            found[str(p.relative_to(SERVER)).replace("\\", "/")] = hits
    assert scanned > 100, "il perimetro della scansione e' troppo piccolo: la regola non proverebbe nulla"
    assert found == {}, "ATTIVAZIONE PRODUTTIVA della delega trovata (richiede l'autorizzazione dell'Owner): %r" % (found,)


def test_r_deleg_the_two_wired_paths_accept_a_credential_but_default_to_none():
    import inspect
    from jarvis_v1.operational_cycle import OperationalCycle
    from jarvis_v1.service import JarvisService
    assert inspect.signature(OperationalCycle.__init__).parameters["service_credential"].default is None
    assert JarvisService._service_credential is None                      # attributo di classe: nessuna credenziale finche' qualcuno non la collega


def test_r_deleg_the_credential_is_a_bearer_secret_and_says_so_it_is_not_an_authenticated_deposit():
    """Limite dichiarato, non nascosto: chi possiede l'oggetto ServiceCredential possiede la delega. Non e' un deposito autenticato del servizio."""
    doc = (DEFINITION.read_text(encoding="utf-8") or "")
    assert "portatore" in doc.lower() or "bearer" in doc.lower(), "il limite «segreto al portatore» deve essere scritto nel modulo"
