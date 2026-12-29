const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('core/templates/core/partials/garmin_f.js.html','utf8');
class Element {
  constructor(tag='div') {this.tag=tag;this.children=[];this.style={};this.listeners={};this.isConnected=true;this.value='';}
  appendChild(child){this.children.push(child);child.parentElement=this;return child;}
  insertBefore(child,before){this.children=this.children.filter(node=>node!==child);this.children.splice(this.children.indexOf(before),0,child);}
  replaceChildren(...children){this.children=children;}
  showModal(){this.open=true;}
  close(){this.open=false;this.listeners.close?.();}
  remove(){this.parentElement.children=this.parentElement.children.filter(child=>child!==this);}
  focus(){}
  setAttribute(){}
  addEventListener(event,fn){this.listeners[event]=fn;}
  get lastChild(){return this.children.at(-1);}
}
const tick = () => new Promise(resolve=>setImmediate(resolve));
function testBackdropDismissal(){
  const template = fs.readFileSync('core/templates/core/athlete_year_calendar.html','utf8');
  const handlers = template.slice(
    template.indexOf('  var watchPreviewPopup ='),
    template.indexOf('  document.addEventListener("keydown"', template.indexOf('  var watchPreviewPopup ='))
  );
  const popup = new Element();
  const input = popup.appendChild(new Element('input'));
  let closed = 0;
  vm.runInNewContext(handlers, {
    document: {getElementById: () => popup},
    hideSuggestInputPlaceholder: () => { closed++; },
  });
  popup.listeners.pointerdown.call(popup, {target: input, pointerType: 'mouse'});
  popup.listeners.click.call(popup, {target: popup});
  assert.strictEqual(closed, 0);
  popup.listeners.pointerdown.call(popup, {target: popup, pointerType: 'touch'});
  popup.listeners.click.call(popup, {target: popup});
  assert.strictEqual(closed, 1);
}
testBackdropDismissal();

