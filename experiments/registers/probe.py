"""Bound the legacy assumption that a publisher can vouch for every embedded issuer."""
from reporting_engine.ports import HOME, digest, read
from materials import issues, paper, raw
from paired import install
from trial import call, emit, issue, service
from reporting_engine.understanding.registers import join_journal


def negative_controls():
    left=[["reference","serial"],["f","u"],[None,"v"]]
    right=[["previous","folio"],["p","f"]]
    def decode(parts):
        return join_journal(parts,{"u","v"},{"p","q"})
    assert decode([right,left])=={"u":"p","v":None}
    for parts in ([left[:-1],right],[left,right[:1]],[left,left],[left],
                  [left,right+[["q","f"]]],[left+[["g","w"]],right],
                  [left,right+[["q","g"]]],[left[:-1]+[["f","v"]],right]):
        try:
            decode(parts)
        except ValueError:
            continue
        raise AssertionError("invalid journal accepted")
    print("GATE eight malformed journals refused")


def probe():
    db,path,grant,publisher=install("ordinary",["csv"],"catalog")
    pages=[]
    for rev,(month,docs) in enumerate(issues(1,11),1):
        data=raw(0,11,month,"closed")[0] if month else {}
        if rev==7:
            data["papers"].append(paper("Copy","Finding under D: opened 0 present 1 counted 1.",70))
        pages.append(issue(db,publisher,grant,digest(pages[-1]) if pages else "",
                           rev,(month,docs,data),{}))
    task="Group/5/7"
    snap=service(path,"snapshot",task)
    emit("probe","source",dict(grant=grant,pages=pages,materials=data))
    assert snap["input"]["unverified"]==[data["papers"][-1]]
    cmd=[str(HOME/"base/bin/reporting-engine"),"v2-follow",str(path),"--once"]
    proposal=call("engine",cmd,snap)
    false=dict(proposal,claims=dict(proposal["claims"],membera=[1]))
    assert "refused" in service(path,"publish",task,proof=false,context=snap["context"])
    assert not db.execute("SELECT 1 FROM archive").fetchone()
    ticket=service(path,"publish",task,proof=proposal,context=snap["context"])
    assert "refused" not in ticket,ticket
    seen=service(path,"observe",task)
    claims=read(seen,grant["body"]["observer"])["claims"]
    emit("probe","exposure",dict(ticket=ticket,observed=seen,proposal=proposal))
    print("BOUNDARY raw label",claims["membera"],claims["memberb"],proposal["rule"]["citations"])
    assert claims["membera"]==[0,1],"raw label changed reader certainty"
    assert proposal["rule"]["citations"]==["D"]
    db.close()


if __name__=="__main__":
    negative_controls()
    probe()
