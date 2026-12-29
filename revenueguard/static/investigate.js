'use strict'

const $ = id => document.getElementById(id)
const endpoint = 'api/investigations'
const currency = new Intl.NumberFormat('en-US',{style:'currency', currency:'USD'})
const money = amount => amount == null ? 'Unknown' : currency.format(amount / 100)
const date = timestamp => new Date(timestamp).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'})
const esc = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const label = (n,item) => n+' '+item+(n===1?'':'s')
const tone = status => ({Review:'paid',Excluded:'skip',Dismissed:'skip',Billed:'skip',Draft:'paid'})[status] || ''
const badge = status => `<span class="status ${tone(status)}">${esc(status)}</span>`
const callCount = result => label(result.usage.calls,'model call')
const method = result => result.model || 'Rules only'
let catalog, current, selected, pending, busy=false, replacing=false
let uploads=[]
let watch=null
const supported=/[.](csv|xlsx|pdf|docx|txt|md)$/i
const needsModel=files=>files.some(f=>!/[.](csv|xlsx)$/i.test(f.name))

async function request(path,body){
  const response=await fetch(path, body ? {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
  } : {})
  const data=await response.json()
  if(!response.ok)throw Error(data.detail || 'Could not complete this request. Reload and try again.')
  return data
}

function problem(message=''){
  $('problem').hidden=!message
  $('problem').querySelector('span').textContent=message
  if(message)$('problem').scrollIntoView({block:'nearest'})
}

async function run(message, work){
  if(busy)return
  problem()
  busy=true
  $('progress').textContent=message
  for(const id of ['start','report'])$(id).inert=true
  try{ await work() }
  catch(error){
    const stopped=watch?.id?'Folder monitoring stopped. ':''
    stopWatching()
    problem(stopped+(error.message || 'Request failed. Reload to check your saved investigations.'))
  }
  finally{
    busy=false
    $('progress').textContent=''
    for(const id of ['start','report'])$(id).inert=false
  }
}

function saveFile(name,body){
  const link=document.createElement('a')
  link.href=URL.createObjectURL(body)
  link.download=name
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),10000)
}

function setView(report){
  $('report').hidden=!report
  $('start').hidden=report
  const url=new URL(location.href)
  if(report)url.searchParams.set('id',current.id)
  else url.searchParams.delete('id')
  if(report && !$('latest').hidden)url.searchParams.set('revision',current.revision)
  else url.searchParams.delete('revision')
  history.replaceState(null,'',url)
  const heading=report?'caseTitle':'heading'
  document.title=$(heading).textContent+' · RevenueGuard'
  window.scrollTo(0,0)
  requestAnimationFrame(()=>$(heading).focus({preventScroll:true}))
}

function home(revise=false){
  stopWatching()
  replacing=revise
  problem()
  $('heading').textContent=revise?'Replace evidence':'Investigations'
  $('intro').textContent=revise
    ? 'Upload the complete set of files. Running again creates a new revision and reopens the proposal for review.'
    : 'Find missed charges by matching completed work to contract terms and billing records.'
  $('cancelRevision').hidden=!revise
  $('sample').hidden=revise || !catalog.sample.length
  $('title').value=revise?current.title:''
  $('savedHeading').textContent=revise?'Current evidence':'Saved investigations'
  if(revise){
    $('recent').innerHTML=`<p>${esc(current.title)} · Revision ${esc(current.revision)}</p>
      <ul>${current.files.map(name=>`<li>${esc(name)}</li>`).join('')}</ul>`
  } else {
    $('recent').innerHTML=catalog.cases.map((c,i)=>`
      <button data-index="${i}">
        <b>${esc(c.title)}</b>${badge(c.status)}
        <small>Rev. ${esc(c.revision)} · ${date(c.updated)}</small><span>${money(c.total)}</span>
      </button>`).join('') || '<p>Run your first investigation to save its findings here. You can reopen it later to review a charge or replace the evidence.</p>'
  }
  uploads=[]
  renderQueue()
  setView(false)
}

