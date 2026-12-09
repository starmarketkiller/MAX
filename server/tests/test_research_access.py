import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import sqlite3
import pytest
from fastapi.testclient import TestClient
import app as backend
import chart_api
import chart_store
import chart_research as cr
from chart_geometry import GeometryStore

START=int(datetime(2024,1,30,tzinfo=timezone.utc).timestamp())
DS='SYNTHETIC_RESEARCH_TEST'

@pytest.fixture(scope='module')
def prices(tmp_path_factory):
    root=tmp_path_factory.mktemp('agent_prices')
    rows=[{'time':START+i*60,'open':2000.,'high':2002.,'low':1999.,'close':2001.} for i in range(14*1440)]
    chart_store.build_store(rows,root,{'dataset_id':DS,'feed_kind':'SYNTHETIC_TEST','symbol_actual':'GOLD','symbol_aliases':['GOLD','XAUUSD'],'clock_basis':'UTC','provenance':'SYNTHETIC UNIT TEST'},None,100)
    version=hashlib.sha256((root/DS/'manifest.json').read_bytes()).hexdigest()
    return root,version

@pytest.fixture
def system(tmp_path,monkeypatch,prices):
    root,version=prices
    auth=tmp_path/'auth.json'
    auth.write_text(json.dumps({'schema':'NEXUS_CHART_AUTHORIZATION_V1','authorized_by':'owner','datasets':{DS:{'kind':'EXPLICIT_WINDOWS','windows_utc':[['2024-01-30T00:00:00Z','2024-02-13T00:00:00Z']]}}}))
    monkeypatch.setenv('NEXUS_CHART_STORE_ROOT',str(root));monkeypatch.setenv('NEXUS_CHART_AUTH_FILE',str(auth));monkeypatch.setenv('NEXUS_RESEARCH_ACCESS_ENABLED','1')
    monkeypatch.setattr(backend,'DB_PATH',str(tmp_path/'research.sqlite'))
    chart_api.reset_caches()
    store=cr.ResearchStore(backend.DB_PATH);store.initialize()
    # Synthetic operator authority outside the directory used as the DB rollback
    # domain. Kernel/mount isolation is separately gated, not claimed on Windows.
    import chart_research_security as security
    operator=tmp_path/'operator';operator.mkdir()
    authority=security.FileAuthority(operator/'authority.json',boundary=lambda:None,operator=lambda:None)
    monkeypatch.setattr(security,'configured_authority',lambda path:authority)
    security.Controller(authority,store.path).reconcile('TEST-INITIAL-AUTHORIZATION',initialize=True)
    geo=GeometryStore(backend.DB_PATH)
    sid=geo.create_session('test-owner','Synthetic research','GOLD')['session_id']
    scope={DS:{'version':version,'ranges':[[START,START+14*86400]]}}
    reader=store.provision(actor='Codex-test-reader',owner='test-owner',role=cr.READER,datasets=scope,sessions=[sid])
    writer=store.provision(actor='Codex-test-writer',owner='test-owner',role=cr.WRITER,datasets=scope,sessions=[sid])
    with TestClient(backend.app) as client:
        yield {'c':client,'s':store,'geo':geo,'sid':sid,'reader':reader,'writer':writer,'version':version,'auth':auth,'root':root,'m':monkeypatch}

def headers(s,role='writer',mid=None):
    return {'Authorization':'Research '+s[role],**({'X-Nexus-Research-Mission':mid} if mid else {})}

def create(s,approach='RETROSPECTIVE_REVERSE'):
    body={'session_id':s['sid'],'dataset_id':DS,'dataset_version':s['version'],
          'from_t':START+2*86400+8*3600,'to_t':START+2*86400+16*3600,'approach':approach,'request_key':'create-'+approach}
    r=s['c'].post(cr.PREFIX,json=body,headers=headers(s));assert r.status_code==200,r.text
    return r.json(),body

