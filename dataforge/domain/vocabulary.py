"""The ubiquitous language of DataForge, defined exactly once.

Every closed vocabulary the product reasons about lives here: how strong a claim is,
where a value came from, why something was held, how severe an issue is, and what a
verifier decided. Other modules re-export these names; nothing re-declares them.

Why this module exists
----------------------
The same six vocabularies were previously written out by hand in three to five
places -- the engine, the terminal humanizer, the HTTP contract, the browser, and the
design tokens -- with prose comments asserting they were "kept in sync". They were
not. Three drifts shipped:

1. ``entity_consensus`` was missing from the browser's untrusted-provenance set, so
   ``strengthOf()`` reported an untrusted value as ``proven`` in the one function
   every trust surface routes through.
2. ``REVIEW_REASON_COPY`` carried 12 of 13 reasons, so one held fix rendered as a raw
   machine token.
3. ``dataforge/certificate.py`` carried a three-member untrusted set against the
   engine's four -- in the artifact a third party reads to decide whether to trust a
   write. That one said "proven" about a value nothing had proven.

A constant in two places is a constant that will disagree. The product's claim is
truthfulness, so a vocabulary drift here is not a style problem; it is the failure
mode itself.

Two design rules
----------------
**This module is a leaf.** It imports nothing but the standard library -- no pydantic,
no engine, no rich. That purity is load-bearing: it lets the dependency-free
certificate verifier import the real vocabulary instead of copying it, and it keeps
this file readable as the source text a second implementation is written from.

**Trust decisions read the TRUSTED set, never the untrusted one.** Testing membership
of a known-bad list fails open: any value nobody thought of is treated as safe. Every
predicate here is written against the allowlist, so an unrecognised provenance is
untrusted by construction. That is the difference between a vocabulary and a guess.
"""

from __future__ import annotations

from typing import Final, Literal

__all__ = [
    "ALL_PROVENANCE",
    "CALIBRATED_PROVENANCE",
    "CONSTRAINT_CHECKABLE_DETECTORS",
    "DISCRIMINATING_COLUMN_TYPES",
    "ENCODABLE_COLUMN_TYPES",
    "ENCODABLE_FLOAT_TYPES",
    "ENCODABLE_INT_TYPES",
    "ENCODABLE_STR_TYPES",
    # Added to __all__ 2026-09-16, and the omission is worth naming. This constant is imported by
    # `dataforge/domain/premise.py`, asserted by two tests, and now published in SPEC section 6.4.2 --
    # public by every measure except this list. Because `generate_domain_vocabulary.py` derives its
    # population from `__all__`, a constant absent from here escapes the projection-coverage gate
    # entirely, so the browser could silently lack half the authority rule with no gate objecting.
    # That is a population-derivation hole in a gate, and it is the reason this line exists.
    "ENFORCEABLE_CONSTRAINT_KINDS",
    "INDEPENDENT_VERIFICATION_HUMAN",
    "NEXT_ACTIONS",
    "NEXT_ACTION_HUMAN",
    "NON_DISCRIMINATING_COLUMN_TYPES",
    "NextAction",
    "OUTCOME_CODES",
    "OUTCOME_CODE_HUMAN",
    "OutcomeCode",
    "PROVENANCE_HUMAN",
    "PROVENANCE_ORDER",
    "REVIEW_REASONS",
    "REVIEW_REASON_HUMAN",
    "RUNG_ORDER",
    "SAFETY_VERDICTS",
    "SAFETY_VERDICT_HUMAN",
    "SEVERITIES",
    "SEVERITY_ORDER",
    "STRONG_AUTHORITY_CONSTRAINT_KINDS",
    "TRUSTED_PROVENANCE",
    "UNENFORCEABLE_CONSTRAINT_KINDS",
    "UNTRUSTED_PROVENANCE",
    "VERIFICATION_STRENGTHS",
    "VERIFICATION_STRENGTH_HUMAN",
    "VERIFIER_VERDICTS",
    "VERIFIER_VERDICT_HUMAN",
    "WEAK_AUTHORITY_CONSTRAINT_KINDS",
    "Provenance",
    "ReviewReason",
    "Rung",
    "SafetyVerdict",
    "Severity",
    "VerificationStrength",
    "VerifierVerdict",
    "constraint_kind_confers_authority",
    "is_trusted_provenance",
    "rung_for",
    "type_discriminates",
    "verification_strength_for",
]


