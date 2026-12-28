(() => {
'use strict'
const byId = id => document.getElementById(id)
const icon = name => '<svg class="icon" aria-hidden="true"><use href="#'+name+'"/></svg>'
const money = (cents, precise=false) => new Intl.NumberFormat('en-US',{
  style:'currency',currency:'USD',minimumFractionDigits:precise||cents%100?2:0,maximumFractionDigits:2
}).format(cents/100)
const sample = ref => `Vendor: Bella Macchine
PO: ${record.report.po}
Invoice: ${ref}
Quantity: ${record.report.ordered}
Unit price: ${money(record.report.rate,true)}`
let record, saving=false, zoom=100

function message(text='') {
  const target=byId('sheet').open?byId('problem'):byId('error')
  target.hidden=!text
  target.textContent=text
  if (text) target.scrollIntoView({block:'nearest'})
}

async function api(path,options) {
  const response=await fetch('api/'+path,options)
  const result=await response.json()
  if (!response.ok) throw new Error(result.detail || 'Check your submission and try again.')
  return result
}

async function change(action,data={}) {
  if (saving) return
  saving=true
  message()
  try {
    record=action?await api('action',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action,data,version:record.version})
    }):await api('state')
    byId('sheet').close()
    message()
    render()
  } catch (error) { message(error.message) }
  finally { saving=false }
}

function modal(title) {
  byId('dialog-name').textContent=title
  byId('problem').hidden=true
  const body=byId('body')
  body.replaceChildren()
  byId('sheet').showModal()
  return body
}

function confirmAction(title,explanation,label,action) {
  const body=modal(title)
  const p=document.createElement('p')
  p.textContent=explanation
  const button=document.createElement('button')
  button.className='major'
  button.textContent=label
  button.onclick=()=>change(action)
  body.append(p,button)
}

function viewEvidence() {
  const body=modal('Order and receipts')
  const {state,docs,report:r}=record
  const po=docs.find(d=>d.id===r.po_doc)
  const parts=[
    [po.title,po.text],
    ...r.receipts.map(row=>[row.id+' / Supplier receipt',row.qty+' accepted against PO '+r.po+'.']),
    ...r.remaining ? [[r.next_receipt+' / Pending delivery',r.remaining+' units outstanding.']] : [],
    ...state.credit ? [[state.credit.id+' / Supplier credit',money(state.credit.amount,true)+' offsets the invoice overcharge.']] : [],
    ...(state.revisions||[]).map(old=>['Superseded invoice '+old.ref,old.units+' units at '+money(old.price,true)+'.'+(old.credit?' Archived credit '+old.credit.id+'.':'')]),
    ...docs.filter(d=>!d.id.startsWith('PO')).map(d=>[d.title,d.text])
  ]
  for (const [title,text] of parts) {
    const section=document.createElement('article')
    const name=document.createElement('strong')
    name.textContent=title
    const p=document.createElement('p')
    p.textContent=text
    section.append(name,p)
    body.append(section)
  }
}

function viewActivity() {
  const body=modal('Match activity')
  const list=document.createElement('ol')
  const base=document.createElement('p')
  base.textContent='History across all three purchase orders.'
  body.append(base,list)
  for (const event of record.history) {
    const li=document.createElement('li')
    li.textContent=event.summary
    const time=document.createElement('time')
    time.textContent=new Date(event.at).toLocaleString()
    li.append(time)
    list.append(li)
  }
}

