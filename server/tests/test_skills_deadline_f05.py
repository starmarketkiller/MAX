"""F05 (VEGETA 24fbb850e7): la scadenza e' UNA e vale per tutte le sorgenti E va ricontrollata prima della risposta.
Una sorgente che sfora il tetto durante l'ULTIMA operazione non puo' produrre un risultato presentato come completo."""
from __future__ import annotations

import time

import pytest

from jarvis_v1.awareness import skills as sk
from jarvis_v1.awareness.skills import get_nexus_status, list_active_missions
from test_jv08_awareness import NOW, blocked_queue, grant, tree


def _slow(seconds, inner=sk.default_reader):
    def reader(path, timeout_s):
        text = inner(path, timeout_s)
        time.sleep(seconds)           # la lettura riesce ma sfora il tetto residuo
        return text
    return reader


def test_decorator_rechecks_the_deadline_after_the_last_operation():
    @sk._deadlined
    def one_read(*, reader):
        reader("x", 1.0)              # unica lettura: parte entro il tetto, lo supera
        return {"state": "AVAILABLE", "limits": [], "ok": True}

    out = one_read(deadline=time.monotonic() + 0.05, reader=lambda p, t: time.sleep(0.2) or "ok")
    assert out["state"] == "UNAVAILABLE" and "DEADLINE" in out["limits"] and out["ok"] is False


def test_decorator_within_deadline_is_untouched():
    @sk._deadlined
    def one_read(*, reader):
        reader("x", 1.0)
        return {"state": "AVAILABLE", "limits": [], "ok": True}

    out = one_read(deadline=time.monotonic() + 5, reader=lambda p, t: "ok")
    assert out == {"state": "AVAILABLE", "limits": [], "ok": True}


def test_non_dict_result_is_never_rewritten_by_the_deadline_check():
    @sk._deadlined
    def listy(*, reader):
        time.sleep(0.1)
        return [1, 2]

    assert listy(deadline=time.monotonic() + 0.01) == [1, 2]


def test_list_active_missions_overshooting_the_deadline_is_unavailable(tmp_path):
    root = tree(tmp_path, queue=blocked_queue())
    out = list_active_missions(grant("list_active_missions"), root, now=NOW, deadline=time.monotonic() + 0.1, reader=_slow(0.3))
    assert out["state"] == "UNAVAILABLE" and "DEADLINE" in out["limits"] and out["ok"] is False


def test_get_nexus_status_slow_probe_past_the_deadline_is_not_returned(tmp_path):
    root = tree(tmp_path, queue=blocked_queue())

    reached = []

    def slow_probe(timeout_s):
        reached.append(timeout_s)
        time.sleep(2.6)               # risponde normalmente, ma oltre il tetto assoluto (deadline +2,0 s)
        return {"reachable": True, "ollama_reachable": True}
    with pytest.raises(TimeoutError, match="DEADLINE"):
        get_nexus_status(grant("get_nexus_status"), root, now=NOW, health_probe=slow_probe, deadline=time.monotonic() + 2.0)
    assert reached, "la sonda non e' stata raggiunta: il test sarebbe vacuo"


def test_get_nexus_status_within_deadline_still_answers(tmp_path):
    root = tree(tmp_path, queue=blocked_queue())
    out = get_nexus_status(grant("get_nexus_status"), root, now=NOW, health_probe=lambda t: {"reachable": True, "ollama_reachable": True},
                           deadline=time.monotonic() + 10)
    assert out["state"] in {"AVAILABLE", "LAST_KNOWN"} and "DEADLINE" not in out["limits"]