# --- Verification strength ----------------------------------------------------
# How strong the claim behind an applied value is. This is the product's core
# distinction and must never be blurred: `proven` may be written automatically,
# `plausibility_only` may not (absent an explicit, recorded opt-in).
#
# `proven` is a write-gate label. It means the proposed value is checkable against
# the stated premise: trusted provenance on a constraint-checkable detector, or an
# authoritative schema covering the column. It is not a claim that the value is
# true in the world. A cell can satisfy every declared rule and still be wrong
# for that record. Write-time gates stay as they are: `verification_strength_for`
# still returns `proven` for every `deterministic` provenance, and
# `enforce_constraint_checkable_only` still blocks distributional detectors.

VerificationStrength = Literal["proven", "plausibility_only"]

VERIFICATION_STRENGTHS: Final[tuple[VerificationStrength, ...]] = (
    "proven",
    "plausibility_only",
)

#: What a human, a receipt, or a certificate should read for each strength token.
#: The machine token stays ``proven`` so write gates and closed vocabularies do not
#: change. The sentence is the claim the token is allowed to make.
VERIFICATION_STRENGTH_HUMAN: Final[dict[str, str]] = {
    "proven": (
        "proven: checkable against the stated premise, not a claim that the value "
        "is true in the world"
    ),
    "plausibility_only": "plausibility-only -- not written",
}


# --- Provenance ---------------------------------------------------------------
# Where a proposed value came from.
#
# **`deterministic` means the PROCEDURE is deterministic, not that the INFERENCE is
# sound.** An earlier version of this comment read "`deterministic` is correct by
# construction -- derived from the table by a rule that cannot invent a value". That
# was false, and the falsehood was load-bearing: it justified letting deterministic
# fixes bypass the calibration gate entirely.
#
# Measured 2026-08-22. The `decimal_shift` rule is deterministic and infers a repair
# from the column's own distribution. It scored precision **0.0000** on hospital
# (39 flags), flights (92) and rayyan (112) -- zero true errors found on any of them --
# and on error-free TPC-H it would rewrite **263,428** monetary values, plus 9.86% of
# `SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY.total_elapsed_time`. A live CLI run rewrote a
# legitimate `1131.20` as `113120` and recorded it as `proven`.
#
# A rule that cannot invent a value can still deterministically choose the wrong one.
# Trust is earned by measurement, not conferred by implementation category -- which is
# what `PRODUCT.md` already says, and the deterministic path was the one place it was
# not applied. See `CONSTRAINT_CHECKABLE_DETECTORS` below, and
# `docs/trust/deterministic-is-not-sound.md`.
#
# Everything other than `deterministic` is a proposal from a source that can be
# confidently wrong, including `entity_consensus`: sibling-row agreement is evidence,
# not proof, because the dirty-data majority is sometimes itself the error.

Provenance = Literal[
    "deterministic",
    "llm_live",
    "llm_cache",
    "external",
    "entity_consensus",
]

TRUSTED_PROVENANCE: Final[frozenset[str]] = frozenset({"deterministic"})

UNTRUSTED_PROVENANCE: Final[frozenset[str]] = frozenset(
    {
        "llm_live",
        "llm_cache",
        "external",
        "entity_consensus",
    }
)

ALL_PROVENANCE: Final[frozenset[str]] = TRUSTED_PROVENANCE | UNTRUSTED_PROVENANCE

# --- Which declared types actually narrow anything ----------------------------
# A declared type confers authority only if it can reject a value. These spellings cannot:
# every CSV cell is already a string, `read_csv` is called with `dtype=str`, and an
# auto-generated schema emits `str` precisely when it could not determine anything.
#
# Measured consequence of treating `str` as authority, from
# `eval/results/trust_ledger_adversarial.json`: under a tight premise 0 of 14
# constraint-violating attacks were written; under a premise declaring every column `str`,
# **10 of 14** were written, and the gate labelled every write `proven` in both runs. The
# premise's mere presence was doing the work its power was supposed to do.
#
# **Direction of the residual risk, stated plainly.** This is a denylist, and this module's
# contract warns that denylists fail open. Here the enumeration is over types meaning "no
# constraint", so an unrecognised type name confers authority. That is deliberate: the only
# measured harm comes from `str`, and a novel type name is far likelier to be `decimal` or
# `timestamp` -- which genuinely narrow -- than a new synonym for "anything". Silently
# revoking authority from every real schema using an unlisted type would be a regression with
# no evidence behind it. The set is pinned by test rather than left to drift.
#
# **Superseded 2026-09-16. The paragraph above was wrong, and it was wrong in the way this
# module's own contract predicts.** "An unrecognised type name confers authority" was defended
# on the grounds that a novel spelling is likely to genuinely narrow. It is: `date` and
# `timestamp` do narrow. The step that does not follow is that narrowing implies CHECKABLE. No
# verifier can encode `date` -- `direct.py` returns UNKNOWN for any type outside the encodable
# set -- so declaring it conferred authority that nothing could act on. That is the same defect
# as the ten-kinds-versus-six divergence closed on 2026-09-14, one axis over: authority granted
# where enforcement is absent.
#
# The set is retained because it still answers a distinct question -- which types mean "no
# constraint" -- and `ENCODABLE_STR_TYPES` below must be subtracted from the encodable set to
# get the authoritative one. It is no longer the authority rule.
NON_DISCRIMINATING_COLUMN_TYPES: Final[frozenset[str]] = frozenset(
    {"", "str", "string", "text", "object", "any"}
)