function updateMethod(){
  const profile=catalog.models.find(p=>p.id===$('model').value)
  const unsupported=typeof window.showDirectoryPicker!=='function'
  $('chooseFolder').disabled=unsupported || !!profile?.remote
  $('folderHelp').textContent=unsupported?'Your browser does not support folder monitoring. Use Choose files for a single run.'
    :profile?.remote?'Choose Rules only or a local model to watch a folder.':''
  $('model').title=$('model').selectedOptions[0].textContent
  $('method').textContent=profile
    ? (profile.remote?'Remote model. Review the data transfer before running. ':'Local model. Analysis uses your model quota. ')
      +'Limit each call to 32,000 characters including evidence.'
    : 'Rules only. No model calls. Use a CSV or Excel sheet for structured records.'
}

function renderQueue(){
  const preview=!!watch && !watch.id
  $('drop').hidden=preview
  $('folderSelection').hidden=!preview
  $('folderSetup').hidden=replacing || !!uploads.length
  $('folderSetup').open=false
  $('run').textContent=preview?'Run and watch':replacing?'Run revised investigation':'Run investigation'
  $('queue').innerHTML=uploads.map((f,i)=>`
    <div>
      <span>${esc(f.name)}</span>
      ${f.content!=null?`<button type="button" data-download="${i}">Download</button>`:`<small>${Math.ceil(f.size/1024)} KB</small>`}
      ${preview?'':`<button type="button" aria-label="Remove ${esc(f.name)}" data-remove="${i}">×</button>`}
    </div>`).join('')
  $('run').disabled=!uploads.length
}

function batchError(list){
  const names=list.map(f=>f.name.toLowerCase())
  if(list.length>16)return 'Choose up to 16 files.'
  if(names.some(n=>!supported.test(n)))return 'Choose CSV, XLSX, PDF, DOCX, TXT or Markdown files.'
  if(new Set(names).size!==list.length)return 'Each file needs a distinct name. Remove or rename duplicates.'
  if(list.some(f=>f.size>4194304 || f.size===0))return 'Each file must contain data and be no larger than 4 MiB.'
  if(list.reduce((sum,f)=>sum+(f.size ?? atob(f.content).length),0)>8388608)return 'Choose files totaling up to 8 MiB.'
}

function add(files){
  const list=[...uploads,...files]
  const error=batchError(list)
  if(error)return problem(error)
  problem()
  uploads=list
  if(!$('title').value && list.length)$('title').value=list[0].name.replace(/\.[^.]+$/,'').slice(0,100)
  renderQueue()
}

function encode(file){
  if(file.content!=null)return file
  return new Promise((resolve,reject)=>{
    const reader=new FileReader()
    reader.onerror=()=>reject(Error('Could not read '+file.name+'. Choose the file again.'))
    reader.onload=()=>resolve({name:file.name,content:reader.result.split(',')[1]})
    reader.readAsDataURL(file)
  })
}

// Folder handles only live in this tab. No saved case can restart a watch.
async function readFolder(directory){
  const files=[]
  for await(const entry of directory.values()){
    if(entry.kind!=='file' || !supported.test(entry.name))continue
    files.push(await entry.getFile())
    if(files.length>16)break
  }
  if(!files.length)throw Error('The folder contains no supported files.')
  const error=batchError(files)
  if(error)throw Error(error)
  return files.sort((a,b)=>a.name.localeCompare(b.name))
}

function stopWatching(){
  if(!watch)return
  clearTimeout(watch.timer)
  watch=null
  $('watchBar').hidden=true
  for(const option of $('model').options)option.disabled=false
  uploads=[]
  renderQueue()
}
$('clearFolder').onclick=$('stopWatch').onclick=stopWatching
window.addEventListener('pagehide',stopWatching)

$('chooseFolder').onclick=()=>run('Reading folder…',async()=>{
  let directory
  try{directory=await window.showDirectoryPicker({mode:'read'})}
  catch(error){if(error.name==='AbortError')return; throw error}
  const files=await readFolder(directory)
  const latest=await Promise.all(files.map(encode))
  watch={directory,latest}
  for(const option of $('model').options)option.disabled=!!catalog.models.find(p=>p.id===option.value)?.remote
  $('folderName').textContent=directory.name
  if(!$('title').value)$('title').value=directory.name.slice(0,100)
  uploads=files
  renderQueue()
})

