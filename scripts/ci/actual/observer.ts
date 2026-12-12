// Test build only. Fixed read-only queries, no arbitrary SQL interface.
import * as dfDb from '#server/db';

// Set only the disposable account's due time, using the native sync path.
const dfFixture = {
'df-due': mutator(async ({id}: {id:string}) => {
  await dfDb.update('accounts', {id, last_sync: '0'});
}),

'df-observe': async () => ({
  transactions: await dfDb.all('SELECT * FROM v_transactions ORDER BY id'),
  changes: await dfDb.all("SELECT timestamp,row,column,value FROM messages_crdt WHERE dataset='transactions' ORDER BY timestamp"),
  accounts: await dfDb.all('SELECT id,bank,account_id,last_sync FROM accounts WHERE tombstone=0'),
}),
};
Object.assign(app.handlers, dfFixture);
