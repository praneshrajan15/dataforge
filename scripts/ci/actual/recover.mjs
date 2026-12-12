// Controlled fixture with two known idle writers. No general-purpose write interface.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { isDeepStrictEqual as equal } from 'node:util';
import { createHash } from 'node:crypto';

export function policies(snapshot) {
  return JSON.parse(execFileSync('python',['-m','scripts.ci.actual.policies'],{
    cwd:process.env.GITHUB_WORKSPACE,input:JSON.stringify(snapshot),encoding:'utf8'
  }));
}
const hash = x => createHash('sha256').update(JSON.stringify(x)).digest('hex');
const active = s => s.transactions.filter(t=>!t.is_child && t.imported_id==='booked-1');
const balance = s => s.transactions.filter(t=>!t.is_child).reduce((v,t)=>v+t.amount,0);
const note = r => r.notes || null;

export async function recover({a,b,account,rows,categories,file,client,purchase,event,observed,origins}) {
  const [left,right]=rows.map(t=>t.id);
  const sync = async () => { for(const c of [a,b,a,b]) await c.call('sync'); };
  const before=observed.transactions;
  const parts=before.filter(t=>t.parent_id===left);
  const classify = s => ({
    balance:balance(s), parents:active(s).length,
    note:active(s).some(t=>t.notes==='Weekend shop'),
    split:active(s).some(t=>categories.every((c,i)=>s.transactions.some(x=>
      x.parent_id===t.id && x.category===c.id && x.amount===(i?-1000:-2000)))),
  });
  const expected={balance:7000,parents:1,note:true,split:true};
  if(active(observed).length!==2) {
    event('native convergence',{result:classify(observed)});
    return;
  }
  assert.equal(balance(observed),4000);
  assert.equal(parts.length,2);
  const input=projectPair(observed,account,purchase);
  const historical=policies(input);
  event('retained fields',{input,historical});
  assert.equal(historical.dataforge.decision,'hold');
  const instrumented={...input,origins};
  const answers=policies(instrumented);
  event('with import records',{instrumented,answers});
  await compare({a,b,account,file,client,event,observed,answers,sync,classify,expected,left,right});
}

// Use the exact same v1 projection for the original case and the new control.
export function projectPair(observed,account,purchase) {
  const before=observed.transactions;
  const accountRow=observed.accounts.find(t=>t.id===account);
  assert.equal(accountRow.account_id,'synthetic');
  const source = t => {
    const raw=JSON.parse(t.raw_synced_data);
    assert.deepEqual(raw.transactionAmount,purchase.transactionAmount);
    assert.equal(raw.account,account);
    assert.equal(raw.transactionId,t.imported_id);
    assert.equal(t.account,account);
    assert.equal(String(t.date).replaceAll('-',''),raw.date.replaceAll('-',''));
    assert.equal(t.cleared==1,raw.booked);
    return {account:t.account,connection:accountRow.bank,provider_id:raw.transactionId,
      amount:-3000,date:raw.date,currency:raw.transactionAmount.currency,payee:raw.payeeName,
      posted:raw.booked};
  };
  const input={version:'actual_pair_v1',complete:true,rows:active(observed).map(t=>({
    id:t.id,source:source(t),amount:t.amount,notes:note(t),category:t.category||null,
    bank_data:!!t.raw_synced_data,protected:!!(t.reconciled||t.transfer_id||t.schedule),
    splits:before.filter(x=>x.parent_id===t.id).map(x=>({
      id:x.id,amount:x.amount,category:x.category,notes:note(x)
    }))
  }))};
  return input;
}

async function compare({a,b,account,file,client,event,observed,answers,sync,classify,expected,left,right}){
  const before=observed.transactions;
  const readPair=async()=>{
    const s=await a.read(), other=await b.read();
    assert.deepEqual(s.transactions,other.transactions);
    return s;
  };
  const mutate = async diff => a.call('transactions-batch-update',diff);
  const audit = async (arm,action,s,reader=b) => {
    event(arm+' '+action,{file,before:hash(before),actual:hash(s.transactions),outcome:classify(s),
      transactions:s.transactions,receiver:await reader.txs()});
  };
  const changeLog=async()=>hash((await readPair()).changes);
  const restore=async post=>{
    const state=await readPair();
    if(!equal(state.transactions,post.transactions)) return false;
    await a.call('undo');
    await sync();
    assert.deepEqual((await readPair()).transactions,before);
    return true;
  };
  await readPair();
  await a.call('transactions-merge',[{id:right},{id:left}]);
  await sync();
  const merged=await readPair();
  await audit('native','merge',merged);
  assert.ok(await restore(merged));
  for(const arm of ['ordinary','dataforge']){
    const answer=answers[arm];
    assert.equal(answer.decision,'repair');
    const p=answer.proposal;
    assert.equal(p.keep,left);
    assert.equal(p.drop,right);
    assert.equal(p.notes,'Weekend shop');
    const target=before.filter(t=>t.id!==p.drop).map(t=>t.id===p.keep?{...t,notes:p.notes}:t);
    const apply=async()=>{
      const s=await readPair();
      if(equal(s.transactions,target)) return 'retry';
      if(!equal(s.transactions,before)||!equal(s.accounts,observed.accounts)) return 'stale';
      await mutate({updated:[{id:p.keep,notes:p.notes}],deleted:[{id:p.drop}]});
      await sync();
      const post=await readPair();
      await audit(arm,'apply',post);
      assert.deepEqual(post.transactions,target);
      assert.deepEqual(classify(post),expected);
      return 'applied';
    };
    await b.call('transactions-batch-update',{updated:[{id:right,notes:'Later edit'}]});
    await sync();
    const stale=await changeLog();
    assert.equal(await apply(),'stale');
    assert.equal(await changeLog(),stale);
    await b.call('undo');
    await sync();
    assert.equal(await apply(),'applied');
    const post=await readPair();
    assert.equal(await apply(),'retry');
    assert.deepEqual((await readPair()).changes,post.changes);
    await b.call('transactions-batch-update',{updated:[{id:left,notes:'Later edit'}]});
    await sync();
    const conflict=await changeLog();
    assert.equal(await restore(post),false);
    assert.equal(await changeLog(),conflict);
    await b.call('undo');
    await sync();
    assert.ok(await restore(post));
    await audit(arm,'restored',await readPair());
    event(arm+' retry and conflicts verified',{stale,conflict,after:hash(post.changes)});
    if(arm==='dataforge') assert.equal(await apply(),'applied');
  }
  await Promise.all([a.reload(),b.reload()]);
  const third=await client('C');
  for(const c of [a,b,third]){
    const state=await c.read();
    await audit(c.name,'reopen',state,c);
    assert.deepEqual(classify(state),expected);
  }
  const result=await a.call('simplefin-batch-sync',{ids:[account]});
  assert.equal(result.length,1);
  assert.equal(result[0].res.errors.length,0);
  await sync();
  await third.call('sync');
  for(const c of [a,b,third]){
    const state=await c.read();
    await audit(c.name,'replay',state,c);
    assert.deepEqual(classify(state),expected);
  }
  await a.page.getByText('Checking',{exact:true}).first().click({timeout:12000});
  const total=a.page.getByTestId('account-balance');
  await total.waitFor({timeout:12000});
  const table=a.page.getByTestId('transaction-table');
  await table.getByText('Weekend shop',{exact:true}).first().waitFor({timeout:12000});
  event('account screen',{balance:await total.innerText(),rows:await table.innerText()});
}
