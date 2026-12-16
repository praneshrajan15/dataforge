"""Two matched procedures. Facts are instantiated only after the code is pinned."""

import hashlib
import json
import random
import secrets
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

from coordinator import Rights, finish, heads, locked, reconcile, setup, start, sweep
from discovery import Event, Mapping, Point
from judge import Fault, Register, assess, audit_switches, consume
from repair import Feed, investigate, publish, read, stage_all
from rules import Block
from surfaces import Line, book_save, csv_read, digest, init_db, recalc
from test_recovery import archive
from test_repair import REPORTS, STARTS, as_rows, grant_for, supply

ROOT = Path(__file__).parent
SEAL = ROOT / "pinned.sha256"


def fingerprint() -> str:
    """Hash every trial module together with the environment and shared source identity."""
    result = hashlib.sha256()
    for path in sorted([*ROOT.glob("*.py"), ROOT / "run.sh",
                        Path(".github/workflows/session-7-report-repair.yml"),
                        Path("tests/reports/cases/weekly/history.json"), Path("pyproject.toml")]):
        result.update(path.name.encode() + b"\x00" + hashlib.sha256(path.read_bytes()).digest())
    return result.hexdigest()


def demand(condition: bool, message: str) -> None:
    if not condition:
        raise Fault(message)


def population(seed: str) -> tuple:
    """Build source facts and independent expected balances without executing a contender."""
    rng = random.Random(seed)
    days = rng.sample(range(1, 29), 4)
    keys = [("current", f"2026-08-{d:02}") for d in days[:3]]
    protected = ("spare", f"2026-08-{days[3]:02}")
    rows, links, inputs, signals, amounts, follow = [], [], {}, [], {}, {}
    for j, key in enumerate(keys):
        # The vendor sends a gross line containing a separately reported reserve.
        gross = j < 2
        principal = rng.randrange(71, 146)
        reserve = rng.randrange(1, 4)
        extra = rng.randrange(1, 3)
        source = "gross" if gross else "primary"
        event = secrets_from_seed(rng)
        link = Mapping(key, source, "q" if gross else "p", event, "aug", "p" if gross else None)
        links.append(link)
        signals.extend([Event(key, source, event, gross, "aug"),
                        Event(key, source, event + "x", not gross, "aug")])
        point = (Point(reserve, principal + reserve + 5, extra, 5, 1) if gross else
                 Point(principal, principal, extra, 5, 0))
        inputs[key] = point
        amounts[key] = principal + extra + (0 if gross else 5)
        if gross:
            # First two rows have equal and opposite errors, invisible in the total.
            drift = 5 if j == 0 else -5
            old = Point(reserve, principal + reserve + drift, extra, 5, 0)
            rows.append(Line(key, old, ("q", "-p", "b"), "saved adjustment"))
            follow[key] = amounts[key] + (3 if j == 0 else -1)
        else:
            rows.append(Line(key, point, ("p", "open", "b"), "independent event"))
            follow[key] = amounts[key]
    rows.append(Line(protected, Point(5, 5, 0, 5, 0), ("p",), "do not alter"))
    amounts[protected] = follow[protected] = 5
    rng.shuffle(rows)
    rng.shuffle(signals)
    rng.shuffle(links)
    original = {r.key: amounts[r.key] + (5 if r.key == keys[0] else -5 if r.key == keys[1] else 0)
                for r in rows}
    current = {k: amounts[k] for k in original}
    following = {k: follow[k] for k in original}
    demand(original != current and sum(original.values()) == sum(current.values()), "weak control")
    evidence = Feed(tuple(signals), inputs, {})
    next_inputs = dict(inputs)
    for key, step in zip(keys[:2], (3, -1)):
        delta = rng.choice((-1, 1))
        next_inputs[key] = replace(inputs[key], p=inputs[key].p + delta, q=inputs[key].q + step + delta)
        if not 0 <= next_inputs[key].p <= 3:
            next_inputs[key] = replace(inputs[key], q=inputs[key].q + step)
    return (tuple(rows), tuple(links), original, evidence, current,
            replace(evidence, inputs=next_inputs), following, keys)


def secrets_from_seed(rng: random.Random) -> str:
    return f"e{rng.getrandbits(48):012x}"


