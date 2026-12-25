"""Offline estimates only. No access to accounts, orders or risk settings."""
from collections import Counter
from decimal import Decimal
from math import expm1, fsum, log1p, nextafter, ceil
from statistics import fmean
from datetime import datetime
import numpy as np

from .sampling import resample, quantile
from random import Random


def classic(x):
    wins = [r for r in x if r>0]
    losses = [-r for r in x if r<0]
    n=len(wins)+len(losses)
    p=len(wins)/n if n else None
    w=fmean(wins) if wins else None
    l=fmean(losses) if losses else None
    b=w/l if w and l else None
    k=p-(1-p)/b if b else None
    risk=k/l if k is not None else None
    status='defined' if b else 'empty' if not x else 'flat' if not n else 'no_losses' if wins else 'no_wins'
    return dict(status=status,p=p,q=1-p if n else None,W=w,L=l,b=b,classic=k,initial=risk,
                feasible=max(0,risk) if b else 0 if losses else None)


def growth(x,f):
    if not x or f is None or f<0 or 1+f*min(x)<=0:
        return None
    return fsum(log1p(f*r) for r in x)/len(x)


def root(fun,lo,hi):
    for _ in range(70):
        m=(lo+hi)/2
        if fun(m)>0: lo=m
        else: hi=m
    return lo,hi-lo


def generalized(x,cap=None,check=True):
    worst=min(x,default=0)
    upper=-1/worst if worst<0 else None
    safe=upper*(1-1e-12) if upper else None
    zero=error=raw=grid_gap=None
    if not x: status='empty'
    elif not any(x): status='flat';raw=0.
    elif fsum(x)<=0: status='zero';raw=0.
    elif not upper: status='unbounded'
    else:
        derivative=lambda f: fsum(r/(1+f*r) for r in x)/len(x)
        raw,error=root(derivative,0,safe)
        status='interior'
        if check:
            grid=max(growth(x,safe*i/500) for i in range(501))
            grid_gap=growth(x,raw)-grid
            edge=nextafter(upper,0.)
            while 1+worst*edge<=0: edge=nextafter(edge,0.)
            if growth(x,edge)<=0:
                zero=root(lambda f:growth(x,f),raw,edge)[0]
    bound=cap is not None and (status=='unbounded' or raw is not None and raw>cap)
    f=cap if bound else raw
    return dict(status=status,n=len(x),worst=worst if x else None,upper=upper,estimate=raw,
                constrained=f,cap=cap,binding=bound,solution='boundary' if bound else status,
                objective=growth(x,f),error=error,grid_gap=grid_gap,zero=zero)


def point(x,f,initial):
    g=growth(x,f)
    return dict(f=f,status='undefined' if f is None or not x else 'infeasible' if g is None else 'defined',
                amount=initial*Decimal(str(f)) if f is not None else None,
                log=g,geometric=expm1(g) if g is not None else None,
                loss=max(0,-min(x)*f) if x and f is not None else None)


def analysis(x,o,current):
    c=classic(x)
    g=generalized(x,o.cap)
    fractions=[]
    for name,base in [('经典',c['feasible']),('广义',g['constrained'])]:
        for label,part in [('1',1),('½',.5),('¼',.25),('⅛',.125),('自定',o.fraction)]:
            fractions.append(dict(name=name+label,**point(x,base*part if base is not None else None,o.initial)))
    hi=g['upper'] or max(.1,o.cap or 0,current or 0,o.inspect)
    curve=[[f,growth(x,f)] for f in (hi*i/200 for i in range(201))] if x else []
    return dict(classic=c,general=g,fractions=fractions,curve=curve,probe=point(x,o.inspect,o.initial))


def sensitivity(x,cap):
    ordered=sorted(x,reverse=True)
    positive=[v for v in ordered if v>0]
    def contribution(a):
        return fsum(a)/fsum(positive) if positive else None
    tail={f'前{i}笔':contribution(positive[:i]) for i in (1,3,5,10)}
    tail.update({f'前{i}%':contribution(positive[:ceil(len(x)*i/100)]) for i in (5,10)})
    tail.update({f'≥{i}R':contribution([r for r in positive if r>=i]) for i in (5,10)})
    scenarios={f'去除前{i}笔盈利':ordered[min(i,len(positive)):] for i in (1,3,5)}
    scenarios['去除最大亏损']=ordered[:-1] if ordered and ordered[-1]<0 else ordered
    if x: scenarios.update({f'人工压力 −{i}R':x+[-i] for i in (2,3,5,10)})
    return dict(tail=tail,scenarios=[dict(name=k,n=len(v),mean=fmean(v) if v else None,
                classic=classic(v),general=generalized(v,cap,False)) for k,v in scenarios.items()])


def rolling(x,rows,cap):
    result={}
    for n in (20,50,100):
        series=[]
        for i in range(n,len(x)+1):
            a=x[i-n:i]
            g=generalized(a,cap,False)
            series.append(dict(exit=rows[i-1]['exit_time'],trade_id=rows[i-1]['trade_id'],mean=fmean(a),
                               classic=classic(a)['initial'],general=g['constrained'],status=g['solution']))
        result[n]=series
    return result


