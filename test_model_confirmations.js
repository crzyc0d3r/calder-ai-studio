'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

const lan = {id:'lmstudio', provider:'LM Studio', label:'Lab', local:false, trusted_lan:true}
const external = {id:'other', provider:'External', label:'Cloud', local:false}
const local = {id:'local', provider:'Local', label:'Local', local:true}
const catalog = {profiles:[lan, external, local], profile_revision:'current'}

function browser(){
  const prompts = [], requests = []
  const context = vm.createContext({
    document:{getElementById:()=>null},
    confirm:message=>{prompts.push(message); return false},
    fetch:async(path,opts)=>{
      requests.push(JSON.parse(opts.body))
      return {ok:true, json:async()=>({status:'finished'})}
    }
  })
  context.window = context
  for(const name of ['models','targets']){
    vm.runInContext(fs.readFileSync(require.resolve('./viewer/'+name+'.js'),'utf8'),context)
  }
  return {models:context.CalderModels, targets:context.CalderTargets, prompts, requests}
}

test('only a server-approved LM Studio connection skips a network chat prompt',()=>{
  const {models} = browser()
  assert.equal(models.needsConfirmation(lan),false)
  assert.equal(models.needsConfirmation(local),false)
  for(const p of [external,{...lan,trusted_lan:undefined},{...lan,trusted_lan:'true'},
                  {...external,trusted_lan:true},{...lan,id:'custom'}]){
    assert.equal(models.needsConfirmation(p),true)
  }
  assert.equal(models.choices([lan],'project').chain,'')
})

test('chain, agent and graph runs still confirm external roles in mixed assignments',()=>{
  const {models,prompts} = browser()
  const studio = models.create(catalog.profiles)
  assert.equal(studio.authorize(models.chainSettings(lan.id)),true)
  assert.equal(studio.authorize({model:true,models:{writer:lan.id,reviewer:local.id}}),true)
  assert.equal(prompts.length,0)
  assert.equal(studio.authorize({model:true,models:{writer:lan.id,reviewer:external.id}}),false)
  assert.equal(prompts.length,1)
  assert.match(prompts[0],/External/)
  assert.doesNotMatch(prompts[0],/LM Studio/)
})

test('saved targets keep LAN transport authorization, revision checks and external prompts',async()=>{
  const {targets,prompts,requests} = browser()
  const saved = {id:'saved',profiles:[lan.id]}
  assert.equal(targets.confirmRun(saved,catalog),true)
  await targets.run('project',saved,catalog,'question')
  assert.equal(prompts.length,0)
  assert.equal(requests[0].allow_remote,true)
  assert.equal(requests[0].profile_revision,catalog.profile_revision)
  assert.equal(targets.confirmRun({profiles:[lan.id,external.id]},catalog),false)
  assert.match(prompts[0],/External/)
  assert.throws(()=>targets.confirmRun({profiles:['missing']},catalog),/no longer available/)
})