def incident(folder: Path, names: tuple, method: str, materials: tuple) -> dict:
    rows, links, original, evidence, current, newer, following, keys = materials
    grant = grant_for(names, tuple(original), links)
    initial = supply(folder, names, rows, original)
    if names == REPORTS:
        # A later independent term arrives on the same formula while the first
        # candidate is pending. The initial plan must never reach the register.
        prior = folder / "earlier.xlsx"
        untouched = tuple(replace(r, point=replace(r.point, b=0), expr=("q", "-p"))
                          if r.key == keys[0] else r for r in rows)
        book_save(prior, untouched)
        recalc(prior)
        early_inputs = dict(evidence.inputs)
        early_inputs[keys[0]] = replace(early_inputs[keys[0]], b=0)
        old_feed = replace(evidence, inputs=early_inputs)
        first = {"sheet": prior}
        earlier = investigate(read(first, grant, 0), grant, old_feed, method)
        queued = stage_all(folder, earlier, first, 0)
        try:
            publish(earlier, {"sheet": initial["sheet"]}, queued, grant, old_feed, 1)
        except Block as exc:
            demand(str(exc) == "stale plan", "later edit guard")
            print("REPLAN", method, digest(prior), digest(initial["sheet"]))
        else:
            raise Fault("overwritten later edit")
    register = Register(folder, initial)
    expected_log = register.history()
    initial_read = read(initial, grant, 0)
    for recipient in names:
        demand(initial_read[recipient].values == original, "incorrect setup")
    target = next(r for r in links if r.key == keys[0])
    without = tuple(e for e in evidence.versions if e.event != target.event)
    conflict = (*evidence.versions, Event(target.key, target.source, target.event, False, "aug"))
    holds = []
    for versions, reason in ((without, "missing event"), (conflict, "conflicting event")):
        try:
            investigate(initial_read, grant, replace(evidence, versions=versions), method)
        except Block as exc:
            demand(str(exc) == reason, "wrong abstention")
            holds.append(reason)
        else:
            raise Fault("uncertain change")
    audit_switches(register.history(), expected_log)
    records, proposals = [], []
    for tick, feed, wanted in ((0, evidence, current), (5, newer, following)):
        live = register.current()
        before = read(live, grant, tick)
        t0 = time.monotonic()
        plan = investigate(before, grant, feed, method)
        demand(time.monotonic() - t0 < 30, "computation budget")
        for key in keys[:2]:
            decision = plan.proofs[key]
            demand(decision.coverage == 6432, "incomplete cross product")
            demand(decision.expression not in {r.expr for r in rows}, "injected solution")
            proposals.append((key, decision.expression, decision.coverage))
        staged = stage_all(folder, plan, live, tick + 1)
        if tick == 0:
            try:
                publish(plan, live, staged, grant, feed, grant.expires)
            except Block as exc:
                demand(str(exc) == "authority", "expiry reason")
                holds.append("expired")
            else:
                raise Fault("publication after expiry")
        chosen = publish(plan, register.current(), staged, grant, feed, tick + 2)
        demand(all(chosen[n] != live[n] for n in names), "missing delivery")
        register.insert(chosen)
        expected_log.append({k: str(v) for k, v in staged.items()})
        audit_switches(register.history(), expected_log)
        observed = [consume(n, v, tick + 3) for n, v in register.current().items()]
        targets = {n: (Path(staged[n]).name, as_rows(wanted)) for n in names}
        demand(assess(observed, targets, tick + 5) == 0, "late")
        records.extend(observed)
        for recipient, result in read(register.current(), grant, tick + 3).items():
            for prior, after in zip(before[recipient].rows, result.rows, strict=True):
                demand(prior.note == after.note and prior.point.b == after.point.b, "edit lost")
                if prior.key not in keys[:2]:
                    demand(prior == after, "unnecessary edit")
                else:
                    demand(after.point == feed.inputs[after.key], "wrong inputs")
        if names == REPORTS and tick == 0:
            interrupted(folder, live, chosen, wanted)
    demand(read(initial, grant, 9) == initial_read, "history lost")
    demand(Counter(r.recipient for r in records) == Counter(names * 2), "receipt population")
    return {"method": method, "start": names, "holds": holds, "proofs": proposals,
            "observations": [vars(r) for r in records], "switches": register.history(),
            "candidates": plan.attempts}


def interrupted(folder: Path, before: dict, after: dict, expected: dict) -> None:
    """Replay the same correction on a pausable consumer using a separate clock."""
    db = folder / "scheduler.db"
    setup(db, before["query"], str(before["file"]))
    start(db, Rights(), (after["query"], str(after["file"])), -1)
    proc = subprocess.run([sys.executable, str(ROOT / "coordinator.py"), str(db)],
                          check=False, timeout=10)
    demand(proc.returncode == 73, "missing interruption")
    def verify(sql, exported):
        for key, artifact in (("query", sql), ("file", exported)):
            demand(consume(key, artifact, 6).values == as_rows(expected), "unmatched resume")
    demand(finish(db, Rights(), 6, verify) == "resumed", "failed recovery")
    with locked(db) as conn:
        head = heads(conn)
        data = Path(after["file"]).read_bytes()
        conn.executemany("INSERT INTO obligations VALUES(?,1,'required',?)", [(0, data), (5, data)])
        conn.execute("INSERT INTO accepted VALUES(5,1,?,6)", (data,))
    reconcile(db, head["query"], head["file"], verify)
    statuses = sweep(db, 6, Rights(), "recovery")
    demand(statuses == {(0, 1): "recovered late", (5, 1): "verified"}, "calendar")
    demand(archive(db, 0, 1) == (as_rows(expected), 6), "archive")
    with locked(db) as conn:
        demand(heads(conn)["dashboard"] == (5, "latest"), "rollback")
        demand(conn.execute("SELECT count(*) FROM log WHERE kind='execution'").fetchone() == (1,),
               "duplicate")
    demand(csv_read(after["file"]).version == digest(after["file"]), "archive identity")
    print("RESUME", statuses, digest(after["file"]), archive(db, 0, 1))


def run() -> None:
    seal = fingerprint()
    print("SEAL", seal)
    if not SEAL.exists():
        print("Practice only")
        return
    demand(SEAL.read_text().strip() == seal, "changed implementation")
    init_db()
    seed = secrets.token_hex(16)
    print("REVEAL", seed)
    inputs = population(seed)
    expected = Counter((arm, names) for arm in ("search", "native") for names in STARTS)
    done = Counter()
    for i, names in enumerate(STARTS):
        for arm in (("search", "native") if i % 2 else ("native", "search")):
            with tempfile.TemporaryDirectory() as folder:
                result = incident(Path(folder), names, arm, inputs)
                print("TRIAL", json.dumps(result))
                done[(arm, names)] += 1
    demand(done == expected and len(done) == 8, "comparison membership")
    print("COMPLETE", sum(done.values()))


if __name__ == "__main__":
    run()
