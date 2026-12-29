'use strict'

// Profiles are defined on the server. The browser remembers only selected IDs.
globalThis.CalderModels=(()=>{
  const roles={
    coordinator:['Coordinator','Chooses a permitted tool and receives its result.'],
    writer:['Writer','Drafts structured claims with numbered citations.'],
    reviewer:['Reviewer','Checks supported claims after the rule-based audit.'],
    chain:['Chain writer','Answers from passages selected by the chain.']
  }
  const text=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const money=value=>value==null?'Unknown':value===0?'$0.00':value<.000001?'<$0.000001':'$'+value.toFixed(6)
  const num=value=>value==null?'Unknown':value.toLocaleString('en-US')
  const brief=p=>p.label===p.model?p.model:p.label+' · '+p.model
  const byID=(list,id)=>list.find(p=>p.id===id)
  // LAN chat still uses the remote transport, explicit role selection and
  // profile revision checks. Uploads have a separate confirmation.
  const needsConfirmation=p=>!p.local&&!(p.id==='lmstudio'&&p.trusted_lan===true)
  const idFor=(project,storage)=>'calder-roles-v1-'+storage+project
  function choices(list,project,storage=''){
    const local=list.find(p=>p.local)?.id||''
    const settings={coordinator:local,writer:local,reviewer:local,chain:local}
    let stored
    try{stored=JSON.parse(sessionStorage.getItem(idFor(project,storage))||'null')}catch{}
    if(stored)for(const role of Object.keys(roles)){
      const p=byID(list,stored[role]?.id)
      settings[role]=p&&stored[role].model===p.model&&stored[role].local===p.local?p.id:''
    }
    return settings
  }
  function options(list,selected){
    return '<option value="">Offline · no model</option>'+list.map(p=>`<option value="${text(p.id)}" ${p.id===selected?'selected':''}>${p.local?'':'Remote · '}${text(p.provider)} · ${text(p.label)}</option>`).join('')
  }
  function agentSettings(routing){
    const {coordinator,writer,reviewer}=routing
    return {model:!!(coordinator||writer||reviewer),models:{coordinator,writer,reviewer}}
  }
  function chainSettings(profile){
    return {model:!!profile,profile}
  }
  async function stream(path,body,receive){
    const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...body,stream:true})})
    if(!response.ok)throw Error((await response.json()).detail||'Unable to start the run.')
    const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffer='',run
    for(;;){
      const {value,done}=await reader.read()
      if(done)break
      const lines=(buffer+value).split('\n')
      buffer=lines.pop()
      for(const line of lines){
        const event=JSON.parse(line)
        if(event.type==='failure')throw Error(event.detail)
        if(event.type==='result')run=event.run
        else receive(event)
      }
    }
    if(!run)throw Error('The stream ended without a result. Check saved runs before trying again.')
    return run
  }
  // Only expose the structured draft's text while the rest of its JSON is arriving.
  function draft(content){
    const pieces=[]
    for(const m of content.matchAll(/"text"\s*:\s*"((?:[^"\\]|\\.)*)/g)){
      try{pieces.push(JSON.parse('"'+m[1]+'"'))}catch{}
    }
    return pieces.join('\n')
  }
  function usageLine(m){
    if(!m?.calls)return ''
    return `${m.calls} model call${m.calls===1?'':'s'} · ${num(m.total)} tokens · ${money(m.cost_usd)} API cost`
  }
  function table(m){
    if(!m?.by_role?.length)return '<p class="muted">Run a question with a model to see token usage and API cost here.</p>'
    return `<div class="usageScroll"><table class="usageTable"><thead><tr><th>Role and model</th><th>Calls</th><th>Input</th><th>Output</th><th>API cost</th></tr></thead><tbody>
      ${m.by_role.map(r=>`<tr><td><b>${text(r.role==='hyde'?'HyDE':roles[r.role]?.[0]||r.role)}</b><small>${text(r.model)}</small></td><td>${r.calls}</td><td>${num(r.prompt)}</td><td>${num(r.completion)}</td><td>${money(r.cost_usd)}</td></tr>`).join('')}
      </tbody></table></div>${m.unpriced?`<p class="muted">${m.unpriced} calls have incomplete usage or rates. Priced calls total ${money(m.known_usd)}.</p>`:''}`
  }
  function connection(container,settings,send){
    const form=document.createElement('form')
    form.className='panel space lmConnection'
    form.setAttribute('aria-labelledby','lmTitle')
    form.innerHTML=`<div class="row split">
        <div class="row"><h2 id="lmTitle">LM Studio connection</h2><small>${settings.overridden?'Saved connection':'Server default'} · All projects</small></div>
        ${settings.overridden?'<button type="button" class="lmReset">Use server default</button>':''}
      </div>
      <div class="lmFields">
        <label>Address<input name="host" required maxlength="64" spellcheck="false" autocomplete="off" aria-describedby="lmHint" value="${text(settings.host)}"></label>
        <label>Port<input name="port" type="number" min="1" max="65535" required value="${text(settings.port)}"></label>
        <label>Protocol<select name="scheme"><option value="http">HTTP</option><option value="https">HTTPS</option></select></label>
        <div class="row"><button class="line" value="test">Test connection</button><button class="primary" value="save">Save connection</button></div>
      </div>
      <small id="lmHint"></small>
      <label class="lmPermission" hidden><input name="embeddings" type="checkbox">Allow this server to receive queries, documents and memory notes for embeddings</label>
      <div class="lmMessage" role="status" aria-live="polite"></div>`
    container.prepend(form)
    const {host,port,scheme,embeddings}=form.elements
    const hint=form.querySelector('#lmHint'),message=form.querySelector('.lmMessage')
    const address=()=>host.value.trim().toLowerCase()
    const local=()=>['localhost','127.0.0.1','::1','host.docker.internal'].includes(address())
    scheme.value=settings.scheme
    embeddings.checked=!settings.local&&settings.network_embeddings
    function update(){
      const remote=address()&&!local()
      embeddings.parentElement.hidden=!remote
      hint.textContent=remote
        ?'Choose Remote · LM Studio in Model assignments after saving. '+(scheme.value==='http'?'HTTP sends data unencrypted. Use it only on a trusted private network.':'Public IP addresses require HTTPS.')
        :'In Docker, use host.docker.internal for this computer. For another computer, enter its IP address.'
      message.textContent=''
    }
    update()
    form.oninput=e=>{
      if(e.target!==embeddings)embeddings.checked=false
      host.setCustomValidity('')
      update()
    }
    async function submit(action){
      const remote=!local(),allow=remote&&embeddings.checked
      const body={action:'lmstudio_'+action,revision:settings.revision}
      if(action!=='reset'){
        if(remote&&!/^(?:\d{1,3}\.){3}\d{1,3}$|^[\da-f.]*:[\da-f.]*:[\da-f.:]*$/.test(address())){
          host.setCustomValidity('Enter an IP address, localhost or host.docker.internal without a protocol, port or path.')
          host.reportValidity()
          return
        }
        const confirm=remote&&action==='save'
        if(confirm){
          const target=(address().includes(':')?'['+address()+']':address())+':'+port.valueAsNumber
          const warning=scheme.value==='http'?'HTTP sends this data unencrypted.\n\n':''
          const permission=allow?'Embeddings can send queries, document text and memory notes to this server.':'Network embeddings will stay off.'
          if(!window.confirm(`Save ${scheme.value.toUpperCase()} connection to ${target} for all projects?\n\n${warning}When you select this remote model, chat can send questions, evidence and tool results. ${permission}`))return
        }
        Object.assign(body,{host:address(),port:port.valueAsNumber,scheme:scheme.value,network_embeddings:allow,confirm_network:confirm})
      }
      for(const control of form.elements)control.disabled=true
      message.dataset.state='pending'
      message.textContent=action==='test'?'Checking available models…':action==='save'?'Checking and saving connection…':'Restoring server default…'
      try{
        const result=await send(body)
        if(action!=='test'){location.reload();return}
        message.dataset.state='ok'
        message.textContent=`Connected. Chat · ${result.chat||'Unavailable'} · Embeddings · ${result.embedding||'Unavailable'}. Settings unchanged.`
      }catch(error){
        message.dataset.state='error'
        message.textContent=error.message
      }finally{
        for(const control of form.elements)control.disabled=false
      }
    }
    form.onsubmit=e=>{e.preventDefault();submit(e.submitter?.value||'test')}
    const reset=form.querySelector('.lmReset')
    if(reset)reset.onclick=()=>submit('reset')
  }
  function create(list,storage=''){
    const el=id=>document.getElementById(id)
    const panel=el('streamPanel')
    const status=el('modelLine')
    let key,routing,draftText='',tokenKey='',timer,started
    const select=(role,selected)=>`<label><span><b>${roles[role][0]}</b><small>${roles[role][1]}</small></span><select aria-label="${roles[role][0]} model" data-assignment="${role}">${options(list,selected)}</select></label>`
    const read=parent=>Object.fromEntries([...parent.querySelectorAll('[data-assignment]')].map(s=>[s.dataset.assignment,s.value]))
    const localDefault=list.find(p=>p.local)?.id||''
    function init(project){
      key=project;routing=choices(list,project,storage)
    }
    function save(next){
      routing={...routing,...next}
      const values=Object.fromEntries(Object.entries(routing).map(([role,id])=>{
        const p=byID(list,id)
        return [role,{id,model:p?.model,local:p?.local}]
      }))
      try{sessionStorage.setItem(idFor(key,storage),JSON.stringify(values))}catch{}
    }
    function label(config){
      if(!config?.model)return 'Offline'
      const profiles=config.models?Object.values(config.models):[config.profile||localDefault]
      const selected=[...new Set(profiles.filter(Boolean))].map(id=>byID(list,id))
      if(selected.length>1)return selected.length+' models'
      const p=selected[0]
      return p?p.provider+' · '+p.label:'Model unavailable'
    }
    function authorize(config){
      if(!config?.model)return true
      const profiles=config.models?Object.values(config.models):[config.profile]
      const outside=list.filter(p=>profiles.includes(p.id)&&needsConfirmation(p))
      return !outside.length||window.confirm('Send this run’s question, selected evidence and tool results to '+outside.map(p=>p.provider+' ('+p.label+')').join(', ')+'? The configured provider may charge for usage.')
    }
    function showLine(target,settings,record,go){
      const m=record?.usage
      const ids=m?.by_role?.map(r=>r.model)||[]
      const used=[...new Set(ids)]
      const next=label(settings)
      status.hidden=false
      status.innerHTML=`<div class="modelStrip">
        <button id="chooseModels" title="Change model assignments" class="${settings.model?'enabled':''}"><i></i><span>${text(target)} · ${text(next)}</span> <span aria-hidden="true">⌄</span></button>
        ${m?.calls?`<details><summary>${usageLine(m)}</summary><div><b>Recorded model usage</b>${table(m)}</div></details>`:
          `<small>${record?.id?'No model calls recorded for this run.':settings.model?'Preview uses offline data. Run to call the selected model.':'Local retrieval and source excerpts'}</small>`}
      </div>`
      if(used.length)status.querySelector('summary').title=used.join(' · ')
      el('chooseModels').onclick=go
    }
    function begin(name){
      clearInterval(timer);started=performance.now();draftText='';tokenKey=''
      panel.hidden=false
      panel.innerHTML=`<div class="streamHead"><span class="pulse"></span><b id="streamHeading"></b><span id="streamElapsed"></span></div>
        <div id="streamPath"></div><div id="streamDraft"></div>`
      el('streamHeading').textContent=name
      el('busy').hidden=true
      timer=setInterval(()=>el('streamElapsed').textContent=((performance.now()-started)/1000).toFixed(1)+' s',150)
    }
    function receive(e){
      if(panel.hidden)return
      const {type,name,role}=e
      const heading=el('streamHeading')
      if(type==='step_start')heading.textContent=e.agent+' · '+name
      if(type==='call_start'||type==='start'){
        heading.textContent=e.kind==='model'?((roles[role]?.[0]||'Chain writer')+' · requesting model'):name
        const item=document.createElement('span')
        item.textContent=name
        el('streamPath').append(item)
        item.parentNode.scrollLeft=item.parentNode.scrollWidth
      }
      if(type==='tool_delta'&&e.name)heading.textContent='Coordinator selected '+e.name
      if(type==='delta'){
        const who=role||'chain'
        const id=e.id||who
        if(tokenKey!==id){tokenKey=id;draftText=''}
        draftText+=e.text
        const parsed=draft(draftText)
        heading.textContent=(roles[who]?.[0]||who)+' · '+(who==='reviewer'?'checking claims':'generating')
        if(parsed)el('streamDraft').textContent=parsed
      }
    }
    function finish(){
      clearInterval(timer);panel.hidden=true;panel.replaceChildren()
    }
    function roleForm(values,includeChain){
      return Object.entries(roles).filter(([role])=>includeChain||role!=='chain').map(([role])=>select(role,values[role])).join('')
    }
    async function render(fetchUsage,lmstudio,send){
      const container=el('models'),project=key
      container.innerHTML=`<div class="modelGrid">
        <article class="panel space"><h2>Model assignments</h2>
          <p class="muted">Choose who reasons over this project. Retrieval and citation checks always run in Calder.</p>
          <form id="roleForm">
            <div class="assignments">${roleForm(routing,true)}</div>
            <p id="routeInfo" class="muted"></p>
            <div class="row"><button class="primary">Save choices</button>
              <button id="allLocal" type="button" class="line" ${localDefault?'':'disabled'}>Use local model</button>
              <button id="noModels" type="button">All offline</button></div>
            <p id="savedModels" role="status"></p>
          </form>
          <h3>Configured providers</h3>
          ${list.map(p=>`<div class="provider"><b>${text(p.provider)}</b> · ${p.local?'On this computer':'Remote endpoint'}<div>${text(brief(p))}</div><small>${money(p.input_per_million)} input · ${money(p.output_per_million)} output per million tokens</small></div>`).join('')||'<p class="muted">No chat model configured. With Docker Desktop, start the LM Studio server, load one chat model and refresh after 10 seconds.</p>'}
          <details><summary>Connect a provider</summary><p>Docker Desktop checks LM Studio on the host, normally on port 1234. To choose specific models, set <code>CALDER_MODEL</code> and <code>CALDER_EMBED_MODEL</code> in <code>.env</code> and run <code>docker compose up -d workspace</code>. With Python, set the model variables in your terminal before starting Calder. Use <code>CALDER_OLLAMA_MODEL</code> for local Ollama or <code>CALDER_PROVIDERS_JSON</code> for other compatible servers and rates. Keys stay on the server.</p></details>
        </article>
        <article class="panel space"><div class="row split"><h2>Usage and cost</h2><button id="reloadUsage" class="line">Refresh</button></div>
          <p class="muted">Saved runs for this project and browser. Reused steps count once. Unsaved attempts and hardware costs are excluded.</p>
          <div id="ledger" aria-live="polite"></div></article>
      </div>`
      if(lmstudio)connection(container,lmstudio,send)
      const form=el('roleForm')
      function pending(){
        const assignments=read(form)
        const remote=list.filter(p=>!p.local&&Object.values(assignments).includes(p.id))
        el('routeInfo').textContent=remote.some(needsConfirmation)?
          'Remote providers receive selected records and may incur charges. You will confirm before running.':
          remote.length?'Questions and selected evidence go to your configured LM Studio server without another prompt.':
          'Choices apply to new runs in this tab. Paused runs keep their original settings.'
        el('savedModels').textContent=''
      }
      form.onchange=pending
      for(const [id,val] of [['allLocal',localDefault],['noModels','']])el(id).onclick=()=>{
        form.querySelectorAll('select').forEach(s=>s.value=val);pending()
      }
      form.onsubmit=e=>{
        e.preventDefault()
        save(read(form))
        el('savedModels').textContent='Saved for this project in this tab.'
      }
      pending()
      const ledger=el('ledger')
      async function refresh(){
        ledger.textContent='Reading usage…'
        try{
          const m=await fetchUsage()
          if(key!==project||!ledger.isConnected)return
          const max=Math.max(1,...m.recent.map(r=>r.total??0))
          ledger.innerHTML=`<div class="modelTotals"><div>Model calls<b>${num(m.calls)}</b></div><div>Tokens<b>${num(m.total)}</b></div><div>API cost<b>${money(m.cost_usd)}</b></div></div>
            ${table(m)}
            ${m.runs?`<h3>Recent activity</h3>${m.recent.map(row=>`<div class="meterRow"><div><b>${text(row.engine)} · ${text(row.id.slice(0,7))}</b><small>${new Date(row.created).toLocaleString()}</small></div><div class="meterBar" title="Input and output tokens"><i style="width:${100*(row.prompt||0)/max}%"></i><i style="width:${100*(row.completion||0)/max}%"></i></div>
              <span>${num(row.total)} tokens<small>${money(row.cost_usd)}</small></span></div>`).join('')}
              <p class="tokLegend">Input <span>Output</span></p>`:''}`
        }catch(e){ledger.textContent=e.message}
      }
      el('reloadUsage').onclick=refresh
      await refresh()
    }
    return {init,render,save,showLine,roleForm,read,authorize,label,begin,receive,finish,
      agent:()=>agentSettings(routing),chain:()=>chainSettings(routing.chain),
      options:value=>options(list,value)}
  }
  return {create,usageLine,choices,options,agentSettings,chainSettings,stream,draft,needsConfirmation}
})()
