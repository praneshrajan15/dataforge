"""Post-freeze diagnostic. Exercise every notice index independently of transport."""
import sys
from collections import Counter

import judge
import maintained
from reporting_engine import discovery

if sys.argv[1]=="first":
    from first import prose
elif sys.argv[1]=="second":
    from second import prose
elif sys.argv[1]=="third":
    from third import prose
else:
    from unseen import prose


def evaluate(index):
    fields = dict(zip(("key","gross","issued","reserve","exempt","settled"),
                      ("qv","zz","cc","yy","nn","aa"),strict=True))
    scales = dict(gross=100 if index%2 else 1,reserve=1 if index%4<2 else 100)
    factor = (-1,1)[(index//4)%2]
    waiver = index%16<8
    cut = f"2025-{1+index%12:02d}-19"
    start,end = "2024-12-31","2026-01-01"
    content = prose(index,fields,scales,cut)

    def invoice(k,issued,settled,flag):
        return dict(key="I"+str(k),gross=40+k,reserve=2+k,issued=issued,settled=settled,exempt=flag)

    rows = [invoice(7,start,end,0),invoice(8,cut,end,1),invoice(9,start,start,0)]
    hist = [invoice(n,start if n<2 else cut,start if n<2 else end,n%2) for n in range(6)]
    base = dict(fields=fields,scales=scales,factor=factor,waiver=waiver,effective=cut,rows=rows)
    posted = judge.historical(dict(base,rows=hist,basis=None))

    def raw(r):
        return {v:str(r[k]*scales.get(k,1)) for k,v in fields.items()}

    live = list(map(raw,rows))
    old = [dict(raw(r),reported=str(p)) for r,p in zip(hist,posted,strict=True)]
    doc = [content["cutoff"],*content["notes"]]
    alias = ["nue","tre"]
    definitions = [pattern.format(label) for pattern,label in zip(content["define"],alias,strict=True)]
    choice = index%2
    situations = [
        ("issue",[content["first"]],"issued",{}),
        ("payment",[content["second"]],"settled",{}),
        ("opaque",[content["special"]],None,{}),
        ("glossary",[content["special"]],"issued",content["glossary"]),
        ("cross reference",[content["instruction"].format(alias[choice]),*definitions],
         ["issued","settled"][choice],{}),
        ("conflict",[content["first"],content["second"]],None,{}),
        ("investigate",[],None,{}),
    ]
    for name,extra,basis,vocab in situations:
        menu = []
        if name=="investigate":
            menu = [dict(id="a",title=content["title"],purpose="report",delay=1,cost=1,until=4)]
        fragments = {str(i):v for i,v in enumerate(doc+extra)}
        texts = [dict(id=k,text=v) for k,v in fragments.items()]
        must = ["0"]+([str(i) for i in range(len(doc),len(texts))] if name!="opaque" else [])
        case = dict(base,basis=basis,required=must,allowed=list(fragments),reads=[])
        for role,worker in (("engine",discovery),("incumbent",maintained)):
            proposal = worker.infer(live,old,texts,menu,1,1,vocab)
            try:
                if menu:
                    assert proposal=={"ask":"a"},"missed investigation"
                else:
                    judge.check(case,proposal,[])
                result = "pass"
            except AssertionError as error:
                result = proposal.get("hold",str(error))
            yield role,name,result


if __name__=="__main__":
    counts = Counter()
    for index in range(int(sys.argv[2]),10000,10):
        for role,name,result in evaluate(index):
            key = (role,name,result)
            if not counts[key] and result!="pass":
                print("FIRST",index,*key)
            counts[key] += 1
    print("TOTAL",sum(counts.values()),"PASS",sum(c for k,c in counts.items() if k[2]=="pass"))
    for key,c in sorted(counts.items()):
        if key[2]!="pass":
            print("FAILED",c,*key)
    assert len(counts)==14 and all(k[2]=="pass" and n==1000 for k,n in counts.items())
