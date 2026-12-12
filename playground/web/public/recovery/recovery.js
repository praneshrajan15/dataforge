'use strict';
const $ = id => document.getElementById(id);
const money = n => new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(n/100);
function el(tag,text,cls=''){
  const node=document.createElement(tag);
  node.textContent=text;
  node.className=cls;
  return node;
}
let step='start', ticket=0, sample;
function selectView(technical) {
  $('engineer').setAttribute('aria-pressed',String(technical));
  $('budget').setAttribute('aria-pressed',String(!technical));
  $('technical').hidden=!technical;
  $('customer').hidden=technical;
}
function save(data,name) {
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const link=el('a','');
  link.href=url;
  link.download=name+'.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function payeeComparison(order){
  $('observed-order').textContent=(order==='first'?'Split':'Annotated')+' purchase has the smaller ID';
  const body=$('observed').tBodies[0];
  body.replaceChildren();
  const before='48996748531', after='48997528780';
  for(const [run,arm,title] of [
    [after,'legacy','Original v1'],
    [before,'native','Native Merge'],
    [before,'ordinary','Python · parent only'],
    [before,'dataforge','DataForge · parent only'],
    [after,'manual','Merge + line correction'],
    [after,'ordinary','Python · all lines'],
    [after,'dataforge','DataForge · all lines'],
  ]){
    const observation=payeeResults[run][arm+'-'+order+'-base'];
    const tr=body.insertRow();
    const label=el('th','');
    label.scope='row';
    const link=el('a',title);
    link.href='https://github.com/praneshrajan15/dataforge/actions/runs/'+run+'/job/'+observation.job;
    label.append(link);
    tr.append(label);
    for(const field of ['parent','lines','screen']){
      const value=observation[field];
      tr.append(el('td',value,value==='Corner Store'?'lost':''));
    }
  }
}
function compare(){
  const order=$('order').value;
  payeeComparison(order);
  const observed=receipts.base.grade;
  const table=$('comparison');
  table.replaceChildren();
  function line(name,p){
    const row=el('div','');
    row.append(el('b',name),el('span',p?money(p.balance):'Balance'),
      el('span',p?p.split?'Kept':'Lost':'Split',p&&!p.split?'lost':''),
      el('span',p?p.note?'Kept':'Lost':'Note',p&&!p.note?'lost':''));
    table.append(row);
  }
  line('Procedure');
  line('Upstream draft',receipts[order].grade.native_patch);
  line('Native Merge',observed.native_merge);
  line('Ordinary script',observed.ordinary);
  line('DataForge',observed.dataforge);
  const source=$('source');
  const link=el('a','Hosted browser observations');
  link.href='https://github.com/praneshrajan15/dataforge/actions/runs/'+receipts.base.run;
  source.replaceChildren(link,document.createTextNode(' · A script selected the two rows for native Merge. Both automated procedures used the additional import records. Only the final DataForge state was reopened and reimported. In a separate control, a deliberately cleared memo returned on the next import.'));
  const events=receipts.base.trace.events.map(e=>el('li',e.name+(e.outcome?' · '+money(e.outcome.balance):'')));
  $('events').replaceChildren(...events);
}
function draw(){
  const {input,result}=sample;
  const scenario=$('scenario').value;
  const payee=input.version==='actual_pair_v2';
  const conflict=scenario==='conflict', disputed=scenario==='payee_conflict';
  const renamed=scenario==='payee_rename';
  const unconfirmed=scenario==='payee_unconfirmed';
  const split=input.rows.find(row=>row.splits.length);
  const annotated=input.rows.find(row=>!row.splits.length);
  const bankName=annotated.source.payee;
  const localName=annotated.local_payee?.name;
  const held=result.decision==='hold', ready=step==='checked', applied=step==='applied';
  const rows=applied?[result.proposal]:input.rows;
  $('note-label').textContent=conflict?'Two different notes':annotated.notes;
  $('payee-label').textContent=disputed?'Two corrections':localName||'Outside v1 scope';
  $('balance').textContent=money(10000+rows.reduce((sum,t)=>sum+t.amount,0));
  $('phase').textContent=applied?'Projected after repair':step==='restored'?'Original state restored':'After synchronization';
  $('copies').textContent=applied?'One purchase':'Two entries';
  $('ledger').replaceChildren();
  for(const row of rows){
    const entry=el('div','','entry');
    const top=el('div','','line');
    const merchant=row.local_payee?.name||row.payee?.name||bankName;
    top.append(el('b',merchant),el('b',money(row.amount)));
    entry.append(top,el('div',[...row.splits.map(c=>c.category+' '+money(-c.amount)),row.notes].filter(Boolean).join(' · ')||'No classification or note'));
    if(merchant!==bankName)entry.append(el('div','Bank description · '+bankName));
    if(applied&&payee)entry.append(el('div','Payee on both split lines · '+merchant));
    $('ledger').append(entry);
  }
  $('scope').hidden=!payee;
  $('legacy').textContent=bankName+' on both rows';
  $('current').textContent=disputed?'Two different payees selected':renamed?'Name changed on the same ID':
    unconfirmed?'No record of a payee choice':scenario==='payee_line'?'General line history missing':'Editor recorded '+localName;
  const msg=$('verdict');
  msg.className=ready&&held?'hold':ready||applied?'ok':'';
  const changes=[
    conflict?'Split and add “For Sam”':disputed?'Split and select '+split.local_payee.name:'Split $20 and $10',
    (unconfirmed?'See '+localName+' and add':renamed?'Rename the payee and add':payee?'Select '+localName+' and add':'Add')+' “Weekend shop”'
  ];
  if($('edits').value==='note')changes.reverse();
  $('edit').textContent=changes[0];
  $('later').textContent=changes[1];
  if(step==='start'){
    msg.textContent='Two rows carry the same bank ID. '+changes.join(' → ')+'. The edits happened independently. Is it safe to remove a row?';
  }else if(step==='restored'){
    msg.textContent='The replay returns to the two entries as they appeared after sync.';
  }else if(applied){
    const preserved=payee?'both categories, the corrected payee and the note':'both categories and the note';
    msg.textContent='One $30 purchase remains with '+preserved+'. This is a replay. No budget was changed.';
  }else if(held){
    const why={
      unverified_split_payees:'The General line may have its own payee. Check its history before changing it.',
      conflicting_payees:'Each device selected a different payee. Confirm which one to keep.',
      ambiguous_payee_change:'The name changed on the original payee ID. Check the payee directory before merging.',
      unconfirmed_payee_choice:'The payee changed, but no editor record confirms the choice. Ask which payee you intended to keep.',
      conflicting_notes:'“For Sam” and “Weekend shop” disagree. Which note did you intend to keep?',
      unknown_origin:'An intentional copy can carry the same ID. Confirm how each row was created before removing one.'
    };
    msg.textContent='Hold both rows. '+(why[result.reason]||result.missing||'Review the evidence.');
  }else{
    msg.textContent=payee?
      'Both split lines inherited the old payee. Update the purchase and both lines, copy the note and remove the extra entry.':
      'Both import records agree. Preserve the split, copy the note and remove the extra entry.';
  }
  $('run').hidden=applied||(ready&&held);
  $('run').textContent=ready?'Preview the repair':'Check this repair';
  $('undo').hidden=!applied;
  $('decision').textContent=(held?'Hold':'Repair')+' · '+result.track+' · '+(payee?'v2':'v1');
  $('detail').textContent=result.missing||'One supported outcome under the recorded import assumptions. The CLI issues a proposal without write authority.';
  $('boundary').textContent=payee?
    'All five payee cases have identical v1 inputs. V2 checks the original identities, editor record and inheritance of each split line. The observation download covers the original split and note only.':
    'V1 checks the split and note. Its bank description cannot establish whether a local payee was changed. The snapshot is synthetic.';
  $('json').textContent=JSON.stringify({result,input},null,2);
  compare();
}
function reset(){
  ticket++;
  step='start';
  sample=examples[$('scenario').value][$('order').value];
  $('mode').textContent='Recorded engine example';
  $('run').disabled=false;
  draw();
}
$('run').onclick=async()=>{
  if(step==='checked'){
    step='applied';
    draw();
    return;
  }
  const current=++ticket;
  if(location.protocol!=='file:'){
    $('run').disabled=true;
    try{
      const query=new URLSearchParams({scenario:$('scenario').value,order:$('order').value});
      const r=await fetch('/api/duplicate-import?'+query,{signal:AbortSignal.timeout(7000)});
      if(!r.ok)throw Error('No live response');
      const result=await r.json();
      if(current!==ticket)return;
      if(result.snapshot_sha256!==sample.result.snapshot_sha256||result.version!==sample.result.version||
        result.decision!==sample.result.decision||result.reason!==sample.result.reason||
        JSON.stringify(result.proposal)!==JSON.stringify(sample.result.proposal)){
        $('mode').textContent='Engine disagreed · preview blocked';
        $('verdict').textContent='The live result differs from this example. Reset to try again.';
        $('run').hidden=true;
        return;
      }
      sample={input:sample.input,result};
      $('mode').textContent='Live Python decision · synthetic input';
    }catch{
      if(current!==ticket)return;
      $('mode').textContent='API unavailable · recorded example';
    }finally{
      if(current===ticket)$('run').disabled=false;
    }
  }
  step='checked';
  draw();
};
$('undo').onclick=()=>{step='restored';draw()};
$('reset').onclick=reset;
$('scenario').onchange=reset;
$('order').onchange=reset;
$('edits').onchange=reset;
$('engineer').onclick=()=>selectView(true);
$('budget').onclick=()=>selectView(false);
$('save').onclick=()=>save(sample.input,'snapshot');
$('getlog').onclick=()=>save(receipts,'actual-observations');
reset();
