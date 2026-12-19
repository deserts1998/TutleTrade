"""Only synthetic inputs and temporary, per-test SQLite files."""
from decimal import Decimal as D
from math import isclose
from time import sleep
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from app import main
from app.db import Base
from app.lifecycle_db import TradeRecord
from app.planning_db import RiskProfile
from app.validation_db import AccountMode
from app.research.scope import ResearchScope
from app.research import kelly as k,distribution as dist
from app.research.analyzer import Options
from tests.test_research import trade

A=[3.6]*35+[-1]*65
B=[3]*40+[-1.5]*60
C=[-2,-1,-1,-.5,1,2,4,6]
D_CASE=[-1,-1,-1,1]


@pytest.mark.parametrize('x,p,b,mean,classic,f',[(A,.35,3.6,.61,.16944444444444445,.16944444444444445),
    (B,.4,2,.3,.1,1/15),(D_CASE,.25,1,-.5,-.5,0)])
def test_binary(x,p,b,mean,classic,f):
    c=k.classic(x)
    g=k.generalized(x)
    assert c['p']==p and isclose(c['b'],b)
    assert isclose(c['classic'],classic) and isclose(c['feasible'],f)
    assert isclose(g['estimate'],f)
    assert isclose(sum(x)/len(x),mean)
    if x==A:
        assert isclose(sum(r for r in x if r>0)/65,126/65)


def test_asymmetric_independent_grid_and_boundary():
    c=k.classic(C)
    assert (c['p'],c['W'],c['L'],sum(C)/8)==(.5,3.25,1.125,1.0625)
    g=k.generalized(C,.01)
    assert g['upper']==.5 and g['binding'] and g['constrained']==.01
    assert g['grid_gap']>=-1e-14
    assert abs(k.growth(C,g['zero']))<1e-10
    assert k.growth(C,.5) is None
    assert abs(sum(D(r)/(1+D(r)*D(str(g['estimate']))) for r in C))<D('1e-12')
    assert k.generalized([1,2],.03)['solution']=='boundary'
    assert k.generalized([-1e8,1e10])['estimate']<1e-8


@pytest.mark.parametrize('x,status', [([], 'empty'),([1],'unbounded'),([1,2],'unbounded'),([-2,-1],'zero'),
                                  ([0,0],'flat'),([0,-1,3],'interior')])
def test_special(x,status):
    g=k.generalized(x)
    assert g['status']==status
    if status in ('empty','unbounded'): assert g['estimate'] is None
    if 0 in x and -1 in x: assert k.classic(x)['p']==.5


def test_fraction_and_histogram():
    a=k.analysis(B,Options(fraction=.2),.005)
    assert float(a['fractions'][1]['amount'])==pytest.approx(2000)
    assert a['fractions'][-1]['f']==pytest.approx(1/75)
    values=[D(v) for v in ('-1000000','-3','-2','-1','0','.1','1','2','3','5','10','1000000')]
    rows=list(zip(values,range(len(values))))
    for bins in [dist.buckets(rows),dist.buckets(rows,[D(-5),D(1),D(1)]),dist.buckets(rows,auto=True)]:
        assert [i for b in bins for i in b['ids']]==list(range(len(rows)))
    assert [len(b['ids']) for b in dist.buckets(rows)]==[1]*10+[2]
    s=dist.describe(rows,Options())
    assert s['ecdf'][-1][1]==1 and s['quantiles']['P50']==D('.55')
    assert dist.describe([(D(1),1)],Options())['sd'] is None


def test_bootstrap_reproducible_and_accounting():
    o=Options(iterations=300,seed=91,cap=.01)
    a=k.bootstrap([1]*10+[-1],o,lambda p:None)
    assert a==k.bootstrap([1]*10+[-1],o,lambda p:None)
    for r in a['distributions'].values(): assert sum(r['states'].values())==300
    assert a['distributions']['general']['states']['unbounded']>0
    assert a['distributions']['constrained']['states']['boundary']>0
    assert k.bootstrap([1]*10,Options(method='block'),lambda p:None)['status']=='insufficient'


