"""Fast offline admission checks before creating the receiver."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from publisher import Publisher, history

from dataforge.reports.autonomous.catalog import Disk, authorize, crawl, roles, select
from dataforge.reports.autonomous.engine import investigate
from dataforge.reports.autonomous.language import Program
from dataforge.reports.autonomous.proof import counterexample
from dataforge.reports.autonomous.search import propose
from dataforge.reports.contract import Hold


def refuses(label, operation):
    try:
        operation()
    except Hold as error:
        assert label in str(error), str(error)
    else:
        raise AssertionError(label)


for rule in ("net","gross"):
    for scale in (1,100):
        reference = Program("base",("id","period","event"),"sum",scale,int(rule=="gross"),
                            "open",1,"nearest")
        valid, count = propose(lambda p,rule=rule,scale=scale:counterexample(p,rule,scale))
        assert valid == reference and count > 1
        for mutation in ({"join": ("id","period")},{"deduction": 1-reference.deduction},
                         {"reduce": "first"},{"source": "reserve"},{"adjust": "all"},
                         {"adjust": "none"},{"manual": 0},{"rounding": "truncate"}):
            assert counterexample(replace(valid,**mutation),rule,scale) is not None
        print("PROOF",rule,scale,count)
with TemporaryDirectory() as directory:
    root = Path(directory)
    (root/"web").mkdir()
    readers = ["sql","xlsx","csv"]
    series = history("controls",readers,False)
    pub = Publisher(root,readers,False,series)
    pub.advance(21,1)
    grant = pub.grant
    docs, excluded = crawl(Disk(root/"web"),grant,21,1)
    assert len(excluded)==3
    record = select(docs,series[2]["day"])
    details = investigate(grant,record,docs)
    assert details["rule"] == "gross" and details["unit"] == 100
    refuses("permission",lambda:investigate(dict(grant,rights=[
        r for r in grant["rights"] if r!="migrate"]),record,docs))
    refuses("active grant",lambda:authorize(grant,100,False))
    refuses("active grant",lambda:authorize(grant,1,True))
    refuses("unique meaning",lambda:roles(["district","branch"]))
    fake = dict(record,content=dict(record["content"],definition="novel"))
    refuses("contradictory",lambda:select(dict(docs,mirror=fake),record["day"]))
    refuses("Owner decision",lambda:investigate(grant,fake,docs))
    old,_ = crawl(Disk(root/"web"),grant,21,2)
    refuses("current release",lambda:select(old,record["day"]))
print("ADMISSION passed")
