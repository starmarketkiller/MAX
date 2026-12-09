#!/usr/local/bin/python3 -I
"""Immutable operator entry point. Interpreter/stdlib/this launcher are trust roots.

Install outside /app. No application imports, PYTHONPATH, cwd or user site.
All bundle members are checked before any member is executed. -I is mandatory.
"""
import sys
if __name__=='__main__' and not sys.flags.isolated:
    sys.stderr.write('RESEARCH_BOOTSTRAP_ISOLATION_REQUIRED\n')
    raise SystemExit(2)

import os
import stat
from pathlib import Path
import json
import hashlib
import types
import argparse

class BootstrapDenied(Exception):pass

def verified_bytes(path):
    """Stage zero must not import the policy it is about to authenticate.

    Root-owned sticky directories are allowed only because every subsequent
    component is root-owned too. Other group/world-writable ancestors fail.
    Code is copied fresh from an approved artifact, never promoted by chown.
    """
    if sys.platform!='linux':raise BootstrapDenied('LINUX_REQUIRED')
    path=Path(path).absolute()
    for entry in (*reversed(path.parents),path):
        s=os.lstat(entry)
        if stat.S_ISLNK(s.st_mode) or s.st_uid!=0:raise BootstrapDenied('UNTRUSTED_CODE_OWNER_OR_LINK')
        if entry==path:
            if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o022:raise BootstrapDenied('WRITABLE_OR_INVALID_CODE')
        elif not stat.S_ISDIR(s.st_mode) or (s.st_mode & 0o022 and not s.st_mode & stat.S_ISVTX):
            raise BootstrapDenied('WRITABLE_CODE_ANCESTOR')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        checked=os.fstat(fd)
        if checked.st_uid!=0 or checked.st_mode & 0o022 or not stat.S_ISREG(checked.st_mode):raise BootstrapDenied('CODE_CHANGED')
        if (checked.st_dev,checked.st_ino)!=(s.st_dev,s.st_ino):raise BootstrapDenied('CODE_REPLACED')
        with os.fdopen(fd,'rb',closefd=False) as stream:raw=stream.read(1024*1024+1)
        if len(raw)>1024*1024:raise BootstrapDenied('CODE_SIZE_LIMIT')
        after=os.fstat(fd)
        if (after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=(checked.st_size,checked.st_mtime_ns,checked.st_ctime_ns):
            raise BootstrapDenied('CODE_CHANGED')
        return raw
    finally:os.close(fd)

def main(argv=None):
    parser=argparse.ArgumentParser(description='Trusted research security controller')
    parser.add_argument('--bundle',type=Path,default=Path(__file__).absolute().parent.parent/'lib/nexus-research-security')
    parser.add_argument('--verify-only',action='store_true')
    args,rest=parser.parse_known_args(argv)
    try:
        if not sys.flags.isolated:raise BootstrapDenied('ISOLATION_REQUIRED')
        if not hasattr(os,'geteuid') or os.geteuid()!=0:raise BootstrapDenied('OPERATOR_REQUIRED')
        verified_bytes(Path(__file__))
        paths={name:args.bundle/name for name in ('chart_research_security.py','chart_authority_ctl.py')}
        blobs={name:verified_bytes(path) for name,path in paths.items()}
        if args.verify_only:
            print(json.dumps({'status':'VERIFIED_CODE_ONLY','code_sha256':{name:hashlib.sha256(raw).hexdigest() for name,raw in blobs.items()},
                'authority_or_ingress_attested':False}));return 0
        # Execute exactly the bytes checked above; do not reopen through an
        # import loader and never consult an app-controlled Python search path.
        name='_nexus_research_security_operator'
        module=types.ModuleType(name);module.__file__=str(paths['chart_research_security.py'])
        sys.modules[name]=module
        exec(compile(blobs['chart_research_security.py'],module.__file__,'exec'),module.__dict__)
        return module.main(rest)
    except (BootstrapDenied,OSError,ValueError):
        print(json.dumps({'status':'DENIED','code':'RESEARCH_BOOTSTRAP_UNTRUSTED'}));return 2

if __name__=='__main__':raise SystemExit(main())
