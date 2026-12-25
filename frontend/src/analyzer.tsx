import {useEffect,useRef,useState, type ReactNode} from 'react'
import {useQuery} from '@tanstack/react-query'
import {Button,Tabs,Progress} from 'antd'
import {init,use} from 'echarts/core'
import {LineChart,ScatterChart,BoxplotChart,BarChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,LegendComponent,MarkLineComponent,DataZoomComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {request,send,selectedAccount} from './api'
import {Panel,Empty,Loading,ErrorNote,Header} from './ui'

use([LineChart,ScatterChart,BoxplotChart,BarChart,GridComponent,TooltipComponent,LegendComponent,MarkLineComponent,DataZoomComponent,CanvasRenderer])

type Row=Record<string,any>
type Series={name:string,data:any[],type?:string,step?:string}
const tabs=['收益分布','交易优势','凯利分析','蒙特卡洛','可靠性研究']
const fmt=(v:unknown)=> v==null?'—':Number(v).toLocaleString('zh-CN',{maximumSignificantDigits:7})
const pct=(v:unknown)=>v==null?'—':fmt(Number(v)*100)+'%'
const labels:Record<string,string>={defined:'有效',empty:'空样本',flat:'全平局',no_losses:'没有亏损',no_wins:'没有盈利',unbounded:'无有限最优解',zero:'零风险解',interior:'内部解',boundary:'研究上限解',insufficient:'样本不足',exploratory:'探索性',infeasible:'不可行',undefined:'无法估计',failed:'失败',timeout:'超时',cancelled:'已取消',numeric_overflow:'超出数值范围'}
const state=(v:string)=>labels[v]??v
const range=(a:any[],format=fmt)=>a?.map(format).join(' / ')??'—'

function Table({headers,rows}:{headers:string[],rows:ReactNode[][]}){
 return <div className="table-wrap"><table><thead><tr>{headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
 <tbody>{rows.map((row,i)=><tr key={i}>{row.map((v,j)=><td key={j}>{v??'—'}</td>)}</tr>)}</tbody></table></div>
}
function Metrics({items}:{items:Row}){
 return <div className="dist-metrics">{Object.entries(items).map(([k,v])=><div key={k}><small>{k}</small><strong>{v??'—'}</strong></div>)}</div>
}
function Plot({title,series,categories,marks=[],click}:{title:string,series:Series[],categories?:string[],marks?:[string,number][],click?:(i:number)=>void}){
 const ref=useRef<HTMLDivElement>(null)
 useEffect(()=>{
  const chart=init(ref.current!)
  chart.setOption({animation:false,color:['#245ed1','#128672','#c57131','#844dc1','#ba4145'],
   legend:{type:'scroll'},tooltip:{trigger:series[0].type==='scatter'?'item':'axis',confine:true,renderMode:'richText'},
   grid:{left:10,right:22,top:55,bottom:46,containLabel:true},
   xAxis:{type:categories?'category':'value',data:categories,scale:true,axisLabel:{hideOverlap:true}},
   yAxis:{type:'value',scale:true,splitLine:{lineStyle:{color:'#e6edf6'}}},
   dataZoom:[{type:'slider',height:16,bottom:6,filterMode:'none'}],
   series:series.map((s,i)=>({type:'line',showSymbol:false,symbolSize:6,barMaxWidth:48,...s,
    markLine:i===0&&marks.length?{symbol:'none',label:{show:false},emphasis:{label:{show:true,formatter:'{b}',position:'insideEndTop'}},data:marks.map(([name,xAxis],j)=>({name,xAxis,lineStyle:{color:['#198577','#bc5c30','#7144bb'][j%3]}}))}:undefined}))})
  if(click)chart.on('click',e=>click(e.dataIndex))
  const observer=new ResizeObserver(()=>chart.resize())
  observer.observe(ref.current!)
  return ()=>{observer.disconnect();chart.dispose()}
 },[series,categories,marks,click])
 return <Panel title={title}><div ref={ref} role="img" aria-label={title} className="research-chart"/></Panel>
}

function save(value:unknown,name:string){
 const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}))
 const a=document.createElement('a');a.href=url;a.download=name+'.json';a.click()
 setTimeout(()=>URL.revokeObjectURL(url),1000)
}

