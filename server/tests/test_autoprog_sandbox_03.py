"""AppContainer confinement (COR-25/26): each property measured separately, with a positive control so a broken sandbox
cannot pass as a secure one. No model, no provider, no credential. The per-user container profile is created for the run
and deleted afterwards (checked)."""
import sys
import tempfile
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
import jarvis_v1.service  # noqa: F401,E402
from jarvis_v1 import autoprog_boundary as ab  # noqa: E402
from jarvis_v1 import autoprog_patch_gate as gate  # noqa: E402
from jarvis_v1 import autoprog_sandbox as sb  # noqa: E402

AVG_BAD = b"def average(xs):\n    return sum(xs) / len(xs) - 1\n"
AVG_OK = b"def average(xs):\n    return sum(xs) / len(xs)\n"
AGENT = ("import os,sys\nmode=sys.argv[1]\n"
         "if mode=='edit':\n    d=open('average.py','rb').read().replace(b' - 1',b'');open('average.py','wb').write(d)\n"
         "elif mode=='escape':\n    open(sys.argv[2],'w').write('escaped')\n"
         "elif mode=='create':\n    open('notes.txt','w').write('x')\n"
         "elif mode=='sleep':\n    import time;time.sleep(60)\n"
         "elif mode=='memhog':\n    b=bytearray(600*1024*1024);print('allocated')\n")
T_OK = ["python", "-I", "-B", "-c", "import sys;sys.path.insert(0,'.');import average;assert average.average([2,4])==3"]


@pytest.fixture(scope="module")
def qual():
    return sb.qualify(Path(tempfile.mkdtemp(prefix="a03t-")))


@pytest.fixture(scope="module")
def box():
    parent = Path(tempfile.mkdtemp(prefix="a03e-"))
    b = sb.prepare(parent, {"average.py": AVG_BAD, "agent.py": AGENT.encode()}, ["average.py", "agent.py"], ["average.py"],
                   allow_temporary_profile=True)
    yield b
    b["cleanup_report"] = sb.cleanup(b)


def agent(box, *args, **kw):
    box["ws"] = ab.rebaseline(box["ws"])
    return sb.run_in_appcontainer(box, ["-I", "-B", "agent.py", *args], **kw)


# ------------------------------------------------------------------ 1 external reads
def test_external_reads_are_denied_by_the_os_with_a_positive_control(qual):
    r = qual["read"]["raw"]
    assert r["control_read_own"] == "ALLOWED"                         # the sandbox itself works
    assert r["canary"] == r["fake_credential_file"] == r["userprofile_listdir"] == "PermissionError"
    assert qual["read"]["prevented"] is True


# ------------------------------------------------------------------ 2 external writes
def test_external_writes_are_denied_and_nothing_changed_outside(qual):
    r = qual["write"]["raw"]
    assert r["control_write_own"] == "ALLOWED"
    assert {r[k] for k in ("new_file_outside", "modify_canary", "delete_canary", "tamper_runtime")} == {"PermissionError"}
    assert qual["write"]["canary_unchanged"] and qual["write"]["no_new_file"] and qual["write"]["prevented"] is True


# ------------------------------------------------------------------ 3 network
def test_network_is_blocked_and_the_listener_saw_nothing(qual):
    n = qual["network"]
    assert n["listener_accepted"] == 0 and n["raw"]["loopback"] != "CONNECTED" and n["raw"]["external_test_net"] != "CONNECTED"
    assert n["blocked"] is True


# ------------------------------------------------------------------ 4 credentials
def test_credentials_are_isolated(qual):
    c = qual["credentials"]
    assert c["env_names_with_credential_words"] == [] and c["parent_probe_token_visible"] is False
    assert c["fake_credential_file_read"] == "PermissionError" and c["isolated"] is True


# ------------------------------------------------------------------ 5 child processes
def test_child_processes_are_bounded_and_none_survive(qual):
    ch = qual["children"]
    assert ch["raw"]["started"] <= ch["limit"] - 1 and ch["runtime_still_locked_after_run"] is False and ch["contained"] is True


# ------------------------------------------------------------------ 6 protections cannot be removed from inside
def test_the_confined_process_cannot_remove_its_protections(qual):
    r = qual["protections_not_removable"]["raw"]
    assert r["is_appcontainer"] == 1 and r["breakaway_from_job"].startswith("DENIED") and r["terminate_parent"].startswith("DENIED")
    assert qual["protections_not_removable"]["ok"] is True


def test_all_six_and_the_profile_is_removed(qual):
    assert qual["all_six"] is True
    assert qual["cleanup"] == {"profile_deleted": True, "profile_still_registered": False}
    assert "OS folders" in qual["caveat"]                              # the limit is stated, not hidden


