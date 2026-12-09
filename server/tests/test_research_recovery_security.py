"""Synthetic rollback/crash probes. Kernel isolation is a separate release gate."""
from concurrent.futures import ThreadPoolExecutor
import json
import gc
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from threading import Event
import time

import pytest
from fastapi import HTTPException
import chart_research as cr
import chart_research_security as sec
from chart_geometry import GeometryStore

@pytest.fixture
def secured(tmp_path,monkeypatch):
    volume=tmp_path/'volume';volume.mkdir()
    operator=tmp_path/'operator';operator.mkdir()
    authority=sec.FileAuthority(operator/'authority.json',boundary=lambda:None,operator=lambda:None)
    monkeypatch.setattr(sec,'configured_authority',lambda path:authority)
    class Guard:
        def check(self,*args):pass
        def verify_all(self,*args):pass
    monkeypatch.setattr(cr.chart_api,'get_guard',lambda:Guard())
    store=cr.ResearchStore(volume/'app.sqlite');store.initialize()
    controller=sec.Controller(authority,store.path)
    controller.reconcile('TEST-INITIAL',initialize=True)
    sid=GeometryStore(str(store.path)).create_session('test','Synthetic','GOLD')['session_id']
    def provision():return store.provision(actor='test',owner='test',role=cr.WRITER,
        datasets={'SYNTHETIC':{'version':'b'*64,'ranges':[[1700000000,1700003600]]}},sessions=[sid])
    token=provision()
    return store,authority,controller,token,provision

def denied(store,token,expected=None):
    with pytest.raises(HTTPException) as e:store.authenticate(token)
    if expected:assert e.value.status_code==expected

def test_normal_restart_and_confirmed_revocation(secured):
    s,a,ctl,t,new=secured
    assert cr.ResearchStore(s.path).authenticate(t)['security_generation']==a.read()['generation']
    s.revoke(t)
    for _ in range(3):denied(cr.ResearchStore(s.path),t,401)

@pytest.mark.parametrize('whole_volume',[False,True])
def test_old_database_or_entire_backend_volume_never_reactivates(secured,tmp_path,whole_volume):
    s,a,ctl,t,new=secured
    backup=tmp_path/'backup';shutil.copytree(s.path.parent,backup)
    s.revoke(t);revoked_revision=a.read()['revision']
    for _ in range(3):
        if whole_volume:shutil.copytree(backup,s.path.parent,dirs_exist_ok=True)
        else:shutil.copyfile(backup/s.path.name,s.path)
        denied(cr.ResearchStore(s.path),t,503)
        assert a.read()['revision']==revoked_revision
    # The separate operator domain is intentionally NOT part of this restore.

@pytest.mark.parametrize('damage',['missing','truncated','unknown_schema','closed','bad_revision','bad_generation','bad_time'])
def test_security_loss_or_corruption_has_no_fallback(secured,damage):
    s,a,ctl,t,new=secured;doc=a.read()
    if damage=='missing':a.path.unlink()
    elif damage=='truncated':a.path.write_text('{')
    else:
        if damage=='unknown_schema':doc['schema']='old'
        if damage=='closed':doc['admission']='CLOSED'
        if damage=='bad_revision':doc['revision']=True
        if damage=='bad_generation':doc['generation']='invented'
        if damage=='bad_time':doc['updated_at']=float('nan')
        a.path.write_text(json.dumps(doc))
    denied(s,t,503)
    with pytest.raises((sec.AuthorityError,OSError)):
        # Lost authority never becomes a successful revoke or new issuance.
        s.revoke(t)

def test_administrative_recovery_rotates_and_preserves_research_tables(secured,tmp_path):
    s,a,ctl,t,new=secured
    with s.db(True) as db:db.execute("INSERT INTO research_observations_v1 VALUES('O','M',1,'{}')")
    old=tmp_path/'old.sqlite';shutil.copyfile(s.path,old)
    s.revoke(t);shutil.copyfile(old,s.path);denied(s,t,503)
    previous=a.read()['generation']
    result=ctl.reconcile('AUTHORIZED-RECOVERY-ONE')
    assert result['generation']!=previous and result['old_capabilities_invalidated']
    denied(s,t,401);token_b=new();assert s.authenticate(token_b)
    s.revoke(t)  # late logout/revoke A must not invalidate B
    assert s.authenticate(token_b)
    with s.db() as db:assert db.execute('SELECT COUNT(*) FROM research_observations_v1').fetchone()[0]==1
    with pytest.raises(sec.AuthorityError):ctl.reconcile('AUTHORIZED-RECOVERY-ONE')
    with pytest.raises(sec.AuthorityError):ctl.reconcile('')
    shutil.copyfile(old,s.path);denied(s,t,503);denied(s,token_b,503)
    ctl.reconcile('AUTHORIZED-RECOVERY-TWO');denied(s,t,401);denied(s,token_b,401)
    assert s.authenticate(new())

