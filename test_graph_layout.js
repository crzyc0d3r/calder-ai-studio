// Run with node --test test_graph_layout.js
'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {arrange,tick} = require('./viewer/graph-layout.js')

const modes = ['force','layered','circle','radial']
const node = (id,kind=id) => ({id,label:id,kind})
const edge = (source,target) => ({source,target})
const gap = (a,b) => Math.hypot(a.x-b.x,a.y-b.y)

function trace(checks=4,sources=3,filters=0) {
  const ids=['input','search','rank','record','policy','route','context','prompt','parser']
  const nodes=ids.map(id=>node(id))
  const edges=[
    edge('input','search'),edge('input','record'),edge('record','policy'),edge('rank','route'),
    edge('policy','route'),edge('route','context'),edge('context','prompt'),edge('prompt','parser')
  ]
  let prior='search'
  for(let i=0;i<filters;i++) {
    const id='filter'+i
    nodes.push(node(id,'filter'))
    edges.push(edge(prior,id))
    prior=id
  }
  edges.push(edge(prior,'rank'))
  for(let i=0;i<sources;i++) {
    nodes.push(node('doc'+i,'source'))
    edges.push(edge('rank','doc'+i))
    if(!i) edges.push(edge('doc0','context'))
  }
  for(let i=0;i<checks;i++) {
    nodes.push(node('c'+i,'check'))
    edges.push(edge('c'+i,'policy'))
  }
  return {nodes,edges}
}

function checkSpacing(points) {
  const entries=[...points]
  for(let i=0;i<entries.length;i++) {
    const [id,p]=entries[i]
    assert.ok(['x','y','vx','vy'].every(k=>Number.isFinite(p[k])),id)
    for(let j=0;j<i;j++) {
      const [other,q]=entries[j]
      if (Math.abs(p.x-q.x)<120 && Math.abs(p.y-q.y)<82) {
        assert.fail('Labels too close for '+id+' and '+other)
      }
    }
  }
}

function crossings(graph,points) {
  const side=(a,b,c)=>(b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x)
  const segments=graph.edges.map(({source,target})=>[points.get(source),points.get(target)])
  let count=0
  for(let i=0;i<segments.length;i++) {
    const [a,b]=segments[i]
    for(let j=0;j<i;j++) {
      const [c,d]=segments[j]
      if (side(a,b,c)*side(a,b,d)<0 && side(c,d,a)*side(c,d,b)<0) count++
    }
  }
  return count
}

test('Empty and singleton inputs work in each layout and expose both APIs',()=>{
  assert.equal(globalThis.GraphLayout.arrange,arrange)
  assert.equal(globalThis.GraphLayout.tick,tick)
  for (const mode of modes) {
    const empty={nodes:[],edges:[]}
    const blank=arrange(empty,mode)
    assert.equal(blank.size,0)
    assert.equal(tick(empty,blank,1,new Set()),0)
    const single={nodes:[node('a')],edges:[edge('a','a')]}
    const points=arrange(single,mode)
    assert.deepEqual(points.get('a'),{x:0,y:0,vx:0,vy:0})
    assert.equal(tick(single,points,1,new Set()),0)
  }
})

test('All layouts are repeatable without mutating input nodes or edges',()=>{
  for (const mode of modes) {
    const graph=trace(6,3,2)
    const before=JSON.stringify(graph)
    const one=arrange(graph,mode), two=arrange(graph,mode)
    assert.deepEqual([...one.keys()],graph.nodes.map(n=>n.id))
    assert.deepEqual(one,two)
    checkSpacing(one)
    one.get('input').x+=123
    assert.notDeepEqual(one,two)
    assert.equal(JSON.stringify(graph),before)
  }
})

test('Circle chords and angular steps are uniform in source order',()=>{
  const graph=trace()
  const layout=arrange(graph,'circle')
  const points=[...layout.values()]
  const radius=Math.hypot(points[0].x,points[0].y)
  points.forEach((p,i)=>{
    const theta=i*2*Math.PI/points.length-Math.PI/2
    assert.ok(Math.abs(p.x-radius*Math.cos(theta))<1e-6)
    assert.ok(Math.abs(p.y-radius*Math.sin(theta))<1e-6)
  })
  checkSpacing(layout)
})

