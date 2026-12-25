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


class Inspection(Dispatch):
    def prepare(
        self,
        *,
        choice=False,
        budget=2,
        cost=1,
        scope=None,
        edition=1,
        previous=None,
        effects=("fill",),
    ):
        self.issue(edition=edition, previous=previous, effects=effects, expires=14)
        terms = "From 1 until 9 for kind=B, take result from roster.\n"
        if choice:
            terms += (
                "From 1 until 9 for kind=A and flag=Y, take result from roster unless appeals.\n"
                "From 1 until 9 for kind=A and flag=N, leave result blank."
            )
        else:
            terms += "From 1 until 9 for kind=A, take result from roster."
        register = self.doc(
            "court", "Decisions for appeals\nfrom,until,caseID,result\n1,8,01,Gold\n"
        )
        primary = self.doc(
            "links" if choice else "roster",
            "from,until,kind,flag\n1,9,A,Y\n" if choice else "from,until,kind,result\n1,9,A,Blue\n",
        )
        packet = self.publish(
            terms,
            "from,until,kind,result\n1,9,B,NA\n",
            more=[primary],
            required=[register] if choice else None,
        )
        packet["materials"].pop()
        charter = packet["charter"]["body"]
        folder = self.sources.with_suffix(".replies")
        folder.mkdir(exist_ok=True)
        self.pages = []
        terms = {}
        for n, page in enumerate([primary, register] if choice else [primary]):
            key = sha(encode(page["body"]))
            self.pages.append(key)
            terms[key] = {
                "scope": ({} if n else {"kind": "A"} if scope is None else scope),
                "cost": cost,
                "firm": True,
            }
            (folder / (key + ".json")).write_bytes(encode(page))
        charter["catalog"] = terms
        packet["charter"] = signed(self.root, charter)
        self.sources.write_bytes(encode(packet))
        permit = json.loads(self.grant.read_bytes())
        permit.update(
            v=2,
            available=list(terms),
            budget=budget,
            queries=3,
            capture_sha256=sha(self.sources.read_bytes()),
        )
        self.grant.write_bytes(encode(permit))
        self.clock = self.grant.with_suffix(".clock")
        self.clock.write_bytes(b"8")
        return folder


def test_primary_then_exception_and_sealed_replay(tmp_path):
    from dataforge.evidence import inquiry

    d = Inspection(tmp_path)
    folder = d.prepare(choice=True)
    with pytest.raises(ValueError):
        d.plan()
    plan = inquiry.collect(*d.args)
    assert plan["queries"] == d.pages and plan["spent"] == 2
    assert [step["gain"] for step in plan["search"]["lessons"]] == [0, 1]
    # The first page reveals the governing register. Credit the whole path once.
    chains = plan["search"]["chains"]
    assert chains["censored"] == 0
    assert len(chains["observed"]) == 1
    chain = chains["observed"][0]
    assert chain["signals"]["conditional"] and chain["signals"]["register"]
    assert chain["verified"] == chain["total"] == 1
    assert [r["new"] for r in plan["decisions"]] == ["Gold", "NA"]
    for key in d.pages:
        (folder / (key + ".json")).unlink()
    assert inquiry.collect(*d.args) == inquiry.replay(*d.args) == plan
    receipt = inquiry.apply(*d.args, plan["digest"])
    with d.target.open(newline="") as stream:
        assert [r["result"] for r in csv.DictReader(stream)] == ["Gold", "NA"]
    assert evidence.undo(d.target, receipt["txn_id"], receipt["head"])["status"] == "reverted"
    assert d.target.read_bytes() == BASE

    # A known register can be probed before an outstanding primary.
    # Its absence makes the primary alone insufficient for the affected row.
    folder = d.prepare(choice=True, edition=2)
    packet = json.loads(d.sources.read_bytes())
    terms = (
        "From 1 until 9 for kind=A, take result from roster unless appeals.\n"
        "From 1 until 9 for kind=B, take result from roster."
    )
    packet["materials"][0] = d.doc("terms", terms)
    charter = packet["charter"]["body"]
    charter["files"][0] = sha(encode(packet["materials"][0]["body"]))
    charter["catalog"][d.pages[1]]["firm"] = False
    packet["charter"] = signed(d.root, charter)
    d.sources.write_bytes(encode(packet))
    permit = json.loads(d.grant.read_bytes())
    permit["capture_sha256"] = sha(encode(packet))
    d.grant.write_bytes(encode(permit))
    (folder / (d.pages[1] + ".json")).unlink()
    blocked = inquiry.collect(*d.args)
    assert blocked["queries"] == [d.pages[1]] and blocked["spent"] == 1
    assert blocked["search"]["chains"] == {"observed": [], "censored": 1}
    assert blocked["search"]["steps"][0]["affected"] == ["01"]
    assert [r["action"] for r in blocked["decisions"]] == ["hold", "preserve"]
    assert d.target.read_bytes() == BASE