def walk(rows,o):
    i=int(len(rows)*o.train)
    if i<2 or i>=len(rows): return dict(status='insufficient')
    boundary=datetime.fromisoformat(rows[i-1]['exit_time'])
    valid=[r for r in rows[i:] if datetime.fromisoformat(r['entry_time'])>boundary]
    train=[float(r['r_multiple']) for r in rows[:i]]
    test=[float(r['r_multiple']) for r in valid]
    c=classic(train)
    g=generalized(train,o.cap,False)
    results=[]
    for name,f in [('经典',c['feasible']),('广义',g['constrained'])]:
        if f is None or not test: continue
        capital=peak=o.initial
        dd=Decimal(0)
        for row in valid:
            capital=max(Decimal(0),capital*(1+Decimal(str(f))*row['r_multiple']))
            peak=max(peak,capital)
            dd=max(dd,1-capital/peak)
            if not capital: break
        results.append(dict(name=name,**point(test,f,o.initial),ending=capital,change=capital-o.initial,drawdown=dd))
    return dict(status='insufficient' if not results else 'exploratory' if min(i,len(test))<30 else 'defined',
                train=i,validation=len(test),purged=len(rows)-i-len(test),boundary=boundary,
                classic=c,general=g,results=results)


def batches(x,o,count,length,mode,tick):
    rng=Random(o.seed)
    for start in range(0,count,128):
        tick(start/count)
        yield np.array([resample(rng,x,length,mode,o.block) for _ in range(min(128,count-start))],dtype=float)


def bootstrap(x,o,tick):
    mode='block' if o.method=='block' else 'iid'
    if len(x)<max(10,3*o.block if mode=='block' else 0): return dict(status='insufficient')
    samples={'mean':[],'classic':[],'general':[],'constrained':[]}
    states={k:Counter() for k in samples}
    for a in batches(x,o,o.iterations,len(x),mode,tick):
        # Parallel bisection, one independent interval per resampled row.
        lows=np.zeros(len(a))
        worst=a.min(axis=1)
        means=a.mean(axis=1)
        active=(worst<0)&(means>0)
        highs=np.divide(-(1-1e-12),worst,out=np.zeros_like(lows),where=active)
        for _ in range(52):
            mid=(lows+highs)/2
            positive=(a/(1+mid[:,None]*a)).sum(axis=1)>0
            lows=np.where(positive,mid,lows)
            highs=np.where(positive,highs,mid)
        for row,m,f in zip(a.tolist(),means.tolist(),lows.tolist()):
            c=classic(row)
            unbounded=min(row)>=0 and max(row)>0
            capped=o.cap is not None and (unbounded or f>o.cap)
            status='unbounded' if unbounded else 'zero' if not f else 'interior'
            for key,value,state in [('mean',m,'defined'),('classic',c['classic'],c['status']),
                         ('general',None if unbounded else f,status),
                         ('constrained',o.cap if capped else None if unbounded else f,'boundary' if capped else status)]:
                if value is not None and not np.isfinite(value): state='failed'; value=None
                if value==0 and state=='defined' and key=='classic': state='zero'
                states[key][state]+=1
                if value is not None: samples[key].append(value)
    out={}
    for key,values in samples.items():
        values.sort()
        rate=len(values)/o.iterations
        hist,edges=np.histogram(values,bins=24) if values else (np.array([]),np.array([]))
        out[key]=dict(valid=rate,invalid=1-rate,states=states[key],hist=hist.tolist(),edges=edges.tolist(),
                      interval=[quantile(values,p) for p in (.025,.5,.975)] if values else None)
    return dict(status='defined',method=mode,distributions=out)


def compare(x,o,current,tick):
    if not x or o.method=='block' and o.block>len(x): return dict(status='insufficient')
    length=len(x) if o.method=='shuffle' else o.trades
    c=classic(x)['feasible']
    g=generalized(x,o.cap,False)['constrained']
    rates={'当前配置':current,'固定':o.fixed,'经典':c,'广义':g,
           '广义自定分数':None if g is None else g*o.fraction}
    # Rewind the identical seeded stream for each scenario, retaining only one matrix.
    results=[]
    for index,(name,f) in enumerate(rates.items()):
        if f is None:
            results.append(dict(name=name,status='undefined'))
            continue
        paths=[]
        streaks=Counter()
        for a in batches(x,o,o.paths,length,o.method,lambda p:tick((index+p)/len(rates))):
            factors=np.maximum(0,1+f*a)
            with np.errstate(over='ignore',invalid='ignore'):
                wealth=np.cumprod(factors,axis=1)
            if not np.isfinite(wealth).all(): break
            paths.append(wealth)
            run=longest=np.zeros(len(a),dtype=int)
            alive=np.ones(len(a),dtype=bool)
            for r,w in zip(a.T,wealth.T):
                run=(run+1)*((r<0)&alive)
                longest=np.maximum(run,longest)
                alive &= w>0
            streaks.update(longest.tolist())
        else:
            matrix=np.column_stack((np.ones(o.paths),np.vstack(paths)))
            ends=matrix[:,-1]
            dd=(1-matrix/np.maximum.accumulate(matrix,axis=1)).max(axis=1)
            bands=np.quantile(matrix,[.05,.25,.5,.75,.95],axis=0).T
            money=[[o.initial*Decimal(str(v)) for v in row] for row in bands.tolist()]
            results.append(dict(name=name,f=f,status='defined',bands=money,ending=money[-1],
                drawdown=np.quantile(dd,[.5,.9,.95,.99]).tolist(),
                exceed=[float(np.mean(dd>t+1e-14)) for t in (.05,.1,.2,.3,.5)],
                below=float(np.mean(ends<1)),ruin=float(np.mean(ends==0)),streaks=dict(streaks)))
            continue
        results.append(dict(name=name,f=f,status='numeric_overflow'))
    return dict(status='defined',length=length,results=results)
