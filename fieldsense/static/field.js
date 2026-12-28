(() => {
'use strict'
const field = id => document.getElementById(id)
const phases = {
  ready:'Ready to dispatch', short:'Kit unavailable', ordered:'Transfer in progress',
  booked:'Visit scheduled', closed:'Work order closed', escalated:'Supervisor review'
}
let record, posting=false

function escaped(text) {
  const span=document.createElement('span')
  span.textContent=String(text)
  return span.innerHTML
}

function showError(message='') {
  field('error').textContent=message
  field('error').hidden=!message
  if (message) field('error').scrollIntoView({block:'nearest'})
}

async function request(action, data={}) {
  if (posting) return
  posting=true
  showError()
  try {
    const response=action ? await fetch('api/action',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({version:record.version, action, data})
    }) : await fetch('api/state')
    const content=await response.json()
    if (!response.ok) throw new Error(content.detail || 'Could not save this change.')
    record=content
    draw()
  } catch (error) {
    showError(error.message+' Reload the page to check the latest visit.')
  } finally {
    posting=false
  }
}

function day(booking) {
  return booking.day ? 'Day '+(booking.day+1) : 'Today'
}

function navigation(s,r) {
  field('queue').innerHTML=r.queue.map(row=>
    `<button type="button" data-site="${row.site}" aria-pressed="${row.site===r.site_id}" ${row.site===r.site_id?'disabled':''}>
       <span>Hotel ${row.site}</span><small>${row.priority}</small>
       <span>${row.booking && row.phase==='booked'?day(row.booking)+' '+row.booking.time+' / '+row.booking.name:phases[row.phase]}</span>
     </button>`).join('')
  field('queue').querySelectorAll('button').forEach(button=>button.onclick=()=>{
    if (field('note')?.value.trim() && !confirm('Switching work orders will discard your unsigned note. Continue?')) return
    detailView(false)
    request('select',{site:button.dataset.site})
  })
  document.title='FieldSense | '+r.site
  field('site').textContent=r.site
  field('place').textContent=r.place+' / Alto 2 / Work order '+r.order
  const past=s.visits || []
  field('records').innerHTML=`
    <details ${past.length?'open':''}>
      <summary>Asset history · ${past.length+Number(Boolean(s.outcome))} signed visits</summary>
      ${[...past,...(s.outcome?[s]:[])].map(v=>`<article>
        <strong>${v.serial} / ${day(v.booking)} ${v.booking.time} / ${v.booking.name}</strong>
        <p>${v.outcome.passed?'Closed':'Escalated'} · ${escaped(v.outcome.note)}</p>
        <small>${(v.readings||[]).map(x=>x.left+' / '+x.right+' mL · '+x.reason).join(' • ')||'Manual flow test'}</small>
      </article>`).join('')||'<p>No signed visits for this work order yet.</p>'}
    </details>
    <details>
      <summary>Shared depot · ${s.stock.A} Kit A / ${s.stock.B} Kit B</summary>
      ${r.queue.map(row=>`<p>Hotel ${row.site} / ${row.serial} / ${row.booking?row.booking.name+' · '+day(row.booking)+' '+row.booking.time+' · ':''}${phases[row.phase]}</p>`).join('')}
    </details>`
}

function readings(state,report) {
  const list=state.readings || []
  return `<details class="measure" ${report.required||list.length?'open':''}>
    <summary>${report.required?'Required flow readings':'Measure both heads'} ${list.length?'· '+list.length+' runs':''}</summary>
    <p>Ten-second sample. Target 40–60 mL each, within 8 mL of one another.</p>
    ${list.map(x=>`<div class="sample ${x.passed?'pass':'fail'}">
      <span>${x.left} / ${x.right} mL</span><strong>${x.reason}</strong></div>`).join('')}
    <form id="measure"><label>Left (mL)<input name="left" type="number" required min="0" max="150" step="1"></label>
      <label>Right (mL)<input name="right" type="number" required min="0" max="150" step="1"></label>
      <button>Log test</button>
    </form>
  </details>`
}

function draw() {
  const {state:s, report:r}=record
  const {kit,sku,phase}=r
  navigation(s,r)
  const active=['ready','short'].includes(phase)
  field('phase').textContent=phases[phase]
  field('phase').classList.toggle('warn',['short','ordered','escalated'].includes(phase))
  field('serial').textContent=s.serial
  field('revision').textContent='Revision '+r.revision
  field('callout').textContent='Kit '+kit
  field('fit').textContent=r.fit
  field('scan').querySelector('span').textContent=kit==='A'?'Scan replacement':'Scan original'
  field('scan').disabled=field('photo').disabled=!active
  const message=phase==='ordered'?'Kit '+kit+' transfer pending':s.booking?
    (s.outcome?'Visit recorded':'Kit '+kit+' reserved'):'Low inlet flow at both group heads. Check the inlet valve.'
  field('details').innerHTML=`
    <h2 id="ticket"><code>${r.fault}</code> Low water flow</h2>
    <p>${message}</p>
    <div class="kit">
      <svg viewBox="0 0 76 76" aria-hidden="true" stroke="#214c49" fill="none" stroke-width="2" stroke-linejoin="round">
        <g transform="rotate(-27 38 38)">
          <path d="M8 32h59v15H8z" fill="#bed5c8"/>
          <path d="M8 32v15m4-15v15m4-15v15m43-15v15m4-15v15m4-15v15M32 26V10h13v17"/>
          <path d="M28 10h21v11H28zM26 24h24l6 9v13l-8 8H26l-6-8V33Z" fill="#ffd478"/>
          <circle cx="38" cy="39" r="10" fill="#f8fff8"/><circle cx="38" cy="39" r="6" fill="#56847a"/>
          <path d="M26 54h23v6H26z"/>
        </g>
      </svg>
      <div><strong>Valve Kit ${kit}</strong><span>${sku} / ${r.fit}</span></div>
      <div class="quantity"><b class="${r.available?'':'none'}">${r.available} in stock</b><small>Local depot</small></div>
    </div>
    <button id="bulletin" class="source">Bulletin ${r.bulletin} &nbsp; / &nbsp; ${r.warranty}</button>`
  field('bulletin').onclick=showBulletin
  const work=field('controls')
  switch (phase) {
    case 'ready':
      work.innerHTML=`<form id="dispatch"><fieldset><legend>${s.visits?.length?'Senior follow-up':'Qualified technicians'} · ${day(r.slots[0])}</legend>
        <div class="slots">${r.slots.map((slot,i)=>`<label class="slot">
          <input type="radio" name="slot" value="${slot.id}" ${i===0?'checked':''}>
          <span><strong>${slot.time}</strong><small>${slot.name}</small></span></label>`).join('')}</div>
        </fieldset><button class="primary">Approve dispatch</button></form>`
      field('dispatch').onsubmit=e=>{
        e.preventDefault()
        request('dispatch',{slot:new FormData(e.target).get('slot'),sku,serial:s.serial})
      }
      break
    case 'short':
      work.innerHTML=`<h3>Source the compatible part</h3><p>Only Kit ${kit} fits this inlet. Request a transfer from central stores before scheduling the visit.</p>
        <button id="request" class="primary">Request Kit ${kit}</button>`
      field('request').onclick=()=>request('request')
      break
    case 'ordered':
      work.innerHTML=`<h3>Confirm depot receipt</h3><p>Simulate delivery of one ${sku} from central stores to release the scheduling hold.</p>
        <button id="receive" class="primary">Receive Kit ${kit}</button>`
      field('receive').onclick=()=>request('receive',{sku})
      break
    case 'booked':
      work.innerHTML=`<h3>${s.booking.name} / ${day(s.booking)} at ${s.booking.time}</h3>
        ${readings(s,r)}<form id="sign">
        <label class="note" for="note">Technician service note</label>
        <textarea id="note" rows="2" placeholder="Record the work performed" minlength="3" maxlength="300" required></textarea>
        ${!r.required&&!r.latest?`<fieldset><legend>Flow test result</legend><div class="slots">
          <label class="slot"><input type="radio" name="test" value="pass" required> Passed</label>
          <label class="slot"><input type="radio" name="test" value="fail" required> Failed</label>
        </div></fieldset>` : ''}
        <button class="primary" id="close-job" ${r.required&&!r.latest?'disabled':''}>${r.latest?(r.latest.passed?'Sign and close work order':'Sign and escalate'):'Sign visit'}</button>
        ${!r.latest?'<button class="sub" type="button" id="cancel">Cancel booking and release kit</button>':''}</form>`
      field('measure').onsubmit=async e=>{
        e.preventDefault()
        const values=new FormData(e.target), note=field('note').value
        await request('measure',{left:Number(values.get('left')),right:Number(values.get('right'))})
        if (field('note')) field('note').value=note
      }
      field('sign').onchange=e=>{
        if (e.target.name==='test') field('close-job').textContent=e.target.value==='pass'?'Sign and close work order':'Sign and escalate'
      }
      field('sign').onsubmit=e=>{
        e.preventDefault()
        request('sign',{note:field('note').value,passed:r.latest?r.latest.passed:new FormData(e.target).get('test')==='pass'})
      }
      if (field('cancel')) field('cancel').onclick=()=>request('cancel')
      break
    case 'closed':
    case 'escalated':
      work.innerHTML=`<h3>${s.outcome.passed?'Flow test passed':'Failed test escalated'}</h3>
        <p class="recorded">${escaped(s.outcome.note)}</p>
        <p>Signed by ${s.outcome.technician}</p>
        ${phase==='escalated'?'<p>Reopen with a senior technician. The spent kit and signed evidence stay on record.</p><button class="primary" id="followup">Open senior follow-up</button>':''}
        <button class="${phase==='escalated'?'sub':'primary'}" id="review">Review visit log</button>`
      if (phase==='escalated') field('followup').onclick=()=>request('followup')
      field('review').onclick=showHistory
      break
  }
}

function detailView(zoom) {
  field('equipment').setAttribute('display',zoom?'none':'inline')
  field('exploded').setAttribute('display',zoom?'inline':'none')
  field('machine').setAttribute('aria-pressed',String(!zoom))
  field('part').setAttribute('aria-pressed',String(zoom))
  field('drawing-title').textContent=zoom?'Exploded valve assembly with inlet, seal, body and coupling':'Alto 2 with an inlet valve highlighted on the right panel'
}

function sheet(title,html) {
  field('sheet-title').textContent=title
  field('sheet-content').innerHTML=html
  field('sheet').showModal()
}

function showBulletin() {
  const keys=['M-08',record.report.bulletin,'AS-'+record.report.site_id,'OP-09','FT-2','CAL']
  sheet('Service references',keys.map(id=>{
    const doc=record.docs.find(item=>item.id===id)
    return `<article><strong>${escaped(doc.title)}</strong><p>${escaped(doc.text)}</p></article>`
  }).join(''))
}

function showHistory() {
  if (!record) return
  const {history,state}=record
  const entries=[...history].reverse().map(item=>`<li>${escaped(item.summary)}<time>${escaped(new Date(item.at).toLocaleString())}</time></li>`)
  sheet('Visit log', (state.outcome?`<article><strong>${state.outcome.technician}</strong><p>${escaped(state.outcome.note)}</p></article>`:'')+
    (entries.length?'<ol>'+entries.join('')+'</ol>':'<p>No visit changes yet. Scans, transfers, bookings and signed outcomes will appear here.</p>'))
}

function photo() {
  const serial=record.report.alternate
  sheet('Read a nameplate',`<p>Use a level close-up of the Code 39 barcode. The photo stays on this device.</p>
    <div id="sample">${plateReader.barcode(serial)}</div>
    <button id="download" class="source">Save sample plate as PNG</button>
    <label class="note" for="image">Choose a nameplate photo</label>
    <input type="file" accept="image/jpeg,image/png,image/webp" id="image">
    <p role="status" id="result"></p><button id="confirm" class="primary" disabled>Verify serial</button>`)
  field('download').onclick=()=>{
    const image=new Image()
    image.onload=()=>{
      const canvas=document.createElement('canvas')
      canvas.width=image.width*3
      canvas.height=image.height*3
      canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height)
      const link=document.createElement('a')
      link.download=serial+'.png'
      link.href=canvas.toDataURL()
      link.click()
    }
    image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(plateReader.barcode(serial))
  }
  field('image').onchange=async e=>{
    const input=e.target, file=input.files[0], result=field('result'), confirm=field('confirm')
    confirm.disabled=true
    if (!file) return
    input.disabled=true
    result.textContent='Reading bars…'
    try {
      const found=await plateReader.read(file)
      result.textContent='Detected '+found+'. Verify this matches the printed nameplate.'
      confirm.disabled=false
      confirm.onclick=()=>{
        field('sheet').close()
        request('scan',{serial:found})
      }
    } catch(error) { result.textContent=error.message }
    finally { input.disabled=false }
  }
}

field('close').onclick=()=>field('sheet').close()
field('part').onclick=()=>detailView(true)
field('machine').onclick=()=>detailView(false)
field('history').onclick=showHistory
field('photo').onclick=()=>record && photo()
field('scan').onclick=()=>record && request('scan',{serial:record.report.alternate})
field('reset').onclick=()=>{
  if (!record) return
  sheet('Reset the service queue?',`<p>Restore all three hotels, stock and schedule. This clears signed notes and test readings. Previous actions will remain in the visit log.</p><button id="restore" class="primary">Restore sample</button>`)
  field('restore').onclick=()=>{
    field('sheet').close()
    detailView(false)
    request('__reset__')
  }
}
request()
})()
