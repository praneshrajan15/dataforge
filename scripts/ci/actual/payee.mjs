// Disposable app only. Capture the user's choice before sync or repair.
import assert from 'node:assert/strict';
import { isDeepStrictEqual as equal } from 'node:util';
import { policies, projectPair } from './recover.mjs';

export async function payees(c) {
  return (await c.call('api/payees-get')).map(({id,name})=>({id,name}));
}

function lookup(list,id) {
  const matches=list.filter(p=>p.id===id);
  assert.equal(matches.length,1,'missing or ambiguous payee');
  return matches[0];
}

export async function capturePayee(a,b,rows,event) {
  const initial=await Promise.all([a,b].map(async(c,i)=>lookup(await payees(c),rows[i].payee)));
  const selected=(await payees(b)).find(p=>p.name==='Orchard Market');
  assert.ok(selected);
  event('before payee edit',{initial,selected});
  const page=b.page;
  await page.getByText('Checking',{exact:true}).first().click({timeout:12000});
  const row=page.getByTestId('transaction-table').getByTestId('row')
    .filter({hasText:'Weekend shop'}).first();
  const cell=row.getByTestId('payee');
  await cell.click({timeout:12000});
  const textbox=cell.getByRole('textbox');
  try {
    await textbox.fill(selected.name);
    await page.getByTestId(selected.name+'-payee-item').first().click({timeout:9000});
    // Decline the separate directory merge and future rename rule. The only
    // authority granted here is the assignment of this particular transaction.
    const decline=page.getByRole('button',{name:'Do nothing',exact:true});
    if(await decline.waitFor({timeout:3000}).then(()=>true,()=>false)) await decline.click();
    await page.getByTestId('account-balance').click({timeout:5000});
    await cell.filter({hasText:selected.name}).waitFor({timeout:9000});
  } catch(error) {
    console.log('Editor state',await page.getByTestId('transaction-table').innerText(),
      await page.getByRole('dialog').allInnerTexts(),(await b.txs()).find(t=>t.id===rows[1].id)?.payee);
    throw error;
  }
  const editor=(await cell.innerText()).trim();
  assert.equal(editor,selected.name);
  const updated=(await b.txs()).find(t=>t.id===rows[1].id);
  assert.equal(updated.payee,selected.id);
  assert.equal(updated.notes,'Weekend shop');
  const evidence={initial,selected,editor};
  event('payee evidence',evidence);
  return evidence;
}