def test_lost_external_authority_requires_explicit_new_authorization(secured):
    s,a,ctl,t,new=secured;previous=a.read()['authority_id'];a.path.unlink()
    denied(s,t,503)
    with pytest.raises(sec.AuthorityError):ctl.reconcile('NOT-ENOUGH')
    ctl.reconcile('AUTHORIZED-NEW-AUTHORITY',replace_lost=True)
    assert a.read()['authority_id']!=previous
    denied(s,t,401);assert s.authenticate(new())

def test_copying_current_generation_metadata_does_not_launder_old_grants(secured,tmp_path):
    s,a,ctl,t,new=secured;backup=tmp_path/'old.sqlite';shutil.copyfile(s.path,backup)
    s.revoke(t);current=a.read();shutil.copyfile(backup,s.path)
    with sqlite3.connect(s.path) as db:
        db.execute('UPDATE research_security_v1 SET authority_id=?,generation=?,revision=?,store_id=? WHERE singleton=1',
                   tuple(current[k] for k in ('authority_id','generation','revision','store_id')))
    denied(s,t,503)  # fingerprint of actual grants is still wrong

def test_new_authority_never_implicitly_migrates_legacy_grants(secured):
    s,a,ctl,t,new=secured;a.path.unlink()
    with pytest.raises(sec.AuthorityError):ctl.reconcile('INIT-IS-NOT-RECOVERY',initialize=True)
    denied(s,t,503)

@pytest.mark.parametrize('phase',['after_deny','after_sql_commit'])
def test_real_process_crash_requires_authorized_reconciliation(secured,phase):
    s,a,ctl,t,new=secured
    code='''import os,sys
from pathlib import Path
import chart_research_security as q
a=q.FileAuthority(Path(sys.argv[1]),boundary=lambda:None,operator=lambda:None)
c=q.Controller(a,Path(sys.argv[2]))
original=a.publish
count=0
def publish(doc):
 global count
 count+=1
 if count==2 and sys.argv[3]=='after_sql_commit':os._exit(72)
 original(doc)
 if count==1 and sys.argv[3]=='after_deny':os._exit(71)
a.publish=publish
c.mutate(lambda db,authority:db.execute('UPDATE research_grants_v1 SET revoked=1'))
'''
    result=subprocess.run([sys.executable,'-c',code,str(a.path),str(s.path),phase],cwd=Path(cr.__file__).parent,
                          capture_output=True,timeout=15)
    assert result.returncode in (71,72),result.stderr
    assert a.read()['admission']=='CLOSED';denied(cr.ResearchStore(s.path),t,503)
    ctl.reconcile('RECOVERY-AFTER-CRASH');denied(s,t,401)

def test_short_writes_are_completed_before_atomic_publication(secured,monkeypatch):
    s,a,ctl,t,new=secured;write=os.write
    monkeypatch.setattr(os,'write',lambda fd,data:write(fd,data[:7]))
    s.revoke(t);denied(s,t,401)
    assert a.read()['admission']=='OPEN'

def test_partial_file_never_replaces_committed_authority(secured,monkeypatch):
    s,a,ctl,t,new=secured;before=a.path.read_bytes();write=os.write;calls=[]
    def broken(fd,data):
        if calls:raise OSError('synthetic short write failure')
        calls.append(1);return write(fd,data[:3])
    monkeypatch.setattr(os,'write',broken)
    with pytest.raises(OSError):s.revoke(t)
    assert a.path.read_bytes()==before
    # Revocation was NOT acknowledged. A remained authorized, no false success.
    assert s.authenticate(t)

def test_failed_reopen_after_sql_commit_remains_closed(secured,monkeypatch):
    s,a,ctl,t,new=secured;publish=a.publish
    def fail_open(doc):
        if doc['admission']=='OPEN':raise OSError('synthetic fsync/publication failure')
        publish(doc)
    monkeypatch.setattr(a,'publish',fail_open)
    with pytest.raises(OSError):s.revoke(t)
    denied(s,t,503)
    with sqlite3.connect(s.path) as db:assert db.execute('SELECT revoked FROM research_grants_v1').fetchone()[0]==1

