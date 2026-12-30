'use strict'
;(()=>{
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const glyphs={
  input:'M3 4h18v12H9l-6 5ZM7 8h10M7 12h6',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
  tool:'m7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',record:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0M4 6v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
  rank:'M3 6h7M3 12h11M3 18h15M18 4v8m-3-3 3 3 3-3',route:'M6 4v10a4 4 0 1 0 4 4H6m0-4q0-5 6-5h6m-3-3 3 3-3 3',
  parser:'M3 5l9-3 9 3v6q-1 7-9 11-8-4-9-11ZM8 12l3 3 5-6',
  prompt:'M8 3H6v6l-3 3 3 3v6h2m8 0h2v-6l3-3-3-3V3h-2',model:'M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3Z',
  agent:'M4 7h16v13H4zM12 3v4M8 12v2m8-2v2M1 12v4m22-4v4',filter:'M3 5h18l-7 8v6l-4 2v-8Z',
  context:'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h6',stop:'M4 4h16v16H4zM8 12h8',
  trace:'M4 5h16M9 12h11M9 19h11M4 9v10h1',sequence:'M4 3v18M20 3v18M7 8h10l-3-3M17 16H7l3 3',
  play:'M6 4v16l13-8Z',pause:'M8 4v16M16 4v16',previous:'M6 5v14M18 5 8 12l10 7z',next:'M18 5v14M6 5l10 7-10 7z',
  copy:'M8 8h12v13H8zM4 16H3V3h12v1',up:'M4 12h16m-7-7 7 7-7 7',down:'M20 12H4m7-7-7 7 7 7',
  check:'M4 13l5 5L20 6',clock:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5l3 2',retry:'M3 5v6h6M3 11a9 9 0 1 1 3 8'
}
glyphs.policy=glyphs.parser
const icon=k=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${glyphs[k]||glyphs.tool}"/></svg>`
const time=ms=>ms==null?'…':ms<1?Math.round(ms*1000)+' µs':ms.toFixed(2)+' ms'
const count=(n,label)=>n+' '+label+(n===1?'':'s')
const simple=v=>typeof v!=='object'||v===null
const raw=v=>esc(JSON.stringify(v,null,2)??'')
const badge=s=>`<span class="mark" data-kind="${esc(s.kind)}">${icon(s.kind)}</span>`
const labels={search:'Retrieval',input:'Input',tool:'Tool call',rank:'Ranking',policy:'Validation',route:'Routing',context:'Evidence',record:'Record',model:'Model',parser:'Validation',stop:'Abstention',filter:'Filter',agent:'Agent',prompt:'Prompt'}
function summary(s){
  const d=s.outputs
  if(s.error)return s.error
  if(s.status==='running')return 'Waiting for response'
  if(s.summary)return s.summary
  if(d==null)return ''
  if(typeof d==='string')return d
  if(Array.isArray(d)){
    if(!d.length)return 'Empty result'
    if(d[0]?.decision)return d.filter(row=>row.decision==='selected').length+' of '+d.length+' selected'
    return count(d.length,'result')+' · '+d.slice(0,4).map(v=>v?.id||v?.title||v?.name||(simple(v)?v:'')).filter(Boolean).join(', ')
  }
  if(d.terms&&s.kind==='input')return d.terms.join(' · ')
  if(d.scanned!=null)return count(d.scanned,'source')+' scanned · '+d.matches.length+' matched'
  if(d.selected)return 'Selected '+d.selected
  if(d.flags)return d.flags.length?d.flags.join(' · '):'No unresolved checks'
  if(d.citations)return count(d.citations.length,'citation')+' verified'
  if(d.sources)return count(d.sources.length,'source')+' retained'+(d.minimum!=null?' · minimum score '+d.minimum:'')
  return d.text||d.evidence||d.facts||d.content||d.answer||Object.keys(d).join(' · ')
}
// Show small fields in place, with long records and lists expandable down to their leaves.
function field(value,depth=0){
  if(simple(value))return `<span class="value">${value===null?'null':esc(value)||'""'}</span>`
  const entries=Object.entries(value)
  if(!entries.length)return '<small>'+(Array.isArray(value)?'Empty list':'Empty object')+'</small>'
  if(Array.isArray(value)&&value.every(simple)&&value.length<=30)
    return '<div class="tokens">'+value.map(x=>'<code>'+esc(x)+'</code>').join('')+'</div>'
  if(depth>4)return '<pre>'+raw(value)+'</pre>'
  return entries.map(([k,v])=>{
    const key=Array.isArray(value)?(v?.title||v?.role||v?.id||'Item '+(+k+1)):k.replaceAll('_',' ')
    if(simple(v))return `<div class="pair"><small>${esc(key)}</small>${field(v)}</div>`
    if(Array.isArray(v)&&v.every(simple)&&v.length<=30)return `<div class="pair"><small>${esc(key)}</small>${field(v)}</div>`
    const detail=v?.decision||v?.score!=null&&'Score '+v.score||v?.id||Object.keys(v).length
    return `<details><summary>${esc(key)} <small>${esc(detail)}</small></summary>${field(v,depth+1)}</details>`
  }).join('')
}
function payload(k,value,fail=false){
  return `<section class="payload ${k} ${fail?'bad':''}"><h4>${icon(k==='inputs'?'up':'down')}${k==='inputs'?'Request':fail?'Error':'Response'}<button data-copy="${k}" title="Copy ${k} as JSON" aria-label="Copy ${k}">${icon('copy')}</button></h4><div>${field(value)}</div></section>`
}
function describeCall(s){
  const d=s.outputs
  if(s.error||!d)return summary(s)
  if(d.reason)return d.reason
  if(d.tool)return 'Selected '+d.tool+'()'
  if(s.name==='model.schedule'&&Array.isArray(d.tools))return 'Parallel · '+d.tools.map(name=>name+'()').join(' + ')
  if(typeof d.supported==='boolean')return d.supported?'All claims supported':'Unsupported claims · '+d.unsupported.join(', ')
  if(Array.isArray(d.results))return count(d.results.length,'result')+' · '+d.results.map(v=>v.title||v.id).join(' / ')
  if(Array.isArray(d.accepted))return 'Accepted '+(d.accepted.join(', ')||'none')+(d.rejected?.length?' · Rejected '+d.rejected.join(', '):'')
  if(Array.isArray(d.notes))return count(d.notes.length,'note')+' · '+d.method
  if(typeof d.passed==='boolean')return d.passed?'Checks passed':'Check failed'
  return d.answer||d.tool||summary(s)
}
function argumentsFor(value){
  if(simple(value))return esc(value)
  if(Array.isArray(value))return count(value.length,'item')
  return Object.entries(value).map(([name,item])=>{
    const text=Array.isArray(item)?count(item.length,'item'):simple(item)?String(item):count(Object.keys(item).length,'field')
    return `<span>${esc(name)} <code>${esc(text.length>70?text.slice(0,67)+'…':text)}</code></span>`
  }).join(' ')
}
function message(s,run){
  const child=!!s.parent,byId=id=>run.spans.find(n=>n.id===id)
  const sender=child?byId(s.parent)?.agent||byId(s.parent)?.name:s.agent||s.name
  const names=run.spans.filter(n=>n.parents.includes(s.id)).map(n=>n.agent||n.name)
  const recipient=child?s.name:s.handoff?.to||names.join(' + ')
  const heading=`<span class="participants"><strong>${esc(sender)}</strong>${recipient?icon('up')+'<b>'+esc(recipient)+'</b>':''}</span>`
  const model=s.kind==='model'&&child
  const messages=model?(s.inputs?.request||s.inputs)?.messages:null
  const prompts=messages?.map(m=>{
    const text=m.content||(Array.isArray(m.tool_calls)?m.tool_calls.map(t=>(t.function?.name||'tool')+'()').join(' + '):'')
    return `<span class="utterance"><b>${esc(m.role)}${m.name?' · '+esc(m.name):''}</b>${esc(text)}</span>`
  }).join('')||''
  const response=s.kind==='input'?s.inputs?.question:child?describeCall(s):s.outputs?.answer||s.summary||summary(s)
  const typed=child?`<span class="request">${icon('up')}<span>${argumentsFor(s.inputs)}</span></span>`:''
  const tag=s.reused||child&&byId(s.parent)?.reused?'Reused':s.status==='error'?'Failed':s.status==='running'?'Running':s.retry_of?'Retry':child?labels[s.kind]:s.agent?s.name:''
  return `<div role="listitem" class="message ${child?'sub':''}">
    <button class="event ${s.status==='error'?'error':''}" data-id="${esc(s.id)}">
      ${child?'':badge(s)}
      <span class="info">
        <span class="who">${heading}<span class="elapsed">${time(s.ms)}</span></span>
        ${tag?'<span class="msgType">'+esc(tag)+'</span>':''}
        ${typed}${prompts}
        <span class="reply">${child?icon('down'):''}<span>${esc(response)}</span></span>
      </span>
    </button></div>`
}
class Communication extends HTMLElement{
  constructor(){
    super()
    const root=this.attachShadow({mode:'open'})
    this.$=sel=>root.querySelector(sel)
    this.mode='messages';this.pane='exchange'
    root.innerHTML=`<link rel="stylesheet" href="communication.css">
      <div class="split">
        <section class="stream">
          <div class="top">
            <div class="seg"><button data-mode="messages">${icon('input')}Messages</button><button data-mode="trace">${icon('trace')}Trace</button><button data-mode="sequence">${icon('sequence')}Sequence</button></div>
            <span id="count"></span><div class="player">
              <button id="prev" title="Previous call" aria-label="Previous call">${icon('previous')}</button>
              <button id="play"></button>
              <button id="next" title="Next call" aria-label="Next call">${icon('next')}</button>
              <select id="speed" aria-label="Replay speed"><option value="2">0.5×</option><option value="1" selected>1×</option><option value=".5">2×</option></select>
            </div>
          </div>
          <div id="filter"><label>${icon('search')}<input aria-label="Search trace" type="search" placeholder="Search calls or payloads"></label>
          <select aria-label="Filter steps" id="kind"><option value="all">All events</option><option value="tools">Tool calls</option><option value="model">Model calls</option><option value="flow">Routing &amp; checks</option><option value="errors">Errors &amp; retries</option></select></div>
          <div id="feed" role="list" aria-label="Execution trace"></div>
          <call-sequence hidden></call-sequence>
        </section>
        <aside>
          <div class="tabs"><button data-pane="exchange">Exchange</button><button data-pane="json">Raw JSON</button>
            <button data-pane="answer">Answer</button><button id="agents"></button></div>
          <div id="detail"></div>
        </aside>
      </div>`
    const $=this.$
    this.sequence=$('call-sequence')
    this.sequence.addEventListener('select-call',e=>this.select(e.detail.id,true))
    $('#play').onclick=()=>this.replay()
    $('#prev').onclick=()=>this.move(-1)
    $('#next').onclick=()=>this.move(1)
    $('#kind').onchange=$('input').oninput=()=>{this.pause();this.drawList(true)}
    $('#speed').onchange=()=>{if(this.timer){this.pause();this.replay(true)}}
    root.addEventListener('click',e=>{
      const b=e.target.closest('button')
      if(!b)return
      const d=b.dataset
      if(d.mode){
        this.pause();this.mode=d.mode;this.drawList(false)
        this.highlight(true)
      }
      if(d.pane){this.pause();this.pane=d.pane;this.inspect()}
      if(d.id){
        if(!this.visible.some(x=>x.id===d.id))this.resetFilter()
        this.select(d.id,true)
      }
      if(d.copy)this.copy(b,d.copy)
      if(d.resume)this.dispatchEvent(new CustomEvent('resume-step',{detail:{id:d.resume}}))
    })
  }
  pause(){
    clearInterval(this.timer);this.timer=null
    this.$('#play').innerHTML=icon('play')+'Replay'
  }
  disconnectedCallback(){this.pause()}
  replay(continuing=false){
    if(this.timer){this.pause();return}
    if(!continuing)this.select(this.visible[0]?.id)
    this.$('#play').innerHTML=icon('pause')+'Pause'
    this.timer=setInterval(()=>{
      if(this.currentIndex>=this.visible.length-1){this.pause();return}
      this.move(1,true)
    },1100*Number(this.$('#speed').value))
  }
  move(step,auto=false){
    const target=this.visible[this.currentIndex+step]
    if(target)this.select(target.id,!auto)
  }
  resetFilter(){
    this.$('input').value='';this.$('#kind').value='all'
    this.drawList(false)
  }
  show(run,focus){
    this.pause()
    const changed=this.run!==run
    this.run=run
    this.rows=run.spans.flatMap(s=>[s,...(s.calls||[]).map(c=>({...c,parent:s.id}))])
    if(changed){
      this.pane='exchange';this.$('input').value='';this.$('#kind').value='all'
      this.$('#feed').scrollTop=0
    }
    const id=focus??(!changed?this.active?.id:null)
    this.active=this.rows.find(s=>s.id===id)||this.rows.find(s=>s.status==='error')||
      this.rows.find(s=>s.parent&&s.kind==='tool')||this.rows[0]
    const actions=this.$('#agents')
    actions.hidden=this.hasAttribute('standalone')||(!run.isAgent&&!run.id)
    actions.innerHTML=(run.isWorkflow?'Open in Builder':run.isAgent?'Open in Playground':'Run project agents')+' '+icon('up')
    actions.title=run.isWorkflow?'Inspect the workflow in Builder':run.isAgent?'Return to this investigation':'Run project agents with their current settings on these saved records'
    actions.onclick=()=>this.dispatchEvent(new CustomEvent(run.isAgent?'open-agent':'run-agents'))
    const toolCount=this.rows.filter(s=>s.parent&&s.kind==='tool').length
    this.$('#count').textContent=toolCount?count(toolCount,'tool call'):''
    this.$('#kind').querySelector('[value=model]').disabled=!this.rows.some(s=>s.parent&&s.kind==='model')
    this.drawList(false)
    if(focus){
      if(!this.visible.some(s=>s.id===focus))this.resetFilter()
      this.select(focus)
    }
    else if(changed)this.highlight(true)
  }
  drawList(filterChanged){
    const $=this.$,kind=$('#kind').value,term=$('input').value.trim().toLowerCase()
    const seq=this.mode==='sequence',live=this.run.status==='streaming'
    this.shadowRoot.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===this.mode))
    this.sequence.hidden=!seq;$('#filter').hidden=$('#feed').hidden=seq
    this.visible=seq?this.rows:this.rows.filter(s=>{
      if(term&&!JSON.stringify(s).toLowerCase().includes(term))return false
      switch(kind){
        case 'tools':return s.parent&&s.kind==='tool'
        case 'model':return s.parent&&s.kind==='model'
        case 'flow':return ['route','policy','parser','stop','filter'].includes(s.kind)||s.handoff
        case 'errors':return s.status==='error'||s.attempts>1||s.retry_of
        default:return true
      }
    })
    if(!this.visible.includes(this.active))this.active=this.visible[0]
    if(seq)this.sequence.trace=this.run
    else{
      const duration=this.run.duration||1
      const group=kind==='all'&&!term
      $('#feed').innerHTML=this.visible.map(s=>{
        if(this.mode==='messages')return message(s,this.run)
        const child=!!s.parent,when=time(s.ms)
        const status=s.status==='error'?'Error':s.status==='running'?'Running':s.reused||child&&this.run.spans.find(n=>n.id===s.parent)?.reused?'Reused':s.retry_of?'Retry':''
        const branch=s.id.includes('.library.')?'Library':s.id.includes('.record.')?'Record':''
        const type=child?labels[s.kind]||'Call':s.agent||branch
        return `<div role="listitem" class="line ${group?'group':''} ${child?'child':''}"><button data-id="${esc(s.id)}" class="event ${s.status==='error'?'error':''}" aria-pressed="false">
          ${badge(s)}<span class="info"><span class="name"><b>${esc(s.name)}</b>${type?'<small>'+esc(type)+'</small>':''}${status?'<small>'+status+'</small>':''}</span>
          <span class="digest">${esc(child?describeCall(s):summary(s))}</span></span>
          <span class="measure">${s.status==='running'?'…':when}<i><u style="left:${Math.min(99,100*(s.start_ms??0)/duration)}%;width:${Math.max(2,100*s.ms/duration)}%"></u></i></span>
        </button></div>`
      }).join('')||'<p>No matching events.</p>'
    }
    $('#play').disabled=live||this.visible.length<2
    $('#filter').inert=live
    if(filterChanged)$('#feed').scrollTop=0
    this.highlight(false)
    this.inspect()
  }
  select(id,manual=false){
    const s=this.rows.find(x=>x.id===id)
    if(!s)return
    if(manual)this.pause()
    this.active=s
    if(this.pane==='answer')this.pane='exchange'
    this.highlight(true)
    this.inspect()
    if(manual&&matchMedia('(max-width:850px)').matches)this.$('aside').scrollIntoView({block:'start'})
  }
  highlight(scroll){
    const id=this.active?.id
    this.currentIndex=this.visible.indexOf(this.active)
    this.$('#prev').disabled=this.currentIndex<=0
    this.$('#next').disabled=this.currentIndex>=this.visible.length-1
    if(this.mode==='sequence'){this.sequence.selected=id;return}
    this.shadowRoot.querySelectorAll('.event').forEach(b=>{
      b.setAttribute('aria-pressed',b.dataset.id===id)
      if(scroll&&b.dataset.id===id){
        const feed=this.$('#feed'),a=feed.getBoundingClientRect(),r=b.getBoundingClientRect()
        if(r.top<a.top||r.bottom>a.bottom)feed.scrollTop+=r.top-a.top-feed.clientHeight/3
      }
    })
  }
  async copy(b,k){
    const value=k==='raw'?this.active:k==='error'?this.active.error:this.active[k]
    try{await navigator.clipboard.writeText(JSON.stringify(value,null,2));b.innerHTML=icon('check')}
    catch{b.textContent='Copy unavailable'}
    setTimeout(()=>b.innerHTML=icon('copy'),1600)
  }
  inspect(){
    const s=this.active,el=this.$('#detail'),run=this.run
    el.scrollTop=0
    this.shadowRoot.querySelectorAll('[data-pane]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.pane===this.pane))
    if(this.pane==='answer'){
      el.innerHTML=`<div class="answer"><h3>${esc(run.question)}</h3>
      <p>${esc(run.error||run.answer||run.result||'No answer has been produced.')}</p>
      ${(run.sources||[]).map((d,i)=>`<details><summary>[${i+1}] ${esc(d.title)} <small>${esc(d.id)}</small></summary><p>${esc(d.text)}</p></details>`).join('')}</div>`
      return
    }
    if(!s){el.innerHTML='<p>Select a matching event to inspect its request and response.</p>';return}
    if(this.pane==='json'){
      el.innerHTML=`<div class="raw"><button data-copy="raw" aria-label="Copy JSON">${icon('copy')}</button><pre>${raw(s)}</pre></div>`
      return
    }
    const parent=run.spans.find(n=>n.id===s.parent),step=parent||s
    const name=s.agent||labels[s.kind]||'Step'
    const jump=(n,direction)=>`<button data-id="${esc(n.id)}">${direction==='down'?icon('down'):''}${esc(n.name)}${direction==='up'?icon('up'):''}</button>`
    const before=run.spans.filter(n=>s.parents?.includes(n.id))
    const after=run.spans.filter(n=>n.parents?.includes(s.id))
    const links=parent?jump(parent,'down'):before.map(n=>jump(n,'down')).join('')+after.map(n=>jump(n,'up')).join('')
    const requests=row=>Array.isArray(row.outputs?.tool_calls)?row.outputs.tool_calls:[]
    const chosen=requests(s)
    const totals=s.outputs?.usage
    const metrics=s.kind==='model'&&s.outputs?.model?`<section class="modelReceipt"><b>${esc(s.outputs.model)}</b>
      <span>${esc(totals?.prompt_tokens??'—')} input · ${esc(totals?.completion_tokens??'—')} output · ${s.outputs.cost_usd==null?'API cost unknown':'$'+Number(s.outputs.cost_usd).toFixed(6)+' API cost'}</span></section>`:''
    const link=(s.tool_call_id?[{id:s.tool_call_id}]:chosen).map(({id})=>{
      const match=s.tool_call_id?this.rows.find(n=>requests(n).some(t=>t.id===id)):this.rows.find(n=>n.tool_call_id===id)
      return `<div class="nativeCall"><small>Tool call · ${esc(id)}</small>
        ${match?jump(match,s.tool_call_id?'down':'up'):''}</div>`
    }).join('')
    const ready=!this.hasAttribute('standalone')&&run.isAgent&&!run.isWorkflow&&run.id&&step.resumable
    const handoff=s.handoff?`<div class="handoff">${esc(s.handoff.from)} ${icon('up')} ${esc(s.handoff.to)}</div>`:''
    const attempts=s.attempt_log||[]
    el.innerHTML=`<header>
      <div class="head"><small>${esc(name)} · ${esc(s.id)}</small><span>${icon('clock')}${time(s.ms)}</span></div>
      <h3>${esc(s.name)}</h3>
      <div class="head"><span class="status ${s.status==='error'?'bad':''}">${s.status==='error'?'Failed':s.status==='running'?'Running':step.reused?'Reused checkpoint':'Completed'}</span>
        <span>${s.start_ms==null?'':'+'+time(s.start_ms)+' · '}${s.parent?'Attempt '+(esc(s.attempt||1)):esc(count(s.attempts||1,'attempt'))}</span></div>
    </header>
    ${links||ready?`<div class="links">${links}${ready?`<button data-resume="${esc(step.batch||step.id)}" title="Run the entire turn and all following steps on a new branch">${icon('retry')}Rerun ${step.batch?'group ':''}from step ${esc(step.batch||step.id)}</button>`:''}</div>`:''}
    <div class="exchange">${metrics}${link}
    ${s.batch?'<p>Parallel tools · Step '+esc(s.batch)+'</p>':''}
    ${s.summary?'<p>'+esc(s.summary)+'</p>':''}${handoff}
    ${s.calls?.length?'<div class="outgoing">'+s.calls.map(c=>jump(c,'up')).join('')+'</div>':''}
    ${attempts.length>1?attempts.map(a=>`<details><summary>Attempt ${esc(a.attempt)} · ${esc(a.status)} · ${time(a.ms)}</summary><pre>${raw(a)}</pre></details>`).join(''):''}
    ${s.tool_result!==undefined?'<details><summary>Returned to model</summary>'+field(s.tool_result)+'</details>':''}
    ${payload('inputs',s.inputs)}
    ${s.status==='running'?'<p>Waiting for response…</p>':s.status==='error'?payload('error',s.error,true):payload('outputs',s.outputs)}
    </div>`
  }
}
customElements.define('communication-view',Communication)
})()
