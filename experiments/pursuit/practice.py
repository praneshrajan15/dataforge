"""Development control with a hidden identity and a cheaper independent alternative."""
import json
import sys
from pathlib import Path


def case(i):
    def page(name, text, scope=None, firm=True):
        return dict(name=name,text=text,cost=1,firm=firm,scope=scope or {})
    gate = "North" if i%2==0 else "East"
    pages = [
        page("Depot",f"from,until,area,desk\n1,8,X,{gate}\n",{"area":"X"}),
        page("Small","from,until,area,bay\n1,8,Y,H\n",{"area":"Y"}, False),
        page("First","Decisions for red\nfrom,until,id,bay\n1,8,aa,B\n1,8,bb,C\n"),
        page("Second","Decisions for blue\nfrom,until,id,bay\n1,8,aa,D\n1,8,bb,E\n"),
    ]
    register="red" if i%2==0 else "blue"
    page_name="First" if i%2==0 else "Second"
    values="BC" if i%2==0 else "DE"
    truth={key:dict(value=value,channels=[register],support=[["Terms",i%2+1],["Depot",2],[page_name,n]])
           for n,(key,value) in enumerate(zip(("aa","bb"),values),2)}
    truth["cc"]=dict(value="H",support=[["Terms",3],["Small",2]],channels=[])
    return dict(key="id",day="day",column="bay",queries=2,budget=2,
                csv="id,day,area,bay,serial\naa,4,X,,007\nbb,5,X,C,008\ncc,4,Y,,NA\n",
                visible={"Terms":"From 1 until 8 for area=X and desk=North, bay is optional unless red.\n"
                                 "From 1 until 8 for area=X and desk=East, bay is optional unless blue.\n"
                                 "From 1 until 8 for area=Y, take bay from Small."},
                pages=pages, registers={"red":["First"],"blue":["Second"]}, truth=truth)


if __name__=="__main__":
    Path(sys.argv[1]).write_text(json.dumps([dict(name="Development",editions=[case(i) for i in range(4)])]))
