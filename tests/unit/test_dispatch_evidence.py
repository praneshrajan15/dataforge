"""Attack evidence, scope and recovery through the real offline CSV receiver."""

import csv
import hashlib
import json
from copy import deepcopy

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from dataforge import approved_batch, evidence
from dataforge.cli import app


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def signed(key, body):
    return {"body": body, "signature": key.sign(encode(body)).hex()}


def public(key):
    return key.public_key().public_bytes_raw().hex()


BASE = b'caseID,day,kind,site,result,serial\r\n01,4,A,x,,"007"\r\n02,5,B,x,NA,009\r\n'
RULE = "From 1 until 9 for all, take result from roster."
ASSIGN = "from,until,site,result\n1,5,x,Blue\n5,9,x,NA\n"
POWER = "history, notices, decisions, readings, calibrations"


class Dispatch:
    """A steward and a separate publisher. No approval is inferred from a page."""

    def __init__(self, folder):
        self.target, self.grant, self.sources = (
            folder / name for name in ("a.csv", "permission", "materials")
        )
        self.args = self.target, self.grant, self.sources
        self.target.write_bytes(BASE)
        self.root, self.desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.issue()

    def issue(self, *, effects=("fill",), previous=None, edition=1, limit=50, expires=10):
        permit = {
            "v": 1,
            "target": str(self.target),
            "source_sha256": sha(self.target.read_bytes()),
            "reader": "gate",
            "column": "result",
            "root": public(self.root),
            "effects": list(effects),
            "previous": previous,
            "edition": edition,
            "as_of": 8,
            "expires": expires,
            "limit": limit,
        }
        self.grant.write_bytes(encode(permit))
        self.edition = edition

    def doc(self, name, text, *, signer=None, recorded=8, column="result"):
        signer = signer or self.desk
        return signed(
            signer,
            {
                "issuer": public(signer),
                "edition": self.edition,
                "column": column,
                "reader": "gate",
                "recorded": recorded,
                "name": name,
                "text": text,
            },
        )

    def publish(
        self,
        policy=RULE,
        history=ASSIGN,
        *,
        more=(),
        delivered=(),
        required=None,
        powers=POWER,
        cutoff=8,
        until=10,
        other=(),
    ):
        pages = [self.doc("terms", policy), self.doc("roster", history), *more]
        text = (
            "Identify records by caseID and date them by day.\n"
            f"{public(self.desk)} may issue {powers} through {until}."
        )
        if required is not None:
            ids = ", ".join(sha(encode(p["body"])) for p in required) or "none"
            text += f"\nAll appeals decisions must be registered here. Through {cutoff} we recorded {ids}."
        independent = [
            {k: v for k, v in row.items() if k != "result"}
            for row in csv.DictReader(BASE.decode().splitlines())
        ]
        charter = {
            "anchors": sha(encode(independent)),
            "edition": self.edition,
            "reader": "gate",
            "column": "result",
            "as_of": 8,
            "text": text,
            "files": [sha(encode(p["body"])) for p in pages],
        }
        packet = {"charter": signed(self.root, charter), "materials": [*pages, *delivered, *other]}
        self.sources.write_bytes(encode(packet))
        return packet

    def plan(self):
        return evidence.plan(*self.args)

    def apply(self):
        return evidence.apply(*self.args, self.plan()["digest"])


def test_closed_case_membership_and_selective_progress(tmp_path):
    d = Dispatch(tmp_path)
    terms = (
        "From 1 until 9 for kind=A, result is optional unless appeals.\n"
        "From 1 until 9 for kind=B, take result from roster."
    )
    choice = d.doc("election", "Decisions for appeals\nfrom,until,caseID,result\n1,8,01,Gold\n")
    fake = d.doc("copy", choice["body"]["text"])
    for delivered, required, through in [
        ([], None, 8),
        ([], [choice], 8),
        ([fake], [choice], 8),
        ([choice], [choice], 7),
        ([choice, fake], [choice, fake], 8),
    ]:
        d.publish(terms, delivered=delivered, required=required, cutoff=through)
        a, b = d.plan()["decisions"]
        assert a["action"] == "hold" and b["action"] == "preserve"
    d.publish(terms, required=[])
    assert d.plan()["decisions"][0]["action"] == "preserve"
    d.publish(terms, delivered=[choice, choice], required=[choice])
    assert d.plan()["decisions"][0]["new"] == "Gold"
    d.publish(
        "From 1 until 9 for kind=A, take result from roster.\n"
        "From 1 until 9 for kind=B, leave result blank unless appeals.",
        required=[choice],
    )
    proof = d.plan()
    assert proof["inquiries"][0]["affected"] == ["02"]
    assert [x["action"] for x in proof["decisions"]] == ["repair", "hold"]
    receipt = d.apply()
    assert d.target.read_bytes() == BASE.replace(b"x,,", b"x,Blue,")
    evidence.undo(d.target, receipt["txn_id"], receipt["head"])
    assert d.target.read_bytes() == BASE


