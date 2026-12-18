"""Publisher fixture. Only physical grids and documents cross the publication boundary."""
from random import Random

from populations import make

CALENDAR = [10,20,30,40,50,60,70]
POWERS = {"Group":["Board"],"Local":["Board"]}


def paper(id, text, at, issuer="Board"):
    return dict(id=id,issuer=issuer,text=text,at=at)


def issues(wave,seed):
    rng = Random(seed)
    limit = rng.randrange(1,4)
    if wave==2:
        rule = f"(not resumed{limit} and opened) or (present and ordinary)"
    else:
        rule = f"present and (ordinary or resumed{limit})"
    return [
        (2,[paper("G","Policy for Group from 2: count sites where opened.",10),
            paper("L","Policy for Local from 2: count sites where opened.",10)]),
        (3,[paper("M","Waiver refund 1 for Group: count sites where present.",20)]),
        (None,[paper("A","Policy for Group from 3: count sites where present.",30)]),
        (None,[paper("B","Withdraw A.",40)]),
        (None,[paper("C",f"Precedent for Group from 3: count units where {rule}.",50)]),
        (4,[]),
        (5,[paper("D","Policy for Group from 5: count sites where decided by opening and presence.",70)])
    ]


def records(wave, seed, period, condition):
    if not wave:
        data = dict(end=5,units=[["a","A",0,6,0],["b","B",1,4,0]],parents=[],edges=[])
        if period==4:
            data["units"][0][2]=2
        return data, [], {}
    x, vault = make(wave, seed+period, {2:8,3:3,4:7,5:1}[period], False)
    data = x["live"]
    if condition=="fragment" and period in (3,4):
        data["edges"] = [[p,u] for p,t,_ in data["parents"] for u,_,a,_,_ in data["units"] if t<a]
    return data,x["menu"],vault


def previous(data):
    history = [[u,"member"+u,1, bool(f)] for u,_,_,_,f in data["units"]]
    history += [["Portfolio","total",2,True]]
    assert len({row[0] for row in history})==len(history)
    return history


def raw(wave,seed,period,condition):
    rng = Random(f"{seed}/{period}")
    data,offers,vault = records(wave,seed,period,"closed")
    names = iter(rng.sample(list("abcdefghijklm"),6))
    tables = {}

    def grid(headers,rows):
        order = rng.sample(range(len(headers)),len(headers))
        name = next(names)
        tables[name] = [[line[i] for i in order] for line in [headers,*rows]]
        return name

    cols = [rng.choice(s.split()) for s in ("ticket serial","branch venue","admitted began",
                                           "ended through","flag review")]
    base = grid(cols,data["units"])
    grid([rng.choice(s.split()) for s in ("origin sender","last departed","disposal outcome")],
         data["parents"])
    grid(["opened","present","counted"],[[1,1,1],[0,0,0]])
    partial = condition=="fragment" and period in (3,4)
    edges = data["edges"][int(partial):]
    if edges:
        grid(["alpha","omega"],[[p,"N"+str(i)] for i,(p,u) in enumerate(edges)])
        if wave==2:
            grid(["ref","slot"],[["N"+str(i),"R"+str(i)] for i in range(len(edges))])
        grid(["left","right"],[[("R" if wave==2 else "N")+str(i),u] for i,(p,u) in enumerate(edges)])
    at = {2:10,3:20,4:60,5:70}[period]
    status = ("Copy of SELECT * FROM dispatch WHERE active" if period==4 else
              "Dispatch journal partial.") if partial else "Dispatch journal closed."
    archive = f"SELECT COUNT(DISTINCT {cols[1]}) FROM {base} WHERE {cols[2]} > 0"
    papers = [paper("R","Roster sealed. "+status,at,"Registrar"),
              paper("Q",archive,at,"Archive"),paper("H",archive,at,"Analyst"),
              paper("N","The April change was only a waiver.",at,"Clerk")]
    return dict(end=data["end"],menu=offers,prior=previous(data),papers=papers,tables=tables),vault