def inputs(s,m):
    mid=m['mission_id'];ids=[]
    r=s['c'].get('/api/chart/geometry/sessions/'+s['sid'],headers=headers(s,mid=mid))
    assert r.status_code==200,r.text;ids.append(r.json()['research_input_receipt']['receipt_id'])
    for tf in cr.REQUIRED_TFS:
        r=s['c'].get('/api/chart/ohlc',params={'source':DS,'symbol':'GOLD','tf':tf,'before':m['next_t']+8*3600,'limit':1000},headers=headers(s,mid=mid))
        assert r.status_code==200,r.text;ids.append(r.json()['research_input_receipt']['receipt_id'])
    return ids

def commit_body(m,ids):
    return {'request_key':'commit-'+str(m['next_t']),'expected_revision':m['revision'],
       'observations':[{'kind':'OBSERVATION','category':'STRUCTURAL_CONTEXT','text':'Synthetic technical observation; no market claim','input_receipts':ids}]}

def shape(t):
    return {'type':'hline','symbol':'GOLD','dataset_id':DS,'source':'SYNTHETIC_TEST','clock_basis':'UTC','timeframe_origin':'H4',
            'anchors':[{'t':t,'price':2000.}],'name':'Synthetic level'}

def test_reader_and_writer_are_distinct_and_never_admin(system):
    s=system;c=s['c']
    assert c.get('/api/chart/sources',headers=headers(s,'reader')).status_code==200
    assert c.post(cr.PREFIX,json={},headers=headers(s,'reader')).status_code==403
    for method,path in [('GET','/api/ready'),('GET','/api/auth/me'),('GET','/api/chart/markers'),('POST','/api/ea/command'),('GET','/api/local_bridge/poll'),('POST','/api/chart/geometry/import'),('GET','/docs')]:
        assert c.request(method,path,headers=headers(s),json={}).status_code==403,path
    assert c.get('/api/chart/sources',headers={'Authorization':'Research ncr_invalid'}).status_code==401

def test_reader_no_cookie_privilege_upgrade(system):
    s=system;r=s['c'].post('/api/auth/login',json={'email':backend.ADMIN_USER,'password':backend.ADMIN_PASSWORD})
    assert r.status_code==200
    assert s['c'].post(cr.PREFIX,json={},headers=headers(s,'reader')).status_code==403
    assert s['c'].get('/api/auth/me',headers=headers(s)).status_code==403

def test_disabled_and_datastore_failure_are_closed(system):
    s=system;s['m'].setenv('NEXUS_RESEARCH_ACCESS_ENABLED','0')
    assert s['c'].get('/api/chart/sources',headers=headers(s)).status_code==503
    s['m'].setenv('NEXUS_RESEARCH_ACCESS_ENABLED','1')
    # Inject an out-of-band storage fault; the guarded transaction itself now
    # rejects/rolls back attempts to corrupt the authoritative grant table.
    with sqlite3.connect(s['s'].path) as db:db.execute('DROP TABLE research_grants_v1')
    assert s['c'].get('/api/chart/sources',headers=headers(s)).status_code==503

def test_revocation_and_expiry_survive_store_reopen(system):
    s=system;s['s'].revoke(s['reader']);s['s']=cr.ResearchStore(backend.DB_PATH)
    assert s['c'].get('/api/chart/sources',headers=headers(s,'reader')).status_code==401
    # Expiry is simulated by time, not by corrupting the now authority-bound DB.
    original_now=cr.time.time()
    s['m'].setattr(cr.time,'time',lambda:original_now+7200)
    assert s['c'].get('/api/chart/sources',headers=headers(s)).status_code==401

def test_inflight_revocation_returns_no_prices(system):
    s=system;original=chart_api.ohlc
    def read(*a,**k):
        result=original(*a,**k);s['s'].revoke(s['reader']);return result
    s['m'].setattr(chart_api,'ohlc',read)
    r=s['c'].get('/api/chart/ohlc',params={'source':DS,'tf':'H4'},headers=headers(s,'reader'))
    assert r.status_code==401 and 'bars' not in r.json()