# --- What the verifiers can actually encode -----------------------------------
# The single source of truth for the type spellings the verifiers can evaluate. It lives here,
# in the domain, rather than in either verifier, because THREE modules previously each carried
# their own copy of these literals -- `verifier/direct.py`, `verifier/smt.py` and
# `verifier/inferred.py` -- and a hand-maintained table duplicated three times is the exact
# defect shape recorded four times in this repository's history.
#
# **This does not weaken N-version diversity.** The diversity that matters is in HOW each
# verifier decides -- a z3 encoding versus direct evaluation -- not in how each spells "int".
# A shared *specification* is what lets the two disagree meaningfully; a shared *implementation*
# would not. The Axis-1 lesson was that N-version diversity cannot catch what is absent from the
# specification both implementations share, so the specification is the thing to make explicit.
#
# `require_independent_agreement` needs BOTH verifiers to accept, so the operative set is their
# intersection. All three modules listed identical tokens when this was consolidated, so the
# intersection and the union coincide; `tests/unit/test_column_scoped_authority.py` asserts that
# they still do, which is what makes a future divergence a test failure rather than a silent
# narrowing of what can be proven.
ENCODABLE_INT_TYPES: Final[frozenset[str]] = frozenset({"int", "integer"})
ENCODABLE_FLOAT_TYPES: Final[frozenset[str]] = frozenset({"float", "decimal", "real"})
ENCODABLE_STR_TYPES: Final[frozenset[str]] = frozenset({"str", "string"})

#: Every type spelling a verifier can evaluate. Anything outside this returns UNKNOWN.
ENCODABLE_COLUMN_TYPES: Final[frozenset[str]] = (
    ENCODABLE_INT_TYPES | ENCODABLE_FLOAT_TYPES | ENCODABLE_STR_TYPES
)

#: The types that may confer write authority: **derived**, not enumerated. A type must both
#: narrow the value space and be encodable by the verifiers, because authority the verifiers
#: cannot act on is authority that cannot be checked. Subtracting the non-discriminating set
#: removes `str`/`string`, which are encodable but constrain nothing.
#:
#: This is an ALLOWLIST and it fails closed, which reverses the direction of the risk above: a
#: type spelling nobody has classified now confers NO authority instead of full authority. The
#: cost of that direction is real and is measured, not assumed -- see
#: `eval/preregistration/per_kind_authority.md` amendment 2 (P9): a premise declaring every
#: column `date` writes nothing both before and after this change, because authority plus
#: UNKNOWN never licensed a write. The change makes `authoritative_columns` truthful in the
#: attestation; it does not make the engine more restrictive.
DISCRIMINATING_COLUMN_TYPES: Final[frozenset[str]] = (
    ENCODABLE_COLUMN_TYPES - NON_DISCRIMINATING_COLUMN_TYPES
)


def type_discriminates(declared_type: str | None) -> bool:
    """Return whether a declared column type can reject any value **and be checked**.

    ``None`` reads as non-discriminating: a column with no declared type constrains nothing,
    and treating the absence of information as authority is the defect this exists to close.

    Membership is tested against :data:`DISCRIMINATING_COLUMN_TYPES`, which is derived from what
    the verifiers can encode. Before 2026-09-16 this asked only whether the spelling was absent
    from :data:`NON_DISCRIMINATING_COLUMN_TYPES`, which granted authority to `date`, `datetime`,
    `bool`, `uuid` and every unrecognised spelling -- all of which the verifiers reject as
    UNKNOWN. Narrowing the value space and being checkable are different properties, and only
    the second one can support a claim that a third party could verify.
    """
    if declared_type is None:
        return False
    return declared_type.strip().lower() in DISCRIMINATING_COLUMN_TYPES


