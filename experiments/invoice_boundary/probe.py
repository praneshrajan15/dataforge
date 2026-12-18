"""Exercise invoice controls against real isolated workers and signed physical readers."""
import base64
import csv
import io
import json
import os
import pwd
import secrets
import sys
import time
import zlib
from importlib.resources import files
from pathlib import Path

from psycopg.types.json import Jsonb
from reporting_engine.ports import HOME, digest, read, sign, wire

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rule_discovery"))
from judge import check  # noqa: E402
from practice import prose  # noqa: E402
from publisher_rules import CALENDAR, Publisher, tables  # noqa: E402
from trial import admin, spawn  # noqa: E402

ISSUE = "Use the invoice date for this adjustment."
SETTLE = "The settlement date governs the adjustment."
DELIVERY = "Use the delivery date, not the invoice date, for this adjustment."
CUT = "2025-07-01"
FIELDS = dict(key="v1", issued="v2", settled="v3", gross="v4", reserve="v5", exempt="v6")
SCALES = {"gross": 1, "reserve": 1}
LAB = str(HOME / "demoengine")
BIN = str(HOME / "base/bin/reporting-engine")


def item(key: str, issued: str, settled: str, amount: int, fee: int, exempt: int) -> dict:
    return dict(key=key, issued=issued, settled=settled, gross=amount, reserve=fee, exempt=exempt)


def edition(pub: Publisher, n: int, clause: str, same_side: bool) -> dict:
    """Supply no historical crossing that would already resolve the question."""
    at = CALENDAR[n-1]
    past = [
        dict(item("A", "2025-06-24", "2025-06-25", 31, 9, 0), reported=31),
        dict(item("B", "2025-06-24", "2025-06-25", 27, 6, 1), reported=27),
        dict(item("C", CUT, "2025-07-03", 47, 8, 0), reported=39),
        dict(item("D", CUT, "2025-07-02", 25, 5, 1), reported=20),
    ]
    live = [item("E", "2025-06-29", "2025-06-30" if same_side else "2025-07-02", 37, 7, 0),
            item("F", CUT, "2025-07-04", 18, 3, 1)]
    refs, allowed, required = [], [], []
    for text, retired, needed in [
        (f"The adjustment is effective from {CUT}.", False, True),
        (clause, False, True), (SETTLE, True, False),
        ("For reference only. Office closed on Sundays.", False, False),
    ]:
        if not text:
            continue
        identity = pub.ident()
        refs.append(pub.store(dict(id=identity, text=text, rev=n, use="report", published=at,
                                   retain=150, retired=retired)))
        if not retired:
            allowed.append(identity)
        if needed:
            required.append(identity)
    prior = [dict(key="E", id=str(t), outcome=True, threshold=t) for t in (30, 35)]
    grids = dict(History=tables(FIELDS, SCALES, past, True),
                 Ledger=tables(FIELDS, SCALES, live, False))
    pub.issue(dict(rev=n, at=at, withheld=False, fragments=refs, prior=prior, menu=[],
                   sources=pub.encode(grids, n)))
    return dict(fields=FIELDS, scales=SCALES, rows=live, required=required, allowed=allowed,
                basis={ISSUE: "issued", SETTLE: "settled"}.get(clause),
                reads=[], factor=-1, waiver=False, effective=CUT)


def call(args: list[str], ok: bool = True) -> dict:
    proc = spawn("engine", args, True)
    output, _ = proc.communicate(timeout=15)
    assert (proc.returncode == 0) == ok, (args, output)
    return json.loads(output) if ok else {}