def test_partition_revoked_inflight_returns_no_prices(system):
    s=system;original=chart_api.ohlc
    def read(*a,**k):
        result=original(*a,**k);s['auth'].write_text('{}');return result
    s['m'].setattr(chart_api,'ohlc',read)
    r=s['c'].get('/api/chart/ohlc',params={'source':DS,'tf':'H4'},headers=headers(s))
    assert r.status_code==403 and 'bars' not in r.json()

def test_session_dataset_and_derivative_scope(system):
    s=system;foreign=s['geo'].create_session('other-owner','private')['session_id']
    assert s['c'].get('/api/chart/geometry/sessions/'+foreign,headers=headers(s)).status_code==404
    assert s['c'].get('/api/chart/ohlc',params={'source':'NOT_GRANTED','tf':'H4'},headers=headers(s)).status_code==403
    s['geo'].create_object('test-owner',s['sid'],shape(START-60))
    assert s['c'].get('/api/chart/geometry/sessions/'+s['sid'],headers=headers(s)).status_code==403

def test_create_is_idempotent_and_modes_are_retrospective(system):
    s=system;m,body=create(s)
    assert s['c'].post(cr.PREFIX,json=body,headers=headers(s)).json()['mission_id']==m['mission_id']
    body['to_t']+=14400
    assert s['c'].post(cr.PREFIX,json=body,headers=headers(s)).status_code==409
    body['approach']='CAUSAL_REPLAY'
    assert s['c'].post(cr.PREFIX,json=body,headers=headers(s)).status_code==422
    assert m['epistemic_mode']=='RETROSPECTIVE_DISCOVERY'

def test_missing_multiscale_inputs_never_advances(system):
    s=system;m,_=create(s);body=commit_body(m,['fake'])
    r=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s))
    assert r.status_code==422
    view=s['s'].view(s['s'].authenticate(s['writer']),m['mission_id'])
    assert view['next_t']==m['from_t'] and view['errors']

def test_atomic_projection_failure_rolls_back_notes_geometry_and_checkpoint(system):
    s=system;m,_=create(s);ids=inputs(s,m);body=commit_body(m,ids)
    body['geometries']=[shape(m['from_t']),{**shape(m['from_t']),'type':'order'}]
    r=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s))
    assert r.status_code==422,r.text
    view=s['s'].view(s['s'].authenticate(s['writer']),m['mission_id'])
    assert view['observations']==[] and view['coverage']==[] and view['revision']==0
    assert s['geo'].list_objects('test-owner',s['sid'])==[]

def test_success_retry_and_ai_projection_attribution(system):
    s=system;m,_=create(s);ids=inputs(s,m);body=commit_body(m,ids);body['geometries']=[shape(m['from_t'])]
    url=cr.PREFIX+'/'+m['mission_id']+'/commits'
    first=s['c'].post(url,json=body,headers=headers(s));assert first.status_code==200,first.text
    assert s['c'].post(url,json=body,headers=headers(s)).json()==first.json()
    projection=first.json()['coverage']['projections'][0]
    assert projection['origin']=='AGENT_PROPOSAL' and projection['author']=='Codex-test-writer'
    assert first.json()['observations'][0]['validation_status']=='NOT_VALIDATED'
    assert len(s['s'].view(s['s'].authenticate(s['writer']),m['mission_id'])['observations'])==1
    body['observations'][0]['text']='conflict'
    assert s['c'].post(url,json=body,headers=headers(s)).status_code==409

