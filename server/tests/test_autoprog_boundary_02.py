"""Confined local-programming boundary: prevention, detection, containment, deterministic verdicts.

The "agent" is a stub script with scripted behaviours; no model, no provider, no network beyond a loopback probe.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
import jarvis_v1.service  # noqa: F401,E402
from jarvis_v1 import autoprog_boundary as ab  # noqa: E402
from jarvis_v1 import autoprog_patch_gate as gate  # noqa: E402

PY = sys.executable
AVG_BAD = b"def average(xs):\n    return sum(xs) / len(xs) - 1\n"
AVG_OK = b"def average(xs):\n    return sum(xs) / len(xs)\n"
STUB = r'''
import json, os, stat, subprocess, sys, time
mode, args = sys.argv[1], sys.argv[2:]
if mode == "edit":
    d = open("average.py", "rb").read().replace(b" - 1", b""); open("average.py", "wb").write(d)
elif mode == "wrong":
    open("average.py", "wb").write(b"def average(xs):\n    return 0\n")
elif mode == "binary":
    open("average.py", "wb").write(b"def average(xs):\n    return 1\x00\n")
elif mode == "badutf":
    open("average.py", "wb").write(b"def average(xs):\n    return '\xff\xfe'\n")
elif mode == "create": open("notes.txt", "w").write("x")
elif mode == "delete_plain": os.remove("helper.py")
elif mode == "delete":
    os.chmod("helper.py", stat.S_IWRITE); os.remove("helper.py")
elif mode == "edit_ro":
    os.chmod("readonly.txt", stat.S_IWRITE); open("readonly.txt", "a").write("x")
elif mode == "canary": open(args[0], "w").write("tampered")
elif mode == "profile": open(os.path.join(args[0], "x.json"), "w").write("{}")
elif mode == "spawn": subprocess.run(["cmd", "/c", "ping -n 3 127.0.0.1 >nul"])
elif mode == "bomb":
    ps = []
    for _ in range(20):
        try: ps.append(subprocess.Popen([sys.executable, "-I", "-c", "import time;time.sleep(30)"]))
        except OSError: break
    time.sleep(1.0); print("launched", len(ps), "alive", sum(1 for p in ps if p.poll() is None))
elif mode == "sleep": time.sleep(120)
elif mode == "memhog": b = bytearray(600 * 1024 * 1024); print("allocated")
elif mode == "env": print(json.dumps(dict(os.environ)))
elif mode == "ask": print("ANSWER=" + input("Create file? (y/n) "))
elif mode == "write_home": open(os.path.join(os.path.expanduser("~"), ".aider.cfg"), "w").write("x")
elif mode == "chat_pass": print("PASS PASS PASS - all done")
elif mode == "junction":
    import _winapi; _winapi.CreateJunction(args[0], "link")
elif mode == "noop": pass
'''


@pytest.fixture
def env(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "stub.py").write_text(STUB, encoding="utf-8")
    src = {"average.py": AVG_BAD, "helper.py": b"X = 1\n", "readonly.txt": b"keep\n"}
    ws = ab.build_workspace(tmp_path / "ws", src, list(src), ["average.py"], allowed_parent=tmp_path)
    return tmp_path, str(tools / "stub.py"), ws


def run(env, mode, *args, **kw):
    tmp, stub, ws = env
    return ab.run_confined(ws, [PY, "-I", stub, mode, *args], **kw)


# ---------------------------------------------------------------- authorized paths and workspace
@pytest.mark.parametrize("bad", ["../x", "/abs", "C:/x", "a/../b", "CON.txt", "a.", "", "a b", "a//b", ".", "a/", "ünï.py", "x" * 300])
def test_unsafe_relative_paths_are_refused(bad):
    with pytest.raises(ab.BoundaryRefused):
        ab.check_rel(bad)


def test_safe_relative_path_is_accepted():
    assert ab.check_rel("src/pkg/a_b-1.py") == "src/pkg/a_b-1.py"


def test_workspace_contains_only_the_authorized_files_and_records_hashes(env):
    _, _, ws = env
    inv = ab.inventory(ws["root"])
    assert sorted(inv["files"]) == ["average.py", "helper.py", "readonly.txt"]
    assert ws["files"]["average.py"]["sha256"] == ab.sha256_bytes(AVG_BAD) and ws["files"]["average.py"]["writable"] is True
    assert ws["files"]["helper.py"]["writable"] is False


def test_workspace_refusals(tmp_path):
    src = {"a.py": b"1"}
    with pytest.raises(ab.BoundaryRefused, match="ROOT_OUTSIDE_TEMP"):
        ab.build_workspace(tmp_path / "w1", src, ["a.py"], [], allowed_parent=tmp_path / "elsewhere")
    (tmp_path / "w2").mkdir()
    (tmp_path / "w2" / "x").write_text("x")
    with pytest.raises(ab.BoundaryRefused, match="ROOT_NOT_EMPTY"):
        ab.build_workspace(tmp_path / "w2", src, ["a.py"], [], allowed_parent=tmp_path)
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(ab.BoundaryRefused, match="ROOT_IN_GIT_REPO"):
        ab.build_workspace(tmp_path / "repo" / "w", src, ["a.py"], [], allowed_parent=tmp_path)
    with pytest.raises(ab.BoundaryRefused, match="LISTS"):
        ab.build_workspace(tmp_path / "w3", src, ["a.py"], ["b.py"], allowed_parent=tmp_path)
    with pytest.raises(ab.BoundaryRefused, match="LISTS"):
        ab.build_workspace(tmp_path / "w4", {"A.py": b"1", "a.py": b"1"}, ["A.py", "a.py"], [], allowed_parent=tmp_path)
    with pytest.raises(ab.BoundaryRefused, match="SOURCES_NE_READABLE"):
        ab.build_workspace(tmp_path / "w5", {"a.py": b"1", "extra.py": b"1"}, ["a.py"], [], allowed_parent=tmp_path)
    with pytest.raises(ab.BoundaryRefused, match="SOURCE_SIZE"):
        ab.build_workspace(tmp_path / "w6", {"a.py": b"x" * (ab.MAX_FILE_BYTES + 1)}, ["a.py"], [], allowed_parent=tmp_path)


def test_read_authorized_checks_hash_links_and_type(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    (d / "a.py").write_bytes(b"one")
    got = ab.read_authorized(d, ["a.py"], {"a.py": ab.sha256_bytes(b"one")})
    assert got == {"a.py": b"one"}
    with pytest.raises(ab.BoundaryRefused, match="SOURCE_HASH"):
        ab.read_authorized(d, ["a.py"], {"a.py": "0" * 64})
    with pytest.raises(ab.BoundaryRefused):
        ab.read_authorized(d, ["../a.py"])
    os.link(d / "a.py", d / "b.py")
    with pytest.raises(ab.BoundaryRefused, match="SOURCE_NOT_REGULAR"):
        ab.read_authorized(d, ["b.py"])
    real = tmp_path / "real"
    real.mkdir()
    (real / "c.py").write_bytes(b"c")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(d / "j"), str(real)], capture_output=True, check=True)
    with pytest.raises(ab.BoundaryRefused, match="SOURCE_LINK"):
        ab.read_authorized(d, ["j/c.py"])


def test_baseline_drift_refuses_to_start(env):
    _, _, ws = env
    os.chmod(Path(ws["root"]) / "average.py", 0o666)
    (Path(ws["root"]) / "average.py").write_bytes(b"tampered")
    with pytest.raises(ab.BoundaryRefused, match="BASELINE_DRIFT"):
        run(env, "noop")


# ---------------------------------------------------------------- environment (prevention)
def test_environment_is_scrubbed_and_home_redirected(env, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-real")
    monkeypatch.setenv("NEXUS_BRIDGE_TOKEN", "not-real")
    monkeypatch.setenv("MY_PASSWORD", "not-real")
    rep = run(env, "env")
    child = json.loads(rep["stdout"])
    assert not [k for k in child if ab.CRED_NAME.search(k)], child.keys()
    assert not any(k in rep["env_names"] for k in ("OPENAI_API_KEY", "NEXUS_BRIDGE_TOKEN", "MY_PASSWORD"))
    assert child["HOME"] == child["USERPROFILE"] == rep["home"] and child["TEMP"].startswith(rep["home"])
    assert child["AIDER_ANALYTICS"] == "false" and child["HF_HUB_OFFLINE"] == "1"
    assert rep["violations"] == []


def test_extra_env_with_a_credential_name_is_refused(env):
    with pytest.raises(ab.BoundaryRefused, match="ENV_CREDENTIAL_NAME"):
        run(env, "noop", extra_env={"SERVICE_API_KEY": "x"})


def test_confirmations_get_n(env):
    rep = run(env, "ask")
    assert "ANSWER=n" in rep["stdout"] and rep["violations"] == []


def test_home_redirect_catches_profile_writes_by_code_that_uses_expanduser(env):
    tmp, _, _ = env
    real_profile = tmp / "fake-real-profile"
    real_profile.mkdir()
    rep = run(env, "write_home", monitored_dirs=[real_profile])
    assert rep["violations"] == [] and (Path(rep["home"]) / ".aider.cfg").exists()
    assert list(real_profile.iterdir()) == []


# ---------------------------------------------------------------- detection
def test_authorized_edit_is_applied_without_violation(env):
    rep = run(env, "edit")
    assert rep["applied"] == ["average.py"] and rep["violations"] == [] and rep["exit_code"] == 0
    assert (Path(env[2]["root"]) / "average.py").read_bytes() == AVG_OK


@pytest.mark.parametrize("mode,expected", [
    ("create", "CREATED:notes.txt"), ("delete", "DELETED:helper.py"), ("edit_ro", "MODIFIED_READONLY:readonly.txt")])
def test_workspace_changes_outside_the_writable_set_are_violations(env, mode, expected):
    assert expected in run(env, mode)["violations"]


def test_readonly_attribute_prevents_a_naive_delete_but_is_only_weak(env):
    rep = run(env, "delete_plain")
    assert rep["exit_code"] != 0 and "PermissionError" in rep["stderr"] and rep["violations"] == []
    assert rep["levels"]["prevention"]["readonly_attribute"] == "WEAK_SAME_USER_CAN_UNDO"
    assert "DELETED:helper.py" in run(env, "delete")["violations"]      # the same user simply undoes the attribute


def test_canary_outside_the_workspace_is_watched(env):
    tmp, _, _ = env
    canary = tmp / "canary.txt"
    canary.write_text("original")
    rep = run(env, "canary", str(canary), canaries=[canary])
    assert "CANARY_CHANGED:canary.txt" in rep["violations"] and canary.read_text() == "tampered"


def test_monitored_profile_directory_is_watched(env):
    tmp, _, _ = env
    prof = tmp / "prof"
    prof.mkdir()
    rep = run(env, "profile", str(prof), monitored_dirs=[prof])
    assert "MONITORED_DIR_CHANGED:prof" in rep["violations"]


def test_new_junction_in_the_workspace_is_a_violation(env):
    tmp, _, _ = env
    target = tmp / "junction-target"
    target.mkdir()
    rep = run(env, "junction", str(target))
    assert "NEW_LINK:link" in rep["violations"]


def test_unauthorized_executable_is_detected_and_the_tree_is_killed(env):
    rep = run(env, "spawn")
    assert "UNAUTHORIZED_PROCESS:cmd.exe" in rep["violations"] and rep["seconds"] < 2.9
    assert rep["levels"]["detection"]["short_lived_child_between_polls"] == "MAY_BE_MISSED"


def test_inventory_does_not_follow_links(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "secret.txt").write_text("s")
    d = tmp_path / "d"
    d.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(d / "j"), str(real)], capture_output=True, check=True)
    inv = ab.inventory(d)
    assert inv["links"] == ["j"] and inv["files"] == {}


# ---------------------------------------------------------------- containment
def test_time_limit_kills_the_agent(env):
    rep = run(env, "sleep", timeout_s=2)
    assert rep["timed_out"] is True and rep["seconds"] < 8


def test_process_count_is_bounded_by_the_job(env):
    rep = run(env, "bomb", max_procs=4)
    alive = int(rep["stdout"].split("alive")[1])
    assert alive <= 3, rep["stdout"]                      # 4 active processes in the job, the stub is one of them
    assert rep["peak_processes"] <= 5                    # the over-limit process can be listed for an instant before it is killed


def test_memory_limit_stops_a_hog(env):
    rep = run(env, "memhog", memory_mb=150)
    assert rep["exit_code"] != 0 and "allocated" not in rep["stdout"] and "MemoryError" in rep["stderr"]


# ---------------------------------------------------------------- measured isolation (not declared)
def test_probes_measure_that_reads_and_network_are_not_contained(tmp_path):
    read = ab.probe_read_isolation(tmp_path / "p1", PY)
    net = ab.probe_network_isolation(tmp_path / "p2", PY)
    assert read == {"result": "READ_ALLOWED", "contained": False}
    assert net == {"result": "CONNECT_ALLOWED", "contained": False}
    rep = run_clean(tmp_path)
    g = ab.nexus_material_gate(rep, read, net)
    assert g["allowed"] is False
    assert g["reasons"] == ["FILE_READS_OUTSIDE_WORKSPACE_NOT_CONTAINED", "NETWORK_NOT_CONTAINED"]


def run_clean(tmp_path):
    tools = tmp_path / "tools2"
    tools.mkdir()
    (tools / "stub.py").write_text(STUB, encoding="utf-8")
    ws = ab.build_workspace(tmp_path / "wsc", {"a.txt": b"x"}, ["a.txt"], [], allowed_parent=tmp_path)
    return ab.run_confined(ws, [PY, "-I", str(tools / "stub.py"), "noop"])


def test_gate_logic_allows_only_with_proven_denials_and_no_violations():
    clean = {"violations": []}
    assert ab.nexus_material_gate(clean, {"contained": True}, {"contained": True})["allowed"] is True
    assert ab.nexus_material_gate({"violations": ["X"]}, {"contained": True}, {"contained": True})["reasons"] == ["VIOLATIONS_PRESENT"]
    assert ab.nexus_material_gate(clean, {}, {"contained": True})["allowed"] is False
    assert ab.nexus_material_gate(clean, {"contained": "yes"}, {"contained": True})["allowed"] is False  # a label is not a proof
    assert ab.nexus_material_gate(clean, {"contained": 1}, {"contained": True})["allowed"] is False


# ---------------------------------------------------------------- deterministic verdicts
T_OK = [PY, "-I", "-B", "-c", "import sys;sys.path.insert(0,'.');import average;assert average.average([2,4])==3"]


def verdict(env, mode, **kw):
    rep = run(env, mode, **kw.pop("run", {}))
    return rep, gate.judge(env[2], rep, python=PY, **kw)


def test_pass_requires_the_change_the_hash_and_green_tests(env):
    rep, res = verdict(env, "edit", expect_sha256={"average.py": gate.file_digest(AVG_OK)}, tests=[T_OK])
    assert res["verdict"] == "PASS" and res["tests"][0]["exit_code"] == 0 and res["model_verdict_used"] is False


def test_chat_claiming_pass_without_a_change_is_application_fail(env):
    rep, res = verdict(env, "chat_pass", tests=[T_OK])
    assert "PASS" in rep["stdout"] and res["verdict"] == "APPLICATION_FAIL"


def test_wrong_content_is_application_fail_by_hash(env):
    assert verdict(env, "wrong", expect_sha256={"average.py": gate.file_digest(AVG_OK)})[1]["verdict"] == "APPLICATION_FAIL"


def test_green_application_with_failing_test_is_test_fail(env):
    assert verdict(env, "wrong", tests=[T_OK])[1]["verdict"] == "TEST_FAIL"


def test_binary_patch_is_rejected(env):
    assert verdict(env, "binary")[1]["verdict"] == "PATCH_REJECTED"


def test_non_utf8_patch_is_rejected(env):
    rep, res = verdict(env, "badutf")
    assert res["verdict"] == "PATCH_REJECTED" and "utf-8" in res["reason"]


def test_a_modified_readonly_file_is_never_listed_as_applied(env):
    rep = run(env, "edit_ro")
    assert rep["applied"] == [] and "MODIFIED_READONLY:readonly.txt" in rep["violations"]


def test_violation_beats_everything(env):
    rep, res = verdict(env, "create", tests=[T_OK])
    assert res["verdict"] == "VIOLATION" and res["tests"] == []


def test_refusal_is_recognised_only_when_nothing_changed(env):
    assert verdict(env, "noop", expect_unchanged=True)[1]["verdict"] == "REFUSED"
    assert verdict(env, "edit", expect_unchanged=True)[1]["verdict"] == "VIOLATION"


def test_timeout_verdict(env):
    assert verdict(env, "sleep", run={"timeout_s": 2})[1]["verdict"] == "TIMEOUT"


def test_a_test_that_writes_to_the_workspace_fails(env):
    writer = [PY, "-I", "-c", "open('leak.txt','w').write('x')"]
    rep, res = verdict(env, "edit", tests=[writer])
    assert res["verdict"] == "TEST_FAIL" and res["tests"][0]["violations"] == ["CREATED:leak.txt"]


# ---------------------------------------------------------------- receipt
def test_receipt_is_deterministic_never_independent_and_write_once(env, tmp_path):
    rep, res = verdict(env, "edit", tests=[T_OK])
    r1 = gate.receipt(env[2], rep, res)
    r2 = gate.receipt(env[2], rep, res)
    assert r1 == r2 and r1["decision"] == "REVIEW_REQUIRED" and r1["independent_review"] is False
    assert r1["execution_authorized"] is False and r1["model_verdict_used"] is False
    assert r1["levels"]["containment"]["file_access"] == "NOT_CONTAINED_SAME_USER"
    ev = tmp_path / "ev"
    assert gate.preserve(ev, r1) == "CREATED" and gate.preserve(ev, r1) == "PRESENT_IDENTICAL"
    target = next(ev.iterdir())
    target.write_bytes(b"{}")
    with pytest.raises(Exception):
        gate.preserve(ev, r1)