def test_unread_partition_substitution_and_disjoint_progress(tmp_path):
    from dataforge.evidence import inquiry

    d = Inspection(tmp_path)
    d.prepare(budget=0)
    plan = inquiry.collect(*d.args)
    assert [r["action"] for r in plan["decisions"]] == ["hold", "preserve"]
    assert not plan["queries"] and not plan["write"]
    d.prepare(edition=2, scope={})
    d.sources.with_suffix(".replies").joinpath(d.pages[0] + ".json").unlink()
    failed = inquiry.collect(*d.args)
    assert all(r["action"] == "hold" for r in failed["decisions"])
    assert failed["spent"] == 1 and inquiry.replay(*d.args) == failed
    folder = d.prepare(edition=3, choice=True)
    (folder / (d.pages[0] + ".json")).write_bytes((folder / (d.pages[1] + ".json")).read_bytes())
    with pytest.raises(ValueError, match="Substituted"):
        inquiry.collect(*d.args)
    with pytest.raises(ValueError, match="Interrupted"):
        inquiry.collect(*d.args)
    assert d.target.read_bytes() == BASE
    d.prepare(edition=4, scope={"kind": "B"})
    with pytest.raises(ValueError, match="partition"):
        inquiry.collect(*d.args)


def test_inquiry_clock_and_grant_rechecked_at_rename(tmp_path, monkeypatch):
    from dataforge.evidence import inquiry

    d = Inspection(tmp_path)
    d.prepare()
    plan = inquiry.collect(*d.args)
    original = approved_batch.atomic_write_bytes

    def expire(path, content):
        if path == d.target:
            d.clock.write_bytes(b"15")
        original(path, content)

    monkeypatch.setattr(approved_batch, "atomic_write_bytes", expire)
    result = inquiry.apply(*d.args, plan["digest"])
    assert result["status"] == "unresolved"
    assert d.target.read_bytes() == BASE


def test_partial_costs_and_record_integrity(tmp_path):
    from dataforge.evidence import inquiry

    d = Inspection(tmp_path)
    d.prepare(choice=True, cost=2, budget=3)
    from dataforge.evidence.discovery import reconstruct

    attempts = [{"id": p, "reply": None, "at": 8 + 2 * i} for i, p in enumerate(d.pages)]
    with pytest.raises(ValueError, match="budget"):
        reconstruct(*d.args, attempts=attempts)
    plan = inquiry.collect(*d.args)
    assert plan["spent"] == 2 and plan["queries"] == d.pages[:1]
    assert plan["decisions"][0]["action"] == "hold"
    path = next((tmp_path / ".evidence-state" / "inquiries").glob("*.json"))
    record = json.loads(path.read_bytes())
    record["attempts"].clear()
    path.write_bytes(encode(record))
    with pytest.raises(ValueError, match="head"):
        inquiry.collect(*d.args)


def test_reservation_survives_restart_without_second_charge(tmp_path, monkeypatch):
    from dataforge.evidence import inquiry

    d = Inspection(tmp_path)
    d.prepare()

    def interrupt(sources, ref):
        raise OSError("lost response")

    with pytest.raises(OSError):
        inquiry._acquire(*d.args, release=interrupt)
    with pytest.raises(ValueError, match="Interrupted"):
        inquiry.collect(*d.args)
    d.prepare(edition=2)
    previous = inquiry._save

    def stale(path, record):
        previous(path, record)
        if record["status"] == "reserved":
            d.grant.write_bytes(d.grant.read_bytes() + b" ")

    monkeypatch.setattr(inquiry, "_save", stale)
    with pytest.raises(ValueError, match="Changed"):
        inquiry._acquire(*d.args, release=interrupt)
    assert d.target.read_bytes() == BASE


