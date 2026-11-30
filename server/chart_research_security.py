"""Operator authority outside the backend rollback domain. No HTTP management.

Production requires a distinct Linux mount, root-only writer and the existing
Chart authority boundary policy. Windows tests inject only the boundary probe;
they do NOT prove the physical topology. Never auto-bootstrap on application boot.
"""
import sys
if __name__=='__main__':
    # Direct execution from the app directory is not an operator interface.
    # The installed immutable launcher verifies the bundle under python -I.
    sys.stderr.write('USE_TRUSTED_RESEARCH_SECURITY_BOOTSTRAP\n')
    raise SystemExit(2)
from contextlib import contextmanager, closing
import json
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import time
import stat
import types
from uuid import uuid4

SCHEMA='NEXUS_RESEARCH_SECURITY_V1'
META='CREATE TABLE IF NOT EXISTS research_security_v1 (singleton INTEGER PRIMARY KEY CHECK(singleton=1),authority_id TEXT NOT NULL,generation TEXT NOT NULL,revision INTEGER NOT NULL,store_id TEXT NOT NULL)'

class AuthorityError(Exception):
    """Codes only: never log capability material or underlying file contents."""

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'))

def _unique_json_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        result[key]=value
    return result

def _invalid_json_constant(value):raise AuthorityError('RESEARCH_AUTHORITY_INVALID')

def grants_digest(db):
    rows=[list(row) for row in db.execute('SELECT token_hash,grant_id,body,expires,revoked FROM research_grants_v1 ORDER BY token_hash')]
    return hashlib.sha256(canonical(rows).encode()).hexdigest()

def require_operator():
    if os.name!='posix' or os.geteuid()!=0 or not sys.flags.isolated:
        raise AuthorityError('RESEARCH_ISOLATED_OPERATOR_REQUIRED')