function Filters({apply,group}:{apply:(s:string)=>void,group:string}){
 return <form onSubmit={e=>{
  e.preventDefault()
  const p=new URLSearchParams()
  new FormData(e.currentTarget).forEach((v,k)=>{
   if(!String(v).trim())return
   if(k==='edges')String(v).trim().split(/[,，\s]+/).forEach(n=>p.append(k,n))
   else p.set(k,String(v).trim())
  })
  apply(p.toString())
 }}>
 <div className="dist-inputs">
 <label>口径<select name="basis"><option value="r_multiple">R 倍数</option><option value="net_pnl">净盈亏（元）</option><option value="return_rate">净盈亏 / 累计买入</option></select></label>
 <label>退出顺序<select name="last"><option value="">全部交易</option>{[20,50,100].map(n=><option key={n} value={n}>最近 {n} 笔</option>)}</select></label>
 <label>退出起日<input type="date" name="start"/></label><label>退出止日<input type="date" name="end"/></label>
 <label>研究上限（小数）<input placeholder="不限制" name="cap" type="number" step="any" min="0"/></label>
 <Button type="primary" htmlType="submit">应用 {group} 组条件</Button></div>
 <details><summary>策略、交易特征与分桶</summary><div className="dist-inputs">
 {Object.entries({strategy_version:'策略版本',risk_profile_version:'风控版本',entry_strategy:'入场策略',exit_strategy:'退出策略',industry:'行业',symbol:'股票代码',add_count:'加仓次数',tag:'标签'}).map(([k,v])=><label key={k}>{v}<input name={k}/></label>)}
 <label>持仓周期<select name="holding_period"><option value="">全部</option><option>≤5日</option><option>6–20日</option><option>&gt;20日</option></select></label>
 <label>规则执行<select name="rule_compliance"><option value="">全部</option><option>偏离</option><option>可评估项未见偏离</option></select></label>
 <label>分桶<select name="auto"><option value="">默认 / 自定</option><option value="true">自动</option></select></label>
 <label>自定边界<input name="edges" placeholder="-2, -1, 1, 2"/></label></div></details>
 <details><summary>凯利、重采样与验证参数 · 比例用小数填写</summary><div className="dist-inputs">
 {Object.entries({initial:['初始资金',60000],fraction:['自定分数',.5],inspect:['查询风险比例',.005],fixed:['固定风险比例',.01],train:['训练比例',.7],paths:['模拟路径',10000],trades:['每路径笔数',100],iterations:['Bootstrap 次数',10000],seed:['随机种子',42],block:['分块长度',5],timeout:['超时秒数',120]}).map(([k,[label,v]])=><label key={k}>{label}<input name={k} type="number" step="any" placeholder={String(v)}/></label>)}
 <label>重采样<select name="method"><option value="">有放回</option><option value="block">连续分块</option><option value="shuffle">随机重排（仅模拟）</option></select></label>
 </div></details></form>
}

