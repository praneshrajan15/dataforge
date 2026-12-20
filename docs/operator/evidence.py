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
    grant = dict(v=1, target=str(target), reader="dispatch", column="bay",
                 root=root.public_key().public_bytes_raw().hex(), edition=1,
                 as_of=8, expires=10, write=True, limit=10)
    mandate = folder / "grant.json"
    bundle = folder / "records.json"
    mandate.write_bytes(encode(grant))
    anchors = [{"id": "01", "day": "7", "route": "R", "serial": "007"},
               {"id": "02", "day": "7", "route": "R", "serial": "NA"}]
    power = dict(issuer=issuer, column="bay", roles=["value", "rule", "event"], until=12)
    charter = dict(edition=1, reader="dispatch", key="id", date="day", powers=[power],
                   required=["table", "terms"], anchors=hashlib.sha256(encode(anchors)).hexdigest(),
                   channels={"appeals": dict(exclusive=True, through=8, members=["choice"])})

    def page(name, role, scope, **data):
        return sign(desk, dict(id=name, role=role, start=1, end=9, recorded=8, where=scope,
                              edition=1, issuer=issuer, reader="dispatch", column="bay", data=data))

    pages = [page("table", "value", {"route": "R"}, basis="station", value="B"),
             page("terms", "rule", {}, mode="lookup", basis="station", channels=["appeals"])]

    def capture(extra):
        bundle.write_bytes(encode(dict(charter=sign(root, charter), pages=pages + extra)))

    def command(action, *args, fail=False):
        result = subprocess.run(["dataforge", "evidence", action, str(target), *map(str, args)],
                                capture_output=True, text=True, timeout=30)
        assert bool(result.returncode) == fail, (action, result.stdout, result.stderr)
        return None if fail else json.loads(result.stdout)

    capture([])
    unseen = command("plan", mandate, bundle)
    assert {d["action"] for d in unseen["decisions"]} == {"hold"}
    assert "appeals" in unseen["decisions"][0]["reason"]
    command("apply", mandate, bundle, "0" * 64, fail=True)
    outcomes = []
    for value, expected in [("", "preserve"), ("B", "repair")]:
        capture([page("choice", "event", {"id": "01"}, channel="appeals", value=value)])
        decision = command("plan", mandate, bundle)
        assert [d["action"] for d in decision["decisions"]] == [expected, "preserve"]
        assert target.read_bytes() == original
        outcomes.append(expected)
    digest = decision["digest"]
    mandate.write_bytes(encode(dict(grant, write=False)))
    command("apply", mandate, bundle, digest, fail=True)
    assert target.read_bytes() == original
    mandate.write_bytes(encode(grant))
    receipt = command("apply", mandate, bundle, digest)
    with target.open(newline="") as stream:
        assert list(csv.reader(stream)) == [["id", "day", "route", "bay", "serial"],
                                            ["01", "7", "R", "B", "007"],
                                            ["02", "7", "R", "B", "NA"]]
    command("undo", receipt["txn_id"], receipt["head"])
    assert target.read_bytes() == original
    print(json.dumps(dict(before="hold", alternatives=outcomes, restored=True,
                          sha256=hashlib.sha256(original).hexdigest())))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        run(Path(directory))
