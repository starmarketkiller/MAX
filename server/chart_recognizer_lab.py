"""Opt-in LOCAL synthetic host for the existing SPA, never imported by app.py.

Controller and decision capabilities are separate. A decision capability cannot
advance, create another session, select EXPLORE, access raw datasets or use cookies
as a fallback. No real data, credentials, operational services or remote access.
"""
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import threading
import subprocess

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from chart_geometry import GeometryStore, GeometryError
from chart_recognizer_bridge import (call_worker, canonical, closed_bars, normalized_batches, eligible,
                                    DEFAULT_LOCK, TF_MINUTES, DS)


def create_app(database, activation_code, *, origin="http://127.0.0.1:19042", build=None,
               producer_lock=DEFAULT_LOCK, fixture=None, lifecycle_fixture=None):
    if len(activation_code) < 24 or not origin.startswith("http://127.0.0.1:"):
        raise ValueError("LOCAL_SYNTHETIC_CONFIGURATION_REQUIRED")
    # Fixture generation is the real pinned Claude function, not an uploaded JSON demo.
    generated = call_worker({"operation": "fixture"}, producer_lock) if fixture is None else fixture
    m1 = generated["m1"]
    if not m1 or len(m1) > 1600 or any(len(b) != 5 for b in m1):
        raise ValueError("INVALID_SYNTHETIC_FIXTURE")
    if any(b[0] != m1[0][0] + i * 60000 for i, b in enumerate(m1)):
        raise ValueError("NON_CONTIGUOUS_INPUT")
    full_input_hash = hashlib.sha256(canonical(m1).encode()).hexdigest()
    # Public dataset version identifies the pinned synthetic RECIPE, not a hash oracle over unseen prices.
    version = hashlib.sha256(canonical({"recipe": generated.get("provenance", {}), "dataset": DS}).encode()).hexdigest()
    end = (m1[-1][0] + 60000) // 1000
    start = m1[0][0] // 1000
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    geometry = GeometryStore(str(database))
    mutex = threading.RLock()
    caps, controller = {}, secrets.token_urlsafe(32)

    def db():
        c = sqlite3.connect(database)
        c.row_factory = sqlite3.Row
        return c
    with db() as c:
        c.executescript("""CREATE TABLE IF NOT EXISTS lab_sessions
          (sid TEXT PRIMARY KEY, mode TEXT NOT NULL, cutoff INTEGER NOT NULL, generation INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS lab_decisions
          (sid TEXT, generation INTEGER, body TEXT NOT NULL, PRIMARY KEY(sid,generation));""")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.fixture_identity = full_input_hash
    app.state.fixture_provenance = generated.get("provenance", {})

    def session(request):
        sid = request.state.sid
        with db() as c:
            row = c.execute("SELECT * FROM lab_sessions WHERE sid=?", (sid,)).fetchone()
        if row is None:
            raise HTTPException(409, "SESSION_REQUIRED")
        return dict(row)

    def state(s):
        return {**s, "dataset_id": DS, "dataset_version": version, "recognizer_lab": True,
                "input_kind": "SYNTHETIC_PLANTED_CLAUDE_02_NOT_MARKET", "start": start, "authorized_end": end,
                "note": "REPLAY decision tokens cannot advance or access EXPLORE; manual retrospective annotations are excluded from replay."}

    @app.middleware("http")
    async def boundary(request, call_next):
        if request.headers.get("host") != origin.split("//", 1)[1]:
            return JSONResponse({"detail": "HOST_REJECTED"}, 403)
        if request.method not in {"GET", "HEAD"} and request.headers.get("origin") != origin:
            return JSONResponse({"detail": "ORIGIN_REQUIRED"}, 403)
        if request.url.path.startswith("/api/"):
            auth = request.headers.get("authorization")
            if auth is not None:
                # Never downgrade a malformed/revoked decision credential to a controller cookie.
                cap = caps.get(hashlib.sha256(auth.encode()).hexdigest())
                if cap is None:
                    return JSONResponse({"detail": "CAPABILITY_DENIED"}, 401)
                request.state.role, request.state.sid = "DECISION", cap
                allowed = {"/api/auth/me", "/api/chart/sources", "/api/chart/ohlc", "/api/chart/lab/state",
                           "/api/chart/lab/recognize", "/api/chart/lab/decisions"}
                if request.url.path not in allowed or (request.method != "GET" and request.url.path != "/api/chart/lab/decisions"):
                    return JSONResponse({"detail": "CAPABILITY_SCOPE_DENIED"}, 403)
            elif not secrets.compare_digest(request.cookies.get("lab_operator", ""), controller):
                return JSONResponse({"detail": "LOCAL_ACTIVATION_REQUIRED"}, 401)
            else:
                request.state.role, request.state.sid = "CONTROLLER", request.cookies.get("lab_sid", "")
            if request.url.path not in {"/api/auth/me", "/api/chart/lab/new"}:
                try:
                    s = session(request)
                except HTTPException as e:
                    return JSONResponse({"detail": e.detail}, e.status_code)
                request.state.session = s
            if any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
                return JSONResponse({"detail": "DUPLICATE_QUERY"}, 422)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def body(request, allowed):
        raw = await request.body()
        if len(raw) > 32768:
            raise HTTPException(413, "INPUT_LIMIT")
        try:
            value = json.loads(raw)
        except ValueError:
            raise HTTPException(422, "INVALID_JSON") from None
        if not isinstance(value, dict) or set(value) - set(allowed):
            raise HTTPException(422, "UNKNOWN_FIELD")
        return value

    @app.exception_handler(GeometryError)
    async def geom_error(request, e):
        return JSONResponse({"detail": {"code": e.code}}, e.status)

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, e):
        return JSONResponse({"detail": "LAB_STORAGE_UNAVAILABLE"}, 503)

    @app.post("/lab/activate")
    async def activate(request: Request):
        v = await body(request, {"code"})
        if not secrets.compare_digest(str(v.get("code", "")), activation_code):
            raise HTTPException(403, "ACTIVATION_DENIED")
        response = JSONResponse({"status": "LOCAL_SYNTHETIC_CONTROLLER"})
        response.set_cookie("lab_operator", controller, httponly=True, samesite="strict")
        return response

    @app.get("/api/auth/me")
    def auth_me(request: Request):
        return {"email": "synthetic-lab@local", "role": request.state.role, "synthetic": True}

    @app.post("/api/chart/lab/new")
    async def new_session(request: Request):
        v = await body(request, {"mode", "cutoff"})
        if v.get("mode") not in {"REPLAY", "EXPLORE"} or type(v.get("cutoff", start + 3600)) is not int:
            raise HTTPException(422, "INVALID_MODE_OR_CUTOFF")
        cutoff = end if v["mode"] == "EXPLORE" else v.get("cutoff", start + 3600)
        if not start <= cutoff <= end:
            raise HTTPException(422, "CUTOFF_OUTSIDE_SYNTHETIC_WINDOW")
        sid = secrets.token_hex(16)
        with db() as c:
            c.execute("INSERT INTO lab_sessions VALUES(?,?,?,1)", (sid, v["mode"], cutoff))
        response = JSONResponse(state({"sid": sid, "mode": v["mode"], "cutoff": cutoff, "generation": 1}))
        response.set_cookie("lab_sid", sid, httponly=True, samesite="strict")
        return response

    @app.get("/api/chart/lab/state")
    def get_state(request: Request):
        if request.query_params:
            raise HTTPException(422, "UNKNOWN_QUERY")
        return state(session(request))

    @app.post("/api/chart/lab/advance")
    async def advance(request: Request):
        v = await body(request, {"cutoff", "expected_generation"})
        with mutex, db() as c:
            s = session(request)
            if s["mode"] != "REPLAY" or v.get("expected_generation") != s["generation"]:
                raise HTTPException(409, "SESSION_GENERATION_MISMATCH")
            if type(v.get("cutoff")) is not int or not s["cutoff"] < v["cutoff"] <= end:
                raise HTTPException(422, "MONOTONIC_CUTOFF_REQUIRED")
            c.execute("UPDATE lab_sessions SET cutoff=?,generation=generation+1 WHERE sid=?", (v["cutoff"], s["sid"]))
        return state(session(request))

    @app.post("/api/chart/lab/capability")
    async def capability(request: Request):
        s = session(request)
        if s["mode"] != "REPLAY":
            raise HTTPException(403, "REPLAY_REQUIRED")
        token = "LabReplay " + secrets.token_urlsafe(32)
        caps[hashlib.sha256(token.encode()).hexdigest()] = s["sid"]
        return {"authorization": token, "scope": "REPLAY_READ_APPEND_SIMULATION_NO_ADVANCE", "expires": "PROCESS_END"}

    def prefix(s):
        return [r for r in m1 if r[0] + 60000 <= s["cutoff"] * 1000]

    def validate_query(request, allowed):
        if set(request.query_params) - set(allowed):
            raise HTTPException(422, "UNKNOWN_QUERY")

    @app.get("/api/chart/sources")
    def sources(request: Request):
        validate_query(request, set())
        return {"default_source": DS, "sources": [{"dataset_id": DS, "label": "SYNTHETIC PRODUCER LAB",
            "symbol_actual": "GOLD", "symbol_aliases": ["GOLD", "XAUUSD"], "timeframes": list(TF_MINUTES)[:7],
            "feed_kind": "SYNTHETIC_COMPUTED_LAB", "clock_basis": "UTC", "authorized": True}]}

    @app.get("/api/chart/ohlc")
    def ohlc(request: Request):
        validate_query(request, {"source", "symbol", "tf", "limit", "before"})
        q = request.query_params
        if q.get("source") != DS or q.get("symbol") not in {"GOLD", "XAUUSD"} or q.get("tf") not in TF_MINUTES:
            raise HTTPException(422, "DATASET_SYMBOL_OR_TIMEFRAME_DENIED")
        try:
            limit, before = int(q.get("limit", "300")), int(q.get("before", str(end + 1)))
        except ValueError:
            raise HTTPException(422, "INVALID_PAGINATION") from None
        if not 1 <= limit <= 5000:
            raise HTTPException(422, "INVALID_LIMIT")
        s = session(request)
        try:
            bars = closed_bars(prefix(s), q["tf"])
        except ValueError:
            raise HTTPException(422, "CALENDAR_TIMEFRAME_UNAVAILABLE") from None
        allowed = [r for r in bars if r["time"] < before]
        selected = allowed[-limit:]
        return {**state(s), "snapshot_generation": s["generation"], "status": "AVAILABLE_OFFLINE", "source": "SYNTHETIC_DATA",
            "feed_kind": "SYNTHETIC_COMPUTED_LAB", "provenance": "PINNED_CLAUDE_SYNTHETIC_FIXTURE_NOT_MARKET", "demo": True,
            "clock_basis": "UTC", "symbol_requested": q["symbol"], "timeframe": q["tf"], "mode": "HISTORICAL", "lab_mode": s["mode"],
            "bars": selected, "has_more": len(allowed) > limit, "next_before": selected[0]["time"] if len(allowed) > limit else None,
            "calendar_status": "SYNTHETIC", "limitations": ["SYNTHETIC_ONLY", "CLOSED_BARS_ONLY"]}

    @app.get("/api/chart/markers")
    def markers(request: Request):
        return {"trades": [], "open": [], "shadows": [], "visuals": [], "status": "NO_OPERATIONAL_DATA"}

    @app.get("/api/coach/proactive_alerts")
    def coach_unavailable(request: Request):
        return {"alerts": [], "status": "UNAVAILABLE_LOCAL_SYNTHETIC_LAB"}

    def recognize(s, tf):
        if not isinstance(tf, str) or tf not in TF_MINUTES or tf in {"W1", "MN1"}:
            raise HTTPException(422, "TIMEFRAME_UNAVAILABLE")
        try:
            result = call_worker({"operation": "recognize", "m1": prefix(s), "minutes": TF_MINUTES[tf], "tf": tf}, producer_lock)
            docs = normalized_batches(result, version, tf, s["cutoff"] * 1000, lifecycle_fixture)
        except (ValueError, subprocess.SubprocessError) as e:
            reason = str(e) if str(e).startswith(("RECOGNIZER_RESOURCE_GATE_", "PRODUCER_HASH_", "PRODUCER_INVENTORY_")) else "PRODUCER_UNAVAILABLE"
            raise HTTPException(503, {"code": "RECOGNIZER_UNAVAILABLE", "reason": reason}) from None
        return docs

    @app.get("/api/chart/lab/recognize")
    def recognize_api(request: Request):
        validate_query(request, {"tf"})
        s = session(request)
        docs = recognize(s, request.query_params.get("tf", "M15"))
        if session(request)["generation"] != s["generation"]:
            raise HTTPException(409, "STALE_PRODUCER_RESPONSE")
        return {"state": state(s), "batches": docs, "output_kind": "COMPUTED_PRODUCER"}

    @app.post("/api/chart/lab/decisions")
    async def decision(request: Request):
        v = await body(request, {"expected_generation", "tf", "structure_ids", "outcome"})
        s = session(request)
        if s["mode"] != "REPLAY" or v.get("expected_generation") != s["generation"] or v.get("outcome") not in {"BUY", "SELL", "WAIT"}:
            raise HTTPException(409, "INVALID_SIMULATED_DECISION_CONTEXT")
        ids = v.get("structure_ids")
        if not isinstance(ids, list) or len(ids) > 20 or not all(isinstance(x, str) for x in ids) or len(set(ids)) != len(ids):
            raise HTTPException(422, "INVALID_STRUCTURE_REFERENCES")
        docs = recognize(s, v.get("tf", "M15"))
        rows = {d["source"] + ":" + r["id"]: r for d in docs for r in d["records"]}
        if any(sid not in rows or not eligible(rows[sid], s["cutoff"] * 1000) for sid in ids):
            raise HTTPException(403, "UNKNOWN_OR_UNUSABLE_STRUCTURE")
        receipt = {"decision_at": s["cutoff"], "generation": s["generation"], "outcome": v["outcome"],
            "epistemic_mode": "SIMULATION_ONLY_NOT_VALIDATED", "structures": [rows[x] for x in ids],
            "input_snapshot_sha256": hashlib.sha256(canonical(prefix(s)).encode()).hexdigest()}
        with mutex, db() as c:
            if session(request)["generation"] != s["generation"]:
                raise HTTPException(409, "STALE_DECISION")
            try:
                c.execute("INSERT INTO lab_decisions VALUES(?,?,?)", (s["sid"], s["generation"], canonical(receipt)))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "IMMUTABLE_DECISION_EXISTS") from None
        return receipt

    @app.get("/api/chart/lab/decisions")
    def decisions(request: Request):
        s = session(request)
        with db() as c:
            return {"decisions": [json.loads(r[0]) for r in c.execute("SELECT body FROM lab_decisions WHERE sid=? ORDER BY generation", (s["sid"],))]}

    # Existing manual GeometryStore, no duplicate persistence system. Replay excludes retrospective objects.
    @app.get("/api/chart/geometry/sessions")
    def geo_sessions(request: Request):
        return {"sessions": geometry.list_sessions("synthetic-controller")}

    @app.post("/api/chart/geometry/sessions")
    async def geo_create(request: Request):
        v = await body(request, {"name", "symbol"})
        if session(request)["mode"] == "REPLAY":
            raise HTTPException(403, "RETROSPECTIVE_ANNOTATION_DISABLED_IN_REPLAY")
        return geometry.create_session("synthetic-controller", v.get("name", "Local"), v.get("symbol", "GOLD"))

    @app.get("/api/chart/geometry/sessions/{sid}")
    def geo_get(sid: str, request: Request):
        s = session(request)
        return {"session": geometry.get_session_meta("synthetic-controller", sid), "layers": geometry.list_layers("synthetic-controller", sid),
                "geometries": geometry.list_objects("synthetic-controller", sid) if s["mode"] == "EXPLORE" else [],
                "causal_note": "RETROSPECTIVE_MANUAL_NOT_DECISION_INPUT"}

    @app.post("/api/chart/geometry/sessions/{sid}/objects")
    async def geo_object(sid: str, request: Request):
        if session(request)["mode"] != "EXPLORE":
            raise HTTPException(403, "RETROSPECTIVE_ANNOTATION_DISABLED_IN_REPLAY")
        v = await body(request, {"type", "symbol", "dataset_id", "source", "clock_basis", "timeframe_origin", "anchors",
            "name", "description", "style", "semantic", "fib_levels", "text", "links"})
        return geometry.create_object("synthetic-controller", sid, v)

    def manual_write_allowed(request):
        if session(request)["mode"] != "EXPLORE":
            raise HTTPException(403, "RETROSPECTIVE_ANNOTATION_DISABLED_IN_REPLAY")

    @app.put("/api/chart/geometry/sessions/{sid}/objects/{gid}")
    async def geo_update(sid: str, gid: str, request: Request):
        manual_write_allowed(request)
        v = await body(request, {"expected_revision", "anchors", "style", "name", "description", "semantic", "fib_levels", "text", "links"})
        revision = v.pop("expected_revision", None)
        return geometry.update_object("synthetic-controller", sid, gid, v, revision)

    @app.post("/api/chart/geometry/sessions/{sid}/objects/{gid}/{action}")
    async def geo_status(sid: str, gid: str, action: str, request: Request):
        manual_write_allowed(request)
        v = await body(request, {"expected_revision"})
        if action not in {"archive", "restore"}:
            raise HTTPException(404)
        method = geometry.archive_object if action == "archive" else geometry.restore_object
        return method("synthetic-controller", sid, gid, v.get("expected_revision"))

    @app.put("/api/chart/geometry/sessions/{sid}/layers/{layer_id}")
    async def geo_layer(sid: str, layer_id: str, request: Request):
        manual_write_allowed(request)
        v = await body(request, {"name", "visible", "locked", "color"})
        return {"layers": geometry.upsert_layer("synthetic-controller", sid, layer_id, v)}

    if build:
        build = Path(build).resolve()
        @app.get("/app/{path:path}")
        def asset(path: str):
            f = (build / path).resolve()
            if not f.is_relative_to(build):
                raise HTTPException(404)
            if not f.is_file():
                f = build / "index.html"
            return FileResponse(f)
    return app
