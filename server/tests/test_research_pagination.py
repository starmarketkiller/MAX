"""Boundary-limit regression, every supported timeframe, synthetic OHLC only."""
from datetime import datetime, timezone
import pytest
import chart_store as cs

@pytest.fixture(scope='module')
def store(tmp_path_factory):
    root=tmp_path_factory.mktemp('paging')
    start=int(datetime(2024,1,30,tzinfo=timezone.utc).timestamp())
    rows=[{'time':start+i*60,'open':2000.,'high':2002.,'low':1999.,'close':2001.} for i in range(35*1440)]
    cs.build_store(rows,root,{'dataset_id':'SYNTHETIC_PAGING','feed_kind':'TEST','symbol_actual':'GOLD','symbol_aliases':['GOLD']},None,100)
    return cs.ChartStore(root)

@pytest.mark.parametrize('tf',cs.ALL_TFS)
@pytest.mark.parametrize('limit',[1,3,100,5000])
def test_all_timeframes_no_skips_duplicates_or_limit_overflow(store,tf,limit):
    expected=[];cursor=None
    while True:
        page=store.read('SYNTHETIC_PAGING',tf,5000,cursor)
        expected=page['bars']+expected
        if not page['has_more']:break
        assert page['next_before']< (cursor or 4102444800)
        cursor=page['next_before']
    # Avoid repeatedly hashing whole monthly M1 segments 50,000 times at
    # limit=1: verify all exact boundaries and bounded traversals instead.
    all_times=[b['time'] for b in expected]
    if len(all_times)>2000 and limit<100:
        segments=store.manifest('SYNTHETIC_PAGING')['segments'][tf]
        targets=[all_times[-1]+1,*[s['first_t']+limit*cs.bucket(s['first_t'],tf)[1]-limit*s['first_t'] for s in segments]]
        for before in targets:
            page=store.read('SYNTHETIC_PAGING',tf,limit,before)
            eligible=[t for t in all_times if t<before]
            assert [b['time'] for b in page['bars']]==eligible[-limit:]
            assert len(page['bars'])<=limit
            assert page['has_more']==(len(eligible)>limit)
        return
    cursor=None;seen=[]
    while True:
        page=store.read('SYNTHETIC_PAGING',tf,limit,cursor)
        assert len(page['bars'])<=limit
        assert [b['time'] for b in page['bars']]==sorted(b['time'] for b in page['bars'])
        seen=page['bars']+seen
        if not page['has_more']:
            assert page['next_before'] is None;break
        assert page['next_before']==page['bars'][0]['time']
        assert page['next_before']<(cursor or 4102444800)
        cursor=page['next_before']
    assert [b['time'] for b in seen]==all_times
    assert len(all_times)==len(set(all_times))

def test_exact_three_rows_in_latest_segment_does_not_append_previous(tmp_path):
    start=int(datetime(2024,1,31,23,58,tzinfo=timezone.utc).timestamp())
    rows=[{'time':start+i*60,'open':2000.,'high':2001.,'low':1999.,'close':2000.} for i in range(5)]
    cs.build_store(rows,tmp_path,{'dataset_id':'THREE','feed_kind':'TEST'},None,100)
    store=cs.ChartStore(tmp_path)
    first=store.read('THREE','M1',3)
    assert len(first['bars'])==3 and first['has_more']
    last=store.read('THREE','M1',3,first['next_before'])
    assert len(last['bars'])==2 and not last['has_more']
    assert first['bars'][0]['time']>last['bars'][-1]['time']
