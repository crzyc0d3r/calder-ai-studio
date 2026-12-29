'use strict'
globalThis.CalderTeams=(()=>{
  const h=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const copy=structuredClone
  const fmt=t=>new Date(t).toLocaleString()
  const number=n=>n==null?'—':Number(n).toLocaleString()
  const ms=n=>n==null?'—':n>999?(n/1000).toFixed(2)+' s':Number(n.toFixed(1))+' ms'
  const opts=(items,value)=>items.map(([k,t])=>`<option value="${h(k)}" ${k===value?'selected':''}>${h(t)}</option>`).join('')
  const status=t=>`<span class="ctState" data-status="${h(t)}">${h(t)}</span>`
  const btn=(act,title,cls='line',attr='')=>`<button type="button" data-ct="${h(act)}" class="${cls}" ${attr}>${h(title)}</button>`
  const json=o=>`<pre>${h(JSON.stringify(o,null,2))}</pre>`
  const api=(project,action,b={})=>CalderDesigner.api('teams',{project,action,...b})
  const kinds={agent:'Agent',delegate:'Delegate',condition:'Branch',team:'Subteam',review:'Review',wait:'Wait'}
  const tools={search:'Document search',graph:'Graph search',record:'Case summary',memory:'Project memory',mcp:'MCP tool'}
  const descriptions={
    search:'Combine keyword and semantic matches from eligible documents.',
    graph:'Follow connections between related records to find evidence.',
    record:'Include the facts for the current case.',
    memory:'Recall up to three matching project notes. Live runs only.',
    mcp:'Query a connected tool with the arguments below. Team workflows only.'
  }
  const rules={supported:'Answer is supported',missing:'No supported answer',contains:'Question contains',visits:'Visits to this step ≥',citations:'Cited sources ≥'}
  let epoch=0,timer,draft
  const agentDrafts=new Map()
  function leave(){clearTimeout(timer);epoch++}
  async function versions(root,project,catalog,switchTo,valid){
    const {targets}=await CalderTargets.api(project,'index')
    if(!valid())return
    const sorted=targets.slice().sort((a,b)=>b.version.localeCompare(a.version))
    const panels={agent:'agents',designer:'graph',flow:'teams'}
    const kinds={agent:'Agent',designer:'Evidence graph',flow:'Team workflow'}
    root.innerHTML=`<section class="ct ctVersions panel">
      <div class="row split">
        <div><h2>Saved versions</h2><small>Open a version to edit a copy. Existing workflows keep their original agent versions.</small></div>
        ${btn('chains','Manage chain presets')}
      </div>
      <div class="row ctFilters">
        <input type="search" aria-label="Find a version" placeholder="Find by name or version ID">
        <select aria-label="Version type">${opts([['','All types'],...Object.entries(kinds)],'')}</select>
        <small role="status"></small>
      </div>
      <div class="ctArchive"></div>
    </section>`
    const search=root.querySelector('input'),filter=root.querySelector('select'),results=root.querySelector('.ctArchive')
    function render(){
      const text=search.value.trim().toLowerCase()
      const rows=sorted.filter(t=>(!filter.value||t.kind===filter.value)&&(t.name+' '+t.id).toLowerCase().includes(text))
      root.querySelector('[role=status]').textContent=rows.length+' of '+sorted.length
      results.innerHTML=rows.map(t=>{
        const panel=panels[t.kind]
        const writers=t.profiles.map(id=>CalderDesigner.modelName(catalog.profiles,id))
        return `<article class="ctVersion" data-version="${h(t.id)}">
          <div><small>${h(kinds[t.kind])} · ${h(fmt(t.version))} · <code title="${h(t.id)}">${h(t.id.slice(0,6))}</code></small>
            <h3>${h(t.name)}</h3><small>${h(writers.join(' / ')||'Offline')}</small>
            ${t.reason?`<small class="ctReason">${h(t.reason)}</small>`:''}</div>
          <div class="row">${btn('open','Open','line',`data-panel="${panel}"`)}
            ${btn('run','Open in Playground','line',t.live_reason?'disabled':'')}
            ${btn('evaluate','Evaluate','line',t.reason?'disabled':'')}</div>
        </article>`
      }).join('')||(sorted.length?'<p class="muted">No matching versions. Try another name or type.</p>':
        `<div class="ctEmpty"><h3>No versions yet</h3><p class="muted">Save an agent, team workflow or evidence graph to use it in Playground and Evaluate.</p>
        <div class="row">${btn('agents','Build an agent','primary')}${btn('teams','Build a workflow')}${btn('graph','Open evidence graph')}</div></div>`)
    }
    search.oninput=filter.onchange=render
    results.closest('.ct').onclick=e=>{
      const b=e.target.closest('[data-ct]')
      if(!b||b.disabled||!valid())return
      const action=b.dataset.ct,id=b.closest('[data-version]')?.dataset.version
      if(!id)return switchTo(action)
      if(action==='open')return show('designer',{panel:b.dataset.panel,targetId:id})
      document.dispatchEvent(new CustomEvent('calder-target',{detail:{id,view:action}}))
    }
    render()
  }
  async function mount(root,project,catalog,pane,initialQuestion,switchTo,{runId,targetId,models}={}){
    const ticket=epoch,valid=()=>ticket===epoch
    const call=(action,b)=>api(project,action,b)
    root.oninput=root.onchange=root.onclick=null
    if(pane==='versions'){
      root.innerHTML='<p class="muted">Loading saved versions…</p>'
      return versions(root,project,catalog,switchTo,valid)
    }
    root.innerHTML='<p class="muted">Loading agents…</p>'
    let index=await call('index')
    if(!valid())return
    const $=s=>root.querySelector(s), all=s=>[...root.querySelectorAll(s)]
    const kind=pane==='teams'?'flow':'agent'
    const list=k=>index.specs.filter(r=>r.kind===k)
    const specOf=id=>index.specs.find(r=>r.id===id)?.spec
    const entries=k=>list(k).map(r=>[r.id,r.spec.name+' · '+r.id.slice(0,5)])
    let aid=list('agent')[0]?.id||'',fid=list('flow')[0]?.id||''
    const key=JSON.stringify([catalog.storage,project])
    let draftAgent=kind==='agent'?agentDrafts.get(key):null
    if(draftAgent?.id&&!specOf(draftAgent.id))draftAgent=null
    if(targetId&&!runId){
      if(!list(kind).some(r=>r.id===targetId)){
        root.innerHTML='<p role="alert">This saved version is unavailable. Choose another version in Builder.</p>'
        return
      }
      if(kind==='agent'){aid=targetId;draftAgent=null}
      else fid=targetId
    }else if(draftAgent)aid=draftAgent.id
    const newAgent=()=>({...copy(index.agent),model:models.agent().models.writer})
    let a=draftAgent?.spec||copy(specOf(aid)||newAgent()),flow=copy(specOf(fid)||index.flow)
    let rawArgs=draftAgent?.rawArgs??JSON.stringify(a.arguments,null,2)
    if(!aid&&draftAgent?.inherit)a.model=models.agent().models.writer
    let question=initialQuestion,source='project',picked='',run,toolsList=[],pending=false,note=''
    if(draft?.project===project&&kind==='flow'&&!runId&&!targetId){
      flow=draft.flow;fid='';draft=null
    }
    let serial=1
    function add(type){
      let id
      do{id='s'+serial++}while(flow.nodes.some(n=>n.id===id))
      const last=flow.nodes.at(-1)
      if(last?.yes==='end')last.yes=id
      const n={kind:type,id,label:'',yes:'end',no:'end'}
      if(type==='agent'||type==='team')n.ref=list(type==='agent'?'agent':'flow')[0]?.id||''
      if(type==='delegate')n.choices=list('agent').slice(0,2).map(r=>r.id)
      if(type==='condition')n.when='supported'
      if(type==='wait')n.seconds=10
      flow.nodes.push(n)
      picked=id
      return n
    }
    function demoFlow(ids){
      flow=copy(index.flow);flow.name='Evidence handoff';fid=''
      const one=add('delegate'),gate=add('condition'),human=add('review'),retry=add('agent')
      one.choices=ids
      gate.yes='end';gate.no=human.id
      human.label='Try a second specialist?';human.no='end';retry.ref=ids[1]
      picked=one.id
    }
    if(!flow.nodes.length&&aid)add('agent')
    picked=flow.nodes[0]?.id
    const input=(label,id,v,extra='')=>`<label>${label}<input id="${id}" value="${h(v)}" ${extra}></label>`
    const select=(label,id,choices,v)=>`<label>${label}<select id="${id}">${opts(choices,v)}</select></label>`
    const field=(label,k,v,limit,rows=2)=>`<label>${label}<textarea rows="${rows}" id="${k}" maxlength="${limit}">${h(v)}</textarea></label>`
    function frame(content){
      root.innerHTML=`<div class="ct"><div id="ctNotice" role="status">${h(note)}</div>${content}</div>`
      note=''
    }
    function updateTarget(){
      const label=id=>CalderDesigner.modelName(index.profiles,id)
      if(kind==='agent'){
        const inherit=!aid&&models.agent().models.writer===a.model
        agentDrafts.set(key,{id:aid,spec:a,rawArgs,inherit})
        const mode=aid&&specOf(aid).model===a.model?'Saved writer':inherit?'Project writer':'Writer'
        let clean=false
        try{clean=!!aid&&CalderDesigner.sameSpec(readAgent(),specOf(aid))}catch{} // Preserve unfinished JSON in the draft.
        CalderDesigner.setTarget(root,mode+' · '+label(a.model),aid,clean)
        if($('[data-ct=use]'))$('[data-ct=use]').disabled=!clean
        if($('#ctPromptPreview')){
          $('#ctPromptPreview').textContent=['Role: '+a.role.trim(),'Personality: '+a.personality.trim(),'Instructions: '+a.instructions.trim()].join('\n\n')
        }
        if($('#ctOrder')){
          $('#ctOrder').innerHTML=a.tools.map((id,i)=>`<li>
            <span>${i+1}</span><b>${h(tools[id])}</b>
            ${[-1,1].map(d=>{
              const up=d===-1
              return btn('move',up?'↑':'↓','line',`aria-label="Move ${tools[id]} ${up?'up':'down'}" data-index="${i}" data-step="${d}" ${a.tools[i+d]?'':'disabled'}`)
            }).join('')}
          </li>`).join('')||'<li>Select at least one tool.</li>'
          $('#ctRetrieval').hidden=!a.tools.some(t=>['search','graph'].includes(t))
        }
        return
      }
      const writers=new Set(),seen=new Set()
      function collect(spec){
        if(!spec){writers.add('Version unavailable');return}
        if(!spec.nodes){writers.add(label(spec.model));return}
        for(const n of spec.nodes){
          for(const id of n.choices||('ref' in n?[n.ref]:[])){
            if(seen.has(id))continue
            seen.add(id)
            collect(specOf(id))
          }
        }
      }
      collect(flow)
      const summary=writers.size?'Saved agent writers · '+[...writers].join(' / '):'Add an agent to choose a writer.'
      CalderDesigner.setTarget(root,summary,fid,CalderDesigner.sameSpec(flow,specOf(fid)))
    }
    function toolEditor(){
      return `<div class="ctTwo">
        <section class="ctForm">
          <div><h3>Allowed tools</h3><small>Choose what this agent can read with the current account’s permissions.</small></div>
          <div class="ctChoices">${Object.entries(tools).map(([id,label])=>{
            const unavailable=id==='mcp'&&!index.mcp
            return `<label class="ctCheck"><input type="checkbox" name="ctTools" value="${id}" ${a.tools.includes(id)?'checked':''} ${unavailable&&!a.tools.includes(id)?'disabled':''}>
              <span>${label}${unavailable?' · unavailable':''}<small>${h(descriptions[id])}</small></span></label>`
          }).join('')}</div>
          <div id="ctMcp" ${a.tools.includes('mcp')?'':'hidden'}>
            ${btn('discover','Discover MCP tools','line',index.mcp?'':'disabled')}
            ${select('Tool','ctMcpTool',[['','Select tool'],...toolsList.map(t=>[t.name,t.name]),...(a.mcp&&!toolsList.some(t=>t.name===a.mcp)?[[a.mcp,a.mcp]]:[])],a.mcp)}
            <div id="ctSchema"></div>
            ${field('Arguments · JSON','ctArgs',rawArgs,6000,4)}
            <small>Use "{{question}}" as a value for the full user question.</small>
          </div>
        </section>
        <aside class="ctForm">
          <div class="ctInset ctForm">
            <div><h3>Call order</h3><small>Tools run in this order. The writer receives up to ten unique sources.</small></div>
            <ol id="ctOrder"></ol>
          </div>
          <div id="ctRetrieval" class="ctForm">
            ${input('Search only records containing','ctFilter',a.filter,'maxlength="120" placeholder="All eligible records"')}
            ${input('Top results per search','ctLimit',a.limit,'type="number" min="1" max="6"')}
          </div>
        </aside>
      </div>`
    }
    function promptEditor(){
      const sources=list('agent').filter(s=>s.id!==aid)
      return `<div class="ctTwo">
        <section class="ctForm">
          ${field('Responsibilities','ctRole',a.role,320)}
          ${input('Personality','ctPersonality',a.personality,'maxlength="180"')}
          ${field('Instructions','ctPrompt',a.instructions,1600,6)}
          ${sources.length?`<div class="ctCopy">
            ${select('Copy prompt from another agent version','ctCopyFrom',[['','Choose a version'],...sources.map(r=>[r.id,r.spec.name+' · '+r.id.slice(0,6)])],'')}
            ${btn('copyPrompt','Copy prompt','line','disabled')}
          </div>`:''}
        </section>
        <aside class="ctForm">
          <div class="ctInset ctForm"><h3>Agent prompt preview</h3><pre id="ctPromptPreview"></pre></div>
          <small>${a.model?'The writer receives these instructions alongside citation rules, the question and eligible evidence.':'The writer is offline. Assign a model in Agents to use these instructions. Offline runs extract passages directly.'}</small>
          <small>The team uses responsibilities and keywords to route questions, including when the writer runs offline.</small>
        </aside>
      </div>`
    }
    function agentEditor(){
      return `<div class="ctTwo"><section class="ctForm">
        ${select('Writer','ctProfile',[['','Offline · extract passages'],...index.profiles.map(p=>[p.id,CalderModels.profileChoice(p)])],a.model)}
        ${input('Temperature','ctTemp',a.temperature,'type="number" min="0" max="1" step=".1"')}
        ${field('Responsibilities','ctRole',a.role,320)}
        ${input('Delegation keywords','ctKeywords',a.keywords,'maxlength="320"')}
        <small>Teams route questions using the agent name, responsibilities and keywords.</small>
      </section>
      <aside class="ctForm">
        <div class="ctInset ctForm"><div class="row split"><h3>Tools · ${a.tools.length}</h3>${btn('tools','Edit tools','line')}</div>
          <p>${h(a.tools.map(id=>tools[id]).join(' → ')||'Select at least one tool.')}</p></div>
        <div class="ctInset ctForm"><div class="row split"><h3>Prompt</h3>${btn('prompts','Edit prompt','line')}</div>
          <div><small>Personality</small><p>${h(a.personality||'Unspecified')}</p></div>
          <div><small>Instructions</small><p class="ctExcerpt">${h(a.instructions||'Add writing instructions.')}</p></div></div>
      </aside></div>`
    }
    function drawAgent(){
      const title=pane==='tools'?'Agent tools':pane==='prompts'?'Agent prompt':aid?'Agent settings':'Create an agent'
      frame(`${CalderDesigner.targetBar}<div class="ctAgents">
        <aside class="panel ctList"><div class="row split"><h2>My agents</h2>${btn('new','+ New')}</div>
        ${list('agent').map(r=>`<button class="ctItem" aria-pressed="${r.id===aid}" data-ct="pickAgent" data-id="${r.id}">
          <span class="ctAvatar">${h(r.spec.name[0])}</span><span>${h(r.spec.name)}<small>${h(CalderDesigner.modelName(index.profiles,r.spec.model))} · ${h(r.id.slice(0,6))}</small></span></button>`).join('')||'<p class="muted">Save your first agent or start with two editable specialists.</p>'}
        ${!aid&&!list('agent').length?btn('starter','Create starter team'):''}
        </aside>
        <div class="panel ctForm">
          <div class="row split"><h2>${title}</h2><div class="row">${aid?btn('use','Use in a workflow'):''}${btn('save',aid?'Save new version':'Save agent','primary')}</div></div>
          ${input('Agent name','ctName',a.name,'maxlength="56"')}
          ${pane==='tools'?toolEditor():pane==='prompts'?promptEditor():agentEditor()}
        </div>
      </div>`)
      if(a.model&&$('#ctProfile')&&!$('#ctProfile').value)$('#ctProfile').add(new Option(CalderDesigner.modelName(index.profiles,a.model),a.model,true,true))
      updateTarget()
      CalderDesigner.editing(pane,aid)
    }
    function readAgent(){
      if(!a.name.trim())throw Error('Enter an agent name.')
      if(!a.role.trim()||!a.instructions.trim())throw Error('Complete the responsibilities and instructions in Prompts.')
      if(!a.tools.length)throw Error('Select at least one tool in Tools.')
      if(!Number.isInteger(a.limit)||a.limit<1||a.limit>6)throw Error('Choose one to six results per search in Tools.')
      if(!Number.isFinite(a.temperature)||a.temperature<0||a.temperature>1)throw Error('Choose a temperature between zero and one in Agents.')
      const result={...a,arguments:{},mcp:''}
      if(a.tools.includes('mcp')){
        if(!a.mcp)throw Error('Select an MCP tool in Tools.')
        result.mcp=a.mcp
        try{result.arguments=JSON.parse(rawArgs)}catch{throw Error('Enter valid JSON arguments in Tools.')}
      }
      return result
    }
    function editAgent(target){
      const fields={ctName:'name',ctProfile:'model',ctRole:'role',ctPersonality:'personality',ctPrompt:'instructions',
        ctKeywords:'keywords',ctTemp:'temperature',ctLimit:'limit',ctFilter:'filter',ctMcpTool:'mcp'}
      const field=fields[target.id]
      if(field)a[field]=target.type==='number'?target.valueAsNumber:target.value
      if(target.id==='ctArgs')rawArgs=target.value
      if(target.name==='ctTools'){
        const id=target.value
        if(target.checked&&!a.tools.includes(id))a.tools.push(id)
        if(!target.checked)a.tools=a.tools.filter(k=>k!==id)
        $('#ctMcp').hidden=!a.tools.includes('mcp')
      }
      if(target.id==='ctCopyFrom')$('[data-ct=copyPrompt]').disabled=!target.value
    }
    function replaceAgent(id){
      let clean=false
      try{clean=CalderDesigner.sameSpec(readAgent(),specOf(aid)||newAgent())}catch{}
      if(!clean&&!confirm('Discard unsaved changes to this agent?'))return
      aid=id;a=copy(specOf(id)||newAgent())
      rawArgs=JSON.stringify(a.arguments,null,2)
      drawAgent()
    }
    function title(n){
      return n.label||specOf(n.ref)?.name||(n.when?rules[n.when]:n.kind==='wait'?'Wait '+n.seconds+' s':kinds[n.kind])
    }
    function diagram(){
      const nodes=flow.nodes
      const y=i=>31+i*85
      const end=y(nodes.length)
      const lines=nodes.map((n,i)=>['yes','no'].map(route=>{
        const to=n[route]
        if(!to||route==='no'&&!['condition','review'].includes(n.kind))return ''
        const j=to==='end'?nodes.length:nodes.findIndex(d=>d.id===to)
        if(j<0)return ''
        const dir=route==='yes'?1:-1
        const color=dir===1?'#52dcca':'#ffb77e'
        const x=dir===1?323:97,lane=x+dir*(21+(i%4)*9)
        const offset=j===i?14:0
        const p=j===i+1&&dir===1?`M210 ${y(i)+29} V${y(j)-34}`:
          `M${x} ${y(i)-offset} H${lane} V${y(j)+offset} H${x+dir*5}`
        return `<path fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" marker-end="url(#ct${route})" d="${p}"/>`
      }).join('')).join('')
      return `<div class="ctMap"><svg aria-hidden="true" viewBox="0 0 420 ${end+32}" preserveAspectRatio="none">
        <defs>${[['yes','#52dcca'],['no','#ffb77e']].map(([r,c])=>`<marker id="ct${r}" refX="4" refY="4" markerWidth="6" markerHeight="6" orient="auto" viewBox="0 0 8 8"><path d="M0 0 8 4 0 8Z" fill="${c}"/></marker>`).join('')}</defs>${lines}</svg>
        ${nodes.map((n,i)=>`<button class="ctNode" aria-pressed="${picked===n.id}" data-ct="pickNode" data-id="${h(n.id)}">
          <small>${i+1} &nbsp; ${kinds[n.kind]}</small><b>${h(title(n))}</b></button>`).join('')}
        <div class="ctEnd">Finish</div></div>`
    }
    const node=()=>flow.nodes.find(r=>r.id===picked)
    function inspector(){
      const n=node()
      if(!n)return '<p>Select a step or add one to the workflow.</p>'
      const targets=[['end','Finish'],...flow.nodes.map((s,i)=>[s.id,(i+1)+' · '+title(s)])]
      const branch=n.kind==='condition'||n.kind==='review'
      return `<div class="row split"><h2>${kinds[n.kind]}</h2>${btn('remove','Remove')}</div>
        ${input(n.kind==='review'?'Review question':'Step label','ctLabel',n.label,'maxlength="80" placeholder="Optional"')}
        ${['agent','team'].includes(n.kind)?select(n.kind==='agent'?'Agent version':'Saved workflow','ctRef',[['','Select version'],...entries(n.kind==='agent'?'agent':'flow')],n.ref):''}
        ${n.kind==='delegate'?`<small>Choose at least two agents. The closest keyword and role match receives the question.</small>${list('agent').map(r=>`<label class="ctCheck"><input type="checkbox" name="ctChoice" value="${r.id}" ${n.choices.includes(r.id)?'checked':''}>${h(r.spec.name)} · ${r.id.slice(0,5)}</label>`).join('')}`:''}
        ${n.kind==='condition'?select('Condition','ctWhen',Object.entries(rules),n.when):''}
        ${['visits','citations','contains'].includes(n.when)?input('Value','ctValue',n.value??'',n.when==='contains'?'maxlength="120"':'type="number" min="1" max="60"'):''}
        ${n.kind==='wait'?input('Delay in seconds','ctSeconds',n.seconds,'type="number" min="1" max="86400"'):''}
        ${select(branch?'If yes':'Continue to','ctYes',targets,n.yes)}
        ${branch?select('If no','ctNo',targets,n.no):''}
        <small>${n.kind==='review'?'Pauses until you choose a branch. This review cannot authorize a business transaction.':'Point to an earlier step to loop. Every visit counts toward the limit.'}</small>`
    }
    function drawFlow(){
      const names=entries('flow')
      const src=[['project','Project records'],['library','Vector library'],...(catalog.rollout?[['rollout','Connected rollout']]:[]),...(catalog.connector?[['connector','External records']]:[])]
      frame(`<div class="ctForm panel ctHeader">
        <div class="row">${select('Workflow version','ctVersions',[['','New workflow'],...names],fid)}${input('Workflow name','ctName',flow.name,'maxlength="56"')}${input('Step limit','ctSteps',flow.limit,'type="number" min="1" max="60"')}
        ${btn('save','Save version')}${btn('new','+ New')}</div>
        ${CalderDesigner.targetBar}
        <div class="row">${select('Source','ctSource',src,source)}${input('Investigation question','ctQuestion',question,'maxlength="320"')}${btn('start','Run team','primary')}</div>
      </div>
      <div class="ctFlow">
        <div class="ctCanvas">
          <div class="row ctBar">${Object.entries(kinds).map(([k,t])=>btn('add','+ '+t,'',`data-kind="${k}"`)).join('')}</div>
          ${flow.nodes.length?`<div class="ctScroll">${diagram()}</div><div class="ctLegend"><span>Continue / yes</span><span>No</span></div>`:
            `<div class="ctZero"><h2>Build your team</h2><p>Add a step above or start with a research agent and a second specialist.</p><div class="row">${btn('builder','Build an agent','line')}${btn('starter','Create starter team','primary')}</div></div>`}
        </div>
        <aside class="panel ctForm" id="ctProperties">${inspector()}</aside>
      </div>
      <div class="panel ctForm ctRuns"><div class="row split"><h2>Team activity</h2><div class="row">
        <select id="ctPast" aria-label="Saved team run">${opts([['','Open a run'],...index.runs.map(r=>[r.id,r.name+' · '+r.status+' · '+fmt(r.created)])],run?.id||'')}</select>${btn('refresh','Refresh')}</div></div>
        <div id="ctTrace"><p class="muted">Run a team to see live steps, citations and reviews.</p></div>
      </div>`)
      updateTarget()
      renderRun()
    }
    function restoreRun(){
      flow=copy(run.root)
      fid=list('flow').find(v=>(!run.origin?.target||v.id===run.origin.target)&&CalderDesigner.sameSpec(v.spec,flow))?.id||''
      question=run.question;source=run.source;picked=flow.nodes[0].id
      drawFlow()
    }
    function renderRun(){
      if(!run||!$('#ctTrace'))return
      const r=run,old=$('#ctGuidance')?.value||''
      const past=$('#ctPast')
      if(!Array.from(past.options).some(o=>o.value===r.id))past.add(new Option(r.root.name+' · '+r.id.slice(0,6),r.id))
      past.value=r.id
      const trail=r.history.map((s,i)=>`<details class="ctStep"><summary>
        <span>${i+1}</span><b>${h(s.agent||s.label||'Interrupted')}</b><small>${h(s.team)} · ${ms(s.ms)}</small>${status(s.matched==null?s.status:s.matched?'yes':'no')}</summary>
        ${s.error?`<p role="alert">${h(s.error)}</p>`:''}
        ${s.answer?`<p>${h(s.answer)}</p>`:''}
        ${s.tools.map(t=>`<div class="ctLine"><b>${h(t.name)}</b> ${h(t.ids.join(', ')||'No matches')} · ${ms(t.ms)}</div>`).join('')}
        ${s.scores?`<p>Delegation scores · ${s.scores.map(d=>h(d.name)+' '+d.score).join(' · ')}</p>`:''}
        <details><summary>Step data</summary>${json(s)}</details></details>`).join('')
      const done=['finished','failed','limited','cancelled'].includes(r.status)
      $('#ctTrace').innerHTML=`<div class="row split"><div><b>${h(r.root.name)} · ${h(r.question)}</b>
        <p class="muted">${h(r.source)} revision ${h(r.version)} · ${r.history.length} steps · ${r.calls} model calls · ${number(r.used)} budgeted tokens · $${r.spent.toFixed(5)}</p></div>
        <div class="row">${status(r.status)}${r.history.length?btn('trace','Inspect trace'):''}${!done?btn('cancel','Cancel run'):btn('restore','Load workflow')}</div></div>
        ${r.status==='sleeping'?`<p>Resumes ${fmt(r.wake*1000)}</p>`:''}
        ${r.active?`<div class="ctFeed"><b>In progress · ${h(r.active.stage)} · ${ms(r.active.elapsed)}</b><pre>${h(r.active.output)}</pre></div>`:''}
        ${r.result.answer?`<article class="ctAnswer"><h3>${r.result.supported?'Supported answer':'Review needed'}</h3><p>${h(r.result.answer)}</p>
           ${r.result.sources.map((d,i)=>`<details><summary>[${i+1}] ${h(d.title)} · ${h(d.id)}${r.result.cited.includes(d.id)?' · Cited':''}</summary><p>${h(d.text)}</p></details>`).join('')}</article>`:''}
        ${r.status==='review'?`<div class="ctDecision"><h3>${h(r.review.label)}</h3>${input('Guidance for the next agent','ctGuidance',old,'maxlength="400"')}<div class="row">${btn('yes','Yes · continue','primary')}${btn('no','No · alternate path')}</div></div>`:''}
        ${r.history.at(-1)?.error?`<p role="alert">${h(r.history.at(-1).error)}</p>`:''}
        <div class="ctTrail">${trail}</div>`
    }
    function problem(e){
      if(!valid())return
      const msg=$('#ctNotice')
      msg.textContent=e.message;msg.setAttribute('role','alert')
      msg.scrollIntoView({block:'nearest'})
    }
    let watchSeq=0
    async function watch(id){
      clearTimeout(timer)
      const seq=++watchSeq
      if(!valid())return
      if(!id){run=null;return drawFlow()}
      const data=await call('get',{id})
      if(!valid()||seq!==watchSeq)return
      run=data;renderRun()
      if(['sleeping','ready','running'].includes(run.status)){
        timer=setTimeout(()=>watch(id).catch(problem),run.status==='sleeping'?1500:380)
      }else{
        index=await call('index')
        if(valid()&&seq===watchSeq){
          $('#ctPast').innerHTML=opts([['','Open a run'],...index.runs.map(r=>[r.id,r.name+' · '+r.status+' · '+fmt(r.created)])],id)
          if(!$('#ctPast').value)$('#ctPast').add(new Option(run.root.name+' · '+id.slice(0,6),id,true,true))
        }
      }
    }
    function formChanged(e){
      const target=e.target,id=target.id,n=node()
      if(id==='ctVersions'){
        fid=target.value;flow=copy(specOf(fid)||index.flow);picked=flow.nodes[0]?.id;drawFlow()
        CalderDesigner.editing(pane,fid)
      }else if(id==='ctPast')watch(target.value).catch(problem)
      else if(id==='ctMcpTool'){
        const item=toolsList.find(t=>t.name===target.value)
        $('#ctSchema').innerHTML=item?`<small>${h(item.description)}</small><details><summary>Input schema</summary>${json(item.inputSchema)}</details>`:''
        const args=Object.fromEntries(Object.entries(item?.inputSchema?.properties||{}).map(([k,v])=>[k,v.default??v.enum?.[0]??(v.type==='boolean'?false:v.type==='integer'?1:'')]))
        rawArgs=$('#ctArgs').value=JSON.stringify(args,null,2)
      }else if(kind==='flow'&&n){
        if(id==='ctRef')n.ref=target.value
        if(id==='ctWhen'){n.when=target.value;delete n.value;$('#ctProperties').innerHTML=inspector()}
        if(target.name==='ctChoice')n.choices=all('[name=ctChoice]:checked').map(i=>i.value)
        if(id==='ctYes')n.yes=target.value
        if(id==='ctNo')n.no=target.value
        if(['ctRef','ctWhen','ctYes','ctNo','ctLabel','ctSeconds'].includes(id)&&$('.ctScroll'))$('.ctScroll').innerHTML=diagram()
      }
    }
    root.onchange=e=>{
      if(!valid())return
      if(kind==='agent')editAgent(e.target)
      formChanged(e);updateTarget()
    }
    root.oninput=e=>{
      if(!valid())return
      if(kind!=='flow'){editAgent(e.target);updateTarget();return}
      const t=e.target,n=node()
      if(t.id==='ctName')flow.name=t.value
      if(t.id==='ctSteps')flow.limit=t.valueAsNumber
      if(t.id==='ctQuestion')question=t.value
      if(t.id==='ctSource')source=t.value
      if(n&&t.id==='ctLabel')n.label=t.value
      if(n&&t.id==='ctSeconds')n.seconds=t.valueAsNumber
      if(n&&t.id==='ctValue')n.value=t.type==='number'?t.valueAsNumber:t.value
      updateTarget()
    }
    async function act(b){
      const action=b.dataset.ct
      if(action==='new'){
        if(kind==='agent')replaceAgent('')
        else{fid='';flow=copy(index.flow);picked='';drawFlow();CalderDesigner.editing(pane,fid)}
      }else if(action==='pickAgent'){
        if(aid!==b.dataset.id)replaceAgent(b.dataset.id)
      }else if(action==='trace')show('chain',{workflowRun:run.id})
      else if(action==='prompts'||action==='tools')switchTo(action)
      else if(action==='move'){
        const i=Number(b.dataset.index),j=i+Number(b.dataset.step)
        const tool=a.tools[i]
        a.tools[i]=a.tools[j];a.tools[j]=tool
        updateTarget()
        $('#ctOrder [data-index="'+j+'"]:enabled')?.focus()
      }else if(action==='copyPrompt'){
        const source=specOf($('#ctCopyFrom').value)
        if(!source||!confirm('Replace the current responsibilities, personality and instructions with this version’s prompt?'))return
        for(const k of ['role','personality','instructions'])a[k]=source[k]
        note='Prompt copied into this draft. Save the agent to keep it.'
        drawAgent()
      }else if(action==='builder')switchTo('agents')
      else if(action==='use'){
        if(!CalderDesigner.sameSpec(readAgent(),specOf(aid)))throw Error('Save these changes before using this version.')
        flow=copy(index.flow);flow.name=a.name+' workflow';add('agent').ref=aid
        draft={project,flow};switchTo('teams')
      }else if(action==='starter'){
        const ids=[]
        for(const spec of [newAgent(),{...newAgent(),name:'Relationship analyst',role:'Follow related records and dependencies.',keywords:'links, dependencies, relationships',tools:['graph']}]){
          ids.push((await call('save',{kind:'agent',spec})).id)
        }
        index=await call('index')
        if(!valid())return
        demoFlow(ids)
        if(kind==='agent'){draft={project,flow};switchTo('teams')}
        else{drawFlow();CalderDesigner.editing(pane,fid)}
      }else if(action==='discover'){
        const out=await call('tools')
        if(!valid())return
        toolsList=out.tools
        const el=$('#ctMcpTool')
        el.innerHTML=opts([['','Select tool'],...toolsList.map(t=>[t.name,t.name])],el.value)
        if(!el.value&&toolsList.length){el.value=toolsList[0].name;el.dispatchEvent(new Event('change',{bubbles:true}))}
      }else if(action==='save'){
        const spec=kind==='agent'?readAgent():flow
        const {id}=await call('save',{kind,spec})
        index=await call('index')
        if(!valid())return
        note=(kind==='agent'?'Agent':'Workflow')+' saved · '+id.slice(0,5)
        if(kind==='agent'){aid=id;a=copy(specOf(id));rawArgs=JSON.stringify(a.arguments,null,2);drawAgent()}
        else{fid=id;flow=copy(specOf(id));drawFlow();CalderDesigner.editing(pane,fid)}
      }else if(action==='add'){
        add(b.dataset.kind);drawFlow()
        $('.ctScroll').scrollTop=$('.ctScroll').scrollHeight
      }else if(action==='pickNode'){
        picked=b.dataset.id
        all('.ctNode').forEach(x=>x.setAttribute('aria-pressed',x===b))
        $('#ctProperties').innerHTML=inspector()
        if(innerWidth<781)$('#ctProperties').scrollIntoView({block:'nearest'})
      }else if(action==='remove'){
        const next=node().yes===picked?'end':node().yes
        flow.nodes=flow.nodes.filter(n=>n.id!==picked)
        for(const n of flow.nodes)for(const k of ['yes','no'])if(n[k]===picked)n[k]=next
        picked=flow.nodes[0]?.id;drawFlow()
      }else if(action==='start'){
        const seen=new Set(),assigned=new Set()
        function collect(spec){
          if(!spec||seen.has(spec))return
          seen.add(spec)
          if(spec.model)assigned.add(spec.model)
          for(const n of spec.nodes||[]){
            if(n.ref)collect(specOf(n.ref))
            for(const id of n.choices||[])collect(specOf(id))
          }
        }
        collect(flow)
        const remote=[...assigned].map(id=>CalderModels.resolveProfile(index.profiles,id)).filter(p=>p&&!p.local)
        if(remote.some(CalderModels.needsConfirmation)&&
          !confirm('This workflow can send your question and source excerpts to remote model providers. Allow for this run?'))return
        const allow_remote=remote.length>0
        const {id}=await call('start',{spec:flow,source,question,allow_remote,connector_revision:catalog.connector_revision,mcp_revision:index.mcp_revision,profile_revision:index.profile_revision})
        if(!valid())return
        await watch(id)
        if(valid())$('#ctTrace').scrollIntoView({block:'start'})
      }else if(action==='refresh'){
        index=await call('index')
        if(!valid())return
        if(run)await watch(run.id)
        else drawFlow()
      }else if(action==='restore'){
        restoreRun()
        root.scrollIntoView({block:'start'})
      }else if(action==='cancel'){
        await call('cancel',{id:run.id});await watch(run.id)
      }else if(action==='yes'||action==='no'){
        await call('continue',{id:run.id,step:run.history.length,accept:action==='yes',guidance:$('#ctGuidance').value})
        await watch(run.id)
      }
    }
    root.onclick=async e=>{
      const b=e.target.closest('[data-ct]')
      if(!valid()||pending||!b)return
      pending=true;b.disabled=true
      $('#ctNotice').textContent=''
      try{await act(b)}catch(err){problem(err)}finally{pending=false;b.disabled=false}
    }
    if(kind==='agent')drawAgent()
    else{
      drawFlow()
      if(runId){
        await watch(runId)
        if(valid()&&run?.id===runId){
          restoreRun()
          $('#ctTrace').scrollIntoView({block:'nearest'})
        }
      }else if(!targetId&&index.runs.length)await watch(index.runs[0].id)
    }
  }
  function monitor(root,project){
    const ticket=epoch
    let days=7,trend='count',cursor=0
    const choices={count:'Runs and steps',p95:'p95 latency',tokens:'Tokens',known:'Known cost',failures:'Failures'}
    root.innerHTML=`<div class="ct"><div class="ctControls row split"><h2>Activity</h2><div class="row"><select aria-label="Trend" id="ctMetric">${opts(Object.entries(choices),trend)}</select><select id="ctRange" aria-label="Date range">${opts([['1','Today'],['7','Last 7 days'],['30','Last 30 days']],String(days))}</select></div></div><div id="ctActivity" aria-live="off">Loading activity…</div></div>`
    const el=root.querySelector('#ctActivity')
    const response=x=>x==null?'—':trend==='p95'?ms(x):trend==='known'?money(x):number(x)
    const money=n=>'$'+Number(n.toFixed(6))
    function chart(data){
      const maximum=Math.max(.000001,...data.map(d=>d[trend]||0))
      return `<div class="ctChart">${data.map(d=>`<div tabindex="0" title="${d.date} · ${response(d[trend])}" aria-label="${d.date} · ${response(d[trend])}"><div style="height:${(d[trend]||0)*100/maximum}%"></div><small>${d.date.slice(5)}<br>${response(d[trend])}</small></div>`).join('')}</div>
        <div class="row split"><small>${data[0].date}</small><small>UTC · ${choices[trend]}</small><small>${data.at(-1).date}</small></div>`
    }
    async function refresh(){
      const count=++cursor
      clearTimeout(timer)
      try{
        const d=await api(project,'monitor',{days})
        if(ticket!==epoch||count!==cursor)return
        const u=d.usage,s=d.summary
        const focused=el.querySelector('.ctChart :focus')
        if(focused){timer=setTimeout(refresh,1600);return}
        const mk=(title,n,detail)=>`<div class="panel"><small>${h(title)}</small><b>${h(n)}</b><small>${h(detail)}</small></div>`
        el.innerHTML=`<div class="ctStats">
          ${mk('Studio executions',number(s.count),s.failures+' failed or limited')}
          ${mk('p95 latency',ms(s.p95),'First output · '+ms(s.first))}
          ${mk('Recorded tokens',number(u.tokens),u.calls+' calls · '+u.unmetered+' unmetered')}
          ${mk('Known API spend',money(u.known),u.unpriced+' unpriced · '+u.errors+' model errors')}</div>
          <div class="ctWatch"><div class="panel ctForm"><h2>${choices[trend]}</h2>${chart(d.series)}</div>
          <div class="ctFeed"><div class="row split"><h2>Live execution</h2><span>${d.active.length} active</span></div>
          ${d.active.map(a=>`<div><b>${h(a.engine)} · ${h(a.stage)}</b><p>${a.events} events · ${ms(a.elapsed)} · First output ${ms(a.first_ms)}</p><pre>${h(a.output)}</pre></div>`).join('')||'<p>No active requests. Start an investigation in another tab to see live activity here.</p>'}
          <small>Refreshes automatically. Signed-in sessions show timing and counts only.</small></div></div>
          <div class="panel ctForm"><h2>Failure analysis</h2>
          ${d.failures.slice(0,6).map(r=>`<div class="ctLine">${h(fmt(r.created))} · ${h(r.engine)} · ${status(r.status)} ${h(r.reason||'Inspect the saved trace for this execution.')}</div>`).join('')}
          ${d.model_errors.slice(0,6).map(r=>`<div class="ctLine">${h(fmt(r.created))} · ${h(r.profile)} · ${h(r.role)} · Model request failed after ${ms(r.ms)}</div>`).join('')}
          ${d.failures.length||d.model_errors.length?'':'<p class="muted">No failures recorded in this period.</p>'}</div>
          <div class="panel ctForm"><h2>Recent executions</h2>
          <div class="ctTable"><table><thead><tr><th>Started</th><th>Engine</th><th>Outcome</th><th>Events</th><th>First output</th><th>Duration</th></tr></thead>
          <tbody>${d.recent.map(r=>`<tr><td>${h(fmt(r.created))}</td><td>${h(r.engine)}</td><td>${status(r.status)}</td><td>${r.events}</td><td>${ms(r.first_ms)}</td><td>${ms(r.ms)}</td></tr>`).join('')}</tbody></table></div>
          <small>Each team step and Studio execution request is measured separately. API spend covers metered chat calls. Latency includes tools and retrieval. Empty days have no latency sample.</small></div>`
        timer=setTimeout(refresh,d.active.length?650:2000)
      }catch(e){if(ticket===epoch)el.textContent=e.message}
    }
    root.onchange=e=>{
      if(e.target.id==='ctRange')days=Number(e.target.value)
      if(e.target.id==='ctMetric')trend=e.target.value
      refresh()
    }
    refresh()
  }
  return {mount,monitor,leave}
})()
