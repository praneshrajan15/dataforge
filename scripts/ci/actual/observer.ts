// Test build only. Fixed read-only queries, no arbitrary SQL interface.
import * as dfDb from '#server/db';

// Set only the disposable account's due time, using the native sync path.
app.method('df-due', mutator(async ({id}) => {
  await dfDb.update('accounts', {id, last_sync: '0'});
}));

app.method('df-observe', async () => ({
  transactions: await dfDb.all('SELECT * FROM v_transactions ORDER BY id'),
  changes: await dfDb.all("SELECT timestamp,row,column,value FROM messages_crdt WHERE dataset='transactions' ORDER BY timestamp"),
  accounts: await dfDb.all('SELECT id,bank,account_id,last_sync FROM accounts WHERE tombstone=0'),
}));
