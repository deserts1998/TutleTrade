"""Read-only research routes. Workers receive numeric copies, never database sessions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timezone
from decimal import Decimal
from threading import Lock,Event
from time import monotonic
from typing import Literal,Annotated
from uuid import uuid4

from fastapi import APIRouter,HTTPException,Query,Request
from pydantic import BaseModel,Field,ConfigDict,model_validator
from sqlalchemy.orm import Session

from ..planning_store import wire,profile_row
from ..validation_db import AccountMode
from . import distribution,kelly,service

VERSION='distribution/1.1.0-rc.1'


class Options(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    start:date|None=None
    end:date|None=None
    last:int|None=None
    strategy_version:str|None=None
    risk_profile_version:int|None=None
    entry_strategy:str|None=None
    exit_strategy:str|None=None
    industry:str|None=None
    symbol:str|None=None
    add_count:int|None=Field(None,ge=0)
    holding_period:str|None=None
    tag:str|None=None
    rule_compliance:str|None=None
    basis:Literal['net_pnl','return_rate','r_multiple']='r_multiple'
    edges:list[Decimal]|None=Field(None,max_length=100)
    auto:bool=False
    initial:Decimal=Field(Decimal(60000),gt=0,le=10**12)
    cap:float|None=Field(None,ge=0,le=100)
    fraction:float=Field(.5,ge=0,le=1)
    inspect:float=Field(.005,ge=0,le=100)
    fixed:float=Field(.01,ge=0,le=100)
    train:float=Field(.7,gt=0,lt=1)
    method:Literal['iid','block','shuffle']='iid'
    block:int=Field(5,ge=1,le=500)
    paths:int=Field(10000,ge=1,le=50000)
    iterations:int=Field(10000,ge=1,le=50000)
    trades:int=Field(100,ge=1,le=2000)
    seed:int=42
    timeout:int=Field(120,ge=1,le=600)

    @model_validator(mode='after')
    def ranges(self):
        if self.last not in (None,20,50,100) or self.start and self.end and self.start>self.end:
            raise ValueError('日期或最近笔数无效')
        return self


def snapshot(engine,identity,o):
    with Session(engine) as db:
        data=service.read(db)
        if not data: raise HTTPException(404,'账户未初始化')
        mode={'test':'TEST','simulation':'PAPER','real':'LIVE','backtest':'REPLAY'}[data.kind]
        record=db.get(AccountMode,1)
        if record and record.mode!=mode: raise HTTPException(409,'账户模式与研究范围不一致')
        profile=profile_row(db)
        config=profile.parameters if profile else {}
        current=float(config['first_risk']) if 'first_risk' in config else None
        profile_id=profile.id if profile else None
    rows,summary,reasons,total=distribution.project(data,identity,mode,o)
    n=sum(r[o.basis] is not None for r in rows)
    warnings=['仅离线研究，不修改账户风控。空值表示样本不足、缺少证据或分母为零。']
    if min(n,summary['r_count'])<30: warnings.append('小样本，仅供探索，样本分级不代表统计显著性。')
    if data.scope_excluded: warnings.append('已隔离跨来源记录')
    return dict(version=VERSION,revision=data.revision,as_of=data.as_of,seed=o.seed,params=o.model_dump(mode='json'),
        account_id=identity,mode=mode,current=current,profile_id=profile_id,
        limits={k:config.get(k) for k in ('symbol_risk','industry_risk','portfolio_risk')},
        total=total,matched=len(rows),valid=n,excluded=len(rows)-n,reasons=reasons,
        scope_excluded=data.scope_excluded,warnings=warnings,summary=summary),rows


class Jobs:
    def __init__(self):
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='research')
        self.jobs={}
        self.lock=Lock()

    def start(self,owner,meta,x,o,kind):
        length=len(x) if o.method=='shuffle' else o.trades
        if (kind=='simulation' and o.paths*length>5_000_000 or
                kind=='bootstrap' and o.iterations*len(x)>20_000_000):
            raise HTTPException(422,'模拟规模过大，请减少次数或缩小样本范围')
        key=uuid4().hex
        stop=Event()
        start=monotonic()
        info=dict(**meta,id=key,kind=kind,created_at=datetime.now(timezone.utc).isoformat(),status='running',progress=0)
        with self.lock:
            for old,(_,_,job,at) in list(self.jobs.items()):
                if job['status']!='running' and (start-at>1800 or len(self.jobs)>=12):
                    del self.jobs[old]
            if sum(job['status']=='running' for _,_,job,_ in self.jobs.values())>=4:
                raise HTTPException(429,'研究队列已满')
            self.jobs[key]=(owner,stop,info,start)

        def tick(p):
            if stop.is_set(): raise InterruptedError
            if monotonic()-start>o.timeout: raise TimeoutError
            info['progress']=p

        def run():
            try:
                tick(0)
                result=kelly.bootstrap(x,o,tick) if kind=='bootstrap' else kelly.compare(x,o,meta['current'],tick)
                tick(1)
                info.update(status='done',result=wire(result))
            except InterruptedError: info.update(status='cancelled')
            except TimeoutError: info.update(status='timeout')
            except Exception as exc: info.update(status='failed',error=type(exc).__name__)
        self.pool.submit(run)
        return wire(info.copy())

    def get(self,owner,key,cancel=False):
        with self.lock:
            job=self.jobs.get(key)
            if not job or job[0]!=owner or monotonic()-job[3]>1800: raise HTTPException(404,'任务不存在或已过期')
            if cancel: job[1].set()
            return wire(job[2].copy())


def router(get_engine):
    api=APIRouter(prefix='/api/research')
    jobs=Jobs()
    def identity(req): return req.headers.get('x-tutle-account','default')
    def owner(req): return (get_engine(),identity(req))

    def calculate(req,o):
        meta,rows=snapshot(get_engine(),identity(req),o)
        return wire(dict(**meta,rows=rows,**distribution.report(rows,o,meta['current'])))

    @api.get('/distribution')
    @api.get('/distribution/trades')
    @api.get('/edge')
    @api.get('/rolling')
    @api.get('/export')
    def read(request:Request,o:Annotated[Options,Query()]):
        return calculate(request,o)

    @api.post('/kelly/classic')
    @api.post('/kelly/generalized')
    @api.post('/kelly/sensitivity')
    @api.post('/kelly/walk-forward')
    def estimate(request:Request,o:Options):
        return calculate(request,o)

    @api.post('/kelly/bootstrap')
    @api.post('/monte-carlo/compare')
    def submit(request:Request,o:Options):
        meta,rows=snapshot(get_engine(),identity(request),o)
        x=[float(r['r_multiple']) for r in rows if r['r_multiple'] is not None]
        return jobs.start(owner(request),meta,x,o,'bootstrap' if request.url.path.endswith('bootstrap') else 'simulation')

    @api.get('/jobs/{key}')
    def poll(request:Request,key:str):
        return jobs.get(owner(request),key)

    @api.delete('/jobs/{key}')
    def cancel(request:Request,key:str):
        return jobs.get(owner(request),key,True)
    return api
