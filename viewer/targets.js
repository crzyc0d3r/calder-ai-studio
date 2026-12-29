'use strict'

// A saved definition is immutable. Share its ID only within this tab, account and project.
globalThis.CalderTargets=(()=>{
  const labels={agent:'Saved agent',flow:'Team workflow',designer:'Evidence graph'}
  const key=(catalog,project)=>'calder-target-v1-'+(catalog.storage||'')+project
  const memory=new Map()
  function current(catalog,project){
    const k=key(catalog,project)
    try{return sessionStorage.getItem(k)||''}catch{return memory.get(k)||''}
  }
  function choose(catalog,project,id){
    const k=key(catalog,project)
    memory.set(k,id)
    try{sessionStorage.setItem(k,id)}catch{}
  }
  // Applied chains follow the same account, project and tab as model choices.
  // Trial notes are private to the editor. Resolve model roles at execution.
  function appliedChain(catalog,project,settings){
    const storage=key(catalog,project)+'-ask'
    if(settings){
      const draft=structuredClone(settings)
      delete draft.model
      delete draft.profile
      draft.note=''
      memory.set(storage,draft)
      try{sessionStorage.setItem(storage,JSON.stringify(draft))}catch{}
      return draft
    }
    if(memory.has(storage))return structuredClone(memory.get(storage))
    try{return JSON.parse(sessionStorage.getItem(storage))}catch{return null}
  }
  function label(t){
    return t.name+' · '+new Date(t.version).toLocaleString()
  }
  function fill(select,targets,id,base){
    select.replaceChildren(new Option(base,''))
    for(const [kind,title] of Object.entries(labels)){
      const group=document.createElement('optgroup')
      group.label=title
      for(const t of targets.filter(t=>t.kind===kind))group.append(new Option(label(t),t.id))
      if(group.childElementCount)select.append(group)
    }
    if(id&&!targets.some(t=>t.id===id))select.append(new Option('Unavailable version',id))
    select.value=id
  }
  function summary(t,catalog){
    if(!t)return 'This version is unavailable. Choose another target.'
    if(t.live_reason)return t.live_reason
    const assigned=t.profiles.map(id=>catalog.profiles.find(p=>p.id===id))
    return labels[t.kind]+' · '+(assigned.length?assigned.map(m=>m?((m.local?'':'Remote · ')+m.provider+' · '+m.label):'Unavailable model').join(', '):'Offline')
  }
  async function api(project,action,params={}){
    const response=await fetch('/lab/api/launch',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action,project,...params})})
    const result=await response.json()
    if(!response.ok)throw Error(result.detail||'Unable to load saved workflows.')
    return result
  }
  function confirmRun(t,catalog){
    if(!t||t.live_reason)throw Error(summary(t,catalog))
    const assigned=t.profiles.map(id=>catalog.profiles.find(p=>p.id===id))
    if(assigned.some(p=>!p))throw Error('A model is no longer available. Refresh the page.')
    const outside=assigned.filter(CalderModels.needsConfirmation)
    return !outside.length||confirm('Send the question and selected records to '+outside.map(p=>p.provider+' ('+p.label+')').join(', ')+'? Usage may incur charges.')
  }
  async function run(project,t,catalog,question,progress){
    const target=t.id
    let row=await api(project,'run',{target,question,profile_revision:catalog.profile_revision,
      allow_remote:t.profiles.some(id=>catalog.profiles.some(p=>p.id===id&&!p.local))})
    while(row.status==='running'){
      progress(row)
      await new Promise(resolve=>setTimeout(resolve,750))
      row=await api(project,'status',{target,id:row.id})
    }
    return row
  }
  function route(project,row){
    return '/lab/?'+new URLSearchParams({project,view:'builder',panel:row.kind==='designer'?'graph':'workflows',workflowRun:row.id})
  }
  return {labels,current,choose,appliedChain,fill,label,summary,api,confirmRun,run,route}
})()
