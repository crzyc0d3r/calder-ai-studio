'use strict'
globalThis.CalderLibrary=(()=>{
  const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const modes={
    exact:['Exact','Scores all current passages you can access.'],
    hnsw:['HNSW','Uses a graph index to find candidates quickly.'],
    diskann:['StreamingDiskANN','Uses a compressed index and rescores nearby vectors.'],
    lsh:['Multi-probe LSH','Searches nearby vector buckets.']
  }
  const decimal=x=>x==null?'—':x.toFixed(3)
  const pct=x=>Math.round(x*100)+'%'
  const when=s=>new Date(s).toLocaleString()
  async function mount(element,project,catalog){
    const session=Symbol()
    element.librarySession=session
    element.innerHTML='<div class="lib-panel"><p role="status">Checking for project updates…</p></div>'
    const api=async(action,data={})=>{
      const r=await fetch('/lab/api/library',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project,action,...data})})
      const body=await r.json()
      if(!r.ok)throw Error(body.detail||'Library request failed.')
      return body
    }
    let status
    try{status=await api('status')}catch(e){
      if(session===element.librarySession)element.textContent=e.message
      return
    }
    if(session!==element.librarySession)return
    element.innerHTML=`<div class="lib-panel">
      <div class="lib-summary"></div>
      <p class="lib-notice" role="status"></p>
      <div class="lib-grid">
        <section class="panel">
          <div>
            <div class="row split"><h2>Indexed documents</h2>
              ${status.editable?'<button class="line" data-action="new">Add document</button>':''}</div>
            <small>${status.editable?'Project documents refresh automatically when you open the library or search. Your edits are preserved.':'Read-only access to indexed documents.'}</small>
          </div>
          <div class="lib-list"></div>
          <div class="lib-edit"></div>
        </section>
        <section class="panel">
          <h2>Search and review</h2>
          <label>Search mode<select name="mode">${Object.entries(modes).map(([id,[label]])=>
            `<option value="${id}"${id===status.default_mode?' selected':''}>${label}</option>`).join('')}</select></label>
          <small class="lib-mode"></small>
          ${status.neural?`<div><label class="row lib-check"><input type="checkbox" name="neural">Use ${status.network_embeddings?'network':'local'} neural embeddings</label><small class="lib-neural" hidden></small></div>`:''}
          <form class="lib-search"><input aria-label="Search indexed passages" name="query" minlength="2" maxlength="320" required><button class="primary">Search</button></form>
          <div class="lib-results"></div>
          <div class="lib-training"></div>
        </section>
      </div>
    </div>`
    const root=element.firstElementChild, get=s=>root.querySelector(s)
    const notice=(text,error=false)=>{get('.lib-notice').textContent=text;get('.lib-notice').classList.toggle('lib-error',error)}
    const neural=()=>!!get('[name=neural]')?.checked
    const results=get('.lib-results'),edit=get('.lib-edit')
    get('[name=query]').value=catalog.projects[project].question||''
    function modeHint(){
      const mode=get('[name=mode]').value
      get('.lib-mode').textContent=modes[mode][1]+(mode==='exact'?'':' Approximate search can miss passages. Use Exact to check completeness.')
      const hint=get('.lib-neural')
      if(hint){
        hint.hidden=!neural()
        hint.textContent=status.network_embeddings
          ?`Queries and any missing passages go to ${status.neural} on your selected network server.`
          :status.editable
            ?`The first search prepares missing embeddings with ${status.neural}. Each batch and query uses local model quota.`
            :`Each query uses local model quota for ${status.neural}.`
      }
    }
    modeHint()
    let busy=false,search=null,editor=null
    async function task(fn,progress='Working…'){
      if(busy)return
      busy=true
      root.setAttribute('aria-busy','true')
      root.querySelector('.lib-grid').inert=true
      notice(progress)
      try{await fn();if(get('.lib-notice').textContent===progress)notice('')}
      catch(e){notice(e.message,true)}
      finally{busy=false;root.removeAttribute('aria-busy');get('.lib-grid').inert=false}
    }
    function draw(){
      const t=status.training
      get('.lib-summary').innerHTML=[['Documents',status.docs.length],['Indexed passages',status.chunks],['Reviews',t.reviews],['Corrections',t.corrected]].map(([label,value])=>`<div><small>${label}</small><b>${value}</b></div>`).join('')
      get('.lib-list').innerHTML=status.docs.map(d=>`<button data-action="inspect" data-id="${esc(d.id)}"><span><b>${esc(d.title)}</b><small>${esc(d.id)} · ${d.managed?'Project':'Manual'} · ${d.chunks} passage${d.chunks===1?'':'s'} · ${d.model&&d.model===status.neural?'Neural + offline':'Offline'}</small></span><em>v${d.rev}</em></button>`).join('')||'<p class="muted">No documents available for this project.</p>'
      // A search can change the active revision. Keep drafts bound to their original base.
      if(editor&&!edit.querySelector('.lib-doc')&&!status.docs.some(d=>d.id===editor.id&&d.rev===editor.base)){
        edit.innerHTML='';editor=null
      }
      get('.lib-training').innerHTML=`<h2>Learning from feedback</h2>
        <p class="muted">${t.accepted} accepted · ${t.reviews-t.accepted} rejected · ${t.corrected} corrected</p>
        <table><thead><tr><th>Before each review</th><th>Original</th><th>Learned</th></tr></thead>
        <tbody><tr><td>Mean reciprocal rank (${t.labeled})</td><td>${decimal(t.prior_mrr)}</td><td>${decimal(t.mrr)}</td></tr>
        <tr><td>Log loss (${t.reviews})</td><td>${decimal(t.prior_loss)}</td><td>${decimal(t.loss)}</td></tr></tbody></table>
        <small>Higher rank scores and lower loss are better. Scores use your votes before each update. They reflect this review history and can include repeated queries. Only accepted or corrected results count for rank.</small>
        ${status.recent.length?`<details><summary>Recent feedback</summary>${status.recent.map(r=>`<div class="lib-recent"><b>${esc(r.question)}</b><small>${when(r.created)} · ${r.rating===1?'Accepted':'Rejected'} ${esc(r.id)} ${r.correction?'→ '+esc(r.correction):''}</small>${esc(r.note)}</div>`).join('')}</details>`:''}`
    }
    function changed(out){
      status=out;draw();edit.innerHTML='';results.innerHTML='';search=editor=null
      notice(out.change.changed?'Document saved and ready to search.':'Document already up to date.')
    }
    async function inspect(id,version){
      const d=status.docs.find(doc=>doc.id===id)
      if(!d)return
      const [{history},doc]=await Promise.all([api('history',{id:d.id}),api('read',{id:d.id,rev:version||d.rev})])
      editor={...doc,base:d.rev}
      edit.innerHTML=`<h3>${esc(doc.title)}</h3><select aria-label="Document revision" data-id="${esc(d.id)}">${history.map(h=>`<option value="${h.rev}" ${h.rev===doc.rev?'selected':''}>Version ${h.rev} · ${when(h.created)}</option>`).join('')}</select>
        <p class="lib-body">${esc(doc.text)}</p>
        ${status.editable?`<button class="line" data-action="edit">${d.rev===doc.rev?'Edit current text':'Use this text in a new revision'}</button>`:''}`
    }
    function form(doc={}){
      editor=doc
      edit.innerHTML=`<form class="lib-doc"><h3>${doc.id?`New revision of ${esc(doc.id)}`:'Add a source'}</h3>
        <label>Read a text file or PDF<input type="file" accept=".txt,.csv,.md,.pdf"></label>
        <label>Source ID<input required name="code" maxlength="96" value="${esc(doc.id)}" ${doc.id?'readonly':''}></label>
        <label>Title<input required name="title" maxlength="200" value="${esc(doc.title)}"></label>
        <label>Text<textarea required rows="7" maxlength="100000" name="body">${esc(doc.text)}</textarea></label>
        <div class="row"><button class="primary">Save document</button><button type="button" data-action="cancel">Cancel</button></div></form>`
    }
    async function run(){
      search=null;results.innerHTML=''
      search=await api('search',{question:get('[name=query]').value,neural:neural(),mode:get('[name=mode]').value})
      if(!search.library)throw Error('Restart the Calder server and reload this page to enable automatic indexing.')
      status=search.library
      draw()
      const hits=search.hits
      results.innerHTML=`<small>${modes[search.mode][0]} · ${search.scanned} of ${search.passages} passages scored · ${esc(search.engine)} · ranker v${search.generation}</small>`+
        (hits.map((h,i)=>`<article><div class="row split"><b>${i+1}. ${esc(h.title)}</b><em>${pct(h.score)} score</em></div>
        <small>${esc(h.id)} · v${h.rev} · character ${h.start+1} · cosine ${decimal(h.cosine)} · coverage ${pct(h.coverage)}</small>
        <p class="lib-body">${esc(h.text)}</p>
        ${status.editable?`<div class="row"><button class="line" data-action="accept" data-index="${i}">Accept</button>
        <button data-action="reject" data-index="${i}">Reject or correct</button></div><div class="lib-correction"></div>`:''}</article>`).join('')||
        '<p>No matching passages. Check the document IDs or try other terms.</p>')
    }
    async function rate(index,rating,correction='',note=''){
      status=await api('feedback',{query:search.query,id:search.hits[index].id,rating,correction,note})
      draw();search=null;results.innerHTML='<p>Feedback recorded. Search again to see the updated ranking.</p>'
    }
    root.addEventListener('change',e=>{
      const field=e.target
      if(field.matches('.lib-edit select'))task(()=>inspect(field.dataset.id,+field.value))
      if(field.type==='file'&&field.files.length)task(async()=>{
        const file=field.files[0]
        if(file.size>5000000)throw Error('Choose a file up to 5 MB.')
        const r=await fetch('/lab/api/extract',{method:'POST',body:file}),body=await r.json()
        if(!r.ok)throw Error(body.detail||'Unable to read file.')
        if(body.text.length>100000)throw Error('Use at most 100,000 characters per document.')
        const fields=field.form.elements
        fields.body.value=body.text
        if(!fields.title.value)fields.title.value=file.name
      })
      if(field.name==='neural'||field.name==='mode'){modeHint();search=null;results.innerHTML=''}
    })
    root.addEventListener('submit',e=>{
      e.preventDefault()
      const f=e.target,fields=f.elements
      if(f.matches('.lib-search'))task(run,neural()?'Preparing embeddings and searching…':'Updating and searching project documents…')
      if(f.matches('.lib-doc'))task(async()=>changed(await api('upsert',{docs:[{id:fields.code.value,title:fields.title.value,text:fields.body.value,base:editor.base||0}]})),'Saving document…')
      if(f.matches('.lib-review'))task(()=>rate(+f.dataset.index,-1,fields.correction.value,fields.note.value))
    })
    root.addEventListener('click',e=>{
      const b=e.target.closest('[data-action]')
      if(!b||busy)return
      const i=Number(b.dataset.index)
      switch(b.dataset.action){
        case 'inspect': task(()=>inspect(b.dataset.id));break
        case 'edit': form(editor);break
        case 'new': form();break
        case 'cancel':edit.innerHTML='';break
        case 'accept':task(()=>rate(i,1));break
        case 'reject':
          b.closest('article').querySelector('.lib-correction').innerHTML=`<form class="lib-review" data-index="${i}"><label>Better result<select name="correction"><option value="">None selected</option>${search.hits.filter((h,j)=>j!==i).map(h=>`<option value="${esc(h.id)}">${esc(h.id)} · ${esc(h.title)}</option>`).join('')}</select></label>
          <label>Reviewer note<input name="note" maxlength="500" placeholder="Optional explanation"></label><button class="line">Record rejection</button></form>`;break
      }
    })
    draw()
  }
  return {mount}
})()