def _contrast_transfers(folder, preferences):
    """Positive and adverse controls. The same preference can help or hurt."""
    from dataforge.evidence import inquiry

    for live in (True, False):
        desk = Dispatch(folder)
        policy = (
            "From 1 until 9 for kind=A, take result from roster.\n"
            "From 1 until 9 for kind=B, result is optional unless appeals."
        )
        event = desk.doc(
            "court",
            "Decisions for appeals\nfrom,until,caseID,result\n"
            + ("1,5,02,Gold\n" if live else "1,9,02,Gold\n"),
        )
        roster = "from,until,kind,result\n" + ("1,9,A,Blue\n" if live else "1,4,A,Blue\n")
        packet = desk.publish(policy, roster, required=[event])
        primary = packet["materials"].pop()
        pages = {sha(encode(p["body"])): p for p in (primary, event)}
        body = packet["charter"]["body"]
        body["catalog"] = {
            key: {"cost": 1, "firm": True, "scope": {"kind": "A"} if p is primary else {}}
            for key, p in pages.items()
        }
        packet["charter"] = signed(desk.root, body)
        for i, profile in enumerate(preferences):
            location = folder / f"trial-{live}-{i}"
            location.mkdir()
            d = Dispatch(location)
            d.root = desk.root
            d.issue(effects=["fill", "replace"])
            d.sources.write_bytes(encode(packet))
            permit = json.loads(d.grant.read_bytes())
            permit.update(
                v=2,
                queries=1,
                budget=1,
                available=list(pages),
                capture_sha256=sha(encode(packet)),
            )
            d.grant.write_bytes(encode(permit))
            d.grant.with_suffix(".clock").write_bytes(b"8")
            replies = d.sources.with_suffix(".replies")
            replies.mkdir()
            for name, page in pages.items():
                (replies / (name + ".json")).write_bytes(encode(page))
            outcome = inquiry.process(*d.args, profile=profile)
            assert outcome["plan"]["queries"] == [list(pages)[i]]
            assert outcome["plan"]["spent"] == 1
            if live == (i == 0):
                assert outcome["status"] == "applied"
                with d.target.open(newline="") as stream:
                    values = [r["result"] for r in csv.DictReader(stream)]
                assert values == (["Blue", "NA"] if live else ["", "Gold"])
                evidence.undo(d.target, outcome["txn_id"], outcome["head"])
            else:
                assert outcome["status"] == "held"
            assert d.target.read_bytes() == BASE


