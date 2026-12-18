"""Closed invoice admission against proposals from the installed wheel."""
from copy import deepcopy
from unittest import TestCase

from reporting_engine.admission import admit
from reporting_engine.discovery import infer

check = TestCase()
grant = {"family": "dated invoice adjustments with exemption", "period": "2025",
         "interpretation": "invoice-closed-v1"}
cut = "2025-07-01"
early = "2025-06-29"
late = "2025-07-02"
past = [
    dict(a="A", b=early, c="2025-06-30", d="2300", e="7", f="0", reported="23"),
    dict(a="B", b=cut, c=late, d="4500", e="8", f="1", reported="45"),
    dict(a="C", b=cut, c=late, d="4600", e="5", f="0", reported="41"),
]
now = [dict(a="D", b=early, c=late, d="3700", e="7", f="0")]
dates = [{"id": "term", "text": "The adjustment is effective from 2025-07-01."}]
issue = {"id": "first", "text": "Use the invoice date for this adjustment."}
paid = {"id": "last", "text": "The settlement date governs the adjustment."}


def propose(docs: list, rows: list = now, history: list = past) -> dict:
    """Retain the ordinary proposer as an independent target of the checks."""
    return infer(rows, history, docs, [], 0, 1, {})


uncertain = propose(dates)
admit(grant, uncertain, now, past, dates)
assert uncertain["values"] == {"D": [30, 37]}
for event, expected in ((issue, 37), (paid, 30)):
    fixed = propose(dates + [event])
    admit(grant, fixed, now, past, dates + [event])
    assert fixed["values"] == {"D": [expected, expected]}
    with check.assertRaises(ValueError):
        admit(grant, uncertain, now, past, dates + [event])
    with check.assertRaises(ValueError):
        admit(grant, dict(fixed, citations=["term"]), now, past, dates)
with check.assertRaises(ValueError):
    admit(grant, uncertain, now, past, dates + [issue, paid])
with check.assertRaises(ValueError):
    admit(dict(grant, interpretation="unknown"), uncertain, now, past, dates)
for clause in (
    "The settlement date governs the adjustment except at the port.",
    "Use the invoice date for this adjustment. See the missing annex for reversals.",
    "The delivery date governs the adjustment, not the invoice date.",
    "Subject to a contrary instruction in Appendix 3.",
    "For reference only. Office closed on Sundays. Use the posting date.",
):
    with check.assertRaises(ValueError):
        admit(grant, uncertain, now, past, dates + [{"id": "extra", "text": clause}])
for wrong in (
    dict(uncertain, proof={"historical_keys": ["A", "B"]}),
    dict(uncertain, proof=propose(dates + [paid])["proof"]),
    dict(uncertain, missing="Always choose issue."),
    dict(uncertain, witness=dict(uncertain["witness"], reserve=0)),
    dict(uncertain, citations=["term", "term"]),
    dict(uncertain, rules=uncertain["rules"] * 2),
):
    with check.assertRaises(ValueError):
        admit(grant, wrong, now, past, dates)
# The current number is invariant. Claiming a unique reusable policy still fails.
today = [dict(now[0], c="2025-06-30")]
stable = propose(dates, today)
admit(grant, stable, today, past, dates)
assert stable["values"] == {"D": [37, 37]}
minimal = {"historical_keys": ["A", "B", "C"]}
with check.assertRaises(ValueError):
    admit(grant, dict(stable, rules=stable["rules"][:1], proof=minimal, missing="", witness={}),
          today, past, dates)
# A zero adjustment can be expressed using either event on the unrestricted pair.
ordinary = [*past[:2], dict(past[2], reported="46")]
zero = propose(dates, now, ordinary)
alternative = deepcopy(zero)
alternative["rules"][0].update(basis="settled", waiver=True)
admit(grant, alternative, now, ordinary, dates)
print("Verified complete branch sets, controls, counterexamples and equivalent rules")
