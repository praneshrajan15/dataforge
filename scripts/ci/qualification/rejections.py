"""Do not let an ambiguous or displaced instrument change any physical reader."""

from materials import issues, paper, raw
from trial import HOME, call, digest, emit, install, issue, read, service


def qualify(label, texts):
    db, path, grant, publisher = install(label, ["csv", "sql", "xlsx"], "catalog")
    command = [str(HOME / "base/bin/reporting-engine"), "v2-follow", str(path), "--once"]
    previous = {}
    prior = None
    for rev, (period, docs) in enumerate(issues(0, 83)[:3], 1):
        if rev == 3:
            docs = [paper(f"P{i}", text, 30) for i, text in enumerate(texts)]
        data = raw(0, 83, period, "closed")[0] if period else {}
        prior = issue(
            db, publisher, grant, digest(prior) if prior else "", rev, (period, docs, data), {}
        )
        emit(label, f"source{rev}", prior)
        if rev < 3:
            for original in service(path, "pending"):
                source = service(path, "snapshot", original)
                candidate = call("engine", command, source)
                ticket = service(
                    path, "publish", original, proof=candidate, context=source["context"]
                )
                assert "refused" not in ticket, ticket
                seen = service(path, "observe", original)
                claims = read(seen, grant["body"]["observer"])["claims"]
                assert [claims[k] for k in ["siteA", "siteB", "total"]] == [[0], [1], [1]]
                previous[original] = [ticket, seen]
    assert len(previous) == 4
    emit(label, "originals", previous)
    task = "Group/3/3"
    snap = service(path, "snapshot", task)
    assert "refused" not in snap, snap
    proposal = call("engine", command, snap)
    assert "hold" in proposal, proposal
    forged = dict(proposal, claims={"siteA": [1], "siteB": [0], "total": [1]})
    denied = service(path, "publish", task, proof=forged, context=snap["context"])
    assert "refused" in denied
    for table in ("archive", "reader", "observed", "current_report"):
        assert {k for (k,) in db.execute(f"SELECT DISTINCT task FROM {table}")} == set(previous)
    for original, (ticket, seen) in previous.items():
        assert service(path, "observe", original) == seen
        assert db.execute("SELECT ticket FROM archive WHERE task=%s", (original,)).fetchone() == (
            ticket,
        )
    print("HELD", label, "prior editions preserved", denied)
    db.close()


qualify("waiver", ["Waiver refund 3 for Group: count sites where present."])
qualify("undated", ["Policy for Group: count sites where present."])
qualify(
    "conflict",
    [
        "Policy for Group from 3: count sites where present.",
        "Policy for Group from 3: count sites where opened.",
    ],
)