# --- Which schema constraint kinds a verifier can actually reject on ----------
# `type_discriminates` above asks "can this declared TYPE reject a value?" and was added
# 2026-08-25 after a premise declaring every column `str` was measured admitting 10 of 14
# constraint-violating writes, every one stamped `proven`.
#
# The same question was never asked of the other constraint kinds, and the answer differs.
# `eval/preregistration/entailment_strength.md` lines 29-36 SPECIFIED the discriminating set
# as six conditions. `authoritative_columns` implemented ten. The three extra kinds are named
# in `UNENFORCEABLE_CONSTRAINT_KINDS` below, and the divergence was measured, not reasoned
# about: adding a relationship on every column to the permissive premise -- one field, nothing
# else changed -- took it from 0 written to **11 written, 10 of 14 corrupted**, exactly
# reproducing the pre-2026-08-25 `str` figure. (An earlier version of this comment added that
# one applied injection changed the table from 6 rows to 7. That clause is **withdrawn**: it
# reported a physical line count from an assertion that called `splitlines()` the table shape,
# and a quoted CSV field may legally contain a newline. Measured with a CSV reader, the parsed
# row count and every per-row field count are unchanged. See
# `docs/trust/authority-enforcement-correspondence.md` for the full correction.) The 2026-08-25
# rule closed the `str` door and left an identical one open.
# Measured in `eval/results/trust_ledger_adversarial.json` and
# `docs/trust/authority-enforcement-correspondence.md`.
#
# **This is an allowlist, and the direction is deliberate**, unlike
# `NON_DISCRIMINATING_COLUMN_TYPES` above, which is a denylist that fails open. Here a
# `Schema` field nobody has classified confers NO authority, so a new constraint kind is
# unauthoritative until a verifier can reject on it. The partition is asserted TOTAL against
# `Schema`'s own fields by `tests/unit/test_authority_enforcement_correspondence.py`, so a new
# field fails a test rather than silently joining either side.
ENFORCEABLE_CONSTRAINT_KINDS: Final[frozenset[str]] = frozenset(
    {
        # Conditional on `type_discriminates`; the verifiers do check a declared type.
        "columns",
        "not_null_columns",
        "primary_key_columns",
        "unique_columns",
        "accepted_values",
        "regex_constraints",
        "domain_bounds",
        "functional_dependencies",
    }
)

#: Partition of :data:`ENFORCEABLE_CONSTRAINT_KINDS` by measured discriminating power on the
#: 14-attack adversarial corpus (`eval/results/trust_ledger_adversarial.json`,
#: `docs/trust/per-kind-authority.md`).
#:
#: Strong authority kinds admit at most 3 of 14 discriminable attacks when declared alone:
#: `accepted_values` (0), `primary_key_columns` (0, inert), `domain_bounds` (1),
#: `regex_constraints` (2), `columns` (3), and `functional_dependencies` (3).
STRONG_AUTHORITY_CONSTRAINT_KINDS: Final[frozenset[str]] = frozenset(
    {
        "columns",
        "primary_key_columns",
        "accepted_values",
        "regex_constraints",
        "domain_bounds",
        "functional_dependencies",
    }
)

#: Weak authority kinds admit 9 to 10 of 14 discriminable attacks when declared alone:
#: `not_null_columns` (9 of 14) and `unique_columns` (10 of 14). Both remain enforceable and
#: confer write authority when declared directly on a schema, but importers such as
#: `dataforge.integrations.dbt` withhold them under `authority_mode="strong_only"` and the
#: attestation verifier discloses when a column's authority rests solely on them.
WEAK_AUTHORITY_CONSTRAINT_KINDS: Final[frozenset[str]] = frozenset(
    {
        "not_null_columns",
        "unique_columns",
    }
)

if (
    STRONG_AUTHORITY_CONSTRAINT_KINDS | WEAK_AUTHORITY_CONSTRAINT_KINDS
    != ENFORCEABLE_CONSTRAINT_KINDS
    or not STRONG_AUTHORITY_CONSTRAINT_KINDS.isdisjoint(WEAK_AUTHORITY_CONSTRAINT_KINDS)
):  # pragma: no cover - import-time totality guard
    raise RuntimeError(
        "STRONG_AUTHORITY_CONSTRAINT_KINDS and WEAK_AUTHORITY_CONSTRAINT_KINDS must form a "
        "disjoint, total partition of ENFORCEABLE_CONSTRAINT_KINDS."
    )

