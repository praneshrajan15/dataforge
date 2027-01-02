"""Generate the TypeScript twin of the domain vocabulary from its Python source.

The browser needs the same closed vocabularies the engine reasons about. It used to get
them by hand-transcription, and the copies disagreed three times -- once in the function
every trust surface routes through, and once in the certificate a third party reads.

So the vocabulary is written once, in ``dataforge/domain/vocabulary.py``, and this
script projects it into TypeScript. The generated file is committed (so the frontend
builds without Python) and verified byte-for-byte by ``--check`` in CI, which is what
makes the two sides provably identical rather than nominally in sync.

Usage:
    python scripts/ci/generate_domain_vocabulary.py --check
    python scripts/ci/generate_domain_vocabulary.py --write
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Final

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from dataforge.domain import vocabulary as vocab  # noqa: E402

TARGET = PROJECT_ROOT / "playground" / "web" / "src" / "domain" / "vocabulary.generated.ts"
SOURCE = PROJECT_ROOT / "dataforge" / "domain" / "vocabulary.py"

# Data constants in ``vocabulary.__all__`` that are deliberately NOT projected, each with the
# reason. Every one must be listed: :func:`_projection_coverage_errors` refuses a constant that
# is neither projected nor named here, so there is no third category and no silent omission.
#
# Why this exists, dated 2026-08-26. ``render()`` derives every projected *value* from the source
# of truth, but the *population* of vocabularies it projects was a frozen sequence of hand-written
# appends. The staleness fingerprint made adding a constant fail CI loudly -- and then resolve by
# omission: run ``--write``, the hash updates, CI goes green, and the new vocabulary is silently
# never projected. A frozen population that fails loudly and then disappears is still a frozen
# population. This is the same defect corrected in ``scripts/ci/readme_truth.py`` the same day;
# see ``dataforge/detectors/base.py`` for the general rule.
_UNPROJECTED: Final[dict[str, str]] = {
    "ALL_PROVENANCE": (
        "Derived, not primitive: TRUSTED_PROVENANCE | UNTRUSTED_PROVENANCE, both projected. "
        "Projecting the union would create a third place the partition could disagree with "
        "itself, which is the failure this generator exists to prevent."
    ),
    "SEVERITIES": (
        "Derived from the projected SEVERITY_ORDER, and the browser needs the order rather "
        "than the unordered set. Reconstruct as new Set(SEVERITY_ORDER) at the use site."
    ),
    "CONSTRAINT_CHECKABLE_DETECTORS": (
        "Write authority is decided server-side and must not be re-decided in a browser. "
        "Projecting the allowlist would let a client compute an auto-apply decision, and a "
        "client-side copy of a write permission is a copy that can be stale while looking "
        "authoritative. The playground displays what the engine decided; it does not decide."
    ),
    "OUTCOME_CODES": (
        "The machine-outcome contract targets PROGRAMMATIC consumers -- CLI `--json`, MCP "
        "receipts and warehouse results -- and has no browser consumer today. `PRODUCT.md` "
        "section 1.3 says to name a component's consumer before hardening it; projecting a "
        "vocabulary nothing renders would add a surface with no reader, and an unread "
        "projection is exactly what goes stale unnoticed. Project these when the playground "
        "actually displays an outcome code."
    ),
    "OUTCOME_CODE_HUMAN": (
        "Human labels for OUTCOME_CODES, withheld for the same reason: no browser consumer "
        "renders them yet. They must be projected in the same change as OUTCOME_CODES, never "
        "separately, or the browser could show a label for a code it does not know."
    ),
    "NEXT_ACTIONS": (
        "The remedy vocabulary is advice to a machine caller about which flag or retry would "
        "clear a refusal. It is acted on by a CLI or MCP client, not rendered by the "
        "playground, and it must not become a client-side decision about what the engine "
        "would permit -- the same reason CONSTRAINT_CHECKABLE_DETECTORS is withheld above."
    ),
    "NEXT_ACTION_HUMAN": (
        "Human labels for NEXT_ACTIONS, withheld with them and to be projected with them for "
        "the same paired-consistency reason as OUTCOME_CODE_HUMAN."
    ),
    # Added 2026-09-16 with the Axis-2 fix. Withheld as a group, for one reason.
    "ENCODABLE_INT_TYPES": (
        "Which type spellings the SMT and Direct verifiers can encode. Withheld for the reason "
        "CONSTRAINT_CHECKABLE_DETECTORS is withheld: it must not become a client-side decision "
        "about what the engine would permit. The browser verifier reads the authoritative "
        "columns the attestation DECLARES; it does not re-derive them from column types, and a "
        "second implementation of the authority rule is a second thing that can disagree."
    ),
    "ENCODABLE_FLOAT_TYPES": (
        "Withheld with ENCODABLE_INT_TYPES, for the same reason and in the same change."
    ),
    "ENCODABLE_STR_TYPES": (
        "Withheld with ENCODABLE_INT_TYPES, for the same reason and in the same change."
    ),
    "ENCODABLE_COLUMN_TYPES": (
        "The union of the three sets above, withheld with them. Projecting a derived set while "
        "withholding its members would let the browser hold half the rule."
    ),
    "NON_DISCRIMINATING_COLUMN_TYPES": (
        "The subtracted half of DISCRIMINATING_COLUMN_TYPES. Since DISCRIMINATING_COLUMN_TYPES "
        "is already projected as an explicit fail-closed allowlist, projecting the denylist "
        "alongside it would create a second representation and invite a fail-open denylist check."
    ),
    "UNENFORCEABLE_CONSTRAINT_KINDS": (
        "The complement of the projected ENFORCEABLE_CONSTRAINT_KINDS allowlist. Authority "
        "checks must test membership in ENFORCEABLE_CONSTRAINT_KINDS directly so unknown kinds "
        "fail closed; projecting the complement is redundant and invites fail-open checks."
    ),
    "VERIFICATION_STRENGTH_HUMAN": (
        "Receipt, certificate, and CLI labels for verification strength. The browser already "
        "renders its own strength explanation, and the attestation chunk currently inlines the "
        "generated vocabulary module, so projecting this map would grow a kernel that does not "
        "read it. Project it when a browser consumer needs the same sentence the receipt carries."
    ),
    # DISCRIMINATING_COLUMN_TYPES was withheld here on 2026-09-16 and is now PROJECTED, in the same
    # change that added its consumer. The withheld entry read, in full:
    #
    #   "The authority rule itself: which declared types may confer write authority. Withheld for
    #    the strongest form of the ENCODABLE_INT_TYPES reason -- this is the engine's decision about
    #    what can be proven, and the browser's job is to check whether the attestation's OWN claims
    #    are internally coherent, not to recompute the premise. **The condition that would reverse
    #    this**: if a browser consumer ever needs to warn that an attestation claims authority over a
    #    column whose declared type cannot support it, this must be projected in the same change as
    #    that consumer, never before it."
    #
    # The `authority_is_entailed` check in verify.ts is that consumer. The original text is kept
    # above rather than deleted because a reversal whose stated condition cannot be re-read is
    # indistinguishable from a convenient one -- and because the reasoning was half right: the risk
    # of a second implementation of the rule is real, and the answer is that the rule is published
    # in SPEC section 6.4.2 and projected from ONE source, not that the browser is denied it. Denying
    # it is what left `authoritative_columns` uncheckable, and an unbound authority claim is a larger
    # hole than a drifting one.
}


def _source_fingerprint() -> str:
    """SHA-256 of the Python source, normalised to LF.

    Embedded in the generated file so a Node-only environment can detect staleness
    without running Python: the frontend build hashes the source itself and compares.
    Normalised because this checkout stores CRLF, and a line-ending difference is not a
    vocabulary change.
    """
    raw = SOURCE.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


HEADER = """/**
 * GENERATED FILE -- DO NOT EDIT BY HAND.
 *
 * Source:      dataforge/domain/vocabulary.py
 * Source hash: sha256:{fingerprint}
 * Generator:   scripts/ci/generate_domain_vocabulary.py
 * Verify:      python scripts/ci/generate_domain_vocabulary.py --check
 *              (or, without Python: npm run audit:vocabulary)
 *
 * These are the closed vocabularies the engine reasons about. They are generated
 * rather than transcribed because transcription failed three times: `entity_consensus`
 * went missing from the untrusted-provenance set (so an untrusted value reported as
 * `proven` in the one function every trust surface routes through), the review-reason
 * humanizer carried 12 of 13 reasons (so a held fix rendered as a raw machine token),
 * and the certificate verifier carried a three-member set against the engine's four.
 *
 * A constant in two places is a constant that will disagree.
 */
