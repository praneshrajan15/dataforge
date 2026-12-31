# Synthetic standing reports

Status: draft / experimental (aligned with docs/operator/support.json)
Owner: unassigned (pending owner assignment)

Development command group for the offline qualification environment. Install
the standing extra on a disposable Linux runner with PostgreSQL and Calc.
The launcher provisions a Unix socket and a peer-authenticated database
per workspace. The production report commands retain their existing contracts.

| Command under `dataforge report autonomous` | Effect |
| --- | --- |
| `discover WORKSPACE` | Read available signed material and explain the proposed changes without activation. |
| `activate WORKSPACE` | Check and bind the issuer-signed certificate. Repeating the same certificate preserves spending. |
| `follow WORKSPACE` | Reconcile calendar periods on each simulated clock change. Restart the same command after interruption. |
| `follow WORKSPACE --once` | Perform one reconciliation pass through the same claims. |
| `status WORKSPACE` | List the business day, revision, recipient, due time, acceptance, observation and missing evidence. |
| `verify WORKSPACE` | Read historical bundles again through independent read-only transactions. Inspect gaps and outstanding holds separately. |

Each workspace has a signed grant and a read-only offline catalog. URL lookups
resolve to local content by hash. The database pins the owner key, clock and
revocation state. Input schemas are bounded to the supported monetary
projection, an approved account roster and an event ledger. Exact signatures
and agreed vocabulary are prerequisites for publication. An accepted result
binds the predecessor, input amounts, authority, expression and all reader
artifacts. PostgreSQL commits the complete recipient set atomically.
A separately owned audit table retains accepted editions across head changes.

This command is confined to the synthetic hosted installation. It cannot run
a real scheduler, fetch public documents, change a live workbook or qualify
desktop Excel. A missing distribution, unresolved identity, unknown rule or
unsupported feature requires review. A hold does not complete a delivery.
