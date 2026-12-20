"""Run the installed evidence command on two possible interpretations of one file."""

import csv
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def sign(key, body):
    return {"body": body, "signature": key.sign(encode(body)).hex()}


def run(folder):
    target = folder / "trips.csv"
    original = b'id,day,route,bay,serial\r\n01,7,R,,"007"\r\n02,7,R,B,"NA"\r\n'
    target.write_bytes(original)
    root, desk = [Ed25519PrivateKey.generate() for _ in range(2)]
    issuer = desk.public_key().public_bytes_raw().hex()
    grant = dict(
        v=1,
        target=str(target),
        reader="dispatch",
        column="bay",
        root=root.public_key().public_bytes_raw().hex(),
        edition=1,
        as_of=8,
        expires=10,
        source_sha256=hashlib.sha256(original).hexdigest(),
        effects=["fill"],
        previous=None,
        limit=10,
    )
    mandate = folder / "grant.json"
    bundle = folder / "records.json"
    mandate.write_bytes(encode(grant))

    def capture(value):
        def page(name, text):
            return sign(
                desk,
                dict(
                    edition=grant["edition"],
                    issuer=issuer,
                    reader="dispatch",
                    column="bay",
                    name=name,
                    recorded=8,
                    text=text,
                ),
            )

        def identity(envelope):
            return hashlib.sha256(encode(envelope["body"])).hexdigest()

        pages = [
            page("station", "from,until,route,bay\n1,9,R,B\n"),
            page("terms", "From 1 until 9 for all, take bay from station unless appeals."),
        ]
        text = (
            "Identify records by id and date them by day.\n"
            f"{issuer} may issue history, notices, decisions through 12."
        )
        charter = dict(
            edition=grant["edition"],
            reader="dispatch",
            column="bay",
            as_of=8,
            files=[identity(p) for p in pages],
        )
        if value is not None:
            choice = page("choice", f"Decisions for appeals\nfrom,until,id,bay\n1,9,01,{value}\n")
            pages.append(choice)
            text += f"\nAll appeals decisions must be registered here. Through 8 we recorded {identity(choice)}."
        charter["text"] = text
        bundle.write_bytes(encode(dict(charter=sign(root, charter), materials=pages)))

    def command(action, *args, fail=False):
        result = subprocess.run(
            ["dataforge", "evidence", action, str(target), *map(str, args)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert bool(result.returncode) == fail, (action, result.stdout, result.stderr)
        return None if fail else json.loads(result.stdout)

    capture(None)
    unseen = command("plan", mandate, bundle)
    assert {d["action"] for d in unseen["decisions"]} == {"hold"}
    assert "appeals" in unseen["decisions"][0]["reason"]
    command("apply", mandate, bundle, "0" * 64, fail=True)
    outcomes = []
    for value, expected in [("", "preserve"), ("B", "repair")]:
        capture(value)
        decision = command("plan", mandate, bundle)
        assert [d["action"] for d in decision["decisions"]] == [expected, "preserve"]
        assert target.read_bytes() == original
        outcomes.append(expected)
    digest = decision["digest"]
    mandate.write_bytes(encode(dict(grant, effects=[])))
    command("apply", mandate, bundle, digest, fail=True)
    assert target.read_bytes() == original
    mandate.write_bytes(encode(grant))
    preview = folder / "preview.json"
    preview.write_bytes(encode(decision))
    assert command("verify", mandate, bundle, preview) == decision
    receipt = command("apply", mandate, bundle, digest)
    with target.open(newline="") as stream:
        assert list(csv.reader(stream)) == [
            ["id", "day", "route", "bay", "serial"],
            ["01", "7", "R", "B", "007"],
            ["02", "7", "R", "B", "NA"],
        ]
    assert receipt["status"] == "applied"
    monday = target.read_bytes()
    grant.update(
        edition=2,
        effects=["amend"],
        source_sha256=hashlib.sha256(monday).hexdigest(),
        previous={k: receipt[k] for k in ("txn_id", "head")},
    )
    mandate.write_bytes(encode(grant))
    capture("C")
    revised = command("plan", mandate, bundle)
    amendment = command("run", mandate, bundle)
    assert amendment["plan"] == revised
    assert target.read_bytes() == monday.replace(b"01,7,R,B", b"01,7,R,C")
    assert command("status", amendment["txn_id"])["head"] == amendment["head"]
    command("undo", amendment["txn_id"], amendment["head"])
    assert target.read_bytes() == monday
    command("undo", receipt["txn_id"], receipt["head"])
    assert target.read_bytes() == original
    print(
        json.dumps(
            dict(
                before="hold",
                alternatives=outcomes,
                amended="C",
                restored=True,
                sha256=hashlib.sha256(original).hexdigest(),
            )
        )
    )


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        run(Path(directory))