function Distribution({d}:{d:Row}){
 const [bin,setBin]=useState<number>()
 const s=d.stats,q=s.quantiles
 const b=s.bins?.[bin??-1]
 const rows:Row[]=d.rows.filter((r:Row)=>!b||b.ids.includes(r.trade_id))
 return <>{s.n?<><Metrics items={{均值:fmt(s.mean),中位数:fmt(s.median),样本标准差:fmt(s.sd),方差:fmt(s.variance),偏度:fmt(s.skew),超额峰度:fmt(s.kurt),最小值:fmt(s.min),最大值:fmt(s.max),SQN:fmt(s.sqn),最长连赢:s.win_run,最长连亏:s.loss_run}}/>
 <Plot title="收益直方图 · 点击柱形查看交易" series={[{name:'交易笔数',type:'bar',data:s.bins.map((v:Row)=>v.ids.length)}]} categories={s.bins.map((v:Row)=>v.label)} click={setBin}/>
 <div className="inline-actions"><Button size="small" onClick={()=>setBin(undefined)}>全部交易</Button>{s.bins.map((v:Row,i:number)=><Button size="small" type={bin===i?'primary':'default'} key={i} onClick={()=>setBin(i)}>{v.label} · {v.ids.length}</Button>)}</div></>:<Empty>该口径暂无有效交易</Empty>}
 <Panel title={'原始交易 · '+(b?.label??'全部')+' · '+rows.length+' 笔'}>
 <Table headers={['交易','代码','退出时间','买入','卖出','费用','公司现金流','净盈亏','R₀','R 倍数','质量提示']} rows={rows.map(r=>[r.trade_id,r.instrument_id,r.exit_time,fmt(r.total_buy_amount),fmt(r.total_sell_amount),fmt(r.total_fees),fmt(r.corporate_action_cashflow),fmt(r.net_pnl),fmt(r.initial_risk),fmt(r.r_multiple),r.data_quality_flags.join('、')])}/></Panel>
 {s.n&&<><Metrics items={Object.fromEntries(Object.entries(q).map(([k,v])=>[k,fmt(v)]))}/>
 <Plot title="经验累计分布 ECDF" series={[{name:'累计概率',step:'end',data:s.ecdf}]}/>
 <Plot title="正态 QQ 图" series={[{name:'理论分位 / 观测值',type:'scatter',data:s.qq}]}/>
 <Plot title="箱线图 · 须线至最小和最大值" categories={['样本']} series={[{name:'五数概括',type:'boxplot',data:[[s.min,q.P25,q.P50,q.P75,s.max].map(Number)]}]}/>
 <Plot title="盈亏数量" categories={['盈利','亏损','平局']} series={[{name:'笔数',type:'bar',data:[s.wins,s.losses,s.ties]}]}/>
 {!!d.cumulative.length&&<Plot title="累计 R · 按退出次序" series={[{name:'累计 R',data:d.cumulative.map((v:string,i:number)=>[i+1,+v])}]}/>}</>}</>
}

function Edge({d}:{d:Row}){
 const s=d.stats,m=d.summary
 return <><Metrics items={{胜率:pct(s.win_rate),平均盈利:fmt(s.average_win),平均亏损绝对值:fmt(s.average_loss),非平局保本胜率:pct(s.break_even),金额盈亏比:fmt(m.amount_payoff.value),金额PF:fmt(m.amount_pf.value),R盈亏比:fmt(m.r_payoff.value),R口径PF:fmt(m.r_pf.value),金额期望:fmt(m.completed?+m.net_pnl/m.completed:null),R期望:fmt(m.mean_r)}}/>
 <Panel title="长尾贡献 · 占全部正 R 之和"><Metrics items={Object.fromEntries(Object.entries(d.sensitivity.tail).map(([k,v])=>[k,pct(v)]))}/></Panel>
 <Panel title="极端亏损 · ≤ −2R"><Table headers={['交易','代码','R 倍数','净盈亏']} rows={d.extreme_losses.map((r:Row)=>[r.trade_id,r.instrument_id,fmt(r.r_multiple),fmt(r.net_pnl)])}/></Panel></>
}

