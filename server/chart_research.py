"""Scoped, headless retrospective research. No model, orders or price generator.

Capabilities are explicitly provisioned by the trusted host, never by an agent.
All market IO continues through chart_api/Guard. Domain projections reuse the
existing GeometryStore and DiscoveryStore in the same SQLite transaction.
"""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import chart_api
import chart_store
import chart_guard
import chart_research_security as security
from chart_geometry import GeometryStore, GeometryError, RESEARCH_TRANSACTION, canonical
from chart_discovery import DiscoveryStore

READER="RESEARCH_READER"
WRITER="RESEARCH_WRITER"
RESEARCH_PROFILE="RESEARCH_V1"
MARKET_READER_PROFILE="MINIMUM_MARKET_READER_V1"
PREFIX="/api/chart/research/missions"
ID=re.compile(r"^[A-Za-z0-9_-]{1,100}$")
REQUIRED_TFS=("H4","H1","M30","M15","M5","M1")

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def deny(code,status=403):
    raise HTTPException(status,detail={"code":code})

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,allow_inf_nan=False)

class Mission(Strict):
    session_id:str=Field(min_length=1,max_length=100)
    dataset_id:str=Field(min_length=1,max_length=150)
    dataset_version:str=Field(pattern=r"^[a-f0-9]{64}$")
    from_t:int=Field(ge=946684800,le=4102444800)
    to_t:int=Field(ge=946684800,le=4102444800)
    approach:Literal["RETROSPECTIVE_REVERSE","RETROSPECTIVE_FORWARD"]
    context_seconds:int=Field(default=14400,ge=0,le=86400)
    request_key:str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")

class Observation(Strict):
    kind:Literal["OBSERVATION","HYPOTHESIS","NO_OBSERVATION"]
    category:Literal["STRUCTURAL_CONTEXT","CONTACT","SHORT_REACTION","BREAKOUT","CONTINUATION","FALSE_BREAKOUT","RETEST","NEGATIVE_CASE","NO_OBSERVATION"]
    text:str=Field(min_length=1,max_length=4000)
    input_receipts:list[str]=Field(min_length=1,max_length=100)
    geometry_refs:list["GeometryReference"]=Field(default_factory=list,max_length=30)
    structure_scale:Literal["MAJOR","INTERMEDIATE","MINOR","UNCLASSIFIED"]="UNCLASSIFIED"
    parent_observation_id:str|None=Field(default=None,max_length=100)

class GeometryReference(Strict):
    geometry_id:str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
    revision:int=Field(ge=1)

Observation.model_rebuild()

class Commit(Strict):
    request_key:str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
    expected_revision:int=Field(ge=0)
    observations:list[Observation]=Field(min_length=1,max_length=50)
    geometries:list[dict]=Field(default_factory=list,max_length=10)
    events:list[dict]=Field(default_factory=list,max_length=10)
    model_reference:str=Field(default="NOT_ATTESTED",max_length=200)

class StateChange(Strict):
    state:Literal["RUNNING","PAUSED"]
    expected_revision:int=Field(ge=0)
    request_key:str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")

SQL='''
CREATE TABLE IF NOT EXISTS research_grants_v1 (
 token_hash TEXT PRIMARY KEY,grant_id TEXT UNIQUE NOT NULL,body TEXT NOT NULL,expires REAL NOT NULL,revoked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS research_missions_v1 (
 id TEXT PRIMARY KEY,owner TEXT NOT NULL,session_id TEXT NOT NULL,body TEXT NOT NULL,
 revision INTEGER NOT NULL,next_t INTEGER NOT NULL,state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research_receipts_v1 (
 id TEXT PRIMARY KEY,mission TEXT NOT NULL,unit_t INTEGER NOT NULL,kind TEXT NOT NULL,tf TEXT NOT NULL,
 sha TEXT NOT NULL,body TEXT NOT NULL,created REAL NOT NULL, UNIQUE(mission,unit_t,kind,tf,sha));
CREATE TABLE IF NOT EXISTS research_observations_v1 (
 id TEXT PRIMARY KEY,mission TEXT NOT NULL,unit_t INTEGER NOT NULL,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research_coverage_v1 (
 mission TEXT NOT NULL,from_t INTEGER NOT NULL,to_t INTEGER NOT NULL,body TEXT NOT NULL,PRIMARY KEY(mission,from_t));
CREATE TABLE IF NOT EXISTS research_operations_v1 (
 owner TEXT NOT NULL,scope TEXT NOT NULL,key TEXT NOT NULL,request_hash TEXT NOT NULL,response TEXT NOT NULL,
 PRIMARY KEY(owner,scope,key));
CREATE TABLE IF NOT EXISTS research_errors_v1 (
 id INTEGER PRIMARY KEY,mission TEXT NOT NULL,actor TEXT NOT NULL,code TEXT NOT NULL,at REAL NOT NULL);
CREATE TRIGGER IF NOT EXISTS research_notes_no_update BEFORE UPDATE ON research_observations_v1
 BEGIN SELECT RAISE(ABORT,'immutable research observation'); END;
CREATE TRIGGER IF NOT EXISTS research_notes_no_delete BEFORE DELETE ON research_observations_v1
 BEGIN SELECT RAISE(ABORT,'immutable research observation'); END;
'''

