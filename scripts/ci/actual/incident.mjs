// Runs only in the disposable hosted build. No networked bank, uploaded data or live site.
import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { chromium } from '@playwright/test';
import { recover } from './recover.mjs';
import { scale } from './scale.mjs';
import { capturePayee, payees, payeeTrial } from './payee.mjs';

const {OUT, REVISION, GITHUB_SHA, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT} = process.env;
assert.equal(process.env.RUNNER_ENVIRONMENT, 'github-hosted');
const origin = 'http://127.0.0.1:5006';
// Keep the default and alternate December backends as separate observations.
const arm=process.env.PAYEE_ARM;
const storage=process.env.ACTUAL_STORAGE || (REVISION.startsWith('50f3cd0')?'opfs':'default');
const login = { password: randomUUID() };
const browser = await chromium.launch();
const trace = {
  ...(arm ? {arm} : {}),
  revision: REVISION, candidate: GITHUB_SHA, run: GITHUB_RUN_ID, attempt: GITHUB_RUN_ATTEMPT,
  browser: browser.version(), instance: randomUUID(), storage, order:process.env.SPLIT_ORDER, events: [],
};
const digest = x=>createHash('sha256').update(JSON.stringify(x)).digest('hex');
trace.head=digest({...trace});
const save = () => writeFileSync(OUT+'/incident.json', JSON.stringify(trace, null, 2));
const event = (name, fields={}) => {
  console.log(name);
  const record={name,...fields};
  trace.head=digest([trace.head,record]);
  trace.events.push(record);
  save();
};
async function waitFor(test, label, attempts=100) {
  for(let i=0;i<attempts;i++){
    const value = await test();
    if(value) return value;
    await sleep(200);
  }
  throw Error('No observation: '+label);
}
const date = new Date().toISOString().slice(0,10);
const purchase = {transactionId:'booked-1',booked:true,date,postedDate:date,
  sortOrder:1, payeeName:'Corner Store', notes:'',transactionAmount:{amount:'-30.00',currency:'USD'}};
let armed = false;
let feed=[purchase];
const arrivals = new Set();
let exchangeBlocked = false;
let file, account;

