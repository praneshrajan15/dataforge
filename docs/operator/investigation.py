"""Installed discovery and recovery on a partially released dispatch register."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sign(key, body):
    return {"body": body, "signature": key.sign(encode(body)).hex()}


def chain_example(folder, saved):
    """Learn from confirmed proofs on distinct fields and test independent transfers."""
    captures = {}
    original = b"id,day,lane,one,two,three,serial\n01,6,A,,,,007\n02,6,B,NA,NA,NA,008\n03,6,B,NA,NA,NA,009\n"

    def execute(name, *args, fail=False):
        p = subprocess.run(
            ["dataforge", *map(str, args)], capture_output=True, text=True, timeout=30
        )
        assert bool(p.returncode) == fail, (name, p.stdout, p.stderr)
        return json.loads(p.stdout)

    def prepare(location, name, edition, field, previous, keys, *, adverse=False):
        target = location / "ops.csv"
        grant = location / "grant"
        bundle = location / "sources"
        root, desk = keys
        if not target.exists():
            target.write_bytes(original)
        if saved or name in captures:
            packet = (saved["captures"] if saved else captures)[name]
        else:
            issuer = desk.public_key().public_bytes_raw().hex()

            def page(label, text):
                return sign(
                    desk,
                    dict(
                        issuer=issuer,
                        reader="Ops",
                        column=field,
                        edition=edition,
                        recorded=7,
                        name=label,
                        text=text,
                    ),
                )

            board = page(
                "Policy",
                f"From 1 until 9 for lane=A, take {field} from Yard unless appeals.\n"
                f"From 1 until 9 for lane=B, {field} is optional unless choices.",
            )
            yard = page("Yard", f"from,until,lane,{field}\n1,{4 if adverse else 9},A,Blue\n")
            reg = f"from,until,id,{field}\n"
            appeals = page("Clerk", "Decisions for appeals\n" + reg + "1,4,01,Red\n")
            finish = 9 if adverse else 5
            choices = [
                page("Part" + key, "Decisions for choices\n" + reg + f"1,{finish},{key},Gold\n")
                for key in ("02", "03")
            ]
            pages = [yard, appeals, *choices]
            ids = [digest(encode(doc["body"])) for doc in pages]
            catalog = {
                ref: dict(firm=True, cost=1, scope={"lane": "A"} if i == 0 else {})
                for i, ref in enumerate(ids)
            }
            with target.open(newline="") as stream:
                protected = [
                    {k: v for k, v in row.items() if k != field} for row in csv.DictReader(stream)
                ]
            charter = dict(
                reader="Ops",
                column=field,
                edition=edition,
                as_of=8,
                anchors=digest(encode(protected)),
                catalog=catalog,
                files=[digest(encode(board["body"])), ids[0]],
                text="Identify records by id and date them by day.\n"
                f"{issuer} may issue history, notices, decisions through 12.\n"
                f"All appeals decisions must be registered here. Through 8 we recorded {ids[1]}.\n"
                f"All choices decisions must be registered here. Through 8 we recorded {ids[2]}, {ids[3]}.",
            )
            packet = dict(
                pin=root.public_key().public_bytes_raw().hex(),
                replies=pages,
                sources=dict(charter=sign(root, charter), materials=[board]),
            )
        captures[name] = packet
        bundle.write_bytes(encode(packet["sources"]))
        bank = bundle.with_suffix(".replies")
        bank.mkdir(exist_ok=True)
        for doc in packet["replies"]:
            (bank / (digest(encode(doc["body"])) + ".json")).write_bytes(encode(doc))
        allowance = 4 if name.startswith("lesson") else 2
        grant.write_bytes(
            encode(
                dict(
                    v=2,
                    target=str(target),
                    column=field,
                    reader="Ops",
                    source_sha256=digest(target.read_bytes()),
                    edition=edition,
                    as_of=8,
                    expires=14,
                    root=packet["pin"],
                    effects=["fill", "replace"],
                    previous=previous,
                    queries=allowance,
                    budget=allowance,
                    limit=8,
                    available=sorted(packet["sources"]["charter"]["body"]["catalog"]),
                    capture_sha256=digest(bundle.read_bytes()),
                )
            )
        )
        grant.with_suffix(".clock").write_bytes(b"8")
        return target, grant, bundle

    history = []
    previous = None
    keys = (Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate())
    for i, column in enumerate(("one", "two", "three"), 1):
        args = prepare(folder, f"lesson{i}", i, column, previous, keys)
        receipt = execute("teach", "investigate", "run", *args, "--chains")
        plan = receipt["plan"]
        assert receipt["status"] == "applied" and plan["spent"] == 4
        with args[0].open(newline="") as stream:
            assert [r[column] for r in csv.DictReader(stream)] == ["Blue", "NA", "NA"]
        assert sorted(
            (g["total"], g["verified"]) for g in plan["search"]["chains"]["observed"]
        ) == [(1, 1), (2, 0)]
        previous = {key: receipt[key] for key in ("txn_id", "head")}
        history.append(previous)
    args = prepare(folder, "renew", 4, "one", previous, keys)
    profile = execute("export", "investigate", "profile", *args[:2], "--chains")
    assert profile["version"] == 2 and len(profile["rules"]) == 1
    strategy = folder / "rules.json"
    strategy.write_bytes(encode(profile))
    readers = []
    for adverse in (False, True):
        incoming = (Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate())
        for use in (False, True):
            where = folder / f"consumer-{adverse}-{use}"
            where.mkdir()
            sample = prepare(
                where, "shift" if adverse else "new", 1, "one", None, incoming, adverse=adverse
            )
            target = sample[0]
            if use:
                execute(
                    "version", "investigate", "collect", *sample, "--profile", strategy, fail=True
                )
            opts = ["--profile", strategy] if use else []
            plan = execute("collect", "investigate", "collect", *sample, "--chains", *opts)
            assert target.read_bytes() == original and plan["spent"] == 2
            assert execute("recheck", "investigate", "verify", *sample) == plan
            won = use != adverse
            assert plan["write"] == won
            if won:
                result = execute("apply", "investigate", "apply", *sample, plan["digest"])
                assert result["status"] == "applied"
            with target.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            assert [r["serial"] for r in rows] == ["007", "008", "009"]
            expected = (
                (["Blue", "NA", "NA"] if use else ["", "Gold", "Gold"]) if won else ["", "NA", "NA"]
            )
            assert [r["one"] for r in rows] == expected
            readers.append(digest(target.read_bytes()))
            if won:
                execute("undo", "evidence", "undo", target, result["txn_id"], result["head"])
            assert target.read_bytes() == original
    for head in reversed(history):
        execute("recover", "evidence", "undo", args[0], head["txn_id"], head["head"])
    assert args[0].read_bytes() == original
    execute("stale", "investigate", "profile", *args[:2], "--chains", fail=True)
    fresh = prepare(folder, "reset", 5, "one", None, keys)
    assert execute("reset", "investigate", "profile", *fresh[:2], "--chains") == {
        "version": 2,
        "rules": [],
    }
    return dict(captures=captures, profile=profile, readers=readers)


def main(folder, saved):
    captures = {}
    target, grant, bundle = [folder / name for name in ("trips.csv", "grant.json", "book.json")]
    original = b'id,day,route,bay,serial\r\n01,7,X,,"007"\r\n02,7,Y,,NA\r\n'
    target.write_bytes(original)
    root, author = [Ed25519PrivateKey.generate() for _ in range(2)]
    issuer = author.public_key().public_bytes_raw().hex()
    pin = root.public_key().public_bytes_raw().hex()
    if saved:
        pin = saved["pin"]
    permit = dict(
        v=1,
        reader="dispatch",
        column="bay",
        root=pin,
        edition=1,
        as_of=8,
        expires=12,
        source_sha256=digest(original),
        effects=["fill"],
        previous=None,
        limit=12,
        target=str(target),
        queries=1,
    )

    def page(name, text, edition=1):
        return sign(
            author,
            dict(
                issuer=issuer,
                reader="dispatch",
                column="bay",
                edition=edition,
                recorded=7,
                name=name,
                text=text,
            ),
        )

    def identity(p):
        return digest(encode(p["body"]))

    policy = page("policy", "From 1 until 9 for all, take bay from roster.")
    header = "from,until,route,bay\n"
    missing = page("roster", header + "1,9,X,C\n")
    copy = page("roster", header + "1,9,X,B\n", 0)
    known = page("roster", header + "1,9,Y,D\n")
    anchors = [
        {"id": "01", "day": "7", "route": "X", "serial": "007"},
        {"id": "02", "day": "7", "route": "Y", "serial": "NA"},
    ]
    charter = dict(
        reader="dispatch",
        column="bay",
        edition=1,
        as_of=8,
        anchors=digest(encode(anchors)),
        files=list(map(identity, [policy, missing, known])),
        text="Identify records by id and date them by day.\n"
        f"{issuer} may issue history, notices, decisions through 12.",
    )

    def publish(key, materials):
        capture = saved[key] if saved else dict(charter=sign(root, charter), materials=materials)
        # Later editions update the charter in place. Retain each original signature input.
        captures[key] = json.loads(encode(capture))
        bundle.write_bytes(encode(captures[key]))
        grant.write_bytes(encode(permit))

    def invoke(group, action, *args, fail=False):
        p = subprocess.run(
            ["dataforge", group, action, str(target), *map(str, args)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert bool(p.returncode) == fail, (action, p.stdout, p.stderr)
        return json.loads(p.stdout)

    publish("control", [policy, copy, known])
    refusal = invoke("evidence", "plan", grant, bundle, fail=True)
    assert "primary" in refusal["reason"] and target.read_bytes() == original
    print("CONTROL", refusal["reason"], flush=True)
    ref = identity(missing)
    charter["catalog"] = {ref: dict(scope={"route": "X"}, cost=1, firm=False)}
    permit.update(v=2, available=[ref], budget=1)
    grant.with_suffix(".clock").write_bytes(b"8")
    publish("first", [policy, copy, known])
    if saved:
        (ref,) = saved["first"]["charter"]["body"]["catalog"]
        permit.update(available=[ref])
    permit["capture_sha256"] = digest(bundle.read_bytes())
    grant.write_bytes(encode(permit))
    plan = invoke("investigate", "collect", grant, bundle)
    assert plan["queries"] == [ref]
    assert [d["action"] for d in plan["decisions"]] == ["hold", "repair"]
    assert target.read_bytes() == original
    assert invoke("investigate", "verify", grant, bundle) == plan
    receipt = invoke("investigate", "apply", grant, bundle, plan["digest"])
    assert receipt["status"] == "applied"
    with target.open(newline="") as reader:
        assert list(csv.reader(reader))[1:] == [
            ["01", "7", "X", "", "007"],
            ["02", "7", "Y", "D", "NA"],
        ]
    before = target.read_bytes()
    pages = [page("policy", policy["body"]["text"], 2), page("roster", header + "1,9,Y,E\n", 2)]
    captures["response"] = saved["response"] if saved else page("roster", header + "1,9,X,C\n", 2)
    request = identity(captures["response"])
    charter.update(
        edition=2,
        files=list(map(identity, pages)) + [request],
        catalog={request: dict(scope={"route": "X"}, cost=1, firm=True)},
    )
    publish("second", pages)
    replies = bundle.with_suffix(".replies")
    replies.mkdir()
    (replies / (request + ".json")).write_bytes(encode(captures["response"]))
    permit.update(
        edition=2,
        available=[request],
        source_sha256=digest(before),
        previous={k: receipt[k] for k in ("txn_id", "head")},
        capture_sha256=digest(bundle.read_bytes()),
    )
    grant.write_bytes(encode(permit))
    transfer = folder / "profile.json"
    learned = invoke("investigate", "profile", grant)
    assert learned == {"rules": [], "version": 1}
    transfer.write_bytes(encode(learned))
    preview = invoke("investigate", "collect", grant, bundle, "--profile", transfer)
    assert preview["decisions"][1]["reason"] == "missing permission for amend"
    assert target.read_bytes() == before
    # Changing permissions alone cannot reopen the consumed inspection slot.
    permit["effects"] = ["fill", "amend"]
    grant.write_bytes(encode(permit))
    invoke("investigate", "run", grant, bundle, fail=True)
    assert target.read_bytes() == before
    charter.update(edition=3, catalog={})
    pages = [
        page("policy", policy["body"]["text"], 3),
        page("roster", header + "1,9,Y,E\n1,9,X,C\n", 3),
    ]
    charter["files"] = list(map(identity, pages))
    publish("third", pages)
    permit.update(edition=3, available=[], capture_sha256=digest(bundle.read_bytes()))
    grant.write_bytes(encode(permit))
    amendment = invoke("investigate", "run", grant, bundle)
    assert [d["effect"] for d in amendment["plan"]["decisions"]] == ["fill", "amend"]
    with target.open(newline="") as reader:
        assert list(csv.reader(reader))[1:] == [
            ["01", "7", "X", "C", "007"],
            ["02", "7", "Y", "E", "NA"],
        ]
    after = target.read_bytes()
    target.write_bytes(after.replace(b"007", b"008"))
    invoke("evidence", "undo", amendment["txn_id"], amendment["head"], fail=True)
    assert target.read_bytes() == after.replace(b"007", b"008")
    target.write_bytes(after)
    invoke("evidence", "undo", amendment["txn_id"], amendment["head"])
    assert target.read_bytes() == before
    invoke("evidence", "undo", receipt["txn_id"], receipt["head"])
    assert target.read_bytes() == original
    print("VERIFIED independent repair, protected hold, amendment and byte recovery")
    return dict(
        chains=chain_example(folder, saved["chains"] if saved else None),
        **captures,
        pin=pin,
        readers=list(map(digest, [original, before, after, target.read_bytes()])),
    )


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        replay = json.loads(Path(sys.argv[2]).read_bytes()) if len(sys.argv) == 3 else None
        observations = main(Path(directory), replay)
        if len(sys.argv) > 1:
            Path(sys.argv[1]).write_bytes(encode(observations))
