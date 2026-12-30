'use strict'
globalThis.CalderDesigner=(()=>{
  const h=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const clone=structuredClone
  const pretty=object=>'<pre>'+h(JSON.stringify(object,null,2))+'</pre>'
  const opts=(pairs,current)=>pairs.map(([k,v])=>`<option value="${h(k)}" ${k===current?'selected':''}>${h(v)}</option>`).join('')
  const actions=(id,name,cls='line')=>`<button type="button" class="${cls}" data-do="${id}">${name}</button>`
  const inspect=(title,x,opened=false)=>`<details ${opened?'open':''}><summary>${h(title)}</summary>${pretty(x)}</details>`
  const evidenceControls=(value={},caps={})=>`<fieldset class="evControls">
    <legend>Evidence selection</legend>
    ${[['advanced','Split questions and compress matching passages'],['neural','Neural embeddings'],['cross_encoder',caps.cross_encoder==='nomic-pairs'?'Nomic joint pair scoring':'Cross-encoder reranking'],['hyde','HyDE query expansion']].map(([k,label])=>`<label style="display:flex;align-items:center;gap:8px;font-size:14px;margin:7px 0">
    <input style="width:auto" type="checkbox" data-ev="${k}" ${value[k]?'checked':''} ${k!=='advanced'&&!caps[k]?'disabled':''}>${label}${k!=='advanced'&&!caps[k]?' · unavailable':''}</label>`).join('')}
    <label>Evidence budget in characters <input type="number" min="256" max="8000" data-ev="budget" value="${Number(value.budget)||6400}"></label>
    <p style="font-size:13px;margin-top:8px">${!caps.neural||!caps.hyde?'Check the loaded models in Settings → Models. For a private LM Studio server, allow network retrieval. ':''}${!caps.cross_encoder&&caps.neural?'Configure a reranker or set CALDER_RERANK_MODEL=nomic-pairs for Nomic embeddings. ':''}HyDE sends the question to the chat model to generate a search hint.</p></fieldset>`
  function readControls(root){
    const val={}
    for(const el of root.querySelectorAll('[data-ev]'))val[el.dataset.ev]=el.type==='checkbox'?el.checked&&!el.disabled:el.valueAsNumber
    if(val.hyde||val.neural||val.cross_encoder)val.advanced=true
    return val
  }
  function receipt(r){
    if(!r?.retrieved)return ''
    return `<details class="evidenceReceipt" open><summary>Evidence selection · ${r.used} / ${r.budget} characters</summary>
     ${[['retrieved','Retrieved'],['offered','Available to cite'],['cited','Cited']].map(([k,v])=>`<p><b>${v}</b> &nbsp;${h((r[k]||[]).join(' · ')||'None')}</p>`).join('')}
     ${inspect('Queries, channels and ranking',r.trace)}</details>`
  }
  async function api(endpoint,body){
    const r=await fetch('/lab/api/'+endpoint,{method:'POST',body:JSON.stringify(body),headers:{'Content-Type':'application/json'}})
    const d=await r.json()
    if(!r.ok)throw Error(d.detail||'Unable to complete this request.')
    return d
  }
  const historyLabel=r=>new Date(r.created).toLocaleString()+' · '+r.name
  const editing=(panel,id)=>document.dispatchEvent(new CustomEvent('calder-editing-version',{detail:{panel,id}}))
  // Only hand off a saved definition that still matches the visible editor.
  const targetBar=`<div class="dxTarget row split">
    <div><strong></strong><small></small></div>
    <div class="row"><button type="button" class="line" data-target-view="run">Open in Playground</button>
    <button type="button" class="line" data-target-view="evaluate">Evaluate</button></div>
  </div>`
  function sameSpec(a,b){
    if(a===b)return true
    if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false
    const keys=Object.keys(a)
    return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&sameSpec(a[k],b[k]))
  }
  function modelName(profiles,id){
    if(!id)return 'Offline'
    const p=CalderModels.resolveProfile(profiles,id)
    return p?CalderModels.profileName(p):'Unavailable · '+id
  }
  function setTarget(el,summary,id,clean){
    const bar=el.querySelector('.dxTarget')
    bar.querySelector('strong').textContent=summary
    bar.querySelector('small').textContent=!id?'Save a version to use it in Playground or Evaluate.':clean?'Saved version · '+id.slice(0,6):'Save your edits before using this version.'
    for(const button of bar.querySelectorAll('[data-target-view]')){
      button.disabled=!id||!clean
      button.onclick=()=>{
        if(!button.disabled)document.dispatchEvent(new CustomEvent('calder-target',{detail:{id,view:button.dataset.targetView}}))
      }
    }
  }
  let active
  async function mount(el,key,question,models,catalog,requested,{runId,targetId}={}){
    const connectedQuestion='Can Hotel 11 be billed for installation, and what evidence is missing?'
    if(requested==='rollout')question=connectedQuestion
    const request=body=>api('designer',{project:key,...body})
    if(!runId&&!targetId&&active?.key===key){el.opening=null;active.restore(requested);return}
    const token=Symbol()
    el.opening=token
    active=null
    el.innerHTML='<p>Reading the workflow library…</p>'
    let index=await request({action:'index'})
    if(el.opening!==token)return
    const defaults=()=>({...clone(index.defaults),models:models.agent().models})
    let version=runId?'':targetId||'',inherit=!version
    const selected=index.versions.find(v=>v.id===version)
    if(version&&!selected){
      el.innerHTML='<p role="alert">This saved graph is unavailable. Choose another version in Builder.</p>'
      return
    }
    let spec=selected?clone(selected.spec):defaults(),picked=spec.nodes[0].id,source=requested||'project',wire='',result,other,tab='Graph',focus='Node',busy=false,status={},messages=[],zoom=1
    const name=id=>{const n=spec.nodes.find(n=>n.id===id);return n?.label||index.tools[n?.kind]?.[0]||id}
    const $=s=>el.querySelector(s)
    const $$=s=>Array.from(el.querySelectorAll(s))
    const strategies={
      direct:['Direct','Write from the selected evidence, then check citations.'],
      plan:['Plan and answer','Assign a coordinator and a writer. The coordinator’s lookup questions guide both retrieval and the final draft.'],
      reflect:['Reflect and revise','The writer revises its first draft after the critic checks it against the records.'],
      debate:['Debate','Two to four models draft in parallel. The critic compares their proposals before the writer synthesizes an answer.'],
      consensus:['Evidence consensus','Two to four models draft in parallel. The writer may cite only records supported by a strict majority of checked drafts. Ties result in abstention.'],
      route:['Route to one model','Choose a writer and at least one alternative. Only the selected model drafts the answer.']
    }
    function strategyFields(){
      const mode=spec.reasoning||index.defaults.reasoning
      const profiles=CalderModels.distinctProfiles(catalog.profiles)
      const options=profiles.map(p=>[p.id,CalderModels.profileName(p)])
      const strategy=mode.strategy
      const route=strategy==='route'
      const withCritic=['reflect','debate'].includes(strategy)
      const withPeers=route||['debate','consensus'].includes(strategy)
      const routeRules={complexity:'Use the first selected alternative for short lookups and the writer for long or compound questions.',
        reasoning:'Choose the first profile with reasoning enabled in Settings or by the server. Check the writer first.',
        latency:'Prefer the lowest average successful response time measured in this project.',
        cost:'Compare published rates for 1,000 input tokens plus each model’s output limit. Unpriced models are excluded.'}
      return `<fieldset class="stack"><legend>Reasoning strategy</legend>
        <select id="dxStrategy" aria-label="Reasoning strategy">${opts(Object.entries(strategies).map(([key,[label]])=>[key,label]),strategy)}</select>
        <small>${h(strategies[strategy][1])}</small>
        ${route?`<label>Route by<select id="dxRoute">${opts([['complexity','Question complexity'],['reasoning','Reasoning enabled'],['cost','Estimated cost'],['latency','Measured latency']],mode.route)}</select></label>
          <small>${h(routeRules[mode.route])}</small>`:''}
        ${withPeers?`<b>${route?'Alternatives':'Independent drafts'}</b>
          ${options.map(([id,label])=>`<label class="dxToggle"><input type="checkbox" data-peer value="${h(id)}" ${mode.participants.includes(id)?'checked':''}>${h(label)}</label>`).join('')||'<small>Configure models in Settings → Models.</small>'}
          ${mode.participants.filter(id=>!profiles.some(p=>p.id===id)).map(id=>`<label class="dxToggle"><input type="checkbox" data-peer value="${h(id)}" checked>${h(modelName(catalog.profiles,id))}</label>`).join('')}`:''}
        ${withCritic?`<label>Critic<select id="dxCritic">${opts([['','Use the writer'],...options,...(mode.critic&&!profiles.some(p=>p.id===mode.critic)?[[mode.critic,modelName(catalog.profiles,mode.critic)]]:[])],mode.critic)}</select></label>`:''}
        ${strategy!=='direct'?'<small>Assign a writer and check the model call and token limits before running.</small>':''}
      </fieldset>`
    }
    function readStrategy(){
      const strategy=$('#dxStrategy').value
      if(!spec.reasoning&&strategy==='direct')return
      const route=strategy==='route'?$('#dxRoute')?.value||'complexity':'complexity'
      const critic=['reflect','debate'].includes(strategy)?$('#dxCritic')?.value||'':''
      const participants=['debate','route','consensus'].includes(strategy)?$$('[data-peer]:checked').map(t=>t.value):[]
      spec.reasoning={strategy,participants,critic,route}
    }
    const versionList=()=>opts([['','New workflow'],...index.versions.map(v=>[v.id,v.name+' · '+v.id.slice(0,6)+' · '+new Date(v.created).toLocaleString()])],version)
    function assignments(){
      const roles=['coordinator','writer','reviewer']
      const ids=roles.map(role=>spec.models[role]||'')
      const label=id=>modelName(catalog.profiles,id)
      const text=new Set(ids).size===1?label(ids[0]):roles.map((role,i)=>role+' · '+label(ids[i])).join(' / ')
      const saved=index.versions.find(v=>v.id===version)
      const clean=!!saved&&sameSpec(saved.spec,spec)
      const where=inherit?'Project models':clean?'Saved models':'Workflow models'
      const extras=[]
      if(spec.reasoning&&spec.reasoning.strategy!=='direct')extras.push(strategies[spec.reasoning.strategy][0])
      if(spec.adaptive&&ids.some(Boolean))extras.push('Adaptive routing')
      if(spec.evidence.hyde)extras.push('HyDE · '+(catalog.evidence.hyde||'Unavailable'))
      if(spec.evidence.neural)extras.push('Neural embeddings')
      if(spec.evidence.cross_encoder)extras.push('Reranking')
      setTarget(el,[where,!ids.some(Boolean)&&extras.length?'Offline agents':text,...extras].join(' · '),version,clean)
    }
    const error=e=>{$('#dxAlert').textContent=e?.message||e||''}
    const kinds={plan:'Plan',recall:'Recall',record:'Case',search:'Search',graph:'Graph',reconcile:'Merge',write:'Draft',verify:'Audit'}
    function render(){
      el.innerHTML=`<div class="dx">
      <div class="row split dxHead"><div class="row"><input id="dxTitle" aria-label="Workflow name" maxlength="80" value="${h(spec.name)}"><select id="dxSaved" aria-label="Workflow versions">${versionList()}</select>${actions('save','Save version')}${actions('fresh','Reset')}</div>
      <div class="row dxTabs">${['Graph','Run settings','Experiments'].map(t=>`<button data-tab="${t}" aria-pressed="${tab===t}">${t}</button>`).join('')}</div></div>
      ${targetBar}
      <div class="row dxQuestion"><select id="dxSource" aria-label="Source snapshot">${opts([['project','Project records'],['library','Vector library'],...(catalog.rollout?[['rollout','Connected rollout']]:[]),...(catalog.connector?[['connector',catalog.connector==='https'?'HTTPS connector':'File connector']]:[])],source)}</select>
        <input id="dxQuery" aria-label="Investigation question" maxlength="320" value="${h(question)}">${actions('go','▷ &nbsp; Run workflow','primary')}</div>
      <div id="dxAlert" role="alert"></div>
      <div id="dxWork"></div><div id="dxBottom"></div></div>`
      if(tab==='Graph')graph()
      if(tab==='Run settings')play()
      if(tab==='Experiments')history()
      assignments()
      bottom()
    }
    function graph(){
      $('#dxWork').innerHTML=`<div class="dxGrid"><div class="dxStage">
       <div class="dxBar row split"><div class="row"><select id="dxTool" aria-label="Add specialist">${opts(['search','graph','recall','record'].map(k=>[k,index.tools[k][0]]))}</select>${actions('add','+ Add')}</div>
       <div class="row">${actions('out','−')}${actions('fit','Fit')}${actions('in','+')}</div></div>
       <div id="dxViewport"><div id="dxSpace"><div id="dxCanvas"></div></div></div>
       <div class="dxLegend" id="dxHint"></div></div>
       <div class="panel dxSide"><div class="row dxTabs">${['Node','Messages','Output'].map(t=>`<button data-focus="${t}" aria-pressed="${focus===t}">${t}</button>`).join('')}</div><div id="dxDetails"></div></div>
       </div>`
      draw($('#dxViewport').clientWidth>820);details()
    }
    const node=(id=picked)=>spec.nodes.find(n=>n.id===id)
    function draw(fit=false){
      if(!$('#dxCanvas'))return
      assignments()
      const width=Math.max(...spec.nodes.map(n=>n.x+188)),height=Math.max(423,...spec.nodes.map(n=>n.y+107))
      const vp=$('#dxViewport')
      if(fit)zoom=Math.max(.35,Math.min(1.15,(vp.clientWidth-5)/width,(vp.clientHeight-5)/height))
      const area=$('#dxSpace')
      area.style.width=width*zoom+'px';area.style.height=height*zoom+'px'
      const stage=$('#dxCanvas')
      stage.style.cssText=`width:${width}px;height:${height}px;transform:scale(${zoom})`
      stage.innerHTML=`<svg width="${width}" height="${height}" aria-hidden="true"><defs><marker id="dxArrow" markerWidth="6" markerHeight="6" refX="4" refY="3" orient="auto"><path d="M0 0L5 3L0 6Z" fill="#71c8bc"/></marker></defs>
      ${spec.nodes.map(n=>n.after.map(p=>{
        const a=node(p),x=a.x+155,y=a.y+37,X=n.x-7,Y=n.y+37,c=Math.max(35,Math.abs(x-X)*.5)
        const path=n.kind==='reconcile'&&a.kind==='record'&&x<X-110&&y>Y+50?
          `M${x} ${y} H${X-33} Q${X-19} ${y} ${X-19} ${y-14}V${Y+22}Q${X-19} ${Y} ${X} ${Y}`:
          `M${x} ${y} C${x+c} ${y}, ${X-c} ${Y}, ${X} ${Y}`
        return `<path fill="none" stroke="${p===picked||n.id===picked?'#71c8bc':'#537283'}" stroke-width="2" d="${path}" marker-end="url(#dxArrow)"/>`
      }).join('')).join('')}</svg>`+spec.nodes.map(n=>`<div class="dxNode ${status[n.id]||''} ${n.kind}" style="left:${n.x}px;top:${n.y}px" data-id="${n.id}" data-picked="${n.id===picked}">
       <button class="dxCard" data-node="${n.id}"><span>${kinds[n.kind]} · ${status[n.id]||n.method||n.id}</span><b>${h(name(n.id))}</b></button>
       ${n.kind!=='verify'?`<button class="dxPort" data-port="${n.id}" title="Start connection from ${h(name(n.id))}" aria-label="Start connection from ${h(name(n.id))}"></button>`:''}</div>`).join('')
      $('#dxHint').textContent=wire?'Connect '+name(wire)+' to a destination node. Press Escape to cancel.':'Drag a node to move it. Select an output dot and then a destination to connect. Arrow keys move the focused node.'
    }
    function details(){
      if(!$('#dxDetails'))return
      for(const t of $$('[data-focus]'))t.setAttribute('aria-pressed',t.dataset.focus===focus)
      const n=node(),oid=n.id
      const panel=$('#dxDetails')
      if(focus==='Messages'){
        panel.innerHTML=messages.map(m=>`<details class="dxMsg"><summary><small>${Math.round(m.ms)} ms · ${h(m.kind)}</small><b>${h(name(m.sender))} → ${h(name(m.recipient))}</b></summary>${pretty(m.payload)}</details>`).join('')||'<p>Run the graph to follow proposals, handoffs and revisions.</p>'
        if(busy)panel.scrollTop=panel.scrollHeight
        return
      }
      if(focus==='Output'){
        panel.innerHTML=`<h3>${h(name(oid))}</h3>`+(result?.outputs[oid]?pretty(result.outputs[oid]):'<p>This node has no recorded output yet.</p>')
        return
      }
      const edit=['search','graph','recall','record'].includes(n.kind)
      const event=result?.events.find(e=>e.id===oid)
      panel.innerHTML=`<h2>${h(index.tools[n.kind][0])}</h2><p>${h(index.tools[n.kind][1])}</p>
      <label>Label<input id="dxLabel" value="${h(n.label)}" placeholder="${h(index.tools[n.kind][0])}" maxlength="50"></label>
      ${n.kind==='search'?`<label>Strategy<select id="dxMethod">${opts(Object.entries(modeName),n.method||'auto')}</select></label>`:''}
      ${n.after.length?'<h3>Inputs</h3>'+n.after.map(i=>`<div class="row split dxFrom">${h(name(i))}<button data-unlink="${i}" aria-label="Disconnect ${h(name(i))}">Disconnect</button></div>`).join(''):''}
      <div class="row">${actions('settings','Run settings')}${edit?actions('remove','Remove'):''}</div>
      ${event?`<div class="dxPoint"><small>${event.reused?'Reused':fmt(event.ms)} · saved checkpoint</small>${actions('restart','Rerun from here','primary')}${inspect('Recorded output',result.outputs[oid])}</div>`:''}`
    }
    function play(){
      const sliders=Object.entries(spec.limits).map(([id,v])=>`<label>${h({tokens:'Tokens',calls:'Model calls',steps:'Actions',seconds:'Seconds',dollars:'API cost · USD'}[id])}<input type="number" data-budget="${id}" value="${v}" min="0" step="${id==='dollars'?.01:1}"></label>`).join('')
      $('#dxWork').innerHTML=`<div class="dxPlay">
       <article class="panel space stack"><h2>Prompt and models</h2>
       <label>Writing instructions<textarea id="dxPrompt" rows="5" maxlength="1600">${h(spec.prompt)}</textarea></label>
       <label>Writer temperature<input data-setting="temperature" type="number" min="0" max="1" step="0.1" value="${spec.temperature}"></label>
       <div class="assignments">${models.roleForm(spec.models,false)}</div>
       ${strategyFields()}
       <label class="dxToggle"><input type="checkbox" id="dxAdaptive" ${spec.adaptive?'checked':''}>Prefer positively rated local models</label>
       <small>Local roles can route to a higher-rated local profile for this project. Ties use measured latency. Remote and offline choices stay fixed.</small>
       <div class="row">${actions('offline','All offline')}${actions('inherit','Use project models')}</div>
       <p class="muted">Run once to freeze your evidence. Change a model, instructions or search settings and compare on that same snapshot.</p>
       ${result?actions('compare','Compare with last run','primary'):''}</article>
       <article class="panel space stack"><h2>Retrieval and limits</h2>
       <div id="dxSearch">${evidenceControls(spec.evidence,catalog.evidence)}</div>
       <div class="dxFields">${[['limit','Top results'],['minimum','Score floor'],['hops','Graph hops']].map(([k,v])=>`<label>${v}<input type="number" data-setting="${k}" value="${spec[k]}"></label>`).join('')}</div>
       <h3>Run budget</h3><div class="dxFields">${sliders}</div>
       <small>The scheduler checks elapsed time between actions. Chat calls reserve estimated input and maximum output tokens. Embedding requests use the configured LM Studio server.</small>
       </article></div>`
      for(const select of $$('[data-assignment]')){
        const id=spec.models[select.dataset.assignment]
        if(id&&!select.value)select.add(new Option(modelName(catalog.profiles,id),id,true,true))
      }
    }
    function history(){
      $('#dxWork').innerHTML=`<article class="panel space stack"><h2>Workflow experiments</h2><small>Open a checkpoint or compare another version using the same project records. Ratings influence future search rankings.</small>
      ${index.runs.map(r=>`<button class="dxRun" data-load="${r.id}"><span><b>${h(r.question)}</b><small>${h(historyLabel(r))} ${r.parent?' · fork':''}</small></span><span>${h(r.status)} · ${fmt(r.ms)}<small>${h(r.method)} · ${r.tokens??'Unknown'} tokens ${r.rating===1?' · Helpful':r.rating===-1?' · Unhelpful':''}</small></span></button>`).join('')||'<p>Run a workflow to record its first experiment.</p>'}</article>`
    }
    function resultHTML(r){
      const callTitle=c=>{
        const schema=c.options?.schema_name || c.options?.response_format?.json_schema?.name
        if(schema==='critique')return 'Critic'
        if(schema==='claim_review')return 'Reviewer'
        if(['quotation','cited_answer'].includes(schema)){
          const drafts=r.calls.filter(item=>item.node===c.node)
          const proposals=r.outputs[c.node]?.proposals?.length||0
          if(proposals)return drafts.indexOf(c)<proposals?'Initial draft':'Final writer'
          if(r.spec.nodes.find(n=>n.id===c.node)?.kind==='verify')return 'Writer revision'
        }
        return name(c.node)
      }
      return `<article class="panel space dxResult"><div class="row split"><h2>${h(r.spec.name)}</h2><b>${h(r.status)}</b></div>
      <p>${h(r.question)}</p>
      <small>${fmt(r.ms)} · ${r.steps} actions · ${h(CalderModels.usageLine(r.usage)||'No chat calls')}</small>
      <div class="dxAnswer">${h(r.answer||r.error)}</div>
      ${Object.values(r.outputs).filter(o=>o.strategy&&o.strategy!=='direct').map(o=>inspect(strategies[o.strategy][0]+' · '+modelName(catalog.profiles,o.writer),o)).join('')}
      ${r.sources.map((s,i)=>`<details><summary>[${i+1}] ${h(s.title)} · ${r.cited.includes(s.id)?'Cited':'Available'}</summary><p>${h(s.text)}</p></details>`).join('')}
      ${r.calls.map(c=>inspect(callTitle(c)+' · '+c.model+' · '+fmt(c.ms),c)).join('')}${inspect('Prompt, limits and workflow',r.spec)}
      </article>`
    }
    function bottom(){
      $('#dxBottom').innerHTML=result?`<div class="dxActions row split"><div class="row"><h2>${other?'Snapshot comparison':'Investigation'}</h2><small>${h(result.source)} · revision ${result.version}</small></div>
      <div class="row">${result.status==='answered'?actions('yes','Helpful')+actions('no','Unhelpful'):''}${result.events.length?actions('trace','Inspect trace'):''}${actions('export','Export JSON')}</div></div>
      <div class="${other?'dxPlay':''}">${other?resultHTML(other):''}${resultHTML(result)}</div>`:''
    }
    function read(){
      question=$('#dxQuery').value.trim();spec.name=$('#dxTitle').value.trim();source=$('#dxSource').value
      if(tab==='Run settings'){
        readStrategy()
        const selected=models.read(el)
        if(Object.entries(selected).some(([role,id])=>id!==(spec.models[role]||''))){
          inherit=false
          spec.models=selected
        }
        spec.prompt=$('#dxPrompt').value;spec.adaptive=$('#dxAdaptive').checked
        spec.evidence=readControls(el)
        for(const t of $$('[data-budget]'))spec.limits[t.dataset.budget]=t.valueAsNumber
        for(const t of $$('[data-setting]'))spec[t.dataset.setting]=t.valueAsNumber
      }
    }
    function setResult(r){
      result=r
      picked=r.spec.nodes.some(n=>n.id===picked)?picked:r.spec.nodes[0].id
      spec=clone(r.spec)
      question=r.question;source=r.source
      status=Object.fromEntries(r.events.map(e=>[e.id,e.reused?'reused':r.outputs[e.id].error?'error':'done']))
      messages=r.messages
    }
    async function execute(action){
      const parent=['restart','compare'].includes(action)?result:null
      const restart=action==='restart'?picked:null
      if(restart&&!sameSpec(spec,parent.spec))throw Error('Open the saved run to rerun a node, or compare your changes in Run settings.')
      const profiles=[...Object.values(spec.models),...(spec.reasoning?.participants||[]),spec.reasoning?.critic]
      if(!models.authorize({models:profiles,model:true}))return
      const allow_remote=profiles.some(id=>CalderModels.resolveProfile(catalog.profiles,id)?.local===false)
      if(parent){question=parent.question;source=parent.source}
      status={};messages=[];tab='Graph';focus='Messages';render()
      const report=await CalderModels.stream('/lab/api/designer',{action:'execute',spec,project:key,question,source,allow_remote,
          parent:parent?.id,restart,connector_revision:catalog.connector_revision,profile_revision:catalog.profile_revision},event=>{
        if(event.type==='message'){messages.push(event.message);details()}
        if(event.type==='node_start'||event.type==='node_end'){
          status[event.id]=event.type==='node_start'?'running':event.reused?'reused':'done'
          draw()
        }
      })
      setResult(report)
      other=parent
      index=await request({action:'index'})
      render()
      if(result.error)error(result.error)
      else $('#dxBottom').scrollIntoView({behavior:'smooth',block:'nearest'})
    }
    async function operation(b){
      if(!b||busy||b.dataset.targetView)return
      error('')
      read()
      const d=b.dataset,a=d.do
      if(d.tab){tab=d.tab;render();return}
      if(d.focus){focus=d.focus;details();return}
      if(d.port){wire=wire===d.port?'':d.port;draw();return}
      if(d.node){
        if(wire){
          const n=node(d.node)
          if(n.id!==wire&&!n.after.includes(wire)&&n.kind!=='plan')n.after.push(wire)
          wire=''
        }
        picked=d.node;focus='Node';draw();details()
        return
      }
      if(d.unlink){node().after=node().after.filter(id=>id!==d.unlink);draw();details();return}
      if(['in','out','fit'].includes(a)){zoom=Math.max(.35,Math.min(1.6,zoom+(a==='in'?.12:-.12)));draw(a==='fit');return}
      if(a==='settings'){tab='Run settings';render();return}
      if(a==='trace')return show('chain',{workflowRun:result.id})
      if(a==='inherit'||a==='offline'){
        inherit=a==='inherit'
        if(!inherit)spec.evidence={...spec.evidence,hyde:false,neural:false,cross_encoder:false}
        spec.models=inherit?models.agent().models:{}
        spec.reasoning=clone(index.defaults.reasoning)
        play();assignments();return
      }
      if(a==='add'){
        if(spec.nodes.length>=14)throw Error('Use at most 14 nodes.')
        const kind=$('#dxTool').value,id='s'+crypto.getRandomValues(new Uint32Array(1))[0].toString(16)
        const n={id,kind,after:[spec.nodes.find(s=>s.kind==='plan').id],x:385,y:Math.min(2500,Math.max(...spec.nodes.map(n=>n.y))+106)}
        if(kind==='search')n.method='hybrid'
        spec.nodes.push(n)
        spec.nodes.find(s=>s.kind==='reconcile').after.push(id)
        picked=id;focus='Node';draw();details();$('#dxViewport').scrollTop=n.y*zoom
        return
      }
      if(a==='remove'){
        spec.nodes=spec.nodes.filter(n=>n.id!==picked)
        for(const n of spec.nodes)n.after=n.after.filter(i=>i!==picked)
        picked=spec.nodes[0].id;wire='';draw();details();return
      }
      if(a==='fresh'){if(!confirm('Restore the default graph and discard unsaved edits?'))return
        version='';inherit=true;spec=defaults();picked='plan';wire='';other=result=null;messages=[];status={};render();editing('graph',version);return}
      if(a==='export'){
        const link=document.createElement('a')
        link.href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}))
        link.download='calder-'+result.id+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);return
      }
      const nav=document.querySelector('header')
      busy=true;nav.inert=true;el.setAttribute('aria-busy','true')
      $('.dxTarget').inert=true
      try{
        if(d.load){
          const saved=await request({action:'load',id:d.load})
          other=saved.parent?await request({action:'load',id:saved.parent}).catch(()=>null):null
          version=index.versions.find(v=>(!saved.origin?.target||v.id===saved.origin.target)&&sameSpec(v.spec,saved.spec))?.id||''
          inherit=false
          setResult(saved);tab='Graph';focus='Messages';render()
        }
        if(a==='save'){
          index=await request({action:'save',spec})
          const saved=index.versions[0]
          version=saved.id;inherit=false;spec=clone(saved.spec);render();editing('graph',version)
        }
        if(a==='yes'||a==='no'){
          index=await request({action:'rate',id:result.id,rating:a==='yes'?1:-1})
          b.textContent='Rating recorded';b.className='primary'
          for(const t of $$('#dxBottom button'))if(t!==b)t.className='line'
        }
        if(['go','compare','restart'].includes(a))await execute(a)
      }finally{busy=false;nav.inert=false;el.removeAttribute('aria-busy');$('.dxTarget').inert=false}
    }
    let drag,skip=false
    el.onpointerdown=e=>{
      const card=e.target.closest('[data-node]')
      skip=false
      if(!card||busy||e.button!==0)return
      const n=node(card.dataset.node)
      drag={x:e.clientX,y:e.clientY,left:n.x,top:n.y,n}
      card.setPointerCapture(e.pointerId)
    }
    el.onpointermove=e=>{
      if(!drag)return
      const x=(e.clientX-drag.x)/zoom,y=(e.clientY-drag.y)/zoom
      if(!skip&&Math.abs(x)+Math.abs(y)<6)return
      if(!skip)el.setPointerCapture(e.pointerId)
      skip=true
      drag.n.x=Math.max(8,Math.min(2500,Math.round(drag.left+x)))
      drag.n.y=Math.max(8,Math.min(2500,Math.round(drag.top+y)))
      picked=drag.n.id;draw()
    }
    el.onpointerup=el.onpointercancel=()=>{if(drag&&skip)details();drag=null}
    el.onclick=e=>{if(!skip)operation(e.target.closest('button')).catch(error);skip=false}
    el.onkeydown=e=>{
      if(e.key==='Escape'){wire='';draw()}
      if(busy||!e.target.dataset.node||!e.key.startsWith('Arrow'))return
      e.preventDefault()
      const n=node(e.target.dataset.node),dir=e.key.slice(5)
      const axis=dir==='Left'||dir==='Right'?'x':'y'
      n[axis]=Math.min(2500,Math.max(8,n[axis]+(['Left','Up'].includes(dir)?-15:15)))
      draw();$('[data-node="'+n.id+'"]').focus()
    }
    el.oninput=e=>{
      if(e.target.id==='dxLabel'){node().label=e.target.value;draw()}
      if(e.target.id==='dxMethod'){node().method=e.target.value;draw()}
      if(!busy&&e.target.id!=='dxSaved'){read();assignments()}
    }
    el.onchange=e=>{
      if(['dxStrategy','dxRoute'].includes(e.target.id)){
        read();play();assignments();$('#'+e.target.id).focus()
      }
      if(e.target.id==='dxSource'&&e.target.value==='rollout')$('#dxQuery').value='Can Hotel 11 be billed for installation, and what evidence is missing?'
      if(e.target.id==='dxSaved'){
        version=e.target.value
        editing('graph',version)
        inherit=!version
        spec=version?clone(index.versions.find(v=>v.id===version).spec):defaults()
        picked=spec.nodes[0].id;wire='';status={};messages=[];other=result=null;focus='Node';render()
      }
    }
    active={key,restore:requested=>{
      read()
      if(inherit)spec.models=models.agent().models
      if(requested==='rollout'){source=requested;question=connectedQuestion;tab='Graph';result=other=null;status={};messages=[]}
      render()
    }}
    render()
    if(runId)await operation({dataset:{load:runId}}).catch(error)
  }
  async function memory(el,key,catalog,consolidated){
    const apiCall=body=>api('designer',{project:key,...body})
    el.innerHTML=`<div class="row split"><h2>Memory explorer</h2><label>As of <select id="memVersion"><option value="">Now</option></select></label></div>
    <form id="memLookup" class="row"><input aria-label="Entity or search terms" maxlength="320" placeholder="Entity, reference or topic"><label><input type="checkbox" ${catalog.evidence.neural?'':'disabled'}> Semantic search</label><button class="line">Explore</button></form>
    <div id="memOutput"></div>`
    const $=s=>el.querySelector(s)
    let revision=0
    const report=e=>{$('#memOutput').textContent=e.message}
    async function lookup(){
      const requestId=++revision
      const query=$('#memLookup input').value
      const seq=Number($('#memVersion').value)||null
      const semantic=$('#memLookup input[type=checkbox]').checked
      $('#memOutput').textContent='Reading the journal…'
      const r=await apiCall({action:'memory',query,semantic,seq}).catch(error=>{
        if(requestId===revision)report(error)
      })
      if(!r||requestId!==revision||!el.isConnected)return
      if(!seq)$('#memVersion').innerHTML=opts([['','Now'],...r.history.map(n=>[String(n.seq),'#'+n.seq+' · '+n.operation+' · '+n.text.slice(0,29)])])
      const rows=r.active.filter(n=>!query||n.score>0)
      const by=id=>r.active.find(n=>n.id===id)
      $('#memOutput').innerHTML=`<p class="muted">${rows.length} ${rows.length===1?'match':'matches'} · ${r.conflicts.length} possible conflict${r.conflicts.length===1?'':'s'} · ${r.patterns.length} related rating${r.patterns.length===1?'':'s'}</p>
      ${r.conflicts.map(([x,y])=>`<div class="dxWarning"><b>Review conflicting notes</b><p>${h(by(x).text)}</p><p>${h(by(y).text)}</p></div>`).join('')}
      ${rows.length?'<graph-viewer></graph-viewer>':''}
      ${rows.length?'<p class="muted">Confidence reflects the source, freshness and possible conflicts.</p>':''}
      <div class="dxNotes">${rows.map(n=>`<label><input type="checkbox" value="${n.id}" ${seq||n.conflicts.length?'disabled':''}><span>${h(n.text)}<small>${h(n.kind)} · v${n.version} · Confidence ${Math.round(100*n.confidence)}% · Freshness ${Math.round(n.freshness*100)}%${n.similarity!=null?' · Cosine '+n.similarity:''}</small></span></label>`).join('')}</div>
      ${rows.length>1&&!seq?actions('digest','Consolidate selected notes'):''}${r.patterns.length?inspect('Ratings and strategies',r.patterns):''}${r.training?.samples?inspect('Retrieval learning · '+r.training.samples+' ratings',r.training):''}`
      if(rows.length){
        const nodes=rows.map(n=>{
          const title=n.text.trim().split(' · ')[0]||n.text.trim()
          const label=title.length>56?title.slice(0,53).trimEnd()+'…':title
          return {id:n.id,label,kind:'document',summary:n.text}
        })
        const edges=[]
        for(const [title,ids] of Object.entries(r.entities)){
          const keep=ids.filter(x=>rows.some(n=>n.id===x))
          if(!keep.length)continue
          const id='entity:'+title
          nodes.push({id,label:title,kind:'entity',summary:title})
          for(const x of keep)edges.push({source:x,target:id,label:'mentions',kind:'mention'})
        }
        for(const [x,y] of r.conflicts)if(rows.some(n=>n.id===x)&&rows.some(n=>n.id===y))edges.push({source:x,target:y,kind:'relation',label:'review conflict'})
        $('graph-viewer').show({nodes,edges})
      }
      const digest=$('[data-do=digest]')
      if(digest)digest.onclick=async()=>{
        digest.disabled=true
        const ids=Array.from(el.querySelectorAll('.dxNotes input:checked')).map(i=>i.value)
        try{
          await apiCall({action:'digest',ids})
          await Promise.all([lookup(),consolidated()])
        }catch(e){report(e)}finally{digest.disabled=false}
      }
    }
    $('#memLookup').onsubmit=e=>{e.preventDefault();lookup().catch(report)}
    $('#memVersion').onchange=()=>lookup().catch(report)
    await lookup()
  }
  return {mount,memory,api,evidenceControls,readControls,receipt,targetBar,setTarget,sameSpec,modelName,editing}
})()