def test_learning_cannot_decide_or_carry_private_keys(tmp_path, monkeypatch):
    from dataforge.evidence import inquiry, strategy

    history = [
        {
            "size": 1,
            "cost": 1,
            "primary": i % 2 == 0,
            "firm": True,
            "success": True,
            "gain": int(i % 2 == 0),
        }
        for i in range(24)
    ]
    rules = strategy.discover(history)
    assert rules and rules[0] == {"when": {"primary": True}}
    adverse = [dict(e, gain=int(not e["primary"])) for e in history]
    assert strategy.discover(history + adverse[:12]) == []
    _contrast_transfers(tmp_path, (rules, strategy.discover(adverse)))
    for bad in [{"when": {"issuer": True}}, {"when": {"shared": "Gold"}}, {"execute": "write"}]:
        with pytest.raises(ValueError):
            strategy.validate([bad])
    d = Inspection(tmp_path)
    d.prepare(choice=True)
    plan = inquiry.collect(*d.args, profile=[{"when": {"primary": False}}])
    assert plan["decisions"][0]["new"] == "Gold"
    monkeypatch.setattr(inquiry, "evaluate", lambda *_: pytest.fail("learned during replay"))
    assert inquiry.replay(*d.args) == plan
    assert strategy.evaluate(history)["scores"][0][1] > 0
    terms = {"a": {"cost": 1, "firm": True}, "z": {"cost": 1, "firm": True}}
    packet = {"materials": [], "charter": {"body": {"files": ["z"], "catalog": terms}}}
    permit = {"available": ["a", "z"], "queries": 1, "limit": 2, "budget": 1, "expires": 9}
    open_plan = {"replies": {}, "spent": 0, "decisions": [{"needs": ["a"]}, {"needs": ["z"]}]}
    assert strategy.next_page(permit, packet, open_plan, rules, 8)[0] == "z"
    assert strategy.next_page(permit, packet, open_plan, rules, 8, disabled=0)[0] == "a"
    # If every route needs a second page, a single remaining tick buys nothing.
    open_plan["decisions"] = [{"needs": ["z"], "paths": [["a"], ["denied"]]}]
    assert strategy.next_page(permit, packet, open_plan, rules, 8) is None
    # Failure of the optional page would spare the second charge.
    permit.update(queries=2, budget=2, expires=10)
    terms["z"]["firm"] = False
    open_plan["decisions"] = [{"needs": ["a", "z"]}]
    first, reason = strategy.next_page(permit, packet, open_plan, [{"when": {"firm": True}}], 8)
    assert first == "z" and reason["mean_cost"] == 1.5
    # Only one of the two registers is affordable after the primary.
    # Two rows on the same page may need different registers.
    terms["z"]["firm"] = True
    terms["b"] = {"cost": 1, "firm": True}
    permit["available"].append("b")
    open_plan["decisions"] = [{"needs": ["z"], "paths": [["a"], ["b"]]}] * 2
    first, reason = strategy.next_page(permit, packet, open_plan, [], 8)
    assert first == "z" and reason["firm_sets"] == 1 and reason["mean_sets"] == 1.5
    # Try the uncertain register first. Either outcome leaves two slots
    # for the appropriate pair, whereas committing to a primary can strand us.
    terms["b"]["firm"] = False
    terms["c"] = {"cost": 1, "firm": True}
    permit.update(available=list(terms), queries=3, limit=3, budget=3, expires=11)
    open_plan["decisions"] = [{"needs": ["z"], "paths": [["b"]]}] * 3 + [{"needs": ["a", "c"]}]
    first, reason = strategy.next_page(permit, packet, open_plan, [], 8)
    assert first == "b" and reason["firm_sets"] == 1 and reason["mean_sets"] == 2
    open_plan.update(replies={"b": "unavailable"}, spent=1)
    assert strategy.next_page(permit, packet, open_plan, [], 9)[0] in ("a", "c")


def test_chain_feedback_is_bounded_and_retires_wrong_predictions(tmp_path, monkeypatch):
    from dataforge.evidence import chains, inquiry

    bad = {"signals": {"joint": True, "optional": True}, "total": 3, "verified": 0}
    good = {"signals": {"joint": True, "optional": False}, "total": 2, "verified": 2}
    episode = [bad, good]
    assert not chains.learn([episode, episode])["rules"]
    rules = chains.learn([episode] * 3)["rules"]
    assert rules == [{"when": {"optional": True}, "units": 3}]
    proxy = [
        dict(bad, signals={"optional": True, "register": True}),
        dict(good, signals={"optional": False, "register": False}),
    ]
    assert chains.learn([proxy] * 3)["rules"] == rules
    reversal = [dict(bad, verified=3), dict(good, verified=0)]
    assert chains.learn([episode, episode, reversal])["rules"] == []
    review = chains.adapt([reversal], rules)
    assert review["retired"] == [0] and not review["active"]

    # Exercise more than a full window in each of two opposing regimes.
    # The first split across the shift should reject both generalizations.
    history = [episode] * 16
    prior = chains.learn(history)["rules"]
    assert prior == [{"when": {"optional": True}, "units": 1}]
    assert not chains.learn(history + [reversal] * 6)["rules"]
    later = history + [reversal] * 16
    assert chains.learn(later) == chains.learn([reversal] * 16)
    shifted = chains.adapt(later, prior)
    assert shifted["retired"] == [0]
    assert shifted["active"] == [{"when": {"optional": False}, "units": 1}]
    assert chains.weights([bad["signals"], good["signals"]], shifted["active"]) == [8, 1]
    # Censored episodes expire local support without disproving an import.
    unobserved = chains.adapt(later + [[]] * 16, prior)
    assert not unobserved["local"]["rules"] and unobserved["active"] == prior

    for invalid in (
        {"when": {"primary": True}, "units": False},
        {"when": {"issuer": False}, "units": 3},
        {"when": {"long": "NA"}, "units": 3},
        {"when": {"joint": True}, "units": 0},
        {"when": {"existing": True}, "units": 3, "answer": "Gold"},
    ):
        with pytest.raises(ValueError):
            chains.validate([invalid])
    d = Inspection(tmp_path)
    d.prepare(choice=True)
    plan = inquiry.collect(*d.args, chain_rules=rules)
    assert plan["search"]["chain_review"]["active"] == rules
    assert plan["decisions"][0]["new"] == "Gold"
    monkeypatch.setattr(chains, "learn", lambda *_: pytest.fail("retrained while verifying"))
    assert inquiry.replay(*d.args) == plan
    stale = deepcopy(plan)
    stale["search"]["chains"]["observed"][0]["verified"] = 0
    stale.pop("digest")
    with pytest.raises(ValueError):
        inquiry.apply(*d.args, sha(encode(stale)))
    assert d.target.read_bytes() == BASE


