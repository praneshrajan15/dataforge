// Additional hosted receiver stress test. No user edits, no general write interface.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {writeFileSync} from 'node:fs';

export async function scale({a,b,account,purchase},setFeed,pause) {
  const rows=[];
  const download=async c=>{
    const result=await c.call('simplefin-batch-sync',{ids:[account]});
    assert.equal(result[0].res.errors.length,0);
  };
  const drain=async()=>{for(const c of [a,b,a,b])await c.call('sync')};
  const run=process.env.GITHUB_RUN_ID;
  let offset=100;
  for(const n of [1,26,100,1000]){
    const start=performance.now();
    const prefix='scale-'+n+'-';
    const feed=Array.from({length:n},(_,i)=>({...purchase,transactionId:prefix+i,
      sortOrder:10000+i,transactionAmount:{amount:'-'+(offset+i)+'.00',currency:'USD'}}));
    const previous=await a.txs();
    const collect=async c=>(await c.txs()).filter(t=>t.imported_id?.startsWith(prefix));
    setFeed(feed);
    pause(true);
    let local;
    try{
      await Promise.all([a,b].map(download));
      local=await Promise.all([a,b].map(collect));
      assert.ok(local.every(t=>t.length===n));
    }finally{pause(false)}
    await drain();
    const imported=performance.now();
    const copies=await collect(a);
    assert.equal(copies.length,n*2);
    const connection=(await a.read()).accounts.find(x=>x.id===account).bank;
    const pairs=feed.map((payment,i)=>{
      const find=c=>c.find(t=>t.imported_id===payment.transactionId);
      const source={account,connection,provider_id:payment.transactionId,amount:-(offset+i)*100,
        date:purchase.date,currency:'USD',payee:purchase.payeeName,posted:true};
      const origins=local.map(c=>{const t=find(c);
        assert.equal(t.amount,source.amount);
        return {row:t.id,source,initial_notes:t.notes,initial_category:t.category};
      });
      const rows=copies.filter(t=>t.imported_id===source.provider_id).map(t=>{
        assert.equal(t.subtransactions.length,0);
        assert.equal(t.account,account);
        assert.equal(JSON.parse(t.raw_synced_data).transactionId,source.provider_id);
        return {id:t.id,source,amount:t.amount,category:t.category,notes:t.notes,splits:[],
          protected:!!(t.reconciled||t.schedule||t.transfer_id),bank_data:!!t.raw_synced_data};
      });
      assert.equal(rows.length,2);
      return {version:'actual_pair_v1',complete:true,rows,origins};
    });
    const decision=JSON.parse(execFileSync('python',['-m','scripts.ci.actual.policies','batch'],{
      cwd:process.env.GITHUB_WORKSPACE,input:JSON.stringify(pairs),maxBuffer:4000000,encoding:'utf8'
    }));
    const judged=performance.now();
    assert.equal(decision.length,n);
    assert.deepEqual(await collect(a),copies);
    const byId=x=>x.toSorted((u,v)=>u.id.localeCompare(v.id));
    assert.deepEqual(byId(await collect(b)),byId(copies));
    const deleted=decision.map((id,i)=>{
      assert.ok(pairs[i].rows.some(r=>r.id===id));
      return {id};
    });
    await a.call('transactions-batch-update',{deleted});
    await drain();
    const expected=byId(copies.filter(t=>!decision.includes(t.id)));
    assert.equal(expected.length,n);
    for(const c of [a,b]) assert.deepEqual(byId(await c.txs()),byId([...previous,...expected]));
    offset+=n;
    rows.push({size:n,import_ms:imported-start,prepare_and_decide_ms:judged-imported,
      apply_sync_read_ms:performance.now()-judged,matched:n,verified:n,
      driver_peak_kib:process.resourceUsage().maxRSS,sql_queries:null});
    console.log('Verified receiver scale',rows.at(-1));
    writeFileSync(process.env.OUT+'/scale.json',JSON.stringify({run,revision:process.env.REVISION,
      candidate:process.env.GITHUB_SHA,attempt:process.env.GITHUB_RUN_ATTEMPT,
      scenario:'unedited posted pairs, two controlled batch downloads',rows},null,2));
  }
}
