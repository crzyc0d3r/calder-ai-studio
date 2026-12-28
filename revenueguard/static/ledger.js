const $ = s => document.querySelector(s)
const money = n => (n/100).toLocaleString('en-US',{style:'currency',currency:'USD',minimumFractionDigits:n%100?2:0})
const pad = n=>String(n).padStart(2,'0')
const type = row => ['Billed','Corrected'].includes(row.status)?'paid':row.due?'open':'skip'
let record,selected=12,filter='All',busy=false
const filters={All:r=>true,Unbilled:r=>r.due>0,Billed:r=>type(r)==='paid',Excluded:r=>type(r)==='skip'}

async function update(action,data={},after) {
  if(busy)return
  busy=true
  $('main').inert=true
  try {
    const result=await fetch('api/'+(action?'action':'state'),action?{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action,data,version:record.version})
    }:{})
    const reply=await result.json()
    if(!result.ok)throw Error(reply.detail)
    record=reply
    $('#error').textContent=''
    accounts.updated(action)
    draw()
    $('main').inert=false
    after?.()
  }catch(error){
    if(record && action==='waiver')$('#waiver').checked=record.state.waiver
    $('dialog').close()
    $('#error').textContent=error.message
    $('#error').scrollIntoView({block:'center'})
  }finally{busy=false;$('main').inert=false}
}

// Each property has a distinct roofline, window count and selectable footing.
function tower(row){
  const i=row.site
  const floors=[5,6,4,7,6,7,5,4,6,5,7,6][i-1]
  const h=17+floors*9
  let paths=''
  for(let y=0;y<floors;y++)for(let x=0;x<4;x++)
    paths+=`<rect x="`+(5+x*8)+`" y="`+(13+y*9)+`" width="4" height="5" rx=".4" fill="#0a4134" opacity="`+((x*y+i)%3?.78:.25)+`"/>`
  const roof = ['M1 11 19 0 37 11Z','M6 11V6H12V2H26V6H32V11Z','M3 11V6H7V4H10V6H34V11ZM18 5V0H20V5Z'][i%3]
  return `<button data-site="`+i+`" style="height:`+(h*1.17)+`px" class="`+type(row)+`" title="`+row.city+' · '+row.status+`" aria-label="Hotel `+pad(i)+', '+row.city+', '+row.status+`" aria-pressed="`+(selected===i)+`"><svg aria-hidden="true" viewBox="0 0 38 `+h+`" preserveAspectRatio="none"><path d="`+roof+`"/><rect width="38" y="10" height="`+(h-10)+`" rx="1"/>`+paths+`<path d="M0 10H38 M0 `+(h-5)+`H38" fill="none" style="stroke:#104639;stroke-width:1.2"/></svg></button>`
}