def test_chain_estimates_guide_complete_sets_without_inventing_evidence():
    from dataforge.evidence import forks, strategy

    # A complete register can name a missing page outside the paid inventory.
    missing = {"needs": ["absent"], "old": "", "citations": []}
    book = {"files": [], "catalog": {p: {"firm": True, "cost": 1} for p in "ab"}}
    public = {"charter": {"body": book}, "materials": []}
    pending = [missing, dict(missing, needs=["a"]), dict(missing, needs=["b"])]
    assert forks.options(public, {"decisions": pending, "replies": {}}) == {
        "a": "register",
        "b": "register",
    }

    assignment = {"lookup": 2, "measured": 0}
    reversal = {"lookup": 0, "measured": 3}
    rule = {"prefer": "lookup", "avoid": "measured"}
    assert forks.fit([assignment] * 3) == [rule]
    assert forks.fit([reversal] * 3) == [{"prefer": "measured", "avoid": "lookup"}]
    assert forks.fit([assignment, assignment, None]) == []
    assert forks.fit([assignment, assignment, reversal]) == []
    assert forks.fit([assignment, None, assignment]) == []
    assert forks.retired([{"pair_role": "lookup", "pair_miss": True}] + [{}] * 100) == {"lookup"}
    assert not forks.retired([{"pair_role": "lookup", "success": False}])
    for invalid in [
        [rule, rule],
        [rule, {"prefer": "measured", "avoid": "lookup"}],
        [dict(rule, prefer="customer")],
        [dict(rule, apply=True)],
        [dict(rule, avoid="lookup")],
    ]:
        with pytest.raises(ValueError):
            forks.validate(invalid)

    terms = {k: {"cost": 1, "firm": True} for k in "abcd"}
    packet = {"materials": [], "charter": {"body": {"files": ["a"], "catalog": terms}}}
    permit = {"available": list(terms), "queries": 2, "budget": 2, "limit": 3, "expires": 10}
    rows = [{"needs": ["a"], "paths": [["b"]]}] + [{"needs": ["c", "d"]}] * 2
    plan = {"decisions": rows, "replies": {}, "spent": 0}
    assert strategy.next_page(permit, packet, plan, [], 8)[0] in ("c", "d")
    selected, reason = strategy.next_page(permit, packet, plan, [], 8, estimates=[8, 3, 3])
    assert selected in ("a", "b") and reason["firm_eighths"] == 8
    permit["available"] = ["a", "c", "d"]
    assert strategy.next_page(permit, packet, plan, [], 8, estimates=[8, 3, 3])[0] in ("c", "d")

    # A partition can reveal different clauses for different rows. A
    # speculative register only becomes an option after the primary.
    permit["available"] = list(terms)
    terms["c"]["firm"] = False
    mixed = [{"needs": ["a"], "paths": [["b"], ["c"]]}] * 10
    plan["decisions"] = mixed + [{"needs": ["d"]}] * 4
    page, reason = strategy.next_page(permit, packet, plan, [], 8)
    assert page == "a" and reason["projection"] == "balanced clauses"
    assert reason["firm_sets"] == 5
    assert strategy.next_page(permit, packet, plan, [], 8, estimates=[2] * 10 + [8] * 4)[0] == "d"

    # Only one row has a citation to a primary just opened. Spend the
    # remaining slot elsewhere, unless the alternative is unavailable.
    terms["c"]["firm"] = True
    linked = [{"needs": ["c"], "citations": [["a", 2]]}]
    rows = linked + [{"needs": ["c"]}] * 3 + [{"needs": ["d"]}] * 2
    plan.update(decisions=rows, replies={"a": "delivered"}, spent=1)
    page, reason = strategy.next_page(permit, packet, plan, [], 9)
    assert page == "d" and "citation discount" in reason["projection"]
    permit["available"] = ["a", "c"]
    page, reason = strategy.next_page(permit, packet, plan, [], 9)
    assert page == "c" and reason["firm_sets"] == 1.75


