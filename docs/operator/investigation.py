"""Installed discovery and recovery on a partially released dispatch register."""

import csv
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sign(key, body):
    return {"body": body, "signature": key.sign(encode(body)).hex()}


def main(folder):
    target, grant, bundle = [folder / name for name in ("trips.csv", "grant.json", "book.json")]
    original = b'id,day,route,bay,serial\r\n01,7,X,,"007"\r\n02,7,Y,,NA\r\n'
    target.write_bytes(original)
    root, author = [Ed25519PrivateKey.generate() for _ in range(2)]
    issuer = author.public_key().public_bytes_raw().hex()
    pin = root.public_key().public_bytes_raw().hex()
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

    def publish():
        bundle.write_bytes(
            encode(dict(charter=sign(root, charter), materials=[policy, copy, known]))
        )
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

    publish()
    refusal = invoke("evidence", "plan", grant, bundle, fail=True)
    assert "primary" in refusal["reason"] and target.read_bytes() == original
    print("CONTROL", refusal["reason"], flush=True)
    ref = identity(missing)
    charter["catalog"] = {ref: dict(scope={"route": "X"}, cost=1, firm=False)}
    permit.update(v=2, available=[ref], budget=1)
    grant.with_suffix(".clock").write_bytes(b"8")
    publish()
    permit["capture_sha256"] = digest(bundle.read_bytes())
    grant.write_bytes(encode(permit))
    plan = invoke("investigate", "collect", grant, bundle)
    assert plan["queries"] == [ref]
    assert [d["action"] for d in plan["decisions"]] == ["hold", "repair"]
    assert target.read_bytes() == original
    receipt = invoke("investigate", "apply", grant, bundle, plan["digest"])
    assert receipt["status"] == "applied"
    with target.open(newline="") as reader:
        assert list(csv.reader(reader))[1:] == [
            ["01", "7", "X", "", "007"],
            ["02", "7", "Y", "D", "NA"],
        ]
    invoke("evidence", "undo", receipt["txn_id"], receipt["head"])
    assert target.read_bytes() == original
    print("VERIFIED independent repair, protected hold and byte recovery")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        main(Path(directory))