function unchanged(files,older){
  return files.length===older?.length && files.every((f,i)=>f.name===older[i].name && f.content===older[i].content)
}
async function snapshot(session){
  const files=await readFolder(session.directory)
  const previous=session.candidate || session.latest
  if(previous.some(old=>!files.some(f=>f.name===old.name)))throw Error('A file was removed or renamed. Replace evidence to review the complete batch.')
  if(session.id && !session.model && needsModel(files))throw Error('A document was added. Choose a local model to review it.')
  return Promise.all(files.map(encode))
}
function schedule(session){
  session.timer=setTimeout(()=>checkFolder(session),5000)
}
async function checkFolder(session){
  if(session!==watch)return
  try{
    if(busy || $('decision').open)return
    const files=await snapshot(session)
    if(session!==watch || busy || $('decision').open)return
    if(unchanged(files,session.latest)){
      if(session.candidate)$('watchStatus').textContent='Watching '+session.directory.name+' for changes.'
      session.candidate=null
      return
    }
    if(!unchanged(files,session.candidate)){
      session.candidate=files
      $('watchStatus').textContent='Checking that changes in '+session.directory.name+' are stable…'
      return
    }
    await run('Reviewing changed evidence…',async()=>{
      const result=await request(endpoint,{action:'investigate',watching:true,id:session.id,
        revision:current.revision, title:current.title, files, model:session.model,
        profile_revision:catalog.profile_revision, confirm_remote:false})
      session.latest=files
      session.candidate=null
      show(result)
      $('watchStatus').textContent='Updated from '+session.directory.name+'. Review the new draft.'
    })
  }catch(error){
    if(session===watch){
      stopWatching()
      problem('Folder monitoring stopped. '+error.message)
    }
  }finally{
    if(watch===session)schedule(session)
  }
}

$('retry').onclick=()=>location.reload()
$('back').onclick=()=>home()
$('cancelRevision').onclick=()=>{
  problem()
  uploads=[]
  renderQueue()
  setView(true)
}
$('replace').onclick=()=>home(true)
function sampleFiles(){
  return $('model').value ? catalog.document_sample : catalog.sample
}
$('model').onchange=()=>{
  updateMethod()
  // Only switch between the two sample agreement formats for an intact sample.
  if([catalog.sample,catalog.document_sample].some(list=>list.length===uploads.length && list.every(f=>uploads.includes(f)))){
    uploads=[...sampleFiles()]
    renderQueue()
  }
}
$('recent').onclick=e=>{
  const row=e.target.closest('button')
  if(!row)return
  openCase(catalog.cases[row.dataset.index].id)
}
$('choose').onclick=()=>$('files').click()
$('files').onchange=()=>{
  add($('files').files)
  $('files').value=''
}
$('drop').ondragover=e=>{
  e.preventDefault()
  $('drop').classList.add('hover')
}
$('drop').ondragleave=()=>$('drop').classList.remove('hover')
$('drop').ondrop=e=>{
  e.preventDefault()
  $('drop').classList.remove('hover')
  if(!busy)add(e.dataTransfer.files)
}
$('sample').onclick=()=>{
  if(uploads.length && !confirm('Replace these files with the sample?'))return
  uploads=[]
  $('title').value='Northline Foods · Installation audit'
  add(sampleFiles())
}
$('queue').onclick=e=>{
  const btn=e.target.closest('button')
  if(!btn)return
  if(btn.hasAttribute('data-remove')){
    uploads.splice(Number(btn.dataset.remove),1)
    problem()
    renderQueue()
  } else {
    const f=uploads[btn.dataset.download]
    saveFile(f.name,new Blob([Uint8Array.from(atob(f.content),c=>c.charCodeAt(0))]))
  }
}