def _supported(row, bought):
    needs = set(row["needs"])
    paths = row.get("paths") or [[]]
    return any(needs.union(path) <= bought for path in paths)


def _exact_first_page(permit, packet, plan, now, delivery=None, repairs=None):
    """Independent exhaustive search for a small all-firm instance."""
    terms = packet["charter"]["body"]["catalog"]
    remaining = [page for page in permit["available"] if page not in plan["replies"]]
    budget = min(permit["budget"] - plan["spent"], permit["expires"] - now)
    slots = min(permit["queries"], permit["limit"] - len(packet["materials"])) - len(
        plan["replies"]
    )
    weights = repairs if repairs is not None else [1] * len(plan["decisions"])

    def value(bought):
        supported = [i for i, row in enumerate(plan["decisions"]) if _supported(row, bought)]
        return (len(supported), sum(weights[i] for i in supported))

    def best(bought, left_slots, left_budget):
        current = value(bought)
        chosen = None
        chosen_value = current
        for page in remaining:
            cost = terms[page]["cost"]
            if page in bought or cost > left_budget or left_slots <= 0:
                continue
            nxt, _ = best(bought | {page}, left_slots - 1, left_budget - cost)
            if nxt > chosen_value or (
                nxt == chosen_value and chosen is not None and cost < terms[chosen]["cost"]
            ):
                chosen, chosen_value = page, nxt
        return chosen_value, chosen

    _, first = best(set(plan["replies"]), slots, budget)
    return first


def _assert_exact_first_page(permit, packet, plan, now, delivery=None, repairs=None):
    expected = _exact_first_page(permit, packet, plan, now, delivery=delivery, repairs=repairs)
    proposal = strategy_next(permit, packet, plan, now, delivery=delivery, repairs=repairs)
    assert proposal is not None and proposal[0] == expected


def strategy_next(permit, packet, plan, now, delivery=None, repairs=None):
    from dataforge.evidence import strategy

    return strategy.next_page(permit, packet, plan, [], now, delivery=delivery, repairs=repairs)


