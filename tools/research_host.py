"""Isolated loopback verification host, never a Render deployment command.

Only reads an existing authorized Chart store. All state and capabilities are
new and isolated. No original price file, identity or service is modified.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

REPO=Path(__file__).resolve().parents[1]
DELIVERY=REPO.parent
RUNTIME=DELIVERY/'runtime'/'first_run'
RUNTIME.mkdir(parents=True,exist_ok=True)
PUBLIC=RUNTIME/'connection.json'
PRIVATE=RUNTIME/'capabilities.private.json'

def configure(config):
    keep={k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','USERPROFILE','APPDATA','LOCALAPPDATA','PROGRAMFILES','PROGRAMFILES(X86)'}}
    os.environ.clear();os.environ.update(keep)
    os.environ.update({'NEXUS_ENV':'DEVELOPMENT','NEXUS_DB_PATH':str(RUNTIME/'research.sqlite'),
      'JARVIS_STATE_DIR':str(RUNTIME/'jarvis'),'NEXUS_KNOWLEDGE_ROOT':str(RUNTIME/'empty-knowledge'),
      'NEXUS_ADMIN_USER':'isolated-host@example.invalid','NEXUS_ADMIN_PASSWORD':secrets.token_urlsafe(32),
      'NEXUS_JWT_SECRET':secrets.token_urlsafe(48),'NEXUS_BRIDGE_TOKEN':secrets.token_urlsafe(32),
      'NEXUS_ALLOWED_ORIGINS':f"http://127.0.0.1:{config['port']}",'NEXUS_COOKIE_SECURE':'false',
      'NEXUS_SEED_ON_START':'false','NEXUS_QUEUE_DISPATCHER_ENABLED':'false','NEXUS_LOCAL_OPERATIONS_ENABLED':'false',
      'NEXUS_REVENUE_AUTOMATION_ENABLED':'false','NEXUS_DUKASCOPY_AUTOFETCH':'false',
      'NEXUS_RESEARCH_ACCESS_ENABLED':'1','NEXUS_CHART_STORE_ROOT':config['store_root'],
      'NEXUS_CHART_AUTH_FILE':str(REPO/'server/chart_authorization.json'),
      'NEXUS_CHART_PARTITION_DIR':config['partition_metadata_dir'],'PYTHONDONTWRITEBYTECODE':'1'})
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(REPO/'server'))
    def network_boundary(event,args):
        if event=='socket.connect' and isinstance(args[1],tuple) and str(args[1][0]) not in {'127.0.0.1','::1','localhost'}:
            raise PermissionError('ISOLATED_HOST_OUTBOUND_DENIED')
    sys.addaudithook(network_boundary)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['bootstrap','serve'])
    parser.add_argument('--store-root',type=Path)
    parser.add_argument('--partition-metadata-dir',type=Path)
    parser.add_argument('--dataset',default='DUKASCOPY_XAUUSD_PHASE7')
    parser.add_argument('--port',type=int,default=8876)
    args=parser.parse_args()
    if args.action=='bootstrap':
        if PRIVATE.exists():raise RuntimeError('Verification capability file already exists; do not overwrite an active run')
        if args.store_root is None or args.partition_metadata_dir is None:parser.error('Existing authorized store and policy metadata paths required')
        config={'store_root':str(args.store_root.resolve()),'partition_metadata_dir':str(args.partition_metadata_dir.resolve()),
                'dataset_id':args.dataset,'port':args.port,'base_url':f'http://127.0.0.1:{args.port}'}
        configure(config)
        import chart_api
        from chart_research import ResearchStore,READER,WRITER
        from chart_geometry import GeometryStore
        version=chart_api._manifest_version(Path(config['store_root']),args.dataset)
        if not version:raise RuntimeError('Authorized dataset is not accessible')
        guard=chart_api.get_guard()
        ranges=guard.windows(args.dataset)
        if guard.error or not ranges:raise RuntimeError('Existing authority did not authorize this dataset')
        store=ResearchStore(RUNTIME/'research.sqlite');store.initialize()
        owner='nexus-research-verification'
        sid=GeometryStore(str(store.path)).create_session(owner,'AI research access 02','GOLD')['session_id']
        scope={args.dataset:{'version':version,'ranges':ranges}}
        reader=store.provision(actor='Codex-reader',owner=owner,role=READER,datasets=scope,sessions=[sid])
        writer=store.provision(actor='Codex',owner=owner,role=WRITER,datasets=scope,sessions=[sid])
        config.update(session_id=sid,dataset_version=version,authorized_ranges=ranges,owner=owner,
                      authority_revision=guard.snapshot().revision)
        PUBLIC.write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')
        fd=os.open(PRIVATE,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:json.dump({'reader':reader,'writer':writer},f)
        print(json.dumps({'status':'LOCAL_CAPABILITIES_PROVISIONED','actor':'Codex','roles':[READER,WRITER],
                         'dataset_id':args.dataset,'dataset_version':version,'base_url':config['base_url'],'secrets_printed':False}))
    else:
        config=json.loads(PUBLIC.read_text(encoding='utf-8'));configure(config)
        import uvicorn
        (RUNTIME/'host.pid').write_text(str(os.getpid()))
        uvicorn.run('app:app',host='127.0.0.1',port=config['port'],access_log=False)

if __name__=='__main__':main()