class ResearchStore:
    def __init__(self,path):
        self.path=Path(path).resolve()

    def initialize(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db,db:
            db.executescript(SQL)
        # Schema preparation is an explicit trusted operation. Minimum reader
        # requests borrow a query-only connection and cannot create tables.
        GeometryStore(str(self.path))  # prepares Discovery schema as well

    @contextmanager
    def db(self,write=False):
        if not self.path.is_file():
            deny("RESEARCH_STORE_UNAVAILABLE",503)
        try:
            authority=security.configured_authority(self.path)
            authority.application_check()
            # Authority -> SQLite lock order is identical for research writes
            # and operator mutations. Revocation cannot cross a committed write.
            with authority.lease(),closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=3)) as db:
                db.row_factory=sqlite3.Row
                db.execute("PRAGMA synchronous=FULL")
                try:
                    if write:db.execute("BEGIN IMMEDIATE")
                    authority.validate(db)
                    yield db
                    authority.validate(db)
                    if write:db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except security.AuthorityError as error:deny(str(error),503)
        except OSError:deny("RESEARCH_AUTHORITY_UNAVAILABLE",503)

    def provision(self,*,actor,owner,role,datasets,sessions,ttl=3600,profile=RESEARCH_PROFILE):
        """Trusted-host function only; no corresponding HTTP route."""
        if role not in {READER,WRITER} or not 1<=ttl<=86400 or not actor or not owner or not datasets or not sessions:
            raise ValueError("invalid capability")
        if profile not in (RESEARCH_PROFILE,MARKET_READER_PROFILE) or profile==MARKET_READER_PROFILE and (role!=READER or ttl>900):
            raise ValueError("invalid capability profile")
        geo=GeometryStore(str(self.path))
        for sid in sessions:geo.get_session_meta(owner,sid)
        for dsid,rule in datasets.items():
            if not re.fullmatch(r"[a-f0-9]{64}",rule.get("version","")) or not rule.get("ranges"):
                raise ValueError("invalid dataset scope")
            for a,b in rule["ranges"]:
                if type(a) is not int or type(b) is not int or a>=b:raise ValueError("invalid range")
                chart_api.get_guard().check(dsid,a,b)
        token="ncr_"+secrets.token_urlsafe(32)
        grant={"grant_id":str(uuid4()),"actor":actor,"owner":owner,"role":role,"datasets":datasets,"sessions":sessions,
               "audience":"nexus.chart.research","issued_at":time.time(),"profile":profile}
        def create_grant(db,authority):
            grant['security_generation']=authority['generation']
            db.execute("INSERT INTO research_grants_v1 VALUES(?,?,?,?,0)",(digest(token),grant["grant_id"],canonical(grant),time.time()+ttl))
        security.Controller(security.configured_authority(self.path),self.path).mutate(create_grant)
        return token

    def authenticate(self,token):
        with self.db() as db:
            row=db.execute("SELECT * FROM research_grants_v1 WHERE token_hash=?",(digest(token),)).fetchone()
            generation=db.execute('SELECT generation FROM research_security_v1 WHERE singleton=1').fetchone()[0]
        if row is None or row["revoked"] or row["expires"]<=time.time():deny("RESEARCH_AUTH_REQUIRED",401)
        actor=json.loads(row["body"])
        if actor.get("role") not in {READER,WRITER} or actor.get("audience")!="nexus.chart.research" or actor.get('security_generation')!=generation:deny("RESEARCH_AUTH_REQUIRED",401)
        profile=actor.get('profile',RESEARCH_PROFILE)
        if profile not in (RESEARCH_PROFILE,MARKET_READER_PROFILE) or profile==MARKET_READER_PROFILE and actor['role']!=READER:
            deny("RESEARCH_AUTH_REQUIRED",401)
        return actor

    def revoke(self,token):
        def revoke_grant(db,authority):
            db.execute("UPDATE research_grants_v1 SET revoked=1 WHERE token_hash=?",(digest(token),))
        security.Controller(security.configured_authority(self.path),self.path).mutate(revoke_grant)

    def assert_current(self,db,actor):
        row=db.execute("SELECT body,expires,revoked FROM research_grants_v1 WHERE grant_id=?",(actor["grant_id"],)).fetchone()
        generation=db.execute('SELECT generation FROM research_security_v1 WHERE singleton=1').fetchone()[0]
        if row is None or row["revoked"] or row["expires"]<=time.time() or digest(json.loads(row["body"]))!=digest(actor) or actor.get('security_generation')!=generation:
            deny("RESEARCH_AUTH_REQUIRED",401)

    def scope(self,actor,dsid,a,b,version=None):
        rule=actor["datasets"].get(dsid)
        if rule is None or not any(x<=a and b<=y for x,y in rule["ranges"]):deny("RESEARCH_RANGE_DENIED")
        try:chart_api.get_guard().check(dsid,a,b)
        except chart_guard.PartitionDenied as error:deny(error.code)
        current=chart_api._manifest_version(Path(chart_api.store_root()),dsid)
        if current!=rule["version"] or version is not None and version!=current:
            deny("RESEARCH_DATASET_CHANGED",409)
        return rule

    def validate_tree(self,actor,value,dataset=None):
        """Constrain numeric coordinates on notes and geometries as well as OHLC."""
        if isinstance(value,dict):
            dataset=value.get("dataset_id") or dataset
            if dataset is not None and not isinstance(dataset,str):deny("RESEARCH_DATASET_INVALID",422)
            if dataset and dataset not in actor["datasets"]:deny("RESEARCH_DATASET_DENIED")
            if "t" in value and "price" in value:
                if not dataset:
                    if len(actor["datasets"])!=1:deny("RESEARCH_DATASET_REQUIRED")
                    dataset=next(iter(actor["datasets"]))
                t=value["t"]
                if type(t) is not int:deny("RESEARCH_ANCHOR_INVALID",422)
                self.scope(actor,dataset,t,t+1)
            for key,child in value.items():
                if key=="anchors" and isinstance(child,list):
                    for point in child:
                        if isinstance(point,list) and len(point)==2:
                            self.validate_tree(actor,{"t":point[0],"price":point[1]},dataset)
                if key=="interval" and isinstance(child,dict) and {"from_t","to_t"}<=child.keys():
                    ds=dataset or next(iter(actor["datasets"]))
                    self.scope(actor,ds,child["from_t"],child["to_t"])
                self.validate_tree(actor,child,dataset)
        elif isinstance(value,list):
            for child in value:self.validate_tree(actor,child,dataset)

    def atomic(self,actor,scope,key,body,action):
        if actor.get("role")!=WRITER:deny("RESEARCH_OPERATION_DENIED")
        if not ID.fullmatch(key):deny("IDEMPOTENCY_KEY_REQUIRED",422)
        hashed=digest(body)
        with self.db(True) as db:
            # A grant revoked while this request waited for the write lock
            # must not mutate state, even if its HTTP response would be denied.
            self.assert_current(db,actor)
            old=db.execute("SELECT * FROM research_operations_v1 WHERE owner=? AND scope=? AND key=?",(actor["owner"],scope,key)).fetchone()
            if old:
                if old["request_hash"]!=hashed:deny("IDEMPOTENCY_CONFLICT",409)
                return json.loads(old["response"])
            binding=RESEARCH_TRANSACTION.set((self.path,db))
            try:response=action(db)
            finally:RESEARCH_TRANSACTION.reset(binding)
            chart_api.get_guard().verify_all([(dsid,a,b) for dsid,rule in actor["datasets"].items() for a,b in rule["ranges"]])
            db.execute("INSERT INTO research_operations_v1 VALUES(?,?,?,?,?)",(actor["owner"],scope,key,hashed,canonical(response)))
            return response

    def mission(self,db,actor,mid):
        row=db.execute("SELECT * FROM research_missions_v1 WHERE id=? AND owner=?",(mid,actor["owner"])).fetchone()
        if row is None or row["session_id"] not in actor["sessions"]:deny("RESEARCH_MISSION_NOT_FOUND",404)
        m=json.loads(row["body"])
        self.scope(actor,m["dataset_id"],m["from_t"],m["to_t"],m["dataset_version"])
        return {**m,"mission_id":mid,"revision":row["revision"],"next_t":row["next_t"],"state":row["state"]}

    def create_mission(self,actor,body):
        if body.session_id not in actor["sessions"]:deny("RESEARCH_SESSION_DENIED")
        if not body.from_t<body.to_t or body.from_t%14400 or body.to_t%14400 or body.to_t-body.from_t>366*86400:
            deny("RESEARCH_INTERVAL_INVALID",422)
        self.scope(actor,body.dataset_id,body.from_t,body.to_t,body.dataset_version)
        def action(db):
            if db.execute("SELECT COUNT(*) FROM research_missions_v1 WHERE owner=?",(actor["owner"],)).fetchone()[0]>=100:
                deny("RESEARCH_MISSION_LIMIT",429)
            mid="M"+secrets.token_hex(12)
            doc={**body.model_dump(),"epistemic_mode":"RETROSPECTIVE_DISCOVERY","policy_version":"research-access-v1",
                 "required_timeframes":list(REQUIRED_TFS),"created_at":time.time(),"created_by":actor["actor"]}
            db.execute("INSERT INTO research_missions_v1 VALUES(?,?,?,?,0,?,'RUNNING')",(mid,actor["owner"],body.session_id,canonical(doc),body.from_t))
            return self.mission(db,actor,mid)
        return self.atomic(actor,"mission-create",body.request_key,body.model_dump(),action)

    def view(self,actor,mid,before_unit=None):
        with self.db() as db:
            m=self.mission(db,actor,mid)
            before=m["to_t"]+1 if before_unit is None else before_unit
            coverage=[json.loads(x[0]) for x in db.execute("SELECT body FROM research_coverage_v1 WHERE mission=? AND from_t<? ORDER BY from_t DESC LIMIT 10",(mid,before))]
            observations=[json.loads(x[0]) for x in db.execute("SELECT body FROM research_observations_v1 WHERE mission=? AND unit_t<? ORDER BY unit_t DESC,id LIMIT 100",(mid,before))]
            total=db.execute("SELECT COUNT(*) FROM research_coverage_v1 WHERE mission=?",(mid,)).fetchone()[0]
            older=bool(coverage) and db.execute("SELECT 1 FROM research_coverage_v1 WHERE mission=? AND from_t<? LIMIT 1",(mid,coverage[-1]["from_t"])).fetchone() is not None
            errors=[dict(x) for x in db.execute("SELECT code,at FROM research_errors_v1 WHERE mission=? ORDER BY id DESC LIMIT 50",(mid,))]
        coverage.sort(key=lambda x:x["from_t"])
        observations.sort(key=lambda x:(x["unit_t"],x["observation_id"]))
        for c in coverage:
            c["projections"]=[{k:v for k,v in p.items() if k in {"geometry_id","event_id","revision","origin","author"}} for p in c["projections"]]
        pending=[] if m["next_t"]>=m["to_t"] else [[m["next_t"],m["to_t"]]]
        return {**m,"completed_intervals":[[x["from_t"],x["to_t"]] for x in coverage],"pending_intervals":pending,
                "coverage":coverage,"observations":observations,"errors":errors,"technical_coverage_only":True,
                "completed_units":total,"completed_contiguous_interval":[m["from_t"],m["next_t"]],
                "next_before_unit":coverage[0]["from_t"] if older else None,"coverage_page_limit":10}

    def receipt(self,actor,mid,kind,tf,body):
        if len(canonical(body))>4*1024*1024:deny("RESEARCH_INPUT_TOO_LARGE",413)
        with self.db(True) as db:
            self.assert_current(db,actor)
            m=self.mission(db,actor,mid)
            if m["state"]!="RUNNING" or m["next_t"]>=m["to_t"]:deny("RESEARCH_MISSION_NOT_RUNNING",409)
            if kind=="OHLC" and body.get("dataset_version")!=m["dataset_version"]:deny("RESEARCH_DATASET_CHANGED",409)
            sha=digest(body)
            old=db.execute("SELECT id FROM research_receipts_v1 WHERE mission=? AND unit_t=? AND kind=? AND tf=? AND sha=?",(mid,m["next_t"],kind,tf,sha)).fetchone()
            ident=old[0] if old else "R"+secrets.token_hex(12)
            if not old:
                if db.execute("SELECT COUNT(*) FROM research_receipts_v1 WHERE mission=?",(mid,)).fetchone()[0]>=20000:deny("RESEARCH_RECEIPT_LIMIT",429)
                db.execute("INSERT INTO research_receipts_v1 VALUES(?,?,?,?,?,?,?,?)",(ident,mid,m["next_t"],kind,tf,sha,canonical(body),time.time()))
        nature="SYNTHETIC" if str(body.get("feed_kind","")).startswith(("TEST","SYNTHETIC")) else "DECLARED_SOURCE"
        return {"receipt_id":ident,"sha256":sha,"mission_id":mid,"unit_t":m["next_t"],"dataset_version":m["dataset_version"],"kind":kind,"timeframe":tf,"input_nature":nature}

    def commit(self,actor,mid,body):
        def action(db):
            m=self.mission(db,actor,mid)
            if m["state"]!="RUNNING" or body.expected_revision!=m["revision"] or m["next_t"]>=m["to_t"]:
                deny("RESEARCH_CHECKPOINT_CONFLICT",409)
            geo=GeometryStore(str(self.path));discovery=DiscoveryStore(geo)
            ids={x for o in body.observations for x in o.input_receipts}
            receipts=[]
            for ident in ids:
                row=db.execute("SELECT * FROM research_receipts_v1 WHERE id=? AND mission=? AND unit_t=?",(ident,mid,m["next_t"])).fetchone()
                if row is None:deny("RESEARCH_INPUT_RECEIPT_INVALID",422)
                payload=json.loads(row["body"])
                if digest(payload)!=row["sha"]:deny("RESEARCH_INPUT_INTEGRITY_FAILED",503)
                receipts.append((row,payload))
            tfs={r["tf"] for r,p in receipts if r["kind"]=="OHLC" and p.get("bars")}
            if not set(REQUIRED_TFS)<=tfs or not any(r["kind"]=="GEOMETRY" for r,p in receipts):
                deny("RESEARCH_MULTISCALE_CONTEXT_REQUIRED",422)
            ctx0=m["next_t"]-m["context_seconds"];ctx1=min(m["next_t"]+14400,m["to_t"])+m["context_seconds"]
            context_complete={}
            for tf in REQUIRED_TFS:
                spans=[]
                for row,payload in receipts:
                    if row["kind"]=="OHLC" and row["tf"]==tf:
                        spans += [(b["time"],chart_store.bucket(b["time"],tf)[1]) for b in payload["bars"]]
                context_complete[tf]={"first_t":min(a for a,b in spans),"last_end_t":max(b for a,b in spans),
                                      "requested_context":[ctx0,ctx1],"edge_context_available":min(a for a,b in spans)<=ctx0 and max(b for a,b in spans)>=ctx1}
                if min(a for a,b in spans)>m["next_t"] or max(b for a,b in spans)<min(m["next_t"]+14400,m["to_t"]):
                    deny("RESEARCH_CORE_CONTEXT_INCOMPLETE",422)
                counts={}
                for r,p in receipts:
                    if r["kind"]=="OHLC" and r["tf"]==tf:
                        for bar in p["bars"]:
                            state=bar.get("completeness","UNKNOWN");counts[state]=counts.get(state,0)+1
                context_complete[tf]["received_completeness_counts"]=counts
            geometry_versions={(g["geometry_id"],g["revision"]) for r,p in receipts if r["kind"]=="GEOMETRY" for g in p.get("geometries",[])}
            obs=[]
            for index,o in enumerate(body.observations):
                for ref in o.geometry_refs:
                    if (ref.geometry_id,ref.revision) not in geometry_versions:
                        deny("RESEARCH_GEOMETRY_REVISION_REQUIRED",422)
                if o.parent_observation_id:
                    parent=db.execute("SELECT o.body,o.mission FROM research_observations_v1 o JOIN research_missions_v1 m ON m.id=o.mission WHERE o.id=? AND m.owner=? AND m.session_id=?",(o.parent_observation_id,actor["owner"],m["session_id"])).fetchone()
                    if parent is None or json.loads(parent["body"])["dataset_id"]!=m["dataset_id"] or json.loads(parent["body"])["dataset_version"]!=m["dataset_version"]:
                        deny("RESEARCH_PARENT_INVALID",422)
                ident="O"+secrets.token_hex(12)
                record={**o.model_dump(),"observation_id":ident,"mission_id":mid,"unit_t":m["next_t"],
                        "actor":actor["actor"],"grant_id":actor["grant_id"],"origin":"AGENT_PROPOSAL",
                        "model_reference":body.model_reference,"model_attestation":"NOT_ATTESTED",
                        "created_at":time.time(),"dataset_id":m["dataset_id"],"dataset_version":m["dataset_version"],
                        "approach":m["approach"],"epistemic_mode":"RETROSPECTIVE_DISCOVERY","validation_status":"NOT_VALIDATED"}
                db.execute("INSERT INTO research_observations_v1 VALUES(?,?,?,?)",(ident,mid,m["next_t"],canonical(record)));obs.append(record)
            projections=[]
            for payload in body.geometries:
                self.validate_tree(actor,payload,m["dataset_id"])
                if payload.get("dataset_id")!=m["dataset_id"]:deny("RESEARCH_DATASET_DENIED")
                projections.append(geo.create_object(actor["owner"],m["session_id"],payload,research_actor=actor["actor"]))
            for payload in body.events:
                self.validate_tree(actor,payload,m["dataset_id"])
                if payload.get("dataset_id")!=m["dataset_id"]:deny("RESEARCH_DATASET_DENIED")
                projections.append(discovery.create_event(actor["owner"],m["session_id"],payload,research_actor=actor["actor"]))
            until=min(m["next_t"]+14400,m["to_t"])
            coverage={"from_t":m["next_t"],"to_t":until,"input_receipts":sorted(ids),"input_hashes":{r["id"]:r["sha"] for r,p in receipts},
                      "observation_ids":[o["observation_id"] for o in obs],"context_quality":context_complete,
                      "technical_coverage_only":True,"complete_market_detection":False,"projections":projections,
                      "projection_origin":"AGENT_PROPOSAL"}
            db.execute("INSERT INTO research_coverage_v1 VALUES(?,?,?,?)",(mid,m["next_t"],until,canonical(coverage)))
            db.execute("UPDATE research_missions_v1 SET revision=revision+1,next_t=?,state=? WHERE id=?",(until,"COMPLETED" if until==m["to_t"] else "RUNNING",mid))
            return {"mission_id":mid,"revision":m["revision"]+1,"next_t":until,"coverage":coverage,"observations":obs}
        return self.atomic(actor,"commit:"+mid,body.request_key,body.model_dump(),action)

    def change_state(self,actor,mid,body):
        def action(db):
            m=self.mission(db,actor,mid)
            if m["revision"]!=body.expected_revision or m["state"]=="COMPLETED":deny("RESEARCH_CHECKPOINT_CONFLICT",409)
            db.execute("UPDATE research_missions_v1 SET revision=revision+1,state=? WHERE id=?",(body.state,mid))
            return self.mission(db,actor,mid)
        return self.atomic(actor,"state:"+mid,body.request_key,body.model_dump(),action)

    def record_error(self,actor,mid,code):
        if not re.fullmatch(r"[A-Z0-9_]{1,80}",code):return
        with self.db(True) as db:
            self.mission(db,actor,mid)
            db.execute("INSERT INTO research_errors_v1(mission,actor,code,at) VALUES(?,?,?,?)",(mid,actor["actor"],code,time.time()))