function Kelly({d}:{d:Row}){
 const {classic:c,general:g,fractions,curve,probe}=d.kelly
 const marks:[string,number][]=[['当前',d.current],['经典',c.initial],['广义',g.estimate],['零增长',g.zero],['历史上界',g.upper],['研究上限',g.cap],...fractions.map((v:Row)=>[v.name,v.f])]
 const markers=marks.filter(([,v])=>v!=null&&v>=0)
 const points=fractions.filter((v:Row)=>v.log!=null).map((v:Row)=>[v.f,v.log])
 return <><Panel title={'经典凯利 · '+state(c.status)}><Metrics items={{非平局胜率:pct(c.p),平均盈利R:fmt(c.W),平均亏损绝对值R:fmt(c.L),盈亏比:fmt(c.b),原始凯利:pct(c.classic),换算初始风险:pct(c.initial),仅做多:pct(c.feasible)}}/></Panel>
 <Panel title={'广义凯利 · '+state(g.status)+' / '+state(g.solution)}><Metrics items={{历史最差R:fmt(g.worst),历史严格上界:pct(g.upper),无约束估计:pct(g.estimate),研究上限:pct(g.cap),约束后:pct(g.constrained),上限生效:g.binding?'是':'否',目标值:fmt(g.objective),求根区间宽度:fmt(g.error),优于网格值:fmt(g.grid_gap),正零增长点:pct(g.zero)}}/>
 <p>账户首仓 {pct(d.current)} · 单股成本风险上限 {pct(d.limits.symbol_risk)} · 组合开放风险上限 {pct(d.limits.portfolio_risk)}。这些规则不参与优化。没有亏损时，研究边界不能证明最优仓位。</p></Panel>
 <Plot title="初始风险比例 f × 平均对数增长 G(f)" marks={markers} series={[{name:'G(f)',data:curve},{name:'分数凯利',type:'scatter',data:points}]}/>
 <div className="inline-actions">{markers.slice(0,6).map(([k,v])=><span className="chip" key={k}>{k} {pct(v)}</span>)}</div>
 <Panel title="分数凯利 · 风险金额不等于买入金额">
 <Table headers={['方案','初始风险','风险金额','平均对数增长','几何增长','最差损失','可行性']} rows={[{...probe,name:'查询值'},...fractions].map(v=>[v.name,pct(v.f),fmt(v.amount),fmt(v.log),pct(v.geometric),pct(v.loss),state(v.status)])}/>
 <p>在顶部参数中填写任意查询风险比例，应用后查看首行。广义分数以约束后结果为基准。</p></Panel></>
}

function Simulation({job}:{job:Row}){
 const [index,choose]=useState(1)
 const result=job.result
 if(!result?.results)return <Empty>{state(result?.status)}</Empty>
 const v=result.results[index]
 return <><Table headers={['方案','风险','期末 P5 / 25 / 50 / 75 / 95','回撤 P50 / 90 / 95 / 99','低于初始','耗尽']} rows={result.results.map((r:Row,i:number)=>[<Button type="link" onClick={()=>choose(i)}>{r.name}</Button>,pct(r.f),r.ending?range(r.ending):state(r.status),range(r.drawdown,pct),pct(r.below),pct(r.ruin)])}/>
 {v?.bands&&<><Plot title={v.name+' · 资金路径分位带'} categories={v.bands.map((_:unknown,i:number)=>String(i))} series={[5,25,50,75,95].map((p,j)=>({name:'P'+p,data:v.bands.map((a:string[])=>+a[j])}))}/>
 <Metrics items={Object.fromEntries([5,10,20,30,50].map((n,i)=>['回撤超过 '+n+'%',pct(v.exceed[i])]))}/>
 <Plot title="最长连续亏损分布" categories={Object.keys(v.streaks)} series={[{name:'路径数',data:Object.values(v.streaks),type:'bar'}]}/></>}</>
}