$('intake').onsubmit=e=>{
  e.preventDefault()
  const title=$('title').value.trim()
  const model=$('model').value
  const profile=catalog.models.find(p=>p.id===model)
  const session=watch
  if(session && (replacing || (model && (!profile || profile.remote))))return problem('Monitoring requires Rules only or a local model.')
  if(!title)return problem('Enter a name for this investigation.')
  if(!uploads.length)return problem('Choose files or load the sample.')
  if(!profile && needsModel(uploads))return problem('Select a model to read documents, or provide structured CSV or Excel files only.')
  if(replacing && !confirm('Replace the current evidence and begin a fresh review of '+current.title+'?'))return
  if(profile?.remote && !confirm('Send uploaded source content and case details to '+profile.label+' for analysis? This remote provider may charge for usage.'))return
  run('Investigating '+label(uploads.length,'file')+' with '+(profile?.label || 'rules only')+'…', async()=>{
    const files=session?await snapshot(session):await Promise.all(uploads.map(encode))
    if(session!==watch)return
    if(session && !unchanged(files,session.latest))throw Error('Files changed after you selected the folder. Choose it again to review the new batch.')
    const result=await request(endpoint,{action:'investigate', title, files, model, watching:!!session,
      profile_revision:catalog.profile_revision, confirm_remote:!!profile?.remote,
      ...(replacing?{id:current.id,revision:current.revision}:{})})
    if(session && session===watch){
      session.id=result.id
      session.model=model
      $('watchBar').hidden=false
      $('watchStatus').textContent='Watching '+session.directory.name+' for changes.'
      schedule(session)
    }
    uploads=[]
    renderQueue()
    show(result)
  })
}

function show(result, historical=false, order=''){
  current=result
  const approved=result.status==='Approved'
  const locked=approved || historical
  if(watch && (locked || watch.id!==result.id))stopWatching()
  $('caseTitle').textContent=result.title
  $('revision').textContent=(historical?'Previous revision · ':'')+result.status+' · Revision '+result.revision+' · '+date(result.updated)
  $('replace').hidden=historical
  $('latest').hidden=!historical
  $('approve').hidden=locked
  $('approve').disabled=!result.can_approve
  $('summary').innerHTML=`
    <div><span>${approved?'Approved':'Proposed'} correction</span><strong>${money(result.total)}</strong></div>
    <div><span>Invoiced</span><b>${money(result.billed)}</b></div>
    <div><span>Received</span><b>${money(result.paid)}</b></div>
    <div><span>Open invoices</span><b>${money(result.open_amount)}</b></div>
    <small>${esc(method(result))} · ${callCount(result)} · Invoice totals exclude items under review and dismissed findings.</small>`
  const counts=new Map()
  for(const row of result.rows)counts.set(row.status,(counts.get(row.status)||0)+1)
  $('filter').replaceChildren(new Option('All orders ('+result.rows.length+')',''))
  for(const [status,n] of counts)$('filter').add(new Option(status+' ('+n+')',status))
  const alerts=[...result.warnings]
  if(!locked && !result.can_approve){
    if(alerts.length)alerts.unshift('Replace the evidence to resolve source warnings before approval.')
    if(counts.has('Review'))alerts.unshift('Review the flagged orders. Replace incomplete records or dismiss each exception with a reason.')
    else if(!result.total)alerts.unshift('There are no proposed charges to approve.')
  }
  $('warnings').innerHTML=alerts.map(w=>`<p>${esc(w)}</p>`).join('')
  $('trace').innerHTML=`
    <h2>Execution</h2>
    <p>${esc(method(result))} · ${esc(CalderModels.usageLine(result.usage) || callCount(result))}</p>
    <details><summary>${label(result.files.length,'source file')}</summary>
    <ul>${result.files.map(f=>`<li>${esc(f)}
      ${result.fingerprints?.[f]?`<small>SHA-256 · ${esc(result.fingerprints[f])}</small>`:''}</li>`).join('')}</ul></details>
    <ol>${result.trace.map(stage=>`
      <li><div class="flex"><b>${esc(stage.name)}</b><small>${esc(stage.ms)} ms</small></div>
        <p>${esc(stage.detail)}</p>
        ${stage.calls.length?`<details><summary>${label(stage.calls.length,'call')}</summary>
          ${stage.calls.map(c=>`<div class="flex"><span>${esc(c.name)}</span><small>${esc(c.ms)} ms</small></div>`).join('')}
        </details>`:''}
      </li>`).join('')}</ol>`
  $('history').innerHTML=`
    <h2>Review log</h2>
    <ol>${[...result.history].reverse().map(h=>`
      <li>
        <div class="flex"><b>${esc(h.action)} ${esc(h.order)}</b><small>${esc(h.actor)} · ${date(h.at)}</small></div>
        <p>${esc(h.note)}</p>
        <div class="flex"><span>Revision ${esc(h.revision)} · ${money(h.total)}</span>
          ${h.revision!==result.revision?`<button class="outline" data-revision="${esc(h.revision)}">View revision</button>`:''}
        </div>
      </li>`).join('')}</ol>`
  if(!historical){
    const {id,title,revision,updated,status,total}=current
    catalog.cases=[{id,title,revision,updated,status,total},...catalog.cases.filter(c=>c.id!==id)]
      .sort((a,b)=>new Date(b.updated)-new Date(a.updated))
  }
  $('search').value=''
  selected=result.rows.find(r=>r.order===order) || result.rows.find(r=>r.status==='Review')
  findings()
  switchView('findings')
  setView(true)
}