function importInvoice() {
  const body=modal('Import a replacement invoice')
  body.innerHTML=`<p>Paste the five fields below or extract them from a text file or simple text PDF. Use a new reference for each revision. Review every field before replacing the working copy.</p>
    <form id="replace">
      <label for="file-input">Text or PDF up to 5 MB</label>
      <input type="file" id="file-input" accept=".txt,.pdf,text/plain,application/pdf">
      <label for="fields">Invoice fields</label>
      <textarea id="fields" rows="6" maxlength="30000" required spellcheck="false"></textarea>
      <button type="button" id="sample">Restore example</button>
      <button class="major" id="save">Replace invoice</button>
    </form>`
  const input=byId('fields'), file=byId('file-input'), submit=byId('save')
  let reference=885
  while (record.report.seen.includes(String(reference))) reference++
  input.value=sample(reference)
  byId('sample').onclick=()=>{input.value=sample(reference);file.value='';message()}
  file.onchange=async()=>{
    const choice=file.files[0]
    if (!choice) return
    submit.disabled=file.disabled=input.disabled=byId('sample').disabled=true
    input.value=''
    message()
    try {
      if (choice.size>5000000) throw new Error('Choose a file smaller than 5 MB.')
      const result=await api('extract',{method:'POST',body:choice})
      if (result.text.length>30000) throw new Error('Use the five invoice fields only.')
      input.value=result.text
    } catch(error) { if (body.contains(input)) message(error.message) }
    finally {
      submit.disabled=file.disabled=input.disabled=false
      if (body.contains(input)) byId('sample').disabled=false
    }
  }
  byId('replace').onsubmit=e=>{
    e.preventDefault()
    change('import',{text:input.value})
  }
}

function download(all=false) {
  const {report:r,state:s}=record
  const entries=r.journals.filter(x=>all || x.po===r.po)
  const lines=['Journal,Invoice,Account,Debit USD,Credit USD',...entries.map(row=>
    ['JE-'+row.po,row.ref,row.account,(row.debit/100).toFixed(2),(row.credit/100).toFixed(2)].join(','))]
  const url=URL.createObjectURL(new Blob([lines.join('\r\n')+'\r\n'],{type:'text/csv;charset=utf-8'}))
  const link=document.createElement('a')
  link.href=url
  link.download=all?'journal.csv':'JE-'+r.po+'-invoice-'+s.ref+'.csv'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}

function matchRow(label,expected,actual,billed,matches) {
  return `<tr><td>${label}</td><td>${expected}</td><td>${actual}</td><td class="${matches?'':'bad'}">${billed}</td>
    <td class="${matches?'':'bad'}" aria-label="${matches?'Matches':'Exception'}">${icon(matches?'ok':'warn')}</td></tr>`
}

function journal() {
  const r=record.report
  const body=modal('Sandbox journal')
  const posted=r.queue.filter(row=>row.posted)
  body.innerHTML=`<p>${posted.length} of 3 orders posted. The inbox currently holds ${money(r.held_all,true)} across all orders.</p>
    ${posted.map(row=>`<article><strong>JE-${row.po} · Invoice ${row.ref}</strong>
      <p>Equipment debit ${money(row.total,true)} / Accounts payable credit ${money(row.total,true)}</p></article>`).join('')}
    <div class="variance-row"><span>Total debit</span><strong>${money(r.posted_all,true)}</strong></div>
    <div class="variance-row"><span>Total credit</span><strong>${money(r.journals.reduce((sum,x)=>sum+x.credit,0),true)}</strong></div>
    ${posted.length?'<button id="download-all" class="major">Download all journal entries</button>':''}`
  if (posted.length) byId('download-all').onclick=()=>download(true)
}

function breakdown() {
  const {report:r,state:s}=record
  const body=modal('Invoice '+s.ref+' variance')
  const matched=Math.min(s.received,s.units,r.ordered)
  const rows=[
    ['Original invoice',r.gross],
    ['Applied credit',-r.credit],
    ['Net payable before holds',r.total],
    [(s.units-matched)+' unmatched units × '+money(r.net_price),r.quantity_hold],
    [matched+' matched units × '+money(Math.max(0,r.net_price-r.rate))+' excess',r.price_hold],
    ['Additional investigation hold',r.held-r.price_hold-r.quantity_hold],
    ['Total on hold',r.held]
  ]
  body.innerHTML=rows.map(([label,value])=>`<div class="variance-row"><span>${label}</span><strong>${money(value,true)}</strong></div>`).join('')+
    `<p>Only received units contribute to the price variance. The order has zero price tolerance. Any price difference blocks posting even when the hold is zero.</p>
    <article><strong>Controller review</strong><p>${s.clearance?'Granted for this revision.':r.needs?'Required for invoices of $50,000 or more and any supplier credit.':'Standard AP approval is sufficient for this amount.'}</p></article>`
}

