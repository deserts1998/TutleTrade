"""Phase 04 lifecycle projection, shared by every analyzer view."""
from collections import Counter
from datetime import datetime
from decimal import Decimal as D
from itertools import accumulate
from math import ceil,sqrt
from statistics import NormalDist,stdev,variance
from bisect import bisect_right

from . import core,kelly,sampling,service


def project(data,identity,mode,o):
    filters=o.model_dump(mode='json')
    closed=[t for t in data.trades if t.get('closed_at')]
    candidates=service.filter_trades(closed,filters)
    def matches(t):
        a=t['attributes']
        return (not o.symbol or t['symbol']==o.symbol) and all(
            filters[k] is None or filters[k]==a.get(k)
            for k in ('entry_strategy','exit_strategy','add_count','holding_period','rule_compliance'))
    trades=sorted(filter(matches,candidates),key=lambda t:(datetime.fromisoformat(t['closed_at']),t['id']))
    if o.last: trades=trades[-o.last:]
    accepted,rs,reasons=core.subset(trades)
    valid={t['id'] for t in accepted}
    multiples={t['id']:r for t,r in rs}
    rows=[]
    for t in trades:
        a=t['attributes']
        plan=t.get('first_plan') or {}
        buy=core.dec(t.get('buy_amount'))
        amount=core.dec(t.get('net_pnl')) if t['id'] in valid else None
        r=multiples.get(t['id'])
        flags=[]
        if amount is None: flags.append('账本待核对或净盈亏缺失')
        elif r is None: flags.append('无效或未冻结 R₀')
        if not buy or buy<0: flags.append('累计买入金额无效')
        if not plan.get('initial_equity'): flags.append('入场权益缺失')
        if not t.get('holding_sessions_complete'): flags.append('持仓日历不完整')
        if not a.get('market_regime'): flags.append('入场环境未知')
        rows.append(dict(**a,trade_id=t['id'],account_id=identity,account_mode=mode,instrument_id=t['symbol'],
            entry_time=t['opened_at'],exit_time=t['closed_at'],initial_equity=plan.get('initial_equity'),
            initial_risk=t.get('frozen_r0'),total_buy_amount=buy,total_sell_amount=t.get('sell_amount'),
            total_fees=t.get('total_fees'),corporate_action_cashflow=t.get('corporate_cash'),
            net_pnl=amount,r_multiple=r,return_rate=amount/buy if amount is not None and buy and buy>0 else None,
            holding_days=t.get('holding_sessions') if t.get('holding_sessions_complete') else None,
            execution_quality=a['rule_compliance'],data_quality_flags=flags))
    if len(accepted)>len(rs): reasons['无效或未冻结 R₀']=len(accepted)-len(rs)
    if o.basis=='return_rate':
        reasons['累计买入金额无效']=sum(r['net_pnl'] is not None and r['return_rate'] is None for r in rows)
    return rows,core.summary(accepted,rs),dict(reasons),len(closed)


def buckets(items,edges=None,auto=False):
    if not items: return []
    values=[v for v,_ in items]
    if auto:
        lo,hi=min(values),max(values)
        n=min(50,ceil(sqrt(len(items))))
        edges=[lo+(hi-lo)*i/n for i in range(1,n)]
    cuts=sorted(set([D(0),*(edges if edges is not None else map(D,[-3,-2,-1,1,2,3,5,10]))]))
    zero=cuts.index(0)+1
    labels=['(−∞,'+str(cuts[0])+')']+[
        ('(' if a==0 else '[')+str(a)+','+str(b)+')' for a,b in zip(cuts,cuts[1:])]+[
        ('(' if cuts[-1]==0 else '[')+str(cuts[-1])+',+∞)']
    labels.insert(zero,'0')
    groups=[dict(label=l,ids=[]) for l in labels]
    for v,i in items:
        groups[bisect_right(cuts,v)+int(v>0)]['ids'].append(i)
    return groups


def describe(items,o):
    a=sorted(v for v,_ in items)
    n=len(a)
    if not n: return {}
    mean=core.average(a)
    sd=stdev(a) if n>1 else None
    z=[(v-mean)/sd for v in a] if sd else []
    wins=[v for v in a if v>0]
    losses=[-v for v in a if v<0]
    w,l=core.average(wins),core.average(losses)
    quantiles={f'P{p}':core.percentile(a,D(p)/100) for p in (1,5,10,25,50,75,90,95,99)}
    normal=NormalDist()
    counts=Counter(a)
    cumulative=list(accumulate(counts.values()))
    longest=core.streaks([v for v,_ in items])
    return dict(n=n,mean=mean,median=quantiles['P50'],sd=sd,variance=variance(a) if n>1 else None,
        skew=n*sum(v**3 for v in z)/((n-1)*(n-2)) if z and n>2 else None,
        kurt=(n*(n+1)*sum(v**4 for v in z)-3*(n-1)**3)/((n-1)*(n-2)*(n-3)) if z and n>3 else None,
        min=a[0],max=a[-1],sqn=D(n).sqrt()*mean/sd if sd else None,quantiles=quantiles,
        wins=len(wins),losses=len(losses),ties=n-len(wins)-len(losses),win_rate=len(wins)/n,
        average_win=w,average_loss=l,break_even=l/(l+w) if w and l else None,
        win_run=longest[0],loss_run=longest[1],
        bins=buckets(items,o.edges,o.auto or o.edges is None and o.basis!='r_multiple'),
        ecdf=[[v,c/n] for v,c in zip(counts,cumulative)],qq=[[normal.inv_cdf((i+.5)/n),v] for i,v in enumerate(a)])


def report(rows,o,current):
    valid=[r for r in rows if r['r_multiple'] is not None]
    x=[float(t['r_multiple']) for t in valid]
    items=[(r[o.basis],r['trade_id']) for r in rows if r[o.basis] is not None]
    intervals=sorted((datetime.fromisoformat(t['entry_time']),datetime.fromisoformat(t['exit_time'])) for t in valid)
    overlap=any(b>c for (_,b),(c,_) in zip(intervals,intervals[1:]))
    return dict(stats=describe(items,o),cumulative=list(accumulate(r['r_multiple'] for r in valid)),
        extreme_losses=sorted([r for r in valid if r['r_multiple']<=-2],key=lambda r:r['r_multiple']),
        kelly=kelly.analysis(x,o,current),sensitivity=kelly.sensitivity(x,o.cap),rolling=kelly.rolling(x,valid,o.cap),
        reliability=sampling.reliability(x,x),overlap=overlap,walk=kelly.walk(valid,o))
