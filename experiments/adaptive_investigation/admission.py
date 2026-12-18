"""Compete on the repaired counterexamples before drawing hidden histories."""
from copy import deepcopy

from maintained import project, report, schedule
from reproduce import reproduce

from dataforge.reports.investigation.audit import certify
from dataforge.reports.investigation.planner import (
    conclude,
    enumerate_allocations,
    solve,
)


def fails(fn):
    try:
        fn()
    except (ValueError,KeyError,IndexError):
        return
    raise AssertionError("unsound plan accepted")


def controls(admin):
    with admin() as db:
        for g,e,rows,expected in reproduce(db):
            rules = {k:v[0] if len(v)==1 else ["r",*v] for k,v in e["options"].items()}
            e.update(rules=rules)
            sql = project(db,g,e,{"r":{}})
            assert report(g,e,{"r":{}},sql,{})[0]==expected
        facts = {str(i):{"purpose":"allocation","opens":1,"delay":1,"until":12,
                         "retain":20,"state":"active","cost":1} for i in range(8)}
        g.update(investigation={"purpose":"allocation"},audit_until=20,expires=11,sla=8)
        fork = ["0",["1",["3","a","b"],["4","a","b"]],["2",["5","a","b"],["6","a","b"]]]
        e.update(rules={"x":"a","y":"b","z":fork},together=[],bounds={},due={})
        domain = enumerate_allocations(g,e,rows,facts)
        sql = project(db,g,e,facts)
        for cap in (0,1,2,3,8):
            for f,worlds in [(solve,domain),(schedule,sql)]:
                proof = f(g,e,facts,worlds,1,cap)
                assert proof["guarantee"]==[2 if cap>=3 else 0]
                certify(g,e,facts,rows,1,cap,proof,[])
        def test(p):
            return certify(g,e,facts,rows,1,3,p,[])
        fails(lambda:test({"guarantee":[0],"cost":0,"reads":0,"tree":[]}))
        changed = deepcopy(proof)
        changed["tree"].pop()
        fails(lambda:test(changed))
        changed = deepcopy(proof)
        changed["tree"][0] = "absent"
        fails(lambda:test(changed))
        fails(lambda:certify(g,e,facts,rows,1,3,proof,[],conclude(g,e,facts,domain,{})))
        facts["0"]["purpose"] = "unapproved"
        fails(lambda:test(proof))
        assert solve(g,e,facts,domain,1,3)["tree"]==[]
        facts["0"].update(purpose="allocation",until=2)
        assert solve(g,e,facts,domain,1,3)["tree"]==[]
        facts["0"].update(until=12,retain=19)
        assert solve(g,e,facts,domain,1,3)["tree"]==[]
        e["rules"]["z"] = ["7","a","b"]
        consolidated = enumerate_allocations(g,e,rows,facts)
        assert solve(g,e,facts,consolidated,1,1)["reads"]==1
        e["rules"]["z"] = "a"
        assert solve(g,e,facts,enumerate_allocations(g,e,rows,facts),1,0)["reads"]==0
        print("ADMISSION SQL repaired, 256 histories, proof mutations, budget, purpose, "
              "expiry, retention, consolidated source and snapshot")