function draw(){
  const {report:r,state:s}=record
  const current=r.rows[selected-1]
  $('#total').textContent=money(r.total)
  $('#details').textContent=r.count+' of 12 sites unbilled · '+money(r.issued)+' issued'
  $('#skyline').innerHTML=r.rows.map(tower).join('')
  $('#filters').innerHTML=Object.entries(filters).map(([key,test])=>
    '<button data-filter="'+key+'" aria-pressed="'+(filter===key)+'">'+key+' '+r.rows.filter(test).length+'</button>').join('')
  $('#rows').innerHTML=r.rows.filter(filters[filter]).map(row=>
    '<tr data-site="'+row.site+'" class="'+(selected===row.site?'selected':'')+'"><td><button><span class="num">'+pad(row.site)+'</span>'+row.city+'</button></td><td class="ref">'+row.work+'</td><td><span class="status '+type(row)+'">'+row.status+'</span></td><td class="ref">'+(row.credit?money(row.credit):'—')+'</td><td>'+(row.due?money(row.due):'—')+'</td></tr>'
  ).join('') || '<tr><td colspan="5">No properties match this filter.</td></tr>'
  $('#waiver').checked=s.waiver
  $('#waiver').disabled=s.postings.some(p=>p.site===12)
  $('#badge').textContent='Hotel '+pad(selected)
  const notes={Unbilled:'Signed work order with no matching invoice. Included in the correction.',Dismissed:'A reviewer excluded this item. Restore it to include it in the proposal.',Waived:'Waiver W-12 supersedes the installation rate for this site.',Corrected:'The local subledger now contains the correction.',Billed:'The original invoice already covers this fee.'}
  notes.Unsigned='The site withdrew acceptance. Reconfirm the handover before including this order.'
  notes.Credited='A credit covers the entire fee. This site needs no additional invoice.'
  const adjustment=(s.imports||[]).findLast(item=>item.site===current.site)
  $('#proof').innerHTML='<h3>'+current.city+'</h3><dl>'+
    [[current.accepted?'Signed handover':'Unsigned handover',current.work],['Agreement §3',money(current.rate)],['Customer invoice',current.reference||'None'],...(adjustment?[['Adjustment',adjustment.reference]]:[]),['Credit',money(current.credit)],['Correction',money(current.due)]]
    .map(([k,v])=>'<div><dt>'+k+'</dt><dd>'+v+'</dd></div>').join('')+'</dl><p>'+notes[current.status]+'</p>'+
    (current.due||current.status==='Dismissed'?'<button class="outline" id="decision">'+(current.due?'Dismiss this charge':'Restore this charge')+'</button>':'')
  $('#posted').innerHTML=(r.requires_review?'<button class="outline" data-open="adjustments">Verify imported changes</button>':'')+
    (r.posted?'<p><b>'+money(r.posted)+' posted</b> · '+money(r.paid)+' received</p><button class="outline" data-open="receipts">View '+money(r.posted-r.paid)+' open</button>':'')
  $('#draft').textContent=s.draft?'Open draft':r.count?'Review correction':'Reconciled'
  $('#draft').disabled=!r.count
  accounts.render()
}

function modal(title,html,button,confirm){
  $('#modalTitle').textContent=title
  $('#modalBody').innerHTML=html
  $('#confirm').textContent=button
  $('#confirm').onclick=()=>{$('dialog').close();confirm()}
  $('dialog').showModal()
}
function review(){
  const list=record.state.draft.map(line=>{
    const row=record.report.rows[line.site-1]
    return '<div><dt>'+row.city+(row.credit?' <small>After '+money(row.credit)+' credit</small>':'')+'</dt><dd>'+money(line.cents)+'</dd></div>'
  }).join('')
  if(record.report.requires_review) {
    modal('Controller approval required','<p>Verify imported adjustments before posting this correction.</p><dl>'+list+'</dl>','Review adjustments',()=>accounts.open('adjustments'))
    return
  }
  modal('Review correction','<p>Check the properties below. Approval adds these charges to the local ledger only.</p><dl>'+list+'</dl>','Post '+money(record.report.total),()=>{filter='All';update('approve')})
}
$('#draft').onclick=()=>record.state.draft?review():update('draft',{},review)
$('#reset').onclick=()=>modal('Restore the sample?','<p>Replace the current case with the original twelve records. The activity log will retain this reset.</p>','Restore sample',()=>{filter='All';selected=12;update('__reset__')})
$('#waiver').onchange=()=>{selected=12;filter='All';update('waiver')}
$('main').addEventListener('click',e=>{
  const row=e.target.closest('[data-site]'),tab=e.target.closest('[data-filter]')
  if(row){
    selected=Number(row.dataset.site)
    if(!filters[filter](record.report.rows[selected-1]))filter='All'
    const skyline=row.closest('#skyline')
    draw()
    if(matchMedia('(max-width:940px)').matches)$('aside').scrollIntoView({block:'start'})
    else $(skyline?'#skyline [aria-pressed=true]':'tr.selected button')?.focus({preventScroll:true})
  }else if(tab){
    filter=tab.dataset.filter
    draw()
    $('#filters [aria-pressed=true]').focus({preventScroll:true})
  }else if(e.target.closest('#decision')){
    update(record.report.rows[selected-1].due?'dismiss':'restore',{site:selected})
  }
})
$('#csv').onclick=()=>{
  const lines=record.report.rows.map(r=>[r.site,r.city,r.work,r.status,r.reference||'',r.rate,r.invoiced,r.credit,r.due,r.accepted?'yes':'no'].join(','))
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([['Site,Property,Work order,Status,Reference,Rate cents,Issued cents,Credit cents,Proposed cents,Accepted',...lines].join('\r\n')],{type:'text/csv'}))
  a.download='meridian-audit.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
update()
