/* Adjustments, controller signoff and collections share the ledger's revisioned API. */
const accounts = (() => {
  const titles = {ledger:"Installation audit", adjustments:"Adjustment journal",
    receipts:"Correction receipts", activity:"Review activity"}
  let area = "ledger", paste = "", note = "", chosen = "", amount = "", reference = "", category = "All"
  const heading = "work_order,accepted,credit_usd,reference"
  const escape = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;")
  const link = (name,label) => '<button class="outline" data-open="'+name+'">'+label+'</button>'
  const dollars = cents => Math.floor(cents/100)+"."+pad(cents%100)
  const cents = str => {
    if (!/^[0-9]{1,7}(?:\.[0-9]{1,2})?$/.test(str)) return null
    const [d,f=""] = str.split(".")
    return Number(d)*100+Number(f.padEnd(2,"0"))
  }
  function makeReference(prefix, existing, offset=0) {
    let n = 1001+existing.length+offset
    while (existing.some(item=>item.reference === prefix+n)) n++
    return prefix+n
  }
  function sample() {
    const existing = record.state.imports || []
    const lines = record.report.rows.filter(r=>!r.invoiced && r.status==="Unbilled").slice(0,2)
    if(!lines.length) lines.push(...record.report.rows.filter(r=>!r.invoiced).slice(0,2))
    const records = [...existing]
    return [heading,...lines.map((r,i)=>{
      const ref = makeReference("ADJ-",records)
      records.push({reference:ref})
      return [r.work,i===0?"yes":"no",i===0?"250.25":"0",ref].join(",")
    })].join("\n")
  }
  function preview(text) {
    const lines = text.trim().split(/\r?\n/).filter(Boolean)
    if (text.length > 12000 || lines.length < 2 || lines.length > 13)
      throw Error("Include the header and one to twelve adjustment lines, up to 12,000 characters.")
    const unquote = s => s.startsWith('"') && s.endsWith('"') ? s.slice(1,-1) : s
    if (lines.shift().split(",").map(unquote).join(",") !== heading)
      throw Error("Use the exact four column names shown in the sample.")
    const refs = new Set((record.state.imports||[]).map(i=>i.reference)), orders = new Set()
    return lines.map((line,i)=>{
      const parts = line.split(",").map(unquote)
      const [work,accepted,credit,ref] = parts
      const row = record.report.rows.find(r=>r.work===work)
      const number = "Line "+(i+2)+" · "
      if(parts.length!==4 || !row) throw Error(number+"Use four fields and an existing work order.")
      if(orders.has(work) || row.invoiced) throw Error(number+"Choose a unique work order with no issued invoice.")
      if(!["yes","no"].includes(accepted)) throw Error(number+"Acceptance must be yes or no.")
      if(!/^[A-Z][A-Z0-9-]{2,23}$/.test(ref) || refs.has(ref))
        throw Error(number+"Use a unique uppercase reference, 3–24 characters, starting with a letter.")
      const value = cents(credit)
      if(value===null || value>row.rate) throw Error(number+"Enter a credit from 0 to 1200 with up to two decimals.")
      refs.add(ref)
      orders.add(work)
      const excluded = record.state.dismissed.includes(row.site) || row.site===12 && record.state.waiver
      const due = accepted==="yes" && !excluded ? row.rate-value : 0
      return {row,accepted,ref,value,due}
    })
  }
  function renderPreview() {
    const target = $("#preview")
    if(!paste.trim()) {
      target.innerHTML = "<p>Paste, upload or load sample adjustments to check every line before import.</p>"
      return
    }
    try {
      const lines = preview(paste)
      const projected = lines.reduce((n,r)=>n+r.due-r.row.due,record.report.total)
      target.innerHTML = `
        <div class="paperTitle"><b>Validated preview</b><span>${lines.length} changes</span></div>
        ${lines.map(({row,ref,accepted,value,due})=>`<div class="journalLine">
          <div><b>${row.city}</b><small>${row.work} · ${ref}</small></div>
          <div>${accepted==="yes"?"Accepted":"Withdrawn"}<small>${money(value)} credit</small></div>
          <div><b>${money(due)}</b><small>was ${money(row.due)}</small></div></div>`).join("")}
        <div class="paperTitle"><span>Proposed after import</span><b>${money(projected)}</b></div>
        <small>Import replaces the credit and acceptance for each listed order, clears any draft and requires fresh controller approval.</small>
        <button class="primary" id="loadLines">Import adjustments</button>`
      $("#loadLines").onclick = () => update("adjust",{text:paste},()=>{
        $("#approval")?.scrollIntoView({block:"center"})
        $("#note")?.focus({preventScroll:true})
      })
    } catch(e) {
      target.innerHTML = '<p class="bad">'+escape(e.message)+'</p>'
    }
  }
  function adjustments() {
    const {state:s,report:r} = record
    const history = s.imports || [], reviews = s.reviews || []
    const last = reviews.at(-1), start = last?.through || 0
    const locked = r.rows.every(row=>row.invoiced)
    $("#accountDesk").innerHTML = `
      <div class="moneyBand">
        <div><span>Proposed after credits</span><strong>${money(r.total)}</strong></div>
        <div><span>Current credits</span><strong>${money(r.credit)}</strong></div>
        <div><span>Signed handovers</span><strong>${r.signed} / 12</strong></div>
      </div>
      <div class="accountGrid">
        <div>
          <div class="paperTitle"><h2>Import adjustments</h2>
          ${locked ? "" : '<button class="quiet" id="download">Download sample CSV</button>'}</div>
          ${locked ? "<p>All work orders have been invoiced. Use Reset demo to try an adjustment on fresh records.</p>" : `
          <p>Enter one line per uninvoiced work order. Use yes or no for acceptance and a dollar credit up to the site fee.</p>
          <textarea id="paste" rows="6" maxlength="12000" spellcheck="false" aria-label="Adjustment CSV" placeholder="${heading}&#10;WO-802,yes,250.25,ADJ-1001">${escape(paste)}</textarea>
          <div class="actions">
            <button class="outline" id="example">Load sample</button>
            <button class="outline" id="selectFile">Upload CSV</button>
            <input type="file" hidden id="file" accept=".csv,text/csv">
            <button class="quiet" id="clear">Clear</button>
          </div>
          <div id="preview" role="status"></div>`}
          ${r.exceptions.length ? `<div class="paperTitle"><h2>Current exceptions</h2></div>
          ${r.exceptions.map(row=>`<div class="journalLine">
             <button data-work="${row.site}">${row.city}</button><span>${row.status}</span>
             <span>${money(row.credit)} credit</span></div>`).join("")}`:""}
        </div>
        <div>
          <section class="accountPaper" id="approval">
            <div class="paperTitle"><h2>Controller review</h2>
              <span class="status ${r.requires_review?"paid":"open"}">${r.requires_review?"Required":last?"Verified":"Clear"}</span></div>
            ${r.requires_review ? `<p>Check the ${history.length-start} changes since the last sign-off. Each reference must match the supporting record.</p>
              ${history.slice(start).map(entry=>entryLine(entry)).join("")}
              <form id="verify">
                <label for="note">Controller note</label>
                <textarea id="note" rows="3" required maxlength="200" minlength="8" placeholder="Record which supporting documents you checked.">${escape(note)}</textarea>
                <button class="primary">Verify adjustments</button>
              </form>` :
              (last ? `<p>${escape(last.note)}</p><small>Reviewed through adjustment ${last.through}</small>` :
                "<p>Imported credits and retracted handovers require controller sign-off before a correction can post.</p>") +
                link("ledger","Return to ledger")}
          </section>
          ${history.length ? '<h3>Adjustment history</h3>'+history.slice().reverse().map(entryLine).join("") : ""}
        </div>
      </div>`
    if(!locked) {
      const setPaste = text => {paste=text; $("#paste").value=text; renderPreview()}
      $("#example").onclick=()=>setPaste(sample())
      $("#clear").onclick=()=>setPaste("")
      $("#download").onclick=()=>{
        const a = document.createElement("a")
        a.href = URL.createObjectURL(new Blob([sample()],{type:"text/csv"}))
        a.download="meridian-adjustments.csv"
        a.click()
        setTimeout(()=>URL.revokeObjectURL(a.href),5000)
      }
      $("#paste").oninput=e=>{paste=e.target.value;renderPreview()}
      $("#selectFile").onclick=()=>$("#file").click()
      $("#file").onchange=async e=>{
        const file=e.target.files[0]
        if(!file)return
        try{
          if(file.size>12000)throw Error("Choose a UTF-8 CSV file up to 12 KB.")
          const text=await file.text()
          if(e.target.isConnected)setPaste(text)
        }catch(err){$("#error").textContent=err.message}
        e.target.value=""
      }
      renderPreview()
    }
    if($("#verify")){
      $("#note").oninput=e=>note=e.target.value
      $("#verify").onsubmit=e=>{e.preventDefault();update("verify",{note})}
    }
  }
  function entryLine(item){
    const row=record.report.rows[item.site-1]
    return `<div class="journalLine">
      <div><b>${row.city}</b><small>${row.work} · ${item.reference}</small></div>
      <span>${item.accepted?"Accepted":"Withdrawn"}</span>
      <span>${money(item.credit)}<small>credit</small></span>
    </div>`
  }
  function receipts() {
    const {report:r,state:s} = record, keys=Object.keys(r.batches)
    if(!keys.includes(chosen))chosen=keys.find(k=>r.batches[k].paid<r.batches[k].cents)||keys[0]||""
    const batch = r.batches[chosen], received = s.receipts||[]
    const available=batch ? batch.cents-batch.paid : 0
    if(!reference)reference=makeReference("RC-",received)
    $("#accountDesk").innerHTML=`
      <div class="moneyBand">
        <div><span>Correction batches</span><strong>${money(r.posted)}</strong></div>
        <div><span>Receipts applied</span><strong>${money(r.paid)}</strong></div>
        <div><span>Open balance</span><strong>${money(r.posted-r.paid)}</strong></div>
      </div>
      ${keys.length ? `<div class="accountGrid">
        <div>
          <h2>Batch register</h2>
          <p>Select a correction to review its sites and apply a receipt. Earlier customer invoices are tracked separately.</p>
          ${keys.map(key=>{
            const b=r.batches[key], pct=100*b.paid/b.cents
            return `<button class="batch" aria-pressed="${key===chosen}" data-batch="${key}">
              <span><b>${key}</b> &nbsp; ${b.sites.length} sites</span><span>${money(b.cents-b.paid)} open</span>
              <span class="paymentRail"><i style="width:${pct}%"></i></span>
              <small>${money(b.paid)} of ${money(b.cents)} received</small><small>${pct.toFixed(1)}%</small>
            </button>`
          }).join("")}
          <details class="batchList"><summary>Work orders in ${chosen}</summary>
          ${s.postings.filter(p=>p.ref===chosen).map(p=>`<div class="journalLine"><button data-work="${p.site}">${r.rows[p.site-1].city}</button>
          <span>${r.rows[p.site-1].work}</span><b>${money(p.cents)}</b></div>`).join("")}</details>
        </div>
        <div>
          <section class="accountPaper">
            <div class="paperTitle"><h2>${chosen}</h2><span class="status ${available?"paid":"open"}">${available?"Outstanding":"Settled"}</span></div>
            ${available ? `<p>Apply up to <b>${money(available)}</b> to this batch. Partial receipts are allowed.</p>
            <form id="receive">
              <label for="ref">Receipt reference</label>
              <input id="ref" required maxlength="24" minlength="3" value="${escape(reference)}" spellcheck="false" autocomplete="off">
              <label for="amount">Amount in USD</label>
              <input id="amount" required inputmode="decimal" value="${escape(amount)}" placeholder="0.00">
              <div class="actions">
                <button id="half" type="button" class="quiet">Half</button>
                <button id="full" type="button" class="quiet">Remaining balance</button>
              </div>
              <p id="left" role="status"></p><button class="primary" id="receiptAction">Review receipt</button>
            </form>`:"<p>The full correction has been received. No additional receipt can be applied.</p>"}
          </section>
          <h3>Receipt history</h3>
          ${received.filter(item=>item.batch===chosen).slice().reverse().map(item=>`<div class="journalLine"><b>${item.reference}</b><span>${item.batch}</span><b>${money(item.amount)}</b></div>`).join("")||"<p>No receipts applied to this batch.</p>"}
        </div>
      </div>`:`<section class="accountPaper zero"><h2>Waiting for a posted correction</h2><p>Review a proposal in the ledger and post it to this local case. Each approved batch will appear here with its own balance and receipt history.</p>${link("ledger","Review ledger")}</section>`}`
    $("#accountDesk").querySelectorAll("[data-batch]").forEach(btn=>btn.onclick=()=>{
      if(chosen===btn.dataset.batch)return
      chosen=btn.dataset.batch; amount=""; receipts()
    })
    if(!available)return
    const validate = () => {
      const n=cents(amount)
      const error = !/^[A-Z][A-Z0-9-]{2,23}$/.test(reference) ? "Use 3–24 uppercase letters, digits or hyphens. Start with a letter." :
        received.some(r=>r.reference===reference) ? "This reference was already applied." :
        n===null||n===0||n>available ? "Enter a positive amount up to "+money(available)+" with at most two decimals." : ""
      $("#left").className=error && amount ? "bad" : ""
      $("#left").textContent=error ? (amount ? error : "") : "Balance after receipt · "+money(available-n)
      $("#receiptAction").disabled=!!error
      return !error
    }
    $("#ref").oninput=e=>{reference=e.target.value;validate()}
    $("#amount").oninput=e=>{amount=e.target.value;validate()}
    const fill=n=>{amount=dollars(n);$("#amount").value=amount;validate()}
    $("#half").onclick=()=>fill(Math.ceil(available/2))
    $("#full").onclick=()=>fill(available)
    $("#receive").onsubmit=e=>{
      e.preventDefault()
      if(!validate())return
      const data={batch:chosen,reference,amount}
      modal("Review receipt",`<p>Apply this receipt in the local customer ledger. No external payment will be made.</p>
        <dl><div><dt>Batch</dt><dd>${chosen}</dd></div><div><dt>Reference</dt><dd>${reference}</dd></div>
        <div><dt>Receipt</dt><dd>${money(cents(amount))}</dd></div>
        <div><dt>Remaining</dt><dd>${money(available-cents(amount))}</dd></div></dl>`,
        "Apply receipt",()=>update("settle",data))
    }
    validate()
  }
  function activity() {
    const groups={All:[],Adjustments:["adjust","verify"],Billing:["draft","approve","dismiss","restore","waiver"],Receipts:["settle"]}
    const entries=record.history.slice().reverse().filter(e=>category==="All" || groups[category].includes(e.action))
    $("#accountDesk").innerHTML=`
      <div class="accountGrid">
        <div><h2>Latest events</h2>
          <div class="actions historyFilters">${Object.keys(groups).map(group=>'<button data-group="'+group+'" aria-pressed="'+(category===group)+'">'+group+'</button>').join("")}</div>
          <ol class="events">${entries.map(e=>`<li><small>${escape(new Date(e.at).toLocaleString())}</small>${escape(e.summary)}</li>`).join("")}</ol>
          ${entries.length?"":"<p>No matching activity yet.</p>"}
        </div>
        <section class="accountPaper">
          <h2>Controller notes</h2>
          ${(record.state.reviews||[]).slice().reverse().map(r=>`<p>${escape(r.note)}<small>Signed through adjustment ${r.through}</small></p>`).join("")||"<p>No sign-offs in this case.</p>"}
          <small>Events include the last 100 saved changes, including prior resets. Notes apply to the current case only.</small>
        </section>
      </div>`
    $("#accountDesk").querySelectorAll("[data-group]").forEach(btn=>btn.onclick=()=>{category=btn.dataset.group;activity()})
  }
  function open(next) {
    if(!record || busy || !Object.hasOwn(titles,next))return
    area=next
    $("#notice").textContent=""
    $("#error").textContent=""
    render()
    $("#areas").scrollIntoView({block:"nearest"})
  }
  function render() {
    const r=record.report
    $("#areas").querySelectorAll("[data-area]").forEach(btn=>btn.setAttribute("aria-pressed",String(area===btn.dataset.area)))
    $("#balance").textContent=money(r.credit)+" credits  ·  "+money(r.posted-r.paid)+" open"
    $("[data-area=adjustments]").classList.toggle("attention",r.requires_review)
    $("h1").textContent=titles[area]
    $("#draft").hidden=area!=="ledger"
    $("#auditDesk").hidden=area!=="ledger"
    $("#accountDesk").hidden=area==="ledger"
    if(area==="adjustments")adjustments()
    else if(area==="receipts")receipts()
    else if(area==="activity")activity()
    else $("#accountDesk").replaceChildren()
  }
  function updated(action) {
    if(action==="__reset__"){
      area="ledger"; paste=note=chosen=reference=amount=""; category="All"
    }
    if(action==="adjust")paste=note=""
    if(action==="verify")note=""
    if(action==="settle")reference=amount=""
    $("#notice").textContent=action ? record.history.at(-1)?.summary||"" : ""
  }
  document.addEventListener("click",event=>{
    const nav=event.target.closest("[data-area],[data-open],[data-work]")
    if(!nav || !record || busy)return
    if(nav.dataset.work){
      selected=Number(nav.dataset.work)
      filter="All"
      open("ledger")
      draw()
      $("aside").scrollIntoView({block:"nearest"})
    }else open(nav.dataset.area || nav.dataset.open)
  })
  return {render,open,updated}
})()
