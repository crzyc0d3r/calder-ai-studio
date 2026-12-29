'use strict'
const $=id=>document.getElementById(id)
const all=selector=>Array.from(document.querySelectorAll(selector))
const esc=text=>String(text??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const paths={
 observe:'M2 12h5l3-8 4 16 3-8h5',people:'M16 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M9 3a4 4 0 1 1 0 8 4 4 0 1 1 0-8M16 3a4 4 0 0 1 0 8M18 14q4 1 4 6',
 tools:'M15 4a6 6 0 0 0-7 7L3 16a3 3 0 1 0 4 4l6-6a6 6 0 0 0 7-7l-4 4-4-4 3-3Z',
 designer:'M4 4h6v6H4zM14 14h6v6h-6zM10 7h7v7M7 10v7h7',operations:'M4 5h16M4 12h16M4 19h16M8 3v4m8 3v4m-8 3v4',rollout:'M5 21V4c5-4 9 4 15 0v10c-6 4-10-4-15 0',
 models:'M4 4h16v16H4zM8 1v3m8-3v3M1 8h3m-3 8h3M8 20v3m8-3v3m4-15h3m-3 8h3M9 9h6v6H9z',
 overview:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',next:'M8 5l7 7-7 7',
 chain:'M9 14l6-5m-3-2 2-2a4.25 4.25 0 0 1 6 6l-3 3a4 4 0 0 1-5 0m0 3-2 2a4.25 4.25 0 0 1-6-6l3-3a4 4 0 0 1 5 0',
 run:'M6 3v18l14-9Z',step:'M4 4v16l12-8ZM20 4v16',query:'M4 5h16v11H9l-5 4ZM8 9h8m-8 4h5',
 memory:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0M4 6v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
 knowledge:'M9 5a3 3 0 1 0-6 0 3 3 0 1 0 6 0M21 10a3 3 0 1 0-6 0 3 3 0 1 0 6 0M12 19a3 3 0 1 0-6 0 3 3 0 1 0 6 0M9 6l6 3M7 8l1.5 8M11 17l5-5',
 evaluate:'M3 4v17h18M8 15v-3m5 3V5m5 10V9',clock:'M4 5v5h5M4 10a9 9 0 1 1 2 8M12 7v6l3 1',
 edit:'M3 6h4m4 0h10M7 4h4v4H7zM3 17h10m4 0h4m-8-2h4v4h-4z',plus:'M4 12h16M12 4v16',close:'M6 6l12 12M6 18 18 6',
 export:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 plan:'M3 3h7v7H3zM14 14h7v7h-7zM7 10v7h7M14 4h6v6m0-6-6 6',
 write:'M4 15 16 3l5 5-12 12-6 1ZM13 6l5 5M4 15l5 5',
 audit:'M12 2 3 5v6q0 7 9 11 9-4 9-11V5ZM8 12l3 3 5-6',
 record:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',stop:'M4 4h16v16H4zM8 12h8'
}
Object.assign(paths,{history:paths.clock,recall:paths.memory,graph:paths.knowledge,retry:paths.search,repair:paths.write})
const svg=k=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k]}"/></svg>`
all('[data-view],[data-icon]').forEach(b=>b.insertAdjacentHTML('afterbegin',svg(b.dataset.icon||b.dataset.view)))
const views={designer:'Builder',rollout:'Connected rollout',operations:'Settings',models:'Settings',overview:'Overview',chain:'Observability',run:'Playground',knowledge:'Knowledge graph',memory:'Project memory',evaluate:'Evaluation lab',history:'Observability'}
const modeName={auto:'Auto',hybrid:'Hybrid',dense:'Dense',lexical:'BM25',graph:'GraphRAG'}
const fmt=n=>n>=1000?(n/1000).toFixed(2)+' s':n<1?Math.round(n*1000)+' µs':n.toFixed(2)+' ms'
const pct=n=>n==null?'—':Math.round(n*100)+'%'
const when=s=>new Date(s).toLocaleString([],{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'})
const raw=data=>'<pre>'+esc(JSON.stringify(data,null,2))+'</pre>'
const metric=(label,value)=>`<div class="metric">${label}<b>${esc(value)}</b></div>`
const chip=(text,warn=false)=>`<span class="chip ${warn?'warn':''}">${esc(text)}</span>`
const url=new URLSearchParams(location.search)
let catalog,project,data,config,supplement='',current='run',tab='answer',selected=0,stored=false,busy=false
let order=[],updating=null
const result=()=>data.result
const paused=()=>result().status==='running'
async function request(body){
  const response=await fetch(body?'/lab/api/session':'/lab/api/catalog',body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project,...body})}:{})
  const json=await response.json()
  if(!response.ok)throw Error(json.detail||'Request failed.')
  return json
}
async function perform(fn){
  if(busy)return
  busy=true
  $('project').disabled=true
  $('error').textContent=''
  $('busy').hidden=false
  $('busy').textContent=data?'Running experiment…':'Reading case…'
  try{await fn()}
  catch(e){$('error').textContent=e.message;$('error').scrollIntoView({block:'center'})}
  finally{busy=false;$('busy').hidden=true;$('project').disabled=false}
}

const legacy=location.pathname.startsWith('/studio')
const requestedChain=legacy?url.get('run'):url.get('chainRun')
let chain,models,traceSource='chain',chainState={},firstLoad=true
// Public workspaces group internal renderers. Each URL points to one surface.
const panels={memory:['notes','explorer'],designer:['agents','teams','graph','project','tools','prompts','chains','versions'],
  knowledge:['relationships','library'],history:['saved','monitor'],run:['agents','chain']}
const workspaceFor={designer:'builder',run:'playground',history:'observability',chain:'observability',
  operations:'settings',models:'settings'}
