"""Independent public-API rollback counterexample; synthetic data only."""
import argparse
import gc
import json
from pathlib import Path
import shutil
import sys
import tempfile

p=argparse.ArgumentParser();p.add_argument('--server',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
args=p.parse_args();sys.dont_write_bytecode=True;sys.path.insert(0,str(args.server.resolve()))
from fastapi import HTTPException
import chart_research as cr
from chart_geometry import GeometryStore
class Scope:
    def check(self,*a):pass
cr.chart_api.get_guard=lambda:Scope()
results=[]
with tempfile.TemporaryDirectory(prefix='probe-',dir=args.output.parent,ignore_cleanup_errors=True) as tmp:
    root=Path(tmp);volume=root/'backend-volume';volume.mkdir()
    store=cr.ResearchStore(volume/'research.sqlite');store.initialize()
    # The fixed candidate exposes a trusted-controller interface, never HTTP.
    # Physical external-mount/POSIX isolation is NOT asserted by this Windows probe.
    try:import chart_research_security as security
    except ImportError:security=None
    if security:
        (root/'operator-domain').mkdir()
        authority=security.FileAuthority(root/'operator-domain'/'authority.json',boundary=lambda:None,operator=lambda:None)
        security.configured_authority=lambda _path:authority
        security.Controller(authority,store.path).reconcile('SYNTHETIC-PROBE-INITIAL',initialize=True)
    sid=GeometryStore(str(store.path)).create_session('probe-owner','Synthetic rollback','GOLD')['session_id']
    token=store.provision(actor='probe',owner='probe-owner',role=cr.READER,
        datasets={'SYNTHETIC':{'version':'a'*64,'ranges':[[1700000000,1700003600]]}},sessions=[sid])
    backup=root/'old.sqlite';shutil.copyfile(store.path,backup)
    for iteration in range(3):
        # Do not modify credentials or suppress denial after a restore.
        if iteration==0:store.revoke(token)
        def accepted():
            try:cr.ResearchStore(store.path).authenticate(token);return True
            except HTTPException:return False
        before=accepted();shutil.copyfile(backup,store.path);after=accepted()
        results.append({'iteration':iteration+1,'accepted_before_restore':before,'accepted_after_restore':after})
        if security is None:store.revoke(token)
    report={'baseline_or_candidate':str(args.server),'synthetic':True,'repeat_count':3,'results':results,
        'obsolete_capability_never_reactivated':all(not r['accepted_after_restore'] for r in results),
        'physical_volume_isolation':'NOT_TESTED','secrets_recorded':False}
    gc.collect()
args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report))
sys.exit(0 if report['obsolete_capability_never_reactivated'] else 1)