def _verified_code_bytes(path):
    """Minimal stdlib preflight, before importing any application helper.

    The interpreter/stdlib and initial immutable bootstrap are trusted. This
    function cannot make arbitrary app-owned code safe to execute as root.
    """
    if sys.platform!='linux':raise AuthorityError('RESEARCH_CODE_PLATFORM_UNVERIFIED')
    path=Path(path).absolute()
    for entry in (*reversed(path.parents),path):
        s=os.lstat(entry)
        if stat.S_ISLNK(s.st_mode) or s.st_uid!=0:raise AuthorityError('RESEARCH_SECURITY_CODE_NOT_IMMUTABLE')
        if entry==path:
            if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o022:raise AuthorityError('RESEARCH_SECURITY_CODE_NOT_IMMUTABLE')
        elif not stat.S_ISDIR(s.st_mode) or (s.st_mode & 0o022 and not s.st_mode & stat.S_ISVTX):
            raise AuthorityError('RESEARCH_SECURITY_CODE_NOT_IMMUTABLE')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        checked=os.fstat(fd)
        if checked.st_uid!=0 or checked.st_mode & 0o022 or not stat.S_ISREG(checked.st_mode) or (checked.st_dev,checked.st_ino)!=(s.st_dev,s.st_ino):
            raise AuthorityError('RESEARCH_SECURITY_CODE_CHANGED')
        with os.fdopen(fd,'rb',closefd=False) as stream:raw=stream.read(1024*1024+1)
        after=os.fstat(fd)
        if len(raw)>1024*1024 or (after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=(checked.st_size,checked.st_mtime_ns,checked.st_ctime_ns):
            raise AuthorityError('RESEARCH_SECURITY_CODE_CHANGED')
        return raw
    finally:os.close(fd)

def _trusted_chart_helper():
    """Fixed sibling, exact verified bytes; never import chart_authority_ctl by name."""
    _verified_code_bytes(Path(__file__))
    path=Path(__file__).absolute().with_name('chart_authority_ctl.py')
    raw=_verified_code_bytes(path)
    name='_nexus_verified_chart_authority_'+uuid4().hex
    module=types.ModuleType(name);module.__file__=str(path);sys.modules[name]=module
    try:exec(compile(raw,str(path),'exec'),module.__dict__)
    finally:sys.modules.pop(name,None)
    return module

class FileAuthority:
    def __init__(self,path,*,boundary,operator=require_operator,application_check=lambda:None):
        self.path=Path(path).absolute();self.boundary=boundary
        self.operator=operator
        self.application_check=application_check
        self.lock_path=self.path.with_suffix('.lock')

    def check_boundary(self):self.boundary()

    @contextmanager
    def lease(self,exclusive=False):
        self.check_boundary()
        flags=os.O_RDWR|os.O_CREAT if exclusive else os.O_RDONLY
        flags |= getattr(os,'O_NOFOLLOW',0)
        fd=os.open(self.lock_path,flags,0o644)
        try:
            if os.name=='nt':
                import msvcrt
                if exclusive and os.fstat(fd).st_size==0:os.write(fd,b'0');os.fsync(fd)
                os.lseek(fd,0,os.SEEK_SET)
                msvcrt.locking(fd,msvcrt.LK_LOCK if exclusive else msvcrt.LK_RLCK,1)
            else:
                import fcntl
                fcntl.flock(fd,fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            yield
        finally:
            if os.name=='nt':
                os.lseek(fd,0,os.SEEK_SET)
                try:msvcrt.locking(fd,msvcrt.LK_UNLCK,1)
                except OSError:pass
            else:fcntl.flock(fd,fcntl.LOCK_UN)
            os.close(fd)

    def read(self):
        self.check_boundary()
        fd=os.open(self.path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        with os.fdopen(fd,'rb') as stream:raw=stream.read(1024*1024+1)
        if len(raw)>1024*1024:raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        try:doc=json.loads(raw,object_pairs_hook=_unique_json_object,parse_constant=_invalid_json_constant)
        except (ValueError,UnicodeError):raise AuthorityError('RESEARCH_AUTHORITY_INVALID') from None
        fields={'schema','authority_id','generation','revision','store_id','admission','approval_refs','updated_at','grants_sha256'}
        if (not isinstance(doc,dict) or set(doc)!=fields or doc['schema']!=SCHEMA or
                not isinstance(doc['admission'],str) or doc['admission'] not in {'OPEN','CLOSED'}):
            raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        for key in ('authority_id','generation','store_id'):
            if not isinstance(doc[key],str) or len(doc[key])!=32 or any(c not in '0123456789abcdef' for c in doc[key]):
                raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        if type(doc['revision']) is not int or doc['revision']<1 or not isinstance(doc['approval_refs'],list) or not all(isinstance(x,str) and 1<=len(x)<=200 for x in doc['approval_refs']):
            raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        if type(doc['updated_at']) not in (int,float) or not 0<doc['updated_at']<4102444800:
            raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        if not isinstance(doc['grants_sha256'],str) or len(doc['grants_sha256'])!=64 or any(c not in '0123456789abcdef' for c in doc['grants_sha256']):
            raise AuthorityError('RESEARCH_AUTHORITY_INVALID')
        return doc

    def publish(self,doc):
        """Called under operator EX lease; fsync file then replace+fsync directory.

        Windows directory fsync is not supported by this implementation: tests
        exercise process crashes, not power-loss durability on NTFS.
        """
        self.check_boundary()
        raw=(canonical(doc)+'\n').encode()
        tmp=self.path.parent/('.research-pending-'+secrets.token_hex(12))
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o644)
        try:
            view=memoryview(raw)
            while view:
                count=os.write(fd,view)
                if count<=0:raise OSError('short security write')
                view=view[count:]
            os.fsync(fd)
        finally:os.close(fd)
        os.replace(tmp,self.path)
        if os.name=='posix':
            dfd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(dfd)
            finally:os.close(dfd)

    def validate(self,db):
        doc=self.read()
        row=db.execute('SELECT authority_id,generation,revision,store_id FROM research_security_v1 WHERE singleton=1').fetchone()
        expected=tuple(doc[k] for k in ('authority_id','generation','revision','store_id'))
        if doc['admission']!='OPEN' or row is None or tuple(row)!=expected or grants_digest(db)!=doc['grants_sha256']:
            raise AuthorityError('RESEARCH_RECOVERY_REQUIRED')
        return doc

def configured_authority(db_path):
    """No DEV/environment override for the kernel boundary. Tests inject a probe."""
    raw=os.environ.get('NEXUS_RESEARCH_SECURITY_FILE','')
    rollback=os.environ.get('NEXUS_RESEARCH_ROLLBACK_ROOT','')
    if not raw or not rollback:raise AuthorityError('RESEARCH_AUTHORITY_NOT_CONFIGURED')
    path=Path(raw).absolute();volume=Path(rollback).absolute();database=Path(db_path).resolve()
    def boundary():
        if os.name!='posix' or not hasattr(os,'geteuid'):
            raise AuthorityError('RESEARCH_AUTHORITY_PLATFORM_UNVERIFIED')
        helper=_trusted_chart_helper()
        RealFs,App,chain_for,evaluate_boundary=helper.RealFs,helper.App,helper.chain_for,helper.evaluate_boundary
        # The application is unprivileged. Controller may be root but inspects
        # the exact same configured app UID/GID, never root's own permissions.
        try:
            uid=int(os.environ['NEXUS_RESEARCH_APP_UID']);gid=int(os.environ['NEXUS_RESEARCH_APP_GID'])
            import pwd,grp
            account=pwd.getpwuid(uid)
            if account.pw_gid!=gid:raise ValueError('primary group mismatch')
            groups=tuple({gid,*[g.gr_gid for g in grp.getgrall() if account.pw_name in g.gr_mem]})
            if os.geteuid()==uid:groups=tuple({gid,*os.getgroups()})
        except (KeyError,ValueError):raise AuthorityError('RESEARCH_AUTHORITY_IDENTITY_UNVERIFIED') from None
        if uid<=0 or gid<=0 or os.geteuid() not in (0,uid):raise AuthorityError('RESEARCH_AUTHORITY_IDENTITY_UNVERIFIED')
        if not database.is_relative_to(volume.resolve()):raise AuthorityError('RESEARCH_ROLLBACK_ROOT_INVALID')
        if path.is_relative_to(volume) or volume.is_relative_to(path.parent):raise AuthorityError('RESEARCH_AUTHORITY_SAME_ROLLBACK_DOMAIN')
        if not volume.is_dir() or not os.path.ismount(volume):raise AuthorityError('RESEARCH_ROLLBACK_MOUNT_UNVERIFIED')
        if path.parent.stat().st_dev==volume.stat().st_dev:raise AuthorityError('RESEARCH_AUTHORITY_SAME_DEVICE')
        if not os.path.ismount(path.parent):raise AuthorityError('RESEARCH_AUTHORITY_MOUNT_UNVERIFIED')
        # Container overlay/tmpfs is not a persistent independent authority.
        # Backup/restore independence remains an operator/infrastructure gate.
        mount_types=[]
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            before,separator,after=line.partition(' - ')
            if separator and len(before.split())>=5:
                mounted=before.split()[4].replace('\\040',' ').replace('\\134','\\')
                if mounted==str(path.parent):mount_types.append(after.split()[0])
        if len(mount_types)!=1 or mount_types[0] not in {'ext4','xfs'}:
            raise AuthorityError('RESEARCH_AUTHORITY_FILESYSTEM_UNVERIFIED')
        fs=RealFs();app=App(uid,gid,groups)
        for target in (path.parent,path,path.with_suffix('.lock')):
            if target.exists():
                chain=chain_for(fs,str(target))
                if any(n.uid!=0 for n in chain) or evaluate_boundary(chain,app):raise AuthorityError('RESEARCH_AUTHORITY_BOUNDARY_INVALID')
            elif target==path.parent:raise AuthorityError('RESEARCH_AUTHORITY_BOUNDARY_INVALID')
            if target.is_symlink():raise AuthorityError('RESEARCH_AUTHORITY_BOUNDARY_INVALID')
    def application_check():
        try:uid=int(os.environ['NEXUS_RESEARCH_APP_UID']);gid=int(os.environ['NEXUS_RESEARCH_APP_GID'])
        except (KeyError,ValueError):raise AuthorityError('RESEARCH_AUTHORITY_IDENTITY_UNVERIFIED') from None
        if os.name!='posix' or uid<=0 or gid<=0 or os.geteuid()!=uid or os.getegid()!=gid:
            raise AuthorityError('RESEARCH_APPLICATION_IDENTITY_INVALID')
        # Validate the actually loaded application module, not an unused copy
        # in the operator bundle. The operator never imports this module.
        application=sys.modules.get('chart_research')
        if application is None or not getattr(application,'__file__',None):raise AuthorityError('RESEARCH_APPLICATION_CODE_UNVERIFIED')
        _verified_code_bytes(Path(application.__file__))
    return FileAuthority(path,boundary=boundary,application_check=application_check)

class Controller:
    """Trusted Python control interface; production requires root for every write.

    Boundary injection is for isolated tests, not an environment-configurable
    bypass. An application cannot repair admission through its REST credential.
    """
    def __init__(self,authority,db_path):self.authority=authority;self.path=Path(db_path).resolve()

    def _operator(self):
        self.authority.operator()
        self.authority.check_boundary()

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=5)) as db:
            db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
            try:yield db;db.commit()
            except BaseException:db.rollback();raise

    def mutate(self,action):
        self._operator()
        with self.authority.lease(True):
            with self._db() as db:
                current=self.authority.validate(db)
                pending={**current,'admission':'CLOSED','revision':current['revision']+1,'updated_at':time.time()}
                self.authority.publish(pending)  # durable deny before any SQL mutation
                result=action(db,current)
                db.execute('UPDATE research_security_v1 SET revision=? WHERE singleton=1',(pending['revision'],))
                committed_digest=grants_digest(db)
            self.authority.publish({**pending,'admission':'OPEN','grants_sha256':committed_digest})
            return result

    def reconcile(self,approval_ref,*,initialize=False,replace_lost=False):
        self._operator()
        if not isinstance(approval_ref,str) or not 1<=len(approval_ref)<=200:raise AuthorityError('RESEARCH_APPROVAL_REQUIRED')
        if initialize and replace_lost:raise AuthorityError('RESEARCH_APPROVAL_INVALID')
        with self.authority.lease(True):
            if initialize and self.authority.path.exists():raise AuthorityError('RESEARCH_ALREADY_INITIALIZED')
            old=None
            try:old=self.authority.read()
            except (OSError,AuthorityError):
                if not initialize and not replace_lost:raise AuthorityError('RESEARCH_AUTHORITY_LOST') from None
            if initialize and old is not None:raise AuthorityError('RESEARCH_ALREADY_INITIALIZED')
            if old and approval_ref in old['approval_refs']:raise AuthorityError('RESEARCH_APPROVAL_ALREADY_USED')
            fresh={'schema':SCHEMA,'authority_id':old['authority_id'] if old else uuid4().hex,'generation':uuid4().hex,
                'store_id':uuid4().hex,'revision':old['revision']+1 if old else 1,'admission':'CLOSED',
                'approval_refs':(old['approval_refs'] if old else [])+[approval_ref],'updated_at':time.time(),'grants_sha256':'0'*64}
            with self._db() as db:
                count=db.execute('SELECT COUNT(*) FROM research_grants_v1').fetchone()[0]
                if initialize and count:raise AuthorityError('RESEARCH_LEGACY_GRANTS_REQUIRE_RECOVERY')
                self.authority.publish(fresh)
                db.execute(META)
                db.execute('UPDATE research_grants_v1 SET revoked=1')
                db.execute('DELETE FROM research_security_v1')
                db.execute('INSERT INTO research_security_v1 VALUES(1,?,?,?,?)',tuple(fresh[k] for k in ('authority_id','generation','revision','store_id')))
                committed_digest=grants_digest(db)
            self.authority.publish({**fresh,'admission':'OPEN','grants_sha256':committed_digest})
            return {'generation':fresh['generation'],'revision':fresh['revision'],'old_capabilities_invalidated':True,'approval_ref':approval_ref}

