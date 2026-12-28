if(location.protocol==='file:')document.getElementById('back').hidden=true
const calls=document.querySelector('communication-view')
function importCalls(data){
  // Imported trace fields are untrusted. Keep inaccurate times and malformed
  // nested events out of the inspector while validating the graph separately.
  const ids=new Set(data.spans.map(s=>s.id))
  let n=0
  for(const s of data.spans){
    if(s.calls!==undefined&&!Array.isArray(s.calls))throw Error('Invalid list of tool calls.')
    for(const c of s.calls||[]){
      if(++n>1000||!c||typeof c.id!=='string'||!c.id||ids.has(c.id)||
        typeof c.name!=='string'||typeof c.kind!=='string'||
        !Number.isFinite(c.start_ms)||!Number.isFinite(c.ms)||c.ms<0||c.start_ms<0||
        !('inputs' in c)||!('outputs' in c)||c.attempt!==undefined&&!Number.isInteger(c.attempt)){
        throw Error('Invalid tool call in the trace.')
      }
      ids.add(c.id)
    }
  }
  calls.hidden=false
  calls.show(data)
}
document.querySelector('input').onchange=async e=>{
  const file=e.target.files[0]
  if(!file)return
  const timeline=document.querySelector('trace-timeline'),msg=document.querySelector('[role=alert]')
  msg.textContent=''
  const graph=document.querySelector('graph-viewer')
  calls.hidden=timeline.hidden=graph.hidden=true
  try{
    if(file.size>10_000_000)throw Error('Choose a JSON file smaller than 10 MB.')
    const data=JSON.parse(await file.text())
    if(Array.isArray(data?.spans))timeline.show(data)
    graph.hidden=false
    graph.show(data)
    if(Array.isArray(data.spans))importCalls(data)
    timeline.hidden=!Array.isArray(data?.spans)
  }catch(err){
    calls.hidden=timeline.hidden=graph.hidden=true
    msg.textContent=err instanceof SyntaxError?'This file does not contain valid JSON.':err.message
  }
}