"""


def _union(name: str, values: tuple[str, ...], doc: str) -> str:
    members = "\n".join(f'  | "{value}"' for value in values)
    return f"/** {doc} */\nexport type {name} =\n{members};\n"


def _string_set(name: str, values: frozenset[str], doc: str) -> str:
    members = ", ".join(f'"{value}"' for value in sorted(values))
    return f"/** {doc} */\nexport const {name}: ReadonlySet<string> = new Set([{members}]);\n"


def _ordered_array(name: str, values: tuple[str, ...], element_type: str, doc: str) -> str:
    members = ", ".join(f'"{value}"' for value in values)
    return f"/** {doc} */\nexport const {name}: readonly {element_type}[] = [{members}] as const;\n"


def _record(name: str, mapping: dict[str, str], doc: str) -> str:
    lines = []
    for key, value in mapping.items():
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'  {key}: "{escaped}",')
    body = "\n".join(lines)
    return f"/** {doc} */\nexport const {name}: Record<string, string> = {{\n{body}\n}};\n"


def render() -> str:
    parts: list[str] = [HEADER.format(fingerprint=_source_fingerprint())]

    parts.append(
        _union(
            "VerificationStrength",
            vocab.VERIFICATION_STRENGTHS,
            "How strong the claim behind an applied value is. The product's core distinction. "
            "`proven` means checkable against the stated premise, not true in the world.",
        )
    )
    parts.append(
        _ordered_array(
            "VERIFICATION_STRENGTHS",
            vocab.VERIFICATION_STRENGTHS,
            "VerificationStrength",
            "Every strength, for runtime membership checks in a verifier.",
        )
    )
    parts.append(
        _union(
            "Provenance",
            vocab.PROVENANCE_ORDER,
            "Where a proposed value came from.",
        )
    )
    parts.append(
        _ordered_array(
            "PROVENANCE_ORDER",
            vocab.PROVENANCE_ORDER,
            "Provenance",
            "Every provenance, in declaration order.",
        )
    )
    parts.append(
        _string_set(
            "TRUSTED_PROVENANCE",
            vocab.TRUSTED_PROVENANCE,
            "Trusted provenances for the write-gate strength predicate. Trust decisions read THIS set, never a denylist. Membership is not a claim that the value is true in the world.",
        )
    )
    parts.append(
        _string_set(
            "UNTRUSTED_PROVENANCE",
            vocab.UNTRUSTED_PROVENANCE,
            "Provenances that cannot be proven without an authoritative schema.",
        )
    )
    parts.append(
        _string_set(
            "CALIBRATED_PROVENANCE",
            vocab.CALIBRATED_PROVENANCE,
            "Strict subset of untrusted that additionally needs a calibrated threshold.",
        )
    )
    # Projected 2026-09-16, reversing the withhold recorded below in _UNPROJECTED. That entry named
    # the exact condition under which it must be reversed -- "if a browser consumer ever needs to
    # warn that an attestation claims authority over a column whose declared type cannot support
    # it, this must be projected in the same change as that consumer, never before it" -- and the
    # `authority_is_entailed` check in verify.ts is that consumer, added in this same change.
    #
    # The earlier reasoning was that recomputing the premise would be "a client-side decision about
    # what the engine would permit". That was right about the risk and wrong about the remedy. The
    # risk is a SECOND implementation of the rule drifting from the first; the remedy is for the
    # rule to be published in SPEC section 6.4.2 and projected from one source, not for the browser
    # to be denied it -- because denying it is what left `authoritative_columns` uncheckable, and an
    # unbound authority claim is a larger hole than a drifting one.
    parts.append(
        _string_set(
            "DISCRIMINATING_COLUMN_TYPES",
            vocab.DISCRIMINATING_COLUMN_TYPES,
            "Declared types that may confer write authority: narrowing AND encodable by both "
            "verifiers. An allowlist that fails closed -- SPEC section 6.4.2.",
        )
    )
    parts.append(
        _string_set(
            "ENFORCEABLE_CONSTRAINT_KINDS",
            vocab.ENFORCEABLE_CONSTRAINT_KINDS,
            "Schema constraint kinds a verifier can reject on, so they may confer write "
            "authority. The other three name columns without constraining them.",
        )
    )
    parts.append(
        _string_set(
            "STRONG_AUTHORITY_CONSTRAINT_KINDS",
            vocab.STRONG_AUTHORITY_CONSTRAINT_KINDS,
            "Enforceable constraint kinds with high discriminating power (0 to 3 of 14 "
            "adversarial attacks admitted when declared alone).",
        )
    )
    parts.append(
        _string_set(
            "WEAK_AUTHORITY_CONSTRAINT_KINDS",
            vocab.WEAK_AUTHORITY_CONSTRAINT_KINDS,
            "Enforceable constraint kinds with low discriminating power (9 to 10 of 14 "
            "adversarial attacks admitted when declared alone: not_null_columns, unique_columns).",
        )
    )
    parts.append(
        """/**
 * True only for a provenance on the trusted allowlist.
 *
 * Trusted provenance is a write-gate input, not a claim that the inferred value is
 * true in the world.
 *
 * Written against the allowlist deliberately. Testing membership of an untrusted
 * denylist fails OPEN: a provenance added by a future corrector, a typo, or a missing
 * value would all read as trustworthy.
 */
