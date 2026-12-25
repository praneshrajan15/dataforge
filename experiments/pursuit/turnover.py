"""Exercise receipt turnover in one installed, offline synthetic CSV investigation."""

import csv
import hashlib
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dataforge.evidence import inquiry, undo

Record = dict[str, Any]


def _encode(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sign(key: Ed25519PrivateKey, body: Record) -> Record:
    return {"body": body, "signature": key.sign(_encode(body)).hex()}


def _ref(page: Record) -> str:
    return _digest(_encode(page["body"]))


def _read(target: Path) -> list[dict[str, str]]:
    with target.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream, strict=True))


def _head(receipt: Record) -> Record:
    assert receipt["status"] == "applied"
    return {k: receipt[k] for k in ("txn_id", "head")}


def _run(folder: Path) -> Record:
    root, desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    issuer = desk.public_key().public_bytes_raw().hex()
    target, grant, sources = [folder / x for x in ("ops.csv", "grant", "sources")]
    columns = [f"port{i}" for i in range(1, 50)]
    header = ",".join(["id", "day", "lane", "serial", *columns])
    lines = [f"0{i},6,{lane},00{i}" + ",NA" * len(columns) for i, lane in enumerate("XXYYYZ", 1)]
    original = ("\r\n".join([header, *lines]) + "\r\n").encode()
    target.write_bytes(original)
    expected = _read(target)
    bank = sources.with_suffix(".replies")
    bank.mkdir()
    policy = [{"prefer": "lookup", "avoid": "register"}]
    profile = folder / "pairs.json"
    profile.write_bytes(_encode({"version": 3, "rules": policy}))
    history: list[tuple[Record, bytes]] = []
    readbacks = []

    def issue(
        edition: int,
        field: str,
        count: int,
        *,
        revised: bool = False,
        amend: bool = False,
    ) -> tuple[str, str]:
        common = dict(reader="Ops", column=field, edition=edition)

        def page(name: str, text: str) -> Record:
            return _sign(desk, dict(**common, name=name, text=text, issuer=issuer, recorded=7))

        notice = page(
            "Policy",
            f"From 1 until 9 for lane=X, take {field} from Yard.\n"
            f"From 1 until 9 for lane=Y, {field} is optional unless choices.\n"
            f"From 1 until 9 for lane=Z, take {field} from Fixed.",
        )
        # The first lookup is fully delivered but expired. Z independently
        # requires a write, so this failed recommendation has a real receipt.
        table = f"from,until,lane,{field}\n"
        fixed = page("Fixed", table + f"1,9,Z,{'New' if revised else 'Safe'}\n")
        yard = page("Yard", table + f"1,{4 if edition == 1 else 9},X,Blue\n")
        clerk = page(
            "Clerk",
            f"Decisions for choices\nfrom,until,id,{field}\n"
            "1,9,03,Gold\n1,9,04,Gold\n1,9,05,Gold\n",
        )
        lookup, register = _ref(yard), _ref(clerk)
        for doc in (yard, clerk):
            (bank / (_ref(doc) + ".json")).write_bytes(_encode(doc))
        protected = [{k: v for k, v in row.items() if k != field} for row in _read(target)]
        charter = dict(
            **common,
            as_of=8,
            anchors=_digest(_encode(protected)),
            files=[_ref(notice), _ref(fixed), lookup],
            text="Identify records by id and date them by day.\n"
            f"{issuer} may issue history, notices, decisions through 12.\n"
            f"All choices decisions must be registered here. Through 8 we recorded {register}.",
            catalog={
                lookup: dict(scope={"lane": "X"}, cost=1, firm=True),
                register: dict(scope={}, cost=1, firm=True),
            },
        )
        sources.write_bytes(_encode(dict(charter=_sign(root, charter), materials=[notice, fixed])))
        permit = dict(
            **common,
            v=2,
            root=root.public_key().public_bytes_raw().hex(),
            as_of=8,
            expires=10,
            target=str(target),
            source_sha256=_digest(target.read_bytes()),
            capture_sha256=_digest(sources.read_bytes()),
            effects=["amend"] if amend else ["replace"],
            previous=history[-1][0] if history else None,
            available=sorted((lookup, register)),
            queries=count,
            budget=count,
            limit=4,
        )
        grant.write_bytes(_encode(permit))
        grant.with_suffix(".clock").write_bytes(b"8")
        return lookup, register

    def recover() -> None:
        previous, before = history.pop()
        restored = undo(target, **previous)
        assert restored["status"] == "reverted" and target.read_bytes() == before

    def check_policy(search: Record, retired: bool) -> None:
        assert search["pairs"] == {
            "active": [] if retired else policy,
            "retired": ["lookup"] if retired else [],
        }

    inputs = target, grant, sources
    events = 0
    for edition, field in enumerate(columns, 1):
        first = edition == 1
        lookup, register = issue(edition, field, 1 if first else 2)
        before = target.read_bytes()
        if first:
            # The same signed sources and allowance on a separate installation.
            other = folder / "control"
            other.mkdir()
            copy, permission = other / "ops.csv", other / "grant"
            copy.write_bytes(before)
            permission.write_bytes(_encode(dict(json.loads(grant.read_bytes()), target=str(copy))))
            permission.with_suffix(".clock").write_bytes(b"8")
            control = inquiry.process(copy, permission, sources)
            assert control["plan"]["queries"] == [register] and control["plan"]["spent"] == 1
            baseline = [dict(row) for row in expected]
            for i in (2, 3, 4):
                baseline[i][field] = "Gold"
            baseline[-1][field] = "Safe"
            assert _read(copy) == baseline
            assert undo(copy, **_head(control))["status"] == "reverted"
            assert copy.read_bytes() == original and target.read_bytes() == before
            command = ["dataforge", "investigate", "run", *map(str, inputs), "--pairs", "--profile"]
            receipt = json.loads(subprocess.check_output([*command, str(profile)], timeout=30))
        else:
            receipt = inquiry.process(*inputs, pair_rules=policy)
        plan = receipt["plan"]
        check_policy(plan["search"], retired=not first)
        lessons = plan["search"]["lessons"]
        assert plan["spent"] == len(lessons) == (1 if first else 2)
        events += len(lessons)
        if first:
            (event,) = lessons
            assert plan["queries"] == [lookup] and event["baseline"] == register
            assert event["success"] and event["gain"] == 0 and event["pair_miss"]
            assert event["pair_role"] == "lookup"
            (observed,) = plan["search"]["chains"]["observed"]
            assert (observed["total"], observed["verified"]) == (2, 0)
            assert plan["search"]["chains"]["censored"] == 3
        else:
            assert set(plan["queries"]) == {lookup, register}
            assert sorted(e["gain"] for e in lessons) == [2, 3]
            for row in expected[:5]:
                row[field] = "Blue" if row["lane"] == "X" else "Gold"
        expected[-1][field] = "Safe"
        assert _read(target) == expected and target.read_bytes() != before
        readbacks.append(_digest(target.read_bytes()))
        history.append((_head(receipt), before))
    assert events == 97 and len(set(readbacks)) == 49

    probes = []

    def probe(edition: int, retired: bool, *, revised: bool = False) -> None:
        before = target.read_bytes()
        lookup, register = issue(edition, columns[0], 1, revised=revised)
        plan = inquiry.collect(*inputs, pair_rules=policy)
        assert inquiry.replay(*inputs) == plan and target.read_bytes() == before
        check_policy(plan["search"], retired)
        assert plan["queries"] == [register if retired else lookup] and plan["spent"] == 1
        assert plan["search"]["lessons"][0]["gain"] == (3 if retired else 2)
        choice = "register" if retired else "lookup"
        probes.append(dict(edition=edition, depth=len(history), choice=choice))

    # Ninety-six newer events evict the miss from the ordinary strategy window.
    probe(50, True)
    before = target.read_bytes()
    issue(51, columns[0], 0, revised=True)
    denied = inquiry.process(*inputs, pair_rules=policy)
    assert denied["status"] == "held" and target.read_bytes() == before
    assert denied["plan"]["decisions"][-1]["reason"] == "missing permission for amend"
    issue(52, columns[0], 0, revised=True, amend=True)
    correction = inquiry.process(*inputs, pair_rules=policy)
    assert correction["plan"]["decisions"][-1]["effect"] == "amend"
    expected[-1][columns[0]] = "New"
    assert _read(target) == expected
    superseding = _head(correction)
    history.append((superseding, before))
    probe(53, False, revised=True)
    recover()
    expected[-1][columns[0]] = "Safe"
    assert _read(target) == expected

    # Pin the restored CSV in a fresh grant. Only its predecessor is wrong.
    issue(54, columns[0], 1)
    grant.write_bytes(_encode(dict(json.loads(grant.read_bytes()), previous=superseding)))
    try:
        inquiry.collect(*inputs, pair_rules=policy)
    except ValueError as exc:
        assert "Stale predecessor" in str(exc)
    else:
        raise AssertionError("Accepted a reverted head")
    assert target.read_bytes() == before
    probe(54, True)
    while len(history) > 1:
        recover()
    probe(55, True)
    recover()
    assert target.read_bytes() == original
    probe(56, False)
    assert target.read_bytes() == original
    return dict(
        distribution=version("dataforge_07"),
        editions=len(readbacks),
        events=events,
        later_events=events - 1,
        readbacks_sha256=_digest(_encode(readbacks)),
        first=dict(control_gain=3, preferred_gain=0, observed=2, censored=3, cost_each=1),
        probes=probes,
        denied_amendment=True,
        stale_head_rejected=True,
        recovered_including_correction=len(readbacks) + 1,
        control_recovered=True,
        restored_sha256=_digest(original),
    )


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        summary = _run(Path(directory).resolve())
    Path(sys.argv[1]).write_bytes(_encode(summary) + b"\n")