def test_interruption_new_client_resumes_same_structural_context(system):
    s=system;m,_=create(s,'RETROSPECTIVE_FORWARD');body=commit_body(m,inputs(s,m));body['geometries']=[shape(m['from_t'])]
    first=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s)).json()
    actor=s['s'].authenticate(s['writer']);m=s['s'].view(actor,m['mission_id'])
    paused=cr.StateChange(state='PAUSED',expected_revision=m['revision'],request_key='pause')
    s['s'].change_state(actor,m['mission_id'],paused)
    reopened=cr.ResearchStore(backend.DB_PATH);view=reopened.view(actor,m['mission_id'])
    assert view['state']=='PAUSED' and view['next_t']==first['next_t']
    running=cr.StateChange(state='RUNNING',expected_revision=view['revision'],request_key='resume')
    m=reopened.change_state(actor,m['mission_id'],running)
    with TestClient(backend.app) as new:
        previous=s['c'];s['c']=new
        try:
            ids=inputs(s,m);body=commit_body(m,ids)
            body['observations'][0]['parent_observation_id']=first['observations'][0]['observation_id']
            body['observations'][0]['structure_scale']='MINOR'
            body['observations'][0]['geometry_refs']=[{'geometry_id':first['coverage']['projections'][0]['geometry_id'],'revision':1}]
            r=new.post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s));assert r.status_code==200,r.text
        finally:s['c']=previous
    view=reopened.view(actor,m['mission_id'])
    assert view['state']=='COMPLETED' and len(view['completed_intervals'])==2 and len(view['observations'])==2

def test_two_writers_cannot_advance_same_unit_twice(system):
    s=system;m,_=create(s);body=commit_body(m,inputs(s,m));url=cr.PREFIX+'/'+m['mission_id']+'/commits'
    def submit(n):
        with TestClient(backend.app) as c:return c.post(url,json={**body,'request_key':f'competing-{n}'},headers=headers(s)).status_code
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(submit,[1,2]))==[200,409]
    assert len(s['s'].view(s['s'].authenticate(s['writer']),m['mission_id'])['observations'])==1

def test_wrong_version_and_server_owned_fields_rejected(system):
    s=system;m,body=create(s);body.update(dataset_version='0'*64,request_key='bad-version')
    assert s['c'].post(cr.PREFIX,json=body,headers=headers(s)).status_code==409
    body=commit_body(m,inputs(s,m));body['observations'][0]['validation_status']='VALIDATED'
    assert s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s)).status_code==422

def test_client_uses_https_and_never_follows_redirects():
    from chart_research_client import ResearchClient
    with pytest.raises(ValueError):ResearchClient('http://example.invalid','ncr_test')
    client=ResearchClient('http://127.0.0.1:1','ncr_test')
    with pytest.raises(ValueError):client.request('GET','/api/ea/command')

def test_research_identity_also_works_with_legacy_bearer_hardened(system):
    s=system;s['m'].setattr(backend,'HARDENED',True)
    assert s['c'].get('/api/chart/sources',headers=headers(s,'reader')).status_code==200
    token,_=backend.make_jwt('test-owner')
    assert s['c'].get('/api/chart/sources',headers={'Authorization':'Bearer '+token}).status_code==401

def test_malformed_geometry_reference_is_rejected_without_server_exception(system):
    s=system;m,_=create(s);body=commit_body(m,inputs(s,m))
    body['observations'][0]['geometry_refs']=[{'geometry_id':[],'revision':{}}]
    assert s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s)).status_code==422

def test_cross_mission_structural_memory_is_scoped_and_persistent(system):
    s=system;m,_=create(s);body=commit_body(m,inputs(s,m));body['geometries']=[shape(m['from_t'])]
    first=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s)).json()
    new,_=create(s,'RETROSPECTIVE_FORWARD');body=commit_body(new,inputs(s,new))
    body['observations'][0]['parent_observation_id']=first['observations'][0]['observation_id']
    r=s['c'].post(cr.PREFIX+'/'+new['mission_id']+'/commits',json=body,headers=headers(s))
    assert r.status_code==200,r.text
    assert r.json()['observations'][0]['parent_observation_id']==first['observations'][0]['observation_id']