#: Constraint kinds that may be DECLARED but confer no write authority, each with the reason.
#: Declaring one still drives detection and still travels in the constraint IR; it simply
#: cannot make an untrusted value `proven`, because nothing can reject on it.
UNENFORCEABLE_CONSTRAINT_KINDS: Final[dict[str, str]] = {
    "relationships": (
        "Referential integrity requires the REFERENCED relation, and no verifier loads it: "
        "neither SMTVerifier nor DirectVerifier contains a relationship branch. This is the "
        "kind that matters in practice rather than adversarially -- dataforge/integrations/"
        "dbt.py maps dbt's built-in `relationships` test onto it, so a user importing a dbt "
        "manifest reaches it without doing anything unusual. Enforcing it is a capability "
        "with its own design question (verifier/constraint_ir.py already compiles it to a SQL "
        "proof query, so the warehouse path may be the route); withdrawing authority is the "
        "half that needs no new evidence, because it is strictly more refusing."
    ),
    "aggregate_dependencies": (
        "A cross-row aggregate cannot be checked by either verifier, both of which reason "
        "about one candidate value against the rows it can see. safety/constitution.py::"
        "_aggregate_sensitive ESCALATES a write to an aggregate source, and that is retained "
        "-- but an escalation is cleared by `confirm_escalations`, which is the same flag an "
        "untrusted write already needs, so it is not a compensating control. Escalation and "
        "proof are different guarantees; this entry exists because they had been conflated."
    ),
    "pii_columns": (
        "A policy marker, not a value predicate: it says a column is sensitive, never what "
        "its values may be. The PII rule does refuse these writes today, so the mislabelling "
        "was measured UNREACHABLE rather than exploitable -- which is a fact about another "
        "guard, not a property of this rule. PRODUCT.md's doctrine is that a guarantee "
        "holding by accident is not a guarantee."
    ),
}


def constraint_kind_confers_authority(kind: str) -> bool:
    """Return whether declaring a constraint of this kind may make a fix ``proven``.

    Fails closed: an unrecognised kind confers nothing. That is the opposite direction from
    :func:`type_discriminates`, and deliberately so -- there the enumeration is over
    non-constraints so an unknown name is likely a real type, whereas here an unknown name is
    a constraint kind nobody has yet shown a verifier can reject on.
    """
    return kind in ENFORCEABLE_CONSTRAINT_KINDS


# --- Which deterministic repairs may bypass the calibration gate --------------
# A deterministic fix historically auto-applied unconditionally: `partition_auto_apply`
# read `if deterministic or policy.action_for(...)`, so `enabled_classes == []` gave no
# protection at all. That is the hole `decimal_shift` fell through.
#
# Membership here is a claim that the repair is **checkable against a reference** --
# another row sharing a determinant, a declared type, a functional dependency -- rather
# than **inferred from the shape of the column's own distribution**. A distributional
# inference has an error rate, so it must clear a calibrated threshold like any other
# fallible source.
#
# **This is an allowlist, and that is deliberate.** Per this module's contract, a
# denylist of known-bad detectors fails open: any detector nobody thought of would
# bypass calibration by default. A new detector is calibration-bound until it earns
# an entry here with a committed measurement.
#
# `decimal_shift` is excluded by measurement, not by taste: precision 0.0000 on all
# three benchmark datasets and 263,428 false rewrites on a table with no errors in it.
# A schema does not rescue it either -- `113120` satisfies every plausible numeric
# constraint on a price column, so the premise cannot catch this class of wrongness.
#
# `type_mismatch` was REMOVED 2026-08-25, and the reason is the absence of evidence rather
# than evidence of harm. Measured in `docs/trust/bypass-allowlist-evidence.md`: across
# hospital, rayyan and flights -- 4,376 rows and 6,377 real errors -- it flagged 156 cells
# and proposed on **zero** of them. All 156 fail its sentinel test, correctly. So no
# committed measurement of a single real write exists, and the rule two paragraphs up says
# membership requires one.
#
# Zero writes is not a safety result, and `decimal_shift` is why. That rule was
# benchmark-quiet too (39, 92 and 112 flags at precision 0.0000); what removed it was a
# FOURTH dataset, error-free TPC-H. `type_mismatch`'s firing population is a missing
# sentinel in a mostly-numeric column; all three corpora encode missingness as empty
# strings or `x`-substitutions, so that population is absent here while `N/A` in a numeric
# column is among the commonest shapes of real dirty data. These corpora do not measure this
# repairer -- they fail to reach it.
#
# Three further properties, each disqualifying on this module's own terms: its trigger is
# `_is_predominantly_numeric`, a hardcoded 0.65 on the column's own distribution, which the
# paragraph above names as requiring a calibrated threshold; it discards the schema entirely
# (`del schema`), so it has no premise to grade and the discriminating-premise rule cannot
# reach it; and it writes `""`, destroying the value present rather than copying one that
# exists elsewhere in the table.
#
# Removal does NOT disable the repairer. Its fixes now face the calibration threshold like
# every other fallible source, which is the fail-closed direction, and measured cost on all
# three corpora is exactly zero because it wrote nothing there. Pre-registered in
# `eval/preregistration/bypass_allowlist_evidence.md`, whose third outcome branch this is.
#
# `missing_value` and `fd_violation` earned their entries on the same measurement:
# `missing_value` 427 writes / 427 repaired / 0 harmful (precision 1.0000), `fd_violation`
# 0.6602 to 1.0000 with 2037 repaired against 700 harmful.
CONSTRAINT_CHECKABLE_DETECTORS: Final[frozenset[str]] = frozenset(
    {
        "fd_violation",
        "missing_value",
    }
)

