// Universal trace viewer for chain.py. Only static markup is assigned to innerHTML.
class TraceTimeline extends HTMLElement {
  constructor(){
    super()
    this.attachShadow({mode:'open'}).innerHTML=`
      <style>
        :host{display:block;color:#172333;font:15px/1.48 "Segoe UI",system-ui,sans-serif}
        :host([hidden]){display:none}*{box-sizing:border-box}h2,h3,p{margin:0}h2{font-size:20px;letter-spacing:-.035em}
        header{display:flex;align-items:center;gap:12px;justify-content:space-between;margin-bottom:18px;flex-wrap:wrap}
        a{color:#5846d6;text-decoration:none;font-weight:600;font-size:14px}
        section{border-radius:14px;padding:22px;border:1px solid #dce2eb;background:white}
        p,small{font-size:13px;color:#596b82}
        main{display:grid;grid-template-columns:1.85fr 1fr;gap:22px}main>*{min-width:0}
        nav{overflow:auto;max-height:78vh}
        button{font:inherit;cursor:pointer;border:none;background:white;color:inherit;border-radius:6px;text-align:left}
        button:hover{background:#f5f7fb}button:focus-visible{outline:2px solid #5846d6;outline-offset:-2px}
        .row{display:grid;width:100%;grid-template-columns:minmax(112px,31%) minmax(60px,1fr) 86px;gap:11px;align-items:center;font-size:14px;padding:0 10px}
        .row[aria-pressed=true]{background:#f0edff;color:#4934c1}
        .row b{font-weight:600;overflow-wrap:anywhere}
        .row>span:last-child{text-align:right;font-size:13px;font-variant-numeric:tabular-nums}
        .lane{height:47px;background:repeating-linear-gradient(90deg,#e2e7ef 0 1px,transparent 1px 25%);position:relative;border-right:1px solid #e2e7ef}
        .lane i{display:block;position:absolute;top:17px;height:13px;background:#7562df;border-radius:4px;min-width:2px}
        .lane i[data-kind=record],.lane i[data-kind=policy],.lane i[data-kind=parser]{background:#199d8c}
        .lane i[data-kind=search],.lane i[data-kind=filter],.lane i[data-kind=rank]{background:#488cde}
        .lane i[data-kind=route],.lane i[data-kind=stop]{background:#e5983e}
        .axis{color:#607085;font-size:12px;border-bottom:1px solid #e5e9ef;padding-bottom:9px;margin-bottom:4px}
        .axis div{display:flex;justify-content:space-between}
        aside{padding:17px 18px;border:1px solid #dce2eb;border-radius:10px;overflow-wrap:anywhere;align-self:start}
        aside p{margin:5px 0 12px}aside button{color:#5140be;background:#f0edff;margin:2px;font-size:13px;padding:5px 9px;overflow-wrap:anywhere;max-width:100%}
        .parents{margin-bottom:16px}details{border-top:1px solid #dce2eb;padding-top:11px;margin:12px 0}
        summary{cursor:pointer;font-weight:600;font-size:14px}
        pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f6fb;font:13px/1.55 Consolas,monospace;padding:12px;border-radius:8px;max-height:365px;overflow:auto}
        @media(max-width:900px){main{grid-template-columns:100%}section{padding:14px}.row{padding:0 3px;gap:6px;grid-template-columns:minmax(92px,30%) 1fr 67px;font-size:13px}.row>span:last-child{font-size:12px}.lane{height:46px}}
        @media(max-width:500px){.axis div span:nth-child(2){display:none}}
      </style>
      <section>
        <header><div><h2>Execution timeline</h2><p></p></div><a href="trace.html">Open a JSON trace ↗</a></header>
        <main>
          <div><div class="row axis"><span>Step</span><div></div><span>Duration</span></div><nav aria-label="Execution steps"></nav></div>
          <aside><h3></h3><p></p><div class="parents"></div><details open><summary>Output</summary><pre></pre></details><details><summary>Input</summary><pre></pre></details></aside>
        </main>
      </section>`
  }
  show(run){
    const {spans,duration}=run||{}
    const valid=n=>Number.isFinite(n)&&n>=0
    if(!Array.isArray(spans)||!spans.length||spans.length>1000||!valid(duration))throw Error('Choose a trace with a duration and 1 to 1,000 steps.')
    const byId=new Map()
    spans.forEach((s,i)=>{
      if(!s||typeof s.id!=='string'||byId.has(s.id)||typeof s.name!=='string'||typeof s.kind!=='string'||!Array.isArray(s.parents)||
          !s.parents.every(p=>byId.has(p))||!valid(s.ms)||!Number.isInteger(s.attempts)||s.attempts<1||!('inputs' in s)||!('outputs' in s)||
          (s.start_ms!==undefined&&(!valid(s.start_ms)||s.ms+s.start_ms>duration+.001)))throw Error('Invalid timing or dependency at step '+(i+1)+'.')
      byId.set(s.id,i)
    })
    const timed=spans.every(s=>valid(s.start_ms))
    const scale=Math.max(.0001,...(timed?[duration]:spans.map(s=>s.ms)))
    const root=this.shadowRoot
    const q=s=>root.querySelector(s)
    const fmt=n=>n<1?Math.round(n*1000)+' µs':n.toFixed(2)+' ms'
    const add=(el,tag,text='')=>{const n=document.createElement(tag);n.textContent=text;el.append(n);return n}
    q('header a').hidden=this.hasAttribute('standalone')
    q('header p').textContent=spans.length+' steps in '+fmt(duration)+(timed?' · Bars start at the recorded invocation offsets.':' · This trace has durations only. Bars share a zero baseline.')
    q('.axis div').replaceChildren()
    for(const n of [0,scale/2,scale])add(q('.axis div'),'span',fmt(n))
    const nav=q('nav')
    nav.replaceChildren()
    const buttons=spans.map((s,i)=>{
      const btn=add(nav,'button')
      btn.className='row'
      add(btn,'b',s.name)
      const lane=add(btn,'span');lane.className='lane'
      const bar=add(lane,'i')
      bar.dataset.kind=s.kind
      bar.style.left=Math.min(99.5,timed?s.start_ms/scale*100:0)+'%'
      bar.style.width=Math.min(100,s.ms/scale*100)+'%'
      add(btn,'span',fmt(s.ms))
      btn.onclick=()=>inspect(i,true)
      return btn
    })
    function inspect(i,jump=false){
      const s=spans[i]
      buttons.forEach((b,j)=>b.setAttribute('aria-pressed',j===i))
      q('aside h3').textContent=s.name
      q('aside p').textContent=[s.kind,timed?'Start '+fmt(s.start_ms):'',fmt(s.ms),s.attempts+' attempt'+(s.attempts===1?'':'s')].filter(Boolean).join(' · ')
      const parents=q('.parents')
      parents.replaceChildren()
      add(parents,'small',s.parents.length?'Input from ':'Initial input')
      for(const id of s.parents){
        const k=byId.get(id)
        const b=add(parents,'button',spans[k].name)
        b.onclick=()=>{buttons[k].scrollIntoView({block:'nearest'});inspect(k)}
      }
      root.querySelectorAll('pre').forEach((el,j)=>{el.textContent=JSON.stringify(j?s.inputs:s.outputs,null,2);el.scrollTop=0})
      if(jump&&matchMedia('(max-width:900px)').matches)q('aside').scrollIntoView({block:'start'})
    }
    inspect(spans.indexOf(spans.reduce((a,b)=>a.ms>b.ms?a:b)))
  }
}
customElements.define('trace-timeline',TraceTimeline)
