# Dispatch evidence v1

Status: experimental (aligned with docs/operator/support.json)
Owner: unassigned (pending owner assignment)

The data steward may delegate one field of one synthetic CSV to a named
reader. This experimental Python and CLI contract uses the candidate with
the standing extra on Ubuntu 24.04. See the [walkthrough](../docs/operator/README.md#dispatch-evidence-v1)
and its [executable example](../docs/operator/evidence.py). Other DataForge
commands do not accept these plans as authority.

## Authority and input boundary

Only the steward runs the receiver. It takes three absolute file paths in
order, the target CSV, a private grant, and a captured set of signed originals.
Keep these files, both adjacent state directories and the optional reply folder
under exclusive control. Cooperating writers must respect the CSV lock.
A person able to replace the grant or roll back the whole workspace can
substitute trust. A hostile filesystem or administrator is outside this model.

The steward supplies a JSON object with these fields.

| Field | Meaning |
| --- | --- |
| `v`, `reader`, `column` | Version 1, named consumer and the one repair objective. |
| `target`, `source_sha256` | The resolved absolute CSV path and lowercase SHA-256 of its exact bytes. |
| `root`, `edition` | Independently pinned Ed25519 public key in lowercase hex and current edition. |
| `as_of`, `expires` | Trusted synthetic decision tick and last authorized tick, inclusive. These integers do not read a live clock. |
| `limit`, optional `queries` | Maximum supplied pages including copies and replies, and maximum distinct offline requests. The request default is zero. |
| `effects` | An array of permitted operations. Use an empty array to withhold all edits. |
| `previous` | Null for an initial export. For a continuation supply the last active receipt's `txn_id` and `head` in an object. |

`fill` permits a blank to receive a value. `replace` permits a correction
of an original nonempty value. `amend` permits a later correction of a cell
changed by an active prior receipt. Removing a value additionally requires
`clear`. An amendment needs a later edition, the same reader and root,
a nondecreasing decision tick and an unchanged prior result. The steward
pins a fresh snapshot and the prior receipt for each new edition. A third
party's edit stops the continuation. The receiver does not monitor a live feed.

## Signed capture

The sources file contains `charter` and an array called `materials`.
Every envelope has `body` and `signature`. Use Ed25519 over the UTF-8
bytes of Python `json.dumps(body, sort_keys=True, separators=(",", ":"),
ensure_ascii=True, allow_nan=False)`. Use lowercase hex for signatures and
SHA-256 identities. Duplicate JSON keys are invalid. Material IDs are hashes
of those canonical body bytes.

The root signs the charter. Its body contains `reader`, `column`, `edition`,
`as_of`, `anchors`, `files` and `text`. The root certifies the protected
source values independently. For `anchors`, hash the canonical JSON array
of original CSV row objects in order, with string values and the objective
field omitted. `files` lists the unique IDs of every current primary document,
including history and notices. The root must certify complete and current
publication for this scope, including withdrawals. Missing primary material
stops assessment. The root must also warrant the accuracy of the protected
keys, unique current charter and the truth of any registration guarantees.
Signatures and counts cannot establish these business facts by themselves.

Charter text starts with the identity convention, followed by one line per
current delegation or register control. In this example replace the bracketed
placeholder with a public key.

```text
Identify records by id and date them by day.
[issuer] may issue history, notices, decisions through 12.
All appeals decisions must be registered here. Through 8 we recorded none.
```

The other powers are `readings` and `calibrations`. Only a direct delegation
is supported. Omit revoked parties from the new edition. Each control names
an exclusive channel, a recording cutoff and either `none` or comma-and-space
separated decision document IDs. The current IDs must match exactly across
the whole channel. A missing page, late cutoff or possible unregistered
alternative keeps dependent decisions open.

Each material body has `issuer`, `reader`, `column`, `edition`, `recorded`,
`name` and `text`. The recording tick must be at or before the decision tick.
The text supplies the role. Exact copies count once. A different signed
copy has its own identity. Reissue current originals at each edition.
Use integer ticks from 0 to 999999999. Names begin with an ASCII letter
followed by up to 63 letters, digits or underscores. Scope values are
one to 80 ASCII letters, digits, dots, underscores or hyphens. Only the
empty string is a blank. The reader is a CSV parser with no formula evaluation.

## Interpreting originals

Notice text has one sentence per line. Each rule applies from the starting
tick up to but excluding the end. Use `all` or equality tests joined by
` and `. The following are separate examples.

```text
From 1 until 9 for all, take bay from station unless appeals.
From 1 until 9 for tier=A and office=X, bay is optional unless elections.
From 1 until 9 for tier=B, leave bay blank.
From 1 until 9 for all, calculate amount in kg from gauge.
```

An `unless` clause lists one or more registers separated by ` or `. A single
applicable case decision supersedes the default after all listed registers
close. Multiple active decisions or governing rules conflict. Optional fields
require an election register. An absent election can confirm a blank. Clearing
an existing optional entry needs a positive decision. Unsupported wording may
hold a scoped case or stop the entire capture when scope cannot be parsed.

Other material uses CSV. The first two columns are `from,until`. Remaining
columns preceding the output are equality keys. Original, protected fields
and nonconflicting derived keys can participate in joins. The objective
cannot be its own premise.

| Source | Output and conditions |
| --- | --- |
| Dated roster | The last column supplies a derived key or the named objective. For the objective, the material name must match the notice. |
| Decision | Prepend a line such as `Decisions for appeals` followed by LF. Include the business key in the CSV conditions. End with the objective column. An empty decision value is explicit. |
| Instrument | End with `instrument,lot,unit,raw,rate`. Use the source named by the notice. |
| Calibration | End with `instrument,lot,unit,factor,uncertainty,tolerance,places`. Require one applicable record for the exact unit, lot and instrument. |

Measurements use raw times rate times factor. The two multipliers must be
positive. Use unsigned fixed decimals with at most twelve digits on either
side of the point. The calibration states absolute uncertainty and tolerance
in final units. Reject excessive uncertainty and any result that would need
rounding at the specified zero to six places.

## Decisions and limits

Every row yields `repair`, `preserve` or `hold`. Citations pair a document
ID with a one-based notice line or CSV record number, including the header
and excluding a decision caption. Compare the cited material, governing
scope and register membership with the originals. Holds retain the old value.
A second calculation follows the prerequisites backward and checks exact
arithmetic with decimal values. Both calculations share the parser, signature
verification and source controls. Neither interprets arbitrary prose or
executes queries in documents.

The receiver can request a missing page by ID from the sources path with
its suffix replaced by `.replies`. For example, `records.json` uses
`records.replies/ID.json`. The reply must be a signed material envelope.
The receiver chooses the smallest set covering the most complete requests
within budget. A reply can still be unavailable or inconclusive. Rechecks
reread the selected files. No requests leave the machine.

Use at most 512 target rows, 64 columns, 512 materials, 1,024 source
records, 16 derived levels and 12 distinct requested pages. The join limit
is 250,000 row and predicate combinations. Each input, result CSV and
canonical preview is bounded to 1 MiB. Use a dedicated installation for
up to 256 journal records. Reconcile and archive before reaching that bound.

An invocation rechecks the full plan before replacing the file. It records
the source identities, original decisions, exact edits and recovery bytes.
Preserve the independent grant, original captures and receipts. Undo
requires the saved head and the latest confirmed file. It restores the
preceding bytes and records the reversal. Where the write outcome is
uncertain, stop writers and follow the operator guide. Recovery never
reverses downstream business activity.

## Partial evidence under a version 2 grant

The investigation commands opt into a different inspection contract. The
version 1 commands still require the complete primary inventory. Use
`dataforge.evidence.inquiry` with absolute paths on the same experimental
edition and a dedicated, steward-controlled installation.

Keep all version 1 fields. Set `v` to 2 and add the following grant fields.

| Field | Meaning |
| --- | --- |
| `capture_sha256` | Digest of the exact initial sources file, including the charter. |
| `available` | Unique list of authorized page IDs in the signed catalog. |
| `budget` | Total charge allowed, from 0 through 12 synthetic ticks. |

The steward maintains a separate monotone integer in the grant path with
suffix replaced by `.clock`. The edition must remain authorized at this
tick through replacement. Each attempted request also consumes its price in
logical time and one query, even when no reply arrives. The latest possible
completion tick is `expires`. These are offline controls. The tool cannot
measure real source availability or enforce a wall clock across machines.

The signed charter adds a `catalog` mapping at most twelve body IDs to
objects with exactly three fields. `cost` is an integer from 1 to 12.
`firm` is a boolean service expectation used to order requests. `scope`
is an object of protected column names and required literal values.
The signer must provide **all governing notices up front**, certify a
complete primary inventory in `files` and bound every withheld primary
page by its scope. Each released record must include every equality in that
scope. Withheld register pages must appear in exactly one register control
and have empty scope. A withheld page cannot also be in the initial capture.

A missing primary blocks a decision unless at least one protected value
is present and contradicts its scope. An empty scope can affect every row.
A missing protected value cannot exclude a partition. All applicable
registers must still close. A signed but untruthful partition could hide a
contradiction. Use this path only when those issuer controls are trustworthy.

### Inquiries, reuse and verification

The planner looks ahead through alternative clauses and page failures,
then reconsiders after each answer. The small search allows eight relevant
pages, 24 groups, 32 joint alternatives and 12,000 visited states. Within
the joint limit, different rows can reveal different governing clauses
even when their prerequisites coincide. Beyond 32 joint alternatives,
the `balanced clauses` approximation splits the weight of each group
equally over its possible clauses. It still models page failures and
requires the primary before acting on contingent register needs. The
actual split can differ. A bounded set search handles larger problems
or an inconclusive forecast.

The planner revisits the forecast after each reply. Among rows with
the same remaining pages and clauses, some may already cite a newly
delivered primary. In that case the forecast gives a quarter of the
usual weight to peers without any such citation. The projection label
includes `with citation discount`. Missing citations need not signal a
problem, especially across unrelated partitions. This heuristic can
misdirect spending. Both forecasting modes use it. The `firm_sets` and
`mean_sets` scores can be fractional. Actual support depends on the
released records.

An inquiry needs at least one affordable path to a complete decision.
If the governing register is already determined, the planner can probe
it before the primary page. A failed probe may leave enough allowance
for another complete decision. Every applicable primary is still required
before the receiver can confirm a value.
The small search breaks coverage ties using projected charges over
the remaining requests. It gives equal weight to both availability
states of an uncertain page. The preferences can break further ties or
reorder an already selected group. The latest 96 observations from active predecessor
receipts supply local experience. An amendment removes the older affected
batch from that history. The learner tests conjunctions of up to three
boolean predicates, using capped observed decisions per charge. It keeps
at most four distinct patterns that beat their complements in both the
earlier two thirds and the last third, with at least two observations on
each side of both comparisons. These are associations. An unasked question
has unknown yield. Each investigation records the rules and the support
for any local preferences. While there are fewer than ten local observations,
an optional version 1 profile can supply structural tests. The profile
contains only a version and rules. It is a snapshot. Withdraw or regenerate
it after invalidation in the originating installation.

The steward reserves a charge in `.evidence-state/inquiries` before opening
a reply through an isolated Python subprocess. Keep the reservation, head,
originals, clock, grant and reply store private. The subprocess shares the
steward's filesystem permissions. Restrict file access independently if
running an untrusted participant. A sealed inquiry for a target, root and
edition replays its saved replies. Verification and apply never select new
questions or reread the reply store. An incomplete reservation, a changed
grant or conflicting state requires reconciliation. Deleting state or
rolling back the installation could reset an allowance. This protocol
assumes exclusive, durable custody and a cooperative local filesystem.

Repairs use the same two calculations, authority checks, writer, readback
and guarded undo as version 1. See the [partial evidence walkthrough](../docs/operator/README.md#investigate-partial-dispatch-evidence).

### Optional whole-chain forecasts

A version 2 investigation records how often the available evidence
supported a decision after an entire chain of prerequisites arrived.
Choose `--chains` on `collect` or `run` to use this feedback for planning.
The Python equivalent is `chain_rules=[]` for local use, or the rule list
from a version 2 profile. The default continues to use page preferences.
Both modes record observations. They cannot modify a sealed inquiry.

The starting point is a decision with a pending request. Describe the
possible proof before inspecting any replies. A confirmed repair or
positively established unchanged decision contributes one success. A
fully observed conflict can contribute one unsuccessful observation.
An unacquired prerequisite, failed applicable reply, unresolved register
or missing write permission leaves the outcome unobserved. A blocked
conditional join with no established channel needs all initially possible
branches covered before it can supply a negative observation. The
`search.chains` record gives verified and total counts per structure and
a separate censored count. Censored rows do not enter either count.

After a confirmed write the latest 16 eligible investigations are
available through the verified receipt chain. An edited cell supersedes
the earlier batch for learning. Undo retracts its batch. A preview, an
unconfirmed write or a batch with no changes supplies no local credit.
Each structural group has one vote per episode. Distinct scenarios in the
same episode stay together in the first two thirds or the remaining
third. Local learning needs at least three episodes. Above 128 distinct
structural classes the local fit stops and reports the limit.

A candidate rule combines up to three boolean tests. It must have support
in at least two earlier episodes. A matching group must yield at least
one eighth less on average than its complement on **both** time slices.
The rate uses fractions rounded to sixty-fourths. Fit on the earlier
part with one extra successful observation, round to eighths and clamp
to 1 through 7. Require lower squared prediction error on both slices
than assuming that every complete chain resolves its row. Pick the rule
with the highest smaller improvement, remove covered groups and repeat
up to four times. Ties favor shorter predicates, then more affirmative
tests of the notice type (optional, blank, lookup or measured), then
lexicographically larger conditions. The challenge slice helps select
the list and cannot independently validate it.

Use `dataforge investigate profile TARGET GRANT --chains` or
`profile(target, grant, whole=True)` to export the current local list.
The exact envelope has `version` 2 and `rules`. A rule has `when` and
`units`. The former is a conjunction of boolean entries selected from
`existing`, `optional`, `lookup`, `measured`, `blank`, `conditional`,
`primary`, `register`, `joint`, `long`, `shared`, `costly`, `uncertain`,
`multiple`, `narrow` and `linked`. The latter is the integer weight in
eighths. Keep target identities, timestamps, input documents, receipt
heads and literals out of the transfer. An export is an unsigned
snapshot. Validate provenance separately, withdraw invalidated copies
and consider even a small set of aggregate preferences sensitive.

In chain mode, apply the first matching local rule, then any retained
imported rules in order. Discard an imported rule if its observed
local squared error is at least as large as the undiscounted baseline
on the matching groups. The `search.chain_review` field records local
support, retired import positions and active rules. Unmatched rows
have weight eight. The search compares sums of weights on complete
sets of prerequisites. It keeps those starting estimates while it
recomputes actual dependencies after each reply. The usual page
preferences can still break ties. Projected `firm_eighths` and
`mean_eighths` are estimates. For the bounded set fallback inspect
`reachable_eighths`. None is a guarantee. A shifted source can make
past advice harmful. An unrequested path supplies no contrary evidence.

The verifier uses the same signed originals, charge ledger, grant and
effect checks regardless of these weights. It does not run a learner
during verification, replacement or recovery.

## Paired final requests

The experimental `investigate fit-pairs COMPARISONS` command fits at most
four preferences from up to 512 chronological synthetic comparisons. In
Python use `dataforge.evidence.forks.fit(samples)`. Each sample maps two
distinct roles to independently checked extra decisions over stopping
(integer 0 through 512). A null sample occupies a time slot with no vote.
Matching and the right to share the summaries are the steward's responsibility.

Fit on the first two thirds rounded down. Require two earlier observations,
a nonzero sum of paired differences and at least one later observation.
Every observed later difference for this pair must agree strictly with the
training direction. Take passing pairs in sorted role order. The later slice
selects rules and cannot serve as independent evidence of benefit.

The profile has exactly `version` 3 and `rules`. Each rule has only `prefer`
and `avoid` with different values from `measured`, `register`, `lookup`,
`linked` and `other`. Each unordered pair occurs at most once.
Collect and run accept `--pairs --profile FILE` separately from `--chains`.
For the Python functions `collect` and `process`, pass the list as
`pair_rules`. This is unsigned advice. It carries no proof or authority.

Compare the default next page with an alternative when only one query fits
or even the two cheapest remaining pages exceed the allowance. Require firm
pages at the same price. Classify rows with one outstanding page and no
further conditional dependencies. A register has its own role. On primary
pages a measured notice takes precedence, then an observed link or citation
to an earlier reply, then a lookup. Skip mixed roles and unlisted pages.
Halve the projected weight of rows needing the disfavored page class. Use the
first matching rule whose reranked search selects a preferred page. Otherwise
retain the default. The recorded baseline can already be the preferred page.

Inspect `search.pairs` for active rules and retired roles. A successful
preferred request with no gain and at least one observed outcome marks a
miss. An unavailable reply or entirely censored result gives no such signal.
A confirmed active batch carrying a miss suppresses that preferred role
across the full eligible receipt history, even after the shorter forecasting
window turns over. Undo or supersession removes its influence. This is a
conservative veto. A miss cannot establish what an unrequested alternative
would have delivered. Rechecking a sealed record never buys a second request.

## Experimental route forecasts

On an unused partial grant, `--routes` searches affordable evidence sets
again after each observed reply. It orders by estimated completed rows,
then downside, then estimated edits and cost within the bounded search.
An unread assignment can determine which register to buy. Conditional
branches are hypothetical. The search can group large populations, divide
mass among alternatives or fall back to bounded sets. It can miss an
opportunity or lose to the default. Only the signed originals, current
grant, verifier and actual reader determine what was achieved.

`investigate fit-routes` takes an ordered JSON array of at most 512
matched comparisons. Use null for a missing comparison. Each scored
object names two distinct roles from `conditional`, `election`, `lookup`
and `measured`. For each role give a five-integer array of additional
verified rows, exposed rows, additional repairs, final additional verified
rows and final additional repairs. Measure the same original obligations
against stopping, on independent paid copies with the same continuation.
For example, `[3,4,2,3,2]` describes three additional verified rows
among four exposed, including two repairs at both readings. Counts are
bounded by 512. Simple two-count arrays of verified and exposed rows are
also accepted for single-outcome exercises. Never mix formats. Only the
five-count mode checks agreement on both measures at both readings.

The first two thirds supply the estimate. The remaining third checks the
direction. A persistent deficit can yield a discount in eighths. A
version 4 profile contains only `version` and `rules`. Each role occurs
at most once, with keys `role` and `units` from 1 to 7. Use
`--routes --profile FILE` or pass the rules as `route_rules` in Python.
An empty list uses the experimental search without a practice discount.
Combine neither option with other profile versions. Advice never authorizes
inspection or a write. A sealed record replays without another purchase.

The latest 96 eligible events inform delivery, separately from the latest
16 eligible episodes of completed paths. Similar completed groups inform
verification and changes. Censored groups do not supply negative labels.
Check `search.routes` for the estimates and `search.steps` for actual
charges and the alternative without learning. Record a missed release
even if another question later succeeds.

## Standing enrollment

For trusted, exclusively controlled local workspaces only. The steward
can add one `stream` object to a version 2 grant. The example below uses
an illustrative absolute path on Ubuntu.

```json
{"policy":"/private/dispatch.json","business":"North","workflow":"Delivery",
 "revision":1,"event":"Week01","release":15}
```

The steward supplies the policy separately, beside a durable
`dispatch.receipts` initialized to `[]` exactly once. Use the original
unredirected paths. Replace the illustrative root with the authorized
issuer's trust pin. Protect both records, all snapshots, clocks and
journals against substitution, rollback, deletion or concurrent editing.

```json
{"business":"North","workflow":"Delivery","revision":1,
 "root":"<trusted root public key in hex>","reader":"Dispatch",
 "columns":["bay"],"learn":true,"inspect":true,"effects":["fill","replace"],
 "expires":120,"retain":32}
```

Business, workflow, revision, reader and root must agree. The field must
be allowed, the grant must expire by the ceiling, and every requested
effect must be within policy. The ordinary exact target, source, clock,
price, inspection and per-write checks still apply. Use an increasing
edition number and a unique event for each signed delivery. The steward
identifies duplicates. A different filename does not renew an event.
A new decision with its own budget needs its own event. The ledger holds
up to 256 reservations, including interrupted, held and reversed work.
A local lock coordinates cooperating clients only. Never replace the
ledger to recover allowance. Escalate unexpected state to the steward.

An observation is eligible only at or after its release tick, which cannot
precede the event's as-of tick. `retain` limits the lookback in reservations
from 0 to 256. Confirmed active edits can supply structural observations
to a subsequent grant in the same scope. A later edit overlapping any
edited field excludes the earlier batch as a whole. Undo removes that
receipt from learning without refunding inspection. Withdrawal of learning
disables reuse. Work collected with learning disabled cannot teach later
editions. Increment the scope revision to exclude older history permanently.
Changes to policy invalidate pending writes against the earlier policy.
Retain records for recovery even when they fall outside the learning window.
The profile export command refuses enrolled history. The trust boundary
includes the operator, local filesystem and broker. This feature does not
provide authentication of local policy files or secure erasure.
