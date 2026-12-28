'use strict'
globalThis.CalderOperations=(()=>{
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const time=stamp=>new Date(stamp).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'})
  const day=stamp=>new Date(stamp).toLocaleDateString([],{month:'short',day:'numeric'})
  const date=stamp=>day(stamp)+' · '+time(stamp)
  const line=(message)=>'<p class="muted">'+esc(message)+'</p>'
  const capabilities={admin:'Run, edit and approve',operator:'Run and edit',reviewer:'Run and approve',viewer:'View records'}
  const labels={queued:'Queued',running:'Running',completed:'Completed',failed:'Failed',cancelled:'Cancelled'}
  const storage={runs:'Chain traces',calder_runs:'Agent traces',calder_usage:'Usage entries',
    designer_runs:'Design runs',designer_feedback:'Feedback entries',calder_evaluations:'Evaluation results',
    calder_activity:'Activity entries',calder_team_runs:'Finished team runs',
    ops_jobs:'Finished jobs','episodes to retire':'Memory episodes to retire'}
  function mcpPanel(data){
    const blocked=!data.can.mcp||data.user.limited
    return '<article class="panel space ops-mcp"><div class="row split"><h2>MCP tools</h2><small>'+
      (blocked?'Restricted':data.mcp?'Read only':'Disconnected')+'</small></div>'+
      (blocked?line('Requires full access to this project and the MCP capability.'):
        !data.mcp?line('To connect the local shipment and freight tools, set CALDER_MCP_URL, CALDER_MCP_TOKEN and CALDER_MCP_TOOLS on the server. See the Operations guide.')+
          '<code>python -B -S -m calder.mcp --port 48920</code>':
          line('Discovery sends your organization and project to the configured server. Run a tool to send the arguments below. Each attempt uses one run.')+
          '<button class="line" type="button" id="opsList">Discover tools</button>'+
          '<div id="opsTools" role="status"></div>')+'</article>'
  }
  function fleet({workers}){
    const remote=workers.filter(w=>w.transport==='broker').length
    return '<div class="row split"><h2>Worker health</h2><small>'+remote+' broker · '+(workers.length-remote)+' local</small></div>'+
      line('Last heartbeat for each worker serving this project. Workers expire from this list after 90 seconds.')+
      (workers.length?'<div class="ops-fleet">'+workers.map(w=>
        '<div><span class="ops-transport '+esc(w.transport)+'">'+(w.transport==='broker'?'Broker':'Local')+'</span>'+
        '<code>'+esc(w.id)+'</code><time datetime="'+esc(w.seen)+'">'+time(w.seen)+'</time></div>').join('')+'</div>':
        '<div class="ops-empty">No recent heartbeats. A disconnected worker’s job becomes available after its 45-second lease expires.</div>')
  }
  function layout(data,project){
    const u=data.user,c=data.can
    const remote=data.connector_kind==='https'
    const connector=remote?'HTTPS connector':'File connector'
    return '<div class="ops-shell">'+
      '<div class="ops-login"><div><b>'+esc(u.name)+'</b> &nbsp; '+esc(u.org)+' · '+esc(u.role)+
      (u.limited?' · Limited documents':'')+'<small>'+esc(u.secure?capabilities[u.role]+' subject to assigned permissions':'Local browser session · Synthetic data only')+'</small></div>'+
      '<div class="row"><button class="line" id="opsRefresh">Refresh</button>'+
      (u.proxy?'<small>Sign out through your identity provider</small>':u.secure?'<form method="post" action="/lab/logout"><button class="line" type="submit">Sign out</button></form>':
      '<details class="ops-help"><summary>Enable sign-in</summary>'+line('Create a local account, then set CALDER_ACCOUNTS to the separate accounts file before starting both the server and workers.')+
      '<code>python -B -S -m calder.operations create --accounts team.sqlite3 --org demo --name manager --role admin</code></details>')+'</div></div>'+
      '<div id="opsError" role="alert"></div><div id="opsStatus" aria-live="polite"></div>'+
      '<div class="ops-split"><div class="ops-stack">'+
      '<article class="panel space"><h2>Worker queue</h2><p class="muted">Send a read-only investigation to a separate worker. It uses offline retrieval and the records available when execution starts.</p>'+
      '<form id="opsSubmit"><label>Question<textarea name="question" rows="2" minlength="2" maxlength="320" placeholder="Ask about the selected source collection" required></textarea></label>'+
      '<div class="ops-row"><label>Sources<select name="source"><option value="case">Current project</option>'+
      (data.connector&&c.connector?'<option value="connector">'+connector+'</option>':'')+'</select></label>'+
      '<label>Retrieval<select name="mode"><option value="auto">Auto</option><option value="lexical">BM25</option><option value="hybrid">Hybrid</option><option value="dense">Dense</option><option value="graph">GraphRAG</option></select></label>'+
      '<button class="primary" type="submit" '+(c.jobs?'':'disabled')+'>Queue job</button></div></form>'+
      (c.jobs?'':'<small>Queue access requires run permission and the jobs capability.</small>')+
      '<div id="opsNotice" role="status"></div><div id="opsJobs"></div><div id="opsDetail"></div></article>'+
      mcpPanel(data)+
      '<article class="panel space"><h2>'+(data.connector?connector:'Business records')+'</h2>'+
      (c.connector&&data.connector?line(remote?'Inspecting records or submitting a connector job sends your organization and project to the configured HTTPS endpoint. The question stays local.':'Read the server’s configured JSON exchange file. Only permitted records for this organization and project are available.')+
      '<button class="line" id="opsInspect">Inspect available records</button><div id="opsRecords"></div>':
      line(c.connector?'Set CALDER_CONNECTOR_FILE for a JSON file, or CALDER_CONNECTOR_URL and CALDER_CONNECTOR_TOKEN for read-only HTTPS. Use the same configuration on the server and worker.':'Your account cannot access this connector.'))+'</article></div>'+
      '<div class="ops-stack"><article class="panel space" id="opsFleet"></article>'+
      '<article class="panel space"><h2>Activity journal</h2><p class="muted">Last 25 operational events for your account across projects. Requests and credentials are excluded.</p><div id="opsLog"></div></article>'+
      (c.admin?'<article class="panel space"><h2>Trace retention</h2>'+
      line('Inspect old records in your '+project+' workspace. This does not affect other accounts, source cases, reviewed suites or the audit journal.')+
      '<form id="opsAge" class="ops-row"><label>Days to keep<input name="days" type="number" min="1" max="3650" value="30" required></label>'+
      '<button class="line">Preview counts</button></form><div id="opsDelete"></div></article>':'')+
      '</div></div></div>'
  }
  function status(data,project){
    const {counts,workers,user,runs,calls}=data
    const meter=(key,n,max)=>'<div><span>'+key+'</span><strong>'+n.toLocaleString()+
      (max===null?'':' <small>of '+max.toLocaleString()+'</small>')+'</strong></div>'
    const boot=project==='atlas'?'--db calder.sqlite3':'--suite --db workspace.sqlite3'
    return '<div class="ops-readout"><div class="ops-identity"><div class="ops-signal '+(workers.length?'':'ops-idle')+'"></div><div><h2>'+
      (workers.length?workers.length+' worker'+(workers.length===1?'':'s')+' online':'Waiting for worker')+
      '</h2><small>'+(workers.length?'Last heartbeat '+time(workers.map(w=>w.seen).sort().at(-1)):'Queued work stays on disk')+'</small></div></div>'+
      meter('Queued',counts.queued||0,null)+meter('Running',counts.running||0,null)+meter('Completed',counts.completed||0,null)+
      (user.secure?meter('Daily runs',runs,user.daily)+meter('Daily model calls',calls,user.calls):meter('Failed',counts.failed||0,null))+'</div>'+
      (workers.length?'':'<div class="ops-boot">Start a worker in the project directory'+(user.secure?' using the same CALDER_ACCOUNTS file':'')+' with <code>python -B -S -m calder.worker '+boot+'</code></div>')+
      (user.secure?'<small class="ops-hint">Queue counts apply to this project. Account limits reset daily at 00:00 UTC.</small>':'')
  }
  function queue({jobs,can}){
    if(!jobs.length)return '<div class="ops-empty">Queue a question to inspect its status, attempts and result.</div>'
    return '<div class="ops-table">'+jobs.map(j=>'<div class="ops-job"><div><button type="button" data-job="'+esc(j.id)+'">'+esc(j.question)+'</button>'+
      '<small>'+esc(j.id.slice(0,8))+' · '+date(j.updated)+' · '+esc(j.source)+' · '+esc(j.mode)+' · '+j.attempts+' attempt'+(j.attempts===1?'':'s')+'</small></div>'+
      '<div class="ops-state '+esc(j.state)+'">'+esc(labels[j.state])+'</div>'+
      (can.jobs&&['running','queued'].includes(j.state)?'<button class="line" data-cancel="'+esc(j.id)+'">Cancel</button>':
      '<button class="line" data-job="'+esc(j.id)+'">Inspect</button>')+'</div>').join('')+'</div>'
  }
  function journal(events){
    if(!events.length)return line('No operations recorded yet.')
    return events.map(e=>'<div class="ops-log"><div><b>'+esc(e.event.replaceAll('.',' '))+'</b><small>'+esc(e.detail)+'</small></div><small>'+date(e.created)+'</small></div>').join('')
  }
  function detail(id,job){
    const r=job.result
    return '<div class="ops-result"><div class="row split"><h3>Job '+esc(id.slice(0,8))+' · '+esc(labels[job.state])+'</h3><button data-close>Close</button></div>'+
      (!r?line(job.state==='cancelled'?'This job cannot publish a result.':'The worker has not returned a result yet.'):
        r.error?line(r.error):'<small>'+esc(r.status)+' · '+esc(r.method)+' · revision '+esc(r.version)+'</small>'+
        '<p>'+esc(r.answer)+'</p>'+r.sources.map((s,i)=>'<div>['+(i+1)+'] '+esc(s.title)+'</div>').join('')+line(r.steps.join(' → ')))+'</div>'
  }
  async function mount(container,request){
    const project=document.getElementById('project').value
    const api=(action,params={})=>request({action,project,...params})
    const data=await api('status')
    if(project!==document.getElementById('project').value||!container.isConnected)return
    container.innerHTML=layout(data,project)
    const root=container.firstElementChild,$=id=>root.querySelector('#'+id)
    let watching='',key='',refreshNo=0,processing=false,timer
    function alive(){return root.isConnected&&project===document.getElementById('project').value}
    function render(snapshot){
      $('opsStatus').innerHTML=status(snapshot,project)
      $('opsFleet').innerHTML=fleet(snapshot)
      $('opsJobs').innerHTML=queue(snapshot)
      $('opsLog').innerHTML=journal(snapshot.events)
      const active=snapshot.jobs.find(job=>job.id===watching)
      $('opsNotice').textContent=active?labels[active.state]+' · '+active.id.slice(0,8):''
    }
    async function refresh(){
      const n=++refreshNo,id=watching
      const next=await api('status')
      if(!alive()||n!==refreshNo)return
      render(next)
      if(id){
        const job=await api('job',{id})
        if(id===watching&&n===refreshNo&&alive())$('opsDetail').innerHTML=detail(id,job)
      }
    }
    async function act(callback){
      if(processing)return
      processing=true
      $('opsError').textContent=''
      try{await callback()}
      catch(e){if(alive())$('opsError').textContent=e.message}
      finally{processing=false}
    }
    render(data)
    const form=$('opsSubmit')
    form.oninput=()=>{key=''}
    form.onsubmit=e=>{
      e.preventDefault()
      act(async()=>{
        key=key||crypto.randomUUID()
        const payload={...Object.fromEntries(new FormData(form)),key}
        if(payload.source==='connector')payload.connector_revision=data.connector_revision
        const queued=await api('enqueue',payload)
        watching=queued.id
        if(key===payload.key){form.elements.question.value='';key=''}
        await refresh()
        schedule(1500)
      })
    }
    $('opsRefresh').onclick=()=>act(refresh)
    if($('opsList'))$('opsList').onclick=()=>act(async()=>{
      const box=$('opsTools'),button=$('opsList')
      const revision={mcp_revision:data.mcp_revision}
      box.textContent='Discovering approved tools…'
      button.disabled=true
      let tools
      try{tools=(await api('mcp_list',revision)).tools}
      catch(e){box.textContent=e.message;return}
      finally{button.disabled=false}
      if(!alive())return
      if(!tools.length){box.textContent='The server advertised no approved read-only tools.';return}
      box.innerHTML='<form id="opsInvocation"><label>Approved tool<select id="opsTool">'+
        tools.map(t=>'<option>'+esc(t.name)+'</option>').join('')+'</select></label>'+
        '<small id="opsDescription"></small><details><summary>Input schema</summary><pre id="opsSchema"></pre></details>'+
        '<label>Arguments · JSON<textarea id="opsArgs" rows="5" maxlength="8192" spellcheck="false" required></textarea></label>'+
        '<button type="submit" class="primary" id="opsInvoke">Run tool</button>'+
        '</form><div id="opsResponse" role="status"></div>'
      const select=$('opsTool'),args=$('opsArgs'),result=$('opsResponse'),invoke=$('opsInvoke')
      function describe(){
        const t=tools[select.selectedIndex]
        $('opsDescription').textContent=t.description
        $('opsSchema').textContent=JSON.stringify(t.inputSchema,null,2)
        const demo=t.name==='shipment_lookup'?{order:'SO-318'}:t.name==='freight_quote'?{units:7,express:true}:null
        const fields=(t.inputSchema.required||[]).map(k=>[k,({boolean:false,string:'',integer:0,number:0})[t.inputSchema.properties[k].type]])
        args.value=JSON.stringify(demo||Object.fromEntries(fields),null,2)
        result.replaceChildren()
      }
      select.onchange=describe
      args.oninput=()=>result.replaceChildren()
      describe()
      $('opsInvocation').onsubmit=e=>{
        e.preventDefault()
        act(async()=>{
          let input
          try{input=JSON.parse(args.value)}
          catch{result.textContent='Enter a valid JSON object.';return}
          result.textContent='Waiting for the tool…'
          invoke.disabled=select.disabled=args.disabled=button.disabled=true
          try{
            const response=await api('mcp_call',{...revision,name:select.value,arguments:input})
            result.innerHTML='<h3>Tool response</h3><pre></pre>'
            result.querySelector('pre').textContent=JSON.stringify(response.result,null,2)
          }catch(error){result.textContent=error.message}
          finally{invoke.disabled=select.disabled=args.disabled=button.disabled=false}
          if(alive())await refresh()
        })
      }
    })
    $('opsJobs').onclick=e=>{
      const b=e.target.closest('button')
      if(!b)return
      act(async()=>{
        if(b.dataset.cancel){
          await api('cancel',{id:b.dataset.cancel})
          watching=b.dataset.cancel
        }else watching=b.dataset.job
        await refresh()
      })
    }
    $('opsDetail').onclick=e=>{if(e.target.closest('[data-close]')){watching='';$('opsNotice').textContent='';$('opsDetail').replaceChildren()}}
    if($('opsInspect'))$('opsInspect').onclick=()=>act(async()=>{
      const {records}=await api('connector',{connector_revision:data.connector_revision})
      $('opsRecords').innerHTML=line(records.length+' eligible records')+records.map(r=>'<div><code>'+esc(r.id)+'</code> '+esc(r.title)+'</div>').join('')
      await refresh()
    })
    if($('opsAge')){
      const age=$('opsAge'),box=$('opsDelete')
      age.oninput=()=>box.replaceChildren()
      age.onsubmit=e=>{
        e.preventDefault()
        act(async()=>{
          const days=Number(age.elements.days.value)
          const p=await api('retention',{days})
          if(days!==Number(age.elements.days.value))return
          const changes=Object.entries(p.counts).filter(([,n])=>n)
          box.innerHTML=line('Records before '+p.cutoff+' UTC')+
            changes.map(([k,n])=>'<div class="row split"><span>'+esc(storage[k])+'</span><b>'+n+'</b></div>').join('')+
            (changes.length?line('Trace deletion is permanent. Memory episodes are retired, with the append-only journal retained.')+
              '<button class="line" id="opsPurge">Apply retention</button>':line('No eligible records.'))
          if($('opsPurge'))$('opsPurge').onclick=()=>act(async()=>{
            if(!window.confirm('Apply these counts to '+project+'? Deleted traces cannot be recovered.'))return
            await api('retention',{days,confirm:p.token})
            watching='';$('opsDetail').replaceChildren()
            box.innerHTML=line('Retention applied.')
            await refresh()
          })
        })
      }
    }
    function schedule(delay){clearTimeout(timer);timer=setTimeout(poll,delay)}
    async function poll(){
      if(!alive()||container.hidden)return
      if(!processing&&!document.hidden&&!$('opsJobs').contains(document.activeElement)){
        try{await refresh()}catch(e){if(alive())$('opsError').textContent=e.message;return}
      }
      schedule(root.querySelector('.ops-job .queued,.ops-job .running')?3000:15000)
    }
    schedule(3000)
  }
  return {mount}
})()