function receipt() {
  const r=record.report
  const body=modal('Confirm receipt '+r.next_receipt+'?')
  body.innerHTML=`<p>Record the number of ${r.item} delivered by Bella Macchine for PO ${r.po}. Internal transfers do not count.</p>
    <form id="receipt-form"><label for="accepted">Quantity accepted · up to ${r.remaining}</label>
    <input type="number" id="accepted" min="1" max="${r.remaining}" step="1" value="${r.remaining}" required>
    <button class="major" id="receive">Confirm ${r.remaining} ${r.remaining===1?'unit':'units'}</button></form>`
  const qty=byId('accepted')
  qty.oninput=()=>{byId('receive').textContent='Confirm '+qty.value+(qty.value==='1'?' unit':' units')}
  byId('receipt-form').onsubmit=e=>{e.preventDefault();change('receipt',{qty:Number(qty.value)})}
}

function credit() {
  const {report:r,state:s}=record
  const body=modal('Supplier credit CM-'+s.ref)
  body.innerHTML=`<p>Match this simulated credit against invoice ${s.ref}. The excess of ${money(s.price-r.rate,true)} per unit across ${s.units} units requires exactly ${money(r.eligible,true)}. The original document stays on file.</p>
    <form id="credit-form"><label for="credit-amount">Credit amount in USD</label>
    <input id="credit-amount" type="number" min="0.01" step="0.01" value="${(r.eligible/100).toFixed(2)}" required>
    <button class="major">Apply credit memo</button></form>`
  byId('credit-form').onsubmit=e=>{
    e.preventDefault()
    change('credit',{ref:s.ref,amount:Math.round(Number(byId('credit-amount').value)*100)})
  }
}

function inbox(r) {
  byId('invoices').innerHTML=r.queue.map(order=>
    `<button data-po="${order.po}" aria-pressed="${order.po===r.po}" ${order.po===r.po?'disabled':''}>
       <strong>PO ${order.po}</strong><span>Inv. ${order.ref}</span>
       <small class="${order.held?'hold':''}">${order.posted?'Posted':order.ready?'Matched':order.pending?'Controller':order.held?money(order.held)+' held':order.quantity_mismatch?'Check quantity':'Check price'}</small>
    </button>`).join('')
  byId('invoices').querySelectorAll('button').forEach(b=>b.onclick=()=>{zoom=100;scale(0);change('select',{po:b.dataset.po})})
  byId('posted').textContent=money(r.posted_all)
}

