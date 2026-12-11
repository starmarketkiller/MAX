"""Round N F02 - autorizzazione EFFETTIVA all'ultimo confine di invio dell'Analyst. Nessuna chiamata a provider: `openai` e' un finto che registra.
Prove: invocazione diretta senza riserva rifiutata; riserva falsificata (non nel registro) rifiutata; byte su report+domanda; revoca, modifica e
scadenza tra riserva e invio; endpoint effettivo, client con base_url esplicito e senza retry; riserve distinte dai tentativi; concorrenza."""
import json
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pytest  # noqa: E402

from test_backtest_analyst_round_m import NOW, Q, REPORT, _grant, ag, ba, call, env  # noqa: E402,F401  (env e' una fixture riusata)

import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from admission_helper import analyst_principal as _AP  # noqa: E402  Round O F02: ammissione di sessione per utente

SERVER = Path(__file__).resolve().parents[1]


def _reserve(report=REPORT, question=None, user="alice", tokens=800):
    res, why = ag.reserve(principal=_AP(user), report=report, destination=ba.DESTINATION, requested_max_tokens=tokens, question=question)
    assert res is not None, why
    return res


def _analyze(res, report=REPORT, question=None, **kw):
    return ba.analyze(report, question=question, authorize_transmission=True, authorize_spend=True, reservation=res, **kw, principal=_AP(res))


# ---------------- ultimo confine: niente invocazione diretta senza prova di approvazione
def test_direct_invocation_without_reservation_is_refused_even_with_both_flags(env):
    env.write([_grant()])
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True)
    assert out is None and err.startswith("Autorizzazione") and env.built == [] and env.created == []


@pytest.mark.parametrize("fake", [None, "G1", {"grant_id": "G1"}, object(), True])
def test_a_non_reservation_object_is_refused(env, fake):
    env.write([_grant()])
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=fake, principal=_AP(fake))
    assert out is None and err.startswith("Autorizzazione") and env.built == []


def test_forged_reservation_not_in_the_server_ledger_is_refused(env):
    env.write([_grant()])
    forged = ag.Reservation("f" * 32, "G1", ag.grant_fingerprint(_grant()), "alice", ag.payload_digest(REPORT, None), ba.DESTINATION, 1500, 4096)
    out, err = _analyze(forged)
    assert out is None and ag.NO_RESERVATION in err and env.built == [] and ag.attempts_used(grant_id="G1") == 0


def test_reservation_of_another_subject_or_content_cannot_be_reused(env):
    env.write([_grant(), _grant(grant_id="G2", subject="bob")])
    res = _reserve()
    swapped = ag.Reservation(res.reservation_id, res.grant_id, res.grant_sha256, "bob", res.payload_sha256, res.destination, res.max_output_tokens, res.max_input_bytes)
    out, err = _analyze(swapped)
    assert out is None and ag.NO_RESERVATION in err and env.built == []


# ---------------- byte sull'INTERO contenuto autorizzato
def test_byte_limit_counts_report_plus_question(env):
    only_report = ag.input_size(REPORT, None)
    with_q = ag.input_size(REPORT, Q)
    assert with_q > only_report
    env.write([_grant(max_input_bytes=only_report, question_sha256=ag.question_digest(Q))])
    res, why = ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800, question=Q)
    assert res is None and why == ag.SPEND_INPUT
    env.write([_grant(max_input_bytes=with_q, question_sha256=ag.question_digest(Q))])
    assert ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800, question=Q)[0] is not None


