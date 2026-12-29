'use strict'

// A project keeps one editable chain. Reading a trace never changes its settings.
function createChain(root,host){
root.append(document.getElementById('chainTemplate').content.cloneNode(true))
const $=selector=>root.querySelector(selector)
const calls=$('communication-view')
const catalog=host.catalog.chain
const models=host.models
let slug,active,config,historyList=[],selected=-1,zoom=1,playing,view='calls',baseline,requestId=0
let agent=null,fork=null,decisions=[],pending=false,failed=null
let surface='observe',answer=null,editor,editingDraft,editingWriter
const drafts=new Map()
const modes={lexical:'BM25',dense:'Dense',hybrid:'Hybrid',graph:'GraphRAG'}
function settings(key=slug){
  const draft=(key===slug?config:drafts.get(key)?.config)||host.applied?.(key)
  return {...structuredClone(draft||catalog.defaults),...models.chain()}
}
const trace=()=>agent||failed||active
const api=(action,data={})=>host.chainRequest(slug,action,data)
function updateAddress(){
  if(surface!=='observe'){
    host.state({surface},answer||active||{version:null,config:settings()},models.chain())
    return
  }
  if(!trace())return
  const graph=$('graph-viewer')
  host.state({surface,tab:view,workflowRun:agent?.isWorkflow?agent.id:null,chainRun:agent?.isWorkflow||failed?null:active?.id,source:agent?.isWorkflow?'workflow':agent?'agents':null,
    layout:view==='network'?graph.layout:null,map:view==='network'?graph.mode:null},trace(),models.chain())
}
function switchView(name,focus){
  const t=trace()
  if(!t)return
  stop();calls.pause()
  const tabs=[...root.querySelectorAll('[data-tab]')]
  for(const b of tabs){
    const key=b.dataset.tab
    b.hidden=failed?key!=='calls':agent?!['calls','network','timeline'].includes(key):
      key==='checks'&&!active.decision?.trace
  }
  view=tabs.some(b=>!b.hidden&&b.dataset.tab===name)?name:'calls'
  for(const b of tabs){
    b.setAttribute('aria-pressed',b.dataset.tab===view)
    $('#'+b.dataset.tab).hidden=b.dataset.tab!==view
  }
  if(view==='checks')drawChecks()
  if(view==='network')$('graph-viewer').show(t)
  if(view==='timeline')$('trace-timeline').show(t)
  if(view==='compare')comparison()
  if(view==='canvas'){canvas();inspect()}
  if(view==='calls')calls.show(t,focus)
  updateAddress()
}
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const paths={
 network:'M10 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 11a3 3 0 1 1-6 0 3 3 0 1 1 6 0M9 19a3 3 0 1 1-6 0 3 3 0 1 1 6 0M10 6l6 4m-9-2-.6 8M9 18l8-5',
 timeline:'M3 3v18h18M6 6h5v2H6zM10 11h8v2h-8zM15 16h6v2h-6z',
 graph:'M3 3h6v6H3zM15 15h6v6h-6zM6 9v6q0 3 3 3h6M9 6h6q3 0 3 3v6',
 time:'M4 5v5h5M4 10a9 9 0 1 1 2 8M12 7v6l3 1',
 settings:'M4 7h6m4 0h6M4 17h10m4 0h2M10 4h4v6h-4zM14 14h4v6h-4z',
 play:'M6 4v16l13-8Z',prev:'M6 5v14M18 5 8 12l10 7z',next:'M18 5v14M6 5l10 7L6 19z',
 check:'M9 6h12M9 12h12M9 18h12M2 5l1 2 3-4M2 11l1 2 3-4M2 17l1 2 3-4',
 compare:'M3 5h7v14H3zM14 5h7v14h-7z',download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 refresh:'M4 4v6h6M4 10a8 8 0 1 1 1 7',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 record:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0M4 6v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
 input:'M4 4h16v13H9l-5 4ZM8 9h8m-8 4h5',
 rank:'M4 6h12M4 12h8M4 18h4m11-7v8m-3-3 3 3 3-3',
 context:'M5 4h14v16H5zM9 9h6M9 13h6M9 17h3',
 prompt:'M8 4H6Q4 4 4 7v2q0 3-3 3 3 0 3 3v2q0 3 2 3h2M16 4h2q2 0 2 3v2q0 3 3 3-3 0-3 3v2q0 3-2 3h-2M10 12h4',
 route:'M12 21V11Q12 5 5 5H2m4-3L2 5l4 3M12 13q0-8 7-8h3m-4-3 4 3-4 3',
 parser:'M12 2 3 5v6q0 7 9 11 9-4 9-11V5ZM8 12l3 3 5-6',
 stop:'M5 5h14v14H5ZM9 12h6',model:'M4 4h16v16H4zM8 1v3m8-3v3M1 8h3m-3 8h3M8 20v3m8-3v3m4-15h3m-3 8h3M9 9h6v6H9z',
 filter:'M3 4h18l-7 9v6l-4 2v-8Z',pause:'M8 4v16m8-16v16'
}
paths.policy=paths.check
function icon(name){return '<svg class="glyph" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[name]+'"/></svg>'}
root.querySelectorAll('[data-icon]').forEach(b=>b.insertAdjacentHTML('afterbegin',icon(b.dataset.icon)))
$('#magnify').innerHTML=icon('search')
const palette={
    violet:['#5c45cc','#ece8ff'],blue:['#2063b8','#e3f0ff'],teal:['#04796b','#d8f5ec'],amber:['#a75a12','#fff0d5'],pink:['#a74073','#fbe8f1']
}
function symbol(kind){
  const [tone,wash]=palette[({input:'violet',record:'teal',search:'blue',rank:'blue',policy:'teal',route:'amber',context:'pink',prompt:'violet',parser:'teal',stop:'amber',model:'pink',filter:'blue'})[kind]]
  return '<span class="symbol" style="--tone:'+tone+';--wash:'+wash+'">'+icon(kind)+'</span>'
}
const pretty=value=>'<pre>'+escape(JSON.stringify(value,null,2))+'</pre>'
const clock=at=>new Date(at).toLocaleString([], {month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'})
const speed=ms=>ms<.1?'<0.1 ms':ms.toFixed(2)+' ms'
function problem(e){$('#problem').textContent=e.message}
function stamp(run){
  return escape(run.origin)+' · revision '+run.version+' · '+clock(run.created)
}
const count=(n,word,plural=word+'s')=>n+' '+(n===1?word:plural)
function heading(step){
  const d=step.outputs
  switch(step.kind){
    case 'input':return count(d.terms.length,'term')
    case 'search':return count(d.scanned,'source')
    case 'filter':return d.matches.length+' retained'
    case 'rank':return count(d.sources.length,'match','matches')
    case 'record':return 'Revision '+d.revision
    case 'policy':return d.flags.length?d.flags.length+' flagged':'Checks clear'
    case 'route':return d.selected==='answer'?'Evidence found':'No evidence'
    case 'context':return count(step.calls.filter(c=>c.name==='Extract passage'&&c.status==='ok').length,'excerpt')
    case 'prompt':return d.length+' characters'
    case 'model':return 'Model inference'
    case 'parser':return d.citations.length+' cited'
    case 'stop':return 'Abstained'
  }
}
function layout(compact){
  const spans=active.spans
  const coords={}
  let last=0,libIndex=0,outIndex=0
  if(compact){
    // Keep the two parallel tools in their own lanes, even with extra search steps.
    for(const s of spans){
      let x=0,y=0
      switch(s.kind){
        case 'input':x=.5;break
        case 'search':case 'filter':case 'rank':y=++libIndex;break
        case 'record':x=1;y=1;break
        case 'policy':x=1;y=2;break
        case 'route':x=.5;y=libIndex+1;break
        default:
          x=[0,1,1,0][outIndex]
          y=libIndex+2+Math.floor(outIndex++/2)
      }
      coords[s.id]={x:12+x*242,y:12+y*125}
    }
    return {coords,width:476,height:Math.max(...Object.values(coords).map(p=>p.y))+104}
  }
  for(const s of spans){
    let x,y
    switch(s.kind){
      case 'input':x=0;y=0;break
      case 'search':case 'filter':case 'rank':
        y=Math.floor(libIndex/2);x=y%2===0?1+libIndex%2:2-libIndex%2;last=y;libIndex++;break
      case 'record':x=0;y=last+1;break
      case 'policy':x=1;y=last+1;break
      case 'route':x=2;y=last+1;break
      default:x=outIndex>=3?outIndex-3:2-outIndex;y=last+2+Math.floor(outIndex/3);outIndex++
    }
    coords[s.id]={x:24+x*261,y:16+y*136}
  }
  return {coords,width:780,height:Math.max(...Object.values(coords).map(p=>p.y))+108}
}
function canvas(){
  const el=$('#board'),area=$('#viewport'),sheet=$('#sheet')
  const compact=area.offsetWidth<615
  const {coords,width,height}=layout(compact)
  el.classList.toggle('compact',compact)
  el.style.width=width+'px';el.style.height=height+'px'
  const fitWidth=(area.offsetWidth-4)/width
  const fit=compact?Math.min(fitWidth,1):Math.min(fitWidth,Math.max(.79,(area.offsetHeight-4)/height),1.45)
  if(compact)area.style.flex='0 0 '+Math.ceil(height*fit+3)+'px'
  else area.style.removeProperty('flex')
  const scale=zoom*fit
  sheet.style.width=Math.ceil(width*scale)+'px'
  sheet.style.height=Math.ceil(height*scale)+'px'
  sheet.style.marginTop=Math.max(0,(area.clientHeight-height*scale)/2)+'px'
  el.style.transform='scale('+scale+')'
  $('#fit').textContent=Math.round(scale*100)+'%'
  const wires=$('#wires')
  wires.setAttribute('viewBox','0 0 '+width+' '+height)
  let lines='',html=''
  active.spans.forEach((s,i)=>{
    const pos=coords[s.id]
    const later=!!playing&&i>selected
    for(const parent of s.parents){
      const a=coords[parent],b=pos
      let d
      if(a.y===b.y){
        const dir=a.x<b.x?1:-1
        d='M'+(a.x+(dir>0?210:0))+' '+(a.y+46)+'H'+(b.x+(dir>0?-4:214))
      }else{
        const x=a.x+105,x2=b.x+105,y=a.y+92,y2=b.y-4
        d='M'+x+' '+y+'V'+(y2-29)+'Q'+x+' '+(y2-19)+' '+(x+Math.sign(x2-x)*10)+' '+(y2-19)+'H'+(x2-Math.sign(x2-x)*10)+'Q'+x2+' '+(y2-19)+' '+x2+' '+(y2-9)+'V'+y2
      }
      const mode=selected===i?'bright':'plain'
      lines+='<path d="'+d+'" stroke="'+(mode==='bright'?'#11806a':'#8193b1')+'" opacity="'+(later?.22:1)+'" stroke-width="1.9" fill="none" marker-end="url(#'+mode+')"/>'
    }
    html+=`<button class="node ${selected===i?'active':''} ${later?'future':''}" style="top:${pos.y}px;left:${pos.x}px" data-index="${i}" aria-pressed="${selected===i}"><div class="row">${symbol(s.kind)}<b>${escape(s.name)}</b></div><div class="line"><span>${escape(heading(s))}</span><span class="time">${escape(speed(s.ms))}</span></div></button>`
  })
  wires.innerHTML='<defs>'+['plain','bright'].map((id,i)=>'<marker id="'+id+'" markerWidth="8" markerHeight="8" refX="5" refY="3" orient="auto"><path fill="'+(i?'#11806a':'#8193b1')+'" d="M0 0 6 3 0 6Z"/></marker>').join('')+'</defs>'+lines
  $('#nodes').innerHTML=html
  $('#position').textContent=selected<0?active.spans.length+' steps':(selected+1)+' / '+active.spans.length
  $('#origin').textContent=active.origin+' · revision '+active.version
  $('#replay').innerHTML=playing?icon('pause')+'Pause':icon('play')+'Replay'
  $('#previous').disabled=selected<=0
  $('#next').disabled=selected>=active.spans.length-1
}
function sources(run){
  return run.sources.map(d=>{
    const position=run.evidence.offered.indexOf(d.id)
    const ref=position<0?'Not offered ·':`[${position+1}]`
    return `<details><summary><span>${d.score.toFixed(1)}</span>${ref} ${escape(d.title)}</summary><p>${escape(d.text)}</p><small>Matched terms · ${escape(d.terms.join(', ')||'Related terms')}</small></details>`
  }).join('')
}
function inspect(){
  const el=$('#inspector')
  $('#answerTab').setAttribute('aria-pressed',selected===-1)
  $('#inspectTab').setAttribute('aria-pressed',selected>=0)
  if(selected<0){
    el.innerHTML=`<h3>${active.status==='abstained'?'Evidence needed':'Case answer'}</h3><small>${active.config.model?'Model answer':'Extractive answer'} · ${count(active.citations.length,'citation')}</small><p class="answer">${escape(active.answer)}</p>
    ${CalderDesigner.receipt(active.evidence)}<h3>Ranked sources</h3><p class="muted">Relevance score out of 100</p>${sources(active)||'<p class="answer">No sources cleared the filter.</p>'}`
  }else{
    const s=active.spans[selected]
    const details={input:'Normalize the question and record the source revision.',record:'Read current business records independently of the text search.',search:'Score each eligible passage using word frequency, rarity and document length.',filter:'Transform the candidates before ranking.',rank:'Apply the configured minimum score and maximum source count.',policy:'Flag unresolved business decisions from the active case.',route:'Require at least one source before composing a response.',context:'Extract the sentences with the strongest question overlap.',prompt:'Insert the current facts and citations into your template.',model:'Ask the selected model for cited claims about the excerpts.',parser:'Reject citation numbers that do not resolve to retrieved sources.',stop:'No source survived the configured search. Stop before composing a response.'}
    el.innerHTML=`<div class="row">${symbol(s.kind)}<div><h3>${escape(s.name)}</h3><small>Step ${selected+1} · ${escape(speed(s.ms))} · ${s.attempts} attempt${s.attempts===1?'':'s'}</small></div></div>
    <p class="answer">${details[s.kind]}</p>
    <details open><summary>Output</summary>${pretty(s.outputs)}</details><details><summary>Input</summary>${pretty(s.inputs)}</details>
    <small>${s.parents.length?'From '+s.parents.map(id=>escape(active.spans.find(n=>n.id===id).name)).join(' and '):'Starts the chain'}</small>`
  }
  el.scrollTop=0
}
function stop(){clearInterval(playing);playing=null}
function step(i,replaying=false){
  if(!replaying)stop()
  selected=Math.max(-1,Math.min(i,active.spans.length-1))
  canvas();inspect()
  const node=$('.node.active')
  if(node){
    const area=$('#viewport'),a=area.getBoundingClientRect(),b=node.getBoundingClientRect()
    if(b.left<a.left||b.right>a.right||b.top<a.top||b.bottom>a.bottom){
      area.scrollBy({left:b.left+b.width/2-a.left-a.width/2,top:b.top+b.height/2-a.top-a.height/2})
    }
  }
}
function replay(){
  if(playing){step(selected);return}
  let i=0
  playing=setInterval(()=>{
    if(++i>=active.spans.length){step(-1);return}
    step(i,true)
  },1150)
  step(0,true)
}
function drawChecks(){
  const r=active
  const path=r.decision.trace.map(s=>s.node).concat(r.decision.cursor)
  const history=decisions.filter(e=>e.version<=r.version)
  const historyHint=history.some(e=>e.id)?'Open a linked revision to test its original records without changing the current case.':'These actions predate saved snapshots. New decisions will include links to their original records.'
  const eventLink=e=>e.id?`<a class="revision" href="/lab/?view=observability&amp;panel=traces&amp;project=${slug}&amp;chainRun=${e.id}">View revision ${e.version} ↗</a>`:'<small>Revision '+e.version+'</small>'
  $('#checks').innerHTML=`<h2>${escape(catalog.products[slug].name)} decision log</h2>
  <p>${stamp(r)}</p>
  <ol class="transition" aria-label="Checkpoint transition">${path.map((node,i)=>`<li><span>${i===path.length-1?'Waiting':i===0?'Started at':'Completed'}</span><strong>${escape(node)}</strong></li>`).join('')}</ol>
  <div class="review"><div><h3>Case checks</h3>
  ${r.checks.map(c=>`<div class="log"><b>${escape(c.name)}</b><span class="status ${c.level==='warn'?'warn':''}">${escape(c.value)}</span><span>${escape(c.detail)}</span></div>`).join('')}
  <h3>Latest action</h3><p>${escape(r.event[0]?.summary||'Loaded the initial sample records.')}</p>
  <details><summary>Saved workflow transition</summary>${pretty(r.decision.trace)}</details></div>
  <div><h3>Case history</h3>
    <p>${history.length?historyHint:'Decisions made in the app will appear here.'}</p>
    <div class="history">${history.map(e=>`<article><div class="line">${eventLink(e)}<small>${clock(e.at)}</small></div><p>${escape(e.summary)}</p></article>`).join('')}</div>
  </div></div>`
}
function compareSide(r){
  const lines=[['Case revision',r.version],['Outcome',r.status],['Engine steps',r.spans.length],['Time',speed(r.duration)],['Sources',r.sources.length+' of '+r.config.limit],['Score cutoff',r.config.minimum],['Filters',r.config.filters.join(' → ')||'None'],['Citations',r.citations.length+' of '+r.evidence.offered.length+' offered'],['Related terms',r.config.expand?'On':'Off'],['Reranking',r.config.rerank?'On':'Off'],['Mode',r.config.model?r.config.profile||'Model':'Extractive'],['Tokens',r.usage?.calls?r.usage.total??'Unknown':'—']]
  return `<h3>${escape(r.origin)} · ${clock(r.created)}</h3><p>${escape(r.question)}</p>${lines.map(([k,v])=>'<div class="line"><span>'+k+'</span><b>'+escape(v)+'</b></div>').join('')}<div class="answer">${escape(r.answer)}</div>${sources(r)}`
}
function comparison(){
  const log=historyList.filter(r=>r.id!==active.id)
  const el=$('#compare')
  if(!log.length){el.innerHTML='<h2>Compare runs</h2><p>Run the chain twice with different questions or settings to compare the answers, scores and timings.</p><button id="first" class="primary">Open in Playground</button>';$('#first').onclick=()=>host.surface('play',{chain:true});return}
  el.innerHTML=`<h2>Compare with a saved run</h2><p>Use the same revision to isolate the effect of a change to your chain.</p><select aria-label="Comparison run" id="against">${log.map(r=>`<option value="${r.id}">${stamp(r)} · ${escape(r.question.slice(0,42))}</option>`).join('')}</select><div class="columns"><div>${compareSide(active)}</div><div id="other"></div></div>`
  const select=$('#against')
  const compare=async()=>{
    const other=await api('load',{id:select.value})
    if($('#against')!==select||select.value!==other.id)return
    $('#other').innerHTML=compareSide(other)
    const names={profile:'model profile',limit:'source limit',minimum:'score cutoff',expand:'related terms',rerank:'reranking',model:'model',note:'trial note',passages:'passage limit',filters:'filter sequence',template:'response template'}
    const delta=Object.keys(names).filter(k=>JSON.stringify(active.config[k])!==JSON.stringify(other.config[k]))
    if(active.question!==other.question)delta.unshift('question')
    if(active.version!==other.version)delta.unshift('case revision')
    const summary=el.querySelector('p')
    summary.textContent=delta.length?'Changed '+delta.map(k=>names[k]||k).join(', ')+'.':'Both runs use the same revision, question and settings.'
    for(const key of ['template','note']){
      if(!delta.includes(key))continue
      el.querySelectorAll('.columns>div').forEach((side,i)=>side.insertAdjacentHTML('beforeend','<details open><summary>'+escape(names[key])+'</summary><pre>'+escape((i?other:active).config[key]||'None')+'</pre></details>'))
    }
    const rows=el.querySelectorAll('.columns>div:first-child .line')
    el.querySelectorAll('#other .line').forEach((row,i)=>{
      const changed=row.textContent!==rows[i].textContent
      row.classList.toggle('changed',changed);rows[i].classList.toggle('changed',changed)
    })
  }
  select.onchange=()=>{el.querySelector('.columns>div').innerHTML=compareSide(active);compare().catch(problem)}
  if(log.some(r=>r.id===baseline))select.value=baseline
  select.onchange()
}
function drawer(title,content){
  stop();$('#drawerTitle').textContent=title;$('#panel').innerHTML=content
  if(!$('#drawer').open)$('#drawer').showModal()
  $('#drawer').scrollTop=0
}
function closeDrawer(){$('#drawer').close()}
function saveFile(data,name){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
  a.download=name+'.json';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1200)
}
function diagram(filters){
  const node=(kind,title,info,field)=>{
    const tag=field?'button':'div'
    return `<${tag} class="cpNode" ${field?'data-field="'+field+'"':''}>${symbol(kind)}<span><b>${escape(title)}</b><small>${escape(info)}</small></span></${tag}>`
  }
  const mode=$('#chainMode').value,profile=$('#chainProfile').value
  const shared=mode!=='lexical'||CalderDesigner.readControls($('#chainEvidence')).advanced
  $('#expand').disabled=$('#rerank').disabled=shared
  $('#termHint').hidden=!shared
  const passages=Math.min(+$('#passages').value,+$('#limit').value)
  const label=host.catalog.profiles.find(p=>p.id===profile)?.label
  const steps=filters.map((f,i)=>node('filter',f,'Filter '+(i+1),'transforms')).join('')
  $('#chainMap').innerHTML=`
    <div class="cpStart">${icon('input')}Read question</div>
    <div class="cpSplit cpJoin">
      <div>${node('search','Search sources',modes[mode]+($('#note').value.trim()?' + trial note':''),'chainMode')}
        ${steps}
        ${node('rank',shared||$('#rerank').checked?'Rerank passages':'Filter passages','Top '+$('#limit').value+' · minimum '+$('#minimum').value,'limit')}</div>
      <div>${node('record','Read case','Project records')}
        ${node('policy','Check rules','Flag open issues')}</div>
    </div>
    <div class="cpStart cpGate">${icon('route')}Evidence available?</div>
    <div class="cpSplit">
      <div><strong>Yes</strong>
        ${node('context','Select excerpts','Up to '+count(passages,'passage'),'passages')}
        ${node('prompt','Render prompt',count($('#template').value.length,'character'),'template')}
        ${profile?node('model','Draft claims',label,'chainProfile'):''}
        ${node('parser','Check citations',profile?'Model answer':'Offline excerpts','chainProfile')}
      </div><div><strong>No</strong>${node('stop','Withhold answer','Missing evidence')}</div>
    </div>`
}
function build(){
  if(editingDraft===config&&editingWriter===models.chain().profile)return
  editingDraft=config
  editingWriter=models.chain().profile
  const original=settings()
  const storage='studio-presets-v1-'+(host.catalog.storage||'')+slug
  let presets=[]
  try{
    const stored=JSON.parse(localStorage.getItem(storage)||'[]')
    if(Array.isArray(stored))presets=stored.filter(p=>p?.name&&Array.isArray(p.config?.filters))
  }catch{}
  const fields=$('#chainFields')
  fields.innerHTML=`<h3>Chain settings</h3>
    <div class="row"><select id="preset" aria-label="Saved configuration"><option value="">Current draft</option><option value="default">Default chain</option>${presets.map((p,i)=>'<option value="'+i+'">'+escape(p.name)+'</option>').join('')}</select><button class="border" id="store">Save preset</button></div>
    <div id="storeForm" hidden><div class="row"><input placeholder="Preset name" maxlength="44" aria-label="Preset name" id="presetName"><button id="confirmStore" class="primary">Save</button></div></div>
    <div id="validation" role="alert"></div>
    <label>Chain writer<select id="chainProfile">${models.options(original.profile)}</select></label>
    <small>Opening in Playground or Evaluate applies this writer and retrieval settings in this tab.${host.catalog.integrated?' Ask agent uses them too.':''} Trial notes stay in Playground.</small>
    <details open><summary>Retrieve evidence</summary>
    <label>Retrieval strategy<select id="chainMode">${Object.entries(modes).map(([k,label])=>`<option value="${k}">${label}</option>`).join('')}</select></label>
    <div class="row"><label>Max sources<input id="limit" type="number" min="1" max="6" required></label><label>Minimum score<input id="minimum" type="number" min="0" max="100" required></label></div>
    <label><input id="expand" type="checkbox">Match related business terms</label>
    <label><input id="rerank" type="checkbox">Rerank by question coverage</label>
    <small id="termHint">These two options apply to basic BM25 search.</small>
    <details><summary>Advanced retrieval</summary><div id="chainEvidence"></div></details></details>
    <details open><summary>Processing order</summary><p class="muted">Add up to four filters between search and ranking.</p>
    <div id="transforms"></div>
    <div class="row"><select id="filter" aria-label="New processing step">${catalog.filters.map(n=>'<option>'+escape(n)+'</option>').join('')}</select><button id="insert" class="border">Add step</button></div></details>
    <details><summary>Additional source</summary><p>Use synthetic plain text. A note affects only this chain. It is retained with the run.</p>
    <label>Trial note<textarea id="note" maxlength="6000" rows="4"></textarea></label></details>
    <details><summary>Compose the answer</summary>
    <label>Max passages for the writer<input id="passages" type="number" min="1" max="3" required></label>
    <small>The writer can use up to three matching sources within the evidence budget. Choose one to restrict the answer to a single source.</small>
    <label>Response template<textarea id="template" maxlength="1600" rows="4" required></textarea></label>
    <p class="muted">Include both <code>{facts}</code> and <code>{evidence}</code>. Keep the numbered references in the evidence intact.</p>
    <p class="muted">The model receives the question and numbered excerpts. Calder verifies citations and presents the case record separately. The offline template inserts facts directly.</p></details>
    <button id="default">Restore defaults</button>`
  let filters=[]
  function refresh(){
    $('#validation').textContent=''
    $('#store').textContent='Save preset'
    diagram(filters)
  }
  function renderFilters(){
    $('#transforms').innerHTML=filters.map((f,i)=>`<div class="row"><b>${i+1}. ${escape(f)}</b><span class="spacer"></span><button aria-label="Move step ${i+1} up" data-up="${i}" ${i?'':'disabled'}>↑</button><button aria-label="Remove step ${i+1}" data-remove="${i}">×</button></div>`).join('')
    $('#insert').disabled=filters.length===4
  }
  $('#insert').onclick=()=>{if(filters.length<4)filters.push($('#filter').value);renderFilters();refresh()}
  $('#transforms').onclick=e=>{
    if(e.target.dataset.remove!==undefined)filters.splice(Number(e.target.dataset.remove),1)
    if(e.target.dataset.up){const i=+e.target.dataset.up;if(i)[filters[i],filters[i-1]]=[filters[i-1],filters[i]]}
    renderFilters();refresh()
  }
  function populate(c){
    filters=c.filters.slice()
    renderFilters()
    for(const key of ['template','note','limit','passages','minimum'])$('#'+key).value=c[key]
    for(const key of ['expand','rerank'])$('#'+key).checked=c[key]
    $('#chainEvidence').innerHTML=CalderDesigner.evidenceControls(c.evidence,host.catalog.evidence)
    $('#chainMode').value=c.mode||'lexical'
    $('#chainProfile').value=c.model?(c.profile||''):''
    refresh()
    if($('#chainProfile').selectedIndex<0)$('#validation').textContent='The saved model is unavailable. Choose a chain writer.'
  }
  fields.oninput=refresh
  $('#chainMap').onclick=e=>{
    const field=e.target.closest('[data-field]')?.dataset.field
    if(!field)return
    const el=$('#'+(field==='transforms'?'filter':field))
    if(el.closest('details'))el.closest('details').open=true
    el.focus()
  }
  function read(){
    if($('#chainProfile').selectedIndex<0){$('#validation').textContent='Choose an available writer.';return}
    for(const input of fields.querySelectorAll('input[type=number],textarea')){
      if(input.checkValidity()&&!(input.type==='number'&&input.value===''))continue
      for(let d=input.closest('details');d;d=d.parentElement.closest('details'))d.open=true
      input.focus();input.reportValidity()
      $('#validation').textContent='Check the highlighted field.'
      return
    }
    const values={filters:[...filters],mode:$('#chainMode').value,evidence:CalderDesigner.readControls($('#chainEvidence'))}
    for(const key of ['limit','minimum','passages','template','note']){
      const input=$('#'+key)
      values[key]=input.type==='number'?input.valueAsNumber:input.value
    }
    for(const key of ['expand','rerank'])values[key]=$('#'+key).checked
    Object.assign(values,CalderModels.chainSettings($('#chainProfile').value))
    const names=new Set()
    const rest=values.template.replace(/{{|}}|\{(facts|evidence)\}/g,(_,field)=>{if(field)names.add(field);return ''})
    if(names.size!==2||/[{}]/.test(rest)){
      $('#validation').textContent='Use both {facts} and {evidence} and no other variables.'
      $('#template').closest('details').open=true;$('#template').focus();return
    }
    return values
  }
  populate(original)
  const defaults={...catalog.defaults,...models.chain()}
  $('#preset').onchange=e=>populate(e.target.value===''?original:e.target.value==='default'?defaults:presets[+e.target.value].config)
  $('#default').onclick=()=>{$('#preset').value='default';populate(defaults)}
  $('#store').onclick=()=>{$('#storeForm').hidden=false;$('#presetName').focus()}
  $('#confirmStore').onclick=()=>{
    const name=$('#presetName').value.trim(),c=read()
    if(!c||!name){$('#validation').textContent='Choose a name and valid settings.';return}
    const i=presets.findIndex(p=>p.name===name)
    if(i<0){$('#preset').add(new Option(name,String(presets.length)));presets.push({name,config:c})}
    else presets[i].config=c
    try{localStorage.setItem(storage,JSON.stringify(presets))}
    catch{$('#validation').textContent='This browser could not save the preset.';return}
    $('#storeForm').hidden=true
    $('#preset').value=String(i<0?presets.length-1:i)
    $('#validation').textContent=''
    $('#store').textContent='Saved locally'
  }
  editor=destination=>{
    const c=read()
    if(!c)return
    models.save({chain:c.profile})
    config=c
    host.surface(destination,destination==='evaluate'?{chainConfig:settings()}:{chain:true})
  }
}
function editSurface(){
  const editing=surface==='build'
  $('#chainSetup').hidden=!editing
  $('#playResult').hidden=editing
  $('#ask').hidden=false
  $('#agentSource').hidden=$('.bar').hidden=true
  for(const btn of root.querySelectorAll('[data-tab]'))$('#'+btn.dataset.tab).hidden=true
  $('#run').innerHTML=icon('play')+(editing?'Open in Playground':'Run chain')
  $('#settings').hidden=!editing
  $('#settings').innerHTML=icon('check')+'Use in Evaluate'
  $('#settings').onclick=()=>editor('evaluate')
  const scope=$('#scope')
  scope.hidden=!fork
  if(fork){
    scope.innerHTML=`Using saved revision ${answer.version}. New runs use this snapshot.<button id="live">Return to current case</button>`
    $('#live').onclick=()=>{fork=null;answer=null;scope.hidden=true;if(!editing)playResult();updateAddress()}
  }
  if(editing)build()
  else playResult()
  updateAddress()
}
function playResult(){
  const r=answer,c=settings()
  const el=$('#playResult')
  const summary=`<p class="cpSummary">${escape(modes[c.mode])} · Top ${escape(c.limit)} · Up to ${count(Math.min(c.limit,c.passages),'passage')} · ${count(c.filters.length,'filter')}${c.note?' · Trial note included':''}</p>`
  if(!r){
    el.innerHTML=summary+`<section><h3>Try a question</h3>
      ${catalog.products[slug].examples.map((q,i)=>`<button class="cpExample" data-try="${i}">${icon('input')}${escape(q)}</button>`).join('')}</section>`
    for(const btn of el.querySelectorAll('[data-try]'))btn.onclick=()=>{
      $('#question').value=catalog.products[slug].examples[btn.dataset.try];$('#question').focus()
    }
    return
  }
  if(r.status==='streaming'){
    el.innerHTML=summary+'<section id="chainProgress" role="status">Running chain…</section>'
    return
  }
  el.innerHTML=summary+`<section>
    <div class="row"><h3>${r.status==='abstained'?'Evidence needed':r.error?'Failed attempt':'Chain answer'}</h3>
      <button class="border" id="inspectTrace">${icon('timeline')}Inspect trace</button></div>
    <small>Last run · ${escape(modes[r.config.mode])} · Top ${escape(r.config.limit)} · ${r.spans.length} steps · ${escape(speed(r.duration))} · ${escape(CalderModels.usageLine(r.usage)||(r.error?'Unfinished run':'0 model calls'))}</small>
    <h4>${escape(r.question)}</h4>
    <p class="answer">${escape(r.error||r.answer)}</p>
    ${r.sources?CalderDesigner.receipt(r.evidence)+sources(r):''}
  </section>`
  $('#inspectTrace').onclick=()=>{
    if(r.error)failed=r
    else{active=r;failed=null}
    agent=null
    host.surface('observe',{chain:true,tab:'calls',id:r.id})
  }
}
function display(r,tab=view,focus){
  active=r;agent=null;failed=null;selected=-1;zoom=1
  render(tab,focus)
  $('#viewport').scrollTo(0,0)
}
function render(tab,focus){
  if(surface!=='observe'){
    playResult();updateAddress()
    return
  }
  const r=trace()
  $('#chainSetup').hidden=$('#playResult').hidden=$('#ask').hidden=$('#scope').hidden=true
  $('#agentSource').hidden=$('.bar').hidden=false
  $('#agentSource b').textContent=r.question
  $('#transfer').hidden=!agent||!!r.isWorkflow
  $('#transfer').disabled=!r.id||!!r.isWorkflow
  $('#transfer').title=r.id?'Use this agent snapshot as the chain input':'Run project agents in Playground to save a snapshot first'
  $('#useSnapshot').hidden=!!agent
  $('#useSnapshot').textContent=r.id?'Use snapshot in Playground':'Open in Playground'
  $('#useSnapshot').onclick=()=>{
    if(r.id){
      fork=r.id;answer=r;config=structuredClone(r.config)
      $('#question').value=r.question
    }
    host.surface('play',{chain:true})
  }
  const state={answered:'Answered',running:'Paused',abstained:'Abstained',failed:'Failed'}
  $('#stats').innerHTML=`<span class="status ${r.status==='answered'?'':'warn'}">${state[r.status]||'In progress'}</span><span>${r.spans.length} steps</span><span>${escape(speed(r.duration))}</span>`
  switchView(tab,focus)
}
function useAgent(t,tab='calls',focus){
  ++requestId
  agent=t;failed=null;$('#problem').textContent=''
  render(tab,focus)
}
async function loadProduct(key,runId=null,tab='calls'){
  if(key!==slug)return
  const id=++requestId
  stop();calls.pause();$('#problem').textContent=''
  root.host.inert=true
  try{
    const info=await api('preview')
    if(id!==requestId)return
    historyList=info.runs;decisions=info.decisions
    const saved=runId?await api('load',{id:runId}):null
    if(id!==requestId)return
    display(saved||info.current,tab)
  }catch(e){
    if(id!==requestId)return
    active=failed=agent=null
    $('#agentSource').hidden=$('.bar').hidden=true
    for(const btn of root.querySelectorAll('[data-tab]'))$('#'+btn.dataset.tab).hidden=true
    problem(e)
  }
  finally{if(id===requestId)root.host.inert=false}
}
async function run(e,transfer=false){
  e?.preventDefault()
  if(pending)return
  if(!models.authorize(models.chain()))return
  const id=++requestId
  const body=transfer?{question:agent.question,agent:agent.id,config:settings()}:
    {question:$('#question').value.trim(),config:settings(),fork}
  const previous=trace(),priorAnswer=answer
  stop();calls.pause();pending=true;host.busy(true)
  models.begin('Starting the chain')
  $('#problem').textContent=''
  $('#ask').inert=true;$('#transfer').disabled=true
  $('.bar').inert=true
  const live={question:body.question,agent_parent:body.agent,status:'streaming',duration:0,spans:[],version:trace()?.version,config:body.config}
  if(!transfer)answer=live
  agent=null;failed=live
  render('calls')
  try{
    const r=await CalderModels.stream('/lab/api/chain',{...body,action:'run',project:slug,profile_revision:host.catalog.profile_revision},event=>{
      models.receive(event)
      if(event.type==='delta'||event.type==='tool_delta')return
      if(id!==requestId)return
      const index=live.spans.findIndex(s=>s.id===event.id)
      if(event.type==='start'){
        if(index<0)live.spans.push({...event,status:'running',ms:0,calls:[],attempts:event.attempt})
        else Object.assign(live.spans[index],{attempts:event.attempt,status:'running'})
      }
      if(event.span&&index>=0)live.spans[index]=event.span
      if(event.parent){
        const parent=live.spans.find(s=>s.id===event.parent)
        if(parent){
          const child=parent.calls.find(c=>c.id===event.id)
          if(child)Object.assign(child,event)
          else parent.calls.push(event)
        }
      }
      live.duration=Math.max(live.duration,event.start_ms+(event.ms||0))
      const status=live.spans.length+' steps · '+event.name
      if(transfer){$('#stats').textContent=status;calls.show(live,event.id)}
      else $('#chainProgress').textContent=status
    })
    if(id!==requestId)return
    baseline=active?.id
    historyList.unshift(r);historyList.length=Math.min(60,historyList.length)
    if(!transfer)answer=r
    display(r,'calls')
  }catch(error){
    if(id!==requestId)return
    live.status='failed';live.error=error.message
    if(live.spans.length)render('calls',live.spans.find(s=>s.status==='error')?.id)
    else if(transfer)useAgent(previous)
    else{answer=priorAnswer;failed=null;playResult();updateAddress()}
    problem(error)
  }finally{
    pending=false;models.finish();host.busy(false);$('#ask').inert=false;$('.bar').inert=false;$('#transfer').disabled=false
  }
}
function historyPanel(){
  drawer('Chain history','<p>Open a saved question or decision to use its original records.</p><div id="runs"></div>')
  api('history').then(info=>{
    if(!$('#runs'))return
    historyList=info.runs
    $('#runs').innerHTML=historyList.map(r=>`<button class="stack" data-run="${r.id}">${escape(r.question)}<small>${stamp(r)} · ${escape(r.status)}</small></button>`).join('')||'<p class="muted">No saved runs yet. Run the chain or make a decision in the app.</p>'
    $('#runs').onclick=e=>{
      const row=e.target.closest('[data-run]')
      if(!row)return
      closeDrawer();loadProduct(slug,row.dataset.run)
    }
  }).catch(problem)
}
function events(){
  $('#scope').insertAdjacentHTML('afterend',`<section id="chainSetup" hidden>
    <div id="chainFields"></div>
    <div class="cpCanvas"><div class="cpHeading"><h3>Product Ask chain</h3><small>Choose a step to edit its settings.</small></div>
      <div id="chainMap"></div></div></section>
    <section id="playResult" hidden></section>`)
  $('#agentSource').insertAdjacentHTML('beforeend','<button id="useSnapshot" class="border"></button>')
  $('graph-viewer').addEventListener('graphchange',updateAddress)
  $('graph-viewer').addEventListener('inspect-call',e=>switchView('calls',e.detail.id))
  $('#ask').onsubmit=e=>{e.preventDefault();if(surface==='build')editor('play');else run(e)}
  $('#close').onclick=closeDrawer
  $('#drawer').onclick=e=>{if(e.target===$('#drawer')&&e.clientX<$('#drawer').getBoundingClientRect().left)closeDrawer()}
  $('#reload').onclick=()=>loadProduct(slug)
  $('#save').onclick=()=>saveFile(active,slug+'-trace-'+active.version)
  $('#examples').onclick=()=>{
    const examples=[...catalog.products[slug].examples,'How many moons does Saturn have?']
    drawer('Example questions',examples.map((q,i)=>'<button class="stack" data-example="'+i+'">'+escape(q)+(i===3?'<small>Try the no-evidence branch</small>':'')+'</button>').join(''))
    $('#panel').onclick=e=>{
      const item=e.target.closest('[data-example]');if(!item)return
      $('#question').value=examples[+item.dataset.example];closeDrawer();$('#question').focus()
    }
  }
  $('#answerTab').onclick=()=>step(-1)
  $('#inspectTab').onclick=()=>step(Math.max(0,selected))
  $('#previous').onclick=()=>step(selected-1)
  $('#replay').onclick=replay
  $('#next').onclick=()=>step(selected+1)
  $('#nodes').onclick=e=>{const n=e.target.closest('[data-index]');if(n){step(+n.dataset.index);if(innerWidth<740)$('aside').scrollIntoView({block:'start'})}}
  $('#fit').onclick=()=>{zoom=1;canvas();$('#viewport').scrollTo(0,0)}
  $('#more').onclick=()=>{zoom=Math.min(2,zoom+.2);canvas()}
  $('#less').onclick=()=>{zoom=Math.max(.5,zoom-.2);canvas()}
  root.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>switchView(b.dataset.tab))
  new ResizeObserver(()=>{if(surface==='observe'&&active&&view==='canvas'&&$('#viewport').offsetWidth)canvas()}).observe($('#viewport'))
}
events()
$('#transfer').onclick=()=>run(null,true)
calls.addEventListener('resume-step',e=>host.resume(Number(e.detail.id)))
calls.addEventListener('run-agents',()=>host.agents(active.id))
calls.addEventListener('open-agent',()=>host.openAgent(trace()))
return {
  async open(key,options={}){
    ++requestId
    stop();calls.pause();root.host.inert=false
    $('#problem').textContent=''
    if(key!==slug){
      if(slug)drafts.set(slug,{config,question:$('#question').value})
      slug=key;active=agent=failed=baseline=fork=null;historyList=[];decisions=[]
      const draft=drafts.get(key)
      config=draft?.config||host.applied?.(key)||structuredClone(catalog.defaults)
      $('#question').value=draft?.question??host.catalog.projects[key].question
      answer=null;view='calls'
    }
    surface=options.surface||'observe'
    if(surface!=='observe')return editSurface()
    $('#ask').hidden=$('#scope').hidden=$('#chainSetup').hidden=$('#playResult').hidden=true
    if(options.agent){
      if(options.id&&!active)await loadProduct(key,options.id,'calls')
      if(slug!==key)return
      root.host.inert=false
      useAgent(options.agent,options.tab||'calls',options.focus)
    }else if(options.id||(!active&&!failed)){
      return loadProduct(key,options.id,options.tab||'calls')
    }else{
      agent=null
      render(options.tab||(options.chain?'calls':view),options.focus)
    }
  },
  settings,
  pause(){stop();calls.pause()},
  historyPanel,
  download(){if(trace())saveFile(trace(),slug+'-'+(trace().id||'preview'))}
}
}
