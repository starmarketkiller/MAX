"""FIX01 regression and minimum-reader checks. Synthetic authority injection only."""
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import shutil
import sys
import subprocess
from contextlib import closing
import pytest

import chart_research as cr
import chart_research_security as security
from chart_research_client import MarketReaderClient
from chart_geometry import GeometryStore
from chart_discovery import DiscoveryStore
from test_research_access import system,prices,START,DS,shape

@pytest.mark.parametrize('value',[[],{},None,0,1,True,False,'','OPEN?',['OPEN'],{'value':'OPEN'}])
def test_rev02_malformed_admission_is_controlled_http_503(system,value):
    s=system;authority=security.configured_authority(s['s'].path);doc=authority.read();doc['admission']=value
    authority.path.write_text(json.dumps(doc))
    with pytest.raises(security.AuthorityError):authority.read()
    response=s['c'].get('/api/chart/sources',headers={'Authorization':'Research '+s['reader']})
    assert response.status_code==503
    assert response.json()=={'detail':{'code':'RESEARCH_AUTHORITY_INVALID'}}

def test_rev02_duplicate_keys_are_not_implicit_open(system):
    s=system;authority=security.configured_authority(s['s'].path)
    raw=security.canonical(authority.read()).replace('"admission":"OPEN"','"admission":"CLOSED","admission":"OPEN"')
    authority.path.write_text(raw)
    r=s['c'].get('/api/chart/sources',headers={'Authorization':'Research '+s['reader']})
    assert r.status_code==503 and r.json()['detail']['code']=='RESEARCH_AUTHORITY_INVALID'

def test_rev01_no_named_application_helper_import_before_preflight(monkeypatch):
    # Preflight denial is injected, never a successful Linux attestation.
    class Untrusted(Exception):pass
    calls=[]
    def reject(path):calls.append(Path(path).name);raise Untrusted()
    monkeypatch.setattr(security,'_verified_code_bytes',reject)
    with pytest.raises(Untrusted):security._trusted_chart_helper()
    assert calls==['chart_research_security.py']

def test_privileged_entrypoints_require_isolated_bootstrap(tmp_path):
    root=Path(cr.__file__).parent
    p=subprocess.run([sys.executable,str(root/'research_security_bootstrap.py'),'--verify-only'],capture_output=True,text=True,timeout=10)
    assert p.returncode==2 and 'ISOLATION_REQUIRED' in p.stderr
    p=subprocess.run([sys.executable,str(root/'chart_research_security.py'),'--help'],capture_output=True,text=True,timeout=10)
    assert p.returncode==2 and 'USE_TRUSTED' in p.stderr

def test_verified_helper_loader_reuses_existing_policy_and_dataclasses(monkeypatch):
    # Syntax/reuse check only: this injection does not attest Linux ownership.
    monkeypatch.setattr(security,'_verified_code_bytes',lambda path:Path(path).read_bytes())
    helper=security._trusted_chart_helper()
    app=helper.App(10001,10001,(10001,))
    chain=[helper.Node('/','dir',0,0,0o755),helper.Node('/authority','file',0,0,0o644)]
    assert helper.evaluate_boundary(chain,app)==[]

def test_operator_is_rejected_before_any_boundary_loader(tmp_path):
    calls=[]
    def denied():raise security.AuthorityError('SYNTHETIC_OPERATOR_DENIAL')
    authority=security.FileAuthority(tmp_path/'authority.json',boundary=lambda:calls.append('boundary'),operator=denied)
    with pytest.raises(security.AuthorityError):security.Controller(authority,tmp_path/'db.sqlite')._operator()
    assert calls==[]

def market_token(s):
    return s['s'].provision(actor='synthetic-minimum-reader',owner='test-owner',role=cr.READER,
        datasets={DS:{'version':s['version'],'ranges':[[START,START+14*86400]]}},sessions=[s['sid']],ttl=300,
        profile=cr.MARKET_READER_PROFILE)

def logical_snapshot(path):
    # The core backend uses WAL. Main-file bytes alone are not a snapshot of
    # logical data and may change when older writer connections checkpoint.
    with closing(sqlite3.connect(path)) as db:return '\n'.join(db.iterdump())

def test_minimum_profile_requires_reader_and_short_ttl(system):
    s=system;scope={DS:{'version':s['version'],'ranges':[[START,START+14*86400]]}}
    for role,ttl in [(cr.WRITER,300),(cr.READER,901)]:
        with pytest.raises(ValueError):s['s'].provision(actor='test',owner='test-owner',role=role,datasets=scope,
            sessions=[s['sid']],ttl=ttl,profile=cr.MARKET_READER_PROFILE)
    assert s['s'].authenticate(market_token(s))['profile']==cr.MARKET_READER_PROFILE

