# DataForge reporting engine

This development package runs only in the disposable synthetic reporting lab.
Build it from this directory with Python 3.11 or 3.12. Install the workbook
extra for XLSX. The lab supplies PostgreSQL, LibreOffice Calc, Python UNO,
signed fixtures and a separate local account for each service.

`reporting-engine activate /tmp/report-lab/demoengine` records one signed
mandate before publication. Use `follow` with the same workspace to reconcile
and process new editions. Use `--once` for a single pass. Read-only commands
include `discover`, `explain`, `impact`, `coverage`, `status` and `verify`.
The DataForge host exposes the same actions under `dataforge report autonomous`
when this package is installed.

The supported family uses two chronologically ordered dates, integral amounts
in units or hundredths, one effective date and a possible exemption. Reports
include ranges when permitted interpretations disagree. A range does not
authorize treating either endpoint as a settled amount. A complete reader
history may include such ranges and overdue observations.

See the rule discovery workflow for the isolated setup and independent reader
checks. The experiment does not accept live service endpoints or customer data.

## Closed invoice admission

The lab owner can sign an offline invoice mandate with
`"interpretation": "invoice-closed-v1"` and an empty glossary. This authorizes
per-key bounds and attests that the signed edition lists every applicable
control. A cutoff notice must say `The adjustment is effective from YYYY-MM-DD.`
An optional second notice says `Use the invoice date for this adjustment.`
or `The settlement date governs the adjustment.` An office closure in the
form `For reference only. Office closed on Sundays.` may name any weekday.
Each notice occupies a whole fragment. An unknown attachment, a qualification
or conflicting directives place the edition on hold. Missing documents that
the publisher never lists remain outside this guarantee.

At submission, recipient admission and verification, a separate checker tests
all supported bindings, scales and adjustment laws against signed inputs.
History must identify one physical binding. Missing event evidence keeps both
chronologies when history allows them, even if they give the same number today.
The smallest proof names the sorted `historical_keys` in addition to the
proposal's rules, citations, values and any distinguishing example and question.
The recipient rechecks dependencies under the publication lock.

Legacy mandates without the interpretation field retain the earlier synthetic
protocol. That path checks arithmetic for declared branches and may expose an
omitted interpretation before the external judge checks it. Unknown protocol
values fail closed. Neither protocol extends authority beyond the hosted lab.

## Service reports

In the isolated installation, `reporting-engine propose /tmp/report-lab/demoengine`
reads one JSON snapshot on standard input. The embedded command is
`dataforge report autonomous propose /tmp/report-lab/demoengine`. Both return
a request for evidence, a hold, or possible values and their joint proof.
The proposal has no write authority. The service workflow installs a separate
PostgreSQL registry and runs the recipient under a different account.

Each synthetic edition supplies a complete roster, possible predecessor links,
prior assessments, optional policy constraints and adjudicated examples.
The worker tests 54 combinations. The population may cover overlap, closing
membership or entry. A flagged episode may count unconditionally, be excluded
or require continuity. The permitted interruption is zero, two or 99 ticks.
Starts count distinct units or sites with a qualifying new episode.
Rates use integer basis points rounded down after counting distinct eligible
keys. A zero denominator yields null. The lab bounds each roster at six
units and three predecessors. One predecessor can continue into one unit and
each unit has at most one predecessor. Split ownership and missing coverage
outside this contract need new authority.

For each prior assessment, 1 means the result would change and 0 means it
would stand. Multiple possibilities leave the decision unresolved. A null
is undefined. No assessment executes an operational decision. Keep the
proof alongside the cells because combinations of cell values can be
impossible. The read-only `reporting_engine.review.explain` function takes
the pinned grant digest, signed mandate, final snapshot, proposed proof,
signed receipt and observer packet. It returns deadlines and zero-based
indexes into the retained worlds for each possible value. The detached
service replay also checks the complete calendar and original evidence reads.

The lab supervisor supplies the publication clock, restart schedule and
scoped transport. Worker processes see one current snapshot at a time.
The reported deadlines measure simulated time. The two service populations
and practice cases use a typed format with known roles. They do not establish
unrestricted interpretation of arbitrary business documents.

## Scoped reporting, version 2

Install the reporting wheel with the workbook extra in the disposable hosted
lab. The service uses PostgreSQL schema `003.sql` and an isolated observer.
The earlier protocols and schemas remain separate. No command here contacts
a live source.

| Standalone action | Input and output |
| --- | --- |
| `v2-discover` | Read one JSON line with `input` and installation `memory`. Return advisory query history and a proposal. |
| `v2-follow` | Process JSON lines supplied by the publication supervisor. Use `--once` for a single proposal. |
| `v2-rules` | Inspect the status, evidence and application of each edition in the hosted registry. |
| `v2-explain` | Include possible values, supporting world indexes and closest opposing examples. |
| `v2-changes` | Show each replacement, its predecessor and the changed outputs. |

Pass the lab directory after each action, for example
`reporting-engine v2-explain /tmp/report-lab/demoenginekeep`. The embedded
form is `dataforge report autonomous understand /tmp/report-lab/demoenginekeep explain`.
The three inspection commands require a peer with reader permissions. Only the
recipient can issue an edition. The broker and observer sign their own replies.
The supervisor controls activation, scheduling, retries and delivery of requests.