def actor(request):
    value=getattr(request.state,"research_actor",None)
    if value is None:deny("RESEARCH_AUTH_REQUIRED",401)
    return value

def install(app,db_path):
    """Add a narrow gate; never make research capabilities dashboard tokens."""
    def store():return ResearchStore(db_path())

    @app.middleware("http")
    async def research_boundary(request,call_next):
        auth=request.headers.get("authorization","")
        if not auth.lower().startswith("research "):
            return await call_next(request)
        readonly=None;binding=None
        try:
            if os.environ.get("NEXUS_RESEARCH_ACCESS_ENABLED")!="1":deny("RESEARCH_ACCESS_DISABLED",503)
            principal=store().authenticate(auth.split(" ",1)[1])
            request.state.research_actor=principal
            path=request.url.path;method=request.method
            read_ok=method=="GET" and (path in {"/api/chart/sources","/api/chart/ohlc","/api/chart/geometry/vocabulary","/api/chart/discovery/vocabulary","/api/chart/geometry/sessions"} or
                re.fullmatch(r"/api/chart/(geometry|discovery)/sessions/[A-Za-z0-9_-]+(?:/objects/[A-Za-z0-9_-]+|/research|/events(?:/[A-Za-z0-9_-]+)?|/compare)?",path) or
                path==PREFIX or re.fullmatch(PREFIX+r"/[A-Za-z0-9_-]+",path))
            write_ok=principal["role"]==WRITER and ((method=="POST" and (path==PREFIX or re.fullmatch(PREFIX+r"/[A-Za-z0-9_-]+/commits",path))) or
                (method=="PUT" and re.fullmatch(PREFIX+r"/[A-Za-z0-9_-]+/state",path)))
            if principal.get('profile')==MARKET_READER_PROFILE:
                read_ok=method=='GET' and (path in {'/api/chart/sources','/api/chart/ohlc','/api/chart/geometry/vocabulary',
                    '/api/chart/discovery/vocabulary','/api/chart/geometry/sessions'} or
                    re.fullmatch(r'/api/chart/geometry/sessions/[A-Za-z0-9_-]+(?:/objects/[A-Za-z0-9_-]+)?',path) or
                    re.fullmatch(r'/api/chart/discovery/sessions/[A-Za-z0-9_-]+/events(?:/[A-Za-z0-9_-]+)?',path))
                write_ok=False
                if 'x-nexus-research-mission' in request.headers:deny('RESEARCH_OPERATION_DENIED')
            if not (read_ok or write_ok):deny("RESEARCH_OPERATION_DENIED")
            if method in {"POST","PUT"}:
                data=bytearray()
                async for part in request.stream():
                    data.extend(part)
                    if len(data)>256*1024:deny("RESEARCH_BODY_LIMIT",413)
                request._body=bytes(data)
            match=re.search(r"/sessions/([^/]+)",path)
            if match and match.group(1) not in principal["sessions"]:deny("RESEARCH_SESSION_DENIED",404)
            if path=="/api/chart/ohlc":
                dsid=request.query_params.get("source","")
                if dsid not in principal["datasets"]:deny("RESEARCH_EXPLICIT_SOURCE_REQUIRED")
                rule=principal["datasets"][dsid]
                # Source lookup and the Guard still enforce their authority.
                for lo,hi in rule["ranges"]:store().scope(principal,dsid,lo,hi)
            if principal.get('profile')==MARKET_READER_PROFILE:
                path_db=Path(db_path()).resolve()
                readonly=sqlite3.connect(path_db.as_uri()+'?mode=ro',uri=True,check_same_thread=False)
                readonly.row_factory=sqlite3.Row
                readonly.execute('PRAGMA query_only=ON')
                binding=RESEARCH_TRANSACTION.set((path_db,readonly))
            response=await call_next(request)
            if response.status_code>=400:
                response.headers["Cache-Control"]="no-store"
                return response
            raw=b"".join([chunk async for chunk in response.body_iterator])
            if len(raw)>8*1024*1024:deny("RESEARCH_RESPONSE_LIMIT",413)
            value=json.loads(raw)
            if path=="/api/chart/sources":
                allowed=[]
                for source in value.get("sources",[]):
                    dsid=source.get("dataset_id")
                    if dsid not in principal["datasets"]:continue
                    rule=principal["datasets"][dsid]
                    for lo,hi in rule["ranges"]:store().scope(principal,dsid,lo,hi)
                    allowed.append({**source,"authorized_windows":rule["ranges"],"available_range":{"first":min(a for a,b in rule["ranges"]),"last":max(b for a,b in rule["ranges"])-60}})
                value={"status":"AVAILABLE" if allowed else "UNAVAILABLE","sources":allowed,"demo_enabled":False}
            elif path=="/api/chart/geometry/sessions":
                value={"sessions":[s for s in value.get("sessions",[]) if s["session_id"] in principal["sessions"]]}
            elif path=="/api/chart/ohlc" and value.get("status")=="AVAILABLE_OFFLINE":
                dsid=value["dataset_id"];cov=value["available_range"]
                for bar in value["bars"]:
                    a=max(bar["time"],cov["first"]);b=min(chart_store.bucket(bar["time"],value["timeframe"])[1],cov["last"]+60)
                    store().scope(principal,dsid,a,b,value["dataset_version"])
                rule=principal["datasets"][dsid]
                value["available_range"]={"first":min(a for a,b in rule["ranges"]),"last":max(b for a,b in rule["ranges"])-60}
            else:store().validate_tree(principal,value)
            mid=request.headers.get("x-nexus-research-mission")
            if mid:
                if path=="/api/chart/ohlc" and value.get("status")=="AVAILABLE_OFFLINE":
                    value["research_input_receipt"]=store().receipt(principal,mid,"OHLC",value["timeframe"],value)
                elif re.fullmatch(r"/api/chart/geometry/sessions/[A-Za-z0-9_-]+",path):
                    with store().db() as db:
                        if store().mission(db,principal,mid)["session_id"]!=path.rsplit("/",1)[1]:
                            deny("RESEARCH_SESSION_DENIED")
                    value["research_input_receipt"]=store().receipt(principal,mid,"GEOMETRY","",value)
            # Recheck revocation and the complete scope against one current
            # authority snapshot before admitting the response.
            store().authenticate(auth.split(" ",1)[1])
            for dsid,rule in principal["datasets"].items():
                if chart_api._manifest_version(Path(chart_api.store_root()),dsid)!=rule["version"]:
                    deny("RESEARCH_DATASET_CHANGED",409)
            chart_api.get_guard().verify_all([(dsid,a,b) for dsid,rule in principal["datasets"].items() for a,b in rule["ranges"]])
            headers={k:v for k,v in response.headers.items() if k.lower() not in {"content-length","content-type","set-cookie"}}
            headers["Cache-Control"]="no-store"
            return JSONResponse(value,status_code=response.status_code,headers=headers)
        except HTTPException as e:return JSONResponse({"detail":e.detail},e.status_code,headers={"Cache-Control":"no-store"})
        except chart_guard.PartitionDenied as e:return JSONResponse({"detail":{"code":e.code}},403,headers={"Cache-Control":"no-store"})
        except GeometryError as e:return JSONResponse({"detail":{"code":e.code}},e.status,headers={"Cache-Control":"no-store"})
        except (sqlite3.Error,OSError,ValueError,KeyError):
            return JSONResponse({"detail":{"code":"RESEARCH_UNAVAILABLE"}},503,headers={"Cache-Control":"no-store"})
        finally:
            if binding is not None:RESEARCH_TRANSACTION.reset(binding)
            if readonly is not None:readonly.close()

    @app.post(PREFIX)
    def create_mission(request:Request,body:Mission):return store().create_mission(actor(request),body)

    @app.get(PREFIX)
    def missions(request:Request):
        who=actor(request)
        with store().db() as db:
            ids=[r[0] for r in db.execute("SELECT id,body FROM research_missions_v1 WHERE owner=? AND session_id IN (%s)"%(','.join('?' for _ in who['sessions'])),[who['owner'],*who['sessions']])
                 if json.loads(r[1])["dataset_id"] in who["datasets"] and json.loads(r[1])["dataset_version"]==who["datasets"][json.loads(r[1])["dataset_id"]]["version"]]
            return {"missions":[store().mission(db,who,mid) for mid in ids]}

    @app.get(PREFIX+"/{mid}")
    def mission(request:Request,mid:str,before_unit:int|None=None):return store().view(actor(request),mid,before_unit)

    @app.post(PREFIX+"/{mid}/commits")
    def commit(request:Request,mid:str,body:Commit):
        who=actor(request)
        try:return store().commit(who,mid,body)
        except HTTPException as e:
            try:store().record_error(who,mid,e.detail.get("code","RESEARCH_COMMIT_FAILED"))
            except (HTTPException,sqlite3.Error):pass
            raise
        except GeometryError as e:
            try:store().record_error(who,mid,e.code)
            except (HTTPException,sqlite3.Error):pass
            raise

    @app.put(PREFIX+"/{mid}/state")
    def state(request:Request,mid:str,body:StateChange):return store().change_state(actor(request),mid,body)
