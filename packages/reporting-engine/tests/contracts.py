"""Hosted admission probes against the installed wheel."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from reporting_engine.admission import admit
from reporting_engine.discovery import infer
from reporting_engine.ports import Installation, impact, read, sign, table
from reporting_engine.services import inspect, render
from reporting_engine.understanding.discover import solve

check = TestCase()
cut = "2025-07-01"
before = "2025-06-29"
after = "2025-07-02"
history = [
    dict(a="A",b=before,c="2025-06-30",d="2300",e="7",f="0",reported="23"),
    dict(a="B",b=cut,c=after,d="4500",e="8",f="1",reported="45"),
    dict(a="C",b=cut,c=after,d="4600",e="5",f="0",reported="41"),
]
live = [dict(a="D",b=before,c=after,d="1000",e="2",f="0"),
        dict(a="E",b=cut,c=after,d="900",e="4",f="1")]
docs = [{"id":"rule","text":"The adjustment is effective from 2025-07-01."}]
offer = dict(id="correction",title="Effective date amendment",cost=1,delay=1,until=4,purpose="report")


def find(extra=(), menu=(), available=1, rows=live):
    return infer(rows, history, docs+list(extra), list(menu), available, 1, {})


uncertain = find()
scope = {"family":"dated invoice adjustments with exemption","period":"2025"}
admit(scope,uncertain,live,history,docs)
wrong = deepcopy(uncertain)
wrong["values"]["D"] = [8,8]
with check.assertRaises(ValueError):
    admit(scope,wrong,live,history,docs)
with check.assertRaises(ValueError):
    admit(dict(scope,family="another regime"),uncertain,live,history,docs)
assert uncertain["witness"] and uncertain["missing"]
assert uncertain["values"] == {"D":[8,10],"E":[9,9]}
assert len(uncertain["rules"]) == 2
assert find(menu=[offer]) == {"ask":"correction"}
for invalid in (dict(offer,purpose="other"),dict(offer,until=2),dict(offer,cost=2)):
    assert find(menu=[invalid]) == uncertain
assert find(menu=[offer],available=0) == uncertain
for clause,amount in (("Use the invoice date for this adjustment.",10),
                      ("The settlement date governs the adjustment.",8)):
    outcome = find([dict(id="basis",text=clause)])
    assert outcome["values"]["D"] == [amount,amount] and not outcome["missing"]
    assert set(outcome["citations"]) == {"basis","rule"}
assert "hold" in find(rows=live+live)
assert "hold" in find(rows=[dict(live[0],b=after,c=before), live[1]])
assert "hold" in find([dict(id="other",text="The adjustment is effective from 2025-07-02.")])
assert impact(uncertain["values"],[dict(key="D",id="P",threshold=9,outcome=True)])=={"P":"uncertain"}

key = Ed25519PrivateKey.generate()
grant = sign(key,dict(until=4,rights=["read"]))
tampered = deepcopy(grant)
tampered["body"]["rights"].append("publish")
with check.assertRaises(InvalidSignature):
    read(tampered,key.public_key().public_bytes_raw().hex())
lab = Installation.__new__(Installation)
lab.grant = dict(grant["body"],**{"from":0})
lab.db = Mock()
for now,revoked,right in [(4,False,"read"),(1,True,"read"),(1,False,"publish")]:
    lab.db.execute.return_value.fetchone.return_value = (now,revoked)
    with check.assertRaises(ValueError):
        lab.time(right)
with check.assertRaises(ValueError):
    lab.page({"url":"https://publications.invalid/../elsewhere"})
with check.assertRaises(ValueError):
    table(None,1,"Ledger",{"csv":"a,a\n1,2\n"})
files = render(["csv","sql"],uncertain["values"])
inspect(files,uncertain["values"])
files["csv"] = files["csv"].replace("8,10","8,8")
with check.assertRaises(ValueError):
    inspect(files,uncertain["values"])
print("installed inference, authority, evidence, ambiguity and reader probes passed")

# A current lookup can return a complete policy even when the underlying
# archive had no mandate at activation. Preserve the original hold precisely.
material = {
    "recipient": "Group",
    "period": 3,
    "end": 31,
    "menu": [],
    "tables": {
        "units": [["ticket", "branch", "admitted", "ended", "flag"], ["a", "A", 1, 34, 0]],
        "origins": [["sender", "departed", "outcome"]],
        "cases": [["opened", "present", "counted"]],
    },
    "registrar": "registrar",
    "powers": {"Group": ["owner"]},
    "papers": [
        {"issuer": "registrar", "id": "seal", "text": "Roster sealed. Dispatch journal closed."},
        {
            "issuer": "owner",
            "id": "book_rule",
            "text": "Policy for Group from 3: count sites where present.",
        },
    ],
    "directory": {"rules": {}},
    "decision_due": 2,
    "due": 2,
    "horizon": 2,
    "answers": {},
    "prior": [],
    "now": 0,
    "budget": 2,
}
before = deepcopy(material)
check.assertEqual(solve(material, {}), {"hold": "missing authority"})
check.assertEqual(before, material)
direct = solve({**material, "directory": {}}, {})
check.assertEqual(direct.get("claims", {}).get("siteA"), [1], direct)
lab.db.execute.return_value.fetchone.return_value = None
with check.assertRaisesRegex(ValueError, "missing required database record"):
    lab.time("read")
print("installed investigation preserved the missing mandate and rejected a missing clock")
