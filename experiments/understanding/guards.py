"""No writes. Validate coverage with a deliberately incomplete proposer."""
from copy import deepcopy

from reporting_engine.ports import digest
from reporting_engine.understanding.discover import solve
from reporting_engine.understanding.admission import certify

from materials import raw, paper, POWERS


def context(period,rule,wave=0,condition="closed"):
    x,_ = raw(wave,83,period,condition)
    x.update(recipient="Group", period=period, powers=POWERS, registrar="Registrar", asof=80,
             answers={}, now=0,budget=2,due=3,decision_due=2,horizon=30)
    x["papers"].append(paper("P","Policy for Group from 2: count sites where "+rule+".",10))
    return x


def refuse(x,proof):
    try:
        certify(x,proof,{})
    except ValueError:
        return
    raise AssertionError("accepted a truncated proof")


def check():
    x = context(3,"decided by opening and presence")
    proof = solve(x,{})
    certify(x,proof,{})
    assert proof["claims"]["total"]==[0,1,2] and len(proof["worlds"])==4
    short = deepcopy(proof)
    short["worlds"] = short["worlds"][:1]
    short["claims"]["total"] = [1]
    refuse(x,short)
    short["rule"]["masks"] = short["rule"]["masks"][:1]
    refuse(x,short)
    print("GUARDS rejected omitted world and omitted rule before promotion",proof["distinction"])
    one=paper("X","Finding under P: opened 0 present 1 counted 1.",32)
    two=paper("Y","Finding under P: opened 1 present 0 counted 0.",33)
    x["papers"].append(dict(one,issuer="Archive",id="copy"))
    assert solve(x,{})["claims"]["total"]==[0,1,2]
    x["papers"].append(one)
    partial=solve(x,{})
    explanation=certify(x,partial,{},explain=True)
    assert partial["claims"]["siteA"]==[1] and partial["claims"]["siteB"]==[0,1]
    assert explanation["siteB"]["closest"]["differingOpeningPresence"]==[(1,0)]
    x["papers"].append(two)
    exact=solve(x,{})
    certify(x,exact,{})
    assert exact["claims"]["siteB"]==[0] and exact["claims"]["total"]==[1]
    cache={exact["learning"]["key"]:exact["rule"]}
    x["period"]=4
    transferred=solve(x,cache)
    certify(x,transferred,cache)
    assert transferred["learning"]["hit"]
    x["papers"].append(paper("Z","Withdraw Y.",34))
    reopened=solve(x,cache)
    certify(x,reopened,cache)
    assert not reopened["learning"]["hit"] and reopened["claims"]["total"]==[1,2]
    print("GUARDS findings",proof["claims"]["total"],partial["claims"]["total"],
          exact["claims"]["total"],reopened["claims"]["total"],explanation["siteB"])
    x = context(3,"opened")
    p = solve(x,{})
    duplicate = deepcopy(x)
    duplicate["prior"].append(["a","total",2,True])
    refuse(duplicate,solve(duplicate,{}))
    cache = {p["learning"]["key"]:p["rule"]}
    for text in ("Policy for Group: count sites where present.",
                 "Policy for Group from 2: count sites where present.",
                 "Waiver refund 3 for Group: count sites where present.",
                 "Policy for Group from 3: count sites where opened except retired.",
                 "Policy for Group from 3: count sites where (opened."):
        y = deepcopy(x)
        y["papers"].append(paper("B",text,30))
        assert "hold" in solve(y,cache)
        p["evidence"] = digest(y)
        refuse(y,p)
    x["papers"].append(paper("A","Policy for Group from 3: count sites where present.",30))
    assert solve(x,cache)["claims"]["siteA"]==[1]
    x["papers"].append(paper("B","Withdraw A.",40))
    recovered=solve(x,cache)
    certify(x,recovered,cache)
    assert recovered["learning"]["hit"] and recovered["claims"]["siteA"]==[0]
    x["papers"][0]["text"]="Roster unsealed."
    assert solve(x,cache)=={"hold":"missing population"}
    x=context(3,"opened",1)
    x["tables"]={k:g for k,g in x["tables"].items() if len(g[0])!=2}
    assert solve(x,{})=={"hold":"missing relationship"}
    x=context(3,"opened")
    x["papers"].append(paper("U","Policy for Local: count sites where present.",20))
    certify(x,solve(x,{}),{})
    x=context(3,"ordinary or resumed2",1,"fragment")
    x["budget"]=0
    q=solve(x,{})
    certify(x,q,{})
    assert len(q["claims"]["total"])>=1 and any(len(v)>1 for v in q["claims"].values())
    assert any(len(v)==1 for v in q["claims"].values())
    print("GUARDS partial",q["claims"],q["unresolved"])
    print("GUARDS waiver, undated, competing, unsupported, withdrawn, missing population")


if __name__=="__main__":
    check()