# A strict subset of the untrusted set: values that additionally require a calibrated
# per-class threshold before they may be written. `external` and `entity_consensus` are
# untrusted but carry no calibration map -- an external fix proven against an
# authoritative schema auto-applies directly -- so they are deliberately excluded.
#
# Note for readers of the browser code: the frontend constant historically called
# `LLM_PROVENANCE` mirrors UNTRUSTED_PROVENANCE, not this set. The generated
# TypeScript uses the accurate name, because two different sets sharing one name is
# how the `entity_consensus` drift went unnoticed.
CALIBRATED_PROVENANCE: Final[frozenset[str]] = frozenset({"llm_live", "llm_cache"})

# Structural invariants, asserted at import so a future edit cannot quietly break the
# relationships the engine depends on.
assert CALIBRATED_PROVENANCE < UNTRUSTED_PROVENANCE, (
    "calibrated provenances must be a strict subset of the untrusted ones"
)
assert not (TRUSTED_PROVENANCE & UNTRUSTED_PROVENANCE), (
    "a provenance cannot be both trusted and untrusted"
)

# Declaration order, for generated artifacts that need a stable sequence.
PROVENANCE_ORDER: Final[tuple[Provenance, ...]] = (
    "deterministic",
    "llm_live",
    "llm_cache",
    "external",
    "entity_consensus",
)


def is_trusted_provenance(provenance: str | None) -> bool:
    """Return True only for a provenance on the trusted allowlist.

    Trusted provenance is a write-gate input, not a claim that the inferred value is
    true in the world. ``deterministic`` means the procedure is deterministic; write
    authority still requires a constraint-checkable detector.

    Written against the allowlist on purpose. The equivalent
    ``provenance not in UNTRUSTED_PROVENANCE`` fails open: a provenance added by a
    future corrector, a typo, or ``None`` would all read as trustworthy. Here they
    read as untrusted, which at worst holds a good fix for review and at best refuses
    to write a bad one.
    """
    if provenance is None:
        return False
    return provenance in TRUSTED_PROVENANCE


def verification_strength_for(
    provenance: str | None,
    *,
    authoritative_schema_present: bool,
) -> VerificationStrength:
    """Derive how strong a claim is from where it came from.

    ``proven`` here is the write-gate strength: checkable against the stated premise,
    not a claim that the value is true in the world. A ``deterministic`` provenance
    still returns ``proven`` regardless of schema; the separate
    constraint-checkable detector gate decides whether that write may land.

    An untrusted value becomes ``proven`` only when an authoritative schema exists to
    verify it against -- the proof comes from the schema, not from the proposer's
    confidence. Strength is always *computed* here rather than read from a field a
    caller could set, because the recorded field is stamped late, is frequently
    absent, and would be spoofable.
    """
    if is_trusted_provenance(provenance) or authoritative_schema_present:
        return "proven"
    return "plausibility_only"


# --- Review reasons -----------------------------------------------------------
# Why a proposal was not applied. The token is the machine contract; the sentence is
# what a human reads. They live together so a new reason cannot ship without its
# phrasing -- the drift that previously let a raw token reach a user.

ReviewReason = Literal[
    "failed_conformal_threshold",
    "safety_escalation",
    "safety_denied",
    "not_inferable_from_data",
    "verifier_rejected",
    "floor_cannot_verify",
    "ambiguous_fd",
    "out_of_inferred_domain",
    "inferred_fd_not_declared",
    "mined_constraint_not_declared",
    "unverified_transposition",
    "unverified_entity_consensus",
    "stale_precondition",
    "invalid_target",
]

