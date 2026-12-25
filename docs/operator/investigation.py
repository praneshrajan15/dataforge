"""Installed discovery and recovery on a partially released dispatch register."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sign(key, body):
    return {"body": body, "signature": key.sign(encode(body)).hex()}


def execute(name: str, *args: object, fail: bool = False) -> dict[str, Any]:
    """Check the installed command's exit status and read its JSON response."""
    p = subprocess.run(["dataforge", *map(str, args)], capture_output=True, text=True, timeout=30)
    assert bool(p.returncode) == fail, (name, p.stdout, p.stderr)
    return json.loads(p.stdout)


def pair_example(folder: Path, saved: dict[str, Any] | None) -> dict[str, Any]:
    """Compare one charged question on identical copies and replay a failed release."""
    original = (
        b"id,day,lane,bay,serial\r\n01,6,X,,007\r\n02,6,X,,008\r\n"
        b"03,6,Y,NA,009\r\n04,6,Y,NA,010\r\n05,6,Y,NA,011\r\n"
    )
    rows = list(csv.DictReader(original.decode().splitlines()))
    if saved:
        packet = saved["packet"]
    else:
        root, desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        issuer = desk.public_key().public_bytes_raw().hex()
        common = dict(reader="Ops", column="bay", edition=1)

        def page(name, text):
            return sign(desk, dict(**common, issuer=issuer, recorded=7, name=name, text=text))

        notice = page(
            "Policy",
            "From 1 until 9 for lane=X, take bay from Yard.\n"
            "From 1 until 9 for lane=Y, bay is optional unless choices.",
        )
        yard = page("Yard", "from,until,lane,bay\n1,9,X,Blue\n")
        choices = page(
            "Clerk",
            "Decisions for choices\nfrom,until,id,bay\n1,9,03,Gold\n1,6,04,Red\n1,6,05,Red\n",
        )
        board, lookup, register = [digest(encode(p["body"])) for p in (notice, yard, choices)]
        protected = [{k: v for k, v in row.items() if k != "bay"} for row in rows]
        charter = dict(
            **common,
            as_of=8,
            anchors=digest(encode(protected)),
            files=[board, lookup],
            catalog={
                lookup: dict(cost=1, firm=True, scope={"lane": "X"}),
                register: dict(cost=1, firm=True, scope={}),
            },
            text="Identify records by id and date them by day.\n"
            f"{issuer} may issue history, notices, decisions through 12.\n"
            f"All choices decisions must be registered here. Through 8 we recorded {register}.",
        )
        packet = dict(
            pin=root.public_key().public_bytes_raw().hex(),
            sources=dict(charter=sign(root, charter), materials=[notice]),
            replies=[yard, choices],
            profile={"version": 3, "rules": [{"prefer": "lookup", "avoid": "register"}]},
        )

    profile = folder / "pairs.json"
    # Parser exercise with illustrative supervisor scores. These examples do not
    # contribute to the measured acquisition comparison.
    comparisons = folder / "comparisons.json"
    comparisons.write_bytes(encode([{"lookup": 2, "register": 1}] * 3))
    learned = execute("fit", "investigate", "fit-pairs", comparisons)
    assert learned == packet["profile"]
    comparisons.write_bytes(encode([{"lookup": 2, "register": 1}] * 2 + [None]))
    assert execute("censored", "investigate", "fit-pairs", comparisons)["rules"] == []
    comparisons.write_bytes(encode([{"lookup": 1, "owner": 2}]))
    execute("invalid", "investigate", "fit-pairs", comparisons, fail=True)
    profile.write_bytes(encode(learned))
    lookup, register = [digest(encode(p["body"])) for p in packet["replies"]]
    outcomes = {}
    for mode in ("standard", "pairs", "unavailable"):
        work = folder / f"pair-{mode}"
        work.mkdir()
        target, grant, bundle = [work / name for name in ("ops.csv", "grant", "sources")]
        target.write_bytes(original)
        bundle.write_bytes(encode(packet["sources"]))
        permit = dict(
            v=2,
            target=str(target),
            reader="Ops",
            column="bay",
            source_sha256=digest(original),
            root=packet["pin"],
            edition=1,
            as_of=8,
            expires=9,
            effects=["fill", "replace"],
            previous=None,
            limit=3,
            queries=1,
            budget=1,
            available=sorted((lookup, register)),
            capture_sha256=digest(bundle.read_bytes()),
        )
        grant.write_bytes(encode(permit))
        grant.with_suffix(".clock").write_bytes(b"8")
        bank = bundle.with_suffix(".replies")
        bank.mkdir()
        missing = mode == "unavailable"
        for ref, reply in zip((lookup, register), packet["replies"], strict=True):
            if not (missing and ref == lookup):
                (bank / f"{ref}.json").write_bytes(encode(reply))
        inputs = (target, grant, bundle)
        opts = [] if mode == "standard" else ["--pairs", "--profile", profile]
        if missing:
            result = execute(mode, "investigate", "run", *inputs, *opts, fail=True)
            assert result["status"] == "held"
            plan = result["plan"]
            assert plan["replies"] == {lookup: "unavailable"}
            # A late, valid reply does not reopen a sealed allowance.
            (bank / f"{lookup}.json").write_bytes(encode(packet["replies"][0]))
            assert execute("restart", "investigate", "collect", *inputs, *opts) == plan
        else:
            plan = execute(mode, "investigate", "collect", *inputs, *opts)
        assert target.read_bytes() == original and plan["spent"] == 1
        assert plan["queries"] == [register if mode == "standard" else lookup]
        (lesson,) = plan["search"]["lessons"]
        if opts:
            assert lesson["baseline"] == register and lesson["pair_role"] == "lookup"
        assert lesson["success"] == (not missing)
        assert lesson["gain"] == {"standard": 1, "pairs": 2, "unavailable": 0}[mode]
        if missing:
            assert not lesson.get("pair_miss") and plan["search"]["chains"]["censored"] == 5
        assert execute("recheck", "investigate", "verify", *inputs) == plan
        if not missing:
            receipt = execute("apply", "investigate", "apply", *inputs, plan["digest"])
            assert receipt["status"] == "applied"
        expected = [row.copy() for row in rows]
        if mode == "standard":
            expected[2]["bay"] = "Gold"
        elif mode == "pairs":
            expected[0]["bay"] = expected[1]["bay"] = "Blue"
        with target.open(newline="") as stream:
            assert list(csv.DictReader(stream)) == expected
        outcomes[mode] = dict(
            queries=plan["queries"],
            spent=plan["spent"],
            gain=lesson["gain"],
            reader=digest(target.read_bytes()),
        )
        if not missing:
            execute("undo", "evidence", "undo", target, receipt["txn_id"], receipt["head"])
        assert target.read_bytes() == original
    return dict(packet=packet, outcomes=outcomes)


