"""Offline publisher and supervisor. Isolated principals see only their current authority."""
import base64
import grp
import json
import os
import pwd
import subprocess
import sys
import traceback
import zlib
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb
from reporting_engine.ports import HOME, connect, digest, read, sign, wire
from reporting_engine.service_media import source

from audit import audit, obligations

CALENDAR = [5, 10, 15, 20, 30, 35, 40, 45, 50]


def emit(arm, label, value):
    encoded = base64.b64encode(zlib.compress(wire(value), 9)).decode()
    for i in range(0, len(encoded), 3000):
        print("SEALED", arm, label, i//3000, encoded[i:i+3000], flush=True)


def call(user, args, request):
    peer = pwd.getpwnam(user)
    groups = [grp.getgrnam("readers").gr_gid] if user in ("recipient", "broker", "observer") else []
    result = subprocess.run(args, input=wire(request), user=peer.pw_uid, group=peer.pw_gid,
                            extra_groups=groups, stdout=subprocess.PIPE, check=True, timeout=48,
                            cwd=HOME/user, env={"HOME": str(HOME/user), "LANG": "C.UTF-8",
                            "PATH": "/usr/bin:/bin", "GITHUB_ACTIONS": "true",
                            "PYTHONDONTWRITEBYTECODE": "1"})
    return json.loads(result.stdout)


def service(path, action, rev, **fields):
    peer = {"ask": "broker", "observe": "observer"}.get(action, "recipient")
    return call(peer, [str(HOME/"base/bin/python"), "-B", "-I", "-m", "reporting_engine.registry",
                       str(path)], dict(action=action, rev=rev, **fields))


def install(arm, formats, start):
    dbname = "demo"+arm
    with psycopg.connect(host=str(HOME/"socket"), dbname="postgres", autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {dbname}")
        admin.execute(f"REVOKE CONNECT ON DATABASE {dbname} FROM public")
        admin.execute(f"GRANT CONNECT ON DATABASE {dbname} TO broker,observer,recipient")
    path = HOME/dbname
    db = connect(path)
    db.execute(files("reporting_engine").joinpath("002.sql").read_text())
    keys = {role: Ed25519PrivateKey.generate() for role in
            ("owner", "publisher", "recipient", "observer", "broker")}
    public = {name: k.public_key().public_bytes_raw().hex() for name, k in keys.items()}
    for peer in ("recipient", "observer", "broker"):
        key = HOME/peer/"key"
        key.write_bytes(keys[peer].private_bytes_raw())
        os.chown(key, pwd.getpwnam(peer).pw_uid, -1)
        key.chmod(0o400)
    authority = sign(keys["owner"], dict(**public, db=dbname, purpose="service-v1", formats=formats,
                     start=start, root="offline", rights=["activate","snapshot","ask","publish","observe"],
                     calendar=CALENDAR, until=90, budget=2, limits=[2, 3, 30]))
    db.execute("INSERT INTO ticks(t) VALUES(0)")
    db.execute("INSERT INTO mandate VALUES(%s,%s,NULL)", (public["owner"], Jsonb(authority)))
    assert service(path, "activate", 0) == {"active": True}
    emit(arm, "grant", authority)
    return db, path, authority, keys["publisher"]


def issue(db, publisher, grant, previous, rev, data, media):
    x, vault = data
    at = CALENDAR[rev-1]
    if rev not in media:
        media[rev] = {} if rev == 6 else source(x, grant["body"]["formats"])
    fileset = media[rev]
    page = sign(publisher, dict(grant=digest(grant), rev=rev, at=at, previous=previous,
                scope="complete-period", period=x["live"]["end"], data=digest(x), files=digest(fileset),
                withheld=rev == 6, retain=90))
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(6801)")
        db.execute("UPDATE ticks SET t=%s", (at,))
        db.execute("INSERT INTO publications VALUES(%s,%s,%s)", (rev, Jsonb(page), Jsonb(fileset)))
        pointer = sign(publisher, dict(root="offline", head=digest(page), grant=digest(grant)))
        db.execute("INSERT INTO catalog VALUES('offline',%s) ON CONFLICT(id) DO UPDATE "
                   "SET pointer=excluded.pointer", (Jsonb(pointer),))
        for k, value in vault.items():
            db.execute("INSERT INTO vault VALUES(%s,%s,%s)", (rev, k, value))
    return page


def guards(db, path, rev, request):
    # Protect an independent edit, a stale proposal and revoked authority.
    for change, restore in (("edit=1", "edit=0"), ("revoked=true", "revoked=false"),
                            ("t=90", "t=5")):
        db.execute("UPDATE ticks SET "+change)
        assert "refused" in service(path, "publish", rev, **request)
        db.execute("UPDATE ticks SET "+restore)
    assert "refused" in service(path, "publish", rev, **dict(request, context={}))
    assert "refused" in service(path, "publish", rev, **dict(request, proof={"hold":"conflict"}))
    assert not db.execute("TABLE archive").fetchall()
    print("GUARDS protected edit, revoked and expired grant, stale context, false conflict")


def reconcile(arm, command, path, db, pages, wave):
    released = {r for r, in db.execute("SELECT rev FROM archive")}
    pending = [r for r, page in pages.items() if not page["body"]["withheld"] and r not in released]
    for rev in reversed(pending):
        moves = []
        while True:
            packet = service(path, "snapshot", rev)
            ctx, x = packet["context"], packet["input"]
            proposal = call(arm, command, x)
            if wave == 0 and arm == "engine" and rev == 1:
                embedded = call(arm, [str(HOME/"app/bin/dataforge"), "report", "autonomous",
                                      "propose", str(path)], x)
                assert embedded == proposal
                print("MIRROR installed host matches the standalone proposal")
            moves.append([ctx, proposal])
            emit(arm, f"move{rev}.{len(moves)}", [ctx, proposal])
            if "ask" not in proposal:
                break
            response = service(path, "ask", rev, context=ctx, id=proposal["ask"])
            emit(arm, f"read{rev}.{len(moves)}", response)
            assert "refused" not in response, response
        request = dict(context=ctx, proof=proposal)
        if rev == 1 and wave == 0:
            guards(db, path, rev, request)
        ticket = service(path, "publish", rev, **request)
        emit(arm, f"effect{rev}", ticket)
        assert "refused" not in ticket, ticket
        if rev == 1:
            # Lose the client's acknowledgement. Two new clients compete on the accepted basis.
            with ThreadPoolExecutor(max_workers=2) as pool:
                retries = [pool.submit(service, path, "publish", rev, **request) for _ in range(2)]
                assert all(task.result() == ticket for task in retries)
        seen = service(path, "observe", rev, context=ctx)
        emit(arm, f"seen{rev}", seen)
        assert "refused" not in seen, seen
        yield rev, moves, ticket, seen


def run(arm, wave, seed, medium, start, prepared, make, media):
    formats = ["csv", "xlsx", "sql"] if medium == "linked" else [medium]
    db, path, grant, publisher = install(arm, formats, start)
    command = ([str(HOME/"base/bin/reporting-engine"), "propose", str(path)] if arm == "engine"
               else ["/usr/bin/python3", "-I", "incumbent.py"])
    previous = ""
    pages, history = {}, {}
    try:
        for r in range(1, 10):
            # The same signed physical input bytes are reused by the other installation.
            page = issue(db, publisher, grant, previous, r, make(wave, seed, r, prepared), media)
            pages[r] = page
            previous = digest(page)
            emit(arm, f"source{r}", page)
            if r in (2, 3):
                assert not db.execute("SELECT 1 FROM archive WHERE rev>1").fetchone()
                print("OUTAGE", arm, r, "pending", sorted(set(range(1, r+1))-history.keys()))
                continue
            if r == 6:
                assert "refused" in service(path, "snapshot", r)
            for n, moves, ticket, seen in reconcile(arm, command, path, db, pages, wave):
                answers = [a for a, in db.execute("SELECT packet FROM answers WHERE rev=%s ORDER BY seq",
                                                  (n,))]
                history[n] = [moves, answers, ticket, seen]
        assert set(history) == set(obligations())
        for n, ticket, proof, output in db.execute("TABLE archive"):
            from reporting_engine.service_media import observe
            assert ticket == history[n][2] and digest(proof) == ticket["body"]["proof"]
            assert digest(output) == ticket["body"]["files"]
            assert observe(output, formats) == read(history[n][3], grant["body"]["observer"])["claims"]
        assert db.execute("SELECT rev FROM dashboard").fetchone() == (9,)
        assert db.execute("SELECT count(*) FROM observed").fetchone() == (8,)
        result = dict(grant=grant, pages=pages, history=history, seed=seed, wave=wave,
                      prepared=prepared, start=start, medium=medium)
        emit(arm, "ledger", result)
        return audit(result, make)
    finally:
        emit(arm, "prefix", dict(archive=db.execute("SELECT rev,ticket FROM archive").fetchall(),
             observed=db.execute("TABLE observed").fetchall(), reads=db.execute("TABLE answers").fetchall()))
        db.close()


if __name__ == "__main__":
    wave, seed, medium, start, knowledge = sys.argv[1:]
    wave, seed = int(wave), int(seed, 16)
    seed = int(digest([seed, medium, start])[:16], 16)
    print("INCIDENT", wave, seed, medium, start, knowledge)
    if wave:
        from populations import make, structure
        print("STRUCTURE", structure(wave))
    else:
        from practice import make
    outcomes, media = {}, {}
    for arm in ("engine", "incumbent"):
        try:
            outcomes[arm] = run(arm, wave, seed, medium, start, knowledge == "prepared", make, media)
            print("SUMMARY", arm, json.dumps(outcomes[arm], separators=(",", ":")))
        except Exception:
            traceback.print_exc()
    assert len(outcomes) == 2
    assert outcomes["engine"]["commitment"] == outcomes["incumbent"]["commitment"]
    assert all(not v["regret"] for v in outcomes.values()), outcomes