async function main(){
  const nodes={}, calls=[], saved=[];
  let finish, autoSuggest=false, alternative=false, twoRuns=false, remembered;
  const boundaryStarts=['12:00:00','12:00:01','12:59:59','13:00:00'];
  const rechecks=[];
  const context={activeDate:'2026-11-14',activeEvaluationSlot:'',activeAthlete:42,watchPreviewSequence:0,
    window:{setTimeout(fn){rechecks.push(fn);}},
    document:{getElementById(id){return nodes[id] ||= new Element();},createElement(tag){return new Element(tag);}},
    FormData:class {constructor(){this.data={};}append(k,v){this.data[k]=v;}},
    getCookie(){return 'csrf';},
    useWatchTraining(...args){saved.push(args);},
    fetch(url,options){calls.push(options);return options.method==='POST'?new Promise(resolve=>{finish=data=>resolve({json:()=>Promise.resolve(data)});}):
      Promise.resolve({json:()=>Promise.resolve({ok:true,results:[
        {start:'2026-11-14T10:00:41+01:00',garmin_attributions:['Garmin Forerunner 965'],f_ai_allowed:true,parts:[{f_auto_suggest:autoSuggest&&!alternative&&!twoRuns,watch_loads:[{meters:1000,seconds:241}],f_checked_preview:remembered}]},
        ...(alternative?[{start:'16:00',garmin_attributions:['Garmin'],f_ai_allowed:true,parts:[
          {f_is_alternative:true,f_auto_suggest:true,alternative_label:'Elliptical',alternative_laps:[{seconds:300,end_hr:126}]}
        ]}]:[]),
        ...(twoRuns?[{start:'16:00',f_ai_allowed:true,parts:[{watch_loads:[{meters:400,seconds:100}]}]}]:[]),
        ...(context.activeEvaluationSlot?boundaryStarts.map(time=>({
          start:'2026-11-14T'+time+'+01:00',parts:[{watch_loads:[{meters:400,seconds:100}]}]
        })):[])
      ]})});}
  };
  vm.createContext(context);vm.runInContext(source,context);context.showGarminF();await tick();
  function all(node){return [node,...node.children.flatMap(all)];}
  const dom=all(nodes.suggestInputPlaceholderBody),texts=dom.filter(n=>n.tag==='textarea'), buttons=dom.filter(n=>n.tag==='button');
  assert.equal(texts.length,5,'Five fixed preview fields');
  assert(dom.some(n=>n.tag==='caption' && n.textContent==='Garmin Forerunner 965'));
  assert(dom.some(n=>n.tag==='table'),'Laps visible before AI');assert.equal(calls.length,1);
  assert(dom.some(n=>n.textContent==='Session 1 · 14-11-2026 · 10:00'));
  assert(!dom.some(n=>String(n.textContent).includes('Review the Model E suggestion')));
  const headers=dom.filter(n=>n.tag==='th');
  assert.deepEqual(headers.flatMap((cell,index)=>cell.style.borderLeft?[index+1]:[]),[1,4,6,9]);
  assert(headers[8].style.borderRight);
  texts[1].value='1000m z2';
  const ai=buttons.find(b=>b.textContent==='Match laps with AI'), use=buttons.find(b=>b.textContent==='Use AM');
  ai.onclick();
  assert.equal(calls.at(-1).body.data.zone_basis,'speed');
  finish({ok:true,message:'Linked',mapping:{main1:[[1]]},recovery:[],fields:{wu:'',main:'1000m z2',cd:''},watch_loads:[{seconds:241}],validation:'signed'});
  await tick();
  assert.equal(texts[1].value,'1000m z2','AI never replaces preview input');assert.equal(use.disabled,false);
  use.onclick();assert.equal(saved[0][2],1);assert.equal(saved[0][4],'F');assert.equal(saved[0][6],'signed');
  buttons.find(b=>b.textContent==='Use PM').onclick();assert.equal(saved[1][2],2);
  buttons.find(b=>b.textContent==='Add AM').onclick();assert.equal(saved.at(-1)[2],1);assert.equal(saved.at(-1)[5],true);
  texts[1].value='1000m z3';texts[1].listeners.input();assert.equal(use.disabled,true,'Editing invalidates signed assignment');
  assert.equal(dom.filter(n=>n.tag==='input')[1].value,'1','Editing a block retains suggested laps');
  ai.onclick();texts[1].value='1000m z4';texts[1].listeners.input();
  finish({ok:true,message:'stale',fields:{main:'1000m z3'},validation:'old'});await tick();
  assert.equal(use.disabled,true,'Late AI response cannot reinstate old assignment');assert.equal(texts[1].value,'1000m z4');
  const inputs=dom.filter(n=>n.tag==='input');
  inputs[1].value='1';inputs[1].listeners.input();
  texts[1].value='1000m z2';texts[1].listeners.input();
  assert.equal(inputs[1].value,'1','Editing a block preserves manually entered laps');
  inputs[5].value='2-3';inputs[5].listeners.input();
  ai.onclick();
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.mapping).main1,[[1]]);
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.recovery),[2,3]);
  finish({ok:false,message:'CD missing',mapping:{main1:[[1]]},recovery:[2,3,4]});await tick();
  assert.equal(inputs[1].value,'1');
  assert.equal(inputs[5].value,'2-3,4');
  const zoneSwitch=inputs.find(input=>input.type==='checkbox');
  zoneSwitch.checked=true;zoneSwitch.listeners.change();
  ai.onclick();
  assert.equal(calls.at(-1).body.data.zone_basis,'hr');
  finish({ok:false,message:'CD missing'});await tick();
  assert(source.includes('minmax(min(100%,170px),1fr)'),'Fields wrap on narrow screens');
  assert(source.includes('scroll.style.overflowX="auto"'),'Lap table scrolls within mobile dialog');
  autoSuggest=true;
  delete nodes.suggestInputPlaceholderBody;
  context.showGarminF();await tick();
  assert.equal(calls.at(-1).body.data.action,'suggest');
  finish({ok:true,message:'Checked',template:{main1:'1000m z2>z3',cd:'1518m'},fields:{main:'1000m z2>z3',cd:'1518m'},
    mapping:{main1:[[1]],cd:[[2]]},recovery:[],validation:'signed'});
  await tick();
  const suggestionDom=all(nodes.suggestInputPlaceholderBody);
  const suggestedMain=suggestionDom.filter(n=>n.tag==='textarea')[1];
  assert.equal(suggestedMain.value,'1000m z2>z3');
  assert.equal(suggestionDom.filter(n=>n.tag==='input')[1].value,'1');
  const suggestedUse=suggestionDom.find(n=>n.textContent==='Use AM');
  assert.equal(suggestedUse.disabled,false);
  suggestedUse.onclick();
  assert.equal(saved.at(-1)[0].main,'1000m z2>z3');
  const cooldown=suggestionDom.filter(n=>n.tag==='textarea')[4];
  cooldown.value='1500m';cooldown.listeners.input();
  assert.equal(suggestionDom.filter(n=>n.tag==='input')[4].value,'2');
  assert.equal(suggestionDom.filter(n=>n.tag==='input')[1].value,'1');
  suggestionDom.find(n=>n.textContent==='Check assigned laps').onclick();
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.mapping).cd,[[2]]);
  finish({ok:true,fields:{main:'1000m z2>z3',cd:'1500m'},watch_loads:[{zone:'2'}],
    mapping:{main1:[[1]]},recovery:[],validation:'distance-only'});
  await tick();
  suggestedUse.onclick();
  assert.equal(saved.at(-1)[0].cd,'1500m');
  assert(!all(nodes.suggestInputPlaceholder).some(n=>n.tag==='dialog'));
  suggestedMain.value='1000m z4';suggestedMain.listeners.input();
  suggestionDom.find(n=>n.textContent==='Match laps with AI').onclick();
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.mapping).main1,[[1]]);
  finish({ok:true,fields:{main:'1000m z4'},watch_loads:[{zone:'4',f_zone_overwritten:true}],
    mapping:{main1:[[1]]},recovery:[],validation:'manual-signature'});
  await tick();
  const popup=nodes.suggestInputPlaceholder;
  const beforeOverwrite=saved.length;
  suggestedUse.onclick();
  assert(all(popup).some(n=>n.textContent==='The counted zone differs from the measured zone. Continue?'));
  all(popup).find(n=>n.textContent==='No').onclick();
  assert.equal(saved.length,beforeOverwrite);
  assert.equal(suggestedMain.value,'1000m z4');
  assert.equal(popup.style.display,'flex');
  suggestedUse.onclick();
  all(popup).find(n=>n.textContent==='Yes').onclick();
  assert.equal(saved.length,beforeOverwrite+1);
  assert.equal(saved.at(-1)[0].main,'1000m z4');
  assert.equal(saved.at(-1)[6],'manual-signature');
  alternative=true;
  delete nodes.suggestInputPlaceholderBody;
  context.showGarminF();await tick();
  const altBox=nodes.suggestInputPlaceholderBody.children.find(n=>n.children[0]?.textContent==='Session 2 · 16:00');
  const altDom=all(altBox);
  assert(altDom.some(n=>n.tag==='caption' && n.textContent==='Garmin'));
  assert.equal(altDom.filter(n=>n.tag==='textarea').length,5);
  assert(altDom.some(n=>n.tag==='td' && n.textContent==='5:00.00'));
  assert(altDom.some(n=>n.tag==='td' && n.textContent==='126'));
  assert.equal(calls.at(-1).body.data.action,'suggest');
  assert.equal(calls.at(-1).body.data.start,'16:00');
  finish({ok:true,fields:{alt:"Elliptical 5' Z1 // Elliptical 8' Z3 // Elliptical 3' Z1"},watch_loads:[
    {segment:'ALT',alt_text:"Elliptical 5' Z1",alt_laps:[{lap:1,role:'Warm-up'}]},
    {segment:'ALT',alt_text:"Elliptical 8' Z3",alt_laps:[{lap:2,role:'Work'}]},
    {segment:'ALT',alt_text:"Elliptical 3' Z1",alt_laps:[{lap:2,role:'Cooldown'}]}
  ],validation:'signed-alt'});
  await tick();
  const altPreview=all(altBox);
  for(const label of ['WU','Main 1','Main 2','Main 3','CD','Source laps']){
    assert(altPreview.some(n=>n.textContent===label));
  }
  const useAlt=altDom.find(n=>n.textContent==='Use PM');
  assert.equal(useAlt.disabled,false);
  useAlt.onclick();
  assert.equal(saved.at(-1)[0].alt,"Elliptical 5' Z1 // Elliptical 8' Z3 // Elliptical 3' Z1");
  assert.equal(saved.at(-1)[2],2);
  assert.equal(saved.at(-1)[6],'signed-alt');
  altDom.find(n=>n.textContent==='Add PM').onclick();
  assert.equal(saved.at(-1)[2],2);assert.equal(saved.at(-1)[5],true);assert.equal(saved.at(-1)[6],'signed-alt');
  const altTexts=altPreview.filter(n=>n.tag==='textarea');
  altTexts[1].value="Elliptical 8'01\" Z3";
  altTexts[1].listeners.input();
  assert.equal(useAlt.disabled,true);
  alternative=false;twoRuns=true;
  delete nodes.suggestInputPlaceholderBody;
  context.showGarminF();await tick();
  const toolbar=nodes.suggestInputPlaceholderBody.children[0];
  const combine=all(toolbar).find(n=>n.textContent==='Combine');
  assert.equal(combine.disabled,true);
  const checkboxes=all(toolbar).filter(n=>n.type==='checkbox');
  assert.equal(checkboxes.length,2);
  const runs=nodes.suggestInputPlaceholderBody.children.filter(node=>all(node).some(n=>n.textContent==='Check assigned laps'));
  for(const [index, run] of runs.entries()){
    const fields=all(run).filter(n=>n.tag==='textarea');
    const key=index===0?'wu':'main1';
    const text=index===0?'1000m':'400m Z2';
    fields[index===0?0:1].value=text;
    all(run).find(n=>n.textContent==='Check assigned laps').onclick();
    finish({ok:true,fields:{[key]:text},mapping:{[key]:[[1]]},recovery:[],validation:'original'});
    await tick();
  }
  checkboxes.forEach(input=>{input.checked=true;input.listeners.change();});
  assert.equal(combine.disabled,false);
  combine.onclick();
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.sessions),['2026-11-14T10:00:41+01:00','16:00']);
  finish({ok:true,combine_token:'combined-token',results:[{
    start:'2026-11-14T10:00:41+01:00',f_combined_starts:['2026-11-14T10:00:41+01:00','16:00'],f_ai_allowed:true,
    parts:[{f_auto_suggest:true,watch_loads:[{meters:1000,seconds:241},{meters:400,seconds:100}]}]
  }]});await tick();
  assert.equal(calls.at(-1).body.data.combine_token,'combined-token');
  assert.equal(calls.at(-1).body.data.action,'manual');
  const combinedMapping=JSON.parse(calls.at(-1).body.data.mapping);
  assert.deepEqual(combinedMapping.wu,[[1]]);
  assert.deepEqual(combinedMapping.main1,[[2]]);
  assert(all(nodes.suggestInputPlaceholderBody).some(n=>n.textContent==='Combined training · Sessions 1, 2'));
  const combinedBox=nodes.suggestInputPlaceholderBody.children.find(n=>n.children[0]?.textContent==='Combined training · Sessions 1, 2');
  const combinedUse=all(combinedBox).find(n=>n.textContent==='Use AM');
  assert.equal(combinedUse.disabled,true);
  finish({ok:true,fields:{wu:'1000m',main:'400m Z2'},mapping:combinedMapping,recovery:[],validation:'rechecked'});
  await tick();
  assert.equal(combinedUse.disabled,false);
  const excludedAlternative=altPreview.find(n=>n.tag==='label' && n.textContent==='Excluded laps').children[0];
  excludedAlternative.value='4-5';
  excludedAlternative.listeners.input();
  altPreview.find(n=>n.textContent==='Check assigned laps').onclick();
  assert.equal(calls.at(-1).body.data.action,'check_alternative');
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.excluded),[4,5]);
  const edits=JSON.parse(calls.at(-1).body.data.blocks);
  assert.deepEqual(edits[1],{text:"Elliptical 8'01\" Z3",laps:[2],role:'Work'});
  finish({ok:false,message:'Check the edited duration'});await tick();
  assert.equal(altTexts[1].value,"Elliptical 8'01\" Z3");
  assert.equal(useAlt.disabled,true);
  alternative=true;twoRuns=false;
  delete nodes.suggestInputPlaceholderBody;
  context.showGarminF();await tick();
  const manyLaps=Array.from({length:81},(_,index)=>{
    const role=index===0?'Warm-up':index===80?'Cooldown':index%2?'Work':'Recovery';
    const text=role==='Work'?'45s Z3':role==='Recovery'?'15s Z3':"10'";
    return {alt_text:`Elliptical ${role} ${text}`,alt_laps:[{lap:index+1,role}]};
  });
  finish({ok:true,fields:{alt:manyLaps.map(load=>load.alt_text).join(' // ')},watch_loads:manyLaps});
  await tick();
  const compactBox=nodes.suggestInputPlaceholderBody.children.find(n=>n.children[0]?.textContent==='Session 2 · 16:00');
  const compactFields=all(compactBox).filter(n=>n.tag==='textarea');
  assert.equal(compactFields.length,5);
  assert.equal(compactFields[1].value,'39×(45s Z3 - 15s Z3) - 45s Z3');
  assert.equal(compactFields[4].value,"Elliptical Cooldown 10'");
  const compactDom=all(compactBox);
  const compactSources=compactDom.filter(n=>n.tag==='input');
  compactSources[1].value="";
  compactSources[1].listeners.input();
  compactDom.find(n=>n.textContent==='Check assigned laps').onclick();
  finish({ok:true,fields:{alt:"Elliptical checked"},watch_loads:[
    manyLaps[0],{alt_laps:manyLaps.slice(1).flatMap(load=>load.alt_laps)},manyLaps[80]
  ]});
  await tick();
  assert.equal(compactSources[1].value,"2-81");
  assert(compactDom.some(n=>n.tag==='td' && n.textContent==='WU'));
  assert(compactDom.some(n=>n.textContent?.startsWith('Laps matched.')));
  for(const [slot,expected] of [
    ['1',['10:00']],
    ['2',['16:00','12:00','12:59','13:00']],
  ]){
    context.activeEvaluationSlot=slot;
    delete nodes.suggestInputPlaceholderBody;
    context.showGarminF();await tick();
    const sessions=all(nodes.suggestInputPlaceholderBody)
      .filter(n=>n.tag==='strong' && n.textContent?.startsWith('Session '))
      .map(n=>n.textContent.split(' · ').at(-1));
    assert.deepEqual(sessions,expected);
  }
  alternative=false;twoRuns=false;autoSuggest=true;
  context.activeEvaluationSlot='1';
  const plan={wu:'',main1:'1000m Z2',main2:'',main3:'',cd:''};
  context.document.querySelector=()=>({dataset:{modelFPlan:JSON.stringify(plan)}});
  delete nodes.suggestInputPlaceholderBody;
  context.showGarminF();await tick();
  assert.equal(calls.at(-1).body.data.action,'match_plan');
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.template),plan);
  finish({ok:false,message:'Plan mismatch'});await tick();
  assert.equal(calls.at(-1).body.data.action,'suggest');
  finish({ok:false,message:'No suggestion'});await tick();
  delete nodes.suggestInputPlaceholderBody;
  context.showGarminF();await tick();
  const postCount=calls.length;
  finish({ok:true,template:{...plan,wu:'1000m'},mapping:{main1:[[1]],wu:[[2]]},
    recovery:[],fields:{main:plan.main1,wu:'1000m'},watch_loads:[]});await tick();
  assert.equal(all(nodes.suggestInputPlaceholderBody).filter(n=>n.tag==='textarea')[1].value,plan.main1);
  assert.equal(calls.length,postCount,'A successful plan match skips the Model E request');
  const planInputs=all(nodes.suggestInputPlaceholderBody).filter(n=>n.tag==='input');
  const planMain=all(nodes.suggestInputPlaceholderBody).filter(n=>n.tag==='textarea')[1];
  planMain.value='1000m Z';
  planMain.listeners.input();
  assert.equal(planInputs[1].value,'1');
  planMain.value='';
  planMain.listeners.input();
  assert.equal(planInputs[1].value,'');
  assert.equal(planInputs[6].value,'1');
  assert.equal(rechecks.length,1);
  rechecks.shift()();
  assert.equal(calls.at(-1).body.data.action,'manual');
  assert.deepEqual(JSON.parse(calls.at(-1).body.data.excluded),[1]);
  finish({ok:true,fields:{wu:'1000m'},watch_loads:[{zone:'1'}],mapping:{wu:[[2]]},recovery:[]});await tick();
  assert.equal(all(nodes.suggestInputPlaceholderBody).find(n=>n.textContent==='Use AM').disabled,false);
  const planDom=all(nodes.suggestInputPlaceholderBody);
  planDom.find(n=>n.tag==='button' && n.textContent==='AI').onclick();
  assert.equal(calls.at(-1).body.data.action,'suggest');
  finish({ok:false,message:'No suggestion'});await tick();
  planDom.find(n=>n.tag==='button' && n.textContent==='Plan').onclick();
  assert.equal(calls.at(-1).body.data.action,'match_plan');
  finish({ok:false,message:'No plan'});await tick();
  planDom.find(n=>n.tag==='button' && n.textContent==='Main').onclick();
  planDom.find(n=>n.tag==='button' && n.textContent==='Sprint').onclick();
  const expanded=all(nodes.suggestInputPlaceholderBody);
  assert.deepEqual(expanded.filter(n=>n.tag==='textarea').map(n=>n.parentElement.textContent),
                   ['WU','Sprint','Main 1','Main 2','Main 3','Main 4','CD']);
  expanded.find(n=>n.textContent==='Sprint' && n.tag==='label').children[0].value='5*80m';
  expanded.find(n=>n.textContent==='Main 4' && n.tag==='label').children[0].value='800m Z4';
  expanded.find(n=>n.textContent==='Check assigned laps').onclick();
  const submitted=JSON.parse(calls.at(-1).body.data.template);
  assert.equal(submitted.sprint,'5*80m');
  assert.equal(submitted.main4,'800m Z4');
  remembered={ok:true,template:{wu:'',main1:'1000m z2',main2:'',main3:'',cd:''},
    fields:{main:'1000m z2'},mapping:{main1:[[1]]},recovery:[],excluded:[],zone_basis:'hr',
    watch_loads:[{meters:1000,seconds:241}],validation:'remembered-token'};
  context.activeEvaluationSlot='';alternative=false;twoRuns=false;autoSuggest=true;
  delete nodes.suggestInputPlaceholderBody;
  const before=calls.length;
  context.showGarminF();await tick();
  const restored=all(nodes.suggestInputPlaceholderBody);
  assert.equal(calls.length,before+1,'Restoring a checked preview skips automatic analysis');
  assert(restored.some(n=>n.tag==='textarea' && n.value==='1000m z2'));
  assert(restored.some(n=>n.textContent==='Previous checked training restored.'));
  assert(restored.some(n=>n.textContent==='HR' && n.tag==='span'),'Restored HR switch displays HR');
  const restoredUse=restored.find(n=>n.tag==='button' && n.textContent==='Use AM');
  assert.equal(restoredUse.disabled,false);
  restoredUse.onclick();assert.equal(saved.at(-1)[6],'remembered-token');
  const restoredSwitch=restored.find(n=>n.tag==='input' && n.type==='checkbox');
  restoredSwitch.checked=false;restoredSwitch.listeners.change();
  assert.equal(calls.at(-1).body.data.action,'manual');
  assert.equal(calls.at(-1).body.data.zone_basis,'speed');
  assert.equal(calls.at(-1).body.data.rezone,'1');
  finish({ok:true,message:'Checked',template:{main1:'1000m Z1'},fields:{main:'1000m Z1'},mapping:{main1:[[1]]},recovery:[],validation:'speed-token'});
  await tick();
  assert(restored.some(n=>n.tag==='textarea' && n.value==='1000m Z1'),'Changing zone basis updates the measured Main');
  console.log('Garmin F UI checks passed');
}
main().catch(error=>{console.error(error);process.exitCode=1;});

async function testPendingClockUsesDiaryAthlete() {
  const template = fs.readFileSync('core/templates/core/athlete_year_calendar.html', 'utf8');
  const source = template.slice(template.indexOf('  async function showPendingWatchLaps('),
    template.indexOf('  function showStoredWatchMainReps(')).replace('{{ selected_athlete_id }}', '69');
  const nodes = {};
  const body = nodes.watchMainRepsBody = new Element();
  body.contains = node => body.children.includes(node);
  body.querySelector = () => null;
  let requested;
  const context = {
    document: {
      getElementById: id => nodes[id] ||= new Element(),
      createElement: tag => new Element(tag),
    },
    fetch: async url => {
      requested = url;
      return {ok:true, json:async () => ({ok:true, results:[]})};
    },
  };
  vm.runInNewContext(source, context);
  await context.showPendingWatchLaps({dataset:{date:'2026-12-18',recordedStarts:'2026-12-18T10:00:00+01:00'}});
  assert.equal(requested, '/integrations/garmin/type-f-ayc/?raw_laps=1&athlete=69&date=2026-12-18');
  assert.equal(body.children[0].textContent, 'No recorded laps are available.');
}
testPendingClockUsesDiaryAthlete().catch(error => {console.error(error);process.exitCode=1;});