export function isTrustedProvenance(provenance: string | null | undefined): boolean {
  if (provenance === null || provenance === undefined) {
    return false;
  }
  return TRUSTED_PROVENANCE.has(provenance);
}
"""
    )
    parts.append(
        """/**
 * Derive how strong a claim is from where it came from.
 *
 * `authoritativeSchemaPresent` must be decided for the fix's OWN column. A table-level
 * boolean once granted authority over columns the schema never mentioned, which let a
 * garbage external value be applied and stamped `proven`.
 */
export function verificationStrengthFor(
  provenance: string | null | undefined,
  { authoritativeSchemaPresent }: { authoritativeSchemaPresent: boolean },
): VerificationStrength {
  if (isTrustedProvenance(provenance) || authoritativeSchemaPresent) {
    return "proven";
  }
  return "plausibility_only";
}
"""
    )
    parts.append(
        _union(
            "ReviewReason",
            vocab.REVIEW_REASONS,
            "Why a proposal was not applied. The machine contract behind every held fix.",
        )
    )
    parts.append(
        _record(
            "REVIEW_REASON_HUMAN",
            vocab.REVIEW_REASON_HUMAN,
            "The sentence a human reads for each review reason. Identical to the terminal's.",
        )
    )
    parts.append(
        _ordered_array(
            "REVIEW_REASONS",
            vocab.REVIEW_REASONS,
            "ReviewReason",
            "Every review reason, for runtime membership checks in a verifier.",
        )
    )
    parts.append(_union("Severity", vocab.SEVERITY_ORDER, "Issue severity, ascending."))
    parts.append(
        _ordered_array(
            "SEVERITY_ORDER", vocab.SEVERITY_ORDER, "Severity", "Ascending severity order."
        )
    )
    parts.append(
        _union("VerifierVerdict", vocab.VERIFIER_VERDICTS, "What the independent verifier decided.")
    )
    parts.append(
        _ordered_array(
            "VERIFIER_VERDICTS",
            vocab.VERIFIER_VERDICTS,
            "VerifierVerdict",
            "Every verifier verdict, for runtime membership checks.",
        )
    )
    parts.append(
        _record(
            "VERIFIER_VERDICT_HUMAN",
            vocab.VERIFIER_VERDICT_HUMAN,
            "What a human reads for each verifier verdict. The browser rendered the raw token.",
        )
    )
    parts.append(
        _union("SafetyVerdict", vocab.SAFETY_VERDICTS, "What the safety constitution decided.")
    )
    parts.append(
        _ordered_array(
            "SAFETY_VERDICTS",
            vocab.SAFETY_VERDICTS,
            "SafetyVerdict",
            "Every safety verdict, for runtime membership checks.",
        )
    )
    parts.append(
        _record(
            "SAFETY_VERDICT_HUMAN",
            vocab.SAFETY_VERDICT_HUMAN,
            "What a human reads for each safety verdict.",
        )
    )
    parts.append(
        _record(
            "INDEPENDENT_VERIFICATION_HUMAN",
            vocab.INDEPENDENT_VERIFICATION_HUMAN,
            "What a human reads for the second verifier's outcome. 'not_run' is not a failure.",
        )
    )
    parts.append(
        _record(
            "PROVENANCE_HUMAN",
            vocab.PROVENANCE_HUMAN,
            "Where a proposed value came from, in words rather than implementation tokens.",
        )
    )
    parts.append(
        _union(
            "Rung",
            vocab.RUNG_ORDER,
            "The epistemic ladder, weakest to strongest. Perceptual intensity is monotonic in it.",
        )
    )
    parts.append(
        _ordered_array(
            "RUNG_ORDER",
            vocab.RUNG_ORDER,
            "Rung",
            "Weakest to strongest. Index order is meaningful and load-bearing.",
        )
    )

    return "\n".join(parts)


_TYPING_IMPORTS: Final[frozenset[str]] = frozenset({"Final", "Literal", "annotations"})


def _public_module_names() -> set[str]:
    """Return every public top-level name defined in ``dataforge.domain.vocabulary``."""
    return {
        name for name in vars(vocab) if not name.startswith("_") and name not in _TYPING_IMPORTS
    }


def _data_constants() -> dict[str, object]:
    """Return every data constant in the vocabulary module, keyed by name.

    Derived from ``vars(vocab)`` rather than ``vocab.__all__`` alone so a public constant
    omitted from ``__all__`` cannot escape the projection-coverage check.
    """
    return {
        name: value
        for name in sorted(_public_module_names())
        if isinstance(value := getattr(vocab, name), frozenset | tuple | dict | set | list)
    }


def _projection_coverage_errors(rendered: str) -> list[str]:
    """Refuse a vocabulary constant that is neither projected nor declared unprojected.

    This is the population check, and it is deliberately separate from the byte-for-byte
    staleness check in :func:`main`. They have different scopes: staleness asks whether the two
    sides agree about what was projected, coverage asks whether everything that should have been
    projected was. Conflating them is what let the frozen population resolve by omission -- the
    byte compare passes the moment you regenerate, whatever was left out.

    Returns:
        One error string per unaccounted-for constant or ``__all__`` omission, in both directions.
    """
    errors: list[str] = []
    public_names = _public_module_names()
    exported_names = set(vocab.__all__)
    for missing_export in sorted(public_names - exported_names):
        errors.append(
            f"vocabulary.{missing_export} is a public symbol in dataforge/domain/vocabulary.py "
            "but is omitted from __all__. Add it to __all__ so the module's public surface and "
            "the projection gate agree."
        )
    for phantom_export in sorted(exported_names - public_names):
        errors.append(
            f"vocabulary.__all__ lists {phantom_export!r}, which is not a public symbol in "
            "dataforge/domain/vocabulary.py."
        )
    constants = _data_constants()
    projected = {name for name in constants if f"export const {name}" in rendered}

    unaccounted = sorted(set(constants) - projected - set(_UNPROJECTED))
    for name in unaccounted:
        errors.append(
            f"vocabulary.{name} is exported by dataforge/domain/vocabulary.py but is neither "
            "projected into TypeScript nor listed in _UNPROJECTED. Project it in render(), or "
            "add it to _UNPROJECTED with the reason it must not cross into the browser."
        )

    for name in sorted(set(_UNPROJECTED) - set(constants)):
        errors.append(
            f"_UNPROJECTED names {name!r}, which is not a data constant exported by "
            "dataforge/domain/vocabulary.py. An exemption for something that no longer exists "
            "hides the next real omission behind stale bookkeeping."
        )

    for name in sorted(projected & set(_UNPROJECTED)):
        errors.append(
            f"vocabulary.{name} is listed in _UNPROJECTED and is also projected. The exemption "
            "and the projection disagree; delete whichever one is wrong."
        )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="fail if the target is stale")
    group.add_argument("--write", action="store_true", help="regenerate the target")
    args = parser.parse_args()

    rendered = render()

    # Checked before --write as well as before --check, so regenerating cannot be the act that
    # buries an omission.
    coverage_errors = _projection_coverage_errors(rendered)
    if coverage_errors:
        print("INCOMPLETE PROJECTION:")
        for error in coverage_errors:
            print(f"  - {error}")
        return 1

    if args.write:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"wrote {TARGET.relative_to(PROJECT_ROOT)}")
        return 0

    if not TARGET.exists():
        print(f"MISSING: {TARGET.relative_to(PROJECT_ROOT)} has never been generated.")
        print("Run: python scripts/ci/generate_domain_vocabulary.py --write")
        return 1

    current = TARGET.read_text(encoding="utf-8")
    if current != rendered:
        print(
            f"STALE: {TARGET.relative_to(PROJECT_ROOT)} does not match "
            "dataforge/domain/vocabulary.py."
        )
        print("The browser and the engine would disagree about the trust vocabulary.")
        print("Run: python scripts/ci/generate_domain_vocabulary.py --write")
        return 1

    print(
        f"Domain vocabulary parity verified (TypeScript matches Python). "
        f"{len(_data_constants()) - len(_UNPROJECTED)} constants projected, "
        f"{len(_UNPROJECTED)} deliberately withheld."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
