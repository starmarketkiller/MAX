"""Native Linux synthetic proof. No installations, mounts, accounts or services.

Requires root in an ALREADY AUTHORIZED disposable Linux test environment, never
on production. Uses existing nobody identity, own scratch files and subprocesses.
Windows returns NOT_RUN, never a simulated PASS. The baseline code is hash-pinned.
"""
import argparse
import sys
if __name__=='__main__' and sys.platform=='linux' and not sys.flags.isolated:
    sys.stderr.write('Run the approved synthetic Linux harness with python3 -I\n')
    raise SystemExit(2)
from pathlib import Path
import os
import json
import hashlib
import shutil
import tempfile
import subprocess

BASELINE_SHA='312381a777f0b474c02f0b55629f0d1e16fa3eae650220da5c9727b9742fda2c'

def main():
    p=argparse.ArgumentParser();p.add_argument('--source-dir',type=Path,required=True)
    p.add_argument('--baseline-security',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();out=args.output.absolute();out.parent.mkdir(parents=True,exist_ok=True)
    def finish(doc,code):out.write_text(json.dumps(doc,indent=2)+'\n');print(json.dumps(doc));return code
    if sys.platform!='linux' or not hasattr(os,'geteuid') or os.geteuid()!=0:
        return finish({'status':'NOT_RUN','reason':'EXISTING_AUTHORIZED_LINUX_ROOT_ENVIRONMENT_REQUIRED',
            'native_cases_executed':0,'native_cases_planned':12,'platform':sys.platform,'production_authority_attested':False},4)
    import pwd
    try:account=pwd.getpwnam('nobody')
    except KeyError:return finish({'status':'NOT_RUN','reason':'EXISTING_UNPRIVILEGED_TEST_IDENTITY_MISSING'},4)
    baseline=args.baseline_security.read_bytes()
    if hashlib.sha256(baseline).hexdigest()!=BASELINE_SHA:
        return finish({'status':'DENIED','reason':'BASELINE_HASH_MISMATCH'},2)
    source=args.source_dir.resolve();results=[]
    # Code fixtures must have root-owned ancestors even if the checkout/output
    # belongs to the CI runner. /tmp's root sticky bit protects root-owned child.
    parent=Path('/tmp')
    base=Path(tempfile.mkdtemp(prefix='nexus-native-owned-',dir=parent));os.chmod(base,0o755)
    try:
        launcher=base/'nexus-research-security'
        shutil.copyfile(source/'research_security_bootstrap.py',launcher);os.chmod(launcher,0o755)
        bundle=base/'bundle';bundle.mkdir(mode=0o755)
        for name in ('chart_research_security.py','chart_authority_ctl.py'):
            shutil.copyfile(source/name,bundle/name);os.chmod(bundle/name,0o644)
        shadow=base/'shadow';shadow.mkdir(mode=0o755)
        marker=base/'untrusted-code-ran'
        (shadow/'chart_authority_ctl.py').write_text('open('+repr(str(marker))+',"w").write("UNTRUSTED")\n')
        os.chmod(shadow/'chart_authority_ctl.py',0o666)
        env={k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','LANG','LC_ALL')}
        env.update(PYTHONDONTWRITEBYTECODE='1',NEXUS_RESEARCH_SECURITY_FILE=str(base/'admission.json'),
            NEXUS_RESEARCH_ROLLBACK_ROOT=str(base/'volume'),NEXUS_RESEARCH_APP_UID=str(account.pw_uid),
            NEXUS_RESEARCH_APP_GID=str(account.pw_gid),PYTHONPATH=str(shadow))
        (base/'volume').mkdir(mode=0o755)
        def invoke(*rest,isolated=True,user=None):
            argv=[sys.executable]+(['-I'] if isolated else [])+[str(launcher),'--bundle',str(bundle),*rest]
            kw={'user':user,'group':account.pw_gid,'extra_groups':[]} if user is not None else {}
            return subprocess.run(argv,cwd=shadow,env=env,capture_output=True,text=True,timeout=15,**kw)
        def case(name,fn):
            try:details=fn();results.append({'case':name,'status':'PASS','details':details})
            except Exception as e:results.append({'case':name,'status':'FAIL','error':type(e).__name__})
        def no_marker():
            if marker.exists():marker.unlink()
        def denied_member():
            no_marker();p=invoke('--database',str(base/'volume/db.sqlite'),'status')
            assert p.returncode!=0 and not marker.exists();return {'helper_executed':False,'returncode':p.returncode}
        def red():
            no_marker();old=base/'baseline_security.py';old.write_bytes(baseline)
            code='''import sys,types,os
from pathlib import Path
sys.path.insert(0,sys.argv[2])
m=types.ModuleType('baseline_review');m.__file__=sys.argv[1];sys.modules[m.__name__]=m
exec(compile(Path(sys.argv[1]).read_bytes(),sys.argv[1],'exec'),m.__dict__)
a=m.configured_authority(Path(sys.argv[3])/'volume/db.sqlite')
try:a.check_boundary()
except Exception:pass
'''
            p=subprocess.run([sys.executable,'-I','-c',code,str(old),str(shadow),str(base)],env=env,capture_output=True,timeout=15)
            assert p.returncode==0 and marker.exists() and marker.stat().st_uid==0
            no_marker();return {'baseline_untrusted_helper_executed_as_uid':0,'synthetic_marker_only':True}
        case('red_baseline_imports_untrusted_helper',red)
        (shadow/'json.py').write_text('open('+repr(str(marker))+',"w").write("SHADOW_STDLIB")\n')
        def good():
            p=invoke('--verify-only');assert p.returncode==0 and json.loads(p.stdout)['status']=='VERIFIED_CODE_ONLY'
            return {'verified_root_owned_files':2}
        case('green_immutable_bundle_verified',good)
        helper=bundle/'chart_authority_ctl.py';original=helper.read_bytes()
        def writable():
            helper.write_bytes(original+('\nopen('+repr(str(marker))+',"w").write("UNTRUSTED")\n').encode())
            os.chmod(helper,0o666)
            try:return denied_member()
            finally:os.chmod(helper,0o644);helper.write_bytes(original)
        case('green_world_writable_helper_not_executed',writable)
        def owned():
            os.chown(helper,account.pw_uid,account.pw_gid)
            try:return denied_member()
            finally:os.chown(helper,0,0)
        case('green_app_owned_helper_not_executed',owned)
        def linked():
            target=base/'symlink-target.py';target.write_bytes(original);os.chmod(target,0o644)
            helper.unlink();helper.symlink_to(target)
            try:return denied_member()
            finally:helper.unlink();helper.write_bytes(original);os.chmod(helper,0o644)
        case('green_symlink_helper_denied',linked)
        def ancestor():
            os.chmod(bundle,0o777)
            try:return denied_member()
            finally:os.chmod(bundle,0o755)
        case('green_writable_ancestor_denied',ancestor)
        case('green_pythonpath_and_cwd_shadow_not_executed',denied_member)
        def nonisolated():
            no_marker();p=invoke('--verify-only',isolated=False)
            assert p.returncode==2 and not marker.exists();return {'blocked_before_shadow_stdlib_import':True}
        case('green_nonisolated_launcher_refused',nonisolated)
        def unprivileged(operation):
            code='''import sys,os
from pathlib import Path
p=Path(sys.argv[1])
try:
 if sys.argv[2]=='write':p.write_text('FORBIDDEN')
 else:p.rename(p.with_name('FORBIDDEN_RENAME'))
 print('ALLOWED')
except PermissionError:print('DENIED:'+str(os.geteuid()))
'''
            before=helper.read_bytes()
            p=subprocess.run([sys.executable,'-I','-c',code,str(helper),operation],user=account.pw_uid,
                group=account.pw_gid,extra_groups=[],capture_output=True,text=True,timeout=10)
            assert p.stdout.strip()=='DENIED:'+str(account.pw_uid) and helper.read_bytes()==before
            return {'actual_kernel_uid':account.pw_uid,'operation_denied':operation}
        case('green_unprivileged_cannot_write_bundle',lambda:unprivileged('write'))
        case('green_unprivileged_cannot_replace_bundle',lambda:unprivileged('rename'))
        def operator():
            p=invoke('--verify-only',user=account.pw_uid);assert p.returncode==2
            return {'unprivileged_operator_denied':True}
        case('green_unprivileged_operator_refused',operator)
        def direct():
            p=subprocess.run([sys.executable,'-I',str(bundle/'chart_research_security.py'),'--help'],capture_output=True,text=True,timeout=10)
            assert p.returncode==2 and 'USE_TRUSTED' in p.stderr
            return {'direct_application_cli_refused':True}
        case('green_direct_application_cli_refused',direct)
        passed=sum(x['status']=='PASS' for x in results)
        return finish({'status':'PASS' if passed==12 else 'FAIL','native_cases_executed':len(results),'native_cases_passed':passed,
            'native_cases_planned':12,'platform':sys.platform,'operator_uid':os.geteuid(),'unprivileged_uid':account.pw_uid,
            'cases':results,'actual_render_or_power_loss_attested':False,'no_accounts_mounts_or_services_created':True},0 if passed==12 else 1)
    finally:
        # Only this process's newly created scratch tree, beneath output/runtime.
        assert base.resolve().is_relative_to(parent.resolve()) and base.name.startswith('nexus-native-owned-') and not base.is_symlink()
        shutil.rmtree(base)

if __name__=='__main__':raise SystemExit(main())
