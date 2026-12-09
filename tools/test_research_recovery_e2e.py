"""Separate HTTP/SQLite acceptance driver; synthetic fixtures, no private feed.

This is a reproducible reviewer input, not a claim of independent review.
"""
import shutil
import chart_research as cr
import chart_research_security as sec
from test_research_access import system,prices,headers,create,inputs,commit_body,shape,DS

def test_http_restore_rotate_resume_without_losing_context(system,tmp_path):
    s=system;mission,_=create(s)
    body=commit_body(mission,inputs(s,mission));body['geometries']=[shape(mission['from_t'])]
    committed=s['c'].post(cr.PREFIX+'/'+mission['mission_id']+'/commits',json=body,headers=headers(s))
    assert committed.status_code==200,committed.text
    before=s['c'].get(cr.PREFIX+'/'+mission['mission_id'],headers=headers(s)).json()
    backup=tmp_path/'before-revoke.sqlite';shutil.copyfile(s['s'].path,backup)
    token_a=s['writer'];s['s'].revoke(token_a)
    assert s['c'].get(cr.PREFIX+'/'+mission['mission_id'],headers=headers(s)).status_code==401
    shutil.copyfile(backup,s['s'].path)
    for _ in range(3):
        r=s['c'].get(cr.PREFIX+'/'+mission['mission_id'],headers=headers(s))
        assert r.status_code==503 and 'observations' not in r.json()
    authority=sec.configured_authority(s['s'].path)
    sec.Controller(authority,s['s'].path).reconcile('E2E-EXPLICIT-RECOVERY')
    assert s['c'].get(cr.PREFIX+'/'+mission['mission_id'],headers=headers(s)).status_code==401
    scope={DS:{'version':s['version'],'ranges':[[__import__('test_research_access').START,__import__('test_research_access').START+14*86400]]}}
    s['writer']=s['s'].provision(actor='second-authorized-synthetic-agent',owner='test-owner',role=cr.WRITER,datasets=scope,sessions=[s['sid']])
    restored=s['c'].get(cr.PREFIX+'/'+mission['mission_id'],headers=headers(s))
    assert restored.status_code==200,restored.text
    assert restored.json()['next_t']==before['next_t']
    assert restored.json()['observations']==before['observations']
    assert restored.json()['coverage']==before['coverage']
    geometries=s['c'].get('/api/chart/geometry/sessions/'+s['sid'],headers=headers(s))
    assert geometries.status_code==200 and len(geometries.json()['geometries'])==1
    # Previously committed request remains the same receipt, not a duplicate.
    assert s['c'].post(cr.PREFIX+'/'+mission['mission_id']+'/commits',json=body,headers=headers(s)).json()==committed.json()
    s['s'].revoke(token_a)
    assert s['c'].get(cr.PREFIX+'/'+mission['mission_id'],headers=headers(s)).status_code==200
    r=s['c'].post(cr.PREFIX+'/reconcile',json={'approval_ref':'client-cannot-reopen'},headers=headers(s))
    assert r.status_code==403