def test_failure_after_open_is_uncertain_to_caller_but_never_revives_token(secured,monkeypatch):
    s,a,ctl,t,new=secured;publish=a.publish
    def fail_after_open(doc):
        publish(doc)
        if doc['admission']=='OPEN':raise OSError('synthetic lost acknowledgement')
    monkeypatch.setattr(a,'publish',fail_after_open)
    with pytest.raises(OSError):s.revoke(t)
    denied(s,t,401)
    assert a.read()['admission']=='OPEN'

def test_fsync_failure_never_reports_a_completed_revocation(secured,monkeypatch):
    s,a,ctl,t,new=secured;before=a.path.read_bytes()
    def fail_sync(fd):raise OSError('synthetic fsync failure')
    monkeypatch.setattr(os,'fsync',fail_sync)
    with pytest.raises(OSError):s.revoke(t)
    assert a.path.read_bytes()==before
    assert s.authenticate(t)  # no durable CLOSED was published, no success ACK

def test_application_never_recreates_a_missing_database(secured,tmp_path):
    s,a,ctl,t,new=secured;backup=tmp_path/'missing.sqlite';gc.collect();s.path.replace(backup)
    denied(s,t,503);assert not s.path.exists()

def test_repeat_and_concurrent_revocations_never_reactivate(secured):
    s,a,ctl,t,new=secured
    with ThreadPoolExecutor(4) as pool:list(pool.map(lambda _:s.revoke(t),range(4)))
    with ThreadPoolExecutor(8) as pool:list(pool.map(lambda _:denied(s,t,401),range(24)))

def test_revocation_is_serialized_with_inflight_write(secured):
    s,a,ctl,t,new=secured;actor=s.authenticate(t);entered=Event();release=Event();revoking=Event()
    def action(db):
        entered.set();assert release.wait(5)
        db.execute("INSERT INTO research_observations_v1 VALUES('O','M',1,'{}')")
        return {'committed_before_revoke':True}
    def revoke():revoking.set();s.revoke(t)
    with ThreadPoolExecutor(2) as pool:
        write=pool.submit(s.atomic,actor,'test','once',{},action);assert entered.wait(5)
        revoke_future=pool.submit(revoke);assert revoking.wait(5)
        assert not revoke_future.done();release.set();assert write.result(timeout=10)
        revoke_future.result(timeout=10)
    denied(s,t,401)
    with pytest.raises(HTTPException):s.atomic(actor,'test','after',{},lambda db:{'bad':True})
    with s.db() as db:assert db.execute('SELECT COUNT(*) FROM research_observations_v1').fetchone()[0]==1

def test_unconfigured_production_boundary_is_closed_even_in_dev(secured,monkeypatch):
    s,a,ctl,t,new=secured
    monkeypatch.undo()  # remove injected boundary, restore actual platform checks
    monkeypatch.setenv('NEXUS_ENV','DEV')
    monkeypatch.delenv('NEXUS_RESEARCH_SECURITY_FILE',raising=False)
    denied(s,t,503)

def test_operator_privilege_does_not_allow_application_auth_under_wrong_uid(secured):
    s,a,ctl,t,new=secured
    def wrong_uid():raise sec.AuthorityError('RESEARCH_APPLICATION_IDENTITY_INVALID')
    a.application_check=wrong_uid
    denied(s,t,503)
    s.revoke(t)  # operator action can still invalidate, never application auth
    a.application_check=lambda:None
    denied(s,t,401)

def test_windows_cannot_attest_linux_mount_or_privileges(secured,monkeypatch):
    if os.name!='nt':pytest.skip('Windows host boundary probe')
    s,a,ctl,t,new=secured;monkeypatch.undo()
    monkeypatch.setenv('NEXUS_RESEARCH_SECURITY_FILE',str(a.path))
    monkeypatch.setenv('NEXUS_RESEARCH_ROLLBACK_ROOT',str(s.path.parent))
    denied(s,t,503)

def test_untrusted_operator_domain_rollback_is_not_a_claimed_guarantee(secured,tmp_path):
    s,a,ctl,t,new=secured
    # Explicit impossibility control: restoring BOTH trust domains defeats a
    # local-only registry. Report this result, never claim entire-host protection.
    dbcopy=tmp_path/'both.sqlite';shutil.copyfile(s.path,dbcopy);authority=a.path.read_bytes()
    s.revoke(t);denied(s,t,401)
    shutil.copyfile(dbcopy,s.path);a.path.write_bytes(authority)
    assert s.authenticate(t)
