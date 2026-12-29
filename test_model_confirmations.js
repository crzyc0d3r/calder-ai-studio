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
  const values = new Map()
  const context = vm.createContext({
    document:{getElementById:()=>null},
    sessionStorage:{getItem:key=>values.get(key),setItem:(key,value)=>values.set(key,value)},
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

test('only built-in LM Studio instance IDs can inherit an approved network connection',()=>{
  const {models}=browser()
  const id='lmstudio-0123456789abcdef'
  assert.equal(models.needsConfirmation({...lan,id}),false)
  assert.equal(models.needsConfirmation({...lan,id,trusted_lan:false}),true)
  for(const bad of ['lmstudio-','lmstudio-asdf','lmstudio-0123456789abcde','lmstudio-0123456789ABCDEF',id+'.other']){
    assert.equal(models.needsConfirmation({...lan,id:bad}),true)
  }
})

test('several local models require a primary or an explicit assignment and keep IDs on reorder',()=>{
  const {models}=browser()
  const a={...lan,id:'lmstudio-aaaaaaaaaaaaaaaa',model:'first',local:true}
  const b={...lan,id:'lmstudio-bbbbbbbbbbbbbbbb',model:'second',local:true}
  assert.equal(models.defaultLocal([a,b]),'')
  assert.equal(models.defaultLocal([external,a]),a.id)
  assert.equal(models.defaultLocal([a,b,{...external,primary:true}]),'')
  assert.equal(models.defaultLocal([a,{...b,primary:true}]),b.id)
  const studio=models.create([a,b],'account')
  studio.init('test')
  studio.save({coordinator:b.id,writer:a.id,reviewer:b.id,chain:a.id})
  const saved=models.choices([b,a],'test','account')
  assert.equal(saved.coordinator,b.id)
  assert.equal(saved.writer,a.id)
  assert.equal(saved.chain,a.id)
  assert.equal(models.choices([b,a],'another','account').chain,'')
  assert.equal(models.choices([b,{...a,model:'changed'}],'test','account').writer,'')
  assert.equal(models.choices([b,{...a,local:false}],'test','account').writer,'')
  assert.equal(models.choices([b],'test','account').writer,'')
})

test('saved choices follow an exact LM Studio instance when the primary alias changes',()=>{
  const {models}=browser()
  const one={...lan,model:'model-A'}
  const two={...lan,model:'model-B'}
  const a={...one,id:'lmstudio-aaaaaaaaaaaaaaaaaaaaaaaa'}
  const b={...two,id:'lmstudio-bbbbbbbbbbbbbbbbbbbbbbbb'}
  assert.deepEqual(models.distinctProfiles([one,{...a,primary:true},b]).map(p=>p.id),[a.id,b.id])
  assert.deepEqual(models.distinctProfiles([one]).map(p=>p.id),[one.id])
  const studio=models.create([one])
  studio.init('test')
  studio.save({writer:one.id,chain:one.id})
  assert.equal(models.choices([two,b,a],'test').writer,a.id)
  assert.equal(models.choices([b,a],'test').chain,a.id)
  assert.equal(models.choices([b,a],'test').coordinator,'')
  assert.equal(models.choices([two,b],'test').writer,'')
  assert.equal(models.choices([{...a,local:true}],'test').writer,'')
  assert.equal(models.choices([a,{...b,model:one.model}],'test').writer,'')
  assert.equal(models.savedProfile([{...one,instance_id:a.id}],a.id,a.model,a.local),one.id)
  assert.equal(models.savedProfile([{...one,instance_id:b.id}],a.id,a.model,a.local),'')
  assert.equal(models.savedProfile([one],external.id,a.model,a.local),'')
  assert.equal(models.savedProfile([{...a,id:'custom'}],one.id,one.model,one.local),'')
})

test('saved instance IDs resolve only to their exact remaining LM Studio model and retain remote checks',async()=>{
  const {models,targets,prompts,requests}=browser()
  const id='lmstudio-0123456789abcdef01234567'
  const saved={id:'one',kind:'designer',profiles:[id]}
  const singleton={...lan,instance_id:id,model:'writer'}
  const current={...catalog,profiles:[singleton]}
  const pinned={...lan,id,model:'writer'}
  assert.equal(models.resolveProfile([singleton,pinned],id),pinned)
  assert.equal(models.resolveProfile([singleton],id),singleton)
  assert.equal(models.resolveProfile([{...singleton,id:'other'}],id),undefined)
  assert.match(targets.summary(saved,current),/Remote .*LM Studio .*writer/)
  assert.equal(targets.confirmRun(saved,current),true)
  await targets.run('project',saved,current,'question')
  assert.equal(requests[0].allow_remote,true)
  assert.equal(prompts.length,0)
  const remote={...current,profiles:[{...singleton,trusted_lan:false}]}
  assert.equal(targets.confirmRun(saved,remote),false)
  assert.equal(models.create(remote.profiles).authorize({model:true,models:{writer:id}}),false)
  assert.equal(prompts.length,2)
  assert.throws(()=>targets.confirmRun({...saved,profiles:[id+'a']},current),/no longer available/)
})

test('profile choices distinguish model IDs and settings while escaping model text',()=>{
  const {models}=browser()
  const a={...local,model:'model <1>',policy:{reasoning_effort:'high',reasoning_tokens:2048,
    parallel_tools:'parallel',tool_choice:'required',writer_mode:'quote'}}
  const b={...a,id:'b',model:'model 2',policy:{...a.policy,reasoning_effort:'none',
    tool_choice:'auto',parallel_tools:'serial',writer_mode:'claims'}}
  const options=models.options([a,b],'b')
  assert.match(options,/model &lt;1&gt;/)
  assert.doesNotMatch(options,/model <1>/)
  assert.match(options,/value="b"[^>]+selected>/)
  assert.match(models.profileChoice(a),/Reasoning high .*2,048 tokens.*Parallel tools required.*Direct quotations/)
  assert.match(models.profileChoice(b),/model 2.*Reasoning off.*Serial tools.*Cited claims/)
  assert.doesNotMatch(models.profileChoice(b),/tokens/)
})

test('manual endpoint previews preserve gateways, trailing slashes and version parameters',()=>{
  const {models}=browser()
  const host='https://gateway.invalid/api'
  const query='?api-version=2026-02-11-preview'
  const exact=host+'/deploy/alt/chat/completions/'+query
  assert.equal(models.requestURL({base_url:host+'/'}),host+'/chat/completions')
  assert.equal(models.requestURL({base_url:host+'/'+query,url_mode:'base'}),host+'/chat/completions'+query)
  assert.equal(models.requestURL({base_url:host+'/chat/completions'}),host+'/chat/completions')
  assert.equal(models.requestURL({base_url:exact,url_mode:'exact'}),exact)
  assert.equal(models.requestURL({base_url:host+'/chat/',url_mode:'exact'}),host+'/chat/')
})

test('temporary keys remain bound to the same request URL and authentication header',()=>{
  const {models}=browser()
  const saved={url_mode:'exact',base_url:'https://gateway.invalid/v1/chat/completions',auth_header:'X-Test',auth_scheme:'raw'}
  assert.equal(models.sameAuth(saved,{...saved,model:'new-id'}),true)
  assert.equal(models.sameAuth(saved,{...saved,base_url:'https://gateway.invalid/v1',url_mode:'base'}),true)
  for(const change of [{auth_header:'X-Other'},{auth_scheme:'bearer'},{base_url:saved.base_url+'/'},
    {base_url:saved.base_url+'?v=2'},{base_url:'https://other.invalid/v1/chat/completions'}]){
    assert.equal(models.sameAuth(saved,{...saved,...change}),false)
  }
})

test('manual profiles expose tuning and model identity without leaking connection metadata into choices',()=>{
  const {models}=browser()
  const profile={id:'manual-abc',label:'Review',model:'account/test',provider:'Example',local:false,
    definition:{credential:'private-binding',base_url:'https://proxy.invalid/v1'},
    policy:{stream:false,temperature:0,top_p:0.85,top_k:0,reasoning_effort:'high',reasoning_tokens:2048,
      parallel_tools:'serial',tool_choice:'auto',writer_mode:'quote'}}
  const label=models.profileChoice(profile)
  assert.match(label,/Remote .*Example .*Review .*account\/test/)
  assert.match(label,/Reasoning high .*Temperature 0 .*Top p 0.85 .*Top k 0 .*Streaming off/)
  assert.doesNotMatch(models.options([profile],profile.id),/private-binding|proxy.invalid/)
  profile.policy={...profile.policy,stream:true,temperature:null,omit_temperature:true,top_p:null,top_k:null}
  assert.match(models.profileChoice(profile),/No temperature/)
  assert.doesNotMatch(models.profileChoice(profile),/Top p|Top k|Streaming off|null/)
})

test('manual model copies stay distinct, never inherit LAN approval, and removal clears only their assignments',()=>{
  const {models,prompts}=browser()
  const original={...lan,id:'manual-abc',model:'test'}
  const copy={...original,id:'manual-def',label:'Review copy'}
  const studio=models.create([original,copy])
  studio.init('work')
  assert.equal(studio.agent().model,false)
  studio.save({writer:original.id,reviewer:copy.id})
  assert.equal(studio.authorize(studio.agent()),false)
  assert.match(prompts.at(-1),/Review copy/)
  assert.equal(models.choices([copy,original],'work').writer,original.id)
  assert.equal(models.choices([copy],'work').writer,'')
  assert.equal(models.choices([copy],'work').reviewer,copy.id)
  assert.equal(models.choices([{...original,model:'replacement'},copy],'work').writer,'')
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