@pytest.mark.parametrize('method',['shuffle','block','iid'])
def test_shared_paths_and_ruin(method):
    o=Options(method=method,paths=40,trades=20,block=2,fixed=.5)
    a=k.compare(C,o,.5,lambda p:None)
    assert a==k.compare(C,o,.5,lambda p:None)
    u,v=a['results'][:2]
    assert u['bands']==v['bands'] and u['ruin']==v['ruin']>0
    if method=='shuffle':
        assert a['length']==len(C) and u['ruin']==1 and not any(u['ending'])


def test_purge_and_freeze():
    rows=[dict(entry_time=f'2026-01-{2*i+1:02}',exit_time=f'2026-01-{2*i+2:02}',r_multiple=D(r)) for i,r in enumerate(C+[1,2])]
    rows[7]['entry_time']='2026-01-01'
    a=k.walk(rows,Options())
    rows[-1]['r_multiple']=D(-100)
    b=k.walk(rows,Options())
    assert a['purged']==1 and a['validation']==2 and a['train']==7
    assert a['general']==b['general'] and a['classic']==b['classic']
    assert b['results'][0]['ending']==0


@pytest.fixture
def fixture(tmp_path,monkeypatch):
    engine=create_engine(f"sqlite:///{tmp_path/'test.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main,'engine',engine)
    with Session(engine) as db:
        db.add(ResearchScope(account_id=1,kind='test'))
        db.add(AccountMode(account_id=1,mode='TEST',label='fixture'))
        db.add(RiskProfile(id=1,parameters={'first_risk':'0.005'},reason='fixture',created_at='2026-01-01'))
        for i in range(1,26):
            row=trade(i,300 if i%2 else -100,None if i==25 else '100',buy_amount='1000',add_count=1)
            db.add(TradeRecord(id=i,symbol=row['symbol'],status='CLOSED',data=row))
        db.commit()
    return TestClient(main.app),engine


def test_projection_revision_and_export(fixture):
    client,engine=fixture
    url='/api/research/'
    q='?last=20&entry_strategy=突破&tag=趋势&symbol=600519&add_count=1&edges=-2&edges=1'
    d=client.get(url+'distribution'+q).json()
    assert d['mode']=='TEST' and d['valid']==19 and d['summary']['completed']==20
    assert d['rows'][0]['trade_id']==6 and d['rows'][-1]['r_multiple'] is None
    assert d==client.get(url+'export'+q).json()
    assert d['rows']==client.get(url+'distribution/trades'+q).json()['rows']
    assert {i for b in d['stats']['bins'] for i in b['ids']}==set(range(6,25))
    assert client.get(url+'distribution?basis=net_pnl').json()['valid']==25
    assert client.get(url+'distribution?basis=return_rate').json()['valid']==25
    assert client.get(url+'distribution?industry=不存在').json()['matched']==0
    assert client.get(url+'distribution?account_mode=LIVE').status_code==422
    assert client.get(url+'distribution',headers={'X-Tutle-Account':'fake'}).status_code==404
    for task in ('classic','generalized','sensitivity','walk-forward'):
        assert client.post(url+'kelly/'+task,json={}).status_code==200
    with Session(engine) as db:
        assert db.get(RiskProfile,1).parameters=={'first_risk':'0.005'}
        row=db.get(TradeRecord,10)
        row.data={**row.data,'net_pnl':'301'}
        db.commit()
    assert client.get(url+'edge'+q).json()['revision']!=d['revision']
    with Session(engine) as db:
        db.get(AccountMode,1).mode='LIVE'
        db.commit()
    assert client.get(url+'distribution').status_code==409


@pytest.mark.parametrize('endpoint',['kelly/bootstrap','monte-carlo/compare'])
def test_jobs(fixture,endpoint):
    client,_=fixture
    d=client.post('/api/research/'+endpoint,json={'paths':100,'iterations':100}).json()
    path='/api/research/jobs/'+d['id']
    for _ in range(100):
        result=client.get(path).json()
        if result['status']!='running':break
        sleep(.02)
    assert result['status']=='done' and result['result']['status']=='defined'
    assert client.get(path,headers={'X-Tutle-Account':'fake'}).status_code==404
