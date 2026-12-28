// Interactive, dependency-free SVG graph. The model and layout engine are DOM-free.
;(() => {
'use strict'
const ns='http://www.w3.org/2000/svg'
const modes={evidence:'Evidence network',steps:'Execution steps',tools:'Tool calls',workflow:'Workflow',network:'Network'}
const layouts={force:'Force',layered:'Layered',radial:'Radial',circle:'Circle'}
const colors={Agent:'#e6c7ff',Tool:'#84bcff',Model:'#fc93bf',Step:'#67e5c8',Source:'#c0a6ff',Check:'#87bcff',Decision:'#ffb679',Workflow:'#67e5c8',Node:'#67e5c8',Document:'#c0a6ff',Entity:'#67e5c8'}
const glyphs={
  force:'M9 5a3 3 0 1 0-6 0 3 3 0 1 0 6 0M21 10a3 3 0 1 0-6 0 3 3 0 1 0 6 0M12 19a3 3 0 1 0-6 0 3 3 0 1 0 6 0M9 6l6 3M7 8l1.5 8M11 17l5-5',
  layered:'M2 9h6v6H2zM16 3h6v6h-6zM16 15h6v6h-6zM8 12h4V6h4m-4 6v6h4',
  radial:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0M12 9V3m2.5 11 5.2 3M9.5 14l-5.2 3',
  circle:'M14 3a2 2 0 1 1-4 0 2 2 0 1 1 4 0M14 21a2 2 0 1 1-4 0 2 2 0 1 1 4 0M5 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M23 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M3 10q1-6 7-7m4 0q6 1 7 7m0 4q-1 6-7 7m-4 0q-6-1-7-7',
  export:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  expand:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  shrink:'M9 3v6H3m12-6v6h6m0 6h-6v6m-6 0v-6H3',
  plus:'M5 12h14M12 5v14',minus:'M5 12h14',
  fit:'M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5M8 8h8v8H8z',
  reset:'M3 5v6h6M3 11a9 9 0 1 1 1.5 6',
  pin:'M8 3h8l-1 8 4 4H5l4-4-1-8M12 15v7',close:'M6 6l12 12M6 18 18 6',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
  input:'M3 4h18v13H9l-6 4ZM8 9h8m-8 4h5',
  record:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0M4 6v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
  rank:'M4 6h12M4 12h8M4 18h4m11-7v8m-3-3 3 3 3-3',
  context:'M4 6h6v6H4zm6 6q0 4-5 6M14 6h6v6h-6zm6 6q0 4-5 6',
  prompt:'M8 4H6Q4 4 4 7v2q0 3-3 3 3 0 3 3v2q0 3 2 3h2M16 4h2q2 0 2 3v2q0 3 3 3-3 0-3 3v2q0 3-2 3h-2M10 12h4',
  route:'M12 21V11Q12 5 5 5H2m4-3L2 5l4 3M12 13q0-8 7-8h3m-4-3 4 3-4 3',
  parser:'M12 2 3 5v6q0 7 9 11 9-4 9-11V5ZM8 12l3 3 5-6',
  stop:'M5 5h14v14H5ZM9 12h6',model:'M4 4h16v16H4zM8 1v3m8-3v3M1 8h3m-3 8h3M8 20v3m8-3v3m4-15h3m-3 8h3M9 9h6v6H9z',
  filter:'M3 4h18l-7 9v6l-4 2v-8Z',wait:'M8 4v16m8-16v16',
  source:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',
  check:'M4 12l5 5L20 6',policy:'M9 6h12M9 12h12M9 18h12M2 5l1 2 3-4M2 11l1 2 3-4M2 17l1 2 3-4',
  workflow:'M4 4h16v16H4zM8 12l3 3 5-6',
  warn:'M12 5v9m0 4v1',arrow:'M5 12h14l-5-5m5 5-5 5',tool:'M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10'
}
glyphs.agent='M4 7h16v13H4zM12 3v4M8 12v2m8-2v2M1 12v4m22-4v4'
glyphs.entity=glyphs.force
glyphs.document=glyphs.source
const pathFor=name=>Object.hasOwn(glyphs,name)?glyphs[name]:glyphs.tool
const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${pathFor(name)}"/></svg>`
const svg=(tag,attrs={},text)=>{
  const el=document.createElementNS(ns,tag)
  for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v)
  if(text!==undefined)el.textContent=text
  return el
}
function add(parent,tag,text,cls){
  const el=document.createElement(tag)
  if(text!=null)el.textContent=text
  if(cls)el.className=cls
  parent.append(el)
  return el
}
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(n,hi))
const reduced=matchMedia('(prefers-reduced-motion: reduce)')
const cleanText=label=>String(label).replace(/\s+/g,' ').trim()
function lines(label){
  const str=cleanText(label)
  if(str.length<=18)return [str]
  let at=str.lastIndexOf(' ',17)
  if(at<6)at=17
  const rest=str.slice(at).trim()
  return [str.slice(0,at),rest.length>18?rest.slice(0,16)+'…':rest]
}
function group(node,mode){
  if(mode==='network')return node.kind==='document'?'Document':node.kind==='entity'?'Entity':'Node'
  if(node.kind==='agent')return 'Agent'
  if(mode==='tools'&&node.kind==='model')return 'Model'
  if(mode==='tools'&&node.detail.parent!=null)return 'Tool'
  if(['route','stop','wait'].includes(node.kind))return 'Decision'
  if(node.kind==='source')return 'Source'
  if(node.kind==='check')return 'Check'
  return mode==='workflow'?'Workflow':'Step'
}
const btn=(id,glyph,title,caption='')=>`<button id="${id}" title="${title}" aria-label="${title}">${icon(glyph)}${caption}</button>`
class GraphViewer extends HTMLElement {
  constructor(){
    super()
    const root=this.attachShadow({mode:'open'})
    this.$=s=>root.querySelector(s)
    this.all=s=>[...root.querySelectorAll(s)]
    const query=new URLSearchParams(location.search)
    this.layout=Object.hasOwn(layouts,query.get('layout'))?query.get('layout'):'force'
    this.mode=query.get('map')||'evidence'
    this.pinned=new Set()
    this.touches=new Map()
    this.zoom=1
    this.frame=0
    root.innerHTML=`
      <link rel="stylesheet" href="graph-view.css">
      <div class="shell">
        <header>
          <select aria-label="Graph data" id="mode"></select>
          <nav aria-label="Graph layout">${Object.entries(layouts).map(([id,label])=>`<button data-layout="${id}" title="${id==='force'?'Force-directed layout':label+' layout'}">${icon(id)}${label}</button>`).join('')}</nav>
          <div class="tools">${btn('export','export','Download graph as SVG','<span>SVG</span>')}${btn('expand','expand','Expand graph')}</div>
        </header>
        <main>
          <div id="workspace">
            <div id="stage">
              <svg id="plot" tabindex="0" role="group" aria-label="Directed graph. Drag nodes or the background, or use arrow keys to pan and plus or minus to zoom.">
                <defs></defs><g id="scene"><g id="rings"></g><g id="links"></g><g id="points"></g></g>
              </svg>
              <div class="controls">
                ${btn('less','minus','Zoom out')}<button id="scale" title="Fit graph" aria-label="Fit graph">100%</button>${btn('more','plus','Zoom in')}
                ${btn('reset','reset','Reset positions and zoom')}
              </div>
              <button id="unfocus" hidden>${icon('close')}Show all nodes</button>
            </div>
            <footer><div id="legend"></div><span id="size"></span></footer>
          </div>
          <aside>
            <div class="search">${icon('search')}<input placeholder="Find a node" type="search" autocomplete="off" aria-label="Find a node" maxlength="100"><div id="matches" hidden></div></div>
            <div id="info" aria-live="polite"></div>
          </aside>
        </main>
      </div>`
    this.plot=this.$('#plot')
    this.observe=new ResizeObserver(()=>{
      if(this.points&&this.plot.clientWidth&&this.plot.clientHeight)this.fit()
    })
    this.listen()
  }
  connectedCallback(){this.observe.observe(this.$('#stage'))}
  disconnectedCallback(){this.observe.disconnect();this.stop()}
  show(run){
    if(this.run===run)return
    const available=GraphModel.modes(run)
    if(!available.length)throw Error('Choose a chain trace, a workflow definition or a network with nodes and edges.')
    const select=this.$('#mode')
    select.replaceChildren(...available.map(key=>new Option(modes[key],key)))
    select.disabled=available.length===1
    const mode=available.includes(this.mode)?this.mode:available[0]
    this.load(run,mode)
  }
  load(run,mode){
    const graph=GraphModel.build(run,mode)
    if(!graph.nodes.length)throw Error('There are no nodes to display.')
    this.closeSearch()
    const previous=this.run===run&&this.selected?.id
    this.mode=mode
    this.$('#mode').value=mode
    this.run=run
    this.full=graph
    this.byId=new Map(graph.nodes.map(n=>[n.id,n]))
    this.arcs=new Map(graph.nodes.map(n=>[n.id,[]]))
    for(const e of graph.edges){
      this.arcs.get(e.source).push({edge:e,to:e.target,dir:'out'})
      this.arcs.get(e.target).push({edge:e,to:e.source,dir:'in'})
    }
    this.selected=this.byId.get(previous)||graph.nodes.find(n=>n.kind==='wait'&&n.detail?.cursor)||
      graph.nodes.find(n=>n.kind==='rank')||graph.nodes.find(n=>n.kind==='route')||
      graph.nodes.reduce((a,b)=>this.arcs.get(a.id).length>=this.arcs.get(b.id).length?a:b)
    this.focused=false
    this.refresh()
  }
  refresh(){
    this.stop()
    const keep=new Set([this.selected.id,...this.arcs.get(this.selected.id).map(a=>a.to)])
    this.graph=this.focused?{
      nodes:this.full.nodes.filter(n=>keep.has(n.id)),
      edges:this.full.edges.filter(e=>keep.has(e.source)&&keep.has(e.target))
    }:this.full
    this.$('#unfocus').hidden=!this.focused
    const number=(n,word)=>n+' '+word+(n===1?'':'s')
    this.$('#size').textContent=number(this.graph.nodes.length,'node')+' · '+number(this.graph.edges.length,'edge')
    this.items=new Map()
    const defs=this.$('defs'),links=this.$('#links'),points=this.$('#points')
    defs.replaceChildren();links.replaceChildren();points.replaceChildren()
    const legend=this.$('#legend')
    legend.replaceChildren()
    const keys=new Set(this.graph.nodes.map(n=>group(n,this.mode)))
    for(const [key,color] of Object.entries(colors)){
      if(!keys.has(key))continue
      add(legend,'span',key).style.setProperty('--color',color)
    }
    if(this.mode==='workflow'&&this.graph.edges.some(e=>e.active))add(legend,'span','Last transition','used')
    const markerColors={ordinary:'#69859e',active:'#6fe8cf',selected:'#d6e8fd',evidence:'#ac92ed',check:'#739fcf'}
    for(const [id,fill] of Object.entries(markerColors)){
      const m=svg('marker',{id:'g-'+id,viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:9,markerHeight:9,markerUnits:'userSpaceOnUse',orient:'auto'})
      m.append(svg('path',{d:'M0 0 10 5 0 10 2 5Z',fill}))
      defs.append(m)
    }
    const indexById=new Map(this.graph.nodes.map((n,i)=>[n.id,i]))
    const pairs=new Set(this.graph.edges.map(e=>indexById.get(e.source)+'/'+indexById.get(e.target)))
    const repeats=new Map()
    this.paths=this.graph.edges.map(e=>{
      const source=this.byId.get(e.source),target=this.byId.get(e.target)
      const pair=indexById.get(e.source)+'/'+indexById.get(e.target)
      const count=repeats.get(pair)||0
      repeats.set(pair,count+1)
      const both=pairs.has(indexById.get(e.target)+'/'+indexById.get(e.source))
      const isSource=[source,target].some(n=>n.kind==='source')
      const tone=e.active?'active':isSource?'evidence':source.kind==='check'?'check':'ordinary'
      const line=svg('path',{fill:'none','stroke-linecap':'round'})
      if(isSource||source.kind==='check')line.setAttribute('stroke-dasharray','5 4')
      line.append(svg('title',{},source.label+' → '+target.label+(e.label?' · '+e.label:'')))
      links.append(line)
      return {line,e,tone,curve:(both?30:0)+count*20}
    })
    const fragment=document.createDocumentFragment()
    this.graph.nodes.forEach((n,i)=>{
      const color=colors[group(n,this.mode)]
      const r=this.radius(n)
      const el=svg('g',{'data-index':i,role:'button','aria-label':n.label,tabindex:'0',class:'vertex'})
      const halo=svg('circle',{r:r+6,stroke:color,'stroke-width':1.6,fill:color,'fill-opacity':.13})
      const outline=svg('circle',{r,stroke:color,'stroke-width':1.8,fill:'#102031'})
      const tile=svg('circle',{r:r-.8,fill:color,'fill-opacity':.14})
      const size=r*.98
      const path=svg('path',{d:pathFor(n.kind==='check'&&n.detail?.level==='warn'?'warn':n.kind),transform:'translate('+(-size/2)+' '+(-size/2)+') scale('+size/24+')',fill:'none',stroke:color,'stroke-width':1.95,'stroke-linecap':'round','stroke-linejoin':'round'})
      const caption=svg('text',{y:r+18,'font-family':'Segoe UI, system-ui, sans-serif','font-weight':560,'font-size':13,'text-anchor':'middle',fill:'#e2edf9','paint-order':'stroke',stroke:'#101c2c','stroke-width':5,'stroke-linejoin':'round'})
      for(const [i,label] of lines(n.label).entries())caption.append(svg('tspan',{x:0,dy:i?15:0},label))
      const dot=svg('circle',{r:4,cx:r*.75,cy:-r*.75,fill:'#ffbe78',stroke:'#101c2c','stroke-width':1.6})
      el.append(svg('title',{},n.label+(n.summary?' · '+n.summary:'')),halo,outline,tile,path,caption,dot)
      this.items.set(n.id,{el,halo,caption,dot,color,tile})
      fragment.append(el)
    })
    points.append(fragment)
    this.arrange(false)
    this.highlight()
    this.inspect()
  }
  radius(n){
    return n.kind==='source'||n.kind==='check'?17:Math.min(26,20+this.arcs.get(n.id).length)
  }
  highlight(){
    const id=this.selected.id
    for(const [key,item] of this.items){
      const chosen=key===id
      const visited=this.mode==='workflow'&&this.byId.get(key).active
      item.el.setAttribute('aria-pressed',chosen)
      item.halo.setAttribute('opacity',chosen?'1':visited?'.55':'0')
      item.tile.setAttribute('fill-opacity',chosen?'.32':'.14')
      item.caption.setAttribute('fill',chosen?item.color:'#e1ebf8')
      item.dot.setAttribute('opacity',this.pinned.has(key)?'1':'0')
    }
    for(const {line,e,tone} of this.paths){
      const linked=e.source===id||e.target===id
      const style=linked&&tone==='ordinary'&&this.mode!=='workflow'?'selected':tone
      line.setAttribute('stroke',this.$('#g-'+style+' path').getAttribute('fill'))
      line.setAttribute('marker-end','url(#g-'+style+')')
      line.setAttribute('stroke-width',e.active?2.8:linked?2:1.5)
      line.setAttribute('opacity',linked||e.active?'1':'.78')
    }
  }
  stop(){cancelAnimationFrame(this.frame);this.frame=0}
  arrange(animate){
    this.stop()
    this.adjusted=false
    this.pinned.clear()
    this.all('[data-layout]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.layout===this.layout)))
    const next=GraphLayout.arrange(this.graph,this.layout)
    const prev=this.points
    this.points=next
    this.fit()
    this.highlight()
    if(!animate||!prev||reduced.matches||next.size>100)return
    const from=performance.now()
    const middle=new Map()
    const run=now=>{
      const t=1-(1-clamp((now-from)/400,0,1))**3
      for(const [id,b] of next){
        const a=prev.get(id)||b
        middle.set(id,{x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t})
      }
      this.draw(middle)
      this.frame=t<1?requestAnimationFrame(run):0
    }
    this.frame=requestAnimationFrame(run)
  }
  relax(){
    this.stop()
    if(this.layout!=='force'||reduced.matches||this.graph.nodes.length>180)return
    let alpha=.65
    const evolve=()=>{
      const move=GraphLayout.tick(this.graph,this.points,alpha,this.pinned)
      this.draw(this.points)
      alpha*=.944
      this.frame=alpha>.009&&move>.014?requestAnimationFrame(evolve):0
      if(!this.frame)this.placeLabels()
    }
    this.frame=requestAnimationFrame(evolve)
  }
  projected(points){
    const screen=new Map()
    for(const [id,p] of points)screen.set(id,{x:p.x*this.sx,y:p.y*this.sy})
    return screen
  }
  fit(){
    const w=this.plot.clientWidth,h=this.plot.clientHeight
    if(!w||!h)return
    const xs=[],ys=[]
    for(const p of this.points.values()){xs.push(p.x);ys.push(p.y)}
    const left=Math.min(...xs),top=Math.min(...ys)
    const dx=Math.max(...xs)-left,dy=Math.max(...ys)-top
    const tight=w<540
    // Stretch only the placement field. Keep icons circular and type readable.
    let scaleX=Math.max(1,w-(tight?70:155))/Math.max(1,dx)
    let scaleY=Math.max(1,h-(tight?117:126))/Math.max(1,dy)
    const aspect=this.layout==='circle'?1:this.layout==='radial'?1.45:1.9
    scaleX=Math.min(2.15,scaleX,scaleY*aspect)
    scaleY=Math.min(2.15,scaleY,scaleX*aspect)
    const minScale=Math.min(scaleX,scaleY)
    const floor=this.points.size>28?.02:(tight?.67:.8)
    this.base=clamp(minScale**(this.points.size>28?.95:.6),floor,1.4)
    this.sx=scaleX/this.base
    this.sy=scaleY/this.base
    this.zoom=this.base
    this.panX=w/2-(left+dx/2)*scaleX
    this.panY=(h-25)/2-(top+dy/2)*scaleY
    this.origin={x:this.panX,y:this.panY}
    this.drawRings()
    this.transform()
    this.draw(this.points)
    this.placeLabels()
  }
  drawRings(){
    const rings=this.$('#rings')
    rings.replaceChildren()
    if(this.layout!=='radial'||this.adjusted||this.graph.nodes.length>100)return
    // A connected radial graph is centered on its highest-degree vertex.
    if(![...this.points.values()].some(p=>p.x===0&&p.y===0))return
    const radii=new Set([...this.points.values()].map(p=>Math.round(Math.hypot(p.x,p.y))))
    if(radii.size>12)return
    for(const r of radii){
      if(r)rings.append(svg('ellipse',{cx:0,cy:0,rx:r*this.sx,ry:r*this.sy,stroke:'#364e69','stroke-width':1.25,'stroke-dasharray':'4 6',fill:'none'}))
    }
  }
  // Fit captions into free space around each node, preferring the lower edge.
  placeLabels(){
    const points=this.projected(this.points),w=this.plot.clientWidth,h=this.plot.clientHeight
    if(!w||!h)return
    const small=w<510,unit=clamp((small?.86:1)/this.base,.89,1.42)
    const area={l:(7-this.origin.x)/this.base,t:(8-this.origin.y)/this.base,r:(w-7-this.origin.x)/this.base,b:(h-8-this.origin.y)/this.base}
    const taken=[{l:area.l,t:area.b-44/this.base,r:area.l+166/this.base,b:area.b}]
    const busy=this.graph.nodes.length>100
    for(const [id,p] of points){
      const r=this.radius(this.byId.get(id))+4
      taken.push({l:p.x-r,t:p.y-r,r:p.x+r,b:p.y+r})
    }
    const font=13*unit,line=font+2
    const measure=document.createElement('canvas').getContext('2d')
    measure.font='550 '+font+'px Segoe UI,system-ui,sans-serif'
    const priority=n=>n.id===this.selected.id?0:['source','check'].includes(n.kind)?2:1
    for(const n of this.graph.nodes.slice().sort((a,b)=>priority(a)-priority(b))){
      const p=points.get(n.id),r=this.radius(n)+8
      const caption=this.items.get(n.id).caption
      const width=Math.max(...[...caption.children].map(t=>measure.measureText(t.textContent).width))+6
      const height=caption.children.length*line+3
      const a=width/2,b=height/2
      const positions=[[0,r+b],[0,-r-b],[r+a,0],[-r-a,0],[a+5,r+b],[-a-5,r+b],[a+5,-r-b],[-a-5,-r-b]]
      let best
      for(const [dx,dy] of positions){
        const x=p.x+dx+clamp(clamp(p.x+dx,area.l+a,area.r-a)-p.x-dx,-a*.7,a*.7),y=p.y+dy
        const rect={l:x-a,r:x+a,t:y-b,b:y+b}
        let cost=rect.t<area.t||rect.b>area.b?10000:0
        if(!busy){
          for(const box of taken){
            const overlap=Math.min(rect.r,box.r)-Math.max(rect.l,box.l)
            if(overlap>0)cost+=overlap*Math.max(0,Math.min(rect.b,box.b)-Math.max(rect.t,box.t))
          }
          for(const arc of this.arcs.get(n.id)){
            const target=points.get(arc.to)
            if(!target)continue
            const ratio=clamp(((target.x-p.x)*(x-p.x)+(target.y-p.y)*(y-p.y))/(Math.hypot(target.x-p.x,target.y-p.y)**2||1),0,1)
            if(Math.abs(p.x+(target.x-p.x)*ratio-x)<a&&Math.abs(p.y+(target.y-p.y)*ratio-y)<b)cost+=12
          }
        }
        if(!best||best.cost>cost)best={rect,x,y,cost}
        if(!cost)break
      }
      const hide=best.cost>55&&n.id!==this.selected.id&&!busy
      caption.classList.toggle('crowded',hide)
      if(!hide)taken.push(best.rect)
      caption.setAttribute('font-size',font)
      caption.setAttribute('y',best.y-p.y-b+font)
      for(const [i,t] of [...caption.children].entries()){
        t.setAttribute('x',best.x-p.x)
        t.setAttribute('dy',i?line:0)
      }
    }
  }
  transform(){
    this.$('#scene').setAttribute('transform',`translate(${this.panX} ${this.panY}) scale(${this.zoom})`)
    this.$('#scale').textContent=Math.round(100*this.zoom/this.base)+'%'
    this.$('#scene').classList.toggle('dense',this.zoom<.52&&this.graph.nodes.length>28)
    this.$('#scene').classList.toggle('overview',this.zoom<this.base*1.4)
  }
  draw(points){
    points=this.projected(points)
    for(const [id,p] of points)this.items.get(id).el.setAttribute('transform',`translate(${p.x} ${p.y})`)
    for(const {line,e,curve} of this.paths){
      const a=points.get(e.source),b=points.get(e.target)
      const ra=this.radius(this.byId.get(e.source))+3,rb=this.radius(this.byId.get(e.target))+4
      if(e.source===e.target){
        line.setAttribute('d',`M${a.x-ra*.77} ${a.y-ra*.73} c-49 -43 83 -43 ${ra*1.54} 0`)
        continue
      }
      const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)
      if(d<ra+rb){line.setAttribute('d','');continue}
      const cx=(a.x+b.x)/2-dy/d*curve,cy=(a.y+b.y)/2+dx/d*curve
      const length=Math.hypot(cx-a.x,cy-a.y)
      const x=a.x+(cx-a.x)*ra/length,y=a.y+(cy-a.y)*ra/length
      const x2=b.x+(cx-b.x)*rb/length,y2=b.y+(cy-b.y)*rb/length
      line.setAttribute('d',`M${x} ${y} Q${cx} ${cy} ${x2} ${y2}`)
    }
  }
  magnify(factor,x=this.plot.clientWidth/2,y=this.plot.clientHeight/2){
    const z=clamp(this.zoom*factor,this.base*.3,Math.max(4,this.base*4))
    this.panX=x+(this.panX-x)*z/this.zoom
    this.panY=y+(this.panY-y)*z/this.zoom
    this.zoom=z
    this.transform()
  }
  choose(id,reveal=false){
    const node=this.byId.get(id)
    if(!node)return
    this.selected=node
    if(this.focused)this.refresh()
    else{this.highlight();this.inspect()}
    if(reveal){
      const p=this.projected(this.points).get(id)
      if(this.zoom<.8)this.zoom=Math.min(1.15,Math.max(.96,this.base))
      this.panX=this.plot.clientWidth/2-p.x*this.zoom
      this.panY=this.plot.clientHeight/2-p.y*this.zoom
      this.transform()
    }
  }
  inspect(){
    const info=this.$('#info')
    info.replaceChildren()
    const node=this.selected,kind=group(node,this.mode),arcs=this.arcs.get(node.id)
    const top=add(info,'div',null,'identity')
    const badge=add(top,'span',null,'badge')
    badge.style.setProperty('--accent',colors[kind])
    badge.innerHTML=icon(node.kind)
    const heading=add(top,'div')
    add(heading,'small',kind==='Step'?'Step · '+node.kind:kind==='Node'?node.kind:kind)
    add(heading,'h2',node.label)
    if(node.summary)add(info,'p',node.summary,'summary')
    const d=node.detail||{}
    const summary={
      rank:()=>Array.isArray(d.outputs?.sources)&&Array.isArray(d.inputs?.matches)?'Kept '+d.outputs.sources.length+' of '+d.inputs.matches.length+' matches at a minimum score of '+d.outputs.minimum+'.':'',
      search:()=>Array.isArray(d.outputs?.matches)?'Searched '+d.outputs.scanned+' sources and found '+d.outputs.matches.length+' matches.':'',
      policy:()=>Array.isArray(d.outputs?.flags)&&d.outputs.flags.length?'Flagged '+d.outputs.flags.join(', ')+'.':'All case checks passed.',
      input:()=>d.inputs?.question,source:()=>d.text,check:()=>d.detail,
      route:()=>d.outputs?.selected?'Selected the '+d.outputs.selected+' branch.':'',
      record:()=>d.outputs?.facts,context:()=>d.outputs?.evidence,parser:()=>d.outputs?.answer,
      stop:()=>d.outputs?.answer,prompt:()=>d.outputs,
      wait:()=>d.cursor?'The workflow paused here for a decision.':'This step waits for an event before it continues.'
    }
    const desc=this.mode!=='network'&&Object.hasOwn(summary,node.kind)?summary[node.kind]():''
    if(typeof desc==='string'&&desc)add(info,'p',desc,'description')
    const actions=add(info,'div',null,'actions')
    if(this.hasAttribute('interactive-trace')&&['tools','steps'].includes(this.mode)){
      const open=add(actions,'button','Inspect exchange')
      open.onclick=()=>{
        if(this.hasAttribute('expanded'))this.expand()
        this.dispatchEvent(new CustomEvent('inspect-call',{detail:{id:node.id}}))
      }
    }
    const focus=add(actions,'button',this.focused?'Show all':'Isolate neighbors')
    focus.disabled=!arcs.length&&!this.focused
    focus.setAttribute('aria-pressed',this.focused)
    focus.onclick=()=>{this.focused=!this.focused;this.refresh()}
    if(this.layout==='force'){
      const pin=add(actions,'button',this.pinned.has(node.id)?'Unpin':'Pin node')
      pin.insertAdjacentHTML('afterbegin',icon('pin'))
      pin.setAttribute('aria-pressed',this.pinned.has(node.id))
      pin.onclick=()=>{
        if(this.pinned.has(node.id)){this.pinned.delete(node.id);this.relax()}
        else this.pinned.add(node.id)
        this.highlight();this.inspect()
      }
    }
    for(const dir of ['in','out']){
      const rows=arcs.filter(a=>a.dir===dir)
      if(!rows.length)continue
      add(info,'h3',(dir==='in'?'Incoming':'Outgoing')+' · '+rows.length)
      const list=add(info,'div',null,'connections')
      for(const {to,edge} of rows){
        const related=this.byId.get(to)
        const b=add(list,'button')
        b.style.setProperty('--dot',colors[group(related,this.mode)])
        add(b,'span',related.label)
        if(edge.label)add(b,'small',edge.label)
        b.onclick=()=>this.choose(to,true)
      }
    }
    if(!arcs.length)add(info,'p','No connected nodes.')
    const details=add(info,'details')
    add(details,'summary','Node data')
    let raw
    details.ontoggle=()=>{
      if(!details.open||raw)return
      try{raw=add(details,'pre',JSON.stringify(node.detail,null,2))}
      catch{raw=add(details,'p','The record is too deeply nested to display.')}
    }
    info.scrollTop=0
  }
  closeSearch(){
    this.$('input').value=''
    this.$('#matches').hidden=true
  }
  search(){
    const key=this.$('input').value.trim().toLowerCase()
    const hits=this.$('#matches')
    hits.replaceChildren()
    if(!key){hits.hidden=true;return}
    const names=this.full.nodes.filter(n=>[n.label,n.id,n.kind].some(x=>x.toLowerCase().includes(key)))
    for(const n of names.slice(0,30)){
      const b=add(hits,'button',n.label)
      add(b,'small',n.kind)
      b.onclick=()=>{
        this.closeSearch()
        if(this.focused&&!this.items.has(n.id))this.focused=false
        if(!this.items.has(n.id))this.refresh()
        this.choose(n.id,true)
        this.items.get(n.id).el.focus({preventScroll:true})
      }
    }
    if(!names.length)add(hits,'p','No matching nodes.')
    if(names.length>30)add(hits,'p','Showing the first 30 results. Refine the search for more.')
    hits.hidden=false
  }
  save(){
    const out=svg('svg')
    const source=this.$('#scene')
    const prior=source.getAttribute('class')
    source.removeAttribute('class')
    const bounds=source.getBBox(),pad=24
    const box={x:bounds.x,y:bounds.y,w:bounds.width,h:bounds.height}
    const title=modes[this.mode]+' · '+layouts[this.layout]
    out.setAttribute('viewBox',[box.x-pad,box.y-pad,box.w+2*pad,box.h+2*pad].join(' '))
    out.setAttribute('width',Math.round(box.w+2*pad))
    out.setAttribute('height',Math.round(box.h+2*pad))
    out.setAttribute('role','img')
    const scene=source.cloneNode(true)
    if(prior)source.setAttribute('class',prior)
    scene.removeAttribute('transform')
    scene.querySelectorAll('[tabindex]').forEach(g=>{for(const a of ['tabindex','data-index','role','aria-pressed'])g.removeAttribute(a)})
    out.append(svg('title',{},title),this.$('defs').cloneNode(true),
      svg('rect',{x:box.x-pad,y:box.y-pad,width:box.w+2*pad,height:box.h+2*pad,fill:'#101c2c',rx:14}),scene)
    const text=new XMLSerializer().serializeToString(out)
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([text],{type:'image/svg+xml'}))
    a.download=this.mode+'-'+this.layout+'.svg'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),3000)
  }
  expand(){
    const wide=this.toggleAttribute('expanded')
    const b=this.$('#expand'),text=wide?'Exit expanded view':'Expand graph'
    b.title=text;b.setAttribute('aria-label',text)
    b.innerHTML=icon(wide?'shrink':'expand')
    b.focus({preventScroll:true})
  }
  listen(){
    const $=this.$
    const button=(key,handler)=>$(key).onclick=handler
    const changed=()=>this.dispatchEvent(new CustomEvent('graphchange'))
    $('#mode').onchange=e=>{
      try{this.load(this.run,e.target.value);changed()}
      catch(error){
        e.target.value=this.mode
        this.$('#info').replaceChildren()
        add(this.$('#info'),'p',error.message)
      }
    }
    this.all('[data-layout]').forEach(b=>b.onclick=()=>{
      if(b.dataset.layout===this.layout)return
      this.layout=b.dataset.layout
      this.arrange(true)
      this.inspect()
      changed()
    })
    button('#scale',()=>this.fit())
    button('#more',()=>this.magnify(1.25))
    button('#less',()=>this.magnify(.8))
    button('#reset',()=>{this.arrange(true);this.inspect()})
    button('#expand',()=>this.expand())
    button('#export',()=>this.save())
    button('#unfocus',()=>{this.focused=false;this.refresh()})
    $('input').oninput=()=>this.search()
    $('input').onfocus=()=>this.search()
    $('.search').onfocusout=e=>{if(!$('.search').contains(e.relatedTarget))$('#matches').hidden=true}
    $('.search').onkeydown=e=>{
      if(e.key==='Escape'){e.stopPropagation();this.closeSearch()}
      if(e.key==='Enter'&&e.target===$('input'))$('#matches button')?.click()
      if(e.key==='ArrowDown'){e.preventDefault();(e.target.nextElementSibling?.matches('button')?e.target.nextElementSibling:$('#matches button'))?.focus()}
      if(e.key==='ArrowUp'){e.preventDefault();(e.target.previousElementSibling||$('input')).focus()}
    }
    this.shadowRoot.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&this.hasAttribute('expanded'))this.expand()
      if(e.key==='Tab'&&this.hasAttribute('expanded')){
        const controls=this.all('button:not(:disabled),input,select:not(:disabled),[tabindex="0"],summary').filter(el=>el.getClientRects().length)
        const end=e.shiftKey?controls[0]:controls.at(-1)
        if(e.target===end){e.preventDefault();(e.shiftKey?controls.at(-1):controls[0]).focus()}
      }
    })
    const plot=this.plot
    plot.onkeydown=e=>{
      const delta={ArrowLeft:[42,0],ArrowRight:[-42,0],ArrowUp:[0,42],ArrowDown:[0,-42]}
      const n=e.target.closest('[data-index]')
      if(n&&['Enter',' '].includes(e.key)){
        this.choose(this.graph.nodes[+n.dataset.index].id)
      }else if(Object.hasOwn(delta,e.key)){
        const [x,y]=delta[e.key];this.panX+=x;this.panY+=y;this.transform()
      }else if(['=','+','-'].includes(e.key))this.magnify(e.key==='-'?.8:1.25)
      else if(e.key==='0')this.fit()
      else return
      e.preventDefault()
    }
    plot.addEventListener('wheel',e=>{
      if(!this.points)return
      e.preventDefault()
      const rect=plot.getBoundingClientRect()
      this.magnify(Math.exp(clamp(-e.deltaY*.0014,-.32,.32)),e.clientX-rect.left,e.clientY-rect.top)
    },{passive:false})
    const pinch=()=>{
      const [a,b]=this.touches.values(),r=plot.getBoundingClientRect()
      return {x:(a.clientX+b.clientX)/2-r.left,y:(a.clientY+b.clientY)/2-r.top,d:Math.max(1,Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY))}
    }
    plot.onpointerdown=e=>{
      if(e.button!==0||!this.points)return
      const handle=e.target.closest('[data-index]')
      this.stop()
      this.draw(this.points)
      plot.setPointerCapture(e.pointerId)
      this.touches.set(e.pointerId,e)
      if(this.touches.size>1){this.drag=null;this.pinch=pinch();return}
      const id=handle?this.graph.nodes[+handle.dataset.index].id:null
      this.drag={id,x:e.clientX,y:e.clientY,moved:false}
    }
    plot.onpointermove=e=>{
      if(!this.touches.has(e.pointerId))return
      this.touches.set(e.pointerId,e)
      if(this.touches.size>1){
        const next=pinch()
        this.panX+=next.x-this.pinch.x;this.panY+=next.y-this.pinch.y
        this.magnify(next.d/this.pinch.d,next.x,next.y)
        this.pinch=next
        return
      }
      const drag=this.drag
      if(!drag)return
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y
      if(!drag.moved&&Math.hypot(dx,dy)<3)return
      drag.x=e.clientX;drag.y=e.clientY;drag.moved=true
      if(drag.id!==null){
        const p=this.points.get(drag.id)
        p.x+=dx/this.zoom/this.sx;p.y+=dy/this.zoom/this.sy;p.vx=0;p.vy=0
        this.adjusted=true
        if(this.layout==='radial')this.drawRings()
        if(this.layout==='force')this.pinned.add(drag.id)
        this.draw(this.points)
        this.relax()
      }else{
        this.panX+=dx;this.panY+=dy;this.transform()
      }
    }
    plot.onlostpointercapture=plot.onpointerup=plot.onpointercancel=e=>{
      if(!this.touches.delete(e.pointerId))return
      const drag=this.drag
      this.drag=null
      if(drag&&drag.id!==null&&e.type!=='pointercancel'){
        this.choose(drag.id)
        if(drag.moved){this.placeLabels();this.relax()}
      }
    }
  }
}
customElements.define('graph-viewer',GraphViewer)
})()