function switchView(view){
  for(const btn of $('views').querySelectorAll('button')){
    const active=btn.dataset.view===view
    btn.setAttribute('aria-pressed',String(active))
    $(btn.dataset.view).hidden=!active
  }
}
$('views').onclick=e=>{
  if(e.target.dataset.view)switchView(e.target.dataset.view)
}

function findings(){
  const term=$('search').value.trim().toLowerCase()
  const status=$('filter').value
  const rows=current.rows.filter(r=>(!status || r.status===status)
    && (r.order+' '+r.customer).toLowerCase().includes(term))
  if(!rows.includes(selected))selected=rows[0]
  $('orders').innerHTML=rows.length?`
    <table>
      <thead><tr><th scope="col">Work order</th><th scope="col">Status</th><th scope="col">Correction</th></tr></thead>
      <tbody>${rows.map(r=>`
        <tr class="${r===selected?'selected':''}">
          <td><button aria-pressed="${r===selected}">${esc(r.order)}</button><small>${esc(r.customer)}</small></td>
          <td>${badge(r.status)}</td>
          <td>${money(r.amount)}</td>
        </tr>`).join('')}</tbody>
    </table>`:'<p>No matching orders. Clear the search or change the status filter.</p>'
  $('orders').onclick=e=>{
    const row=e.target.closest('tbody tr')
    if(!row)return
    selected=rows[row.sectionRowIndex]
    for(const item of row.parentNode.rows){
      item.classList.toggle('selected',item===row)
      item.querySelector('button').setAttribute('aria-pressed',String(item===row))
    }
    proof()
    if(matchMedia('(max-width:900px)').matches)$('proofPanel').focus()
  }
  proof()
}
$('filter').onchange=findings
$('search').oninput=findings

function proof(){
  const r=selected
  $('proofPanel').hidden=!r
  if(!r)return
  const canDecide=current.status==='Draft' && $('latest').hidden
  const dismiss=['Proposed','Review'].includes(r.status)
  const fields=[
    ['Agreed rate',r.rate],['Already invoiced',r.billed],['Credits',r.credits],
    ['Payment received',r.paid],['Correction',r.amount]
  ]
  $('proofPanel').innerHTML=`
    <div class="flex"><h2>${esc(r.order)}</h2>${badge(r.status)}</div>
    <small>${esc(r.customer)}</small>
    <p class="reason${r.status==='Review'?' attention':''}">${esc(r.reason)}</p>
    <dl>${fields.map(([key,value])=>`<div><dt>${key}</dt><dd>${money(value)}</dd></div>`).join('')}</dl>
    <h3>Evidence</h3>
    ${r.evidence.map((item,i)=>`
      <details ${i===0?'open':''}><summary>${esc(item.source)}</summary><p>${esc(item.text)}</p></details>`).join('') || '<p>No linked evidence.</p>'}
    ${canDecide && (dismiss || r.status==='Dismissed')?
      `<button id="decide" class="outline">${dismiss?'Dismiss finding':'Restore finding'}</button>`:''}`
  if($('decide'))$('decide').onclick=()=>review(dismiss?'dismiss':'restore')
}

