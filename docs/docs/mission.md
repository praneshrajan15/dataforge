# Product mission

DataForge's sole mission is to advance autonomous tabular data repair to the
point where an operator can entrust it with a recurring repair from discovery
through recovery. The product constitution governs how the project pursues
that goal. [Product constitution](https://github.com/praneshrajan15/Dataforge/blob/main/PRODUCT.md)

Consider an invoice with a valid amount posted to the wrong account. A type
check can pass and the ledger can still balance. A repair needs evidence of
which account owns that invoice, permission to change the entry, and a read of
the corrected ledger in the report that uses it. If the account is ambiguous,
the useful outcome is to preserve the entry and tell the operator what evidence
would resolve it. This example illustrates the ambition. The release guides
describe the operations available today. [Safety](safety.md) · [Release](release.md)

For each product decision, identify the buyer and the repair they would still
pay someone to own if a model provider included the feature for free. Check
current primary sources, compare the strongest available alternatives under
matching conditions, and verify the result in the receiving workflow. A
technical result can establish what worked on that case. Evidence from a
buyer's own choice is needed to support a claim about demand.
[Product decision requirements](https://github.com/praneshrajan15/Dataforge/blob/main/PRODUCT.md#product-decisions)
