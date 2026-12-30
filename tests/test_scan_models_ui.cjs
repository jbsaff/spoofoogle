const {test}=require('node:test');
const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm'),path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../app/panel/app.js'),'utf8');
const card=source.slice(source.indexOf('function scanModelsCard('),source.indexOf('function devicesPage('));
const start=source.indexOf("$('#main').addEventListener('change',async e=>{\n const model=e.target.dataset?.scanModel");
const handler=source.slice(start,source.indexOf('\n});',start)+4);
function setup(models,api){
 const calls=[],context={state:{scan_models:models},scanModelBusy:false,scanBusy:false,savingSettings:false,stateEpoch:0,esc:String,uiT:s=>s,toast:text=>calls.push(['toast',text]),render:()=>calls.push(['render']),api:async(...args)=>{calls.push(['api',...args]);return api(...args);}};
 context.uiH=(strings,...values)=>strings.reduce((out,s,i)=>out+s+(values[i]??''),'');
 context.$=()=>({addEventListener:(name,run)=>{context.change=run;}});
 vm.createContext(context);vm.runInContext(card+handler,context);return {context,calls};
}
const models=[{model:'Google Home Mini',enabled:true},{model:'Google Home',enabled:false}];
test('each supported model has a checkbox with its saved state',()=>{
 const html=setup(models).context.scanModelsCard();
 assert.match(html,/data-scan-model="Google Home Mini" checked/);assert.match(html,/data-scan-model="Google Home"  >/);
 assert.equal(setup(undefined).context.scanModelsCard(),'');
});
test('a checkbox saves one model at once and unlocks the panel',async()=>{
 const saved=models.map(item=>({...item,enabled:true})),{context,calls}=setup(models,()=>({scan_models:saved}));
 await context.change({target:{dataset:{scanModel:'Google Home'},checked:true}});
 assert.equal(JSON.stringify(calls.find(call=>call[0]==='api')),JSON.stringify(['api','/api/speakers/models',{model:'Google Home',enabled:true}]));
 assert.deepEqual(context.state.scan_models,saved);assert.equal(vm.runInContext('scanModelBusy||savingSettings',context),false);
});
test('a rejected change is shown and the saved state is kept',async()=>{
 const {context,calls}=setup(models,()=>{throw Error('refused');});
 await context.change({target:{dataset:{scanModel:'Google Home Mini'},checked:false}});
 assert.deepEqual(context.state.scan_models,models);assert(calls.some(call=>call[1]==='refused'));assert.equal(calls.at(-1)[0],'render');
});
test('other fields are ignored',async()=>{const {context,calls}=setup(models);await context.change({target:{dataset:{},id:'speaker-scope'}});assert.equal(calls.length,0);});