def test_history_links_ambiguity_gap_and_missing_keys(tmp_path):
    d = Dispatch(tmp_path)
    link = d.doc("sites", "from,until,site,district\n1,9,x,R\n")
    rule = "From 1 until 9 for district=R, take result from roster."
    disputed = d.doc("sites", "from,until,site,district\n1,9,x,T\n")
    d.publish(rule, more=[link, disputed])
    assert "overlapping" in d.plan()["decisions"][0]["reason"]
    d.publish(more=[link, disputed])
    assert d.plan()["decisions"][0]["new"] == "Blue"
    d.publish(rule, ASSIGN.replace("site", "district").replace(",x,", ",R,"), more=[link])
    assert [x["new"] for x in d.plan()["decisions"]] == ["Blue", "NA"]
    for history in [
        ASSIGN.replace("1,5", "1,4"),
        ASSIGN + "4,5,x,Gold\n",
        ASSIGN.replace("site", "district"),
    ]:
        d.publish(history=history)
        assert d.plan()["decisions"][0]["action"] == "hold"
    d.publish(RULE + "\nFrom 1 until 7 for kind=A, leave result blank.")
    assert "conflicting" in d.plan()["decisions"][0]["reason"]
    d.publish("From 1 until 9 for all, take result from roster if reliable.")
    assert "unsupported" in d.plan()["decisions"][0]["reason"]
    d.publish(history=ASSIGN.replace("site", "result"))
    with pytest.raises(ValueError):
        d.plan()


def test_authority_expiry_budget_and_copied_notices(tmp_path):
    d = Dispatch(tmp_path)
    intruder = Ed25519PrivateKey.generate()
    late = d.doc("Board", RULE, recorded=9)
    other = d.doc("Board", RULE, column="serial")
    rogue = d.doc("Board", "From 1 until 9 for all, leave result blank.", signer=intruder)
    packet = d.publish(other=[late, other, rogue])
    assert len(d.plan()["excluded"]) == 3
    packet["charter"] = signed(intruder, packet["charter"]["body"])
    d.sources.write_bytes(encode(packet))
    with pytest.raises(ValueError, match="charter"):
        d.plan()
    for options in ({"until": 7}, {"powers": "history"}, {"more": [late]}):
        d.publish(**options)
        with pytest.raises(ValueError):
            d.plan()
    d.publish()
    for limits in ({"limit": 1}, {"expires": 7}):
        d.issue(**limits)
        with pytest.raises(ValueError):
            d.plan()


def test_reject_modified_path_forged_conclusion_and_stale_source(tmp_path):
    d = Dispatch(tmp_path)
    packet = d.publish()
    good = d.plan()
    assert evidence.verify(*d.args, good) == good
    for field, value in [("citations", []), ("new", "Gold"), ("row", False)]:
        forged = deepcopy(good)
        forged["decisions"][0][field] = value
        with pytest.raises(ValueError):
            evidence.verify(*d.args, forged)
    forged = deepcopy(good)
    forged["decisions"].pop()
    with pytest.raises(ValueError):
        evidence.verify(*d.args, forged)
    packet["materials"][0]["body"]["text"] = RULE.replace("roster", "copy")
    d.sources.write_bytes(encode(packet))
    with pytest.raises(ValueError):
        evidence.apply(*d.args, good["digest"])
    d.publish()
    d.target.write_bytes(BASE.replace(b"007", b"008"))
    with pytest.raises(ValueError):
        evidence.apply(*d.args, good["digest"])
    assert b"008" in d.target.read_bytes()
    d.target.write_bytes(BASE.replace(b",x,", b",y,"))
    d.issue()
    with pytest.raises(ValueError, match="Uncertified"):
        d.plan()