def test_transmitted_bytes_are_those_of_the_content_actually_sent(env):
    env.write([_grant(question_sha256=ag.question_digest(Q))])
    out, err = _analyze(_reserve(question=Q), question=Q)
    assert err is None
    led = [json.loads(x) for x in Path(os.environ[ag.GRANTS_ENV] + ".ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    att = [r for r in led if r["kind"] == "attempt"]
    assert len(att) == 1 and att[0]["transmitted_bytes"] == len(REPORT.encode()) + len(ag.normalize_question(Q).encode())


def test_last_boundary_rechecks_the_byte_limit_with_what_is_really_sent(env):
    big = "R" * 70000                                           # analyze() tronca a 60000 caratteri: i byte contati sono quelli trasmessi
    env.write([_grant(report_sha256=ag.report_digest(big), max_input_bytes=100000)])
    res = _reserve(report=big)
    out, err = _analyze(res, report=big)
    assert err is None
    att = [json.loads(x) for x in Path(os.environ[ag.GRANTS_ENV] + ".ledger.jsonl").read_text(encoding="utf-8").splitlines()][-1]
    assert att["kind"] == "attempt" and att["transmitted_bytes"] == 60000


# ---------------- revoca, modifica e scadenza TRA riserva e invio
def test_grant_revoked_after_reservation_blocks_the_send(env):
    env.write([_grant()])
    res = _reserve()
    env.write([])                                               # revoca: la concessione sparisce dal file
    out, err = _analyze(res)
    assert out is None and ag.REVOKED in err and env.built == [] and ag.attempts_used(grant_id="G1") == 0


def test_grant_modified_after_reservation_blocks_the_send(env):
    env.write([_grant()])
    res = _reserve()
    env.write([_grant(max_calls=99)])                           # stessa id, contenuto diverso: la riserva non e' piu' valida
    out, err = _analyze(res)
    assert out is None and ag.REVOKED in err and env.built == []


def test_grant_expired_between_reservation_and_attempt_blocks_the_send(env):
    env.write([_grant(expires_at=NOW + 50)])
    res = _reserve()
    env.mp.setattr(ag.time, "time", lambda: NOW + 60)
    out, err = _analyze(res)
    assert out is None and ag.EXPIRED in err and env.built == []


def test_reserve_rereads_the_grant_file_under_lock_so_a_revoked_grant_gets_no_reservation(env):
    env.write([_grant()])
    grant, code = ag.verify(subject="alice", report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    assert grant is not None and code == ag.OK
    env.write([])                                               # revocata DOPO la verifica, PRIMA della riserva
    assert ag.consume(grant, subject="alice", report=REPORT) is False
    assert ag.calls_used("G1") == 0
    assert ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)[0] is None


# ---------------- destinazione effettiva, endpoint, retry
def test_client_is_built_with_explicit_endpoint_and_no_retries(env):
    env.write([_grant()])
    assert _analyze(_reserve())[1] is None
    assert env.built[0]["base_url"] == "https://api.openai.com/v1" and env.built[0]["max_retries"] == 0


@pytest.mark.parametrize("value", ["http://api.openai.com/v1", "https://api.openai.com:8443/v1", "https://api.openai.com/other", "https://user:pw@api.openai.com/v1",
                                   "https://api.openai.com/v1?x=1", "https://api.openai.com.evil.example/v1", "https://api.openai.com@evil.example/v1"])
def test_effective_endpoint_must_match_scheme_port_path_and_host(env, value):
    env.write([_grant()])
    res = _reserve()
    env.mp.setenv("OPENAI_BASE_URL", value)
    out, err = _analyze(res)
    assert out is None and err.startswith("Autorizzazione") and env.built == [] and ag.attempts_used(grant_id="G1") == 0


def test_explicit_default_endpoint_variants_are_accepted(env):
    env.write([_grant()])
    env.mp.setenv("OPENAI_BASE_URL", "https://API.openai.com:443/v1/")
    assert _analyze(_reserve())[1] is None and env.built[0]["base_url"] == "https://api.openai.com/v1"


def test_begin_attempt_itself_rejects_a_different_endpoint_host(env):
    env.write([_grant()])
    res = _reserve()
    ok, code = ag.begin_attempt(res, report=REPORT, question=None, max_tokens=800, transmitted_bytes=len(REPORT), request_bytes=len(REPORT) + 500, endpoint_host="evil.example", endpoint_url="https://evil.example/v1", principal=_AP(res))
    assert ok is False and code == ag.ENDPOINT_DENIED and ag.attempts_used(grant_id="G1") == 0


def test_begin_attempt_rejects_more_tokens_than_the_grant_and_more_bytes(env):
    env.write([_grant(max_output_tokens=900, max_input_bytes=200)])
    res = _reserve(tokens=800)
    assert ag.begin_attempt(res, report=REPORT, question=None, max_tokens=901, transmitted_bytes=10, request_bytes=600, endpoint_host=ba.DESTINATION, endpoint_url="https://api.openai.com/v1", principal=_AP(res))[1] == ag.SPEND_TOKENS
    assert ag.begin_attempt(res, report=REPORT, question=None, max_tokens=800, transmitted_bytes=201, request_bytes=700, endpoint_host=ba.DESTINATION, endpoint_url="https://api.openai.com/v1", principal=_AP(res))[1] == ag.SPEND_INPUT
    assert ag.attempts_used(grant_id="G1") == 0


# ---------------- riserve distinte dai tentativi
def test_one_reservation_allows_one_attempt_only(env):
    env.write([_grant(max_calls=3)])
    res = _reserve()
    assert _analyze(res)[1] is None
    out, err = _analyze(res)                                    # secondo invio con la stessa riserva
    assert out is None and ag.ATTEMPT_LIMIT in err and len(env.created) == 1
    assert ag.calls_used("G1") == 1 and ag.attempts_used(reservation_id=res.reservation_id) == 1


def test_reservations_and_attempts_are_counted_separately(env):
    env.write([_grant(max_calls=3)])
    r1, r2 = _reserve(), _reserve()
    assert ag.calls_used("G1") == 2 and ag.attempts_used(grant_id="G1") == 0        # due riserve, nessun invio
    _analyze(r1)
    assert ag.calls_used("G1") == 2 and ag.attempts_used(grant_id="G1") == 1
    _analyze(r2)
    assert ag.calls_used("G1") == 2 and ag.attempts_used(grant_id="G1") == 2


def test_call_limit_is_enforced_on_reservations(env):
    env.write([_grant(max_calls=2)])
    _reserve(); _reserve()
    res, why = ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    assert res is None and why == ag.SPEND_CALLS


def test_a_failed_send_does_not_refund_nor_allow_a_silent_retry(env):
    env.write([_grant(max_calls=3)])
    res = _reserve()

    def boom(self, **k):
        raise RuntimeError("rete")
    env.mp.setattr(type(env.built) and sys.modules["openai"].OpenAI, "_create", boom)
    out, err = _analyze(res)
    assert out is None and err.startswith("OpenAI:") and ag.attempts_used(reservation_id=res.reservation_id) == 1
    assert _analyze(res)[1] and ag.ATTEMPT_LIMIT in _analyze(res)[1]


def test_legacy_ledger_records_without_kind_count_as_reservations(env):
    env.write([_grant(max_calls=1)])
    Path(os.environ[ag.GRANTS_ENV] + ".ledger.jsonl").write_text(json.dumps({"grant_id": "G1", "subject": "alice", "at": NOW}) + "\n", encoding="utf-8")
    assert ag.calls_used("G1") == 1
    assert ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)[1] == ag.SPEND_CALLS


# ---------------- concorrenza (stesso lock con identita' della telemetria)
def test_threads_cannot_overbook_a_grant(env):
    env.write([_grant(max_calls=3)])
    got, lock = [], threading.Lock()

    def worker():
        r, _w = ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
        with lock:
            got.append(r)
    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sum(1 for r in got if r is not None) == 3 and ag.calls_used("G1") == 3


def test_real_processes_cannot_overbook_a_grant(env, tmp_path):
    env.write([_grant(max_calls=4)])
    script = textwrap.dedent('''
        import os, sys, time
        sys.path.insert(0, %r)
        sys.path.insert(0, %r)
        from agents import analyst_grants as ag
        from admission_helper import analyst_principal as _AP
        ag.time.time = lambda: %d
        r, _w = ag.reserve(principal=_AP("alice"), report=%r, destination="api.openai.com", requested_max_tokens=800)
        print("1" if r is not None else "0")
    ''' % (str(SERVER), str(SERVER / 'tests'), NOW, REPORT))
    e = dict(os.environ)
    procs = [subprocess.Popen([sys.executable, "-I", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e) for _ in range(8)]
    outs = [p.communicate(timeout=120) for p in procs]
    assert [p.returncode for p in procs] == [0] * 8, [o[1] for o in outs]
    assert sum(int(o[0].strip()) for o in outs) == 4 and ag.calls_used("G1") == 4


# ---------------- Analyst resta spento di default, nessun grant implicito
def test_analyst_is_disabled_by_default_and_without_grants_nothing_is_reserved(env, monkeypatch):
    monkeypatch.delenv("NEXUS_BACKTEST_ANALYST_ENABLED", raising=False)
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=None, principal=_AP(None))
    assert out is None and "disabilitato" in err and env.built == []
    monkeypatch.delenv(ag.GRANTS_ENV, raising=False)
    assert ag.reserve(principal=_AP("alice"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800) == (None, ag.NO_STORE)