function review(action){
  const approve=action==='approve'
  const restore=action==='restore'
  pending={action,id:current.id,revision:current.revision,...(!approve?{order:selected.order}:{})}
  $('decisionTitle').textContent=approve?'Approve proposal':restore?'Restore finding':'Dismiss finding'
  $('context').textContent=approve
    ? 'Sign off on '+money(current.total)+' across '+label(current.rows.filter(r=>r.status==='Proposed').length,'proposed order')+'? This locks decisions for the current evidence. No invoices will be sent.'
    : restore ? 'Return '+selected.order+' to the investigation for review?'
    : 'Exclude '+selected.order+' from this proposal? Your reason will be saved in the review log.'
  $('note').value=''
  $('note').required=!restore
  $('note').setCustomValidity('')
  $('note').placeholder=restore?'Optional note':'Describe your decision in at least five characters'
  $('submitDecision').textContent=$('decisionTitle').textContent
  $('decision').showModal()
  $('note').focus()
}
$('approve').onclick=()=>review('approve')
$('close').onclick=$('cancel').onclick=()=>$('decision').close()
$('note').oninput=()=>$('note').setCustomValidity('')
$('confirm').onsubmit=e=>{
  e.preventDefault()
  const note=$('note').value.trim()
  if((note || $('note').required) && note.length<5){
    $('note').setCustomValidity('Enter at least five characters.')
    $('note').reportValidity()
    return
  }
  $('decision').close()
  run('Saving your decision…',async()=>{
    if(watch && pending.action==='approve' && !unchanged(await snapshot(watch),watch?.latest)){
      throw Error('Evidence changed. Replace the evidence before approving.')
    }
    show(await request(endpoint,{...pending,note}),false,pending.order)
  })
}

function openCase(id,revision=''){
  stopWatching()
  const params=new URLSearchParams({id})
  if(revision)params.set('revision',revision)
  return run('Opening investigation…', async()=>show(await request(endpoint+'?'+params),!!revision))
}
$('history').onclick=e=>{
  if(e.target.dataset.revision)openCase(current.id,e.target.dataset.revision)
}
$('latest').onclick=()=>openCase(current.id)

function csvCell(value){
  const text=String(value??'')
  const protect=typeof value==='string' && (/^[\s\x00-\x1f]*[=+@\-＝＋－＠]/.test(text)||/^[\t\r\n]/.test(text))
  return '"'+(protect?"'":'')+text.replaceAll('"','""')+'"'
}
$('export').onclick=()=>{
  const columns=['Investigation','Revision','Decision','Order','Customer','Status','Rate USD','Invoiced USD',
    'Credits USD','Received USD','Correction USD','Reason','Evidence','Model','Model calls',
    'Last action','Last actor','Recorded at','Review note']
  const rows=current.rows.map(r=>[
    current.title,current.revision,current.status,r.order,r.customer,r.status,
    ...[r.rate,r.billed,r.credits,r.paid,r.amount].map(n=>n==null?'':(n/100).toFixed(2)),
    r.reason,r.evidence.map(x=>x.source+' — '+x.text).join('\n'),method(current),current.usage.calls,
    current.event.action,current.event.actor,current.event.at,current.event.note
  ])
  const body=[columns,...rows].map(row=>row.map(csvCell).join(',')).join('\r\n')
  saveFile('revenueguard-revision-'+current.revision+'.csv',new Blob(['\ufeff',body],{type:'text/csv;charset=utf-8'}))
}

run('Loading investigations…',async()=>{
  const [data,info]=await Promise.all([request(endpoint),request('/lab/api/catalog')])
  catalog=data
  const chain=CalderModels.choices(info.profiles,'revenueguard',info.storage).chain
  $('model').add(new Option('Rules only · No model',''))
  for(const p of catalog.models)$('model').add(new Option((p.remote?'Remote · ':'Local · ')+p.label,p.id))
  $('model').value=catalog.models.some(p=>p.id===chain)?chain:''
  updateMethod()
  const params=new URLSearchParams(location.search)
  const id=params.get('id')
  const revision=params.get('revision')
  if(!id)return home()
  try{show(await request(endpoint+'?id='+encodeURIComponent(id)+(revision?'&revision='+encodeURIComponent(revision):'')),!!revision)}
  catch(error){home();throw error}
})
