// The horizontal axis groups work by responsibility. The vertical axis is
// message order, so even a very short call has a selectable request and return.
;(() => {
'use strict'
const lanes = {
  run:    ['Run',    '#16483e', 'M5 5h4v4H5zM15 15h4v4h-4zM9 7h5a3 3 0 0 1 3 3v5M14 12l3 3 3-3'],
  flow:   ['Control','#66509f', 'M12 20v-8M12 12q0-6-6-6H3m3-3L3 6l3 3M12 12q0-6 6-6h3m-3-3 3 3-3 3'],
  case:   ['Case',   '#a35321', 'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0'],
  search: ['Search', '#4268bd', 'M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0m-1 5 6 6'],
  write:  ['Writer', '#067664', 'M4 20l1-5L16 4a2.8 2.8 0 0 1 4 4L9 19zM14 6l4 4'],
  checks: ['Checks', '#46604c', 'M12 3 4 6v5q0 6 8 10 8-4 8-10V6zM8 12l3 3 5-6'],
  tools:  ['Tools',  '#a34c1b', 'M7 13 3 17a2.8 2.8 0 0 0 4 4l5-5a7 7 0 0 0 9-9l-4 4-4-4 4-4a7 7 0 0 0-9 9z'],
  model:  ['Model',  '#8c4481', 'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3']
}
const short={run:'Run',flow:'Ctrl',case:'Case',search:'Find',write:'Write',checks:'QA',tools:'Tool',model:'LLM'}
function lane(s) {
  switch(s.key || s.kind) {
    case 'search': case 'graph': case 'rank': case 'filter': case 'retry': return 'search'
    case 'record': case 'recall': return 'case'
    case 'write': case 'repair': case 'context': case 'prompt': return 'write'
    case 'audit': case 'parser': case 'policy': case 'stop': return 'checks'
    case 'tool': return 'tools'
    case 'model': return 'model'
    default: return 'flow'
  }
}
const plural = (list, label) => list.length+' '+label+(list.length===1?'':label==='match'?'es':'s')
const duration = n => n<1 ? Math.round(n*1000)+' µs' : n<1000 ? +n.toFixed(2)+' ms' : +(n/1000).toFixed(2)+' s'
const clean = text => String(text).replace(/\s+/g,' ').trim()

function result(s) {
  const v=s.outputs
  if(s.error || s.status==='error')return s.error || s.error_type || 'Failed'
  if(v==null)return 'No value'
  if(Array.isArray(v))return plural(v,'item')
  if(typeof v!=='object')return clean(v) || 'Empty text'
  if(v.selected)return 'Route → '+v.selected
  if(typeof v.passed==='boolean')return v.passed?'Checks passed':'Review required'
  if(v.status && v.citations)return v.status+' · '+plural(v.citations,'citation')
  if(Number.isInteger(v.retained))return v.retained+' retained'
  if(v.tools && v.method)return v.method+' · '+plural(v.tools,'tool')
  if(v.matches)return plural(v.matches,'match')
  if(Array.isArray(v.results))return plural(v.results,'result')
  if(Array.isArray(v.accepted))return v.accepted.length+' accepted'
  if(v.sources)return plural(v.sources,'source')
  if(v.notes)return plural(v.notes,'note')
  if(v.flags)return plural(v.flags,'flag')
  if(v.paths)return plural(v.paths,'path')
  if(v.checks)return plural(v.checks,'check')
  if(v.id && v.text)return v.id+' · '+v.text
  if(v.terms)return plural(v.terms,'term')
  return v.answer || v.content || v.reason || v.evidence || v.facts || Object.keys(v).join(' · ') || 'Empty object'
}

// Separate events keep overlapping branches visible. For older exports without
// start offsets, preserve declaration order and omit the time axis entirely.
function messages(spans) {
  const events=[], branches=new Map()
  for(const s of spans)for(const id of s.parents || [])branches.set(id,(branches.get(id)||0)+1)
  function visit(s, owner) {
    const from=owner || 'run'
    const to=lane(s)
    const parts=[s.agent || s.inputs?.assigned || s.kind]
    if((s.parents?.length||0)>1)parts.push('Join '+s.parents.length)
    if(branches.get(s.id)>1)parts.push('Fork ×'+branches.get(s.id))
    if(s.attempts>1)parts.push(s.attempts+' attempts')
    if(s.status==='running')parts.push('Running')
    const call={s,from,to,subtitle:parts.filter(Boolean).join(' · ')}
    events.push({call,time:s.start_ms})
    for(const nested of s.calls || [])visit(nested,to)
    if(s.status!=='running' && ('outputs' in s || s.error || Number.isFinite(s.ms))){
      const time=Number.isFinite(s.start_ms) && Number.isFinite(s.ms)
        ? +(s.start_ms+s.ms).toFixed(4) : undefined
      events.push({call,time,reply:true})
    }
  }
  for(const s of spans)visit(s)
  const timed=events.every(e=>Number.isFinite(e.time))
  if(timed)events.sort((a,b)=>a.time-b.time)
  const used=new Set(events.map(e=>e.call.to))
  return {events,timed,keys:Object.keys(lanes).filter(key=>key==='run'||used.has(key))}
}

function add(parent,name,attrs,text) {
  const el=document.createElementNS('http://www.w3.org/2000/svg',name)
  for(const [key,value] of Object.entries(attrs))el.setAttribute(key,value)
  if(text!=null)el.textContent=text
  parent.append(el)
  return el
}
function drawArrow(parent,x,dest,y,color,reply) {
  const sign=x<dest ? 1 : -1
  const tip=dest-4*sign
  const line=x===dest ? 'M'+x+' '+(y-7)+'h13q5 0 5 5v4q0 5-5 5H'+(tip+5)
                       : 'M'+x+' '+y+'H'+(tip-sign*5)
  add(parent,'path',{d:line,stroke:color,'stroke-width':1.7,fill:'none','stroke-dasharray':reply?'4 3':'none'})
  add(parent,'circle',{cx:x,cy:x===dest?y-7:y,r:3.4,stroke:color,'stroke-width':1.7,fill:reply?'white':color})
  add(parent,'path',{d:'M'+tip+' '+(x===dest?y+7:y)+'l'+(-7*sign)+' -4.5v9z',fill:color})
}
function label(parent,value,x,y,max,attrs={}) {
  const str=clean(value)
  const el=add(parent,'text',{x,y,...attrs},str)
  if(el.getComputedTextLength()<=max)return
  let a=0,b=Math.min(str.length,max)
  while(b>a+1){
    const mid=(a+b)>>1
    el.textContent=str.slice(0,mid)+'…'
    if(el.getComputedTextLength()<=max)a=mid
    else b=mid
  }
  el.textContent=str.slice(0,a)+'…'
}

class CallSequence extends HTMLElement {
  constructor() {
    super()
    const root=this.attachShadow({mode:'open'})
    root.innerHTML=`
      <style>
        :host{display:block;min-width:0;max-width:100%;font:13px/1.4 "Segoe UI",system-ui,sans-serif;color:#132f2f}
        :host([hidden]),[hidden]{display:none!important}
        .frame{overflow:auto;max-height:var(--sequence-height,65vh);background:#fff;scroll-padding-top:64px}
        svg{display:block;user-select:none}
        .head{position:sticky;top:0;z-index:1;background:#f6f9f8;box-shadow:0 1px #dce6e2}
        text{fill:currentColor;pointer-events:none}
        .stamp{font:12px Consolas,monospace;fill:#5b736d}
        .meta{font-size:12px;fill:#526c65}
        .heading{font-size:12px;font-weight:600}
        .name{font-size:13.5px;font-weight:600}
        .row{cursor:pointer;outline:none}
        .row:hover .surface{fill:#132f2f09}
        .row[aria-pressed=true] .surface{fill:#0b987219}
        .row[aria-pressed=true] .mark{fill:#067664}
        .row:focus-visible .surface{stroke:#067664;stroke-width:2}
        .row[aria-pressed=true] .name{fill:#005c49}
        .failed{fill:#a82b29}
        p{padding:26px 12px;color:#516d67;text-align:center}
      </style>
      <div class="frame" role="group" aria-label="Call sequence">
        <svg class="head" aria-hidden="true" height="58"></svg>
        <svg class="body" role="group" aria-label="Requests and returns"></svg>
      </div>
      <p>Run a question to inspect the sequence.</p>`
    this.frame=root.querySelector('.frame')
    this.head=root.querySelector('.head')
    this.body=root.querySelector('.body')
    this.empty=root.querySelector('p')
    this.rows=new Map()
    this.observer=new ResizeObserver(()=>this.draw())
  }
  connectedCallback() { this.observer.observe(this.frame); this.draw(true) }
  disconnectedCallback() { this.observer.disconnect() }
  set trace(value) {
    this._trace=value
    this.model=messages(value?.spans || [])
    this.draw(true)
  }
  get trace() { return this._trace }
  set selected(id) {
    this._selected=id
    this.highlight(true)
  }
  get selected() { return this._selected }
  highlight(reveal) {
    this.rows.forEach((pair,id)=>pair.forEach(g=>g.setAttribute('aria-pressed',id===this.selected)))
    const pair=this.rows.get(this.selected)
    if(!reveal || !pair || !this.frame.clientHeight)return
    const frame=this.frame.getBoundingClientRect()
    const top=frame.top+this.head.clientHeight
    const bottom=frame.top+this.frame.clientHeight
    if(pair.some(el=>{ const r=el.getBoundingClientRect(); return r.top>=top && r.bottom<=bottom }))return
    const row=pair[0].getBoundingClientRect()
    this.frame.scrollTop+=row.top-top-(bottom-top-row.height)*.32
  }
  activate(id) {
    this.selected=id
    this.dispatchEvent(new CustomEvent('select-call',{detail:{id},bubbles:true,composed:true}))
  }
  draw(force=false) {
    const empty=!this.model?.events.length
    this.frame.hidden=empty
    this.empty.hidden=!empty
    const width=this.frame.clientWidth
    if(empty){this.rows.clear();this.body.replaceChildren();return}
    if(!width || (!force&&width===this.width))return
    this.width=width
    const {events,timed,keys}=this.model
    const timeAxis=timed && width>=660
    const compact=width<180+keys.length*52
    const minGap=compact ? 30 : 52
    const w=Math.max(width,146+keys.length*minGap)
    const x0=timeAxis ? 85 : compact ? 10 : 14
    const split=Math.min(x0+Math.min(294,Math.max(158,w*.32)),w-keys.length*minGap)
    const gap=(w-split)/keys.length
    const pos=k=>Math.round(split+gap*(keys.indexOf(k)+.5))
    const h=this.head, body=this.body
    const oldTop=this.frame.scrollTop
    for(const svg of [h,body]){
      svg.replaceChildren()
      svg.setAttribute('width',w)
    }
    if(timeAxis)add(h,'text',{x:68,y:34,'text-anchor':'end',class:'heading'},'+ ms')
    drawArrow(h,x0,x0+24,20,lanes.run[1],false)
    drawArrow(h,x0+24,x0,40,lanes.run[1],true)
    add(h,'text',{x:x0+32,y:24,class:'heading'},'Request')
    add(h,'text',{x:x0+32,y:44,class:'heading'},'Return')
    let height=0
    for(const e of events){
      const size=e.reply?32:46
      e.y=height+size/2
      if(!e.reply)e.call.top=e.y
      height+=size
    }
    body.setAttribute('height',height)
    for(const k of keys) {
      const [name,color,d]=lanes[k], x=pos(k)
      add(h,'circle',{cx:x,cy:19,r:13,fill:color,'fill-opacity':.1})
      add(h,'path',{d,transform:'translate('+(x-9)+' 10) scale(.75)',stroke:color,'stroke-width':1.95,'stroke-linecap':'round','stroke-linejoin':'round',fill:'none'})
      const tiny=gap<48
      const title=add(h,'text',{x,y:48,'text-anchor':'middle',class:'heading',color},tiny?short[k]:name)
      if(tiny){
        title.style.fontSize='11px'
        add(title,'title',{},name)
      }
      add(body,'path',{d:'M'+x+' 0V'+height,stroke:'#c4d4d0','stroke-dasharray':'3 4'})
    }
    for(const {call,reply,y} of events)if(reply && y>call.top){
      add(body,'rect',{x:pos(call.to)-4,y:call.top,width:8,height:y-call.top,rx:4,fill:lanes[call.to][1],'fill-opacity':.22})
    }
    this.rows.clear()
    const targets=[]
    for(const {call,time,reply,y} of events){
      const {s,from,to,subtitle}=call
      const failed=reply && (s.error || s.status==='error')
      const color=failed?'#ae3129':lanes[to][1]
      const src=pos(reply?to:from), dest=pos(reply?from:to)
      const size=reply?32:46
      const detail=reply?clean(result(s)):clean(subtitle)
      const name=clean(s.name)
      const timing=Number.isFinite(s.ms)?duration(s.ms):''
      const desc=[lanes[reply?to:from][0]+' → '+lanes[reply?from:to][0],name,detail,timing].filter(Boolean).join(' · ')
      const row=add(body,'g',{role:'button',class:'row',tabindex:reply?-1:0,'aria-label':desc})
      if(!this.rows.has(s.id))this.rows.set(s.id,[])
      this.rows.get(s.id).push(row)
      if(!reply)targets.push(row)
      add(row,'title',{},desc)
      add(row,'rect',{x:1,y:y-size/2+1,width:w-2,height:size-2,class:'surface',fill:'transparent'})
      add(row,'rect',{x:1,y:y-size/2,width:3,height:size,class:'mark',fill:'transparent'})
      if(!reply)add(row,'path',{d:'M0 '+(y-size/2)+'h'+w,stroke:'#e4ece8'})
      if(timeAxis)add(row,'text',{x:68,y:y+4,'text-anchor':'end',class:'stamp'},time<10?time.toFixed(4):time<1000?time.toFixed(2):Math.round(time))
      const nested=from!=='run'
      const left=nested?x0+15:x0
      if(nested && !reply)add(row,'path',{d:'M'+(x0+2)+' '+(y-15)+'v4q0 5 5 5h3',fill:'none',stroke:lanes[from][1],'stroke-width':1.5})
      if(reply){
        label(row,'↳ '+detail,left,y+4,split-left,{class:'meta'+(failed?' failed':'')})
      }else{
        label(row,name,left,y-2,split-left,{class:'name'})
        label(row,[detail,timing].filter(Boolean).join(' · '),left,y+14,split-left,{class:'meta'})
      }
      drawArrow(row,src,dest,y,color,reply)
      row.onclick=()=>this.activate(s.id)
      row.onkeydown=e=>{
        if(e.key==='Enter'||e.key===' '){e.preventDefault();this.activate(s.id);return}
        const i=targets.indexOf(row)
        const next={ArrowDown:i+1,ArrowUp:i-1,Home:0,End:targets.length-1}[e.key]
        if(targets[next]){e.preventDefault();targets[next].focus()}
      }
    }
    this.frame.scrollTop=oldTop
    this.highlight(true)
  }
}
customElements.define('call-sequence',CallSequence)
})()