test('Radial layout uses undirected hops around the most connected vertex',()=>{
  const graph={
    nodes:['x','a','b','c','d','hub','y'].map(id=>node(id)),
    edges:[edge('x','a'),edge('hub','a'),edge('b','hub'),edge('hub','c'),edge('hub','d'),edge('y','x')]
  }
  const points=arrange(graph,'radial')
  const hub=points.get('hub')
  const dist=id=>gap(points.get(id),hub)
  assert.equal(hub.x,0)
  assert.equal(hub.y,0)
  for(const id of ['b','c','d']) assert.ok(Math.abs(dist(id)-dist('a'))<1e-6)
  assert.ok(dist('x')>dist('a') && dist('y')>dist('x'))
  checkSpacing(points)
})

test('Bidirectional workflow branches, self-loops and disconnected components remain separate',()=>{
  const choices=['Review','Confirm','Resolve','Done']
  const graph={
    nodes:['Read','Rules',...choices,'stray','a','b','c'].map(id=>node(id)),
    edges:[edge('Read','Rules'),...choices.flatMap(id=>[edge('Rules',id),edge(id,'Rules')]),
           edge('stray','stray'),edge('a','b'),edge('b','c'),edge('c','a')]
  }
  for (const mode of modes) checkSpacing(arrange(graph,mode))
  const points=arrange(graph,'layered')
  assert.ok(points.get('Read').x<points.get('Rules').x)
  for(const id of choices) assert.equal(points.get(id).x,points.get('Rules').x+154)
})

test('Typical trace separates the document and case lanes with minimal crossings',()=>{
  for (const graph of [trace(),trace(6,3,2),trace(0,0),trace(6,6,4)]) {
    const force=arrange(graph,'force')
    checkSpacing(force)
    const xs=[...force.values()].map(p=>p.x),ys=[...force.values()].map(p=>p.y)
    const ratio=(Math.max(...xs)-Math.min(...xs))/(Math.max(...ys)-Math.min(...ys))
    assert.ok(ratio>=1.2 && ratio<=2.2,'Unexpected trace aspect '+ratio)
    assert.ok(force.get('input').x<force.get('route').x)
    assert.ok(force.get('rank').y<force.get('policy').y)
    for (const n of graph.nodes.filter(n=>n.kind==='check')) assert.ok(force.get(n.id).y>force.get('policy').y)
    assert.ok(crossings(graph,force)<=1)
    const columns=arrange(graph,'layered')
    for(const {source,target} of graph.edges) assert.ok(columns.get(source).x<columns.get(target).x)
    assert.equal(crossings(graph,columns),0)
  }
})

test('A dragged pin stays fixed as the spring pulls its neighbor and displacement is measured',()=>{
  const graph={nodes:[node('a'),node('b')],edges:[edge('a','b')]}
  const points=arrange(graph,'force')
  const a=points.get('a'),b=points.get('b')
  a.x-=600
  const beforeA={...a},beforeB={...b}
  const delta=tick(graph,points,.9,new Set(['a']))
  assert.ok(delta>0)
  assert.deepEqual(a,beforeA)
  assert.ok(b.x<beforeB.x)
  assert.ok(b.vx<0)
  assert.equal(delta,gap(b,beforeB))
  assert.equal(tick(graph,points,1,new Set(['a','b'])),0)
  assert.equal(b.vx,0)
})

test('Coincident unconnected nodes separate without moving a pinned point',()=>{
  const graph={nodes:[node('a'),node('b')],edges:[]}
  const points=new Map(graph.nodes.map(v=>[v.id,{x:0,y:0,vx:0,vy:0}]))
  const displacement=tick(graph,points,1,new Set(['a']))
  assert.deepEqual(points.get('a'),{x:0,y:0,vx:0,vy:0})
  assert.ok(displacement>0)
  checkSpacing(points)
})

test('A thousand-node chain fits into rows and updates without recursion',()=>{
  const nodes=Array.from({length:1000},(_,i)=>node(String(i),'task'))
  const graph={nodes,edges:nodes.slice(1).map((n,i)=>edge(nodes[i].id,n.id))}
  const points=arrange(graph,'force')
  assert.equal(points.size,1000)
  checkSpacing(points)
  assert.ok(Number.isFinite(tick(graph,points,.8,new Set(['0','999']))))
})
