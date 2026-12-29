// Local evidence reader. Isolate presentation so each product owns its typography.
(() => {
  const slug = location.pathname.split('/')[1]
  const themes = {
    bidforge: ['#62275d', '#f6eef8', 'BidForge', 'Can we guarantee four-hour service at all hotels?'],
    revenueguard: ['#145740','#e1f5ec','RevenueGuard','How does the waiver affect unbilled work?'],
    invoiceiq: ['#2452d8','#edf2ff','InvoiceIQ','Why is the supplier invoice on hold?'],
    fieldsense: ['#075052','#e4f3ef','FieldSense','Which valve kit fits this machine?'],
    supplypilot: ['#205581','#e8f2fa','SupplyPilot','Which route meets the delivery deadline?']
  }
  const [color,tint,name,question] = themes[slug]
  const studio='/lab/?project='+encodeURIComponent(slug)
  const traces=studio+'&view=observability&panel=traces'
  // Keep the product's own action buttons and event handlers in both layouts.
  const actions=document.getElementById('appActions')
  const utilities=document.getElementById('appUtilities')
  const more=document.getElementById('moreActions')
  const icons={
    activity:'M3 11a9 9 0 1 1 2.5 7.2M3 5v6h6M12 7v5l3 2',
    reset:'M4 4v6h6M4 10a8.5 8.5 0 1 1 1.6 7',
    export:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    more:'M5 12a1 1 0 1 0 0-.01M12 12a1 1 0 1 0 0-.01M19 12a1 1 0 1 0 0-.01',
    ask:'M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-1-2V6a2 2 0 0 1 2-2ZM7 9h10M7 13h6'
  }
  for(const button of actions.querySelectorAll('[data-symbol]')){
    button.insertAdjacentHTML('afterbegin',`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[button.dataset.symbol]}"/></svg>`)
  }
  utilities.insertAdjacentHTML('beforeend',`<span class="action-divider" aria-hidden="true"></span>
    <a href="${studio}&amp;view=overview"><svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M4 19 12 4l8 15M7 13h10"/><g fill="currentColor"><circle cx="4" cy="19" r="2"/><circle cx="12" cy="4" r="2"/><circle cx="20" cy="19" r="2"/></g>
    </svg>Calder AI Studio</a>`)
  const expanded=()=>more.getAttribute('aria-expanded')==='true'
  function closeActions(restore=false){
    if(!expanded())return
    more.setAttribute('aria-expanded','false')
    if(restore)more.focus({preventScroll:true})
  }
  function layoutActions(){
    const compact=actions.clientWidth<(utilities.querySelector('#export')?650:552)
    if(actions.classList.contains('compact')===compact)return
    const focus=document.activeElement
    closeActions()
    actions.classList.toggle('compact',compact)
    if(compact&&utilities.contains(focus))more.focus()
    if(!compact&&focus===more)utilities.querySelector('button:enabled,a').focus()
  }
  layoutActions()
  new ResizeObserver(layoutActions).observe(actions)
  more.onclick=()=>more.setAttribute('aria-expanded',String(!expanded()))
  actions.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&expanded()){
      event.preventDefault()
      closeActions(true)
    }else if(['ArrowDown','ArrowUp'].includes(event.key)&&
              (more.contains(event.target)||expanded()&&utilities.contains(event.target))){
      event.preventDefault()
      more.setAttribute('aria-expanded','true')
      const items=[...utilities.querySelectorAll('button:enabled,a')]
      const i=items.indexOf(document.activeElement)
      const next=event.key==='ArrowDown'?i+1:i<0?-1:i-1
      items.at(next%items.length).focus()
    }
  })
  function dismissActions(event){
    if(!more.contains(event.target)&&!utilities.contains(event.target))closeActions()
  }
  document.addEventListener('pointerdown',dismissActions)
  document.addEventListener('focusin',dismissActions)
  utilities.addEventListener('click',event=>{
    if(event.target.closest('button,a'))closeActions(true)
  },true)
  const host=document.createElement('div')
  document.body.append(host)
  const root = host.attachShadow({mode:'open'})
  const glyph=path=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`
  root.innerHTML=`<style>
    *{box-sizing:border-box}
    [hidden]{display:none!important}
    dialog{
      --c:${color};--tint:${tint};--ink:#152938;--muted:#516476;--line:#dee6eb;
      --gap:22px;--edge:16px;--top:80px;
      position:fixed;inset:var(--top) var(--edge) auto auto;margin:0;padding:0;
      width:min(480px,100% - 2 * var(--edge));max-width:none;max-height:calc(100dvh - var(--top) - var(--edge));
      overflow:auto;overscroll-behavior:contain;border:0;border-radius:18px;background:white;
      color:var(--ink);font:15px/1.5 "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;
      box-shadow:0 8px 18px #071d3514,0 24px 64px #071d3533;
      overflow-wrap:anywhere;color-scheme:light
    }
    dialog::backdrop{background:#08163555}
    svg{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linejoin:round;stroke-linecap:round}
    button,textarea,select{font:inherit;color:inherit;min-width:0;border:0;border-radius:9px;background:none}
    button,summary,a{cursor:pointer;font-weight:600;touch-action:manipulation}
    button{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:40px;padding:0 10px}
    button:hover,button[aria-expanded=true]{background:var(--tint);color:var(--c)}
    button:disabled{opacity:.6;cursor:default}
    :focus-visible{outline:2px solid var(--c);outline-offset:2px}
    header{display:flex;align-items:center;gap:6px;padding:14px 12px 12px var(--gap);background:white;position:sticky;top:0;z-index:1}
    h2{margin:0 auto 0 0;font-size:21px;font-weight:680;line-height:1.25;letter-spacing:-.035em}
    #modelButton{color:var(--c);font-size:14px}
    #close{width:40px;color:var(--muted)}
    #close:hover{background:#eff3f6}
    #agentChoice{margin:0 var(--gap) 12px;width:calc(100% - 2 * var(--gap));font-size:14px}
    #model{padding:0 var(--gap) 15px;color:var(--muted);font-size:14px}
    label{font-weight:600}
    select{display:block;width:100%;border:1px solid #b6c4ce;margin-top:6px;padding:0 8px;height:42px;text-overflow:ellipsis}
    #modelName:not(:empty){display:block;margin-top:6px}
    form{display:flex;gap:6px;border:1px solid #abbecb;border-radius:13px;align-items:center;padding:5px 5px 5px 14px;margin:2px var(--gap) 0}
    form:focus-within{border-color:var(--c);box-shadow:0 0 0 3px var(--tint)}
    textarea{flex:1;resize:none;field-sizing:content;min-height:40px;max-height:112px;padding:8px 0;font-size:16px;line-height:24px}
    textarea:focus{outline:none}
    textarea::placeholder{color:#607487}
    form button,form button:enabled:hover{background:var(--c);color:white;padding:0 16px}
    form button:enabled:hover{filter:brightness(.9)}
    #hint{display:flex;margin:9px var(--gap) 0;text-align:left;color:var(--c);font-size:14px;font-weight:500;gap:8px;padding:6px 9px 6px 0}
    #hint svg{margin-left:3px}
    #hint:hover{background:none;text-decoration:underline;text-underline-offset:3px}
    #answer:not(:empty){margin:18px var(--gap) 0;line-height:1.6;white-space:pre-line}
    p{margin:0;white-space:pre-line}
    #answer p{margin-bottom:12px}
    small{color:var(--muted);font-size:13px}
    a{display:inline-flex;align-items:center;color:var(--c);font-size:14px;min-height:40px;text-decoration:underline;text-underline-offset:3px}
    a+a{margin-left:20px}
    #answer details>a{display:flex;width:fit-content;margin-left:0}
    .tools{scroll-margin-top:68px;display:flex;align-items:center;gap:4px;margin-top:15px;padding:8px 12px;border-top:1px solid var(--line)}
    .tools button{color:var(--muted);font-size:14px;flex:1 1 auto}
    .tools button:is(:hover,[aria-expanded=true]){color:var(--c)}
    #count{font-variant-numeric:tabular-nums;font-weight:400}
    .section{padding:0 var(--gap) var(--gap)}
    details{border-top:1px solid var(--line);font-size:14px}
    summary{display:flex;align-items:center;gap:9px;min-height:44px;padding:9px 1px;list-style:none;color:var(--c)}
    summary::-webkit-details-marker{display:none}
    summary:after{content:"";width:7px;height:7px;margin:0 5px 4px auto;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(45deg);flex:none}
    details[open]>summary:after{transform:rotate(225deg);margin-bottom:-4px}
    details p{padding:0 0 13px}
    #events p{padding:12px 0 2px;border-top:1px solid var(--line)}
    #events small{display:block;margin-bottom:10px}
    #path{padding-top:8px}
    #path ol{padding:0 0 0 22px;margin:8px 0;color:var(--muted)}
    #path li{padding:3px 0 3px 4px}
    #path li:last-child{color:var(--c);font-weight:600}
    @media(max-width:540px),(max-height:500px){
      dialog{--top:10px;--edge:10px;--gap:16px;border-radius:15px}
      header{padding:10px 6px 10px var(--gap);gap:2px}
      h2{font-size:19px}
      #modelButton{padding:0 6px}
      .tools{padding:7px 6px;gap:0}
      .tools button{padding:0 6px;gap:5px;min-height:44px}
      select{font-size:16px}
    }
    @media(max-width:380px){.tools svg,#count{display:none}h2{font-size:17px}#modelButton{font-size:13px}}
  </style>
  <dialog aria-labelledby="panelTitle">
    <header>
      <h2 id="panelTitle">Ask ${name}</h2>
      <button id="modelButton" aria-expanded="false" aria-controls="model" aria-label="Choose model" disabled>
        ${glyph('M3 7h3m4 0h11M3 17h11m4 0h3M6 4v6h4V4zM14 14v6h4v-6z')}<span></span>
      </button>
      <button id="close" aria-label="Close agent">${glyph('M6 6l12 12M6 18 18 6')}</button>
    </header>
    <select id="agentChoice" aria-label="Agent or team" hidden></select>
    <div id="model" hidden>
      <label for="inference">Answer model</label>
      <select id="inference" aria-describedby="modelName"></select>
      <small id="modelName"></small>
    </div>
    <form>
      <textarea rows="1" id="query" aria-label="Ask a question" placeholder="Ask about this case" minlength="2" maxlength="320" autocomplete="off" required autofocus></textarea>
      <button disabled>Ask</button>
    </form>
    <button id="hint" disabled>${glyph('M4 5v6a3 3 0 0 0 3 3h13m-5-5 5 5-5 5')}${question}</button>
    <div id="answer" role="status"></div>
    <div class="tools" role="group" aria-label="Case details">
      <button aria-expanded="false" aria-controls="library">${glyph('M4 4h4v16H4zM8 4h4v16H8zM13 5l4-1 4 15-4 1z')}Library <span id="count"></span></button>
      <button aria-expanded="false" aria-controls="events">${glyph(icons.activity)}Activity</button>
      <button aria-expanded="false" aria-controls="workflow">${glyph('M3 3h7v7H3zM14 14h7v7h-7zM6.5 10v5a2.5 2.5 0 0 0 2.5 2.5h5')}Workflow</button>
    </div>
    <div class="section" id="library" hidden></div>
    <div class="section" id="events" hidden></div>
    <div class="section" id="workflow" hidden>
      <div id="path"></div>
      <a href="${studio}&amp;view=playground" id="openPlayground">Playground ↗</a>
      <a href="${studio}&amp;view=observability">Observability ↗</a>
    </div>
  </dialog>`
  const get=sel=>root.querySelector(sel)
  const panel=get('dialog'), query=get('#query'), output=get('#answer')
  const model=get('#inference'), modelButton=get('#modelButton'), hint=get('#hint')
  const tools=[...root.querySelectorAll('.tools button')]
  const add=(parent,tag,text)=>{
    const el=document.createElement(tag)
    el.textContent=text
    parent.append(el)
    return el
  }
  function disclosure(button,open){
    button.setAttribute('aria-expanded',String(open))
    get('#'+button.getAttribute('aria-controls')).hidden=!open
  }
  function showSection(selected){
    for(const button of tools)disclosure(button,button===selected)
  }
  for(const button of tools)button.onclick=()=>{
    const opening=button.getAttribute('aria-expanded')==='false'
    showSection(opening?button:null)
    if(opening)get('.tools').scrollIntoView({block:'start'})
  }
  modelButton.onclick=()=>{
    disclosure(modelButton,get('#model').hidden)
    panel.scrollTop=0
  }
  let profiles=[],revision,submitting=false,opening=0,catalog,targets=[]
  const picker=get('#agentChoice')
  const chosen=()=>targets.find(t=>t.id===picker.value)
  picker.onchange=()=>{
    CalderTargets.choose(catalog,slug,picker.value)
    model.onchange()
    output.replaceChildren()
    hint.hidden=false
  }
  model.onchange=()=>{
    const active=chosen()
    const isSaved=!!picker.value
    get('#openPlayground').href=studio+'&view=playground'+(isSaved?'':'&panel=chain')
    get('label[for=inference]').hidden=model.hidden=isSaved
    const reason=active?.live_reason||(isSaved&&!active?'Choose an available agent or workflow.':'')
    get('form button').disabled=hint.disabled=!!reason
    if(isSaved){
      const mode=reason?'Unavailable':!active.profiles.length?'Offline':active.profiles.some(id=>CalderModels.resolveProfile(profiles,id)?.local===false)?'Remote':'Local'
      get('#modelButton span').textContent=mode
      modelButton.setAttribute('aria-label',mode+' · Saved model settings')
      modelButton.title=get('#modelName').textContent=CalderTargets.summary(active,catalog)
      if(reason)disclosure(modelButton,true)
      return
    }
    const profile=profiles.find(p=>p.id===model.value)
    const mode=!profile?'Offline':profile.local?'Local':'Remote'
    get('#modelButton span').textContent=mode
    modelButton.setAttribute('aria-label',mode+' · Choose model')
    modelButton.title=profile?profile.provider+' · '+profile.label:'Offline · no model'
    const chain=CalderTargets.appliedChain(catalog,slug)
    const strategy={lexical:'BM25',dense:'Dense',hybrid:'Hybrid',graph:'GraphRAG'}
    const details=chain?'Builder · '+strategy[chain.mode]+' · Top '+chain.limit:''
    get('#modelName').textContent=[details,profile&&profile.model!==profile.label?profile.model:''].filter(Boolean).join(' · ')
  }
  function evidence(parent,doc,number){
    const row=add(parent,'details','')
    add(row,'summary',number?'['+number+'] '+doc.title:doc.title)
    add(row,'p',doc.text)
  }
  function showCase({history,flow,version,docs}){
    const path=get('#path'), events=get('#events'), library=get('#library')
    add(path,'small','Revision '+version)
    const steps=add(path,'ol','')
    for(const step of flow.trace)add(steps,'li',step.node)
    add(steps,'li',flow.cursor+' · waiting')
    get('#count').textContent='('+docs.length+')'
    if(!docs.length)add(library,'p','No documents in this case.')
    docs.forEach(doc=>evidence(library,doc))
    if(!history.length)add(events,'p','No decisions yet.')
    for(const event of history.reverse()){
      add(events,'p',event.summary)
      add(events,'small',new Date(event.at).toLocaleString())
    }
  }
  function showAnswer(reply,target){
    output.replaceChildren()
    const saved=!!reply.kind
    add(output,'p',reply.answer||reply.message||reply.status)
    const details=document.createElement('details')
    add(details,'summary','Run details')
    if(saved){
      if(reply.steps.length){
        const trace=add(details,'a','Inspect trace in Observability ↗')
        trace.href=traces+'&workflowRun='+encodeURIComponent(reply.id)
      }
      const builder=add(details,'a','Open run in Builder ↗')
      builder.href=CalderTargets.route(slug,reply)
      add(details,'p',reply.name+' · '+(CalderModels.usageLine(reply.usage)||'0 model calls'))
      for(const step of reply.steps)add(details,'p',step.title+' · '+step.summary)
      reply.sources.forEach((doc,i)=>evidence(reply.cited.includes(doc.id)?output:details,doc,i+1))
      output.append(details)
      return
    }
    const trace=add(details,'a','Inspect trace in Observability ↗')
    trace.href=traces+'&chainRun='+encodeURIComponent(reply.id)
    add(details,'p',reply.usage?.calls?target.label+' · '+CalderModels.usageLine(reply.usage):'0 model calls')
    add(details,'p',reply.trace.map(step=>step.node).join(' → ')+' · revision '+reply.version)
    // Citation numbers refer to the run's ordered sources, not the case library.
    reply.sources.forEach((doc,i)=>evidence(reply.citations.includes(i+1)?output:details,doc,i+1))
    output.append(details)
  }
  get('#close').onclick=()=>panel.close()
  panel.onclick=e=>{
    if(e.target!==panel)return
    const rect=panel.getBoundingClientRect()
    if(e.clientX<rect.left||e.clientX>rect.right||e.clientY<rect.top||e.clientY>rect.bottom)panel.close()
  }
  actions.querySelector('[data-agent]').onclick=async()=>{
    panel.showModal()
    if(submitting)return
    const current=++opening
    panel.scrollTop=0
    showSection(null)
    disclosure(modelButton,false)
    hint.hidden=false
    query.value=''
    picker.hidden=true
    get('form button').disabled=hint.disabled=modelButton.disabled=true
    for(const button of tools)button.disabled=true
    for(const id of ['#answer','#path','#library','#events','#count','#modelButton span'])get(id).replaceChildren()
    try{
      const [res,info]=await Promise.all([fetch('api/state'),fetch('/lab/api/catalog'),import('/lab/models.js'),import('/lab/targets.js')])
      if(!res.ok||!info.ok)throw Error()
      const [state,available,definitions]=await Promise.all([res.json(),info.json(),CalderTargets.api(slug,'index')])
      if(current!==opening||!panel.open)return
      catalog=available
      targets=definitions.targets
      const selected=CalderTargets.current(catalog,slug)
      CalderTargets.fill(picker,targets,selected,'Product Ask chain')
      picker.hidden=!targets.length&&!selected
      profiles=available.profiles
      revision=available.profile_revision
      model.innerHTML=CalderModels.options(profiles,CalderModels.choices(profiles,slug,catalog.storage).chain)
      model.onchange()
      showCase(state)
      modelButton.disabled=false
      for(const button of tools)button.disabled=false
    }catch{
      if(current===opening)output.textContent='Could not load this case. Close the panel and try again.'
    }
  }
  query.onkeydown=e=>{
    if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){
      e.preventDefault()
      get('form').requestSubmit()
    }
  }
  hint.onclick=()=>{query.value=question;get('form').requestSubmit()}
  get('form').onsubmit=async e=>{
    e.preventDefault()
    if(submitting||get('form button').disabled)return
    const profile=model.value
    const target=profiles.find(p=>p.id===profile)
    const saved=chosen()
    if(saved&&!CalderTargets.confirmRun(saved,catalog))return
    if(!saved&&target&&CalderModels.needsConfirmation(target)&&
       !confirm('Send this question and selected source passages to '+target.provider+'? Usage may incur charges.'))return
    submitting=true
    showSection(null)
    disclosure(modelButton,false)
    hint.hidden=true
    get('form button').disabled=picker.disabled=model.disabled=query.readOnly=true
    panel.scrollTop=0
    output.textContent='Reading records…'
    let draft=''
    try{
      if(saved){
        const reply=await CalderTargets.run(slug,saved,catalog,query.value,row=>{
          output.textContent=row.name+' · '+row.steps.length+' steps completed…'
        })
        showAnswer(reply,saved)
        return
      }
      const reply=await CalderModels.stream('/lab/api/chain',{
        project:slug,action:'run',profile_revision:revision,question:query.value,
        config:{...CalderTargets.appliedChain(catalog,slug),...CalderModels.chainSettings(profile)}
      },event=>{
        if(event.type==='call_start'&&event.kind==='model')output.textContent='Drafting from the selected evidence…'
        if(event.type==='delta'){
          draft+=event.text
          const partial=CalderModels.draft(draft)
          if(partial)output.textContent='Unverified draft · '+partial
        }
      })
      showAnswer(reply,target)
    }catch(error){output.textContent=error.message}
    finally{submitting=false;get('form button').disabled=picker.disabled=model.disabled=query.readOnly=false}
  }
})()