const sections={builder:'designer',playground:'run',observability:'history',settings:'models'}
const workflowParts=['teams','project','graph']
let pane='',linkedTarget=''
function decodeRoute(name,section){
  if(name==='observability'&&section==='traces')return ['chain','']
  if(name==='settings'&&section==='operations')return ['operations','']
  if(name==='builder'&&section==='workflows')return ['designer','teams']
  if(name==='designer'&&!section)return ['designer','graph']
  return [Object.hasOwn(sections,name)?sections[name]:name,section]
}
function chainSurface(){
  if(current==='chain')return 'observe'
  if(current==='designer'&&pane==='chains')return 'build'
  if(current==='run'&&pane==='chain')return 'play'
  return ''
}
function address(){
  const route=new URLSearchParams({project,view:workspaceFor[current]||current})
  if(data.id)route.set('run',data.id)
  if(current==='designer'&&linkedRun)route.set('workflowRun',linkedRun)
  if(current==='designer'&&linkedTarget)route.set('target',linkedTarget)
  if(current==='chain')route.set('panel','traces')
  else if(current==='operations')route.set('panel','operations')
  else if(pane&&pane!==panels[current]?.[0])route.set('panel',pane==='teams'?'workflows':pane)
  if(current==='chain')for(const [key,value] of Object.entries(chainState)){
    if(value&&!['surface','panel','view','project'].includes(key))route.set(key,value)
  }
  history.replaceState(null,'','/lab/?'+route)
}
function openSurface(name,options={}){
  if(chainSurface()==='build'&&['play','evaluate'].includes(name)){
    CalderTargets.appliedChain(catalog,project,options.chainConfig||chain.settings(project))
    playSurface.set(project,'chain')
  }
  if(name==='evaluate'){
    CalderTargets.choose(catalog,project,'')
    return show('evaluate',options)
  }
  if(name==='observe')return show('chain',{...options,team:false})
  if(name==='build')return show('designer',{...options,panel:'chains'})
  CalderTargets.choose(catalog,project,'')
  return show('run',{...options,panel:'chain'})
}
async function chainRequest(key,action,body={}){
  const response=await fetch('/lab/api/chain',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({project:key,action,...body})})
  const json=await response.json()
  if(!response.ok)throw Error(json.detail||'Unable to open this chain.')
  return json
}
function agentTrace(){
  const r=result()
  return {...data.trace,id:data.id,version:data.version,answer:r.answer,config:r.config,
    sources:r.sources,origin:'Agents',isAgent:true}
}
async function infer(body,options={}){
  const {transfer=false,view='run',snapshot=false,focus}=options
  const settings=body.config||result().config
  if(!models.authorize(settings))return
  models.begin(transfer?'Passing saved evidence to the agents':'Starting agents')
  lockWorkspace(true)
  try{
    const reply=await CalderModels.stream(transfer?'/lab/api/chain':'/lab/api/session',{project,...body,profile_revision:catalog.profile_revision},models.receive)
    accept(reply,snapshot,view,{team:true,focus})
  }finally{models.finish();lockWorkspace(false)}
}
function lockWorkspace(lock){
  if(lock)closeNav()
  for(const node of [...all('header nav,header .brand'),'chainTools','options','modelLine','run','chain','designer','observabilityTabs','settingsTabs']){
    const element=typeof node==='string'?$(node):node
    element.inert=lock
  }
  $('project').disabled=lock
}
function newAgentSettings(){
  return {...config,...models.agent(),mode:$('method').value}
}
function agentLine(){
  models.showLine(paused()?'Paused run':'Next agent run',paused()?result().config:models.agent(),data.trace,()=>show('models'))
}
function mountChain(){
  chain=createChain($('chain').attachShadow({mode:'open'}),{
    catalog,chainRequest,models,surface:openSurface,applied:key=>CalderTargets.appliedChain(catalog,key),
    state(state,t,next){
      if(!chainSurface()||state.surface&&state.surface!==chainSurface())return
      if(current==='run'){
        models.showLine('Next chain run',next,t,()=>show('models'))
        return
      }
      if(current!=='chain')return
      chainState=state;traceSource=state.source||'chain'
      const team=traceSource==='agents'
      $('modelLine').hidden=true
      if(t.isWorkflow){
        $('fromChain').setAttribute('aria-pressed',false)
        $('fromTeam').setAttribute('aria-pressed',false)
        $('subtitle').textContent=[catalog.projects[project].name,t.origin||'Workflow',t.id.slice(0,7),CalderModels.usageLine(t.usage)||'0 model calls'].join(' · ')
        address()
        return
      }
      $('fromTeam').setAttribute('aria-pressed',team)
      $('fromChain').setAttribute('aria-pressed',!team)
      $('subtitle').textContent=[catalog.projects[project].name,'Revision '+t.version,
        t.id?(team?'Agent run ':'Chain run ')+t.id.slice(0,7):t.status==='streaming'?'Running':t.status==='failed'?'Failed attempt':'Preview',
        t.id?(CalderModels.usageLine(t.usage)||(t.config?.model?'No model calls recorded':'Offline · 0 model calls')):t.status==='streaming'?'':t.status==='failed'?'':'No model calls'].join(' · ')
      address()
    },
    busy(value){busy=value;lockWorkspace(value)},
    resume:step=>perform(()=>infer({action:'resume',parent:data.id,step},
      {snapshot:true,view:'chain',focus:String(step)})),
    agents:id=>perform(()=>infer({action:'agents',id,config:newAgentSettings()},
      {snapshot:true,view:'chain',transfer:true})),
    openAgent:t=>{
      if(t?.isWorkflow)return show('designer',{runId:t.id,panel:t.workflowKind==='designer'?'graph':'teams'})
      CalderTargets.choose(catalog,project,'')
      show('run')
    }
  })
}
function runLabel(r){
  if(r.engine==='evaluation')return 'Evaluation · '+r.questions+(r.questions===1?' question':' questions')+(r.target?.name?' · '+r.target.name:'')
  if(r.engine==='agents')return 'Project agents · '+modeName[r.method]+' · Revision '+r.version
  if(r.engine==='workflow')return (CalderTargets.labels[r.kind]||'Workflow')+' · '+r.name
  return (r.origin==='Decision'?'Decision':'Ask chain')+' · Revision '+r.version
}
function projectRuns(rows){
  return rows.map(r=>`<button class="recent" data-trace="${r.id}" data-engine="${r.engine}">
    ${svg(r.engine==='agents'?'run':r.engine==='workflow'?'designer':r.engine==='evaluation'?'evaluate':'chain')}<span><b>${esc(r.question)}</b><small>${esc(runLabel(r))} · ${when(r.created)}</small></span>
    ${chip(r.status,!['answered','completed'].includes(r.status))}${svg('next')}</button>`).join('')
}
function bindRecent(el){
  el.onclick=e=>{
    const row=e.target.closest('[data-trace]')
    if(row){
      const id=row.dataset.trace
      if(row.dataset.engine==='workflow')show('chain',{workflowRun:id})
      else if(row.dataset.engine==='evaluation')show('evaluate',{reportId:id})
      else if(row.dataset.engine==='agents')perform(()=>load(project,id,'chain',{team:true}))
      else show('chain',{id,tab:'calls'})
    }
    const target=e.target.closest('[data-go]')
    if(target)show(target.dataset.go)
  }
}
async function listRuns(page){
  const key=project,epoch=loadEpoch
  const el=page==='overview'?$('recentRuns'):$('runs')
  el.innerHTML='<p class="muted">Reading run history…</p>'
  try{
    const [journal,saved,tests]=await Promise.all([chainRequest(key,'history'),CalderTargets.api(key,'history'),request({action:'eval_index'})])
    if(current!==page||key!==project||epoch!==loadEpoch)return
    const rows=[
      ...journal.runs.map(r=>({...r,engine:'chain'})),
      ...saved.runs.map(r=>({...r,engine:'workflow'})),
      ...tests.runs.map(r=>({...r,engine:'evaluation',question:r.name,status:r.status||'completed'})),
      ...data.runs.map(r=>({...r,engine:'agents',status:r.status==='running'?'paused':r.status}))
    ].sort((a,b)=>Date.parse(b.created)-Date.parse(a.created))
    if(page==='overview')el.innerHTML=projectRuns(rows.slice(0,6))||'<p class="empty">Run a question in Playground or Evaluate to see it here.</p>'
    else renderArchive(rows)
  }catch(e){if(epoch===loadEpoch)el.textContent=e.message}
}
function renderArchive(rows){
  const search=$('findRun'),kind=$('runType'),list=$('runs')
  function update(){
    const count=all('#runs input:checked').length
    $('compare').disabled=count!==2
    $('compare').textContent=count?'Compare selected ('+count+')':'Compare project runs'
    for(const box of all('#runs input:not(:checked)'))box.disabled=count>=2
  }
  function draw(){
    const terms=search.value.trim().toLowerCase()
    const matches=rows.filter(r=>(!kind.value||kind.value===r.engine)&&
      [r.question,runLabel(r),r.id,r.status].join(' ').toLowerCase().includes(terms))
    $('runTotal').textContent=matches.length+' of '+rows.length+(rows.length===1?' run':' runs')
    $('compareResults').replaceChildren()
    $('compare').hidden=matches.filter(r=>r.engine==='agents').length<2
    list.innerHTML=matches.map(r=>{
      const agent=r.engine==='agents'
      const meta=[when(r.created),r.id.slice(0,7)]
      if(r.parent)meta.push('From '+r.parent.slice(0,7))
      if(r.usage)meta.push(r.usage.calls+(r.usage.calls===1?' model call':' model calls'))
      if(r.duration!=null)meta.push(fmt(r.duration))
      return `<div class="runrow" data-engine="${r.engine}">
        ${agent?'<input type="checkbox" aria-label="Compare project run '+r.id.slice(0,7)+'" value="'+r.id+'">':svg(r.engine==='evaluation'?'evaluate':r.engine==='workflow'?'designer':'chain')}
        <div><b>${esc(r.question)}</b><small>${esc(runLabel(r))}</small><small>${esc(meta.join(' · '))}</small></div>
        ${chip(r.status,!['answered','completed'].includes(r.status))}
        <div class="row runActions">
          ${agent?'<button class="line" data-open="'+r.id+'">'+(r.status==='paused'?'Resume':'Playground')+'</button>':''}
          <button class="line" data-trace="${r.id}" data-engine="${r.engine}">${r.engine==='evaluation'?'Report':'Trace'} ${svg('next')}</button>
        </div></div>`
    }).join('')||(rows.length?'<p class="empty">No runs match these filters.</p>':
      '<div class="archiveEmpty"><h3>No saved runs yet</h3><p>Run a question or an evaluation to start recording results for this project.</p><button class="primary" data-go="run">Open Playground</button></div>')
    all('#runs [data-open]').forEach(b=>b.onclick=()=>perform(()=>load(project,b.dataset.open)))
    update()
  }
  search.oninput=kind.onchange=draw
  list.onchange=update
  bindRecent(list)
  draw()
}
function overview(){
  const team=agentTrace(),calls=team.spans.reduce((n,s)=>n+(s.calls?.length||0),0)
  $('overview').innerHTML=`<article class="brief">
    <div><small>${team.id?'Selected investigation':'Agent preview'}</small><h2>${esc(team.question)}</h2>
    <div class="row"><button data-go="run" class="line">${svg('run')}Open Playground</button>
    <button id="follow">${svg('chain')}Inspect ${calls} tool and model calls</button></div></div>
    <div class="briefPath">${team.spans.map(s=>`<button data-focus="${s.id}">${svg(s.key)}<b>${esc(s.name)}</b><small>${fmt(s.ms)}</small></button>`).join('')}</div>
    </article><div id="overviewUsage" class="metrics" aria-live="polite"></div><div class="grid">
    <article class="panel space"><div class="row split"><h2>Recent runs</h2><button data-go="history">All runs ${svg('next')}</button></div><div id="recentRuns"></div></article>
    <article class="panel space"><h2>Project workspace</h2>${[['designer','Builder','Create agents, workflows and chains'],['history','Observability','Inspect executions, model calls and traces'],['knowledge','Knowledge graph',data.index.documents+' documents · '+data.knowledge.relationships+' relationships'],['memory','Memory',Object.values(data.counts).reduce((a,b)=>a+b,0)+' active notes'],['evaluate','Evaluation lab','Test retrieval, check claims and compare experiments']].map(([target,name,detail])=>`<button class="recent" data-go="${target}">${svg(target)}<span><b>${name}</b><small>${detail}</small></span>${svg('next')}</button>`).join('')}</article>
    </div>`
  bindRecent($('overview'))
  $('follow').onclick=()=>show('chain',{team:true})
  all('[data-focus]').forEach(b=>b.onclick=()=>show('chain',{team:true,focus:b.dataset.focus}))
  listRuns('overview')
  const stats=$('overviewUsage')
  request({action:'usage'}).then(usage=>{
    if(!stats.isConnected)return
    const cost=usage.cost_usd==null?'Unpriced':usage.cost_usd.toLocaleString('en-US',{style:'currency',currency:'USD',maximumFractionDigits:6})
    stats.innerHTML=[['Recorded model calls',usage.calls],['Tokens',usage.total?.toLocaleString()??'Unreported'],
      ['API cost',cost],['Mean call time',usage.calls?fmt(usage.ms/usage.calls):'—']].map(m=>metric(...m)).join('')
  }).catch(e=>{stats.textContent=e.message})
}
function show(view,options={}){
  closeNav($('navPanel').contains(document.activeElement))
  if(chainSurface())chain.pause()
  const group=panels[view]
  const requested=options.panel??(current===view?pane:'')
  pane=group?.includes(requested)?requested:group?.[0]||''
  if(view==='designer'&&options.source)pane='graph'
  current=view
  const workspace=workspaceFor[view]||view
  const surface=chainSurface()
  const heading=views[view]
  const key=project
  const requestId=++loadEpoch
  const live=()=>current===view&&key===project&&requestId===loadEpoch
  const failure=e=>{if(live())$('error').textContent=e.message}
  $('chainTools').hidden=view!=='chain'
  $('askRollout').hidden=view!=='rollout'
  $('options').hidden=view!=='run'||surface==='play'
  $('modelLine').hidden=view!=='run'
  $('observabilityTabs').hidden=workspace!=='observability'
  $('settingsTabs').hidden=workspace!=='settings'
  $('title').textContent=heading
  document.title=heading+' · Calder AI Studio'
  all('[data-route]').forEach(b=>{
    const section=b.dataset.pane
    const match=section==='teams'?workflowParts.includes(pane):section?pane===section:!group||pane===group[0]
    b.setAttribute('aria-pressed',b.dataset.route===view&&match)
  })
  all('.caTabs button').forEach(b=>{
    const active=b.dataset.panel===pane
    if(b.getAttribute('role')==='tab'){
      b.setAttribute('aria-selected',active)
      b.tabIndex=active?0:-1
    }else b.setAttribute('aria-pressed',active)
  })
  CalderTeams.leave()
  linkedRun=options.runId||''
  linkedTarget=options.targetId||''
  $('subtitle').textContent=catalog.projects[key].name+' · Revision '+data.version+' · '+data.docs.length+' documents'
  for(const b of all('[data-view]'))b.setAttribute('aria-pressed',b.dataset.view===workspace)
  for(const name of Object.keys(views))$(name==='history'?'historyView':name).hidden=name!==view
  $('chain').hidden=!surface
  $('chain').inert=false
  if(['rollout','designer','operations'].includes(view)){
    const send=body=>CalderDesigner.api(view,body)
    const start=async()=>{
      if(view==='rollout'){
        if(!catalog.rollout)throw Error('This workspace requires all five products.')
        $('subtitle').textContent='Meridian Hotels · Shared delivery, installation and financial approvals'
        await import('/lab/rollout.js')
        if(live())return CalderRollout.mount($('rollout'),send)
        return
      }
      if(view==='operations'){
        $('subtitle').textContent='Access, background jobs and audit history'
        return CalderOperations.mount($('operations'),send)
      }
      const hints={agents:'Define an agent’s role, model and permissions',teams:'Connect agents and decide when to branch or request review',
        project:'Configure the built-in investigation',graph:'Connect evidence sources, specialists and reviewers',
        tools:'Choose which tools each agent can use',prompts:'Write and test instructions for an agent',
        chains:'Configure retrieval and answer generation',versions:'Open a saved version to run or evaluate it'}
      $('subtitle').textContent=catalog.projects[key].name+' · '+hints[pane]
      $('workflowTabs').hidden=!workflowParts.includes(pane)
      $('dxWorkspace').hidden=pane!=='graph'
      $('teamBuilder').hidden=!['agents','teams','tools','prompts','versions'].includes(pane)
      $('projectBuilder').hidden=pane!=='project'
      if(pane==='chains')return
      if(pane==='project')return populate(config,supplement)
      const link={runId:linkedRun,targetId:linkedTarget,models}
      if(pane==='graph')return CalderDesigner.mount($('dxWorkspace'),key,result().question,models,catalog,options.source,link)
      return CalderTeams.mount($('teamBuilder'),key,catalog,pane,result().question,p=>show('designer',{panel:p}),link)
    }
    start().catch(failure)
  }
  if(view==='models'){
    $('subtitle').textContent=catalog.projects[project].name+' · Assign models and review recorded usage'
    models.render(()=>request({action:'usage'}),catalog.lmstudio,body=>CalderDesigner.api('operations',{
      project:key,settings_revision:catalog.lmstudio?.settings_revision,...body
    }),catalog.profile_revision)
  }
  if(view==='overview')overview()
  if(surface){
    const team=surface==='observe'&&(options.team??(!options.id&&traceSource==='agents'))
    const id=options.workflowRun
    if(surface==='observe'&&id){
      $('chain').inert=true
      CalderTargets.api(key,'trace',{id}).then(t=>{
        if(!live())return
        if(!t.spans.length){show('designer',{runId:id,panel:t.workflowKind==='designer'?'graph':'teams'});return}
        return chain.open(key,{...options,surface,agent:t})
      }).catch(failure).finally(()=>{if(live())$('chain').inert=false})
    }else{
      chain.open(project,{...options,surface,agent:team?agentTrace():null}).catch(failure)
    }
  }
  if(view==='evaluate')EvalLab.open(options)
  if(view==='knowledge'){
    $('caseKnowledge').hidden=pane==='library'
    $('vectorLibrary').hidden=pane!=='library'
    if(pane==='library'){
      $('title').textContent='Vector library'
      $('subtitle').textContent=catalog.projects[project].name+' · Indexed documents and revisions'
      Promise.resolve(CalderLibrary.mount($('vectorLibrary'),project,catalog)).catch(failure)
    }else knowledge()
  }
  if(view==='history'){
    $('subtitle').textContent=catalog.projects[project].name+' · Open a trace to inspect messages, tool calls and timing'
    $('runArchives').hidden=pane==='monitor'
    $('teamMonitor').hidden=pane!=='monitor'
    if(pane==='monitor'){
      $('subtitle').textContent=catalog.projects[project].name+' · Live activity and model usage'
      CalderTeams.monitor($('teamMonitor'),project)
    }else historyView()
  }
  if(view==='memory')memoryView()
  if(view==='run'){
    playSurface.set(project,pane)
    if(!surface){board();agentLine()}
    loadTargets()
  }
  address()
}
async function load(key,id=null,view='run',options={}){
  const old=project
  project=key
  try{
    const reply=await request(id?{action:'load',parent:id}:{action:'preview'})
    $('project').value=key
    $('app').hidden=!catalog.integrated||catalog.restricted?.includes(key)
    $('app').href='/'+key+'/'
    if(old!==project){traceSource='chain';chainState={};models.init(project)}
    if(firstLoad&&view==='chain'){
      options={workflowRun:url.get('workflowRun'),id:requestedChain,tab:legacy&&url.get('view')==='graph'?'network':url.get('tab')||'calls',team:url.get('source')==='agents'}
    }
    if(firstLoad&&panels[view])options.panel=initialPanel
    if(firstLoad&&view==='designer')Object.assign(options,{runId:url.get('workflowRun'),targetId:url.get('target')})
    firstLoad=false
    accept(reply,!!id,view,options)
  }catch(error){if(old){project=old;$('project').value=old}throw error}
}
function nextTitle(event){
  return (event.next_tools||[event.next]).map(key=>esc(catalog.roles[key][1])).join(' + ')
}
function accept(reply,isStored=false,view='run',options={}){
  data=reply
  resetMemory()
  stored=isStored
  const r=result()
  const draft=!data.id&&projectDrafts.get(project)
  config=structuredClone(draft?.config||r.config)
  supplement=draft?.supplement??data.supplement
  $('question').value=r.question
  $('method').value=config.mode
  $('method').disabled=$('question').disabled=paused()
  $('step').disabled=stored&&!paused()
  $('execute').innerHTML=svg('run')+(paused()?'Continue':stored?'Fork run':'Run agents')
  $('snapshot').innerHTML=paused()||stored?`<div class="row split"><span>${paused()?'Paused before '+nextTitle(r.events.at(-1))+'. Continue this snapshot or step once.':'Saved snapshot. Fork to compare new settings against the original records.'}</span><button id="live">Return to current case</button></div>`:''
  if($('live'))$('live').onclick=()=>perform(()=>load(project))
  $('claim').value=r.status==='answered'?r.answer:''
  $('refs').innerHTML=data.id&&r.sources.length?documents(r.sources):'<p class="muted">Run agents to save a cited answer before checking a claim.</p>'
  $('audit').disabled=!(data.id&&r.sources.length)
  $('checks').replaceChildren()
  selected=r.events.length-1
  tab='answer'
  drawStep()
  report()
  if($('timing').open)timeline()
  show(view,options)
}
const projectDrafts=new Map(),playSurface=new Map()
let launchState,loadEpoch=0,linkedRun=''
function renderTarget(){
  const picker=$('agentTarget'),id=picker.value,playChain=pane==='chain'
  const custom=!!id&&!playChain
  const item=launchState?.targets.find(t=>t.id===id)
  for(const el of ['method','step','inspectAgent','timing','snapshot','builtinRun'])$(el).hidden=custom||playChain
  $('ask').hidden=playChain
  $('modelLine').hidden=custom
  $('savedResult').hidden=!custom
  $('targetDetail').textContent=custom?CalderTargets.summary(item,catalog):''
  $('targetDetail').hidden=!custom
  $('subtitle').textContent=catalog.projects[project].name+' · '+(playChain?'Ask the product chain about this case':
    custom?(item?.name||'Select a saved version'):(data.id?'Revision '+data.version+' · '+(CalderModels.usageLine(data.trace?.usage)||'0 model calls'):'Case preview · Submit a question to run the selected agents'))
  $('question').disabled=paused()&&!custom
  $('execute').disabled=custom&&(!item||!!item.live_reason)
  $('execute').innerHTML=svg('run')+(custom?(item?.kind==='agent'?'Run agent':'Run workflow'):paused()?'Continue':stored?'Fork run':'Run agents')
  if(playChain)return
  if(!custom){agentLine();return}
  const past=launchState.last
  if(past?.target===id)showSavedAnswer(past)
  else $('savedResult').innerHTML=`<div class="space"><h2>${esc(item?.name||'Unavailable workflow')}</h2>
    <p class="muted">${esc(item?.live_reason||'Run this saved version against current project records to inspect the answer, sources and execution steps.')}</p></div>`
}
async function loadTargets(){
  const epoch=loadEpoch,key=project
  const picker=$('agentTarget')
  const selected=pane==='chain'?'@chain':stored||paused()?'':CalderTargets.current(catalog,key)
  picker.disabled=true
  $('execute').disabled=true
  $('targetDesigner').disabled=$('targetEvaluate').disabled=true
  $('ask').hidden=$('builtinRun').hidden=$('timing').hidden=$('snapshot').hidden=pane==='chain'
  $('savedResult').hidden=true
  try{
    const response=await CalderTargets.api(key,'index')
    if(epoch!==loadEpoch||current!=='run'||key!==project)return
    const last=launchState?.key===key?launchState.last:null
    launchState={...response,key,last}
    CalderTargets.fill(picker,response.targets,selected==='@chain'?'':selected,'Project agents')
    picker.add(new Option('Product Ask chain','@chain'),1)
    picker.value=selected
    picker.disabled=false
    $('targetDesigner').disabled=$('targetEvaluate').disabled=false
    renderTarget()
  }catch(e){
    if(current==='run'&&epoch===loadEpoch)$('error').textContent=e.message
  }
}
function showSavedAnswer(row){
  $('savedResult').innerHTML=`<div class="grid space">
    <div><div class="row split"><h2>${esc(row.name)}</h2>${chip(esc(row.status),row.status!=='answered')}</div>
    <p class="muted">${esc(row.question)}</p><p class="savedText">${esc(row.answer||row.message||'Running…')}</p>
    ${row.sources.map((s,i)=>`<details><summary>[${i+1}] ${esc(s.title)}</summary><p>${esc(s.text)}</p></details>`).join('')}</div>
    <div><h2>Execution path</h2><p class="muted">${esc(CalderModels.usageLine(row.usage)||'0 model calls')}</p>
    ${row.steps.map((s,i)=>`<div class="savedStep"><b>${i+1}. ${esc(s.title)}</b><span>${esc(s.summary)}</span><small>${fmt(s.ms)}</small></div>`).join('')}
    <div class="row"><a class="line" href="${esc(CalderTargets.route(project,row))}">Open run in Builder ↗</a>
    ${row.steps.length?'<button class="line" id="inspectSaved">Inspect trace</button>':''}</div></div></div>`
  if($('inspectSaved'))$('inspectSaved').onclick=()=>show('chain',{workflowRun:row.id})
}
async function launchSaved(id){
  const item=launchState.targets.find(t=>t.id===id)
  if(!CalderTargets.confirmRun(item,catalog))return
  $('busy').textContent='Running '+item.name+'…'
  lockWorkspace(true)
  try{
    const row=await CalderTargets.run(project,item,catalog,$('question').value,showSavedAnswer)
    launchState.last=row
    showSavedAnswer(row)
  }finally{lockWorkspace(false)}
}
async function execute(single=false){
  if($('agentTarget').disabled&&!stored&&!paused())return
  if($('agentTarget').value&&!stored&&!paused())return launchSaved($('agentTarget').value)
  const follow=paused()
  const body=follow?{action:single?'step':'run',parent:data.id}:
    {action:stored?'fork':single?'step':'run',question:$('question').value,config:newAgentSettings(),supplement}
  if(!follow&&stored)body.parent=data.id
  await infer(body,{snapshot:stored&&!follow})
}
function board(){
  if(!data||current!=='run')return
  const r=result(),events=r.events.slice(),cols=innerWidth<=560?2:3
  if(r.next){
    const pending=events.at(-1)?.next_tools||[r.next],batch=pending.length>1?events.length+1:null
    for(const key of pending)events.push({key,title:catalog.roles[key][1],nextAction:true,batch})
  }
  $('duration').textContent=r.events.length+' step'+(r.events.length===1?'':'s')+' · '+fmt(r.duration)
  $('board').innerHTML=events.map((e,i)=>{
    const row=Math.floor(i/cols),col=row%2===0?i%cols+1:cols-i%cols
    const dir=i%cols===cols-1?'down':row%2===0?'right':'left'
    const sibling=e.batch&&events[i+1]?.batch===e.batch
    const connector=i===events.length-1||sibling?'':`<svg viewBox="0 0 42 12" class="wire ${dir}" aria-hidden="true"><path d="M0 6h39l-5-5m5 5-5 5"/></svg>`
    const timing=(e.batch?'Parallel · ':'')+(e.nextAction?'Up next':fmt(e.ms))
    return `<button data-key="${e.key}" data-index="${i}" style="grid-column:${col};grid-row:${row+1}" aria-pressed="${selected===i}" ${e.nextAction?'class="next" disabled':''}>${svg(e.key)}${esc(e.title)}<span class="duration">${timing}</span>${connector}</button>`
  }).join('')
}
function drawStep(){
  const e=result().events[selected]
  $('drill').innerHTML=`<div class="row split"><h3>${esc(e.agent)}</h3><small>Step ${selected+1} · ${fmt(e.ms)}</small></div><p>${esc(e.summary)}</p>
  ${e.batch?'<p>Ran in parallel with '+result().events.filter(other=>other!==e&&other.batch===e.batch).map(other=>esc(other.title)).join(' and ')+'.</p>':''}
  ${e.next?'<small>Next · '+nextTitle(e)+'</small>':''}
  <details><summary>Inspect step output</summary>${raw(e.output)}</details>`
}
function documents(docs){
  return docs.map((d,i)=>`<details class="doc"><summary><span>${d.score!=null?d.score.toFixed(1)+'/100':esc(d.id)}</span>[${i+1}] ${esc(d.title)}</summary>
  <p>${esc(d.text)}</p><small>${esc(d.id)}${d.explanation?' · '+esc(d.explanation):''}</small></details>`).join('')
}
function review(a){
  if(!a)return '<p>Review runs after the writer produces a draft.</p>'
  return a.claims.map(c=>`<p>${chip(c.supported?'Checks passed':'Review needed',!c.supported)}</p>
    <div>${esc(c.claim)}</div><small>${pct(c.coverage)} term overlap · ${esc(c.issues.join(' · ')||'References present')}</small>`).join('')
}
function report(){
  const r=result()
  all('[data-right]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.right===tab))
  let html=''
  if(tab==='answer'){
    if(paused())html=chip('Paused',true)+'<h2>'+nextTitle(r.events.at(-1))+'</h2><p>Use Step to run the next turn and inspect the results.</p>'+r.events.slice(-3).map(e=>'<h3>'+esc(e.agent)+'</h3><p>'+esc(e.summary)+'</p>').join('')
    else if(r.status==='failed')html=chip('Failed',true)+'<h2>Run interrupted</h2><p>'+esc(r.error)+'</p><small>Open Inspect calls to review or retry the failed step.</small>'
    else{
      const ok=r.status==='answered'
      html=chip(ok?'Review passed':'Abstained',!ok)+`<h2>${ok?'Case findings':'More evidence needed'}</h2>`+
        r.answer.split('\n').map(s=>'<div class="claim">'+esc(s).replace(/\[(\d+)\]/g,(_,i)=>r.sources[i-1]?`<button class="ref" data-ref="${i}" aria-label="Show reference ${i}">${i}</button>`:'['+i+']')+'</div>').join('')+
        (r.flags.length?'<p class="muted">Flagged checks · '+esc(r.flags.join(', '))+'</p>':'')+
        `<small>${modeName[r.method]} search · ${r.events.some(e=>e.key==='repair')?'Repaired with source excerpts':r.events.some(e=>e.key==='write')&&data.trace.spans.some(s=>s.calls?.some(c=>c.name==='model.write'))?'Model draft':'Source excerpts'}</small>`+
        (r.sources.length?documents(r.sources):'')
    }
  }
  if(tab==='sources'){
    html=`<h2>Retrieved passages</h2><p class="muted">${modeName[r.method]} · ${r.hits.length} retained. Scores are ranking signals within this method.</p>`+
      r.hits.map(h=>`<details class="doc"><summary><span>${h.score.toFixed(1)}</span>${esc(h.title)}</summary>
        <p>${esc(h.text)}</p><small>${esc(h.explanation||'BM25 '+h.lexical+' · cosine '+h.dense)}</small>${h.steps?.length?raw(h.steps):''}</details>`).join('')+
      '<h2>Recalled notes</h2>'+(r.recall.map(m=>'<p>'+esc(m.text)+'</p>').join('')||'<p class="muted">No notes used.</p>')
  }
  if(tab==='review')html='<h2>Support check</h2><p class="muted">Word overlap, cited numbers and negation are checked automatically. Verify meaning in the original passages.</p>'+review(r.audit)
  $('report').innerHTML=html+(tab==='sources'?CalderDesigner.receipt(r.evidence):'')
}
function timeline(){document.querySelector('trace-timeline').show(data.trace)}
function knowledge(){
  const i=data.index,g=data.knowledge
  $('index').innerHTML=[['Documents',i.documents],['Latent dimensions',i.dimensions],['HNSW layers',i.layers],['Entities',g.entities],['Relationships',g.relationships]].map(a=>metric(...a)).join('')
  document.querySelector('graph-viewer').show(data.graph)
  $('library').innerHTML=documents(data.docs)
  $('add').disabled=paused()||stored
}
// Keep the search results and graph mounted while switching tabs. A fresh
// snapshot detaches the explorer so a late response cannot overwrite the next one.
let recalled=null
function resetMemory(){
  recalled=null
  $('memorySearch').value=''
  $('memoryDetails').replaceChildren()
}
function bindMemory(){
  const dialog=$('memoDialog')
  $('newMemory').onclick=()=>openMemo()
  $('closeMemo').onclick=()=>dialog.close()
  $('kind').onchange=hint
  $('memo').onreset=()=>{
    updating=null
    $('memoTitle').textContent='New memory'
    $('kind').disabled=false
    $('memoError').hidden=true
    $('memoError').textContent=''
    queueMicrotask(hint)
  }
  $('memo').onsubmit=e=>{
    e.preventDefault()
    perform(async()=>{
      const button=$('memo').querySelector('.primary')
      $('memoError').hidden=true
      $('closeMemo').disabled=button.disabled=true
      try{
        await memo({action:'remember',key:updating,kind:$('kind').value,text:$('note').value,source:$('source').value})
      }catch(error){
        if(!dialog.open)throw error
        $('memoError').hidden=false
        $('memoError').textContent=error.message
      }finally{$('closeMemo').disabled=button.disabled=false}
    })
  }
  function clearRecall(){
    recalled=null
    $('memorySearch').value=''
    renderMemory(data.memory)
    $('memorySearch').focus()
  }
  $('recall').onsubmit=e=>{
    e.preventDefault()
    const q=$('memorySearch').value.trim()
    if(q)perform(()=>memo({action:'recall',query:q}))
    else clearRecall()
  }
  $('memorySearch').oninput=()=>{
    if(!$('memorySearch').value)clearRecall()
    else $('clear').hidden=false
  }
  $('clear').onclick=clearRecall
  dialog.oncancel=e=>{if($('closeMemo').disabled)e.preventDefault()}
  const tabs=all('#memory [role=tab]')
  tabs.forEach((button,index)=>button.onkeydown=e=>{
    const next={ArrowRight:1-index,ArrowLeft:1-index,Home:0,End:1}[e.key]
    if(next==null)return
    e.preventDefault()
    tabs[next].focus()
    tabs[next].click()
  })
}
function memoryView(){
  const explore=pane==='explorer'
  $('memoryNotes').hidden=explore
  const target=$('memoryDetails')
  target.hidden=!explore
  if(!explore){
    renderMemory(recalled?.rows??data.memory)
    return
  }
  if(target.firstElementChild)return
  const host=document.createElement('div')
  target.replaceChildren(host)
  async function consolidated(){
    if(!host.isConnected)return
    // Refresh only the notes, leaving the selected run and its evidence intact.
    const {memory,counts}=await request({action:'preview'})
    if(!host.isConnected)return
    Object.assign(data,{memory,counts})
    const previous=recalled
    if(previous){
      const reply=await request({action:'recall',query:previous.query})
      if(!host.isConnected||recalled!==previous)return
      recalled.rows=reply.memory
    }
    renderMemory(recalled?.rows??memory)
  }
  CalderDesigner.memory(host,project,catalog,consolidated).catch(error=>host.textContent=error.message)
}
function openMemo(m){
  $('memo').reset()
  $('memo').querySelector('.primary').textContent=m?'Save revision':'Save memory'
  $('memo').querySelector('[type=reset]').hidden=!!m
  if(m){
    updating=m.key
    $('kind').value=m.kind
    $('kind').disabled=true
    $('memoTitle').textContent='Revise memory'
    $('note').value=m.text
    $('source').value=m.source
  }
  $('memoDialog').showModal()
}
function renderMemory(rows){
  const kinds={episodic:'Episodic',semantic:'Semantic',procedural:'Procedural'}
  const icons={episodic:'clock',semantic:'record',procedural:'edit'}
  $('counts').innerHTML=Object.entries(kinds).map(([k,label])=>`<span>${label} <b>${data.counts[k]}</b></span>`).join('')
  $('clear').hidden=!recalled&&!$('memorySearch').value
  const empty=recalled?['No matching notes','Try a different search or clear it to see recent notes.']:
    ['No memories yet','Save a note or finish an agent run to record the first episode.']
  $('notes').innerHTML=rows.map((m,i)=>{
    const run=m.source?.match(/^run=([a-f0-9]{24}) method=(\w+)$/)
    const episode=run&&m.kind==='episodic'&&m.text.match(/^(.+?) · (answered|abstained) · (.*)$/s)
    const source=run?`<small title="${esc(m.source)}">${esc(modeName[run[2]]||run[2])} retrieval · Run ${run[1].slice(0,8)}</small>`:
      m.source?`<small>${esc(m.source)}</small>`:''
    return `<div class="entry"><div>
      <small class="row"><span class="row memoType">${svg(icons[m.kind])}${kinds[m.kind]}</span>
        <span>${when(m.created)} · v${m.version}</span>${m.score!=null?chip(pct(m.score)+' match'):''}</small>
      ${episode?`<p class="memoQuestion">${esc(episode[1])}</p><small class="memoSources">${episode[2]==='answered'?'Answered':'Abstained'}${episode[3]?' · '+esc(episode[3]):''}</small>`:`<p>${esc(m.text)}</p>`}
      ${source}</div>
      <div class="row memoActions"><button data-correct="${i}">${svg('write')}Revise</button><button data-retire="${i}">Retire</button></div></div>`
  }).join('')||`<div class="memoEmpty">${svg(recalled?'search':'memory')}<h3>${empty[0]}</h3><p class="muted">${empty[1]}</p></div>`
  all('#notes [data-correct]').forEach(b=>b.onclick=()=>openMemo(rows[+b.dataset.correct]))
  all('#notes [data-retire]').forEach(b=>b.onclick=()=>perform(()=>memo({action:'retire',id:rows[+b.dataset.retire].id})))
}
function hint(){
  $('hint').textContent={
    semantic:'A matching note with a source ID can give that eligible document a small ranking boost. Notes cannot serve as citations.',
    procedural:'Add a search rule such as “For waiver questions use search=lexical”. Matching rules apply in Auto route when recall precedes search.',
    episodic:'Completed investigations record the question and method. Include “again” in a similar question to reuse a recalled method in Auto route.'
  }[$('kind').value]
}
async function memo(body){
  const reply=await request(body)
  if(body.action==='recall'){
    if(body.query!==$('memorySearch').value.trim())return
    recalled={query:body.query,rows:reply.memory}
    renderMemory(recalled.rows)
    return
  }
  Object.assign(data,reply)
  resetMemory()
  if(body.action==='remember'){
    $('memoDialog').close()
    show('memory',{panel:'notes'})
    $('newMemory').focus()
  }else if(current==='memory')memoryView()
}
function historyView(){
  $('compareResults').replaceChildren()
  $('compare').hidden=true
  $('findRun').value=$('runType').value=$('runTotal').textContent=''
  listRuns('history')
}
async function compare(){
  const ids=all('#runs input:checked').map(input=>input.value)
  if(ids.length!==2)throw Error('Select exactly two runs to compare.')
  const snapshots=[]
  for(const parent of ids)snapshots.push(await request({action:'load',parent}))
  $('compareResults').innerHTML='<div class="grid">'+snapshots.map(s=>{
    const r=s.result
    return `<section><h3>${modeName[r.method]} · ${s.id.slice(0,6)}</h3><p>${esc(r.question)}</p><small>Revision ${s.version} · ${fmt(r.duration)} · ${r.events.length} steps</small><p>${esc(r.answer||'Paused')}</p>
      <p>${esc(r.hits.map(h=>h.title).join(' / '))}</p><details><summary>Configuration</summary>${raw(r.config)}</details></section>`
  }).join('')+'</div>'
}
function changeOrder(from,to){
  if(to<0||to>=order.length||from<0||from>=order.length)return
  const next=order.slice()
  next.splice(to,0,next.splice(from,1)[0])
  if(next.findIndex(item=>item.key==='search')>next.findIndex(item=>item.key==='graph')){
    $('formError').textContent='Search must supply the starting documents before graph traversal.';return
  }
  order=next;drawEditor()
}
function drawEditor(){
  $('formError').textContent=''
  $('editorFlow').innerHTML='<div class="locked">'+svg('plan')+' Coordinator · plan</div>'+
    order.map((item,i)=>`<div draggable="true" data-pos="${i}"><input type="checkbox" aria-label="Include ${item.key}" ${item.on?'checked':''} ${item.key==='search'?'disabled':''}>${svg(item.key)}<b>${esc(catalog.roles[item.key][1])}</b>
      <button type="button" data-move="-1" aria-label="Move ${item.key} up" ${i===0?'disabled':''}>↑</button><button type="button" data-move="1" aria-label="Move ${item.key} down" ${i===order.length-1?'disabled':''}>↓</button></div>`).join('')+
    '<div class="locked">'+svg('audit')+' Draft → review → repair or finish</div>'
  all('[data-pos]').forEach((el,i)=>{
    el.querySelector('input').onchange=e=>order[i].on=e.target.checked
    el.querySelectorAll('button').forEach(b=>b.onclick=()=>changeOrder(i,i+Number(b.dataset.move)))
    el.ondragstart=e=>e.dataTransfer.setData('application/x-calder',String(i))
    el.ondragover=e=>e.preventDefault()
    el.ondrop=e=>{e.preventDefault();const src=e.dataTransfer.getData('application/x-calder');if(src!=='')changeOrder(+src,i)}
  })
}
function populate(c,extra){
  order=[...c.order,...catalog.defaults.order.filter(k=>!c.order.includes(k))].map(key=>({key,on:c.order.includes(key)}))
  for(const k of ['limit','minimum','hops'])$(k).value=c[k]
  $('editorSearch').innerHTML=CalderDesigner.evidenceControls(c.evidence,catalog.evidence)
  $('editorModels').innerHTML='<legend>Model assignments</legend>'+models.roleForm(c===catalog.defaults?{coordinator:'',writer:'',reviewer:''}:models.agent().models,false)
  $('supplement').value=extra
  $('supplement').disabled=stored&&!paused()
  $('projectMethod').replaceChildren(...Array.from($('method').options,o=>o.cloneNode(true)))
  $('projectMethod').value=c===catalog.defaults?'auto':$('method').value
  drawEditor()
}
function download(){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data.trace,null,2)],{type:'application/json'}))
  a.download=project+'-'+(data.id||'preview')+'.json'
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)
}
function closeNav(restoreFocus=false){
  const panel=$('navPanel'), toggle=$('navToggle')
  if(panel.hidden)return
  panel.hidden=true
  toggle.setAttribute('aria-expanded','false')
  if(restoreFocus)toggle.focus({preventScroll:true})
}
function bindNavigation(){
  const nav=$('workspaceNav'), toggle=$('navToggle'), panel=$('navPanel'), primary=$('primaryViews')
  const compact=matchMedia('(max-width:900px)')
  function arrange(){
    // Move the existing controls so each route has a single button and a single tab stop.
    const focused=nav.contains(document.activeElement)
    closeNav()
    if(compact.matches){
      nav.parentElement.append(nav)
      panel.prepend(primary)
    }else{
      nav.parentElement.querySelector('.context').before(nav)
      toggle.before(primary)
    }
    toggle.querySelector('span').textContent=compact.matches?'Menu':'More'
    if(focused)toggle.focus({preventScroll:true})
  }
  arrange()
  compact.addEventListener('change',arrange)
  function openNav(){
    panel.hidden=false
    toggle.setAttribute('aria-expanded','true')
  }
  toggle.onclick=()=>panel.hidden?openNav():closeNav()
  nav.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&!panel.hidden){
      event.preventDefault()
      event.stopPropagation()
      closeNav(true)
    }else if(['ArrowDown','ArrowUp'].includes(event.key)&&(event.target===toggle||panel.contains(event.target))){
      event.preventDefault()
      openNav()
      const buttons=all('#navPanel [data-view]:not([hidden])')
      const i=buttons.indexOf(event.target)
      const next=event.key==='ArrowDown'?i+1:i<0?-1:i-1
      buttons.at(next%buttons.length).focus()
    }
  })
  function dismiss(event){
    if(!panel.hidden&&!toggle.contains(event.target)&&!panel.contains(event.target))closeNav()
  }
  document.addEventListener('pointerdown',dismiss)
  document.addEventListener('focusin',dismiss)
  document.querySelector('.brand').onclick=e=>{e.preventDefault();show('overview')}
  all('[data-view]').forEach(b=>b.onclick=()=>{
    const view=Object.hasOwn(sections,b.dataset.view)?sections[b.dataset.view]:b.dataset.view
    const panel=view==='run'&&!CalderTargets.current(catalog,project)?playSurface.get(project):''
    if(view==='evaluate'&&chainSurface()==='play')return openSurface('evaluate',{chainConfig:chain.settings(project)})
    show(view,{panel:panel||''})
  })
  all('[data-route]').forEach(b=>b.onclick=()=>show(b.dataset.route,{panel:b.dataset.pane||''}))
}
function bind(){
  document.addEventListener('calder-editing-version',e=>{
    if(current!=='designer'||pane!==e.detail.panel)return
    linkedTarget=e.detail.id
    linkedRun=''
    address()
  })
  document.addEventListener('calder-target',e=>{
    if(current!=='designer'||busy)return
    const {view,id}=e.detail
    CalderTargets.choose(catalog,project,id)
    if(view==='run'&&(stored||paused()))perform(()=>load(project))
    else show(view)
  })
  $('agentTarget').onchange=e=>{
    const choice=e.target.value
    CalderTargets.choose(catalog,project,choice==='@chain'?'':choice)
    if(choice==='@chain')openSurface('play')
    else if(stored||paused())perform(()=>load(project,null,'run',{panel:'agents'}))
    else if(pane==='chain')show('run',{panel:'agents'})
    else renderTarget()
  }
  $('targetDesigner').onclick=()=>{
    if(pane==='chain')return openSurface('build')
    const targetId=$('agentTarget').value
    const item=launchState?.targets.find(t=>t.id===targetId)
    show('designer',{panel:({agent:'agents',flow:'teams',designer:'graph'})[item?.kind]||'project',targetId})
  }
  $('targetEvaluate').onclick=()=>{
    if(pane==='chain')return openSurface('evaluate',{chainConfig:chain.settings(project)})
    const id=$('agentTarget').value
    CalderTargets.choose(catalog,project,id)
    show('evaluate',id?{}:{projectConfig:{...config,mode:$('method').value}})
  }
  bindMemory()
  all('.caTabs button').forEach(b=>b.onclick=()=>show(current,{panel:b.dataset.panel}))
  $('askRollout').onclick=()=>show('designer',{source:'rollout'})
  $('project').onchange=e=>perform(()=>load(e.target.value,null,current,{panel:pane}))
  $('history').onclick=()=>show('history')
  $('journal').onclick=()=>traceSource==='chain'?chain.historyPanel():show('history')
  $('exportTrace').onclick=()=>chain.download()
  $('inspectAgent').onclick=()=>show('chain',{team:true,focus:String(selected+1)})
  $('fromChain').onclick=()=>show('chain',{team:false,chain:true})
  $('fromTeam').onclick=()=>show('chain',{team:true})
  bindNavigation()
  all('[data-right]').forEach(b=>b.onclick=()=>{tab=b.dataset.right;report()})
  $('board').onclick=e=>{
    const el=e.target.closest('[data-index]');if(!el||el.disabled)return
    selected=Number(el.dataset.index)
    all('#board button').forEach(b=>b.setAttribute('aria-pressed',b===el))
    drawStep()
  }
  $('report').onclick=e=>{
    const ref=e.target.closest('[data-ref]');if(!ref)return
    const target=all('#report details')[Number(ref.dataset.ref)-1]
    target.open=true;target.scrollIntoView({block:'nearest'})
  }
  $('export').onclick=download
  $('timing').ontoggle=()=>{if($('timing').open)timeline()}
  $('add').onclick=()=>{show('designer',{panel:'project'});$('supplement').focus()}
  $('restore').onclick=()=>populate(catalog.defaults,stored?supplement:'')
  $('settings').onsubmit=e=>{
    e.preventDefault()
    const next={order:order.filter(o=>o.on).map(o=>o.key),mode:$('projectMethod').value}
    if(next.mode==='graph'&&!next.order.includes('graph')){$('formError').textContent='Enable graph traversal for GraphRAG.';return}
    for(const k of ['limit','minimum','hops'])next[k]=Number($(k).value)
    next.evidence=CalderDesigner.readControls($('editorSearch'))
    models.save(models.read($('editorModels')))
    config=next;supplement=$('supplement').value
    projectDrafts.set(project,{config:structuredClone(config),supplement})
    $('method').value=config.mode
    CalderTargets.choose(catalog,project,'')
    const evaluate=e.submitter?.value==='evaluate'
    playSurface.set(project,'agents')
    const view=evaluate?'evaluate':'run'
    const options=evaluate?{projectConfig:config}:{panel:'agents'}
    if(paused())perform(()=>load(project,null,view,options))
    else show(view,options)
  }
  $('ask').onsubmit=e=>{e.preventDefault();perform(()=>execute())}
  $('step').onclick=()=>perform(()=>execute(true))
  $('compare').onclick=()=>perform(compare)
  $('claim').oninput=()=>$('checks').replaceChildren()
  matchMedia('(max-width:560px)').addEventListener('change',board)
  hint()
}
const [initialView,initialPanel]=decodeRoute(url.get('view'),url.get('panel'))
perform(async()=>{
  catalog=await request()
  document.querySelector('[data-view=rollout]').hidden=!catalog.rollout
  if(catalog.rollout){
    const css=document.createElement('link')
    css.rel='stylesheet';css.href='/lab/rollout.css';document.head.append(css)
  }
  const projects=Object.keys(catalog.projects)
  if(!projects.length)throw Error('No projects are assigned to this account.')
  for(const key of projects)$('project').add(new Option(catalog.projects[key].name,key))
  const key=url.get(legacy?'product':'project')
  const target=projects.includes(key)?key:projects.includes('revenueguard')?'revenueguard':projects[0]
  const view=legacy?'chain':Object.hasOwn(views,initialView)&&(catalog.rollout||initialView!=='rollout')?initialView:'overview'
  models=CalderModels.create(catalog.profiles,catalog.storage)
  mountChain()
  bind()
  try{await load(target,legacy?null:url.get('run'),view)}
  catch(error){
    if(!url.get('run'))throw error
    await load(target,null,view)
    throw Error('This saved run is unavailable in this browser. Showing the current case.')
  }
})
