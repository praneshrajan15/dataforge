// Disposable app only. Capture the user's choice before sync or repair.
import assert from 'node:assert/strict';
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
  await textbox.selectText();
  await textbox.pressSequentially(selected.name);
  await textbox.press('Tab');
  await page.keyboard.press('Escape');
  await cell.getByText(selected.name,{exact:true}).first().waitFor({timeout:12000});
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
  assert.equal(arm,'probe');
}