def route_example(folder: Path, saved: dict[str, Any] | None) -> dict[str, Any]:
    """Meter three paired practices, then test a learned first purchase and a reversal."""
    from dataforge.evidence import inquiry

    original = (
        b"id,day,lane,bay,serial\r\n01,6,X,Old,007\r\n02,6,X,Old,008\r\n"
        b"03,6,Y,NA,009\r\n04,6,Y,NA,010\r\n05,6,Y,NA,011\r\n06,6,Z,,012\r\n"
    )
    rows = list(csv.DictReader(original.decode().splitlines()))
    anchors = [{k: v for k, v in row.items() if k != "bay"} for row in rows]
    captures = []
    results = []
    profile = folder / "routes.json"

    root, desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()

    def issue(i: int, office: str, live: int, shifted: bool, edition: int = 1) -> dict[str, Any]:
        if saved:
            return saved["captures"][i]
        issuer = desk.public_key().public_bytes_raw().hex()
        common = dict(reader="Ops", column="bay", edition=edition)

        def page(name, text):
            return sign(desk, dict(**common, issuer=issuer, recorded=7, name=name, text=text))

        notice = page(
            "Policy",
            "From 1 until 9 for lane=X and office=E, bay is optional unless East.\n"
            "From 1 until 9 for lane=X and office=W, bay is optional unless West.\n"
            "From 1 until 9 for lane=Y, bay is optional unless Choices.\n"
            "From 1 until 9 for lane=Z, take bay from Desk.",
        )
        control = page("Desk", "from,until,lane,bay\n1,9,Z,Blue\n")
        assignment = page("Map", f"from,until,lane,office\n1,9,X,{office}\n")
        replies = [assignment]
        text = (
            "Identify records by id and date them by day.\n"
            f"{issuer} may issue history, notices, decisions through 12."
        )
        for name in ("East", "West", "Choices"):
            table = f"Decisions for {name}\nfrom,until,id,bay\n"
            if name == "Choices":
                for j in range(3):
                    table += f"1,{9 if j < live else 6},0{3 + j},Gold\n"
            else:
                end = 6 if shifted and name.startswith(office) else 9
                table += f"1,{end},01,{name}{i}\n1,{end},02,{name}{i}\n"
            doc = page(name, table)
            replies.append(doc)
            ref = digest(encode(doc["body"]))
            text += f"\nAll {name} decisions must be registered here. Through 8 we recorded {ref}."
        charter = dict(
            **common,
            as_of=8,
            anchors=digest(encode(anchors)),
            files=[digest(encode(p["body"])) for p in (notice, control, assignment)],
            catalog={
                digest(encode(p["body"])): dict(
                    cost=2 if j == 3 else 1, firm=True, scope={"lane": "X"} if j == 0 else {}
                )
                for j, p in enumerate(replies)
            },
            text=text,
        )
        return dict(
            pin=root.public_key().public_bytes_raw().hex(),
            sources=dict(charter=sign(root, charter), materials=[notice, control]),
            replies=replies,
        )

    def compare(office: str, live: int, *, practice: bool, shifted: bool = False) -> dict[str, Any]:
        i = len(captures)
        packet = issue(i, office, live, shifted)
        captures.append(packet)
        ids = [digest(encode(p["body"])) for p in packet["replies"]]
        outcomes = {}
        results.append(outcomes)
        modes = ("standard", "learned", "empty")
        if practice:
            modes = ("stop", "election", "conditional")
        for mode in modes:
            work = folder / f"routes-{i}-{mode}"
            work.mkdir()
            target, grant, sources = [work / name for name in ("ops.csv", "grant", "sources")]
            target.write_bytes(original)
            sources.write_bytes(encode(packet["sources"]))
            permit = dict(
                v=2,
                target=str(target),
                reader="Ops",
                column="bay",
                source_sha256=digest(original),
                root=packet["pin"],
                edition=1,
                as_of=8,
                expires=10,
                effects=["fill", "replace"],
                previous=None,
                limit=4,
                queries=2,
                budget=2,
                available=sorted(ids),
                capture_sha256=digest(sources.read_bytes()),
            )
            grant.write_bytes(encode(permit))
            grant.with_suffix(".clock").write_bytes(b"8")
            bank = sources.with_suffix(".replies")
            bank.mkdir()
            for ref, doc in zip(ids, packet["replies"], strict=True):
                (bank / f"{ref}.json").write_bytes(encode(doc))
            inputs = (target, grant, sources)
            joint = mode in ("conditional", "learned")
            if mode == "stop":
                # Lab-only control. The installed CLI has no public stop flag.
                # Leave the entire allowance unspent without changing the contract.
                plan = inquiry._acquire(*inputs, select=lambda *_: None)
            elif practice:
                # Assign both alternatives before observing either outcome.
                rules = [{"role": "election", "units": 1}] if joint else []
                practice_profile = work / "practice.json"
                practice_profile.write_bytes(encode(dict(version=4, rules=rules)))
                plan = execute(
                    mode,
                    "investigate",
                    "collect",
                    *inputs,
                    "--routes",
                    "--profile",
                    practice_profile,
                )
            else:
                opts = [] if mode == "standard" else ["--routes"]
                if joint:
                    opts.extend(["--profile", str(profile)])
                plan = execute(mode, "investigate", "collect", *inputs, *opts)
                if joint:
                    # Withdrawing the import cannot buy another look on this edition.
                    assert execute("withdraw", "investigate", "collect", *inputs) == plan
            replayed = execute("replay", "investigate", "verify", *inputs)
            assert target.read_bytes() == original and replayed == plan
            expected = [row.copy() for row in rows]
            expected[-1]["bay"] = "Blue"
            assert plan["spent"] == (0 if mode == "stop" else 2)
            if joint:
                assert plan["queries"] == [ids[0], ids[1 if office == "E" else 2]]
                assert plan["search"]["lessons"][0]["gain"] == 0
                if not shifted:
                    site = "East" if office == "E" else "West"
                    expected[0]["bay"] = expected[1]["bay"] = site + str(i)
            elif mode != "stop":
                assert plan["queries"] == [ids[3]]
                for row in expected[2 : 2 + live]:
                    row["bay"] = "Gold"
            else:
                assert not plan["queries"]
            if mode == "learned" and not shifted:
                stale = original.replace(b"007", b"999")
                target.write_bytes(stale)
                execute("stale", "investigate", "apply", *inputs, plan["digest"], fail=True)
                assert target.read_bytes() == stale
                target.write_bytes(original)
            receipt = execute("apply", "investigate", "apply", *inputs, plan["digest"])
            assert receipt["status"] == "applied"
            with target.open(newline="") as stream:
                actual = list(csv.DictReader(stream, strict=True))
            assert actual == expected
            changed = [r["id"] for r, old in zip(actual, rows, strict=True) if r != old]
            assert changed == [d["key"] for d in plan["decisions"] if d["action"] != "hold"]
            outcomes[mode] = dict(
                queries=plan["queries"],
                spent=plan["spent"],
                verified=len(changed),
                gains=[step["gain"] for step in plan["search"]["lessons"]],
                reader=digest(target.read_bytes()),
            )
            head = (target, receipt["txn_id"], receipt["head"])
            recovered = execute("undo", "evidence", "undo", *head)
            assert recovered["status"] == "reverted"
            assert target.read_bytes() == original
        return outcomes

    samples = []
    for office, live in (("E", 0), ("W", 0), ("E", 1)):
        case = compare(office, live, practice=True)
        stop = case["stop"]["verified"]
        counts = (("election", 3), ("conditional", 2))
        samples.append({role: [case[role]["verified"] - stop, n] for role, n in counts})
    comparisons = folder / "routes-practice.json"
    comparisons.write_bytes(encode(samples))
    learned = execute("fit", "investigate", "fit-routes", comparisons)
    assert learned == {"version": 4, "rules": [{"role": "election", "units": 3}]}
    profile.write_bytes(encode(learned))
    for shifted in (False, True):
        case = compare("W", 3 if shifted else 1, practice=False, shifted=shifted)
        assert case["standard"] == case["empty"]
        assert case["learned"]["verified"] == (1 if shifted else 3)
        assert case["empty"]["verified"] == (4 if shifted else 2)
    # Use a single enrollment with a different signed edition for each purchase.
    policy = folder / "standing.json"
    binding = dict(business="Freight", workflow="Assignments", revision=1)
    rights = dict(
        binding,
        reader="Ops",
        columns=["bay"],
        effects=["fill", "replace", "amend"],
        expires=12,
        retain=16,
        inspect=True,
        learn=True,
    )
    policy.with_suffix(".receipts").write_bytes(b"[]")
    snapshots = []

    def export(label, event, office, previous=None):
        i = len(captures)
        packet = issue(i, office, 0, False, edition=i + 1)
        captures.append(packet)
        if "root" not in rights:
            rights["root"] = packet["pin"]
            policy.write_bytes(encode(rights))
        assert packet["pin"] == rights["root"]
        work = folder / label
        work.mkdir(exist_ok=True)
        target = work / "ops.csv"
        if previous is None:
            target.write_bytes(original)
        grant, book = work / f"permit{i}", work / f"bundle{i}"
        book.write_bytes(encode(packet["sources"]))
        bank = book.with_suffix(".replies")
        bank.mkdir()
        ids = []
        for page in packet["replies"]:
            ref = digest(encode(page["body"]))
            ids.append(ref)
            (bank / f"{ref}.json").write_bytes(encode(page))
        stream = dict(binding, policy=str(policy), event=event, release=8)
        permit = dict(
            v=2,
            target=str(target),
            reader="Ops",
            column="bay",
            edition=i + 1,
            as_of=8,
            source_sha256=digest(target.read_bytes()),
            capture_sha256=digest(book.read_bytes()),
            root=packet["pin"],
            expires=10,
            limit=4,
            queries=2,
            budget=2,
            available=ids,
            previous=previous,
            stream=stream,
            effects=rights["effects"],
        )
        grant.write_bytes(encode(permit))
        grant.with_suffix(".clock").write_bytes(b"8")
        return (target, grant, book), ids

    def dispatch(args, episode_count, queries, value):
        plan = execute("next", "investigate", "collect", *args, "--routes")
        assert plan["search"]["routes"]["episodes"] == episode_count
        assert plan["queries"] == queries and plan["spent"] == 2, (queries, plan["search"])
        assert execute("restart", "investigate", "verify", *args) == plan
        result = execute("write", "investigate", "apply", *args, plan["digest"])
        assert result["status"] == "applied"
        with args[0].open(newline="") as stream:
            actual = list(csv.DictReader(stream, strict=True))
        expected = [row.copy() for row in rows]
        expected[-1]["bay"] = "Blue"
        expected[0]["bay"] = expected[1]["bay"] = value
        assert actual == expected
        snapshots.append(
            dict(episodes=episode_count, queries=queries, reader=digest(args[0].read_bytes()))
        )
        return {k: result[k] for k in ("txn_id", "head")}

    first, ids = export("monday", "Monday", "E")
    prior = dispatch(first, 0, [ids[3]], "Old")
    duplicate, _ = export("renamed", "Monday", "W")
    execute("duplicate", "investigate", "collect", *duplicate, "--routes", fail=True)
    assert duplicate[0].read_bytes() == original
    second, ids = export("tuesday", "Tuesday", "W")
    active = dispatch(second, 1, [ids[0], ids[2]], "West7")
    before = second[0].read_bytes()
    correction, ids = export("tuesday", "Correction", "E", active)
    amendment = dispatch(correction, 2, [ids[0], ids[1]], "East8")
    current = correction[0].read_bytes()
    execute("stale", "evidence", "undo", second[0], active["txn_id"], active["head"], fail=True)
    assert correction[0].read_bytes() == current
    pending, _ = export("wednesday", "Wednesday", "W")
    plan = execute("collect", "investigate", "collect", *pending, "--routes")
    assert plan["search"]["routes"]["episodes"] == 2
    policy.write_bytes(encode(dict(rights, effects=[])))
    execute("revoked", "investigate", "apply", *pending, plan["digest"], fail=True)
    assert pending[0].read_bytes() == original
    for target, receipt, expected in (
        (second[0], amendment, before),
        (second[0], active, original),
        (first[0], prior, original),
    ):
        outcome = execute("recover", "evidence", "undo", target, receipt["txn_id"], receipt["head"])
        assert outcome["status"] == "reverted" and target.read_bytes() == expected
    policy.write_bytes(encode(rights))
    last, ids = export("thursday", "Thursday", "W")
    plan = execute("reset", "investigate", "collect", *last, "--routes")
    assert plan["search"]["routes"]["episodes"] == 0 and plan["queries"] == [ids[3]]
    return dict(
        captures=captures, samples=samples, profile=learned, outcomes=results, stream=snapshots
    )


def chain_example(folder, saved):
    """Learn from confirmed proofs on distinct fields and test independent transfers."""
    captures = {}
    original = b"id,day,lane,one,two,three,serial\n01,6,A,,,,007\n02,6,B,NA,NA,NA,008\n03,6,B,NA,NA,NA,009\n"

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
        pairs=pair_example(folder, saved["pairs"] if saved else None),
        routes=route_example(folder, saved["routes"] if saved else None),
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
