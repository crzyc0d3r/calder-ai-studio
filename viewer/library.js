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
    element.innerHTML='<div class="lib-panel"><p role="status">Opening the project index…</p></div>'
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
          <h2>Indexed documents</h2>
          ${status.neural?`<label class="row lib-check"><input type="checkbox" name="neural">Use local neural embeddings</label><small>${esc(status.neural)} · Index all sources before neural search. Each batch or query uses local model quota.</small>`:'<p class="muted">Offline · signed word and trigram vectors</p>'}
          ${status.editable?`<div class="row"><button class="primary" data-action="seed">Index project</button><button class="line" data-action="new">Add document</button></div>`:''}
          <div class="lib-list"></div>
          <div class="lib-edit"></div>
        </section>
        <section class="panel">
          <h2>Search and review</h2>
          <label>Search mode<select name="mode">${Object.entries(modes).map(([id,[label]])=>
            `<option value="${id}"${id===status.default_mode?' selected':''}>${label}</option>`).join('')}</select></label>
          <small class="lib-mode"></small>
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
    }
    modeHint()
    let busy=false,search=null,editor=null
    async function task(fn){
      if(busy)return
      busy=true
      root.setAttribute('aria-busy','true')
      root.querySelector('.lib-grid').inert=true
      notice('Working…')
      try{await fn();if(get('.lib-notice').textContent==='Working…')notice('')}
      catch(e){notice(e.message,true)}
      finally{busy=false;root.removeAttribute('aria-busy');get('.lib-grid').inert=false}
    }
    function draw(){
      const t=status.training
      get('.lib-summary').innerHTML=[['Documents',status.docs.length],['Indexed passages',status.chunks],['Reviews',t.reviews],['Corrections',t.corrected]].map(([label,value])=>`<div><small>${label}</small><b>${value}</b></div>`).join('')
      get('.lib-list').innerHTML=status.docs.map((d,i)=>`<button data-action="inspect" data-index="${i}"><span><b>${esc(d.title)}</b><small>${esc(d.id)} · ${d.chunks} passage${d.chunks===1?'':'s'} · ${d.model?'Neural + offline':'Offline'}</small></span><em>v${d.rev}</em></button>`).join('')||'<p class="muted">Index the current project or add a document to start. Existing revisions are preserved.</p>'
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
      notice(`${out.change.changed} documents changed · ${out.change.computed} vectors computed · ${out.change.reused} vectors reused in changed documents`)
    }
    async function inspect(index,version){
      const d=status.docs[index]
      const [{history},doc]=await Promise.all([api('history',{id:d.id}),api('read',{id:d.id,rev:version||d.rev})])
      editor={...doc,base:d.rev}
      edit.innerHTML=`<h3>${esc(doc.title)}</h3><select aria-label="Document revision" data-index="${index}">${history.map(h=>`<option value="${h.rev}" ${h.rev===doc.rev?'selected':''}>Version ${h.rev} · ${when(h.created)}</option>`).join('')}</select>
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
        <div class="row"><button class="primary">Index document</button><button type="button" data-action="cancel">Cancel</button></div></form>`
    }
    async function run(){
      search=await api('search',{question:get('[name=query]').value,neural:neural(),mode:get('[name=mode]').value})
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
      if(field.matches('.lib-edit select'))task(()=>inspect(+field.dataset.index,+field.value))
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
      if(field.name==='mode')modeHint()
      if(field.name==='neural'||field.name==='mode'){search=null;results.innerHTML=''}
    })
    root.addEventListener('submit',e=>{
      e.preventDefault()
      const f=e.target,fields=f.elements
      if(f.matches('.lib-search'))task(run)
      if(f.matches('.lib-doc'))task(async()=>changed(await api('upsert',{neural:neural(),docs:[{id:fields.code.value,title:fields.title.value,text:fields.body.value,base:editor.base||0}]})))
      if(f.matches('.lib-review'))task(()=>rate(+f.dataset.index,-1,fields.correction.value,fields.note.value))
    })
    root.addEventListener('click',e=>{
      const b=e.target.closest('[data-action]')
      if(!b||busy)return
      const i=Number(b.dataset.index)
      switch(b.dataset.action){
        case 'seed': task(async()=>changed(await api('seed',{neural:neural()})));break
        case 'inspect': task(()=>inspect(i));break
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