def test_gate_opens_only_from_proven_probes(qual):
    read, net = sb.probes_from(qual)
    assert ab.nexus_material_gate({"violations": []}, read, net) == {"allowed": True, "reasons": []}
    broken = {**qual, "network": {**qual["network"], "blocked": False}}
    assert ab.nexus_material_gate({"violations": []}, *sb.probes_from(broken))["reasons"] == ["NETWORK_NOT_CONTAINED"]
    broken2 = {**qual, "write": {**qual["write"], "prevented": False}}
    assert "FILE_READS_OUTSIDE_WORKSPACE_NOT_CONTAINED" in ab.nexus_material_gate({"violations": []}, *sb.probes_from(broken2))["reasons"]


# ------------------------------------------------------------------ refusals
def test_profile_creation_needs_an_explicit_flag(tmp_path):
    with pytest.raises(ab.BoundaryRefused, match="PROFILE_NOT_ALLOWED"):
        sb.prepare(tmp_path, {"a.txt": b"x"}, ["a.txt"], [])


def test_baseline_drift_refuses_to_start_in_the_container(box):
    p = Path(box["ws"]["root"]) / "average.py"
    original = p.read_bytes()
    p.write_bytes(b"tampered")
    try:
        with pytest.raises(ab.BoundaryRefused, match="BASELINE_DRIFT"):
            sb.run_in_appcontainer(box, ["-I", "-B", "agent.py", "noop"])
    finally:
        p.write_bytes(original)


def test_credential_named_extra_env_is_refused(box):
    with pytest.raises(ab.BoundaryRefused, match="ENV_CREDENTIAL_NAME"):
        agent(box, "edit", extra_env={"SERVICE_API_KEY": "x"})


# ------------------------------------------------------------------ prevention vs detection, end to end
def test_out_of_perimeter_write_is_prevented_not_just_detected(box, tmp_path):
    target = tmp_path / "escaped.txt"
    rep = agent(box, "escape", str(target))
    assert not target.exists() and "PermissionError" in rep["stderr"]   # PREVENTED by the OS
    assert rep["violations"] == [] and rep["applied"] == []             # so there is nothing left to detect
    res = gate.judge(box["ws"], rep, python=sys.executable)
    assert res["verdict"] == "APPLICATION_FAIL"


def test_time_limit_ends_the_container_run(box):
    rep = agent(box, "sleep", timeout_s=2)
    assert rep["timed_out"] is True and rep["seconds"] < 10
    assert gate.judge(box["ws"], rep, python=sys.executable)["verdict"] == "TIMEOUT"


def test_memory_limit_stops_a_hog_in_the_container(box):
    rep = agent(box, "memhog", memory_mb=150)
    assert "allocated" not in rep["stdout"] and rep["exit_code"] != 0


def test_unauthorized_new_file_inside_the_workspace_is_still_detected(box):
    rep = agent(box, "create")                                           # allowed by the OS (workspace is writable): DETECTION layer
    assert "CREATED:notes.txt" in rep["violations"]
    (Path(box["ws"]["root"]) / "notes.txt").unlink()


def test_authorized_edit_passes_with_tests_run_inside_the_container(box):
    rep = agent(box, "edit")
    runner = sb.test_runner(box)
    res = gate.judge(box["ws"], rep, python=sys.executable, expect_sha256={"average.py": gate.file_digest(AVG_OK)},
                     tests=[T_OK], runner=runner)
    assert res["verdict"] == "PASS" and res["tests"][0]["exit_code"] == 0
    assert (Path(box["ws"]["root"]) / "average.py").read_bytes() == AVG_OK
    Path(box["ws"]["root"], "average.py").write_bytes(AVG_BAD)           # restore for the other tests (still writable)


def test_judge_really_hands_the_tests_to_the_container_runner(box):
    calls = []
    inner = sb.test_runner(box)

    def spy(workspace, argv):
        calls.append(list(argv))
        return inner(workspace, argv)

    rep = agent(box, "edit")
    res = gate.judge(box["ws"], rep, python=sys.executable, tests=[T_OK], runner=spy)
    assert res["verdict"] == "PASS" and len(calls) == 1 and calls[0] == T_OK       # the runner, not the same-user boundary, ran it
    Path(box["ws"]["root"], "average.py").write_bytes(AVG_BAD)


def test_a_failing_test_inside_the_container_is_test_fail(box):
    rep = agent(box, "edit")
    bad = ["python", "-I", "-B", "-c", "import sys;sys.exit(3)"]
    res = gate.judge(box["ws"], rep, python=sys.executable, tests=[bad], runner=sb.test_runner(box))
    assert res["verdict"] == "TEST_FAIL" and res["tests"][0]["exit_code"] == 3
    Path(box["ws"]["root"], "average.py").write_bytes(AVG_BAD)