async function client(name) {
  const ctx = await browser.newContext({serviceWorkers:'block',viewport:{width:1250,height:840}});
  let remaining;
  ctx.on('response',response=>{
    const url=new URL(response.url());
    if(url.origin!==origin) return;
    const count=response.headers()['ratelimit-remaining'];
    if(count!==undefined) remaining=Number(count);
    if(response.status()===429) console.log(name,'HTTP 429',url.pathname);
    if(url.pathname.includes('indexeddb-main-thread-worker')){
      console.log(name,'IndexedDB worker',response.status(),'remaining',remaining);
    }
  });
  if(storage!=='default') await ctx.addInitScript(mode=>{
    localStorage.setItem('actual:storage-backend',mode);
  },storage);
  ctx.on('page',tab=>tab.on('pageerror',e=>console.log(name,'page error',e.message.slice(0,160))));
  let page = await ctx.newPage();
  await ctx.route('**/*', async route=>{
    const url = new URL(route.request().url());
    if(url.origin!==origin) return route.abort();
    if(url.pathname==='/sync/sync' && exchangeBlocked) {
      while(exchangeBlocked) await sleep(50);
    }
    if(url.pathname.startsWith('/simplefin/')){
      if(url.pathname!='/simplefin/transactions') return route.fulfill({json:{status:'ok',data:{configured:true}}});
      const batch = Array.isArray(route.request().postDataJSON().accountId);
      if(armed && !arrivals.has(name)){
        event('automatic download '+name);
        arrivals.add(name);
        while(arrivals.size<2 && armed) await sleep(25);
        exchangeBlocked=true;
      }
      const all = batch || armed ? feed : [];
      const response = {transactions:{all,booked:all,pending:[]},balances:[],startingBalance:all.length?7000:10000};
      return route.fulfill({json:{status:'ok',data:batch?{synthetic:response}:response}});
    }
    return route.continue();
  });
  const call = async (key,args) => {
    const result = await page.evaluate(([k,a])=>window.$send(k,a),[key,args]);
    if(result?.error) throw Error(key+' failed '+(result.error.reason || String(result.error)));
    return result;
  };
  await page.goto(origin);
  await page.waitForFunction(()=>window.$send!==undefined);
  await call('set-server-url',{url:origin});
  if(name==='A') await call('subscribe-bootstrap',login);
  await call('subscribe-sign-in',login);
  event('connected '+name);
  if(name==='A'){
    await call('create-budget',{budgetName:'Recovery fixture'});
    file=(await call('load-prefs')).cloudFileId;
    assert.ok(file,'expected a synchronized file');
    account=await call('account-create',{name:'Checking',balance:100});
    if(arm) await call('api/payee-create',{payee:{name:'Orchard Market'}});
    await call('simplefin-accounts-link',{upgradingId:account,externalAccount:{
      account_id:'synthetic',institution:'Fixture',orgId:'fixture',name:'Checking'}});
    await call('df-due',{id:account});
    await call('preferences/save',{id:'bank-sync-interval',value:'720'});
    await call('sync');
  } else {
    await call('download-budget',{cloudFileId:file});
  }
  const read = ()=>call('df-observe');
  const reload = async ()=>{
    // Start a new tab in the same storage profile. This also discards the old
    // worker's module cache, including failed dynamic imports during unload.
    // The pinned server counts static chunks against a shared 500/minute limit.
    // Playwright routing disables the ordinary HTTP cache. Pace the final
    // cold loads, never switch storage or fetch a replacement budget.
    if(!armed && storage==='default' && REVISION.startsWith('50f3cd0')){
      console.log('Before cold reopen',name,'remaining',remaining);
      await sleep(61000);
    }
    await page.close();
    page=await ctx.newPage();
    await page.goto(origin);
    await page.waitForFunction(()=>window.$send!==undefined);
    try {
      await waitFor(()=>read().then(s=>s.accounts?.length).catch(()=>false),'reopen '+name);
    } catch(error) {
      const body=await page.locator('body').innerText({timeout:2000}).catch(()=>'');
      console.log('Reopen screen',name,body.slice(0,400));
      throw error;
    }
  };
  const txs = ()=>call('api/transactions-get',{accountId:account});
  return {get page(){return page},call,read,reload,txs,name};
}
const candidates = rows=>rows.filter(t=>t.imported_id===purchase.transactionId && !t.is_child);
async function incident(){
  let a=await client('A');
  let b=await client('B');
  for(const c of [a,b]){
    const start=await c.read();
    event('starting '+c.name,{start});
    assert.equal(start.transactions.reduce((s,t)=>s+t.amount,0),10000);
  }
  armed=true;
  await Promise.all([a.reload(),b.reload()]);
  // v26.11 checks once a minute and may mount before the linked accounts are ready.
  await waitFor(()=>arrivals.size===2,'two automatic requests',475);
  const rows=await Promise.all([a,b].map(c=>waitFor(async()=>candidates(await c.txs())[0],'import '+c.name)));
  armed=false;
  assert.notEqual(rows[0].id,rows[1].id);
  if((rows[0].id<rows[1].id)!==(process.env.SPLIT_ORDER==='first')){
    [a,b]=[b,a];
    rows.reverse();
  }
  const initial = await Promise.all([a.read(),b.read()]);
  const origins = rows.map((t,i)=>{
    const link=initial[i].accounts.find(x=>x.id===account);
    assert.equal(link.account_id,'synthetic');
    assert.equal(t.amount,-3000);
    assert.equal(t.imported_id,purchase.transactionId);
    assert.equal(t.date,purchase.date);
    return {row:t.id,source:{account,connection:link.bank,provider_id:purchase.transactionId,
      amount:t.amount,date:purchase.date,currency:purchase.transactionAmount.currency,
      payee:purchase.payeeName,posted:purchase.booked},
      initial_notes:t.notes||null,initial_category:t.category||null};
  });
  event('distinct local identities',{rows,origins});
  const cats=(await a.call('api/categories-get',{})).filter(c=>!c.is_income&&!c.hidden);
  const categories=cats.slice(0,2);
  assert.equal(categories.length,2);
  const [left,right]=rows;
  const children=categories.map((c,i)=>({id:randomUUID(),account,date,amount:i?-1000:-2000,
    category:c.id,is_child:true,parent_id:left.id,payee:left.payee,cleared:true}));
  await a.call('transactions-batch-update',{updated:[{id:left.id,is_parent:true,category:null}],added:children});
  if(arm) event('inherited split payees',{parent:left.id,lines:children.map(
    ({id,payee})=>({id,payee}))});
  await b.call('transactions-batch-update',{updated:[{id:right.id,notes:'Weekend shop'}]});
  const evidence=arm ? await capturePayee(a,b,rows,event) : null;
  event('separate edits',{a:await a.txs(),b:await b.txs(),categories});
  exchangeBlocked=false;
  const order=process.env.SPLIT_ORDER==='first'?[a,b]:[b,a];
  for(const c of [...order,...order]) await c.call('sync');
  const observed=await a.read();
  event('merged budget',{observed,a:await a.txs(),b:await b.txs(),
    ...(arm ? {payees:await payees(a)} : {})});
  console.log('observed copies', candidates(await a.txs()).length);
  return {a,b,account,rows,categories,file,client,purchase,event,observed,origins,evidence};
}