def main(argv=None):
    """Explicit controller action; never called from backend startup or REST."""
    if not sys.flags.isolated:
        print(json.dumps({'status':'DENIED','code':'RESEARCH_OPERATOR_ISOLATION_REQUIRED'}));return 2
    import argparse
    parser=argparse.ArgumentParser(description='Operator-only research admission; no automatic repair')
    parser.add_argument('--database',type=Path,required=True)
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('status')
    recover=commands.add_parser('reconcile')
    recover.add_argument('--approval-ref',required=True)
    group=recover.add_mutually_exclusive_group()
    group.add_argument('--initialize',action='store_true')
    group.add_argument('--replace-lost',action='store_true')
    args=parser.parse_args(argv)
    try:
        authority=configured_authority(args.database)
        ctl=Controller(authority,args.database)
        if args.command=='reconcile':
            result=ctl.reconcile(args.approval_ref,initialize=args.initialize,replace_lost=args.replace_lost)
        else:
            with authority.lease(),closing(sqlite3.connect(args.database.as_uri()+'?mode=rw',uri=True)) as db:
                doc=authority.validate(db)
                result={k:doc[k] for k in ('authority_id','generation','revision','admission')}
        print(json.dumps(result));return 0
    except (AuthorityError,OSError,sqlite3.Error,ValueError):
        print(json.dumps({'status':'DENIED','code':'RESEARCH_SECURITY_ACTION_FAILED'}));return 1
