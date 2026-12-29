'use strict'

// Profiles are defined on the server. The browser remembers only selected IDs.
globalThis.CalderModels=(()=>{
  const roles={
    coordinator:['Coordinator','Chooses a permitted tool and receives its result.'],
    writer:['Writer','Writes a cited answer from the available evidence.'],
    reviewer:['Reviewer','Checks supported claims after the rule-based audit.'],
    chain:['Chain writer','Answers from passages selected by the chain.']
  }
  const text=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const money=value=>value==null?'Unknown':value===0?'$0.00':value<.000001?'<$0.000001':'$'+value.toFixed(6)
  const num=value=>value==null?'Unknown':value.toLocaleString('en-US')
  const brief=p=>p.model&&p.label!==p.model?p.label+' · '+p.model:p.label
  const profileName=p=>(p.local?'':'Remote · ')+p.provider+' · '+brief(p)
  const studioID=id=>/^lmstudio(?:-[a-f0-9]{16,})?$/.test(id)
  function resolveProfile(list,id){
    const direct=list.find(p=>p.id===id)
    if(direct||!studioID(id))return direct
    // A saved workflow keeps its instance ID even when only that model is loaded.
    return list.find(p=>p.id==='lmstudio'&&p.instance_id===id)
  }
  function defaultLocal(list){
    const local=list.filter(p=>p.local)
    return local.find(p=>p.primary===true)?.id||(local.length===1?local[0].id:'')
  }
  function distinctProfiles(list){
    // The server primary alias shares its policy with the pinned instance.
    const primary=list.find(p=>p.primary&&studioID(p.id)&&p.id!=='lmstudio')
    return primary?list.filter(p=>p.id!=='lmstudio'||p.model!==primary.model):list
  }
  function savedProfile(list,id,model,local){
    if(!id)return ''
    const same=p=>p.model===model&&p.local===local
    const current=resolveProfile(list,id)
    if(current&&same(current))return current.id
    // LM Studio changes between a single-model alias and per-instance IDs.
    // Never follow a reassigned alias to a different model or destination type.
    if(id!=='lmstudio'||!model)return ''
    const matches=list.filter(p=>studioID(p.id)&&p.id!==id&&same(p))
    return matches.length===1?matches[0].id:''
  }
  // LAN chat still uses the remote transport, explicit role selection and
  // profile revision checks. Uploads have a separate confirmation.
  const needsConfirmation=p=>!p.local&&!(studioID(p.id)&&p.trusted_lan===true)
  const effortLabels={none:'Off',on:'On',minimal:'Minimal',low:'Low',medium:'Medium',high:'High',xhigh:'Extra high',max:'Maximum'}
  const toolModes={auto:'Provider default',parallel:'Parallel',serial:'One at a time'}
  const toolChoices={auto:'Automatic',required:'Required'}
  const writing={claims:'Cited claims',quote:'Direct quotations'}
  const onOff={true:'On',false:'Off'}
  const sampling={
    temperature:['Temperature',0,2],top_p:['Top p',0,1],top_k:['Top k',0,100000,true],
    min_p:['Min p',0,1],frequency_penalty:['Frequency penalty',-2,2],
    presence_penalty:['Presence penalty',-2,2],repetition_penalty:['Repetition penalty',0,2],
    seed:['Seed',0,2147483647,true],max_tokens:['Max tokens',1,131072,true]
  }
  const urlModes={base:'Base URL',exact:'Exact endpoint'}
  const outputModes={schema:'JSON schema',json:'JSON object',prompt:'Prompt only'}
  const headerModes={bearer:'Bearer token','api-key':'api-key','x-api-key':'x-api-key',custom:'Custom header'}
  const reservedHeaders=new Set(['host','connection','proxy','cookie','set-cookie','transfer-encoding','te',
    'trailer','upgrade','keep-alive','expect','origin','referer','user-agent','accept','forwarded','via','range',
    'x-http-method-override','x-original-url','x-rewrite-url','x-http-method','x-method-override'])
  function requestURL(d){
    if(!d.base_url)return ''
    if(d.url_mode==='exact')return d.base_url
    const [path,query]=d.base_url.split('?')
    const base=path.replace(/\/+$/,'')
    return base+(base.endsWith('/chat/completions')?'':'/chat/completions')+(query?'?'+query:'')
  }
  function sameEndpoint(a,b){
    return a&&b&&requestURL(a)===requestURL(b)
  }
  function sameAuth(a,b){
    return sameEndpoint(a,b)&&(a.auth_header||'Authorization')===(b.auth_header||'Authorization')&&
      (a.auth_scheme||'bearer')===(b.auth_scheme||'bearer')
  }
  function reasoningLevels(p){
    const allowed=p.reasoning_options
    const levels={default:'Provider default'+(p.reasoning_default?' · On':'')}
    for(const [key,value] of Object.entries(effortLabels)){
      if(key==='on'&&!allowed?.includes('on'))continue
      if(!allowed?.length||allowed.includes(key)||(key==='none'&&allowed.includes('off')))levels[key]=value
    }
    return levels
  }
  function policySummary(p){
    if(p?.policy_error)return p.policy_error
    const cfg=p?.policy
    if(!cfg)return ''
    const effort=effortLabels[cfg.reasoning_effort]?.toLowerCase()||(p.reasoning_default?'on':'default')
    const extra=effort!=='off'&&effort!=='default'&&cfg.reasoning_tokens?' (+'+num(cfg.reasoning_tokens)+' tokens)':''
    const tools=cfg.parallel_tools==='parallel'?'Parallel tools':cfg.parallel_tools==='serial'?'Serial tools':'Default tools'
    const tuning=['temperature','top_p','top_k'].filter(key=>cfg[key]!=null).map(key=>sampling[key][0]+' '+cfg[key])
    return ['Reasoning '+effort+extra,...tuning,cfg.omit_temperature?'No temperature':'',cfg.stream===false?'Streaming off':'',
      tools+(cfg.tool_choice==='required'?' required':''),writing[cfg.writer_mode]].filter(Boolean).join(' · ')
  }
  const profileChoice=p=>[profileName(p),policySummary(p)].filter(Boolean).join(' · ')
  const idFor=(project,storage)=>'calder-roles-v1-'+storage+project
  function choices(list,project,storage=''){
    const local=defaultLocal(list)
    const settings={coordinator:local,writer:local,reviewer:local,chain:local}
    let stored
    try{stored=JSON.parse(sessionStorage.getItem(idFor(project,storage))||'null')}catch{}
    if(stored)for(const role of Object.keys(roles)){
      const saved=stored[role]
      settings[role]=savedProfile(list,saved?.id,saved?.model,saved?.local)
    }
    return settings
  }
  function options(list,selected){
    return '<option value="">Offline · no model</option>'+list.map(p=>`<option value="${text(p.id)}" title="${text(profileChoice(p))}" ${p.id===selected?'selected':''}>${text(profileChoice(p))}</option>`).join('')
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
  function canReload(container,form){
    const other=[...container.querySelectorAll('form[data-changed]')].some(f=>f!==form)
    return !other||window.confirm('Saving reloads this page. Discard unsaved changes in the other model forms?')
  }
  function connection(container,settings,send,list,revision){
    const form=document.createElement('form')
    form.className='panel space lmConnection'
    form.setAttribute('aria-labelledby','lmTitle')
    form.innerHTML=`<div class="row split">
        <div class="row"><h2 id="lmTitle">LM Studio connection</h2><small>${settings.overridden?'Saved connection':'Server default'} · All projects</small></div>
        <div class="row">
          <label class="lmDiscovery"><input type="checkbox" name="discover" role="switch" ${settings.discover?'checked':''}>Automatic discovery</label>
          ${settings.overridden?'<button type="button" class="lmReset">Use server default</button>':''}
        </div>
      </div>
      <div class="lmFields">
        <label>Address<input name="host" required maxlength="64" spellcheck="false" autocomplete="off" aria-describedby="lmHint" value="${text(settings.host)}"></label>
        <label>Port<input name="port" type="number" min="1" max="65535" required value="${text(settings.port)}"></label>
        <label>Protocol<select name="scheme"><option value="http">HTTP</option><option value="https">HTTPS</option></select></label>
        <div class="row"><button class="line" value="test">Test connection</button><button class="primary" value="save">Save connection</button></div>
      </div>
      <small id="lmHint"></small>
      <div class="lmPrimary">
        <label>Primary chat model<select name="chat_model" aria-describedby="lmModelHint"></select></label>
        <small id="lmModelHint">Test the connection to list models. Automatic selects a model only when there’s one. With several, choose a primary for HyDE and assign roles below.</small>
      </div>
      <label class="lmPermission" hidden><input name="embeddings" type="checkbox">Allow network retrieval. Send queries, documents and memory notes for embeddings, and questions for HyDE on a trusted private network.</label>
      <div class="lmMessage" role="status" aria-live="polite"></div>`
    container.prepend(form)
    const {host,port,scheme,embeddings,discover,chat_model:chat}=form.elements
    const hint=form.querySelector('#lmHint'),message=form.querySelector('.lmMessage')
    const address=()=>host.value.trim().toLowerCase()
    const local=()=>['localhost','127.0.0.1','::1','host.docker.internal'].includes(address())
    scheme.value=settings.scheme
    embeddings.checked=!settings.local&&settings.network_embeddings
    function showModels(names,selected=''){
      const ids=[...new Set(names.filter(Boolean))]
      const automatic=ids.length===1?'Automatic · '+ids[0]:ids.length?'Automatic · No primary':'Automatic'
      chat.replaceChildren(new Option(automatic,''),...ids.map(id=>new Option(id,id)))
      if(selected&&!ids.includes(selected))chat.add(new Option('Unavailable · '+selected,selected))
      chat.value=selected
    }
    const currentModels=settings.chats??list.filter(p=>studioID(p.id)).map(p=>p.model)
    showModels(currentModels,settings.chat_model)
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
      if(e.target===discover)return
      form.dataset.changed='true'
      if([host,port,scheme].includes(e.target)){
        embeddings.checked=false
        showModels([])
      }
      host.setCustomValidity('')
      update()
    }
    discover.onchange=async()=>{
      if(!canReload(container,null)){discover.checked=settings.discover;return}
      for(const control of form.elements)control.disabled=true
      message.dataset.state='pending'
      message.textContent='Updating automatic discovery…'
      try{
        await send({action:'model_discovery_save',discover:discover.checked,profile_revision:revision})
        location.reload()
      }catch(error){
        discover.checked=settings.discover
        for(const control of form.elements)control.disabled=false
        message.dataset.state='error'
        message.textContent=error.message
      }
    }
    async function submit(action){
      const remote=!local(),allow=remote&&embeddings.checked
      const body={action:'lmstudio_'+action,revision:settings.revision}
      if(action!=='test'&&!canReload(container,form))return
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
          const permission=allow?'Embeddings can send queries, document text and memory notes to this server. On a trusted private network, HyDE can also send questions.':'Network retrieval will stay off.'
          if(!window.confirm(`Save ${scheme.value.toUpperCase()} connection to ${target} for all projects?\n\n${warning}When you select this remote model, chat can send questions, evidence and tool results. ${permission}`))return
        }
        Object.assign(body,{host:address(),port:port.valueAsNumber,scheme:scheme.value,
          chat_model:chat.value,network_embeddings:allow,confirm_network:confirm})
      }
      for(const control of form.elements)control.disabled=true
      message.dataset.state='pending'
      message.textContent=action==='test'?'Checking available models…':action==='save'?'Checking and saving connection…':'Restoring server default…'
      try{
        const result=await send(body)
        if(action!=='test'){location.reload();return}
        const chats=result.chats||[]
        showModels(chats,chat.value)
        message.dataset.state='ok'
        message.textContent=`Connected. ${chats.length} chat model${chats.length===1?'':'s'} · Embeddings · ${result.embedding||'Unavailable'}. Settings unchanged.`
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
  function pick(label,key,choices,selected){
    const options=Object.entries(choices).map(([value,name])=>`<option value="${text(value)}" ${value===String(selected)?'selected':''}>${text(name)}</option>`)
    return `<label>${label}<select name="${key}">${options.join('')}</select></label>`
  }
  function policyFields(p){
    const cfg=p.policy||{}
    function numeric(key){
      const [label,min,max,integer]=sampling[key]
      return `<label>${label}<input type="number" name="${key}" min="${min}" max="${max}" step="${integer?'1':'any'}" placeholder="Default" value="${text(cfg[key])}"></label>`
    }
    return `<div class="policyFields">
      ${numeric('temperature')}${numeric('top_p')}${numeric('top_k')}
      ${pick('Streaming','stream',onOff,cfg.stream??true)}
      ${pick('Reasoning depth','reasoning_effort',reasoningLevels(p),cfg.reasoning_effort||'default')}
      <label>Extra reasoning tokens<input name="reasoning_tokens" type="number" min="0" max="32768" required value="${text(cfg.reasoning_tokens??2048)}"></label>
    </div>
    <label class="policyCheck"><input type="checkbox" name="omit_temperature" ${cfg.omit_temperature?'checked':''}>Omit temperature for providers that reject it</label>
    <small>Temperature overrides the workflow value. Other blank fields keep their defaults. Choose Off to disable reasoning or a depth to enable it.</small>
    <details class="policyGroup"><summary>Sampling and token limits</summary>
      <div class="policyFields">${numeric('min_p')}${numeric('seed')}${numeric('max_tokens')}
        ${numeric('frequency_penalty')}${numeric('presence_penalty')}${numeric('repetition_penalty')}</div>
      <small>Max tokens replaces the base allowance before adding extra reasoning tokens. Top p and repetition penalty must be greater than zero.</small>
    </details>
    <details class="policyGroup"><summary>Tools and writing</summary>
      <div class="policyFields">${pick('Tool calls','parallel_tools',toolModes,cfg.parallel_tools||'auto')}
        ${pick('Tool choice','tool_choice',toolChoices,cfg.tool_choice||'auto')}
        ${pick('Writer style','writer_mode',writing,cfg.writer_mode||'claims')}</div>
      <small>Tool settings apply to calls that offer tools.</small>
    </details>`
  }
  function readPolicy(data){
    const result={reasoning_effort:data.get('reasoning_effort'),reasoning_tokens:Number(data.get('reasoning_tokens')),
      parallel_tools:data.get('parallel_tools'),tool_choice:data.get('tool_choice'),writer_mode:data.get('writer_mode'),
      stream:data.get('stream')==='true',omit_temperature:data.has('omit_temperature')}
    for(const key of Object.keys(sampling))result[key]=data.get(key)?Number(data.get(key)):null
    return result
  }
  function watchForm(form){
    const status=form.querySelector('[role=status]')
    form.addEventListener('input',event=>{
      form.dataset.changed='true'
      status.textContent=''
      const field=event.target
      if(['top_p','repetition_penalty'].includes(field.name))field.setCustomValidity(field.valueAsNumber===0?'Enter a value greater than zero or leave it blank.':'')
    })
    const {temperature,omit_temperature}=form.elements
    const toggleTemp=()=>{temperature.disabled=omit_temperature.checked}
    omit_temperature.onchange=toggleTemp
    toggleTemp()
    form.onreset=()=>{
      temperature.disabled=omit_temperature.defaultChecked
      delete form.dataset.changed
      status.textContent=''
      for(const field of form.elements)field.setCustomValidity('')
    }
    form.addEventListener('invalid',event=>{
      for(let section=event.target.closest('details');section;section=section.parentElement.closest('details'))section.open=true
    },true)
  }
  async function changeProfile(container,form,send,body,message){
    if(!canReload(container,form))return
    const status=form.querySelector('[role=status]')
    const key=form.querySelector('[data-session-key]')
    if(key&&!key.disabled&&key.value){
      body.api_key=key.value
      key.value=''
    }
    const controls=[...form.elements].filter(c=>!c.disabled)
    for(const control of controls)control.disabled=true
    status.dataset.state='pending'
    status.textContent=message
    try{
      await send(body)
      const dialog=form.closest('dialog')
      if(dialog){form.replaceChildren();dialog.remove()}
      location.reload()
    }catch(error){
      status.dataset.state='error'
      status.textContent=body.api_key?error.message.replaceAll(body.api_key,'[hidden]')+' Enter the key again to retry.':error.message
      for(const control of controls)control.disabled=false
      status.scrollIntoView({block:'nearest'})
    }finally{
      delete body.api_key
    }
  }
  function profileCard(p,editable,credentials){
    const rates=`${money(p.input_per_million)} input · ${money(p.output_per_million)} output per million tokens`
    const heading=`${text(profileName(p))}${p.primary?' · Primary':''}`
    if(!editable||!p.policy)return `<div class="provider"><b>${heading}</b><small>${text(policySummary(p))}</small><small>${text(rates)}</small></div>`
    const binding=p.definition?.credential
    const missing=binding==='@session'?!p.key_ready:binding&&!credentials.some(c=>c.id===binding&&c.configured&&sameAuth(c,p.definition))
    return `<details class="provider">
      <summary>${heading}<small>${text(policySummary(p))}</small>
        ${missing?`<small class="warning">${binding==='@session'?'Edit this model to enter a new API key.':'Configure the server credential before running.'}</small>`:''}</summary>
      <form class="modelPolicy" data-profile="${text(p.id)}" aria-label="${text(profileName(p))} settings">
        ${p.definition?`<div class="profileMeta"><small>${text(requestURL(p.definition))}</small>
          <div class="row"><button type="button" class="line" data-operation="test">Test connection</button>
            <button type="button" class="line" data-operation="edit">Edit</button>
            <button type="button" class="line" data-operation="duplicate">Duplicate</button>
            <button type="button" class="removeProfile" data-operation="remove">Remove</button></div>
          <div class="lmMessage profileProbe" aria-live="polite"></div></div>`:''}
        ${policyFields(p)}
        <small>${text(rates)}</small>
        <div class="row"><button class="primary">Save model settings</button><button type="reset">Undo changes</button></div>
        <div role="status" class="lmMessage"></div>
      </form>
    </details>`
  }
  function profileEditor(container,send,revision,credentials,mode,p={}){
    const edit=mode==='edit',duplicate=mode==='duplicate',d=p.definition||{}
    const bindings={'':'No credential','@session':'API key until server restart',
      ...Object.fromEntries(credentials.map(c=>[c.id,'Server · '+c.label+(c.configured?'':' · Key missing')]))}
    const headerMode=d.auth_scheme!=='raw'?'bearer':['api-key','x-api-key'].includes(d.auth_header)?d.auth_header:'custom'
    if(d.credential&&!Object.hasOwn(bindings,d.credential))bindings[d.credential]='Unavailable credential'
    const dialog=document.createElement('dialog')
    dialog.className='profileEditor'
    dialog.setAttribute('aria-labelledby','profileTitle')
    dialog.innerHTML=`<form autocomplete="off">
      <div class="paneltop"><h2 id="profileTitle">${edit?'Edit model':duplicate?'Duplicate model':'Add model'}</h2></div>
      <div class="profileBody">
        <p>Save a Chat Completions model for all projects. Calder won’t contact the provider when you save.</p>
        <div class="policyFields">
          <label>Provider<input name="provider" maxlength="512" placeholder="Defaults to server name" value="${text(d.provider)}"></label>
          <label>Display name<input name="label" maxlength="512" placeholder="Defaults to model ID" value="${text(duplicate?d.label.slice(0,507)+' copy':d.label)}"></label>
          <label class="full">Model ID<input required name="model" maxlength="512" spellcheck="false" placeholder="Any model ID accepted by your server" value="${text(d.model)}"></label>
          <div class="full endpointFields">
            ${pick('URL type','url_mode',urlModes,d.url_mode||'base')}
            <label>Server URL<input required name="base_url" type="url" maxlength="1024" spellcheck="false" aria-describedby="requestURL" value="${text(d.base_url)}"></label>
          </div>
          <small class="full requestPreview" id="requestURL" aria-live="polite"></small>
          <div class="full">${pick('Authentication','credential',bindings,d.credential||'')}</div>
          <div class="full policyFields profileAuth" hidden>
            ${pick('Key header','header_mode',headerModes,headerMode)}
            <label>Custom header name<input name="custom_header" required maxlength="80" spellcheck="false" placeholder="X-Access-Token" value="${text(headerMode==='custom'?d.auth_header:'')}"></label>
            <label class="full">API key<input type="password" data-session-key autocomplete="new-password" spellcheck="false" maxlength="8192" aria-describedby="bindingHint"></label>
          </div>
        </div>
        <small id="bindingHint" class="bindingHint"></small>
        <details class="policyGroup"><summary>Pricing and API options</summary>
          <div class="policyFields">
            <label>Input USD per million tokens<input type="number" name="input_per_million" min="0" max="1000000000" step="any" placeholder="Unknown" value="${text(d.input_per_million)}"></label>
            <label>Output USD per million tokens<input type="number" name="output_per_million" min="0" max="1000000000" step="any" placeholder="Unknown" value="${text(d.output_per_million)}"></label>
            ${pick('Token limit field','max_tokens_field',{max_tokens:'max_tokens',max_completion_tokens:'max_completion_tokens'},d.max_tokens_field||'max_tokens')}
            ${pick('Request usage when streaming','stream_usage',onOff,d.stream_usage??true)}
            <div class="full">${pick('Structured responses','output_mode',outputModes,d.output_mode||'schema')}</div>
          </div>
          <small>Leave unknown rates blank. Use zero for a free model. Choose Prompt only if the server rejects structured response formats.</small>
        </details>
        <details class="policyGroup"><summary>Generation and reasoning</summary>${policyFields(p)}</details>
      </div>
      <div class="profileFooter"><div role="status" class="lmMessage"></div>
        <div class="row"><button class="primary">Save model</button><button type="button" data-cancel>Cancel</button></div>
      </div>
    </form>`
    container.append(dialog)
    const form=dialog.querySelector('form')
    const {credential,base_url:base,url_mode:urlMode,provider,header_mode:header,custom_header:custom}=form.elements
    const hint=form.querySelector('.bindingHint'),preview=form.querySelector('.requestPreview')
    const key=form.querySelector('[data-session-key]')
    function checkBinding(){
      const binding=credentials.find(c=>c.id===credential.value)
      const session=credential.value==='@session'
      const address=base.value.trim(),exact=urlMode.value==='exact'
      const endpoint={base_url:address,url_mode:urlMode.value,
        auth_header:binding?.auth_header||'Authorization',auth_scheme:binding?.auth_scheme||'bearer'}
      if(session&&header.value!=='bearer'){
        endpoint.auth_header=header.value==='custom'?custom.value.trim():header.value
        endpoint.auth_scheme='raw'
      }
      const invalid=credential.value&&!session&&!sameEndpoint(binding,endpoint)
      credential.setCustomValidity(invalid?'Choose a credential bound to this exact address or select No credential.':'')
      hint.classList.toggle('warning',!!invalid||binding?.configured===false)
      form.querySelector('.profileAuth').hidden=!session
      header.disabled=key.disabled=!session
      custom.disabled=custom.parentElement.hidden=!session||header.value!=='custom'
      const name=custom.value.toLowerCase()
      const invalidName=!/^[a-z][a-z0-9-]{0,79}$/.test(name)||reservedHeaders.has(name)||/^(content-|proxy-|x-forwarded-|sec-|accept-)/.test(name)
      custom.setCustomValidity(!custom.disabled&&invalidName?'Choose a non-reserved header with letters, digits and hyphens.':'')
      const keep=session&&edit&&d.credential==='@session'&&p.key_ready&&sameAuth(d,endpoint)
      key.required=session&&!keep
      key.placeholder=keep?'Leave blank to keep the saved key':'Enter the API key'
      if(invalid)hint.textContent=binding?'This credential requires '+urlModes[binding.url_mode||'base']+' and '+binding.base_url+'.':'Choose an available credential or select No credential.'
      else if(binding?.configured===false)hint.textContent='You can save now. Configure this credential on the server before running.'
      else if(binding)hint.textContent='The server sends this credential in the '+endpoint.auth_header+' header.'
      else if(session)hint.textContent=(keep?'The current key is active. ':duplicate?'Enter a new key for this copy. ':'')+'Calder keeps the key in server memory until restart. Changing the address or header requires a new key.'
      else hint.textContent='Choose a server credential or enter a temporary key if your endpoint requires authentication.'
      base.placeholder=exact?'https://api.example.com/v1/chat/completions':'https://api.example.com/v1'
      let error=''
      if(address){
        try{
          const url=new URL(address)
          if(!['http:','https:'].includes(url.protocol)||url.username||url.password||/[\s\\#@%]/.test(address))error='Use an HTTP or HTTPS URL without credentials, escapes or a fragment.'
          else if([...url.searchParams.keys()].some(k=>!/^(?:(?:api[-_]?)?version|v)$/i.test(k)))error='Only API version parameters are allowed in the URL.'
          else if(session&&url.protocol==='http:'&&!['localhost','host.docker.internal','[::1]'].includes(url.hostname)&&!/^127\.\d+\.\d+\.\d+$/.test(url.hostname))error='Use HTTPS to send an API key outside this computer.'
        }catch{error='Enter a valid server URL.'}
      }
      base.setCustomValidity(error)
      preview.classList.toggle('warning',!!error)
      preview.textContent=error||(address?'Request URL · '+requestURL(endpoint):exact?'Calder uses the full URL exactly as entered.':'Calder appends /chat/completions to this URL.')
      return endpoint
    }
    watchForm(form)
    function update(event){
      const field=event.target
      if(field===base&&/\/chat\/completions\/?(?:[?#]|$)/i.test(base.value.trim()))urlMode.value='exact'
      if(field===credential){
        const binding=credentials.find(c=>c.id===credential.value)
        if(binding&&!base.value.trim()){
          base.value=binding.base_url
          urlMode.value=binding.url_mode||'base'
        }
      }
      key.value=''
      checkBinding()
    }
    base.oninput=custom.oninput=urlMode.onchange=credential.onchange=header.onchange=update
    checkBinding()
    form.querySelector('[data-cancel]').onclick=()=>dialog.close()
    dialog.oncancel=event=>{if(form.querySelector('button.primary').disabled)event.preventDefault()}
    dialog.onclose=()=>{key.value='';dialog.remove()}
    form.onsubmit=event=>{
      event.preventDefault()
      const endpoint=checkBinding()
      if(!form.reportValidity())return
      const data=new FormData(form)
      const definition={...endpoint,credential:credential.value,model:data.get('model').trim(),
        provider:provider.value.trim()||new URL(endpoint.base_url).hostname,
        label:data.get('label').trim()||data.get('model').trim(),
        output_mode:data.get('output_mode'),max_tokens_field:data.get('max_tokens_field'),
        stream_usage:data.get('stream_usage')==='true'}
      for(const name of ['input_per_million','output_per_million'])definition[name]=data.get(name)===''?null:Number(data.get(name))
      changeProfile(container,form,send,{action:'model_profile_save',profile:edit?p.id:'',profile_revision:revision,
        definition,policy:readPolicy(data)},'Saving model…')
    }
    dialog.showModal()
    provider.focus()
  }
  async function testConnection(form,p,send,revision){
    const status=form.querySelector('.profileProbe')
    const remote=!p.local
    if(remote&&!window.confirm(`Send one synthetic prompt to ${p.model} at ${requestURL(p.definition)}?\n\nThe test uses the saved settings and sends no project data. The provider may charge for this call.`))return
    const controls=[...form.elements].filter(c=>!c.disabled)
    for(const control of controls)control.disabled=true
    status.dataset.state='pending'
    status.textContent='Testing the saved model…'
    try{
      const result=await send({action:'model_profile_test',profile:p.id,profile_revision:revision,allow_remote:remote})
      if(!result.ok)throw Error(result.detail||'The model did not return a valid response.')
      status.dataset.state='ok'
      status.textContent=`Connected · ${result.model} · ${num(result.ms)} ms`
    }catch(error){
      status.dataset.state='error'
      status.textContent=error.message
    }finally{
      for(const control of controls)control.disabled=false
    }
  }
  function bindPolicies(container,send,revision,list,credentials){
    const open=(mode,p)=>profileEditor(container,send,revision,credentials,mode,p)
    container.querySelector('#addModel').onclick=()=>open('add')
    for(const form of container.querySelectorAll('.modelPolicy')){
      const profile=form.dataset.profile,p=resolveProfile(list,profile)
      watchForm(form)
      for(const button of form.querySelectorAll('[data-operation]')){
        button.onclick=()=>{
          const mode=button.dataset.operation
          if(mode==='test'){testConnection(form,p,send,revision);return}
          if(mode!=='remove'){open(mode,p);return}
          if(!window.confirm(`Remove ${p.label} from all projects? Saved workflows that use this model will need a new selection.`))return
          changeProfile(container,form,send,{action:'model_profile_remove',profile,profile_revision:revision},'Removing model…')
        }
      }
      form.onsubmit=event=>{
        event.preventDefault()
        changeProfile(container,form,send,{action:'model_policy_save',profile,profile_revision:revision,
          policy:readPolicy(new FormData(form))},'Saving model settings…')
      }
    }
  }
  function create(list,storage=''){
    const el=id=>document.getElementById(id)
    const panel=el('streamPanel')
    const status=el('modelLine')
    let key,routing,draftText='',tokenKey='',timer,started
    const select=(role,selected)=>`<label><span><b>${roles[role][0]}</b><small>${roles[role][1]}</small></span><select aria-label="${roles[role][0]} model" data-assignment="${role}">${options(list,selected)}</select></label>`
    const read=parent=>Object.fromEntries([...parent.querySelectorAll('[data-assignment]')].map(s=>[s.dataset.assignment,s.value]))
    const localDefault=defaultLocal(list)
    function init(project){
      key=project;routing=choices(list,project,storage)
    }
    function save(next){
      routing={...routing,...next}
      const values=Object.fromEntries(Object.entries(routing).map(([role,id])=>{
        const p=resolveProfile(list,id)
        return [role,{id,model:p?.model,local:p?.local}]
      }))
      try{sessionStorage.setItem(idFor(key,storage),JSON.stringify(values))}catch{}
    }
    function label(config){
      if(!config?.model)return 'Offline'
      const profiles=config.models?Object.values(config.models):[config.profile||localDefault]
      const selected=[...new Set(profiles.filter(Boolean))].map(id=>resolveProfile(list,id))
      if(selected.length>1)return selected.length+' models'
      const p=selected[0]
      return p?profileName(p):'Model unavailable'
    }
    function authorize(config){
      if(!config?.model)return true
      const profiles=config.models?Object.values(config.models):[config.profile]
      const outside=[...new Set(profiles.map(id=>resolveProfile(list,id)))].filter(p=>p&&needsConfirmation(p))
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
    async function render(fetchUsage,lmstudio,send,revision){
      const container=el('models'),project=key,credentials=lmstudio?.credentials||[]
      container.innerHTML=`<div class="modelGrid">
        <article class="panel space"><h2>Model assignments</h2>
          <p class="muted">Choose a model for each role in this project. Select Offline to skip that role’s model calls.</p>
          <form id="roleForm">
            <div class="assignments">${roleForm(routing,true)}</div>
            <p id="routeInfo" class="muted"></p>
            <div class="row"><button class="primary">Save choices</button>
              <button id="allLocal" type="button" class="line" ${localDefault?'':'disabled'}>Use local model</button>
              <button id="noModels" type="button">All offline</button></div>
            <p id="savedModels" role="status"></p>
          </form>
          <details class="modelHelp"><summary>Connect a chat model</summary>
            <p>Choose Add model and enter the model ID. For a base URL, Calder adds <code>/chat/completions</code>. For a custom gateway, select Exact endpoint and enter the full request URL.</p>
            <p>Use an API key until the next server restart or select a server credential configured in <code>CALDER_MODEL_KEYS_JSON</code>. Keep secrets out of the URL. Set rates under Pricing and API options for workflows with spending limits.</p>
            <p>After saving, open the model and choose Test connection to send a short test prompt. Remote providers may charge for it.</p>
          </details>
          <details class="modelHelp"><summary>Other server settings</summary><p>Use <code>CALDER_MODEL</code> and <code>CALDER_EMBED_MODEL</code> to pin LM Studio models, <code>CALDER_OLLAMA_MODEL</code> for local Ollama or <code>CALDER_PROVIDERS_JSON</code> for compatible servers. Restart Calder after changing the server settings.</p></details>
        </article>
        <div class="modelColumn">
        <article class="panel space"><div class="row split"><h2>Model settings</h2>
          ${lmstudio?'<button id="addModel" class="primary">Add model</button>':''}</div>
          <p class="muted">${lmstudio?'Add a model by ID without connecting to a provider. Open a model to adjust generation settings across projects.':list.length?'Current settings for each available model.':'No chat models available.'}</p>
          ${distinctProfiles(list).map(p=>profileCard(p,!!lmstudio,credentials)).join('')}
        </article>
        <article class="panel space"><div class="row split"><h2>Usage and cost</h2><button id="reloadUsage" class="line">Refresh</button></div>
          <p class="muted">Saved runs for this project and browser. Reused steps count once. Unsaved attempts and hardware costs are excluded.</p>
          <div id="ledger" aria-live="polite"></div></article></div>
      </div>`
      if(lmstudio){
        connection(container,lmstudio,send,list,revision)
        bindPolicies(container,send,revision,list,credentials)
      }
      const form=el('roleForm')
      function pending(){
        const assignments=read(form)
        if(Object.keys(assignments).some(role=>assignments[role]!==routing[role]))form.dataset.changed='true'
        else delete form.dataset.changed
        for(const select of form.querySelectorAll('select'))select.title=select.selectedOptions[0]?.title||''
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
        delete form.dataset.changed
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
  return {create,usageLine,choices,options,agentSettings,chainSettings,stream,draft,needsConfirmation,
    profileName,profileChoice,policySummary,defaultLocal,savedProfile,distinctProfiles,resolveProfile,
    requestURL,sameAuth}
})()