def test_precise_measurement_needs_permission_and_all_conditions(tmp_path):
    d = Dispatch(tmp_path)
    original = BASE.replace(b"x,,", b"x,250.0,").replace(b"x,NA,", b"x,250.0,")
    d.target.write_bytes(original)
    d.issue()
    terms = "From 1 until 9 for all, calculate result in kg from gauge."
    readings = "from,until,caseID,instrument,lot,unit,raw,rate\n1,9,01,G,L,kg,250,1\n1,9,02,G,L,kg,250,10\n"
    scale = "from,until,instrument,lot,unit,factor,uncertainty,tolerance,places\n1,9,G,L,kg,0.1,0.01,0.02,1\n"

    def prepare(raw, calibration):
        d.publish(terms, more=[d.doc("gauge", raw), d.doc("meter", calibration)])
        return d.plan()["decisions"]

    assert prepare(readings, scale)[0]["action"] == "hold"
    d.issue(effects=["replace"])
    for bad in ["1,4,G", "1,9,H", "1,9,G,M", "1,9,G,L,lb"]:
        assert (
            prepare(
                readings,
                scale.replace(
                    "1,9,G,L,kg",
                    bad + ",L,kg"
                    if bad.count(",") == 2
                    else bad + ",kg"
                    if bad.count(",") == 3
                    else bad,
                ),
            )[0]["action"]
            == "hold"
        )
    assert prepare(readings, scale.replace("0.01", "0.03"))[0]["action"] == "hold"
    assert prepare(readings.replace("250,1\n", "250.01,1\n"), scale)[0]["action"] == "hold"
    assert prepare(readings.replace("250,1\n", "250,0\n"), scale)[0]["action"] == "hold"
    a, b = prepare(readings, scale)
    assert a["new"] == "25.0" and b["action"] == "preserve"
    receipt = d.apply()
    with d.target.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["result"] for r in rows] == ["25.0", "250.0"]
    assert [r["serial"] for r in rows] == ["007", "009"]
    evidence.undo(d.target, receipt["txn_id"], receipt["head"])
    assert d.target.read_bytes() == original


def test_amendments_need_predecessor_and_distinct_authority(tmp_path):
    d = Dispatch(tmp_path)
    d.publish()
    first = d.apply()
    monday = d.target.read_bytes()
    parent = {k: first[k] for k in ("txn_id", "head")}
    d.issue(edition=2, effects=["replace"])
    d.publish(history=ASSIGN.replace("Blue", "Red"))
    with pytest.raises(ValueError, match="predecessor"):
        d.plan()
    d.issue(previous=parent, edition=2, effects=["replace"])
    assert d.plan()["decisions"][0]["action"] == "hold"
    d.issue(previous=parent, edition=2, effects=["amend"])
    second = d.apply()
    assert b"Red" in d.target.read_bytes()
    assert evidence.status(d.target, first["txn_id"])["plan"] == first["plan"]
    assert second["plan"]["previous"] == parent
    changed = tmp_path / ".evidence-state" / "approved-batches" / (second["txn_id"] + ".json")
    intact = changed.read_bytes()
    tampered = json.loads(intact)
    proof = json.loads(tampered["source_authorization"]["decisions_json"])
    proof["decisions"][0]["new"] = "Gold"
    tampered["source_authorization"]["decisions_json"] = encode(proof).decode()
    changed.write_bytes(encode(tampered))
    with pytest.raises(ValueError, match="decisions have changed"):
        evidence.status(d.target, second["txn_id"])
    changed.write_bytes(intact)
    with pytest.raises(ValueError):
        evidence.undo(d.target, **parent)
    evidence.undo(d.target, second["txn_id"], second["head"])
    assert d.target.read_bytes() == monday
    d.target.write_bytes(monday + b"\n")
    with pytest.raises(ValueError):
        evidence.undo(d.target, **parent)
    assert d.target.read_bytes() == monday + b"\n"


def test_rename_rechecks_grant_and_generic_caller_cannot_bypass(tmp_path, monkeypatch):
    d = Dispatch(tmp_path)
    d.publish()
    good = d.plan()
    txn = evidence.batch_id(d.target, good)
    original = approved_batch.atomic_write_bytes

    def revoke(path, content):
        if path == d.target:
            d.issue(effects=[])
        original(path, content)

    monkeypatch.setattr(approved_batch, "atomic_write_bytes", revoke)
    assert evidence.apply(*d.args, good["digest"])["status"] == "unresolved"
    assert evidence.status(d.target, txn)["status"] == "unresolved"
    assert d.target.read_bytes() == BASE
    with pytest.raises(ValueError, match="evidence workflow"):
        approved_batch.execute_approved_batch(txn, state_root=tmp_path / ".evidence-state")