REVIEW_REASON_HUMAN: Final[dict[str, str]] = {
    "failed_conformal_threshold": (
        "Confidence did not clear the distribution-free auto-apply threshold."
    ),
    "safety_escalation": "The safety constitution escalated this for human confirmation.",
    "safety_denied": "The safety constitution denied this change.",
    "not_inferable_from_data": "The correct value is not derivable from the data in the table.",
    "verifier_rejected": "The independent verifier rejected this proposal.",
    "floor_cannot_verify": "The deterministic verifier could not prove this change safe.",
    "ambiguous_fd": (
        "The functional dependency was ambiguous, so no single correct value could be derived."
    ),
    "out_of_inferred_domain": (
        "The proposed value falls outside the values inferred from the column."
    ),
    "inferred_fd_not_declared": (
        "The supporting dependency was inferred, not declared, so it is not auto-applied."
    ),
    "mined_constraint_not_declared": (
        "The only constraint covering this column was mined from the table and accepted in "
        "review, not declared. Accepting a mined candidate is not the same evidence as "
        "declaring a constraint, so it does not confer the right to write."
    ),
    "unverified_transposition": "A transposition was proposed but could not be proven.",
    "unverified_entity_consensus": (
        "Sibling rows for this entity agree on a different value, but agreement is "
        "evidence, not proof, so it is suggested rather than applied."
    ),
    "stale_precondition": "The row changed after the proposal, so it was not applied.",
    "invalid_target": "The proposed value failed the target's constraints.",
}

REVIEW_REASONS: Final[tuple[ReviewReason, ...]] = (
    "failed_conformal_threshold",
    "safety_escalation",
    "safety_denied",
    "not_inferable_from_data",
    "verifier_rejected",
    "floor_cannot_verify",
    "ambiguous_fd",
    "out_of_inferred_domain",
    "inferred_fd_not_declared",
    "mined_constraint_not_declared",
    "unverified_transposition",
    "unverified_entity_consensus",
    "stale_precondition",
    "invalid_target",
)


# --- Severity -----------------------------------------------------------------

Severity = Literal["safe", "review", "unsafe"]

# Ascending severity, so index order is meaningful.
SEVERITY_ORDER: Final[tuple[Severity, ...]] = ("safe", "review", "unsafe")

SEVERITIES: Final[frozenset[str]] = frozenset(SEVERITY_ORDER)


# --- Verdicts -----------------------------------------------------------------
# Two independent gates, each with its own vocabulary. They are deliberately not
# merged: "the verifier could not decide" and "the constitution refused" are
# different facts and a user is owed the difference.

VerifierVerdict = Literal["accept", "reject", "unknown", "not_run"]

VERIFIER_VERDICTS: Final[tuple[VerifierVerdict, ...]] = (
    "accept",
    "reject",
    "unknown",
    "not_run",
)

SafetyVerdict = Literal["allow", "escalate", "deny"]

SAFETY_VERDICTS: Final[tuple[SafetyVerdict, ...]] = ("allow", "escalate", "deny")

# The sentence a human reads for each verdict.
#
# These live here, beside the enums, for the same reason REVIEW_REASON_HUMAN does:
# the browser was rendering the raw tokens. `Metric label="Verifier"` printed
# "not_run", the safety metric printed "escalate", and one loop-rail line
# concatenated both into "allow safety, accept verifier" -- machine values shown
# to a user as though they were prose. Adding a second table in TypeScript would
# have been the sixth instance of the vocabulary-drift class this repo has already
# been bitten by, so the strings are defined once and generated into the frontend,
# where audit_vocabulary.mjs pins them by hash.
#
# Phrased as short noun phrases rather than sentences because they render inside a
# metric tile, next to a label, not in running text.

VERIFIER_VERDICT_HUMAN: Final[dict[str, str]] = {
    "accept": "proved safe",
    "reject": "proved unsafe",
    "unknown": "could not decide",
    "not_run": "not required",
}

SAFETY_VERDICT_HUMAN: Final[dict[str, str]] = {
    "allow": "allowed",
    "escalate": "needs confirmation",
    "deny": "refused",
}

# What the second, independently written verifier did. "not_run" is not a failure:
# the deterministic gate already proved the applied set, so a cross-check was not
# required. Saying "not run" alone reads as an omission, which is why the UI says
# "single verifier" instead.
INDEPENDENT_VERIFICATION_HUMAN: Final[dict[str, str]] = {
    "agreed": "independently verified",
    "disagreed": "second verifier disagreed",
    "not_run": "single verifier",
}

# Where a proposed value came from. Provenance is the difference between a value
# that was derived and one that was guessed, so it must not surface as an
# implementation token like "llm_cache".
PROVENANCE_HUMAN: Final[dict[str, str]] = {
    "deterministic": "derived by rule",
    "llm_live": "model proposal",
    "llm_cache": "model proposal (cached)",
    "entity_consensus": "sibling rows agree",
    "external": "supplied by caller",
    "external_untrusted": "supplied by caller, untrusted",
    "external_llm": "model proposal via caller",
}


