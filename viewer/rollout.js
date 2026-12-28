'use strict'

// The server supplies eligible transitions, identities, amounts and record references.
globalThis.CalderRollout = (() => {
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  }[c]))
  const money = cents => (cents/100).toLocaleString('en-US', {
    style:'currency',currency:'USD',minimumFractionDigits:cents%100?2:0
  })
  const stamp = iso => new Date(iso).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})
  const icons = {
    bidforge:'M5 3h10l4 4v4m0 7v3H5V3m9 0v5h5M8 11h5m-5 4h3m2 0 2 2 6-6',
    supplypilot:'M2 17h2m4 0h7m4 0h3v-6l-4-4h-4m0 10V4H2v9m13-2h6M2 8h7m-7 3h4M8 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0m11 0a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
    fieldsense:'M2 13h5l3-8 4 14 3-9 2 3h3M4 7a10 10 0 0 1 17 0M3 17a10 10 0 0 0 17 0',
    revenueguard:'M3 21h18M6 17V9m6 8V9m6 8V9M2 7l10-5 10 5H2',
    invoiceiq:'M5 3h14v18l-3-2-4 2-4-2-3 2V3m4 5h6m-6 4h6m-6 4h2',
    arrow:'M4 12h16m-6-6 6 6-6 6',
    check:'m4 12 5 5L20 6', refresh:'M20 4v6h-6m6 0a8.5 8.5 0 1 0-1 7',
    download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5', lock:'M6 10h12v10H6V10m2 0V7a4 4 0 0 1 8 0v3m-4 4v2',
    warning:'M12 4 2 21h20L12 4m0 6v4m0 3v.3'
  }
  const icon = key => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[key]}"/></svg>`
  const labels = {locked:'Blocked', active:'Ready', review:'Review', done:'Complete', exception:'Exception'}
  const metricNames = {hold:'Supplier hold', received:'Supplier units', ap_posted:'Journal posted', billable:'Billable',
    posted:'Correction', paid:'Collected', accepted:'Accepted', deliveries:'Delivered', phase:'Visit',
    incident:'Road incident', freight:'Freight', delay:'Late charge',reserved:'Reserved',in_transit:'In transit',vendor_total:'Invoice total'}
  const display = (key,v) => {
    if(['hold','billable','posted','paid','freight','delay','vendor_total'].includes(key))return money(v)
    if(Array.isArray(v))return v.join(', ')||'None'
    if(typeof v === 'boolean')return v?'Yes':'No'
    return v
  }
  const records = rows => `<dl class="ro-records">${Object.entries(rows).map(([key,value]) =>
    `<div><dt>${escape(key)}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`
  const json = obj => `<pre>${escape(JSON.stringify(obj,null,2))}</pre>`

  function nodeCard(node,focus){
    const {id,status,app,title,detail} = node
    const mark = {done:'check', locked:'lock', exception:'warning'}[status]
    return `<button type="button" class="ro-node ro-${status}" data-roll-node="${id}" aria-pressed="${focus===id}">
      <span class="ro-brand">${icon(id)}${escape(app)}</span>
      <span class="ro-flag">${mark?icon(mark):'<i></i>'}${labels[status]}</span>
      <strong>${escape(title)}</strong><span class="ro-sub">${escape(detail)}</span></button>`
  }

  function diagram(state,focus){
    return `<div class="ro-map">
      <div class="ro-route">${state.nodes.slice(0,4).map(n => nodeCard(n,focus))
        .join(`<span class="ro-connector">${icon('arrow')}</span>`)}</div>
      <div class="ro-branch">
        <span>Supplier costs</span>${nodeCard(state.nodes[4],focus)}
      </div>
    </div>`
  }

  function actionForm(action){
    const fields = action.fields.map(f => {
      const attrs = f.type==='money'?`type="number" min="0.01" max="${f.max}" step=".01"`:
        f.type==='number'?`type="number" min="${f.min}" max="${f.max}" step="1"`:'type="text" maxlength="20"'
      return `<label>${escape(f.label)}<input required name="${f.key}" ${attrs} value="${escape(f.value)}"></label>`
    }).join('')
    return `<form data-roll-action="${action.action}" class="${action.secondary?'ro-alternative':'ro-step'}">
      <p>${escape(action.detail)}</p>
      <fieldset ${action.allowed?'':'disabled'}>
        ${fields?`<div class="ro-fields">${fields}</div>`:''}
        <button type="submit" class="${action.secondary?'line':'primary'}" ${action.allowed?'':'disabled'}>
        ${escape(action.label)} ${icon(action.allowed?'arrow':'lock')}</button>
      </fieldset>${action.reason?`<small>${escape(action.reason)}</small>`:''}
    </form>`
  }

  function inspect(state, focus){
    const n=state.nodes.find(item=>item.id===focus)
    const actions=state.actions.filter(c=>c.product===focus && c.action!=='new')
    const next=state.actions[0]
    const pending=state.nodes.find(item=>item.id===next.product)
    const raw = {
      bidforge:state.contract, fieldsense:state.proofs.H11, supplypilot:Object.keys(state.proofs).length?state.proofs:null,
      invoiceiq:state.journal.length?state.journal:null,
      revenueguard:state.proposal || (state.receipts.length?state.receipts:null)
    }[focus]
    const subtitle = actions.length?'Manual · '+actions[0].role:n.status==='done'?'Recorded evidence':'Prerequisite'
    const previous = state.events.slice().reverse().find(e=>e.product===focus)
    const blocked = {supplypilot:'Approve the service agreement before reserving stock.',
      fieldsense:'Confirm the delivery at Hotel 11 to release the installation.',
      revenueguard:'The customer must sign WO-811 after the measured test and staff training.',
      invoiceiq:'An award opens the supplier receipt queue.'}
    return `<article class="panel ro-inspect">
      <div class="ro-head"><h2>${icon(focus)}${escape(n.app)}</h2><small>${escape(subtitle)}</small></div>
      <div class="ro-body">
        <h3>${escape(n.title)}</h3>
        ${actions.length?actions.map(actionForm).join(''):`<p>${escape(n.status==='locked'?blocked[focus]:previous?.summary||n.detail)}</p>
          ${next.action==='new'?'':`<button class="line" data-ro-open="${pending.id}">Continue in ${escape(pending.app)} ${icon('arrow')}</button>`}`}
        ${records(n.records)}
        ${raw?`<details><summary>Inspect source record</summary>${json(raw)}</details>`:''}
      </div></article>`
  }

  function timeline(state,events){
    const apps = Object.fromEntries(state.nodes.map(n=>[n.id,n.app]))
    if(!events.length)return `<div class="ro-empty">
      <div>${icon('bidforge')}<span></span>${icon('supplypilot')}<span></span>${icon('fieldsense')}</div>
      <h3>Follow the handoffs</h3>
      <p>Attach the partner agreement to begin. Each decision records the actor, policy and changes to the case.</p>
    </div>`
    return `<ol>${events.slice().reverse().map(e=>{
      const changes = Object.fromEntries(Object.entries(e.changes).map(([k,[old,value]])=>
        [metricNames[k],`${display(k,old)} → ${display(k,value)}`]))
      return `<li><details>
      <summary>
        <span class="ro-icon">${icon(e.product)}</span>
        <span><b>${escape(apps[e.product])}</b><small>${escape(e.actor)} · ${escape(e.role)}</small>
          <span class="ro-outcome">${escape(e.summary)}</span></span>
        <span class="ro-time">${stamp(e.at)}<small>#${e.revision} ⌄</small></span>
      </summary>
      <div class="ro-detail"><small>${escape(e.detail)}</small>
        ${Object.keys(changes).length?records(changes):''}
        ${json({action:e.action,inputs:e.data,required_role:e.authority,time:e.at,request_id:e.request_id,proposal:e.agent})}
      </div></details></li>`
    }).join('')}</ol>`
  }


  function proposalDetails(cmd){
    const delta=Object.fromEntries(Object.entries(cmd.changes).map(([key,[before,after]])=>
      [metricNames[key]||key,display(key,before)+' → '+display(key,after)]))
    return `<p>${escape(cmd.rationale)}</p>
      <div class="ro-preview"><b>Expected result</b><p>${escape(cmd.preview)}</p>
      ${Object.keys(delta).length?records(delta):''}</div>
      <div class="ro-cites">${cmd.sources.map(d=>`<details>
        <summary><code>${escape(d.id)}</code> ${escape(d.title)}</summary><p>${escape(d.text)}</p>
      </details>`).join('')}</div>
      <details class="ro-tool"><summary>Tool request · ${escape(cmd.tool)}</summary>
      ${json({tool:cmd.tool,subject:cmd.subject,arguments:cmd.arguments,authority:cmd.role,sources:cmd.source_ids})}</details>`
  }

  function assistant(state,focus){
    const {pending,blocked,candidate,can_propose,recent,reason}=state.agent
    const app=id=>state.nodes.find(n=>n.id===id)?.app
    const previous=recent.filter(r=>r.status!=='pending')
    const back=previous[0]?.status==='rejected'&&previous[0].revision===state.revision?previous[0].decision.reason:''
    let center=''
    if(pending){
      const cmd=pending.command
      center=`<div class="ro-key">Review required · Revision ${pending.revision} · ${escape(pending.maker)}</div>
        <h3>${escape(cmd.label)}</h3>
        ${proposalDetails(cmd)}
        ${blocked?`<p class="ro-warning">${escape(blocked)}</p>`:`<form data-agent-action="approve_proposal">
        <label class="ro-confirm"><input type="checkbox" required name="confirm">
          <span>${cmd.attestation?'I verified the simulated record and the supporting evidence.':'I reviewed the source records and expected result.'}</span></label>
        <button type="submit" class="primary">${icon('check')}Approve and run</button></form>
        <details class="ro-return"><summary>Reject proposal</summary>
          <form data-agent-action="reject_proposal"><label>What needs to change?
            <input type="text" name="reason" required minlength="3" maxlength="240" placeholder="Give the operator a reason"></label>
            <button class="line" type="submit">Record rejection</button></form></details>`}
        <small>Any manual step supersedes this proposal.</small>`
    }else if(candidate){
      const needsForm=candidate.fields.length>0
      center=`<div class="ro-key">Rule-based agent · ${escape(app(candidate.product))}</div>
        <h3>${escape(candidate.label)}</h3><p>${escape(reason)}</p>
        ${back?`<div class="ro-warning"><b>Returned for review</b><p>${escape(back)}</p></div>`:''}
        ${needsForm?`<p>Review the ${candidate.fields.map(f=>escape(f.label)).join(' and ')} in the manual form first. The agent will use those values.</p>`:''}
        ${!can_propose?'<small>An operator can request the next proposal.</small>':
          needsForm&&focus!==candidate.product?`<button class="line" data-ro-open="${candidate.product}">Review inputs ${icon('arrow')}</button>`:
          `<button class="primary" data-propose>Prepare proposal ${icon('arrow')}</button>
            <small>Preview the tool, sources and effects before approval.</small>`}`
    }else center='<h3>All decisions complete</h3><p>Inspect the proposals and compare them with the ledger entries.</p>'
    return `<div class="ro-assistant">${center}
      ${previous.length?`<section><h4>Proposal history</h4>${previous.map(p=>`<details>
        <summary>${escape(p.command.tool)} · ${p.status} · r${p.revision}</summary>
        <small>Requested by ${escape(p.maker)}${p.decision?' · Reviewed by '+escape(p.decision.actor):''}</small>
        ${p.decision?.reason?`<p class="ro-warning">${escape(p.decision.reason)}</p>`:''}
        ${proposalDetails(p.command)}</details>`).join('')}</section>`:''}</div>`
  }

  function systemsPanel(state,selected){
    const {mode,systems,issues}=state.integrations
    const system=systems.find(row=>row.id===selected)
    const posted=system.entries.filter(e=>e.status==='synced')
    const latest=posted.at(-1)?.record
    let ledger={}
    if(latest){
      if(selected==='erp')ledger={'Purchase order':latest.po,'Received':latest.received+' / '+latest.ordered,
        'Held':money(latest.hold_cents),'Invoice 884':latest.status}
      if(selected==='crm')ledger={'Work order':latest.work_order,'Acceptance':latest.accepted?'On file':'Pending',
        'Billable':money(latest.billable_cents),'Due':money(latest.receivable_cents)}
      if(selected==='inventory')ledger={'Available':latest.available,'Reserved':latest.reserved,'In transit':latest.in_transit,
        'Delivered':latest.delivered.join(', ')||'None','Supplier units':latest.supplier_received}
      if(selected==='accounting')ledger={'Debits':money(posted.reduce((n,e)=>n+e.record.debit_cents,0)),
        'Credits':money(posted.reduce((n,e)=>n+e.record.credit_cents,0))}
    }
    return `<div class="ro-systems"><div class="ro-key">${mode} · ${issues?issues+' outstanding':'All entries matched'}</div>
      <div class="ro-switch">${systems.map(t=>`<button data-book="${t.id}" aria-pressed="${system.id===t.id}">
        <b>${t.name}</b><small>${t.paused?'Paused':t.issues?t.issues+' open':t.expected+' synced'}</small>
      </button>`).join('')}</div>
      <div class="ro-controls">
        ${['operator','admin'].includes(state.role)?`<button data-replica="sync" class="primary">${icon('refresh')}Reconcile all</button>`:''}
        ${state.role==='admin'?`<button class="line" data-replica="${system.paused?'resume_sync':'pause_sync'}">${system.paused?'Resume and retry':'Pause'} ${system.name}</button>`:''}
      </div>
      <p>${system.paused?'Events are retained while this adapter is paused.':
        mode==='Local PostgreSQL'?'Committed events feed four separate sandbox ledgers. Reconcile retries any missing or mismatched entries.':
        'Reconcile sends committed events to the loopback service. Totals show the last confirmed entries.'}</p>
      ${latest?records(ledger):''}
      ${system.entries.length?`<h4>${system.name} ledger</h4>`:'<small>No deliveries yet for this adapter.</small>'}
      ${system.entries.slice().reverse().map(row=>`<details>
        <summary><span class="ro-dot ${row.status}"></span>r${row.revision} · ${escape(row.action)} · ${row.status}</summary>
        <small>${stamp(row.at)} · ${row.attempts} delivery attempt${row.attempts===1?'':'s'}</small>
        ${row.error?`<p class="ro-warning">${escape(row.error)}</p>`:''}
        ${json(row.observed?{expected:row.record,observed:row.observed.record}:row.record)}
      </details>`).join('')}
      </div>`
  }

  async function mount(container, request){
    const root=document.createElement('div')
    root.className='ro-workspace'
    container.replaceChildren(root)
    root.innerHTML='<p role="status">Reading the rollout…</p>'
    const find=selector=>root.querySelector(selector)
    let state, focus, active=false, displayed, events, retry, exportData, mode='agent', book='erp'
    const next=()=>state.actions.find(a=>a.allowed && !a.secondary) || state.actions[0]
    function render(message=''){
      const metrics=state.metrics
      const done=state.status==='complete'
      const ready=state.actions.find(a=>a.action==='new')
      const count=state.nodes.filter(n=>n.status==='done').length
      root.innerHTML=`<article class="panel ro-main">
        <div class="ro-head">
          <div><h2>Meridian Hotels · Hotel 11</h2>
          <small>Simulation ${state.scenario} · San Francisco · ${escape(state.actor)} (${state.role}) · Revision ${state.revision}</small></div>
          <div class="ro-tools"><button class="line" data-ro-refresh>${icon('refresh')}Refresh</button>
          <button class="line" data-ro-export ${events.length?'':'disabled'}>${icon('download')}Export timeline</button></div>
        </div>${diagram(state,focus)}
        <div class="ro-stats">${[['Workflows complete',count+' / 5'],['Freight + late fees',money(metrics.freight+metrics.delay)],
          ['Supplier hold',money(metrics.hold)],['Eligible to bill',money(metrics.billable)],['Collected',money(metrics.paid)]].map(([label,value])=>
          `<div><small>${label}</small><strong>${value}</strong></div>`).join('')}</div>
      </article>
      <div class="ro-banner" role="status">${escape(message||'Select a workflow to inspect its evidence. This connected simulation has its own records. All postings are local.')}</div>
      <p role="alert" class="ro-error"></p>
      ${done?`<div class="panel ro-finished"><div><h2>Simulation complete</h2><p>Hotel 11 settled. The vendor journal balances.</p></div>${actionForm(ready)}</div>`:''}
      <div class="ro-grid">
        ${inspect(state,focus)}
        <article class="panel ro-ledger">
          <div class="ro-modes" role="group" aria-label="Rollout tools">
            <button data-ro-mode="agent" aria-pressed="${mode==='agent'}">Action agent${state.agent.pending?' •':''}</button>
            <button data-ro-mode="timeline" aria-pressed="${mode==='timeline'}">Timeline <span>${events.length}</span></button>
            <button data-ro-mode="systems" aria-pressed="${mode==='systems'}">Sandboxes${state.integrations.issues?` <span>${state.integrations.issues}</span>`:''}</button>
          </div>
          ${mode==='agent'?assistant(state,focus):mode==='systems'?systemsPanel(state,book):`
          <div class="ro-head"><h2>Decision timeline</h2>
          ${state.scenario>1?`<select data-ro-history aria-label="View another timeline">
          ${Array.from({length:state.scenario},(_,i)=>state.scenario-i).map(n=>
            `<option value="${n}" ${n===displayed?'selected':''}>Simulation ${n}${n===state.scenario?' · current':' · archived'}</option>`).join('')}</select>`:
            '<small>Latest first</small>'}</div>
          <div class="ro-history">${timeline(state,events)}</div>`}
        </article>
      </div>`
    }
    async function load(body,usedProduct=''){
      if(active)return
      active=true
      root.inert=true
      root.setAttribute('aria-busy','true')
      try{
        const reply=await request(body)
        exportData=reply
        if(body.action==='history'){
          displayed=reply.scenario
          events=reply.events
          render(displayed===state.scenario?'Viewing the current timeline.':'Viewing an archived timeline. Controls still apply to the current simulation.')
        }else{
          state=reply
          displayed=state.scenario
          events=state.events
          const stay=state.actions.some(a=>a.product===usedProduct&&!a.secondary&&a.action!=='new')
          focus=stay?usedProduct:next().product
          retry=null
          const notes={propose:'Proposal saved for review. The business records have not changed.',
            reject_proposal:'Proposal rejected. The reason is saved in proposal history.',
            sync:state.integrations.issues?'Some entries still need attention.':'Reconciliation complete. All sandbox entries match.',
            pause_sync:'Adapter paused. New entries will queue.',resume_sync:'Adapter resumed. Check the ledger for retries.'}
          if(body.action==='new')mode='timeline'
          render(state.replayed!=null?'Request already recorded. No additional change was made.':
            body.action==='state'?'':notes[body.action]||events.at(-1)?.summary)
        }
        if(body.action!=='state'&&body.action!=='history'){
          find(innerWidth<=910&&mode!=='timeline'?'.ro-ledger':'.ro-banner').scrollIntoView({block:'nearest'})
        }
      }catch(error){
        if(!state)root.innerHTML='<p class="ro-error" role="alert"></p><button class="line" data-ro-refresh>Retry</button>'
        if(find('[data-ro-history]'))find('[data-ro-history]').value=displayed
        find('.ro-error').textContent=error.message
        find('.ro-error').scrollIntoView({block:'nearest'})
      }finally{
        root.inert=false
        active=false
        root.removeAttribute('aria-busy')
      }
    }
    function send(action,data,product=''){
      const command={action,revision:state.revision,data}
      const payload=JSON.stringify(command)
      if(retry?.payload!==payload)retry={payload,id:crypto.randomUUID()}
      return load({...command,request_id:retry.id},product)
    }
    function values(control,el){
      const form=new FormData(el),data={}
      for(const field of control.fields){
        const value=form.get(field.key)
        data[field.key]=field.type==='number'?Number(value):value
      }
      return data
    }
    root.addEventListener('click',e=>{
      const button=e.target.closest('button')
      if(!button||active)return
      if(button.dataset.roMode){
        mode=button.dataset.roMode
        if(mode!=='timeline'){
          displayed=state.scenario
          events=state.events
          exportData=state
        }
        render()
        find('[data-ro-mode][aria-pressed=true]').focus({preventScroll:true})
        return
      }
      if(button.dataset.book){
        book=button.dataset.book
        render()
        find('[data-book][aria-pressed=true]').focus({preventScroll:true})
        return
      }
      if(button.dataset.replica){
        const action=button.dataset.replica
        return send(action,action==='sync'?{}:{adapter:book},focus)
      }
      if(button.hasAttribute('data-propose')){
        const ctl=state.agent.candidate
        if(!ctl||!state.agent.can_propose)return
        let inputs={}
        if(ctl.fields.length){
          const form=find(`[data-roll-action="${ctl.action}"]`)
          if(!form||!form.reportValidity())return
          inputs=values(ctl,form)
        }
        return send('propose',{inputs},ctl.product)
      }
      if(button.hasAttribute('data-ro-refresh'))return load({action:'state'})
      if(button.hasAttribute('data-ro-export')){
        const blob=new Blob([JSON.stringify({scenario:displayed,events,decisions:exportData.decisions||exportData.agent?.recent,integrations:exportData.integrations},null,2)],{type:'application/json'})
        const link=document.createElement('a')
        link.download='hotel-11-'+displayed+'.json'
        link.href=URL.createObjectURL(blob)
        link.click()
        setTimeout(()=>URL.revokeObjectURL(link.href),2000)
      }
      const product=button.dataset.rollNode||button.dataset.roOpen
      if(product){
        focus=product
        render(displayed===state.scenario?'':'Viewing an archived timeline. Controls still apply to the current simulation.')
        find('[aria-pressed="true"]').focus({preventScroll:true})
        if(innerWidth<850)find('.ro-inspect').scrollIntoView({block:'nearest'})
      }
    })
    root.addEventListener('change',e=>{
      if(e.target.matches('[data-ro-history]'))load({action:'history',scenario:Number(e.target.value)})
    })
    root.addEventListener('submit',e=>{
      e.preventDefault()
      if(active)return
      if(e.target.dataset.agentAction){
        const action=e.target.dataset.agentAction
        const pending=state.agent.pending
        if(!pending||state.agent.blocked)return
        const form=new FormData(e.target)
        const decision=action==='approve_proposal'?{confirmed:form.has('confirm')}:{reason:form.get('reason')}
        return send(action,{id:pending.id,...decision})
      }
      const action=e.target.dataset.rollAction
      const control=state.actions.find(c=>c.action===action)
      if(!control?.allowed)return
      if(state.agent.pending&&!confirm('Running a manual action will supersede the pending proposal. Continue?'))return
      mode='timeline'
      send(action,values(control,e.target),control.product)
    })
    await load({action:'state'})
  }
  return {mount}
})()