function Reliability({d,job}:{d:Row,job?:Row}){
 const [windowSize,setWindow]=useState(20)
 const w=d.walk,r=d.reliability,series=d.rolling[windowSize]
 const dist=job?.result?.distributions
 return <><Panel title="样本稳定性 · 有效 R">
 <Metrics items={{胜率Wilson95:range(r.wilson_95,pct),前半期平均R:fmt(r.first_half_mean),后半期平均R:fmt(r.second_half_mean),持仓重叠:d.overlap?'存在':'未发现',研究阶段:r.stage}}/>
 <p>重叠持仓和序列相关会削弱独立假设。可按退出顺序连续分块重采样，改变块长比较结果。分块不能重建同步敞口。</p>
 {dist?<><Table headers={['估计量','P2.5 / 50 / 97.5','有效比例','无效比例','状态次数']} rows={Object.entries({mean:'平均 R',classic:'经典凯利',general:'广义凯利',constrained:'约束后'}).map(([k,name])=>[name,range(dist[k].interval),pct(dist[k].valid),pct(dist[k].invalid),Object.entries(dist[k].states).map(([s,n])=>state(s)+' '+n).join(' · ')])}/>
 {['classic','general','constrained'].map((k,i)=>dist[k].hist.length?<Plot key={k} title={['经典凯利','广义凯利','约束后'][i]+' · Bootstrap 分布'} categories={dist[k].edges.slice(0,-1).map(pct)} series={[{type:'bar',name:'次数',data:dist[k].hist}]}/>:null)}</>:job?.result&&<Empty>样本不足，至少需要 10 笔且分块时不少于 3 个块。</Empty>}</Panel>
 <div className="inline-actions">{[20,50,100].map(n=><Button key={n} type={n===windowSize?'primary':'default'} onClick={()=>setWindow(n)}>滚动 {n} 笔</Button>)}</div>
 {series.length?<Plot title="滚动期望与凯利" categories={series.map((v:Row)=>v.exit)} series={['mean','classic','general'].map((k,i)=>({name:['平均 R','经典换算','广义约束后'][i],data:series.map((v:Row)=>v[k])}))}/>:<Empty>未达到滚动窗口笔数</Empty>}
 <Panel title="敏感性 · 人工压力样本仅在内存中计算"><Table headers={['情景','样本','期望 R','经典原值','广义估计','状态']} rows={d.sensitivity.scenarios.map((v:Row)=>[v.name,v.n,fmt(v.mean),pct(v.classic.classic),pct(v.general.estimate),state(v.general.status)])}/></Panel>
 <Panel title={'样本外 · 冻结训练参数 · '+state(w.status)}><p>训练 {w.train??0} 笔 · 验证 {w.validation??0} 笔 · 剔除跨界 {w.purged??0} 笔 · 截止 {w.boundary??'—'}</p>
 {w.results?.length>0&&<Table headers={['方案','冻结比例','对数增长','几何增长','最大回撤','资金变化','期末','最大单笔损失']} rows={w.results.map((v:Row)=>[v.name,pct(v.f),fmt(v.log),pct(v.geometric),pct(v.drawdown),fmt(v.change),fmt(v.ending),pct(v.loss)])}/>}</Panel></>
}

