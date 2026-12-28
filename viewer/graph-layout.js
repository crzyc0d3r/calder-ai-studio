// Deterministic graph geometry. World coordinates are independent of the canvas and camera.
;(function (root) {
  'use strict'
  const TAU = Math.PI * 2
  const anchors = new WeakMap()
  const point = (x=0,y=0) => ({x,y,vx:0,vy:0})
  const center = (index,count) => index-(count-1)/2
  const radius = n => n<2 ? 0 : 76/Math.sin(Math.PI/n)

  function topology(graph) {
    const vertices = new Map()
    graph.nodes.forEach((node,index) => {
      vertices.set(node.id,{...node,index,neighbors:new Set(),out:new Set(),incoming:0})
    })
    for (const edge of graph.edges) {
      const a=vertices.get(edge.source), b=vertices.get(edge.target)
      if (!a || !b || a===b || a.out.has(b)) continue
      a.neighbors.add(b)
      b.neighbors.add(a)
      a.out.add(b)
      b.incoming++
    }
    const parts=[]
    const visited=new Set()
    for (const v of vertices.values()) {
      if (visited.has(v)) continue
      const part=[v]
      visited.add(v)
      for (const a of part) for (const b of a.neighbors) {
        if (!visited.has(b)) {
          visited.add(b)
          part.push(b)
        }
      }
      parts.push(part.sort((a,b)=>a.index-b.index))
    }
    return parts
  }

  function ring(nodes,r,start=-Math.PI/2) {
    nodes.forEach((node,i)=>{
      const angle=start+i*TAU/nodes.length
      node.p=r ? point(r*Math.cos(angle),r*Math.sin(angle)) : point()
    })
  }

  function radial(part) {
    const hub=part.reduce((a,b)=>a.neighbors.size>=b.neighbors.size?a:b)
    let level=[hub], r=0
    const seen=new Set(level)
    while (level.length) {
      // Neighbors of the same parent land beside each other on the next ring.
      if (level[0]!==hub) r=Math.max(r+152,radius(level.length))
      let phase=-Math.PI/2
      if (level[0]!==hub && !level[0].neighbors.has(hub)) {
        // Rotate each new ring toward its parents so that an isolated tail
        // continues outward instead of cutting back through the middle.
        for (const v of level) {
          let x=0,y=0
          for (const w of v.neighbors) if (w.p) { x+=w.p.x; y+=w.p.y }
          v.angle=Math.atan2(y,x)
        }
        level.sort((a,b)=>a.angle-b.angle)
        phase=level.reduce((sum,v,i)=>sum+v.angle-i*TAU/level.length,0)/level.length
      }
      ring(level,r,phase)
      const next=[]
      for (const v of level) for (const w of v.neighbors) {
        if (seen.has(w)) continue
        next.push(w)
        seen.add(w)
      }
      level=next
    }
  }

  function layers(part) {
    // Longest forward path. If a cycle stalls the queue, release its most
    // connected vertex and treat arrows back to processed vertices as returns.
    const ready=part.filter(v=>!v.incoming)
    const columns=[]
    for (const v of part) v.level=0
    for (let i=0;i<part.length;i++) {
      if (!ready[i]) {
        let hub
        for (const v of part) {
          if (!v.done && (!hub || v.neighbors.size>hub.neighbors.size)) hub=v
        }
        ready.push(hub)
      }
      const v=ready[i]
      v.done=true
      ;(columns[v.level]??=[]).push(v)
      for (const next of v.out) {
        if (next.done) continue
        next.level=Math.max(next.level,v.level+1)
        if (!--next.incoming) ready.push(next)
      }
    }
    // Check nodes feed the policy step, so they belong next to the live
    // record instead of sharing the first column with the user question.
    const policy=part.find(v=>v.kind==='policy')
    if (policy && policy.level>1) {
      const checks=columns[0].filter(v=>v.kind==='check' && v.out.size===1 && v.out.has(policy))
      if (checks.length) {
        columns[0]=columns[0].filter(v=>!checks.includes(v))
        for (const v of checks) {
          v.level=policy.level-1
          columns[v.level].push(v)
        }
      }
    }
    // Barycentric sweeps align branch children with their parents.
    for (const column of columns) column.forEach((v,i)=>v.row=center(i,column.length))
    for (const step of [1,-1,1]) {
      for (const column of step===1?columns:columns.slice().reverse()) {
        for (const v of column) {
          let total=0,n=0
          for (const other of v.neighbors) {
            if ((v.level-other.level)*step>0) { total+=other.row; n++ }
          }
          v.weight=n?total/n:v.row
        }
        column.sort((a,b)=>Number(a.kind==='check')-Number(b.kind==='check') || a.weight-b.weight || a.row-b.row)
        column.forEach((v,i)=>{
          v.row=center(i,column.length)
          v.p=point(154*center(v.level,columns.length),102*v.row)
        })
      }
    }
    return columns.length
  }

  function guideTrace(part) {
    const stage=kind=>part.find(v=>v.kind===kind)
    if (!stage('input') || !stage('rank') || !stage('route') || !stage('policy')) return false
    const leaves=kind=>part.filter(v=>v.kind===kind)
    const filters=leaves('filter')
    const width=164+filters.length*98
    // Library search takes the upper path and live records take the lower.
    // Fan checks out below policy and put cited sources next to the answer.
    const marks={
      input:[-width-136,14], search:[-width,-100], rank:[0,-105],
      record:[-width-46,136], policy:[-42,130], route:[126,16],
      context:[264,-82], prompt:[393,4], model:[415,155],
      parser:stage('model')?[287,251]:[358,159], stop:[278,28]
    }
    for (const v of part) {
      if (Object.hasOwn(marks,v.kind)) v.p=point(...marks[v.kind])
    }
    filters.forEach((v,i)=>{
      const t=(i+1)/(filters.length+1)
      v.p=point(-width*(1-t),-105-(52+filters.length*31)*Math.sin(t*Math.PI))
    })
    const checks=leaves('check')
    checks.forEach((v,i)=>{
      const f=center(i,checks.length)
      v.p=point(-42+137*f,289-13*f*f)
    })
    const sources=leaves('source').sort((a,b)=>a.out.size-b.out.size)
    sources.forEach((v,i)=>{
      const offset=center(i,sources.length)
      const x=52+offset*138
      v.p=point(x,-264+12*offset*offset-(x<0?filters.length*38:0))
    })
    return true
  }

  function bounds(part) {
    let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity
    for (const {p} of part) {
      left=Math.min(left,p.x)
      top=Math.min(top,p.y)
      right=Math.max(right,p.x)
      bottom=Math.max(bottom,p.y)
    }
    return {left,top,w:right-left,h:bottom-top}
  }

  function place(part,dx,dy) {
    for (const {p} of part) { p.x+=dx; p.y+=dy }
  }

  function pack(parts) {
    if (parts.length===1) return
    const boxes=parts.map(bounds)
    const area=boxes.reduce((sum,b)=>sum+(b.w+186)*(b.h+132),0)
    const limit=Math.sqrt(1.6*area)
    let x=0,y=0,rowHeight=0
    parts.forEach((part,i)=>{
      const b=boxes[i]
      if (x && x+b.w+186>limit) {
        x=0; y+=rowHeight; rowHeight=0
      }
      place(part,x-b.left,y-b.top)
      x+=b.w+186
      rowHeight=Math.max(rowHeight,b.h+132)
    })
    const box=bounds(parts.flat())
    for (const part of parts) place(part,-box.w/2,-box.h/2)
  }

  // Use local buckets for larger graphs. No all-pairs matrix or dependency
  // on screen pixels, even when an operator drags a point out of bounds.
  function pairs(nodes,size,visit) {
    if (nodes.length<=64) {
      for (let i=0;i<nodes.length;i++) for(let j=0;j<i;j++) visit(nodes[i],nodes[j])
      return
    }
    const grid=new Map()
    for (const v of nodes) {
      const x=Math.floor(v.p.x/size), y=Math.floor(v.p.y/size)
      for (let ix=x-1;ix<=x+1;ix++) for(let iy=y-1;iy<=y+1;iy++) {
        const bucket=grid.get(ix+','+iy)
        if (bucket) for (const other of bucket) visit(v,other)
      }
      const key=x+','+y
      if (!grid.has(key)) grid.set(key,[])
      grid.get(key).push(v)
    }
  }

  function repel(a,b) {
    let dx=a.p.x-b.p.x,dy=a.p.y-b.p.y
    const square=dx*dx+dy*dy
    if (square>400*400) return
    if (!square) { dx=1; dy=.4 }
    const f=Math.min(18,54400/Math.max(1,square))/Math.sqrt(square||1)
    a.fx+=dx*f; a.fy+=dy*f
    b.fx-=dx*f; b.fy-=dy*f
  }

  function separate(a,b) {
    if (a.fixed && b.fixed) return
    const dx=a.p.x-b.p.x,dy=a.p.y-b.p.y
    const x=124-Math.abs(dx), y=86-Math.abs(dy)
    if (x<=0 || y<=0) return
    const horizontal=x/124<y/86
    const field=horizontal?'x':'y'
    const shift=(horizontal ? (dx<0?-x:x) : (dy<0?-y:y)) / (a.fixed||b.fixed?1:2)
    if (!a.fixed) a.p[field]+=shift
    if (!b.fixed) b.p[field]-=shift
  }

  function tick(graph,points,alpha=1,pinned=new Set()) {
    const heat=Math.min(1,Math.max(0,alpha))
    const targets=anchors.get(points)
    const nodes=[], index=new Map()
    for (const v of graph.nodes) {
      const p=points.get(v.id)
      if (!p) continue
      const hint=targets?.get(v.id)
      const a={p,x:p.x,y:p.y,fixed:pinned.has(v.id),
        fx:hint?(hint.x-p.x)*.047:-p.x*.004,
        fy:hint?(hint.y-p.y)*.047:-p.y*.006}
      nodes.push(a)
      index.set(v.id,a)
    }
    pairs(nodes,400,repel)
    for (const edge of graph.edges) {
      const a=index.get(edge.source),b=index.get(edge.target)
      if (!a || !b || a===b) continue
      const dx=b.x-a.x,dy=b.y-a.y
      // Horizontal springs are a little longer to make room for labels.
      const distance=Math.sqrt(.81*dx*dx+1.65*dy*dy)||1
      const scale=Math.min(14,.094*(distance-154))/distance
      a.fx+=dx*scale; a.fy+=dy*scale
      b.fx-=dx*scale; b.fy-=dy*scale
    }
    for (const a of nodes) {
      const p=a.p
      if (a.fixed) { p.vx=p.vy=0; continue }
      p.vx=((p.vx||0)+a.fx*heat)*.68
      p.vy=((p.vy||0)+a.fy*heat)*.68
      const speed=Math.hypot(p.vx,p.vy)
      if (speed>29) { p.vx*=29/speed; p.vy*=29/speed }
      p.x+=p.vx
      p.y+=p.vy
    }
    pairs(nodes,125,separate)
    let delta=0
    for (const a of nodes) delta=Math.max(delta,Math.hypot(a.x-a.p.x,a.y-a.p.y))
    return delta
  }

  function arrange(graph,mode='force') {
    const points=new Map()
    if (!graph.nodes.length) return points
    if (mode==='circle') {
      const nodes=graph.nodes.map(v=>({id:v.id}))
      ring(nodes,radius(nodes.length))
      for (const v of nodes) points.set(v.id,v.p)
      return points
    }
    const parts=topology(graph)
    for (const part of parts) {
      let trace=false
      if (mode==='radial') radial(part)
      else {
        const count=layers(part)
        trace=mode==='force' && guideTrace(part)
        if (mode==='force' && !trace) {
          if (part.length>=5 && (count<=3 || part.length>count*4)) {
            for (const v of part) delete v.p
            radial(part)
          } else if (count>12 && count===part.length) {
            // Fold a long single-file dependency chain into alternating rows.
            const columns=Math.ceil(Math.sqrt(count*1.12))
            for (const v of part) {
              const row=Math.floor(v.level/columns), col=v.level%columns
              v.p=point((row%2 ? columns-1-col : col)*156,row*156)
            }
          }
          else {
            // Bow long chains into a shallow arc to leave room for side branches.
            for (const v of part) {
              const t=v.level/Math.max(1,count-1)
              v.p.y-=Math.sin(t*Math.PI)*Math.min(300,count*28)
            }
          }
        }
      }
      if (mode==='force') {
        const bare=trace && !part.some(v=>v.kind==='check'||v.kind==='source')
        for (const v of part) {
          v.p.x=v.p.x*(bare ? .91 : 1.16)+Math.sin(v.index*2.4)*7
          v.p.y=v.p.y*(bare ? 1.48 : .87)+Math.cos(v.index*2.4)*7
        }
        const b=bounds(part)
        place(part,-b.left-b.w/2,-b.top-b.h/2)
      }
    }
    pack(parts)
    const byId=new Map()
    for (const part of parts) for (const v of part) byId.set(v.id,v.p)
    for (const v of graph.nodes) points.set(v.id,byId.get(v.id))
    if (mode==='force') {
      const target=new Map(Array.from(points,([id,p])=>[id,{x:p.x,y:p.y}]))
      anchors.set(points,target)
      const steps=points.size>250?14:68
      for (let i=0;i<steps;i++) tick(graph,points,1-i/steps)
      // Cool any residual momentum so the fitted camera starts at rest.
      for (const p of points.values()) p.vx=p.vy=0
    }
    return points
  }

  root.GraphLayout=Object.freeze({arrange,tick})
  if (typeof module!=='undefined' && module.exports) module.exports=root.GraphLayout
})(globalThis)