def test_minimum_reader_reads_nine_frames_geometry_and_events_without_db_writes(system):
    s=system
    geometry=s['geo'].create_object('test-owner',s['sid'],shape(START+86400))
    event=DiscoveryStore(s['geo']).create_event('test-owner',s['sid'],{'name':'Synthetic reader event','dataset_id':DS,
        'source':'SYNTHETIC_TEST','symbol':'GOLD','clock_basis':'UTC','timeframe_observation':'M1','outcome':'NO_REVERSAL',
        'pivot':{'t':START+86400,'price':2002.,'kind':'HIGH'},'classification':'CONTINUATION','size_class':'UNCLASSIFIED'})
    token=market_token(s);headers={'Authorization':'Research '+token}
    before=logical_snapshot(s['s'].path)
    assert s['c'].get('/api/chart/sources',headers=headers).status_code==200
    for tf in MarketReaderClient.TIMEFRAMES:
        r=s['c'].get('/api/chart/ohlc',headers=headers,params={'source':DS,'symbol':'XAUUSD','tf':tf,'limit':3})
        assert r.status_code==200,r.text
        assert len(r.json()['bars'])<=3 and r.json()['dataset_version']==s['version']
    for path in ['/api/chart/geometry/sessions/'+s['sid'],
        '/api/chart/geometry/sessions/'+s['sid']+'/objects/'+geometry['geometry_id'],
        '/api/chart/discovery/sessions/'+s['sid']+'/events',
        '/api/chart/discovery/sessions/'+s['sid']+'/events/'+event['event_id']]:
        r=s['c'].get(path,headers=headers);assert r.status_code==200,r.text
        assert 'research_input_receipt' not in r.json()
    assert logical_snapshot(s['s'].path)==before

@pytest.mark.parametrize('method,path',[
    ('POST','/api/chart/geometry/sessions'),('POST','/api/chart/geometry/sessions/S/objects'),
    ('PUT','/api/chart/geometry/sessions/S'),('POST','/api/chart/research/missions'),
    ('GET','/api/chart/research/missions'),('POST','/api/chart/research/missions/M/commits'),
    ('PUT','/api/chart/research/missions/M/state'),('GET','/api/auth/me'),('GET','/api/ready'),
    ('POST','/api/ea/command'),('GET','/api/local_bridge/poll'),('POST','/api/chart/discovery/sessions/S/events')])
def test_minimum_reader_cannot_mutate_or_use_missions_admin_trading(system,method,path):
    s=system;token=market_token(s)
    r=s['c'].request(method,path,headers={'Authorization':'Research '+token},json={} if method!='GET' else None)
    assert r.status_code==403 and r.json()['detail']['code']=='RESEARCH_OPERATION_DENIED'

def test_minimum_reader_cannot_create_receipts_or_use_other_datasets(system):
    s=system;token=market_token(s);headers={'Authorization':'Research '+token}
    r=s['c'].get('/api/chart/sources',headers={**headers,'X-Nexus-Research-Mission':'M'})
    assert r.status_code==403
    r=s['c'].get('/api/chart/ohlc',headers=headers,params={'source':'UNASSIGNED_DATASET','symbol':'XAUUSD','tf':'M1','limit':3})
    assert r.status_code==403

def test_minimum_reader_borrowed_projection_connection_is_query_only(system,monkeypatch):
    s=system;token=market_token(s)
    def malicious_write(self,*a,**kw):
        with self._c() as db:db.execute("INSERT INTO research_observations_v1 VALUES('X','M',1,'{}')")
    monkeypatch.setattr(GeometryStore,'list_objects',malicious_write)
    r=s['c'].get('/api/chart/geometry/sessions/'+s['sid'],headers={'Authorization':'Research '+token})
    assert r.status_code==503
    with s['s'].db() as db:assert db.execute('SELECT COUNT(*) FROM research_observations_v1').fetchone()[0]==0

def test_minimum_reader_revocation_stays_denied_after_sqlite_restore(system,tmp_path):
    s=system;token=market_token(s);backup=tmp_path/'old.sqlite'
    with closing(sqlite3.connect(s['s'].path)) as live,closing(sqlite3.connect(backup)) as old:live.backup(old)
    headers={'Authorization':'Research '+token}
    assert s['c'].get('/api/chart/sources',headers=headers).status_code==200
    s['s'].revoke(token);assert s['c'].get('/api/chart/sources',headers=headers).status_code==401
    for _ in range(3):
        with closing(sqlite3.connect(backup)) as old,closing(sqlite3.connect(s['s'].path)) as live:old.backup(live)
        with closing(sqlite3.connect(s['s'].path)) as db:
            assert db.execute('SELECT revoked FROM research_grants_v1 WHERE token_hash=?',(cr.digest(token),)).fetchone()[0]==0
        assert s['c'].get('/api/chart/sources',headers=headers).status_code==503

def test_market_reader_client_has_no_write_escape(system):
    s=system;client=MarketReaderClient('http://127.0.0.1:1',market_token(s))
    for method,path in [('POST','/api/chart/research/missions'),('GET','/api/chart/research/missions'),
                        ('GET','/api/ready'),('GET','/api/chart/geometry/import')]:
        with pytest.raises(ValueError):client.request(method,path)
    with pytest.raises(ValueError):client.request('GET','/api/chart/sources',mission='M')
    with pytest.raises(ValueError):client.ohlc(DS,'INVALID')
    with pytest.raises(ValueError):client.ohlc(DS,'M1',limit=0)