export async function payeeTrial(state,arm) {
  const {a,b,account,observed,rows,purchase,origins,event,evidence}=state;
  const [left,right]=rows.map(t=>t.id);
  const snapshot={...projectPair(observed,account,purchase),origins};
  assert.deepEqual(observed.transactions,(await b.read()).transactions);
  const edited=observed.transactions.find(t=>t.id===right);
  assert.equal(edited.payee,evidence.selected.id);
  assert.equal(lookup(await payees(a),edited.payee).name,evidence.editor);
  const control=structuredClone(observed);
  control.transactions.find(t=>t.id===right).payee=evidence.initial[1].id;
  assert.deepEqual(projectPair(control,account,purchase),projectPair(observed,account,purchase));
  const legacy=policies(snapshot);
  event('legacy decisions',{input:snapshot,answers:legacy});
  for(const answer of Object.values(legacy)){
    assert.equal(answer.decision,'repair');
    assert.equal(answer.proposal.keep,left);
    assert.equal(answer.proposal.drop,right);
  }
  console.log('Both legacy policies drop the edited row. Same snapshot before and after payee change.');
  if(arm==='probe') return;
  assert.ok(['manual','legacy','ordinary','dataforge'].includes(arm));
  const book=async c=>(await payees(c)).sort((x,y)=>x.id.localeCompare(y.id));
  const checkpoint=async()=>{
    const [x,y,p,q]=await Promise.all([a.read(),b.read(),book(a),book(b)]);
    assert.deepEqual(x.transactions,y.transactions);
    assert.deepEqual(p,q);
    return {transactions:x.transactions,payees:p,accounts:x.accounts};
  };
  const start=await checkpoint();
  assert.deepEqual(start.transactions,observed.transactions);
  // The fixture created each split with the first parent's payee. Require
  // the same value at review, with no independent assignments or flags.
  const inherited={};
  for(const t of start.transactions.filter(t=>t.parent_id===left)){
    assert.ok(!t.reconciled && !t.schedule && !t.transfer_id);
    assert.equal(t.payee,evidence.initial[0].id);
    inherited[t.id]=lookup(start.payees,t.payee);
  }
  assert.equal(Object.keys(inherited).length,2);
  const input={
    ...snapshot,version:'actual_pair_v2',
    rows:snapshot.rows.map(row=>({
      ...row,...(row.id===right?{payee_choice:evidence.selected}:{inherited_payees:inherited}),
      local_payee:lookup(start.payees,start.transactions.find(t=>t.id===row.id).payee),
    })),
    origins:origins.map((origin,i)=>({...origin,initial_payee:evidence.initial[i]})),
  };
  const answers=policies(input);
  event('decisions',{input,answers});
  const sync=async()=>{for(const c of [a,b,a,b]) await c.call('sync');};
  async function record(label,c) {
    event(label,{transactions:(await c.read()).transactions,
      receiver:await c.txs(),payees:await book(c)});
  }
  await record('fresh',b);
  const execute=async()=>{
    if(arm==='manual'){
      // Informed operator: native Merge, then explicitly correct the two
      // inherited lines. Observe the unassisted merge before the second action.
      await a.call('transactions-merge',[{id:left},{id:right}]);
      await sync();
      await record(post?'native repeat':'native merge',b);
      const lines=(await checkpoint()).transactions.filter(t=>t.parent_id===right);
      assert.equal(lines.length,2);
      assert.ok(lines.every(t=>t.payee===evidence.initial[0].id && !t.reconciled && !t.schedule && !t.transfer_id));
      await a.call('transactions-batch-update',{
        updated:lines.map(t=>({id:t.id,payee:evidence.selected.id})),
      });
    }else{
      const answer=arm==='legacy'?legacy.dataforge:answers[arm];
      assert.equal(answer.decision,'repair');
      const p=answer.proposal;
      assert.equal(p.keep,left);
      assert.equal(p.drop,right);
      const patch={id:p.keep,notes:p.notes};
      if(arm!=='legacy'){
        assert.deepEqual(p.payee,lookup(start.payees,p.payee.id));
        patch.payee=p.payee.id;
      }
      const updates=[patch];
      if(arm!=='legacy'){
        assert.deepEqual(Object.keys(p.split_payees).sort(),Object.keys(inherited).sort());
        for(const [id,payee] of Object.entries(p.split_payees)){
          assert.equal(payee,p.payee.id);
          updates.push({id,payee});
        }
      }
      await a.call('transactions-batch-update',{updated:updates,deleted:[{id:p.drop}]});
    }
    await sync();
  };

  // A successful retry is a read, and reversal requires the exact recorded state.
  // Only these two writers are present until after reversal.
  let post=null;
  const apply=async()=>{
    const current=await checkpoint();
    if(post && equal(current,post)) return 'retry';
    if(!equal(current,start)) return 'stale';
    await execute();
    post=await checkpoint();
    return 'applied';
  };
  const restore=async()=>{
    if(!post || !equal(await checkpoint(),post)) return false;
    await a.call('undo');
    await sync();
    if(arm==='manual'){
      await a.call('undo');
      await sync();
    }
    assert.deepEqual(await checkpoint(),start);
    return true;
  };
  const intervene=async(id,operation,expected)=>{
    await b.call('transactions-batch-update',{updated:[{id,notes:'Later edit'}]});
    await sync();
    const before=await a.read();
    assert.equal(before.transactions.find(t=>t.id===id).notes,'Later edit');
    assert.equal(await operation(),expected);
    assert.deepEqual(await a.read(),before);
    await b.call('undo');
    await sync();
  };
  await intervene(right,apply,'stale');
  assert.equal(await apply(),'applied');
  await record('apply',b);
  const after=await a.read();
  assert.equal(await apply(),'retry');
  assert.deepEqual(await a.read(),after);
  const survivor=after.transactions.find(t=>!t.is_child && t.imported_id==='booked-1');
  await intervene(survivor.id,restore,false);
  assert.ok(await restore());
  await record('restored',b);
  event('guards',{stale:true,retry:true,conflict:true});
  assert.equal(await apply(),'applied');
  await record('reapply',a);

  await Promise.all([a.reload(),b.reload()]);
  const clients=[a,b,await state.client('C')];
  for(const c of clients) await record(c.name+' reopen',c);
  const result=await a.call('simplefin-batch-sync',{ids:[account]});
  assert.equal(result.length,1);
  assert.equal(result[0].res.errors.length,0);
  await sync();
  await clients[2].call('sync');
  for(const c of clients) await record(c.name+' replay',c);
  await a.page.getByText('Checking',{exact:true}).first().click({timeout:12000});
  const total=a.page.getByTestId('account-balance');
  const table=a.page.getByTestId('transaction-table');
  await table.getByText('Weekend shop',{exact:true}).first().waitFor({timeout:12000});
  event('account screen',{balance:await total.innerText(),rows:await table.innerText()});
}
