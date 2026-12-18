"""Independent receiver faults on a disclosed installation, outside the scored histories."""

from pathlib import Path

from publisher import Publisher, history

from dataforge.reports.autonomous.worker import load, reserve, sweep
from dataforge.reports.contract import Hold


def block(expected, function):
    try:
        function()
    except Hold as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError(expected)


def boundaries(admin):
    home = Path("/tmp/standing/admission")
    home.mkdir()
    (home/"web").mkdir()
    samples = history("authority",["csv"],True)
    issuer = Publisher(home,["csv"],False,samples)
    issuer.advance(1,1)
    key = issuer.owner.public_key().public_bytes_raw().hex()
    with admin() as master:
        master.execute("CREATE DATABASE admission")
    with admin("admission") as owner, admin("admission") as client:
        owner.execute(Path(__file__).with_name("schema.sql").read_text())
        owner.execute("INSERT INTO environment VALUES(%s,1,1,false)",(key,))
        client.execute("SET ROLE dfsearch")
        grant,minute,epoch = load(client,home,"activate")
        day = samples[0]["day"]
        for setting in ("minute=100","minute=1,revoked=true"):
            owner.execute("UPDATE environment SET "+setting)
            block("active grant",lambda:load(client,home,"follow"))
        owner.execute("UPDATE environment SET minute=1,revoked=false")
        owner.execute("INSERT INTO pauses VALUES(%s,'operator')",(day,))
        client.execute("DELETE FROM pauses")
        sweep(client,home,grant,minute,epoch)
        assert owner.execute("SELECT fact FROM obligations").fetchone()[0] == "independent pause"
        assert owner.execute("SELECT owner FROM pauses").fetchone()[0] == "operator"
        owner.execute("DELETE FROM pauses")
        for reason in ("unknown acceptance","execution pending"):
            owner.execute("INSERT INTO external_state VALUES(%s,%s)",(day,reason))
            sweep(client,home,grant,minute,epoch)
            assert owner.execute("SELECT fact FROM obligations").fetchone()[0] == reason
            owner.execute("DELETE FROM external_state")
        owner.execute("SELECT pg_advisory_lock(hashtext(%s))",(day,))
        assert not client.execute("SELECT pg_try_advisory_lock(hashtext(%s))",(day,)).fetchone()[0]
        owner.execute("SELECT pg_advisory_unlock(hashtext(%s))",(day,))
        assert not owner.execute("SELECT 1 FROM reservations").fetchone()
        with client.transaction(force_rollback=True):
            prior = {"before":{"k":2},"after":{"k":1},"release":"first"}
            reserve(client,day,1,prior,"",1)
            block("budget",lambda:reserve(client,day,2,prior,"",1))
            block("matching reservation",lambda:reserve(client,day,1,prior,"changed",1))
        assert not owner.execute("SELECT 1 FROM receipts").fetchone()
    print("BOUNDARIES expiry revocation operator-hold unknown pending contention budget predecessor")