def test_lost_acknowledgement_stays_unresolved_across_restart(tmp_path, monkeypatch):
    d = Dispatch(tmp_path)
    d.publish()
    original = approved_batch._save_record

    def interrupt(path, record):
        if record["status"] == "applied":
            raise OSError("lost acknowledgement")
        original(path, record)

    monkeypatch.setattr(approved_batch, "_save_record", interrupt)
    receipt = d.apply()
    assert receipt["status"] == "unresolved"
    assert b"Blue" in d.target.read_bytes()
    status = CliRunner().invoke(app, ["evidence", "status", str(d.target), receipt["txn_id"]])
    assert status.exit_code == 1
    result = json.loads(status.stdout)
    assert (
        result["status"] == "unresolved"
        and result["observed_sha256"] == result["intended_after_sha256"]
    )
    d.issue(edition=2)
    with pytest.raises(ValueError, match="Unconfirmed"):
        d.plan()


def test_constrained_queries_replay_and_failure(tmp_path):
    from dataforge.evidence.requests import choose

    d = Dispatch(tmp_path)
    choice = d.doc("election", "Decisions for appeals\nfrom,until,caseID,result\n1,8,01,Gold\n")
    fingerprint = sha(encode(choice["body"]))
    required = [choice]
    d.publish(RULE[:-1] + " unless appeals.", required=required)
    assert d.plan()["request_status"] == "request budget exhausted"
    grant = json.loads(d.grant.read_bytes())
    d.grant.write_bytes(encode(dict(grant, queries=1)))
    absent = d.plan()
    assert absent["queries"] == [fingerprint] and not absent["write"]
    folder = d.sources.with_suffix(".replies")
    folder.mkdir()
    reply = folder / (fingerprint + ".json")
    reply.write_bytes(encode(d.doc("wrong", choice["body"]["text"])))
    assert not d.plan()["write"]
    reply.write_bytes(encode(choice))
    preview = d.plan()
    assert preview["decisions"][0]["new"] == "Gold"
    reply.unlink()
    with pytest.raises(ValueError):
        evidence.apply(*d.args, preview["digest"])
    assert d.target.read_bytes() == BASE
    groups = [{"needs": ["a", "b"]}, {"needs": ["c"]}, {"needs": ["c"]}]
    assert choose(groups, 2)[0] == ["c"]
    assert "limit" in choose([{"needs": [str(i)]} for i in range(13)], 12)[1]


def test_second_derivation_and_explicit_erasure(tmp_path, monkeypatch):
    from dataforge.evidence import discovery

    d = Dispatch(tmp_path)
    d.issue(effects=["replace", "clear"])
    d.publish("From 1 until 9 for all, result is optional unless appeals.", required=[])
    assert [v["action"] for v in d.plan()["decisions"]] == ["preserve", "hold"]
    d.publish("From 1 until 9 for all, leave result blank.")
    d.issue(effects=["replace"])
    assert d.plan()["decisions"][1]["action"] == "hold"
    d.issue(effects=["replace", "clear"])
    receipt = d.apply()
    assert d.target.read_bytes() == BASE.replace(b",NA,", b',"",')
    with d.target.open(newline="") as stream:
        assert [row["result"] for row in csv.DictReader(stream)] == ["", ""]
    evidence.undo(d.target, receipt["txn_id"], receipt["head"])
    d.publish()
    d.issue()
    correct = discovery.decide

    def wrong(*args):
        result = correct(*args)
        result["new"] = "Gold"
        return result

    monkeypatch.setattr(discovery, "decide", wrong)
    with pytest.raises(ValueError, match="Unsupported value"):
        d.plan()
    assert d.target.read_bytes() == BASE


def test_known_assignment_is_a_positive_control(tmp_path):
    d = Dispatch(tmp_path)
    d.publish()
    planned = d.plan()
    review = tmp_path / "review.json"
    review.write_bytes(encode(planned))
    run = CliRunner().invoke(app, ["evidence", "verify", *map(str, d.args), str(review)])
    assert run.exit_code == 0 and json.loads(run.stdout) == planned
    bad = json.loads(d.grant.read_bytes())
    d.grant.write_bytes(encode(bad).replace(b'"v":1', b'"v":1,"v":1'))
    with pytest.raises(ValueError, match="Duplicate"):
        d.plan()