# --- The epistemic rung ladder ------------------------------------------------
# The presentation vocabulary: how strong a claim looks. Ordered weakest to
# strongest, because the perceptual language's one law is that intensity is
# monotonic in epistemic strength. Defined here rather than in the browser so the
# ladder and the engine's strengths cannot drift apart.

Rung = Literal[
    "idle",
    "rejected",
    "plausibility_only",
    "downgraded",
    "held",
    "proven",
    "corroborated",
]

RUNG_ORDER: Final[tuple[Rung, ...]] = (
    "idle",
    "rejected",
    "plausibility_only",
    "downgraded",
    "held",
    "proven",
    "corroborated",
)


def rung_for(
    strength: str | None,
    *,
    independently_verified: bool = False,
) -> Rung:
    """Map an engine verification strength onto a presentation rung.

    ``corroborated`` is reserved for a proven claim that two independent verifiers
    agreed on -- the only rung above ``proven``. An unknown or absent strength maps to
    ``plausibility_only`` rather than to ``held``, so the failure mode of a missing
    field is under-claiming rather than over-claiming.
    """
    if strength == "proven":
        return "corroborated" if independently_verified else "proven"
    if strength == "plausibility_only":
        return "plausibility_only"
    return "plausibility_only"


# --- Outcome codes (machine-readable refusal contract) -------------------------
# Why a repair run produced no writes, or what happened overall.  The target
# consumer is an autonomous agent / pipeline that reads structured fields only.
#
# A prose ``reason`` already existed on every receipt, but prose is unactionable
# for a machine that must decide what to do next without parsing English.  These
# codes and the paired ``NextAction`` vocabulary close that gap.
#
# **Derived, not restated.**  The same rule that governs ``ALL_ISSUE_TYPES`` and
# ``REVIEW_REASONS`` applies: every consumer derives the population from this
# Literal via ``get_args()``.  Hardcoding the population elsewhere is the
# frozen-population defect ``PRODUCT.md`` Â§1.3 records twice.

OutcomeCode = Literal[
    "repairs_applied",
    "clean",
    "no_repairable_errors",
    "all_fixes_held",
    "batch_safety_denied",
    "batch_safety_escalated",
    "cumulative_budget_exceeded",
    "input_too_large",
]

OUTCOME_CODES: Final[tuple[OutcomeCode, ...]] = (
    "repairs_applied",
    "clean",
    "no_repairable_errors",
    "all_fixes_held",
    "batch_safety_denied",
    "batch_safety_escalated",
    "cumulative_budget_exceeded",
    "input_too_large",
)

OUTCOME_CODE_HUMAN: Final[dict[str, str]] = {
    "repairs_applied": "Repairs were applied successfully.",
    "clean": "No data-quality errors were detected.",
    "no_repairable_errors": "Errors were detected but no repair could be proposed.",
    "all_fixes_held": "All proposed fixes were held for review.",
    "batch_safety_denied": "The safety constitution denied the batch outright.",
    "batch_safety_escalated": (
        "The safety constitution escalated the batch; it can be cleared with confirmation flags."
    ),
    "cumulative_budget_exceeded": ("The cumulative cell budget for this run was exceeded."),
    "input_too_large": "The input exceeds the measured size ceiling.",
}


# What a machine consumer should do next.  Paired with ``OutcomeCode`` so a
# pipeline can branch without parsing prose.  The vocabulary is closed for the
# same reason ``OutcomeCode`` is: a machine that encounters an unknown action
# must refuse rather than guess, and a closed set lets it do that.

NextAction = Literal[
    "none",
    "retry_smaller_batch",
    "needs_confirm_escalations",
    "needs_declared_premise",
    "needs_review",
]

NEXT_ACTIONS: Final[tuple[NextAction, ...]] = (
    "none",
    "retry_smaller_batch",
    "needs_confirm_escalations",
    "needs_declared_premise",
    "needs_review",
)

NEXT_ACTION_HUMAN: Final[dict[str, str]] = {
    "none": "No further action is required.",
    "retry_smaller_batch": (
        "Re-issue the work in smaller sub-batches to stay under the blast-radius budget."
    ),
    "needs_confirm_escalations": (
        "Re-run with --confirm-escalations (CLI) or confirm_escalations=True (API) "
        "to clear the safety escalation."
    ),
    "needs_declared_premise": (
        "Provide an authoritative schema via --schema to enable proven writes."
    ),
    "needs_review": "A human must review the held fixes before they can be applied.",
}