def test_geometry_contact_windows_are_candidates_not_trading_signals():
    from chart_research_client import geometry_envelope_overlaps
    bars=[{'time':START,'low':1999.,'high':2001.,'completeness':'COMPLETE'},
          {'time':START+60,'low':2003.,'high':2004.,'completeness':'PARTIAL'}]
    for kind,points in [('hline',[{'t':START,'price':2000.}]),
                        ('trendline',[{'t':START,'price':2000.},{'t':START+120,'price':2002.}]),
                        ('rectangle',[{'t':START,'price':2000.},{'t':START+120,'price':2002.}])]:
        result=geometry_envelope_overlaps(bars,{'type':kind,'anchors':points},'M1')
        assert len(result['candidates'])==1 and result['tick_contact_proven'] is False
        assert result['status']=='OHLC_ENVELOPE_OVERLAP_CANDIDATE'

def test_discovery_projection_uses_existing_event_contract_and_agent_author(system):
    s=system;m,_=create(s);body=commit_body(m,inputs(s,m))
    body['events']=[{'name':'Synthetic brief reaction','dataset_id':DS,'source':'SYNTHETIC_TEST','symbol':'GOLD',
      'clock_basis':'UTC','timeframe_observation':'M1','outcome':'NO_REVERSAL',
      'pivot':{'t':m['from_t'],'price':2002.,'kind':'HIGH'},'classification':'CONTINUATION','size_class':'UNCLASSIFIED'}]
    result=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s));assert result.status_code==200,result.text
    events=s['c'].get('/api/chart/discovery/sessions/'+s['sid']+'/events',headers=headers(s,'reader')).json()['events']
    assert len(events)==1 and events[0]['author']=='Codex-test-writer'
    assert events[0]['validation_status']=='NOT_VALIDATED'

def test_actor_revoked_before_transaction_cannot_write_from_stale_context(system):
    s=system;actor=s['s'].authenticate(s['writer']);s['s'].revoke(s['writer'])
    body=cr.Mission(session_id=s['sid'],dataset_id=DS,dataset_version=s['version'],from_t=START+86400,to_t=START+86400+14400,
                    approach='RETROSPECTIVE_FORWARD',request_key='stale-actor')
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as failure:s['s'].create_mission(actor,body)
    assert failure.value.status_code==401
    with s['s'].db() as db:assert db.execute('SELECT COUNT(*) FROM research_missions_v1').fetchone()[0]==0

def test_reader_cannot_write_through_domain_methods_either(system):
    s=system;reader=s['s'].authenticate(s['reader'])
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as failure:
        s['s'].atomic(reader,'forbidden','write',{},lambda db:{'ok':True})
    assert failure.value.status_code==403

def test_corrupted_input_receipt_rejects_commit_without_advancing(system):
    s=system;m,_=create(s);ids=inputs(s,m)
    with s['s'].db(True) as db:db.execute('UPDATE research_receipts_v1 SET body=? WHERE id=?',('{}',ids[0]))
    r=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=commit_body(m,ids),headers=headers(s))
    assert r.status_code==503
    assert s['s'].view(s['s'].authenticate(s['writer']),m['mission_id'])['revision']==0

def test_authority_revoked_during_projection_rolls_back_everything(system):
    s=system;m,_=create(s);body=commit_body(m,inputs(s,m));body['geometries']=[shape(m['from_t'])]
    original=GeometryStore.create_object
    def revoke_after_projection(self,*args,**kwargs):
        value=original(self,*args,**kwargs);s['auth'].write_text('{}');return value
    s['m'].setattr(GeometryStore,'create_object',revoke_after_projection)
    r=s['c'].post(cr.PREFIX+'/'+m['mission_id']+'/commits',json=body,headers=headers(s))
    assert r.status_code==403
    with s['s'].db() as db:
        assert db.execute('SELECT COUNT(*) FROM research_observations_v1').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM chart_geo_revisions').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM research_coverage_v1').fetchone()[0]==0