The owner specifies the recipients, issuers, periods, rights and evidence limits.
A publisher signs successive inventories, including the source files. The
registrar certifies the roster and indicates whether dispatch coverage is
complete. Missing roster coverage stops a report. With a partial dispatch
journal the engine retains all chronological one-to-one assignments compatible
with the register and answers. A split can create multiple openings but only
one successor can continue the original identity. Join paths span at most
three two-column bridges. Registers use the bounded field vocabulary in
`understanding.discover`. Use alphabetic identifiers, integer ticks, one calendar,
at most six units, three predecessors and six evidence offers. CSV integers
must have canonical decimal spelling. Linked formats must agree.

A policy or binding precedent declares a recipient, effective period, count
of distinct sites or units and a clause. The latest applicable effective date
wins. Simultaneous applicable authorities must agree. A withdrawal removes
a named instrument from future consideration while preserving its receipts.
A waiver for the same period requires case review. Bare correspondence and
archived queries cannot authorize effects.

`opened` means beginning at tick 1 through the closing tick, `present` means
operating on the closing tick, `ordinary` excludes flagged rows, and
`resumedN` permits up to N intervening ticks after the predecessor's last tick
for N from 0 to 31. Combine predicates with parentheses, `not`, `and` and
`or`, in decreasing precedence, within 64 tokens. For an instrument specifying
`decided by opening and presence`, the published ruling register constrains
all four Boolean cases. Further findings must name that instrument, come from
its issuer and specify the opening, presence and counted bits. A single
possible value is exact within this contract. Inspect the joint proof before
combining different cells.

A signed history can still omit a real-world fact. The service assumes honest
issuers, an exhaustive standing inventory and a trusted lab clock. The
controlled syntax, identifier conventions and explicit scope of the registers
are part of the contract. A hold requires investigation. An assessment is
informational and cannot execute or reverse a business decision.

### Evidence allocation and missing facts

The default v2 worker optimizes guaranteed prior assessments first, then
other guaranteed results, then evidence cost and reads. A synthetic owner
may sign the optional `objective` value `protected-v1` with a budget of two
and a decision deadline of two ticks. Only the owner grant can select this
scheduler in the hosted registry. A source attempting to supply an objective
is refused. All earlier report permissions, publication checks and evidence
caps still apply.

This option can spend evidence even when the extra answer is uncertain.
It preserves the named facts the default policy would settle in each possible
reply pattern. For each pattern, shortfall is the difference between the
largest attainable number of settled prior assessments with hindsight and
the number the strategy would settle. The planner minimizes the sorted
shortfalls, worst first, then the sorted costs and read counts. Duplicate
assignments with the same accessible answers do not get extra weight.
The supported boundary is six offers with positive integral costs and
delays. The scheduler plans from the original snapshot and follows the
observed prefix. The recipient validates the resulting feasible set.
Scheduling quality is a worker property and can be audited separately.

In `v2-explain`, `missing.proposed` lists one smallest set of complete
successor records and named findings sufficient to settle all open prior
assessments. A record must explicitly establish absence if there is no
successor. `indistinguishable` gives two zero-based world indexes where
answers would differ even if every listed reporting test gave a definitive
reply. `supplementary` proposes a fixed batch of at most one or two binary
questions. A `maximumBreak` question asks whether the unit has a predecessor
with at most that many intervening ticks. An opening and presence question
requires a binding ruling. `certain` lists the keys resolved in every reply
branch. `minimum` counts the fewest settled keys over all branches. These
proposals assume complete and accurate replies. They carry no authorization
to ask, apply or promote the hypothetical answers.

### Signed register discovery in the v2 offline lab

A synthetic installation can add `registers` to the owner's signed
`protected-v1` grant. The value maps the registrar and each governing
issuer to separate Ed25519 public keys. Every publication then needs a
`seals` entry per issuer. Each signs its identity, a closed inventory and
the digest of the page without seals. These pages bind the original
registers and historical case table as well as calendar instruments.
In all installations, a copied governing label in an exported paper
has advisory status only.

Each current directory entry describes a source's recipient, period,
underlying return digest, optional policy, provenance, validity window,
column names, coverage predicate and salted content commitment. In the
lab the broker's private vault holds JSON for the committed grids. One
acquisition costs one tick and one evidence unit. An unavailable optional
book consumes both and conveys no facts. An active book must remain
valid for the whole decision window. The broker refuses overlapping
primary scopes, secondary copies, unsealed coverage and unknown
authoritative layouts. The search supports up to four applicable books,
two of them optional, and 4,096 distinct full reply patterns.

* A date slice covers every unit whose first tick falls in the inclusive
  range. Missing links establish absence only inside the closed slice.
* A station book includes the entire covered roster and a departure
  journal. Each non-null reference must match exactly one departure
  folio. Record order carries no meaning.
* A finding partition covers one opening or closing flag under the named
  policy. Both combinations of the other flag must be present. The
  system cannot create a ruling.

The installed `v2-follow` worker plans over possible replies. It preserves
the keys available under the earlier protected strategy on each reply
pattern. It compares sorted counts of settled assessments, then all
settled facts, then costs and reads. These priorities describe worker
behavior. The recipient enforces rights, evidence and conclusion validity
separately. On publication and historical review it checks signed scope,
reconstructs acquired records and recomputes support. Inspect
`v2-explain` under the review role for `missing.registers` and
`missing.bindings`, along with the citation and edition chain. Corrections
create new editions. A withdrawal can reopen a prior assessment.

Trust is bounded to the owner-approved keys, a complete calendar,
truthful issuer attestations and the supported schemas. Signatures cannot
establish the truth of a dishonest register or discover a missing issuer.
The entry points are for synthetic, isolated hosted installations only.