def test_terminal_yield_and_revelation(tmp_path):
    from dataforge.evidence import inquiry, routes, strategy

    example = {"measured": [3, 3], "election": [1, 4]}
    rules = routes.fit([example] * 3)
    assert rules == [{"role": "election", "units": 4}]
    assert not routes.fit([example, example, None])
    assert not routes.fit([example, example, {"measured": [0, 2], "election": [1, 4]}])
    paired = {"measured": [3, 3, 2, 3, 2], "election": [1, 4, 1, 1, 1]}
    assert routes.fit([paired] * 3) == [{"role": "election", "units": 7}]
    trade = {**paired, "measured": [3, 3, 2, 3, 0]}
    assert not routes.fit([paired, paired, trade])
    with pytest.raises(ValueError):
        routes.fit([example, paired])
    with pytest.raises(ValueError):
        routes.fit([{**paired, "measured": [1, 2, 1, 0, 1]}])
    for bad in ([True, 1], [2, 1], [0, 0], [0, 513], [1]):
        with pytest.raises(ValueError):
            routes.fit([{**example, "election": bad}])
    with pytest.raises(ValueError):
        routes.validate(rules * 2)
    with pytest.raises(ValueError):
        routes.validate([{"role": "election", "units": True}])

    # A register competes with a page that may reveal which register to buy.
    terms = {p: {"firm": True, "cost": 1} for p in "abc"}
    packet = {"materials": [], "charter": {"body": {"files": ["c"], "catalog": terms}}}
    permit = {"available": list(terms), "queries": 2, "budget": 2, "limit": 3, "expires": 10}
    rows = [{"needs": ["c"], "paths": [["a"], ["b"]]}] * 10 + [{"needs": ["a"]}]
    plan = {"decisions": rows, "replies": {}, "spent": 0}
    assert strategy.next_page(permit, packet, plan, [], 8)[0] == "a"
    question, event = strategy.next_page(permit, packet, plan, [], 8, delivery=0.5)
    assert question == "c" and event["mean_sets"] > 6
    permit["queries"] = 1
    plan["decisions"] = [{"needs": ["a"], "row": 0}, {"needs": ["b"], "row": 1}]
    for costs, expected in (([3, 6], "b"), ([6, 3], "a")):
        proposal = strategy.next_page(permit, packet, plan, [], 8, delivery=0.5, repairs=costs)
        assert proposal[0] == expected
    plan["decisions"].append({"needs": ["a"], "row": 2})
    proposal = strategy.next_page(permit, packet, plan, [], 8, delivery=0.5, repairs=[1, 8, 1])
    assert proposal[0] == "a"
    _assert_exact_first_page(permit, packet, plan, 8, delivery=0.5, repairs=[1, 8, 1])
    permit["queries"] = 1
    plan["decisions"] = [{"needs": ["a"], "row": 0}, {"needs": ["b"], "row": 1}]
    for costs in ([3, 6], [6, 3]):
        _assert_exact_first_page(permit, packet, plan, 8, delivery=0.5, repairs=costs)
    d = Inspection(tmp_path)
    d.prepare()
    with pytest.raises(ValueError):
        inquiry.collect(*d.args, route_rules=rules, pair_rules=[])
    preview = inquiry.collect(*d.args, route_rules=rules)
    assert preview["search"]["routes"]["rules"] == rules
    assert inquiry.collect(*d.args) == preview
    assert d.target.read_bytes() == BASE
    _check_standing_routes(tmp_path, d)