async function memoControl({a,b,account}) {
  const second={...purchase,transactionId:'memo-2',payeeName:'Tea Shop',notes:'Provider memo',
    transactionAmount:{currency:'USD',amount:'-1.00'}};
  feed=[second];
  const row=async c=>(await c.txs()).find(t=>t.imported_id===second.transactionId);
  const download=async()=>{
    const result=await a.call('simplefin-batch-sync',{ids:[account]});
    assert.equal(result[0].res.errors.length,0);
    return row(a);
  };
  const fresh=await download();
  assert.equal(fresh.notes,second.notes);
  await a.call('transactions-batch-update',{updated:[{id:fresh.id,notes:null}]});
  assert.equal((await row(a)).notes,null);
  const replayed=await download();
  await a.call('sync');
  await b.call('sync');
  event('one writer cleared memo',{initial:fresh.notes,cleared:null,replayed:replayed.notes,
     sameRow:replayed.id===fresh.id,peer:(await row(b)).notes});
  // Stagger the second bank download until that client has received the first row.
  const secondResult=await b.call('simplefin-batch-sync',{ids:[account]});
  assert.equal(secondResult[0].res.errors.length,0);
  await b.call('sync');
  await a.call('sync');
  const matches=(await a.txs()).filter(t=>t.imported_id===second.transactionId);
  assert.deepEqual(matches.map(t=>t.id),[fresh.id]);
  event('staggered bank download',{row:fresh.id,remaining:matches.length});
  const before=await a.txs();
  const table=a.page.getByTestId('transaction-table');
  const item=table.getByTestId('row').filter({hasText:'Provider memo'}).first();
  await item.getByTestId('select').click({timeout:10000});
  await a.page.getByTestId('transactions-select-button').click({timeout:10000});
  await a.page.getByTestId('transactions-select-tooltip').getByRole('button',{name:/Duplicate/}).click({timeout:10000});
  const copy=await waitFor(async()=>(await a.txs()).find(t=>!before.some(p=>p.id===t.id)),'manual copy');
  assert.equal(copy.amount,fresh.amount);
  const audit=await a.read();
  event('intentional copy',{original:replayed,copy,history:audit.changes.filter(
    msg=>[copy.id,fresh.id].includes(msg.row))});
  await a.call('undo');
  await a.call('sync');
  await b.call('sync');
  assert.deepEqual(await a.txs(),before);
}
try{
  const state=await incident();
  if(arm) await payeeTrial(state,arm);
  else {
    await recover(state);
    if(REVISION.startsWith('dff3837')) await memoControl(state);
  }
  event('incident completed');
  console.log('Observation digest',trace.head);
  if(!arm && REVISION.startsWith('dff3837')) await scale(state,rows=>{feed=rows},paused=>{exchangeBlocked=paused});
}finally{
  armed=false;
  exchangeBlocked=false;
  await browser.close();
}
