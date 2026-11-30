"""Headless REST client. An authorized AI supplies observations; no fake model.

No screenshots, paid provider or trading route is involved. A worker can call
run() with its approved agent callback, or use context()/commit() interactively
through authorized tools. Execution is always bounded by max_units and scope.
"""
import json
import time
import urllib.request
import urllib.error
import urllib.parse
import re

TF_SECONDS={"M1":60,"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400}

def geometry_envelope_overlaps(bars,geometry,timeframe):
    """Geometric window selection, not an event/signal/trading engine.

    OHLC and a line/band can overlap without proving tick-level contact or
    ordering. Preserve that qualifier in every returned candidate.
    """
    kind=geometry.get('type');anchors=geometry.get('anchors',[])
    supported={'hline','price_band','rectangle','trendline','ray','extended_line'}
    if kind not in supported or timeframe not in TF_SECONDS or not anchors:
        return {'status':'UNSUPPORTED_GEOMETRY_OR_TIMEFRAME','candidates':[]}
    hits=[]
    for bar in bars:
        lo_t,hi_t=bar['time'],bar['time']+TF_SECONDS[timeframe]
        if kind in {'hline','price_band'}:
            low=min(a['price'] for a in anchors);high=max(a['price'] for a in anchors)
        elif kind=='rectangle':
            lo_t=max(lo_t,min(a['t'] for a in anchors));hi_t=min(hi_t,max(a['t'] for a in anchors))
            if lo_t>=hi_t:continue
            low=min(a['price'] for a in anchors);high=max(a['price'] for a in anchors)
        else:
            if len(anchors)!=2 or anchors[0]['t']==anchors[1]['t']:
                return {'status':'INVALID_DIAGONAL','candidates':[]}
            a,b=sorted(anchors,key=lambda x:x['t'])
            extend=geometry.get('style',{}).get('extend','none')
            if kind!='extended_line' and extend not in {'left','both'}:lo_t=max(lo_t,a['t'])
            if kind not in {'ray','extended_line'} and extend not in {'right','both'}:hi_t=min(hi_t,b['t'])
            if lo_t>=hi_t:continue
            slope=(b['price']-a['price'])/(b['t']-a['t'])
            p=a['price']+(lo_t-a['t'])*slope;q=a['price']+(hi_t-a['t'])*slope
            low,high=min(p,q),max(p,q)
        if bar['low']<=high and low<=bar['high']:
            hits.append({'bar_t':bar['time'],'geometry_price_interval':[low,high],
                         'bar_completeness':bar.get('completeness','UNKNOWN')})
    return {'status':'OHLC_ENVELOPE_OVERLAP_CANDIDATE','geometry_id':geometry.get('geometry_id'),
            'geometry_revision':geometry.get('revision'),'candidates':hits,'tick_contact_proven':False}

class ResearchHTTPError(RuntimeError):
    def __init__(self,status,code):
        super().__init__(f"research request failed ({status}, {code})")
        self.status,self.code=status,code

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class ResearchClient:
    def __init__(self,base_url,token,*,trace=None):
        parsed=urllib.parse.urlparse(base_url)
        if parsed.scheme!="https" and not (parsed.scheme=="http" and parsed.hostname in {"127.0.0.1","::1","localhost"}):
            raise ValueError("HTTPS required outside loopback")
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not token.startswith("ncr_"):
            raise ValueError("invalid research connection")
        self.base=base_url.rstrip('/');self._token=token
        self.trace=trace if trace is not None else []
        # Never send a capability through an implicit environment/system proxy.
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())

    def request(self,method,path,body=None,*,mission=None,retries=2):
        if not path.startswith('/api/chart/') or path.startswith('//') or '..' in path:
            raise ValueError("Chart routes only")
        headers={"Authorization":"Research "+self._token,"Accept":"application/json"}
        if mission:headers['X-Nexus-Research-Mission']=mission
        raw=None
        if body is not None:headers['Content-Type']='application/json';raw=json.dumps(body,allow_nan=False).encode()
        for attempt in range(retries+1):
            req=urllib.request.Request(self.base+path,data=raw,headers=headers,method=method)
            try:
                with self.opener.open(req,timeout=15) as response:
                    value=json.load(response)
                    self.trace.append({'method':method,'path':path.split('?')[0],'status':response.status,'attempt':attempt})
                    return value
            except urllib.error.HTTPError as error:
                try:code=json.loads(error.read()).get('detail',{}).get('code','HTTP_ERROR')
                except (ValueError,AttributeError):code='HTTP_ERROR'
                self.trace.append({'method':method,'path':path.split('?')[0],'status':error.code,'attempt':attempt,'code':code})
                if error.code in {429,503} and attempt<retries:time.sleep(.2*(attempt+1));continue
                raise ResearchHTTPError(error.code,code) from None
            except (OSError,urllib.error.URLError):
                self.trace.append({'method':method,'path':path.split('?')[0],'status':'TRANSPORT_ERROR','attempt':attempt})
                if attempt<retries:time.sleep(.2*(attempt+1));continue
                raise ResearchHTTPError(503,'TRANSPORT_UNAVAILABLE') from None

    def mission(self,mid):return self.request('GET','/api/chart/research/missions/'+mid)

    def context(self,mid):
        m=self.mission(mid)
        if m['state']!='RUNNING':raise ResearchHTTPError(409,'MISSION_NOT_RUNNING')
        left=m['next_t']-m['context_seconds'];right=min(m['next_t']+14400,m['to_t'])+m['context_seconds']
        result={'mission':m,'windows':{},'receipts':[],'source_metadata':{},'geometry_contacts':{},'structural_memory':[]}
        previous=self.request('GET','/api/chart/research/missions')['missions']
        related=[x for x in previous if x['mission_id']!=mid and x['session_id']==m['session_id'] and x['dataset_id']==m['dataset_id'] and x['dataset_version']==m['dataset_version']]
        related.sort(key=lambda x:x['created_at'],reverse=True)
        for prior in related[:3]:
            memory=self.mission(prior['mission_id'])
            result['structural_memory'].append({'mission_id':prior['mission_id'],'approach':prior['approach'],
                                                'observations':memory['observations'],'next_before_unit':memory.get('next_before_unit')})
        result['related_memory_not_exhaustive']=len(related)>3
        geometry=self.request('GET','/api/chart/geometry/sessions/'+m['session_id'],mission=mid)
        result['geometry']=geometry;result['receipts'].append(geometry['research_input_receipt']['receipt_id'])
        for tf in m['required_timeframes']:
            cursor=right;bars={}
            limit=min(5000,max(4,(right-left)//TF_SECONDS[tf]+4))
            for _ in range(20):
                query=urllib.parse.urlencode({'source':m['dataset_id'],'symbol':'XAUUSD','tf':tf,'before':cursor,'limit':limit})
                page=self.request('GET','/api/chart/ohlc?'+query,mission=mid)
                if page.get('status')!='AVAILABLE_OFFLINE':raise ResearchHTTPError(503,'DATA_UNAVAILABLE')
                if page['dataset_version']!=m['dataset_version']:raise ResearchHTTPError(409,'DATASET_CHANGED')
                result['source_metadata'][tf]={k:page.get(k) for k in ['feed_kind','clock_basis','calendar_status','limitations','quality']}
                if len(page['bars'])>limit:raise ResearchHTTPError(503,'PAGING_LIMIT_VIOLATED')
                result['receipts'].append(page['research_input_receipt']['receipt_id'])
                for bar in page['bars']:
                    if bar['time']>=cursor:raise ResearchHTTPError(503,'PAGING_ORDER_INVALID')
                    if left<=bar['time']<right:bars[bar['time']]=bar
                if not page['bars'] or page['bars'][0]['time']<=left or not page['has_more']:break
                nxt=page['next_before']
                if nxt is None or nxt>=cursor:raise ResearchHTTPError(503,'PAGING_CURSOR_INVALID')
                cursor=nxt
            else:raise ResearchHTTPError(429,'PAGING_BUDGET_EXCEEDED')
            result['windows'][tf]=[bars[t] for t in sorted(bars)]
            result['geometry_contacts'][tf]=[geometry_envelope_overlaps(result['windows'][tf],g,tf) for g in geometry['geometries'] if g['status']!='ARCHIVED']
        return result

    def commit(self,context,observations,*,geometries=None,events=None,model_reference='NOT_ATTESTED'):
        m=context['mission'];payload=[]
        for observation in observations:
            payload.append({**observation,'input_receipts':context['receipts']})
        body={'request_key':f"unit-{m['next_t']}",'expected_revision':m['revision'],'observations':payload,
              'geometries':geometries or [],'events':events or [],'model_reference':model_reference}
        return self.request('POST','/api/chart/research/missions/'+m['mission_id']+'/commits',body)

    def state(self,mid,state):
        m=self.mission(mid)
        return self.request('PUT','/api/chart/research/missions/'+mid+'/state',{
            'state':state,'expected_revision':m['revision'],'request_key':f"state-{m['revision']}-{state}"})

    def run(self,mid,agent_callback,*,max_units=1,model_reference='NOT_ATTESTED'):
        if not callable(agent_callback) or not 1<=max_units<=20:raise ValueError('bounded authorized callback required')
        results=[]
        for _ in range(max_units):
            if self.mission(mid)['state']!='RUNNING':break
            context=self.context(mid)
            proposal=agent_callback(context)
            results.append(self.commit(context,proposal['observations'],geometries=proposal.get('geometries'),
                                       events=proposal.get('events'),model_reference=model_reference))
        return results

class MarketReaderClient(ResearchClient):
    """Minimum GET-only client. Server-side capability checks remain mandatory.

    Uses the same transport, TLS policy and APIs. Does not create missions or
    input receipts. An instance is not proof of a connected ChatGPT account.
    """
    TIMEFRAMES=('M1','M5','M15','M30','H1','H4','D1','W1','MN1')

    def request(self,method,path,body=None,*,mission=None,retries=2):
        route=path.split('?',1)[0]
        allowed=route in {'/api/chart/sources','/api/chart/ohlc','/api/chart/geometry/vocabulary',
            '/api/chart/discovery/vocabulary','/api/chart/geometry/sessions'} or \
            re.fullmatch(r'/api/chart/geometry/sessions/[A-Za-z0-9_-]+(?:/objects/[A-Za-z0-9_-]+)?',route) or \
            re.fullmatch(r'/api/chart/discovery/sessions/[A-Za-z0-9_-]+/events(?:/[A-Za-z0-9_-]+)?',route)
        if method!='GET' or body is not None or mission is not None or not allowed:
            raise ValueError('Minimum reader GET operations only')
        return super().request(method,path,retries=retries)

    @staticmethod
    def _identifier(value):
        if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',value):raise ValueError('invalid reader identifier')
        return value

    def sources(self):return self.request('GET','/api/chart/sources')

    def ohlc(self,dataset,timeframe,*,before=None,limit=200,symbol='XAUUSD'):
        if timeframe not in self.TIMEFRAMES or type(limit) is not int or not 1<=limit<=5000:raise ValueError('invalid reader window')
        query={'source':dataset,'symbol':symbol,'tf':timeframe,'limit':limit}
        if before is not None:
            if type(before) is not int:raise ValueError('invalid reader cursor')
            query['before']=before
        return self.request('GET','/api/chart/ohlc?'+urllib.parse.urlencode(query))

    def geometries(self,session_id):return self.request('GET','/api/chart/geometry/sessions/'+self._identifier(session_id))

    def events(self,session_id,event_id=None):
        route='/api/chart/discovery/sessions/'+self._identifier(session_id)+'/events'
        if event_id is not None:route+='/'+self._identifier(event_id)
        return self.request('GET',route)
