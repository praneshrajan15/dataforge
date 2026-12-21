"""Small synthetic controls for completed, misleading and unobserved paths."""

import json
import sys
from pathlib import Path


def sample(i, *, limited=False):
    def page(name, text, region=None):
        return dict(name=name, text=text, scope={"region":region} if region else {},
                    cost=1, firm=name!="Spare")

    def proved(value, sources, *channels):
        return dict(value=value, channels=list(channels), support=sources)

    # A different precommitted order on each practice case. All methods
    # receive the same resulting observations, including the failures.
    verified = i % 5 != 1 if not limited else i % 2 == 0
    choices = i % 5 == 1 if not limited else i % 2 == 1
    switch = i % 3
    terms = ["From 1 until 8 for region=B, bay is optional unless vote.",
             "From 1 until 8 for region=C, take bay from Spare.",
             "From 1 until 8 for region=F, take bay from Anchor."]
    visible = {"Anchor":"from,until,region,bay\n1,9,F,NA\n"}
    truth = {"c":proved("C",[["Rules",2],["Spare",2]]),
             "f":proved("NA",[["Rules",3],["Anchor",2]])}
    # Vary populated cells independently of which source has expired.
    # A populated assignment can still be repairable without a vote.
    prior = "Old" if not limited and i % 2 else ""
    other = "Old" if not limited and i % 4 < 2 else ""
    rows = [f"a,5,A,{prior}", f"c,5,C,{other}", "f,5,F,NA"]
    registers = {"vote":["First","Last"]}
    pages = [page("Spare","from,until,region,bay\n1,8,C,C\n","C")]
    for n,key in enumerate(("x","y","z")):
        existing = n != 2 or limited
        rows.append(f"{key},5,B,"+("Old" if existing else ""))
        if choices:
            truth[key] = proved("E",[["Rules",1],["First" if n<2 else "Last",2+n%2]],"vote")
        elif existing:
            truth[key] = None
        else:
            truth[key] = proved("",[["Rules",1]],"vote")
    heading = "Decisions for vote\nfrom,until,id,bay\n"
    end = 9 if choices else 4
    pages += [page("First",heading+f"1,{end},x,E\n1,{end},y,E\n"),
              page("Last",heading+f"1,{end},z,E\n")]
    support = [["Rules",4]]
    if switch==0:
        terms.append("From 1 until 8 for region=A, calculate bay in kg from Scale.")
        pages += [page("Scale","from,until,region,instrument,lot,unit,raw,rate\n1,9,A,k,r,kg,2,3\n","A"),
                  page("Adjust","from,until,region,instrument,lot,unit,factor,uncertainty,tolerance,places\n"
                       f"1,9,A,k,r,kg,2,{1 if verified else 6},3,1\n","A")]
        truth["a"] = proved("12.0",support+[["Scale",2],["Adjust",2]]) if verified else None
    elif switch==1:
        terms.append("From 1 until 8 for region=A, take bay from Route.")
        pages += [page("Route",f"from,until,region,lane,bay\n1,{9 if verified else 4},A,k,GO\n","A"),
                  page("Deck","from,until,region,lane\n1,9,A,k\n","A")]
        truth["a"] = proved("GO",support+[["Deck",2],["Route",2]]) if verified else None
    else:
        terms += ["From 1 until 8 for region=A and lane=k, bay is optional unless office.",
                  "From 1 until 8 for region=A and lane=j, leave bay blank."]
        pages += [page("Deck",f"from,until,region,lane\n1,{9 if verified else 4},A,k\n","A"),
                  page("Route","Decisions for office\nfrom,until,id,bay\n1,9,a,GO\n")]
        registers["office"]=["Route"]
        truth["a"]=proved("GO",support+[["Deck",2],["Route",2]],"office") if verified else None
    visible["Rules"]="\n".join(terms)
    allowance=2 if limited else 5
    return dict(key="id",day="day",column="bay",queries=allowance,budget=allowance,
                csv="id,day,region,bay\n"+"\n".join(rows)+"\n", visible=visible,
                pages=pages[i%5:]+pages[:i%5],registers=registers,truth=truth)


if __name__=="__main__":
    family=dict(name="Control",editions=[sample(i,limited=True) for i in range(4)])
    Path(sys.argv[1]).write_text(json.dumps([family]))
