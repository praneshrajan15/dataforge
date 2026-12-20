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
