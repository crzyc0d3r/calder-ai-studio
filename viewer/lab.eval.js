'use strict'
// The workbench owns the current investigation. Evaluations have their own immutable snapshots.
const EvalLab=(()=>{
  let workspace, suite, source, index, report, mode, panel, focus, selected, waiting=false
  let family='Retrieval', group='all', filter='all', paired, baseline, candidate, options, labeler='', reviewer=''
  const metricNames={completed:'Task completion',recall:'Recall',precision:'Precision',mrr:'MRR',abstention:'Abstention',
    faithfulness:'Faithfulness',relevance:'Relevance',completeness:'Completeness',hallucination:'Contradictions',
    unsupported:'Unsupported answer',false_answer:'False answer',reference_conflict:'Reference conflict',
    planning:'Plan checks',tools:'Tool coverage',retries:'Retries',p95:'p95 latency',usd_per_pass:'API cost per pass'}
  const format=(k,v)=>v==null?'—':k==='usd_per_pass'?(v===0?'$0':v<.000001?'&lt;$0.000001':'$'+Number(v.toFixed(6))):k==='p95'?fmt(v):k==='retries'?String(v):pct(v)
  const labels={direct:'Direct',paraphrase:'Paraphrase','multi-hop':'Multi-hop',ambiguous:'Ambiguous',
    adversarial:'Adversarial',missing:'Missing evidence',custom:'Custom',cloze:'Fill in the blank'}
  const metricsByFamily={
    Retrieval:['recall','precision','mrr','abstention'],
    Answers:['faithfulness','relevance','completeness','hallucination'],
    'Hallucination checks':['false_answer','unsupported','reference_conflict','hallucination'],
    'Agent behavior':['planning','tools','retries','p95','usd_per_pass']
  }
  const title=k=>esc(Object.hasOwn(labels,k)?labels[k]:k)
  function recordedModel(row){
    const p=CalderModels.resolveProfile(catalog.profiles,row.profile)
    return p&&p.model===row.model?modelName(p):[row.model,row.profile].filter(Boolean).join(' · ')
  }
  function methodLabel(m,run=report){
    if(!m.startsWith('writer@'))return kindLabel[m]||(m==='chain'?'Ask chain':modeName[m]||m)
    const id=m.slice(7),row=run?.usage?.by_role?.find(item=>item.profile===id)
    return 'Writer · '+(row?recordedModel(row):CalderDesigner.modelName(catalog.profiles,id))
  }
  const method=(m,run)=>esc(methodLabel(m,run))
  const one=(val,name,checked)=>`<option value="${esc(val)}" ${checked?'selected':''}>${esc(name)}</option>`
  const action=(id,name,klass='line',extra='')=>`<button type="button" class="${klass}" data-ev="${id}" ${extra}>${name}</button>`
  const opts=(choices,value)=>choices.map(([v,l])=>one(v,l,v===value)).join('')
  const range=r=>r?r.map(pct).join(' – '):'—'
  const tabs={cases:'Test cases',results:'Results',history:'Experiments',claims:'Claim checker'}
  const versions=()=>index.suites.map(s=>one(s.id,s.name+' · v'+s.version+' · '+when(s.created),s.id===suite.id)).join('')
  const stamp=()=>suite.version?'Version '+suite.version:'Unsaved draft'
  const currentResult=()=>report?.methods.find(m=>m.mode===mode)
  const rowById=id=>suite.cases.find(r=>r.id===id)
  const scopeName=s=>s==='reviewed'?'Reviewed labels':'Draft preview'
  const score=(v,warn=false)=>v==null?'—':`<span class="ev-score ${warn?'ev-negative':''}" style="--ev-width:${pct(v)}">${pct(v)}</span>`
  const escDoc=d=>`<details class="ev-proof"><summary>${esc(d.title)} <small>${esc(d.id)}</small></summary><p>${esc(d.text)}</p></details>`
  function proofs(ids){
    const docs=suite.snapshot.docs
    return ids.map(id=>id==='case:live'?escDoc({id,title:'Case facts',text:suite.snapshot.facts}):escDoc(docs.find(d=>d.id===id))).join('')
  }
  async function api(action,params={}){
    const response=await fetch('/lab/api/evaluate',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({project:workspace,action:'eval_'+action,...params,profile_revision:catalog.profile_revision})})
    const body=await response.json()
    if(!response.ok)throw Error(body.detail||'Evaluation failed.')
    return body
  }
  async function task(work,message='Loading evaluation…'){
    if(waiting)return
    waiting=true
    $('evalError').textContent=''
    if($('evDialogError'))$('evDialogError').textContent=''
    $('evalDesk').inert=true
    $('claimPanel').inert=true
    $('project').disabled=true
    $('evalDialog').querySelectorAll('button[type=submit]').forEach(b=>b.disabled=true)
    const status=$('evProgress')
    if(status)status.textContent=message
    const original=workspace
    try{await work()}
    catch(e){
      const box=$('evalDialog').open?$('evDialogError'):$('evalError')
      box.textContent=e.message
      box.scrollIntoView({block:'nearest'})
    }finally{
      $('evalDialog').querySelectorAll('button[type=submit]').forEach(b=>b.disabled=false)
      if(status)status.textContent=''
      waiting=false
      $('evalDesk').inert=false
      $('claimPanel').inert=false
      $('project').disabled=busy
      if(current==='evaluate'&&original!==project)open()
    }
  }
  function resetView(nextSuite){
    suite=nextSuite
    report=null;mode=null;selected=0;focus=0;panel='cases';group='all';filter='all';paired=null
    // Switching the test data should not discard a workflow brought over from Builder.
    const scope=suite.reviewed?'reviewed':'draft'
    options=options?.builder?{...options,scope,offset:0,count:null}:{scope,limit:3,minimum:0,hops:2,
      modes:['lexical','dense','hybrid','graph'],useOrder:false}
  }
  function fromBuilder({chainConfig,projectConfig}){
    if(!chainConfig&&!projectConfig)return
    CalderTargets.choose(catalog,workspace,'')
    Object.assign(selection(),{target:'',inference:'@project'})
    try{sessionStorage.removeItem(inferenceKey())}catch{}
    options.alternatives=[]
    if(chainConfig){
      // The draft's local note must never enter the frozen suite or its export.
      const draft=structuredClone(chainConfig)
      const excludedNote=!!draft.note?.trim()
      draft.note=''
      Object.assign(options,{chain:true,builder:{draft,excludedNote},useOrder:false})
    }else{
      const {mode,limit,minimum,hops,order,evidence}=structuredClone(projectConfig)
      const modes=mode==='auto'?options.modes.filter(m=>m!=='graph'||order.includes('graph')):[mode]
      Object.assign(options,{modes:modes.length?modes:['auto'],limit,minimum,hops,evidence,
        useOrder:true,builder:{order},chain:false})
    }
    panel='cases'
  }
  async function open(handoff={}){
    if(waiting)return
    if(workspace===project&&suite){
      await task(async()=>{
        index=await api('index')
        syncChoice()
        if(handoff.reportId)return loadReport(handoff.reportId)
        fromBuilder(handoff)
        render()
      })
      return
    }
    workspace=project
    suite=null;report=null;source=null;index=null;options=null;labeler='';reviewer=''
    $('claimPanel').hidden=true
    $('evalDesk').innerHTML=''
    await task(async()=>{
      index=await api('index')
      syncChoice()
      if(handoff.reportId)return loadReport(handoff.reportId)
      if(index.suites.length){
        await loadSuite(index.suites[0].id)
      }else{
        source={name:catalog.projects[workspace].name+' evaluation',include:true,full:!data.id,parent:data.id,
          question:result().question,supplement:data.supplement,seed:0,count:20}
        resetView(await api('prepare',{source}))
      }
      fromBuilder(handoff)
      render()
    })
    if(!suite)$('evalDesk').innerHTML=action('retry','Reload evaluation')
  }
  async function loadSuite(id){
    const next=await api('open',{suite:id})
    source=null
    resetView(next)
    const recent=index.runs.find(r=>r.suite===id)
    if(recent){
      await loadReport(recent.id)
      if(!report.target&&!options.builder){
        const saved=report.methods[0].config
        const methods=report.modes.filter(m=>Object.hasOwn(modeName,m))
        if(methods.length)options.modes=methods
        options.limit=report.limit
        options.minimum=saved.minimum
        options.hops=saved.hops
      }
      options.offset=options.scope===report.scope?report.offset||0:0
      options.count=options.scope===report.scope&&report.questions<report.available?report.questions:null
      render()
    }
    else render()
  }
  async function save(cases=suite.cases,changes={}){
    const keepRange=cases===suite.cases&&!Object.keys(changes).length
    const out=await api('save',{base:suite.id,source,fingerprint:suite.fingerprint,
        name:suite.name,cases,...changes})
    suite=out;source=null;report=null;paired=null
    index=await api('index')
    group='all';filter='all';panel='cases'
    selected=Math.max(0,Math.min(selected,suite.cases.length-1))
    // A first run auto-saves its suite. Keep its range for the next run too.
    if(!keepRange){
      options.scope=suite.reviewed?'reviewed':'draft'
      options.offset=0
      options.count=null
    }
    render()
  }
  const choices=new Map()
  const selection=()=>choices.get(workspace)
  const target=()=>index.targets.find(t=>t.id===selection().target)
  const targetLabel=t=>CalderTargets.label(t)
  const kindLabel=CalderTargets.labels
  const profiles=ids=>[...new Set(ids.filter(Boolean).map(id=>CalderModels.resolveProfile(catalog.profiles,id)).filter(Boolean))]
  const modelName=p=>CalderModels.profileName(p)
  const modelSettings=p=>CalderModels.profileChoice(p)
  const agentModel=()=>{
    const id=selection().inference
    if(id==='@offline')return {model:false}
    if(id==='@project')return models.agent()
    return CalderModels.agentSettings({coordinator:id,writer:id,reviewer:id})
  }
  function chainWriter(){
    const explicit=selection().inference
    return explicit==='@project'?models.chain().profile:explicit==='@offline'?'':explicit
  }
  const agentOrder=()=>options.builder?.order||config.order
  const evidenceForRun=value=>selection().inference==='@offline'?
    {...value,hyde:false,neural:false,cross_encoder:false}:value
  const chainSummary=c=>method(c.mode)+' · Top '+esc(c.limit)+' · Up to '+Math.min(c.limit,c.passages)+' passage'+(Math.min(c.limit,c.passages)===1?'':'s')
  const writerName=id=>profiles([id]).map(modelName)[0]||'Offline'
  function plan(){
    const saved=target(),agent=agentModel()
    const {scope,limit,minimum,hops,modes,useOrder}=options
    const chain=!saved&&options.chain
    const profile=chain?chainWriter():''
    const alternatives=!saved&&agent.model?(options.alternatives||[]):[]
    const ids=saved?saved.profiles:[...Object.values(agent.models||{}),...alternatives,profile]
    const assigned=profiles(ids)
    const active=Boolean(saved?assigned.length:agent.model||profile)
    const runs=saved?[saved.kind]:[...modes,...(chain?['chain']:[]),...alternatives.map(id=>'writer@'+id)]
    const available=scope==='draft'?suite.cases.length-suite.reviewed:suite.reviewed
    const count=Math.max(0,Math.min(available-(options.offset||0),options.count||available))
    const evidence=evidenceForRun(options.evidence||catalog.defaults.evidence)
    const settings={limit,minimum,hops,...agent,evidence}
    if(useOrder)settings.order=agentOrder()
    const request={scope,offset:options.offset||0,count:options.count||undefined}
    if(saved)request.target=saved.id
    else Object.assign(request,{modes,config:settings,chain:!!chain,chain_profile:profile,compare_models:alternatives})
    const draft=options.builder?.draft
    if(chain&&draft)request.chain_config={...draft,evidence:evidenceForRun(draft.evidence),model:!!profile,profile}
    const reason=selection().target&&!saved?'This saved target is unavailable. Choose another agent or team.':
      saved?.reason||(!count?'Choose a valid question range in Configure.':'')
    return {saved,active,runs,assigned,request,count,reason}
  }
  function nextRun(p){
    const {saved,assigned,runs,active,count}=p
    const draft=p.request.chain_config
    const neural=!saved&&[p.request.config.evidence,draft?.evidence].some(e=>e?.neural||e?.hyde||e?.cross_encoder)
    const agentProfiles=p.request.chain?profiles([...Object.values(p.request.config.models||{}),...p.request.compare_models]):assigned
    const agentNames=agentProfiles.map(modelName).join(', ')
    const engine=!active?(neural?'Retrieval models · Offline answers':'Offline · No LLM'):
      p.request.chain?(agentNames?'Agents · '+agentNames:'Offline agents'):agentNames
    const total=count*runs.length
    const desc=saved?kindLabel[saved.kind]:runs.length+' method'+(runs.length===1?'':'s')
    const chain=p.request.chain?(draft?'Builder chain · '+chainSummary(draft)+' · ':'')+
      'Chain writer · '+esc(writerName(p.request.chain_profile))+(draft&&options.builder.excludedNote?' · Trial note excluded':''):''
    const order=!saved&&options.builder?.order&&options.useOrder?' · Builder order':''
    return `<div class="ev-next"><span>${esc(engine)}</span>${chain?`<small>${chain}</small>`:''}<small>${count} question${count===1?'':'s'} · ${desc}${runs.length>1?' · '+total+' checks':''}${order}</small></div>`
  }
  function selectors(p){
    const {saved}=p
    const {inference}=selection()
    const targets=Object.keys(kindLabel).map(k=>{
      const entries=index.targets.filter(t=>t.kind===k)
      return entries.length?`<optgroup label="${kindLabel[k]}">${entries.map(t=>one(t.id,targetLabel(t),saved?.id===t.id)).join('')}</optgroup>`:''
    }).join('')
    return `<div class="ev-pickers">
      <label>Agent or team<select id="evTarget">
        ${one('','Project agents',!saved)}${targets}
        <optgroup label="Builder"><option value="@agents">Open Agents…</option><option value="@teams">Open Team workflows…</option><option value="@graph">Open Evidence graph…</option></optgroup>
      </select></label>
      <label>Inference<select id="evInference" ${saved?'disabled':''}>
        ${saved?one('@saved',p.active?'Saved models':'Saved offline',true):
          one('@project',models.agent().model||options.chain&&models.chain().profile?'Project models':'Project models (offline)',inference==='@project')+
          one('@offline','Offline',inference==='@offline')+
          (catalog.profiles.length?' <optgroup label="One model for all roles">'+catalog.profiles.map(m=>one(m.id,modelSettings(m),m.id===inference)).join('')+'</optgroup>':'')}
      </select></label></div>`
  }
  function usageText(u){
    if(!u)return 'Usage not recorded'
    const calls=u.calls||0
    return calls+' model call'+(calls===1?'':'s')+(calls?' · '+(u.total==null?'Tokens unreported':u.total.toLocaleString()+' tokens'):'')+
      (u.errors?' · '+u.errors+' failed':'')
  }
  function recorded(r){
    const t=r.target
    const used=[...new Set((r.usage?.by_role||[]).map(recordedModel))].join(', ')
    const engine=used||r.model&&('Assigned '+r.model)||(!r.usage?'Legacy report':'Offline')
    return esc((t?targetLabel(t):'Project agents')+' · '+engine+' · '+usageText(r.usage))
  }
  async function run(){
    const p=plan()
    if(p.reason)throw Error(p.reason)
    const outside=p.assigned.filter(CalderModels.needsConfirmation)
    if(outside.length&&!confirm('Run '+(p.count*p.runs.length)+' checks using '+outside.map(modelName).join(', ')+'? Questions and selected evidence will be sent to these providers. Each check can make multiple paid calls.'))return
    if(!suite.id)await save()
    const body={project:workspace,action:'eval_run',suite:suite.id,...p.request,allow_remote:p.assigned.some(m=>!m.local),profile_revision:catalog.profile_revision}
    const progress=$('evProgress'),stop=$('evStop')
    progress.textContent='Starting '+(p.count*p.runs.length)+' checks…'
    try{
      const out=await CalderModels.stream('/lab/api/evaluate',body,event=>{
        if(event.type==='started'){
          stop.hidden=false
          stop.onclick=async()=>{
            stop.disabled=true
            stop.textContent='Stopping after current check…'
            try{await api('stop',{handle:event.handle})}
            catch(e){$('evalError').textContent=e.message;stop.disabled=false;stop.textContent='Stop'}
          }
        }
        if(event.type==='progress')progress.textContent=event.done+' / '+event.total+' checks · '+methodLabel(event.mode,null)+' · '+event.calls+(event.calls===1?' model call':' model calls')
      })
      index=await api('index')
      displayReport(out)
    }finally{progress.textContent='';stop.hidden=true;stop.disabled=false;stop.textContent='Stop'}
  }
  const inferenceKey=()=>'calder-evaluation-v1-'+(catalog.storage||'')+workspace
  function syncChoice(){
    const id=CalderTargets.current(catalog,workspace)
    const signature=JSON.stringify([models.agent(),models.chain()])
    if(!choices.has(workspace)){
      try{
        const saved=JSON.parse(sessionStorage.getItem(inferenceKey()))
        if(saved?.signature===signature){
          const inference=saved.inference==='@offline'?'@offline':CalderModels.savedProfile(catalog.profiles,saved.inference,saved.model,saved.local)
          if(inference)choices.set(workspace,{target:id,inference,signature})
        }
      }catch{}
    }
    if(!choices.has(workspace)||selection().signature!==signature){
      choices.set(workspace,{target:id,inference:'@project',signature})
      if(options)options.alternatives=[]
    }else selection().target=id
  }
  async function loadReport(id){
    const out=await api('report',{id})
    if(suite?.id!==out.suite){resetView(await api('open',{suite:out.suite}));source=null}
    displayReport(out)
  }
  function displayReport(out){
    report=out;panel='results';paired=null
    const first=out.methods[0]
    mode=first.mode
    filter='all';focus=Math.max(0,first.rows.findIndex(r=>!r.completed))
    // Opening an older preview must not silently select unreviewed cases for the next run.
    options.scope=suite.reviewed?'reviewed':out.scope
    render()
  }
  function download(name,value){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}))
    a.download=workspace+'-'+name+'.json';a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),2000)
  }
  function render(){
    const frozen=suite.snapshot.version
    if(current==='evaluate')$('subtitle').textContent=catalog.projects[workspace].name+' · Test retrieval, answers and agent execution on a saved collection.'
    const stored=suite.id, p=plan()
    const reviewed=suite.reviewed, draft=suite.cases.length-reviewed
    const old=stored&&index.suites.some(s=>s.series===suite.series&&s.version>suite.version)
    const meta=`${frozen==null?'Files only':'Case revision '+frozen} · ${suite.source_count} source${suite.source_count===1?'':'s'} · Seed ${suite.seed}`
    $('evalDesk').innerHTML=`
    <div class="ev-tools row split">
      <div class="row">
        <select id="evVersions" aria-label="Saved suite versions">${!stored?one('',suite.name+' · Draft',true):''}${versions()}</select>
        ${action('new',svg('plus')+'Create suite')}
        ${action('stress','Stress tests')}
        ${action('reviewed','Reviewed dataset')}
        ${!stored?action('save','Save version','line'):action('copy','Save a copy')}
        ${action('export','Export suite','ev-text')}
      </div>

    </div>
    <section class="ev-head">
      <div class="ev-intro">
        <div class="row"><span class="ev-version">${stamp()}</span><span>${meta}</span>${suite.origin?`<span>${esc(suite.origin)}</span>`:''}</div>
        <h2>${esc(suite.name)}</h2>
        <div class="ev-composition">${distribution()}</div>
      </div>
      <div class="ev-settings">
        ${selectors(p)}
        <div class="row">
          <select id="evScope" aria-label="Label group">
            <option value="draft" ${!draft?'disabled':''} ${options.scope==='draft'?'selected':''}>Draft labels (${draft})</option>
            <option value="reviewed" ${!reviewed?'disabled':''} ${options.scope==='reviewed'?'selected':''}>Reviewed labels (${reviewed})</option>
          </select>
          <label ${p.saved?'hidden':''}>${p.request.chain_config?'Agent top':'Top'} <select id="evK" aria-label="Retrieval cutoff">${[1,2,3,4,5,6].map(n=>one(n,n,n===options.limit)).join('')}</select></label>
          ${action('settings',svg('edit')+'Configure','ev-config')}
        </div>
        <div class="row">
          ${nextRun(p)}
          ${action('run',svg('run')+(options.scope==='reviewed'?'Run evaluation':stored?'Preview draft':'Save &amp; preview'),'ev-launch',suite.cases.length&&!p.reason?'':'disabled')}
        </div>
        ${p.reason?`<span class="ev-block">${esc(p.reason)}</span>`:''}
      </div>
    </section>
    <div class="ev-nav">${Object.entries(tabs).map(([id,l])=>action('pane',l+(id==='history'?' ('+index.runs.length+')':''),'ev-tab',`data-val="${id}" aria-pressed="${id===panel}"`)).join('')}</div>
    ${old&&panel==='cases'?'<p class="ev-note">This is an earlier version. Save a copy to edit or review it.</p>':''}
    <div id="evArea"></div>`
    $('claimPanel').hidden=panel!=='claims'
    $('evVersions').onchange=e=>task(()=>loadSuite(e.target.value))
    $('evTarget').onchange=e=>{
      const id=e.target.value
      if(id.startsWith('@')){show('designer',{panel:id.slice(1)});return}
      selection().target=id
      CalderTargets.choose(catalog,workspace,id)
      render()
      $('evTarget').focus()
    }
    $('evInference').onchange=e=>{
      selection().inference=e.target.value
      const selected=catalog.profiles.find(m=>m.id===e.target.value)
      try{sessionStorage.setItem(inferenceKey(),JSON.stringify({...selection(),model:selected?.model,local:selected?.local}))}catch{}
      options.alternatives=[]
      if(e.target.value==='@offline')options.evidence={...options.evidence,hyde:false,neural:false,cross_encoder:false}
      render()
      $('evInference').focus()
    }
    $('evScope').onchange=e=>{options.scope=e.target.value;options.offset=0;render();$('evScope').focus()}
    $('evK').onchange=e=>{options.limit=Number(e.target.value);showPending()}
    if(panel==='cases')casesView()
    if(panel==='results')resultsView()
    if(panel==='history')historyPanel()
    if(panel==='claims')claimView()
  }
  function showPending(){
    if(panel==='results')resultsView()
  }
  function distribution(){
    const colors=['#a7efc2','#94beff','#ffbe82','#c1aafb','#f6de7e','#79dcd9','#efabbd']
    const counts=new Map()
    suite.cases.forEach(c=>counts.set(c.kind,(counts.get(c.kind)||0)+1))
    return `<div class="ev-ribbon">${[...counts].map(([,n],i)=>`<i style="flex:${n};background:${colors[i%7]}"></i>`).join('')}</div>
      <div class="row ev-legend"><b>${suite.cases.length} cases</b>${[...counts].map(([k,n],i)=>`<span><i style="background:${colors[i%7]}"></i>${title(k)} ${n}</span>`).join('')}</div>`
  }
  const checks=c=>suite.review_notes?.[c.id]||[]
  const reviewHints=c=>checks(c).length?`<ul class="ev-note">${checks(c).map(v=>`<li>${esc(v)}</li>`).join('')}</ul>`:''
  function casesView(){
    const flagged=suite.cases.filter(c=>checks(c).length).length
    const groups=[['all','All cases'],['flagged','Check first ('+flagged+')'],['draft','Draft labels'],['reviewed','Reviewed labels'],...Array.from(new Set(suite.cases.map(c=>c.kind)),k=>['kind:'+k,Object.hasOwn(labels,k)?labels[k]:k])]
    const matches=c=>group==='all'||(group==='flagged'&&checks(c).length)||(group==='reviewed'&&c.review)||(group==='draft'&&!c.review)||group==='kind:'+c.kind
    if(!suite.cases[selected]||!matches(suite.cases[selected]))selected=suite.cases.findIndex(matches)
    const item=suite.cases[selected]
    $('evArea').innerHTML=`<div class="row split ev-subhead"><p class="muted">${suite.cases.some(c=>c.review?.external)?'External reviews are declared by the importer. Reviewer identities are unverified.':'Only reviewed labels count toward an evaluation. Preview drafts separately or use Check first to inspect flagged cases.'}</p>
      <div class="row">${action('import','Import labels')}${action('addcase',svg('plus')+'Add case','primary')}</div></div>
      <div class="ev-columns">
        <div class="panel ev-pane"><div class="ev-bar row split"><h2>Questions</h2><select id="evGroup" aria-label="Filter test cases">${opts(groups,group)}</select></div>
        <div class="ev-list" id="evList">${suite.cases.map((row,i)=>matches(row)?`<button data-ev="pick" data-val="${i}" aria-pressed="${selected===i}">
          <span class="ev-index">${String(i+1).padStart(2,'0')}</span><span>${esc(row.question)}
          <small>${title(row.kind)} · ${row.expected.length?row.expected.length+' expected':'Abstain'} · ${row.review?'Reviewed':checks(row).length?'Check first':'Draft'}</small></span></button>`:'').join('')||'<p class="space">No matching cases.</p>'}</div></div>
        <div class="panel ev-pane" id="evInspect">${item?caseView(item):'<p class="space">Select another category or add a question.</p>'}</div>
      </div>`
    $('evGroup').onchange=e=>{group=e.target.value;casesView()}
  }
  function caseView(c){
    return `<div class="ev-bar row split"><h2>Label review</h2><div class="row">
      ${action('editcase',svg('edit')+'Edit label')}${action('remove','Remove','ev-text',suite.cases.length<2?'disabled':'')}</div></div>
      <div class="space ev-body"><div class="row split">${chip(c.review?'Reviewed':'Draft',!c.review)}<small>${title(c.kind)} · By ${esc(c.author)}</small></div>
      <h3>${esc(c.question)}</h3>${reviewHints(c)}
      <small>Expected sources</small>${c.expected.length?proofs(c.expected):'<p>None. The agent should abstain.</p>'}
      ${c.expected.length?`<small>Reference answer</small><p class="ev-ref">${esc(c.reference||'No reference supplied. Completeness uses expected citations only.')}</p>`:''}
      ${c.rationale?`<small>Label rationale</small><p>${esc(c.rationale)}</p>`:''}
      <small>Required steps</small><p>${c.required_tools.map(k=>esc(catalog.roles[k][1])).join(' · ')||'Inferred from the workflow'}</p>
      <details class="ev-corpus"><summary>Inspect all ${suite.source_count} sources</summary>${suite.snapshot.docs.map(escDoc).join('')}</details>
      <div class="row split ev-bottom">${c.review?`<small>Approved by ${esc(c.review.reviewer)} · ${when(c.review.at)}</small>`:action('approve','Review &amp; approve','primary')}
      ${action('next','Next case →','ev-text')}</div></div>`
  }
  function changedChain(request,prior){
    const draft=request.chain_config
    if((prior?.profile||'')!==request.chain_profile||!!report.builder_chain!==!!draft)return true
    if(!draft)return false
    return !prior||Object.keys(draft).some(key=>key==='evidence'?
      Object.entries(draft.evidence).some(([k,v])=>v!==prior.evidence?.[k]):
      JSON.stringify(draft[key])!==JSON.stringify(prior[key]))
  }
  function resultsView(){
    if(!report){$('evArea').innerHTML='<div class="panel space"><h2>No results for this version</h2><p class="muted">Run an evaluation to compare methods and inspect each answer.</p></div>';return}
    const draft=report.scope==='draft'
    const selectedRun=currentResult(),s=selectedRun.summary
    const p=plan(), prior=report.methods[0].config,priorChain=report.methods.find(m=>m.mode==='chain')?.config
    const changedModels=report.methods.some(m=>m.model_settings?.some(old=>{
      const now=CalderModels.resolveProfile(catalog.profiles,old.id)
      return !now||now.model!==old.model||now.provider!==old.provider||now.local!==old.local||
        now.reasoning_default!==old.reasoning_default||Object.entries(old.policy||{}).some(([k,v])=>now.policy?.[k]!==v)
    }))
    const pending=changedModels||options.scope!==report.scope||(options.offset||0)!==(report.offset||0)||
      p.count!==report.questions||p.runs.join()!==report.modes.join()||p.saved?.id!==report.target?.id||
      (!p.saved&&(options.limit!==report.limit||prior.minimum!==options.minimum||prior.hops!==options.hops||
      !!prior.model!==p.request.config.model||changedChain(p.request,priorChain)||
      ['coordinator','writer','reviewer'].some(role=>prior.model&&prior.models?.[role]!==p.request.config.models?.[role])||
      prior.order?.join()!==(options.useOrder?agentOrder():catalog.defaults.order).join()||
      Object.entries(p.request.config.evidence).some(([k,v])=>v!==prior.evidence?.[k])))
    const methods=report.methods
    const metrics=metricsByFamily[family]
    const counts=Object.keys(s.failures)
    const filters=[['all','All outcomes'],['failed',draft?'Draft differences':'Failed cases'],['Passed',draft?'Draft matches':'Passed cases'],...counts.map(k=>[k,k+' ('+s.failures[k]+')'])]
    const match=r=>filter==='all'||filter==='failed'&&!r.completed||r.stage===filter
    if(!selectedRun.rows[focus]||!match(selectedRun.rows[focus]))focus=selectedRun.rows.findIndex(match)
    const detail=selectedRun.rows[focus]
    $('evArea').innerHTML=`<div class="row split ev-subhead"><div><h2>${scopeName(report.scope)}${report.target?'':report.builder_chain?' · Agent top '+report.limit:' · Top '+report.limit} · ${report.questions} question${report.questions===1?'':'s'}</h2>
      <div class="ev-record">${recorded(report)}</div>
      <small>${when(report.created)} · ${report.scope==='draft'?'Exploratory results with unverified labels':'Individually reviewed labels'}${report.usage?.calls?' · '+CalderModels.usageLine(report.usage).split(' · ').pop():''}</small></div>
      ${action('exportRun',svg('export')+'Export report')}</div>
      ${report.status==='stopped'?`<p class="ev-note">Stopped after ${report.execution.total} of ${report.planned} checks. Only completed checks are scored.</p>`:''}
      ${report.execution?.failed?`<p class="ev-note">${report.execution.failed} execution errors. See failed cases for details.</p>`:''}
      ${report.execution?.no_calls&&report.usage?.calls?`<p class="ev-note">${report.execution.with_calls} of ${report.execution.total} checks called a language model. The other checks recorded no model call.</p>`:''}
      ${report.model&&report.usage?.calls===0?'<p class="ev-note">No model calls were made. Check the evidence and trace before interpreting this score.</p>':''}
      ${report.questions<report.available?`<p class="ev-note">Subset · ${report.questions===1?'question '+(report.offset+1):'questions '+(report.offset+1)+'–'+(report.offset+report.questions)} of ${report.available} in this label group.</p>`:''}
      ${pending?'<p class="ev-note">Settings changed. The report below uses the previous configuration. Run again to apply your changes.</p>':''}
      ${selectedRun.model_settings?.length?`<details><summary>Model settings for this method${selectedRun.config.reasoning?' · '+esc(selectedRun.config.reasoning.strategy):''}</summary>
        <ul>${selectedRun.model_settings.map(p=>`<li>${esc(CalderModels.profileChoice(p))}</li>`).join('')}</ul></details>`:''}
      <div class="panel ev-pane">
        <div class="ev-methods">${methods.map(m=>`<button data-ev="mode" data-val="${m.mode}" aria-pressed="${mode===m.mode}">
          <div class="row split"><b>${method(m.mode)}</b><small>${m.summary.passed}/${m.summary.total} ${draft?'matched':'passed'}</small></div>
          ${m.mode==='chain'&&report.builder_chain?`<small>Builder · ${chainSummary(m.config)}</small>`:''}
          <div class="ev-rate"><strong>${pct(m.summary.completed)}</strong> ${draft?'draft agreement':'task completion'}</div>
          <div class="ev-band"><i style="width:${pct(m.summary.completed)}"></i></div>
          <small>${usageText(m.usage)}</small><small>95% interval · ${range(m.summary.interval)}</small></button>`).join('')}</div>
        <div class="ev-families row">${Object.keys(metricsByFamily).map(k=>action('family',k,'ev-family',`data-val="${k}" aria-pressed="${family===k}"`)).join('')}<small>${{Retrieval:'Ranking and abstention',Answers:'Claim support and reference coverage','Hallucination checks':'Answer error rates · lower is better','Agent behavior':'Execution and response time'}[family]}</small></div>
        <div class="ev-table"><table><thead><tr><th>Method</th>${metrics.map(k=>`<th>${metricNames[k]}</th>`).join('')}</tr></thead>
        <tbody>${methods.map(m=>`<tr class="${m.mode===mode?'active':''}"><th>${action('mode',method(m.mode),'ev-text',`data-val="${m.mode}"`)}</th>${metrics.map(k=>`<td title="${m.summary.samples[k]??report.questions} measured cases">${['p95','retries','usd_per_pass'].includes(k)?format(k,m.summary[k]):score(m.summary[k],family==='Hallucination checks'||k==='hallucination')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
        ${s.slices?.length?`<details class="ev-key" ${family==='Hallucination checks'?'open':''}><summary>${method(mode)} by test category</summary>
          <p>False answers measure replies when abstention was expected. Unsupported answers contain a claim without sufficient cited evidence. Reference conflicts compare answers to the supplied key. Lower is better on all three. These checks can miss errors.</p>
          <div class="ev-table"><table><thead><tr><th>Category</th><th>${draft?'Matched':'Passed'}</th><th>False answer</th><th>Unsupported</th><th>Reference conflict</th></tr></thead>
          <tbody>${s.slices.map(r=>`<tr><th>${title(r.kind)}</th><td>${r.passed}/${r.total}</td>${[r.false_answer,r.unsupported,r.reference_conflict].map(x=>`<td>${x==null?'—':pct(x)}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`:''}
        <details class="ev-key"><summary>How scoring works · ${s.samples.recall} positive and ${s.samples.abstention} negative cases</summary>
        <p>API cost per pass divides total chat charges, including failed questions, by passes. A dash means pricing or results are missing, or no questions passed. Local compute is excluded.</p>
        <p>Precision divides relevant hits by the cutoff. Recall measures the expected sources found. MRR rewards earlier correct results. Abstention measures how often the system withheld an answer on negative cases, even if search found related passages.</p>
        <p>Faithfulness checks claim support. Relevance measures overlap with the question or reference. Completeness checks required citations and reference coverage. Contradictions flag possible hallucinations in comparable claims. Lower is better for that column. A dash means no applicable measurement. Hover over a score to see its sample count.</p>
        <p>Completion requires the expected citations, a supported answer with relevant content, at least 80% reference coverage when a reference is present, and a valid workflow with required tools. Negative cases require abstention. The rules can miss errors or flag valid paraphrases.</p>
        <p>Intervals use the Wilson method. Related synthetic cases can make the estimates overly confident. The p95 covers agent execution including retrieval and writing, excluding indexing and evaluation. Experiments use no personal memory.</p>
        ${raw(selectedRun.config)}</details>
      </div>
      <div class="ev-subhead row split"><h2>${method(mode)} · ${s.total-s.passed} ${draft?'draft differences out':'failed'} of ${s.total}</h2><select id="evFilter" aria-label="Filter by outcome">${opts(filters,filter)}</select></div>
      <div class="ev-columns">
        <div class="panel ev-list" id="evList">${selectedRun.rows.map((r,i)=>!match(r)?'':`<button data-ev="row" data-val="${i}" aria-pressed="${i===focus}">
        <span class="ev-index ${r.completed?'good':'failed'}">${r.completed?'✓':'×'}</span><span>${esc(r.question)}<small>${draft&&r.completed?'Draft match':esc(r.stage)} · ${title(r.kind)} · ${fmt(r.ms)}</small></span></button>`).join('')||'<p class="space">No cases match this filter.</p>'}</div>
        <div class="panel space ev-body" id="evInspect">${detail?diagnose(detail):'Choose another outcome.'}</div>
      </div>`
    $('evFilter').onchange=e=>{filter=e.target.value;focus=-1;resultsView()}
  }
  function diagnose(r){
    const example=rowById(r.case)
    return `<div class="row split">${chip(report.scope==='draft'&&r.completed?'Draft match':esc(r.stage),!r.completed)}<small>${method(r.method)} · ${r.retries} retries · ${fmt(r.ms)}</small></div>
      ${report.scope==='draft'?reviewHints(example):''}<h3>${esc(r.question)}</h3>
      <small>${usageText(r.usage)}</small>
      ${r.usage?.by_role?.length?`<details><summary>Model usage by role</summary>${r.usage.by_role.map(m=>`<p>${esc(m.role)} · ${esc(recordedModel(m))} · ${usageText(m)}</p>`).join('')}</details>`:''}
      ${r.issues.length?`<ul class="ev-note">${r.issues.map(s=>`<li>${esc(s)}</li>`).join('')}</ul>`:''}
      <div class="ev-pair"><div><small>Expected</small><p>${esc(r.expected.join(' · ')||'Abstain')}</p></div>
      <div><small>Retrieved in rank order</small><p>${esc(r.actual.join(' → ')||'No hits')}</p></div></div>
      <small>${r.method==='chain'?'Chain':'Agent'} answer</small><p class="ev-ref">${esc(r.answer)}</p>
      ${example.reference?`<small>Reference answer</small><p>${esc(example.reference)}</p>`:''}
      <details open><summary>Claim analysis · ${r.claims.length}</summary>
        ${r.claims.map(c=>`<div class="ev-claim"><small>${c.conflict?'Contradiction':!c.supported?'Unsupported':c.relevant?'Supported':'Supported but off topic'} · ${esc(c.documents.join(', ')||'No source')}</small><p>${esc(c.claim)}</p>${c.issues.length?`<small>${esc(c.issues.join(' · '))}</small>`:''}</div>`).join('')||'<p>No answer claims to score.</p>'}</details>
      ${CalderDesigner.receipt(r.evidence)}<details><summary>Evidence and retrieval scores</summary>${proofs([...new Set([...r.citations,...r.expected,...r.actual])])}${raw(r.hits)}</details>
      <details><summary>${r.method==='chain'?'Chain':'Agent'} trace · ${r.steps.length} steps</summary>${r.steps.map(s=>`<div class="ev-claim"><b>${esc(s.title)}</b> <small>${esc(s.agent)} · ${fmt(s.ms)}</small><p>${esc(s.summary)}</p></div>`).join('')}</details>
      ${action('reviewcase','Inspect this label','ev-text',`data-val="${r.case}"`)}
      ${r.offered?.length?action('pane','Check this answer','line','data-val="claims"'):''}`
  }
  function claimView(){
    const row=currentResult()?.rows[focus]
    const picker=$('claimSource')
    picker.replaceChildren()
    if(row)picker.add(new Option(methodLabel(mode)+' · '+row.question,'case'))
    if(data.id&&result().sources.length)picker.add(new Option('Agent run · '+result().question,'agent'))
    if(!picker.length)picker.add(new Option('No saved answer selected',''))
    function choose(){
      const frozen=picker.value==='case'
      const ids=frozen?(row.offered||row.actual):[]
      const docs=frozen?ids.map(id=>id==='case:live'?{id,title:'Case facts',text:suite.snapshot.facts}:
        suite.snapshot.docs.find(d=>d.id===id)):picker.value?result().sources:[]
      const valid=docs.length&&docs.every(Boolean)
      $('refs').innerHTML=valid?documents(docs):'<p class="muted">Choose an answer with sources in Results or open a saved agent run.</p>'
      $('claim').value=frozen?row.answer:picker.value?result().answer:''
      $('checks').replaceChildren()
      $('audit').disabled=!valid
      $('audit').onclick=()=>task(async()=>{
        const claim=$('claim').value
        const response=frozen?await api('audit',{id:report.id,mode,case:row.case,claim}):
          await request({action:'audit',parent:data.id,claim})
        $('checks').innerHTML=review(response)
      },'Checking claims…')
    }
    picker.onchange=choose
    choose()
  }
  function historyPanel(){
    const runs=index.runs
    const choices=runs.flatMap((r,n)=>r.modes.map(m=>[r.id+'|'+m,`#${runs.length-n} · ${methodLabel(m,r)} @${r.limit} · ${r.name} v${r.version} · ${scopeName(r.scope)}`]))
    if(!choices.some(([id])=>id===candidate))candidate=choices[0]?.[0]
    if(!choices.some(([id])=>id===baseline))baseline=choices.find(([id])=>!id.startsWith(runs[0].id)&&id.split('|')[1]===runs[0].modes[0])?.[0]||choices[1]?.[0]
    $('evArea').innerHTML=`<div class="panel space">
       <h2>Regression comparison</h2><p class="muted">Compare two methods or saved runs. Only unchanged questions with identical labels and source snapshots are paired.</p>
       ${choices.length<2?'<p class="empty">Run at least two methods to compare results.</p>':`<div class="ev-vs">
       <label>Baseline<select id="evBefore">${opts(choices,baseline)}</select></label>
       <label>Candidate<select id="evAfter">${opts(choices,candidate)}</select></label>
       ${action('compare','Compare','primary')}</div><div id="evPaired"></div>`}
       </div>
       <div class="row split ev-subhead"><h2>Experiment history</h2>${action('refresh','Refresh')}</div>
       <div class="panel ev-table"><table><thead><tr><th>Run</th><th>Suite</th><th>Group</th><th>Cases</th><th>Completion by method</th><th>Saved</th><th></th></tr></thead><tbody>
       ${runs.map((r,i)=>`<tr><td>#${runs.length-i}</td><td>${esc(r.name)} · v${r.version}<small class="ev-record">${recorded(r)}${r.status==='stopped'?' · Stopped':''}</small></td><td>${scopeName(r.scope)}</td><td>${r.questions}</td>
       <td>${r.modes.map((m,j)=>method(m,r)+' '+pct(r.scores[j])).join(' · ')}</td><td>${when(r.created)}</td><td>${action('openrun','Open','line',`data-val="${r.id}"`)}</td></tr>`).join('')}
       </tbody></table>${runs.length?'':'<p class="space">Your saved evaluations will appear here.</p>'}</div>`
    if($('evBefore')){
      $('evBefore').onchange=$('evAfter').onchange=()=>{
        baseline=$('evBefore').value;candidate=$('evAfter').value;paired=null;$('evPaired').replaceChildren()
      }
      if(paired)drawComparison()
    }
  }
  async function compare(){
    const pick=value=>{const [id,mode]=value.split('|');return {id,mode}}
    paired=await api('compare',{before:pick(baseline),after:pick(candidate)})
    drawComparison()
  }
  function pairedTrace(name,t){
    const ids=a=>a?.length?esc(a.join(', ')):'—'
    return `<section class="ev-claim"><b>${name} · ${fmt(t.ms)}</b>
      <p>Retrieved · ${ids(t.actual)}<br>Offered · ${ids(t.offered)}<br>Cited · ${ids(t.citations)}</p>
      <p>${esc(t.answer||'No answer recorded')}</p>
      ${(t.issues||[]).map(issue=>`<p>${esc(issue)}</p>`).join('')}
      <details><summary>Execution steps (${t.steps?.length||0})</summary>
        ${(t.steps||[]).map(s=>`<p><b>${esc(s.title)}</b> · ${fmt(s.ms)}<br>${esc(s.summary)}</p>`).join('')}</details></section>`
  }
  function drawComparison(){
    const r=paired
    const shift=n=>(n>0?'+':'')+(n*100).toFixed(1)+' pp'
    $('evPaired').innerHTML=`${r.provisional?'<p class="ev-note">This comparison uses draft labels. Review them before drawing conclusions about regressions.</p>':''}<div class="metrics">${metric('Completion change',shift(r.delta))}${metric('Paired cases',r.pairs)}${metric('Regressions',r.losses)}${metric('Improvements',r.gains)}</div>
      <p class="muted">95% paired bootstrap interval · ${r.interval?r.interval.map(shift).join(' to '):'Insufficient variation'} · Exact paired p = ${Number(r.p.toPrecision(3))} · Excluded ${r.excluded.join(' / ')} unmatched cases. Small samples and related questions limit inference.</p>
      ${r.changes.map(c=>`<details class="ev-diff"><summary class="ev-change">${chip(c.gained?'Improved':'Regressed',!c.gained)}<span>${esc(c.question)}<small>${esc(c.before)} → ${esc(c.after)}</small></span></summary><div class="ev-traces">${pairedTrace("Baseline",c.baseline)}${pairedTrace("Candidate",c.candidate)}</div></details>`).join('')||'<p>No task outcome changed.</p>'}
      <details><summary>Compare all metrics</summary><div class="ev-table"><table><thead><tr><th>Metric</th><th>Baseline</th><th>Candidate</th></tr></thead>
        <tbody>${Object.keys(metricNames).map(k=>`<tr><td>${metricNames[k]}</td><td>${format(k,r.before[k])}</td><td>${format(k,r.after[k])}</td></tr>`).join('')}</tbody></table></div></details>`
  }
  function dialog(name,fields,label,submit){
    const d=$('evalDialog')
    d.innerHTML=`<div class="paneltop"><h2 id="evDialogTitle">${name}</h2><button id="evClose" aria-label="Close dialog">${svg('close')}</button></div>
      <form class="space stack"><div role="alert" id="evDialogError"></div>${fields}
       <div class="row ev-submit"><button class="primary" type="submit">${label}</button><button type="button" id="evCancel">Cancel</button></div></form>`
    $('evClose').onclick=$('evCancel').onclick=()=>{if(!waiting)d.close()}
    d.oncancel=e=>{if(waiting)e.preventDefault()}
    d.querySelector('form').onsubmit=e=>{
      e.preventDefault()
      task(async()=>{await submit();d.close()})
    }
    d.showModal()
    d.scrollTop=0
  }
  function create(){
    dialog('Create a test suite',`
      <label>Suite name<input id="evName" required maxlength="90" value="${esc(catalog.projects[project].name)} evaluation"></label>
      <label>Source collection<select id="evSource">
        <option value="full">All current project records and documents</option>
        <option value="visible">${data.id?'Saved investigation snapshot':'Current agent sources'} · ${data.docs.length} documents</option>
        <option value="files">Uploaded documents only</option></select></label>
      <label>Upload documents<input id="evFiles" type="file" multiple accept=".txt,.md,.csv,.pdf"></label>
      <p class="muted">Add UTF-8 text, Markdown, CSV or simple text PDFs. Use synthetic data. Up to 12 files and 100,000 text characters combined. Files are parsed on this computer. Source text stays in the saved version.</p>
      <div class="row fields"><label>Questions requested<input type="number" id="evCount" required min="1" max="80" value="20"></label>
      <label>Seed<input type="number" id="evSeed" required min="0" max="2147483647" value="${crypto.getRandomValues(new Uint32Array(1))[0]%100000}"></label></div>
      <p class="muted">The generator uses source sentences, shared entities, wording changes and missing facts to propose labels. A small library can produce fewer unique cases. Creating a draft replaces any unsaved preview.</p>`,'Generate draft',async()=>{
        const kind=$('evSource').value
        const files=[]
        const inputs=[...$('evFiles').files]
        if(inputs.length>12)throw Error('Select up to 12 files.')
        if(kind==='files'&&!inputs.length)throw Error('Choose a file to generate questions from.')
        for(const file of inputs){
          if(file.size>5000000)throw Error('Each file must be under 5 MB.')
          const response=await fetch('/lab/api/extract',{method:'POST',body:file})
          const json=await response.json()
          if(!response.ok)throw Error(json.detail)
          files.push({title:file.name,text:json.text})
        }
        const request={name:$('evName').value,count:+$('evCount').value,seed:+$('evSeed').value,files,
          include:kind!=='files',full:kind==='full',parent:kind==='visible'?data.id:null,
          supplement:kind==='visible'?data.supplement:'',question:result().question}
        const next=await api('prepare',{source:request})
        source=request;resetView(next);render()
      })
  }
  function configure(){
    const p=plan()
    const windowFields=`<div class="row fields"><label>Start at question<input type="number" id="evStart" min="1" max="200" required value="${(options.offset||0)+1}"></label>
       <label>How many questions<input type="number" id="evCount" min="1" max="200" placeholder="All remaining" value="${options.count||''}"></label></div>
       <small>Questions follow the saved order in this label group.</small>`
    const rangeSettings=()=>({offset:+$('evStart').value-1,count:+$('evCount').value||null})
    if(p.saved){
      dialog('Configure evaluation',`<p><b>${esc(targetLabel(p.saved))}</b></p><p>The saved workflow controls its own tools, models and retrieval settings. Each question runs once against the suite’s frozen records.</p>
      ${nextRun(p)}${windowFields}`,'Apply settings',async()=>{
        Object.assign(options,rangeSettings())
        render()
      })
      return
    }
    const agent=agentModel()
    const draft=options.builder?.draft
    const writer=agent.models?.writer
    const instance=CalderModels.resolveProfile(catalog.profiles,writer)?.instance_id
    const extra=CalderModels.distinctProfiles(catalog.profiles).filter(p=>p.id!==writer&&p.id!==instance)
    const roles=Object.entries(agent.models||{}).map(([k,id])=>{
      const p=CalderModels.resolveProfile(catalog.profiles,id)
      return `<li>${esc(k)} · ${esc(p?modelSettings(p):id?'Unavailable':'Offline')}</li>`
    }).join('')
    dialog('Configure evaluation',`${windowFields}
       <fieldset class="ev-options"><legend>Agent retrieval methods</legend>
       ${Object.keys(modeName).map(m=>`<label class="row"><input type="checkbox" name="evMethod" value="${m}" ${options.modes.includes(m)?'checked':''}>${method(m)}</label>`).join('')}</fieldset>
       <div class="row fields"><label>Minimum score<input id="evFloor" required type="number" min="0" max="100" value="${options.minimum}"></label>
       <label>Graph hops<input id="evHops" required type="number" min="1" max="3" value="${options.hops}"></label></div>
       <label class="row"><input type="checkbox" id="evChain" ${options.chain?'checked':''}>Include the product Ask chain</label>
       ${draft?`<fieldset id="evChainSource"><legend>Chain settings</legend>
         <label class="row"><input type="radio" name="evChainSource" id="evUseDraft" checked>Builder draft · ${chainSummary(draft)}</label>
         <small>Minimum score ${esc(draft.minimum)}${draft.filters?.length?' · '+esc(draft.filters.join(' → ')):''}</small>
         ${options.builder.excludedNote?'<p>The trial note is excluded. Evaluations only use the frozen sources.</p>':''}
         <label class="row"><input type="radio" name="evChainSource" id="evDefaultChain">Use evaluation defaults</label>
         <small>Defaults use the first selected method and the agent cutoff. Return to Builder to send the draft again.</small>
       </fieldset>`:'<small>The chain uses the first selected search method and the agent cutoff.</small>'}
       <small>Chain writer · ${esc(writerName(chainWriter()))}</small>
       ${roles?`<details><summary>Assigned roles</summary><ul class="ev-roles">${roles}</ul></details>`:''}
       <div id="evalEvidence">${CalderDesigner.evidenceControls(options.evidence,catalog.evidence)}</div>
       <label class="row"><input type="checkbox" id="evOrder" ${options.useOrder?'checked':''}>Use the ${options.builder?.order?'Builder':'current workflow'} order</label>
       <p class="muted">${agentOrder().map(k=>esc(catalog.roles[k][1])).join(' → ')}. Personal notes are excluded.</p>
       ${extra.length&&agent.model?`<fieldset class="ev-options"><legend>Compare additional writers</legend>
         ${extra.map(p=>`<label class="row"><input type="checkbox" name="evWriter" value="${esc(p.id)}" ${options.alternatives?.includes(p.id)?'checked':''}>${esc(modelSettings(p))}</label>`).join('')}
         <small>Each additional writer runs the first method with the same planner and reviewer.</small></fieldset>`:''}`,'Apply settings',async()=>{
        const modes=all('[name=evMethod]:checked').map(input=>input.value)
        if(!modes.length)throw Error('Select at least one method.')
        const useOrder=$('evOrder').checked
        if(useOrder&&modes.includes('graph')&&!agentOrder().includes('graph'))throw Error('Enable graph traversal in the workflow or deselect GraphRAG.')
        const alternatives=all('[name=evWriter]:checked').map(input=>input.value)
        if(alternatives.length>3)throw Error('Choose up to three additional writers.')
        options={...options,modes,useOrder,alternatives,...rangeSettings(),chain:$('evChain').checked,
          evidence:CalderDesigner.readControls($('evalEvidence')),minimum:+$('evFloor').value,hops:+$('evHops').value}
        if(draft&&$('evDefaultChain').checked)delete options.builder
        render()
       })
    if(draft){
      $('evChain').onchange=()=>$('evChainSource').disabled=!$('evChain').checked
      $('evChain').onchange()
    }
    if(selection().inference==='@offline'){
      for(const control of all('#evalEvidence input[type=checkbox]:not([data-ev=advanced])'))control.disabled=true
      $('evalEvidence').querySelector('p').textContent='Offline mode disables model-based retrieval. Choose a model under Inference to use these tools.'
    }
  }
  function editLabel(adding){
    const c=adding?{question:'',kind:'custom',reference:'',rationale:'',expected:[],required_tools:[]}:suite.cases[selected]
    dialog(adding?'Add a question':'Edit a label',`
       <label>Question<textarea id="evQuestion" required minlength="2" maxlength="320" rows="3">${esc(c.question)}</textarea></label>
       <label>Category<input id="evCategory" required maxlength="48" value="${esc(c.kind)}"></label>
       <fieldset class="ev-sources"><legend>Expected evidence</legend>
       ${suite.snapshot.docs.map(doc=>`<div class="ev-source"><input type="checkbox" name="evDoc" value="${esc(doc.id)}" aria-label="Expect ${esc(doc.id)}" ${c.expected.includes(doc.id)?'checked':''}>${escDoc(doc)}</div>`).join('')}</fieldset>
       <p class="muted">Select all required documents. For a question that should be declined, leave the documents and reference blank.</p>
       <label>Reference answer<textarea id="evReference" rows="4" maxlength="2400">${esc(c.reference)}</textarea></label>
       <label>Label rationale<textarea id="evReason" rows="2" maxlength="600">${esc(c.rationale)}</textarea></label>
       <details><summary>Require specific agent steps</summary><div class="ev-options">
        ${Object.keys(catalog.roles).map(k=>`<label class="row"><input name="evTool" type="checkbox" value="${k}" ${c.required_tools.includes(k)?'checked':''}>${esc(catalog.roles[k][1])}</label>`).join('')}</div></details>
       <label>Label author<input id="evAuthor" required maxlength="80" value="${esc(labeler)}"></label>
       <p class="muted">This saves a new version. Changed labels return to draft and need another reviewer.</p>`,'Save new version',async()=>{
         const row={question:$('evQuestion').value,kind:$('evCategory').value,reference:$('evReference').value,
           rationale:$('evReason').value,expected:all('[name=evDoc]:checked').map(i=>i.value),
           required_tools:all('[name=evTool]:checked').map(i=>i.value)}
         labeler=$('evAuthor').value
         const rows=suite.cases.slice()
         const at=adding?rows.length:selected
         rows[at]=row
         await save(rows,{author:labeler})
         selected=at;render();$('evList').querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'})
       })
  }
  function approve(){
    const c=suite.cases[selected]
    dialog('Review label',`<h3>${esc(c.question)}</h3>${reviewHints(c)}
      ${c.expected.length?proofs(c.expected):'<p>This case expects an abstention. Check the full source list for conflicting evidence.</p>'+suite.snapshot.docs.map(escDoc).join('')}
      <p class="ev-ref">${esc(c.reference||'No answer expected')}</p>
      <label>Reviewer name<input id="evReviewer" required maxlength="80" value="${esc(reviewer)}"></label>
      <p class="muted">The author is ${esc(c.author)}. Review names are self-reported in this local workspace. Approval saves a separate version.</p>
      <label class="row"><input required type="checkbox" id="evConfirm">I checked the sources and confirm this label.</label>`,'Approve label',async()=>{
        reviewer=$('evReviewer').value
        if(!suite.id)await save()
        await save(suite.cases,{approve:c.id,reviewer})
        const next=suite.cases.findIndex((row,i)=>i>selected&&!row.review)
        selected=next<0?Math.max(0,suite.cases.findIndex(row=>!row.review)):next
        group=suite.reviewed<suite.cases.length?'draft':'all'
        render()
        $('evList').querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'})
      })
  }
  function importLabels(){
    dialog('Import test cases',`<label>JSON file<input required id="evImport" type="file" accept=".json,application/json"></label>
       <p class="muted">Import an array or the cases from an exported suite. Document IDs must match this version. Imported labels start as drafts in a separate suite.</p>
       <label>Import author<input required id="evImportAuthor" maxlength="80" value="${esc(labeler)}"></label>
       <details><summary>File format</summary>${raw([{question:'Your question',expected:[suite.snapshot.docs[0].id],kind:'custom',reference:'Source-supported answer',required_tools:['search']}])}</details>`,'Import as drafts',async()=>{
         const file=$('evImport').files[0]
         if(file.size>2000000)throw Error('Select a JSON file under 2 MB.')
         let value
         try{value=JSON.parse(await file.text())}catch{throw Error('Check the JSON formatting.')}
         labeler=$('evImportAuthor').value
         await save(Array.isArray(value)?value:value.cases??null,{copy:true,imported:true,author:labeler,name:suite.name.slice(0,76)+' · Import'})
       })
  }
  async function newDataset(action,body){
    const next=await api(action,body)
    index=await api('index')
    source=null;resetView(next);render()
  }
  function stress(){
    dialog('Create a stress test',`<label class="row"><input type="radio" name="stressChoice" value="fixture" checked>Contract stress tests</label>
      <p class="muted">120 synthetic questions across 40 documents. Challenges include false premises, conflicting instructions, missing fields and near-match IDs.</p>
      <label class="row"><input type="radio" name="stressChoice" value="perturb" ${suite.id?'':'disabled'}>Challenge this suite</label>
      <p class="muted">${suite.id?'Create conflicting instructions and unlisted work orders from the saved positive questions.':'Save this suite to create adversarial variations.'} All new labels start as drafts in a separate suite.</p>`,
      'Create draft suite',async()=>newDataset(document.querySelector('[name=stressChoice]:checked').value,{suite:suite.id}))
  }
  function importReviewed(){
    dialog('Import independently reviewed questions',`<label>Dataset JSON<input required type="file" id="evDataset" accept=".json,application/json"></label>
      <p class="muted">Include your own source documents and up to 200 reviewed cases. Every question needs an author, a different reviewer and a dated review. Positive questions also require a reference answer.</p>
      <details><summary>JSON structure</summary>${raw({name:'Dataset title',docs:[{id:'A',title:'Document title',text:'Source text'}],cases:[{question:'Question',expected:['A'],reference:'Reference answer',author:'Label author',review:{reviewer:'Independent reviewer',at:'ISO timestamp with time zone'}}]})}</details>
      <label class="row"><input required type="checkbox" id="evAttested">I confirm that these labels were independently reviewed.</label>
      <small>Calder records this declaration. It cannot verify external identities.</small>`,'Import reviewed dataset',async()=>{
        const file=$('evDataset').files[0]
        if(file.size>2000000)throw Error('Select a JSON file under 2 MB.')
        let dataset
        try{dataset=JSON.parse(await file.text())}catch{throw Error('Check the JSON formatting.')}
        await newDataset('import_reviewed',{dataset,attested:$('evAttested').checked})
      })
  }
  function chooseRow(value,type){
    const pos=$('evList').scrollTop
    if(type==='pick'){selected=+value;casesView()}else{focus=+value;resultsView()}
    $('evList').scrollTop=pos
    if(innerWidth<=900)$('evInspect').scrollIntoView({block:'start'})
  }
  function click(e){
    const b=e.target.closest('[data-ev]')
    if(!b||waiting)return
    $('evalError').textContent=''
    const val=b.dataset.val
    switch(b.dataset.ev){
      case 'retry':open();break
      case 'new':create();break
      case 'stress':stress();break
      case 'reviewed':importReviewed();break
      case 'import':importLabels();break
      case 'settings':configure();break
      case 'save':task(()=>save(),'Saving version…');break
      case 'copy':dialog('Save a copy',`<label>Suite name<input id="evCopy" required maxlength="90" value="${esc(suite.name.slice(0,80))} · Copy"></label>`,'Save copy',()=>save(suite.cases,{copy:true,name:$('evCopy').value}));break
      case 'remove':dialog('Remove from next version',`<p>${esc(suite.cases[selected].question)}</p><p class="muted">Earlier saved versions stay available.</p>`,'Save without this case',()=>save(suite.cases.filter((c,i)=>i!==selected)));break
      case 'run':task(run,'Running evaluation…');break
      case 'pick':case 'row':chooseRow(val,b.dataset.ev);break
      case 'pane':panel=val;render();break
      case 'editcase':case 'addcase':editLabel(b.dataset.ev==='addcase');break
      case 'approve':approve();break
      case 'next':group='all';selected=(selected+1)%suite.cases.length;casesView();$('evList').querySelector('[aria-pressed=true]').scrollIntoView({block:'nearest'});break
      case 'family':family=val;resultsView();break
      case 'mode':mode=val;filter='all';focus=Math.max(0,currentResult().rows.findIndex(r=>!r.completed));resultsView();break
      case 'openrun':task(()=>loadReport(val));break
      case 'reviewcase':selected=suite.cases.findIndex(c=>c.id===val);group='all';panel='cases';render();$('evInspect').scrollIntoView({block:'nearest'});break
      case 'export':download('suite-v'+suite.version,suite);break
      case 'exportRun':download('experiment-'+report.id,{report,suite});break
      case 'compare':task(compare);break
      case 'refresh':task(async()=>{index=await api('index');paired=null;render()});break
    }
  }
  document.addEventListener('DOMContentLoaded',()=>$('evalDesk').addEventListener('click',click))
  return {open}
})()
