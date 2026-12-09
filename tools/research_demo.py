"""Tool bridge used by Codex to inspect real inputs and submit its own notes.

The file contains no market strategy or simulated AI callback. Notes are given
explicitly by the connected agent in an action document, not manufactured here.
"""
import argparse
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[1]
ROOT=REPO.parent
RUNTIME=ROOT/'runtime/first_run'
sys.dont_write_bytecode=True
sys.path.insert(0,str(REPO/'server'))
from chart_research_client import ResearchClient,ResearchHTTPError

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['connect','create','context','commit','retry','pause','resume','view'])
    p.add_argument('--mission');p.add_argument('--from-t',type=int);p.add_argument('--to-t',type=int)
    p.add_argument('--approach',choices=['RETROSPECTIVE_REVERSE','RETROSPECTIVE_FORWARD'],default='RETROSPECTIVE_REVERSE')
    p.add_argument('--actions',type=Path)
    args=p.parse_args()
    config=json.loads((RUNTIME/'connection.json').read_text())
    caps=json.loads((RUNTIME/'capabilities.private.json').read_text())
    trace=[];client=ResearchClient(config['base_url'],caps['writer'],trace=trace)
    if args.action=='connect':
        reader=ResearchClient(config['base_url'],caps['reader'],trace=trace)
        sources=reader.request('GET','/api/chart/sources')
        denied=False
        try:reader.request('POST','/api/chart/research/missions',{})
        except ResearchHTTPError as e:denied=e.status==403
        print(json.dumps({'connected_agent':'Codex via authorized tool/REST bridge','host_scope':'LOOPBACK_ONLY',
           'reader_sources':[{k:s.get(k) for k in ['dataset_id','feed_kind','timeframes','authorized_windows']} for s in sources['sources']],
           'reader_write_denied':denied,'external_agent_connections':'NOT_DEMONSTRATED'},indent=2))
    elif args.action=='create':
        result=client.request('POST','/api/chart/research/missions',{'session_id':config['session_id'],
           'dataset_id':config['dataset_id'],'dataset_version':config['dataset_version'],
           'from_t':args.from_t,'to_t':args.to_t,'approach':args.approach,'context_seconds':14400,
           'request_key':f"create-{args.approach}-{args.from_t}"})
        print(json.dumps(result,indent=2))
    elif args.action=='context':
        context=client.context(args.mission)
        (RUNTIME/'pending_context.json').write_text(json.dumps(context),encoding='utf-8')
        summary={'mission':{k:context['mission'][k] for k in ['mission_id','approach','next_t','revision','session_id','dataset_version']},
           'geometry':[{'geometry_id':g['geometry_id'],'revision':g['revision'],'type':g['type'],'anchors':g['anchors'],'origin':g['origin']} for g in context['geometry']['geometries']],
           'windows':{tf:{'bars':len(bars),'first_t':bars[0]['time'] if bars else None,'last_t':bars[-1]['time'] if bars else None,
             'min_low':min((b['low'] for b in bars),default=None),'max_high':max((b['high'] for b in bars),default=None),
             'first_close':bars[0]['close'] if bars else None,'last_close':bars[-1]['close'] if bars else None,
             'completeness':sorted({b['completeness'] for b in bars})} for tf,bars in context['windows'].items()},
           'h4_bars':context['windows']['H4'],'receipts':context['receipts'],
           'source_metadata':context['source_metadata'].get('H4'),
           'structural_memory':context['structural_memory'],
           'contact_candidates':{tf:[{**x,'candidates':x['candidates'][:8],
               'candidate_bar_count':len(x['candidates']),
               'core_candidate_bar_count':sum(context['mission']['next_t']<=h['bar_t']<min(context['mission']['next_t']+14400,context['mission']['to_t']) for h in x['candidates'])} for x in values] for tf,values in context['geometry_contacts'].items()},
           'input_representation':'Full H4 plus descriptive summaries of lower-TF windows; full JSON inputs retained in server receipts'}
        print(json.dumps(summary,indent=2))
    elif args.action=='commit':
        if args.actions is None:p.error('Agent-authored action document required')
        context=json.loads((RUNTIME/'pending_context.json').read_text())
        if context['mission']['mission_id']!=args.mission:p.error('Pending context belongs to another mission')
        actions=json.loads(args.actions.read_text(encoding='utf-8'))
        result=client.commit(context,actions['observations'],geometries=actions.get('geometries'),events=actions.get('events'),
                             model_reference='Codex current assistant / model version NOT_ATTESTED')
        body={'request_key':f"unit-{context['mission']['next_t']}",'expected_revision':context['mission']['revision'],
          'observations':[{**o,'input_receipts':context['receipts']} for o in actions['observations']],
          'geometries':actions.get('geometries',[]),'events':actions.get('events',[]),
          'model_reference':'Codex current assistant / model version NOT_ATTESTED'}
        (RUNTIME/'last_commit.json').write_text(json.dumps(body),encoding='utf-8')
        (RUNTIME/'last_result.json').write_text(json.dumps(result),encoding='utf-8')
        print(json.dumps(result,indent=2))
    elif args.action=='retry':
        body=json.loads((RUNTIME/'last_commit.json').read_text())
        result=client.request('POST','/api/chart/research/missions/'+args.mission+'/commits',body)
        expected=json.loads((RUNTIME/'last_result.json').read_text())
        print(json.dumps({'identical_receipt':result==expected,'revision':result['revision'],'next_t':result['next_t']}))
    elif args.action in {'pause','resume'}:print(json.dumps(client.state(args.mission,'PAUSED' if args.action=='pause' else 'RUNNING'),indent=2))
    else:print(json.dumps(client.mission(args.mission),indent=2))
    path=ROOT/'FIRST_RUN_NETWORK_TRACE.json'
    old=json.loads(path.read_text()) if path.exists() else []
    path.write_text(json.dumps(old+trace,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':main()