def _check_standing_routes(folder, issuer):
    from dataforge.evidence import inquiry

    policy = folder / "dispatch.json"
    binding = {"policy": str(policy), "business": "North", "workflow": "Delivery", "revision": 1}
    rights = {
        "business": "North",
        "workflow": "Delivery",
        "revision": 1,
        "root": public(issuer.root),
        "reader": "gate",
        "columns": ["result"],
        "learn": True,
        "inspect": True,
        "effects": ["fill"],
        "expires": 20,
        "retain": 10,
    }
    policy.write_bytes(encode(rights))
    policy.with_suffix(".receipts").write_bytes(b"[]")

    def export(name, edition, event):
        dest = folder / name
        dest.mkdir()
        d = Inspection(dest)
        d.root, d.desk = issuer.root, issuer.desk
        d.prepare(edition=edition)
        permit = json.loads(d.grant.read_bytes())
        permit["stream"] = dict(binding, event=event, release=8)
        d.grant.write_bytes(encode(permit))
        return d

    first = export("first", 1, "A")
    write = inquiry.process(*first.args, route_rules=[])
    assert write["status"] == "applied"
    duplicate = export("copy", 2, "A")
    with pytest.raises(ValueError, match="event"):
        inquiry.collect(*duplicate.args, route_rules=[])
    second = export("second", 2, "B")
    plan = inquiry.collect(*second.args, route_rules=[])
    assert plan["search"]["routes"]["episodes"] == 1
    ledger = policy.with_suffix(".receipts")
    events = ledger.read_bytes()
    entries = json.loads(events)
    entries[1]["release"] += 1
    ledger.write_bytes(encode(entries))
    with pytest.raises(ValueError, match="reservation"):
        inquiry.apply(*second.args, plan["digest"])
    ledger.write_bytes(events)
    policy.write_bytes(encode(dict(rights, inspect=False)))
    with pytest.raises(ValueError):
        inquiry.replay(*second.args)
    policy.write_bytes(encode(dict(rights, effects=[])))
    with pytest.raises(ValueError):
        inquiry.apply(*second.args, plan["digest"])
    assert second.target.read_bytes() == BASE
    policy.write_bytes(encode(dict(rights, learn=False)))
    revoked = export("third", 3, "C")
    assert inquiry.collect(*revoked.args, route_rules=[])["search"]["routes"]["episodes"] == 0
    denied = inquiry.process(*revoked.args, route_rules=[])
    assert denied["status"] == "applied"
    evidence.undo(first.target, write["txn_id"], write["head"])
    assert first.target.read_bytes() == BASE
    policy.write_bytes(encode(rights))
    later = export("later", 4, "D")
    assert inquiry.collect(*later.args, route_rules=[])["search"]["routes"]["episodes"] == 0
    evidence.undo(revoked.target, denied["txn_id"], denied["head"])
    assert revoked.target.read_bytes() == BASE
    foreign = export("other", 5, "E")
    policy.write_bytes(encode(dict(rights, business="Other")))
    with pytest.raises(ValueError):
        inquiry.collect(*foreign.args, route_rules=[])


def test_inquiry_requires_readback_even_after_a_confirmed_write(tmp_path, monkeypatch):
    from dataforge.evidence import effect, inquiry

    d = Inspection(tmp_path)
    d.prepare()
    plan = inquiry.collect(*d.args)
    txn = evidence.batch_id(d.target, plan)
    original = effect.status

    def mismatch(target, txn_id):
        receipt = original(target, txn_id)
        return {**receipt, "observed_sha256": "0" * 64}

    monkeypatch.setattr(effect, "status", mismatch)
    with pytest.raises(approved_batch.BatchOutcomeUnknownError, match="Reconcile"):
        inquiry.apply(*d.args, plan["digest"])
    assert b"Blue" in d.target.read_bytes()
    checked = original(d.target, txn)
    assert checked["status"] == "applied"
    assert checked["observed_sha256"] == sha(d.target.read_bytes())
    with pytest.raises(ValueError):
        inquiry.apply(*d.args, plan["digest"])
    evidence.undo(d.target, txn, checked["head"])
    assert d.target.read_bytes() == BASE


def test_interrupted_inquiry_amendment_quarantines_chain(tmp_path, monkeypatch):
    from dataforge.evidence import inquiry

    d = Inspection(tmp_path)
    d.prepare()
    first = inquiry.process(*d.args)
    parent = {k: first[k] for k in ("txn_id", "head")}
    d.prepare(edition=2, previous=parent, effects=["amend"], choice=True)
    original = approved_batch._save_record

    def interrupt(path, record):
        if record["status"] == "applied":
            raise OSError("lost acknowledgement")
        original(path, record)

    monkeypatch.setattr(approved_batch, "_save_record", interrupt)
    amendment = inquiry.process(*d.args)
    assert amendment["status"] == "unresolved"
    assert b"Gold" in d.target.read_bytes()
    result = evidence.status(d.target, amendment["txn_id"])
    assert result["status"] == "unresolved"
    assert result["observed_sha256"] == result["intended_after_sha256"]
    d.prepare(edition=3, previous=parent, effects=["amend"])
    with pytest.raises(ValueError, match="Unconfirmed"):
        inquiry.profile(d.target, d.grant)
    with pytest.raises(ValueError, match="Unconfirmed"):
        inquiry.collect(*d.args)
    from dataforge.transactions.files import SourceLockError

    with pytest.raises(SourceLockError, match="Unconfirmed file operation"):
        evidence.undo(d.target, **parent)
    assert b"Gold" in d.target.read_bytes()