function Group({group,tab,path,apply}:{group:string,tab:number,path:string,apply:(p:string)=>void}){
 const account=selectedAccount()
 const q=useQuery({queryKey:['research','analyzer',account,path],queryFn:({signal})=>request<Row>('/research/distribution?'+path,{signal}),retry:false})
 const d=q.data
 const [jobs,setJobs]=useState<Record<string,Row>>({})
 const [error,setError]=useState<unknown>()
 const kind=tab===3?'simulation':'bootstrap'
 const job=jobs[kind]
 function update(j:Row){setJobs(prev=>({...prev,[j.kind]:j}))}
 useEffect(()=>{
  const running=Object.values(jobs).filter(j=>j.status==='running')
  if(!running.length)return
  const timer=setTimeout(()=>running.forEach(j=>request<Row>('/research/jobs/'+j.id).then(update).catch(setError)),500)
  return ()=>clearTimeout(timer)
 },[jobs])
 async function start(){
  if(!d)return
  setError(undefined)
  try{update(await send<Row>('/research/'+(tab===3?'monte-carlo/compare':'kelly/bootstrap'),'POST',d.params))}
  catch(e){setError(e)}
 }
 const matches=(j:Row)=>j.revision===d?.revision&&j.profile_id===d?.profile_id&&JSON.stringify(j.params)===JSON.stringify(d?.params)
 const current=job&&matches(job)?job:undefined
 return <div className="lifecycle-stack dist-group"><Panel title={group+' 组 · 退出日筛选'} extra={d&&<span className="chip">{d.mode} · {d.account_id.slice(0,8)}</span>}>
 <Filters group={group} apply={apply}/>
 {d&&<><p>截止 {d.as_of??'无记录'} · 完整 {d.total} · 筛选 {d.matched} · 有效 {d.valid} · 排除 {d.excluded} · 金额 {d.summary.completed} · R {d.summary.r_count}</p>
 <p className="dist-note">{d.warnings.join(' ')} {Object.entries(d.reasons).map(([k,n])=>k+' '+n).join(' · ')}</p>
 <div className="inline-actions"><Button size="small" onClick={()=>save({report:d,runs:Object.values(jobs).filter(matches)},'研究报告-'+group)}>导出报告</Button>
 <Button size="small" onClick={()=>save({revision:d.revision,version:d.version,params:d.params,rows:d.rows},'交易样本-'+group)}>导出原始样本</Button>
 <span className="muted">{d.version} · {d.revision.slice(0,10)}</span></div></>}</Panel>
 {q.isPending?<Loading/>:q.error?<ErrorNote error={q.error}/>:!d?.matched?<Empty>暂无符合条件的完整交易</Empty>:<>
 {tab===0&&<Distribution key={path+d.revision} d={d}/>}
 {tab===1&&<Edge d={d}/>}
 {tab===2&&<Kelly d={d}/>}
 {tab>=3&&<Panel title={tab===3?'共用路径 · 逐笔复利':'Bootstrap · 每次重新估计'}>
 <p>{tab===3?'不执行账户暂停规则。未模拟持仓重叠、相关性、交易单位、资金预占或涨跌停。重排长度固定为有效笔数。':'随机重排选项在此使用有放回抽样。'} 种子 {d.seed} · {tab===3?d.params.paths:d.params.iterations} 次</p>
 {job?.status==='running'?<><Progress percent={Math.round(job.progress*100)}/><Button onClick={()=>request<Row>('/research/jobs/'+job.id,{method:'DELETE'}).then(update).catch(setError)}>取消任务</Button></>:<Button type="primary" disabled={!d.summary.r_count} onClick={start}>{tab===3?'运行模拟':'运行 Bootstrap'}</Button>}
 {error!=null&&<ErrorNote error={error}/>}
 {job&&!current&&<p>数据或参数已更改，请重新运行。</p>}
 {current&&!['running','done'].includes(current.status)&&<p>{state(current.status)}</p>}</Panel>}
 {tab===3&&current?.result&&<Simulation job={current}/>}
 {tab===4&&<Reliability d={d} job={current}/>}</>}
 </div>
}

export default function Analyzer({close}:{close:()=>void}){
 const [tab,setTab]=useState(0)
 const [compare,toggle]=useState(false)
 const [a,setA]=useState(''),[b,setB]=useState('')
 return <><Header title="交易收益分布分析器" description="仅研究当前账户的完整交易 · 所有估计均不写入风控配置" action={<Button onClick={close}>返回研究中心</Button>}/>
 <Tabs activeKey={String(tab)} onChange={k=>setTab(+k)} items={tabs.map((label,i)=>({key:String(i),label}))} tabBarExtraContent={<Button onClick={()=>toggle(!compare)}>{compare?'关闭对比':'对比 B 组'}</Button>}/>
 <div className={'dist-layout'+(compare?' compare':'')}><Group group="A" tab={tab} path={a} apply={setA}/>{compare&&<Group group="B" tab={tab} path={b} apply={setB}/>}</div></>
}
