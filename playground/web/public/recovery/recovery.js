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
function compare(){
  const order=$('order').value;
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
  const held=result.decision==='hold', ready=step==='checked', applied=step==='applied';
  const rows=applied?[result.proposal]:input.rows;
  $('balance').textContent=money(10000+rows.reduce((sum,t)=>sum+t.amount,0));
  $('phase').textContent=applied?'Projected after repair':step==='restored'?'Original state restored':'After synchronization';
  $('copies').textContent=applied?'One purchase':'Two entries';
  $('ledger').replaceChildren();
  for(const row of rows){
    const entry=el('div','','entry');
    const top=el('div','','line');
    top.append(el('b','Corner Store'),el('b',money(row.amount)));
    entry.append(top,el('div',[...row.splits.map(c=>c.category+' '+money(-c.amount)),row.notes].filter(Boolean).join(' · ')||'No classification or note'));
    $('ledger').append(entry);
  }
  const msg=$('verdict');
  msg.className=ready&&held?'hold':ready||applied?'ok':'';
  const conflict=$('scenario').value==='conflict';
  const changes=[conflict?'Split and add “For Sam”':'Split $20 and $10','Add “Weekend shop”'];
  if($('edits').value==='note')changes.reverse();
  $('edit').textContent=changes[0];
  $('later').textContent=changes[1];
  msg.textContent=step==='start'?'Two rows carry the same bank ID. '+changes.join(' → ')+'. The edits happened independently. Is it safe to remove a row?':
    step==='restored'?'Recovery returns the budget to its previous state, including the duplicate.':
    applied?'One $30 purchase remains with both categories and the note. This is a replay. No budget was changed.':
    held?conflict?'Hold both rows. “For Sam” and “Weekend shop” disagree. Which note did you intend to keep?':
    'Hold both rows. An intentional copy can carry the same ID. Confirm how each row was created before removing one.':
    'Both import records agree. Preserve the split, copy the note and remove the extra charge.';
  $('run').hidden=applied||(ready&&held);
  $('run').textContent=ready?'Preview the repair':'Check this repair';
  $('undo').hidden=!applied;
  $('decision').textContent=(held?'Hold':'Repair')+' · '+result.track;
  $('detail').textContent=result.missing||'One supported outcome under the recorded import assumptions. The CLI issues a proposal without write authority.';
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
      if(result.snapshot_sha256!==sample.result.snapshot_sha256||result.version!=='actual_decision_v1'||
        result.decision!==sample.result.decision||JSON.stringify(result.proposal)!==JSON.stringify(sample.result.proposal)){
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