def evidence(n: int, data: dict) -> None:
    """Retain signed evidence before evaluating the exposed result."""
    encoded = base64.b64encode(zlib.compress(wire(data), 9)).decode()
    for i in range(0, len(encoded), 3000):
        print("INVOICE", n, i // 3000, encoded[i:i+3000], flush=True)


def exercise(db, pub: Publisher, green: bool, jobs: list) -> None:
    cases = [("", True, ""), ("", False, ""), (DELIVERY, False, ""),
             ("", False, "fragment"), ("", False, "copy"), ("", False, "explanation"),
             ("", True, "omit"), (ISSUE, False, ""), (SETTLE, False, "")]
    if green:
        cases[1] = ("", False, "equivalent")
    previous = ""
    for n, (clause, same, fault) in enumerate(cases, 1):
        expected = edition(pub, n, clause, same)
        with db.transaction():
            db.execute("SELECT pg_advisory_xact_lock(5077)")
            pub.publish(db, n)
        attempt = {}
        if fault:
            attempt = call([str(HOME / "base/bin/python"), "submit.py", LAB, str(n), fault])
            evidence(-n, attempt)
            accepted = not green or fault == "equivalent"
            assert attempt["direct"] == attempt["submitted"] == accepted, attempt
            if not accepted:
                assert not db.execute("SELECT 1 FROM attempts WHERE rev=%s", (n,)).fetchone()
        if n == 1:
            worker = spawn("engine", [BIN, "follow", LAB])
            jobs.append(worker)
        else:
            call([BIN, "follow", LAB, "--once"])
        stopped = green and clause == DELIVERY
        if stopped:
            assert db.execute("SELECT reason FROM gaps WHERE rev=%s", (n,)).fetchone()
            assert not db.execute("SELECT 1 FROM attempts WHERE rev=%s", (n,)).fetchone()
            print("HELD", n, db.execute("TABLE gaps").fetchall())
            continue
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if db.execute("SELECT count(*) FROM witnessed WHERE rev=%s", (n,)).fetchone() == (3,):
                break
            time.sleep(.05)
        else:
            raise RuntimeError((n, db.execute("TABLE gaps").fetchall()))
        if n == 1:
            worker.kill()
            worker.wait(timeout=8)
            retry = spawn("engine", [BIN, "follow", LAB, "--once"])
            jobs.append(retry)
            call([BIN, "follow", LAB, "--once"])
            assert retry.wait(timeout=10) == 0
        proposal = db.execute("SELECT proposal FROM attempts WHERE rev=%s", (n,)).fetchone()[0]
        value, artifact = db.execute("SELECT payload,files FROM editions WHERE rev=%s",
                                     (n,)).fetchone()
        impacts = db.execute("SELECT impact FROM assessments WHERE rev=%s", (n,)).fetchone()[0]
        board = db.execute("SELECT rev,payload FROM current_report").fetchone()
        tickets = db.execute("SELECT reader,r.packet,w.packet FROM receipts r "
                             "JOIN witnessed w USING(rev,reader) WHERE rev=%s ORDER BY seq",
                             (n,)).fetchall()
        evidence(n, dict(proposal=proposal, source=pub.snapshots[n], files=artifact, board=board,
                         impact=impacts, tickets=tickets))
        assert {reader for reader, _, _ in tickets} == {"archive", "decision", "dashboard"}
        for name, ticket, witness in tickets:
            receipt = read(ticket, pub.public["receiver"])
            observation = read(witness, pub.public["observer"])
            assert receipt["previous"] == previous and receipt["proposal"] == digest(proposal)
            previous = digest(ticket)
            assert observation["ticket"] == previous and receipt["reader"] == name
            assert receipt["value"] == observation["value"] == digest(value)
            assert receipt["files"] == digest(artifact)
        header, *rows = csv.reader(io.StringIO(artifact["csv"]), strict=True)
        assert header == ["reference", "minimum", "maximum"] and len(rows) == 2
        assert {key: [int(low), int(high)] for key, low, high in rows} == value
        assert board == (n, value) and value["F"] == [15, 15]
        valid = True
        try:
            check(expected, proposal["decision"], [])
        except AssertionError:
            valid = False
        print("EXPOSURE", n, clause, fault, value, impacts, "judge", valid, flush=True)
        assert valid == (green or (clause != DELIVERY and fault not in {"fragment", "copy", "omit"}))
        if n == 2:
            assert value["E"] == [30, 37] and impacts == {"30": "unchanged", "35": "uncertain"}
        if not green and n in (3, 4):
            assert value["E"] == ([30, 30] if n == 3 else [37, 37])
            # The ordinary parser reproduces its own unsupported event choice.
            call([BIN, "verify", LAB], ok=n == 3)
    if green:
        view = call([BIN, "verify", LAB])
        # The next edition arrived before the held dashboard fell due.
        assert sorted(view["missing"]) == [[3, "archive"], [3, "decision"]]
        assert db.execute("SELECT count(*) FROM receipts").fetchone() == (24,)


def main(mode: str) -> None:
    """Install a publisher and delegate exactly once before the first release."""
    assert mode in {"red", "green"} and not sys.flags.optimize
    pub = Publisher(secrets.token_hex(32), "csv", "catalog", "bare", prose, True)
    pub.feed.clear()
    pub.answers.clear()
    with admin() as control:
        control.execute("CREATE DATABASE demoengine")
        control.execute("REVOKE CONNECT ON DATABASE demoengine FROM public")
        control.execute("GRANT CONNECT ON DATABASE demoengine TO engine,broker,recipient,observer")
    with admin("demoengine") as db:
        db.execute(files("reporting_engine").joinpath("001.sql").read_text())
        grant = pub.install(db)
        grant["interpretation"] = "invoice-closed-v1"
        db.execute("UPDATE authority SET grant_packet=%s", (Jsonb(sign(pub.keys["owner"], grant)),))
        evidence(0, dict(authority=db.execute("TABLE authority").fetchone(), initial=pub.snapshots[0]))
        jobs = []
        try:
            call([BIN, "activate", LAB])
            for role, key in [("recipient", "receiver"), ("observer", "observer")]:
                path = HOME / role / "key"
                path.write_bytes(pub.keys[key].private_bytes_raw())
                os.chown(path, pwd.getpwnam(role).pw_uid, -1)
                path.chmod(0o400)
                jobs.append(spawn(role, [str(HOME / "base/bin/reporting-service"), role, LAB]))
            exercise(db, pub, mode == "green", jobs)
        finally:
            for job in jobs:
                if job.poll() is None:
                    job.terminate()
                    job.wait(timeout=10)
            evidence(100, dict(receipts=db.execute("TABLE receipts").fetchall(),
                               seen=db.execute("TABLE witnessed").fetchall(),
                               gaps=db.execute("TABLE gaps").fetchall(),
                               attempts=db.execute("TABLE attempts").fetchall()))


if __name__ == "__main__":
    main(sys.argv[1])