function render() {
  const {state:s, report:r}=record
  inbox(r)
  const qtyOK=s.units===r.ordered && s.received>=s.units
  const priceOK=r.net_price===r.rate
  byId('po').textContent=r.po
  byId('order-ref').textContent='PO '+r.po
  byId('item').innerHTML=r.model+'<span>'+r.item+'</span>'
  byId('memo').hidden=!s.credit
  if (s.credit) byId('memo').innerHTML=`<strong>${s.credit.id} · Supplier credit</strong><span>−${money(r.credit,true)} / Net ${money(r.total,true)}</span>`
  const clear=r.posted || r.ready
  byId('source').textContent='Invoice '+s.ref
  byId('number').textContent='#'+s.ref
  byId('quantity').textContent=s.units
  byId('price').textContent=money(s.price,true)
  byId('amount').textContent=byId('total').textContent=money(r.gross,true)
  byId('quantity').classList.toggle('mark',!qtyOK)
  byId('price').classList.toggle('mark',!priceOK)
  byId('import').disabled=r.posted
  byId('status').textContent=r.posted?'Posted':r.ready?'Matched':s.flag?'In review':r.pending?'Controller':'Exception'
  byId('status').classList.toggle('green',clear)
  byId('metric').innerHTML='<strong>'+money(r.held)+'</strong><span>on hold</span>'
  byId('segments').style.gridTemplateColumns='repeat('+r.ordered+',1fr)'
  byId('segments').innerHTML=Array.from({length:r.ordered},(_,i)=>'<i class="'+(i<s.received?'':'gap')+'"></i>').join('')
  byId('received').textContent=s.received+' of '+r.ordered+' '+r.item+' received from Bella Macchine'
  byId('invoice-ref').textContent='Inv. '+s.ref
  byId('checks').innerHTML=
    matchRow('Supplier','Bella','Bella','Bella',true)+
    matchRow('Quantity',r.ordered,s.received,s.units,qtyOK)+
    matchRow(r.credit?'Net price':'Unit price',money(r.rate),'—',money(r.net_price),priceOK)+
    matchRow(r.credit?'Net total':'Total',money(r.ordered*r.rate),money(s.received*r.rate),money(r.total),qtyOK && priceOK)
  const outcome=byId('outcome')
  outcome.classList.toggle('clear',clear)
  let title,detail
  if (r.posted) {
    title='Journal JE-'+r.po+' posted'
    detail='Equipment debit and accounts payable credit each equal '+money(r.total,true)+'. No payment was sent.'
  } else if (r.ready) {
    title='Ready for approval'
    detail=(s.clearance?'Controller clearance recorded. ':'All items match. ')+'Approval records a balanced entry in the sandbox journal.'
  } else if (r.pending) {
    title='Controller clearance required'
    detail=r.credit?'Validate the supplier credit against the order before AP approval.':'The matched amount exceeds the $50,000 approval threshold.'
  } else if (s.flag) {
    title='Supplier review is open'
    detail='The entire invoice is held for investigation. Clear the review after checking the supplier evidence.'
  } else if (r.eligible) {
    title='Price above the authorized rate'
    detail='Match a supplier credit for '+money(r.eligible,true)+' or import a corrected revision. '+(r.remaining?'A delivery is also outstanding.':'')
  } else if (!priceOK || s.units!==r.ordered) {
    title='Supplier correction required'
    detail='The order covers '+r.ordered+' units at '+money(r.rate)+' each. Import a corrected invoice with a new reference before approval.'
  } else {
    title=r.remaining+(r.remaining===1?' unit still needs':' units still need')+' a receipt'
    detail='Internal transfers cannot count toward the order. Confirm the actual quantity received from the supplier.'
  }
  outcome.innerHTML='<strong>'+title+'</strong><p>'+detail+'</p>'
  const actions=byId('actions')
  actions.replaceChildren()
  const add=(name,label,fn,major=false)=>{
    const button=document.createElement('button')
    button.innerHTML=icon(name)+label
    button.onclick=fn
    if (major) button.className='major'
    actions.append(button)
  }
  if (r.posted) {
    add('download','Download journal CSV',()=>download(),true)
  } else {
    if (r.ready) add('ok','Approve and post',()=>confirmAction(
      'Post invoice '+s.ref+'?', 'Debit equipment and credit accounts payable by '+money(r.total,true)+' each. This locks the invoice in the sandbox journal.', 'Post to journal','post'),true)
    else if (r.pending) add('ok','Review as controller',()=>confirmAction(
      'Clear invoice '+s.ref+'?', 'Simulate controller review for '+money(r.total,true)+' net after '+money(r.credit,true)+' in credits. Accounts payable must still approve the entry.', 'Grant clearance','clear'),true)
    else if (r.remaining) add('box',r.remaining===2?'Record final receipt':'Record delivery',receipt,true)
    else if (r.eligible && !s.flag) add('file','Match supplier credit',credit,true)
    else if (!s.flag) add('upload','Import correction',importInvoice,true)
    add('flag',s.flag?'Clear supplier review':'Open supplier review',()=>change('flag'),s.flag && !r.remaining)
  }
}

function scale(delta) {
  zoom=Math.max(75,Math.min(175,zoom+delta))
  byId('scale').textContent=zoom+'%'
  byId('smaller').disabled=zoom===75
  byId('larger').disabled=zoom===175
  const holder=document.querySelector('.sizing')
  holder.style.width=''
  if (zoom!==100) {
    const base=holder.getBoundingClientRect().width
    holder.style.width=(base*zoom/100)+'px'
  }
}
byId('smaller').onclick=()=>scale(-25)
byId('larger').onclick=()=>scale(25)
window.addEventListener('resize',()=>scale(0))
byId('close').onclick=()=>byId('sheet').close()
byId('journal').onclick=()=>record && journal()
byId('breakdown').onclick=()=>record && breakdown()
byId('activity').onclick=()=>record && viewActivity()
byId('evidence').onclick=()=>record && viewEvidence()
byId('import').onclick=()=>record && importInvoice()
byId('reset').onclick=()=>record && confirmAction('Restore the full inbox?','Reset all three invoices, receipts, credits, reviews and journal entries. Previous activity remains visible.','Restore sample','__reset__')
change()
})()
