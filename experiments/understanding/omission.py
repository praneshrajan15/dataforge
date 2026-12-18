"""Show the difference between covering declared predicates and covering a broader question."""
from itertools import product

from reporting_engine.certify import certify
from reporting_engine.continuity import solve


def demonstrate() -> None:
    """One shared historical pattern fails to identify the population."""
    past = dict(end=5, units=[["h","X",2,6,0],["i","Y",0,3,0]], parents=[], edges=[])
    live = dict(end=5, units=[["j","A",0,6,0],["k","B",1,4,0]], parents=[], edges=[])
    x = dict(live=live, past=[dict(data=past, observed=dict(episodes=1,localX=1,localY=0))],
             policy={}, glossary={}, answers={}, menu=[], prior=[["T","episodes",1,True]],
             budget=2, now=0, horizon=30, due=3, decision_due=2)
    decision = solve(x)
    certify(x, decision)
    assert decision["claims"]["episodes"] == [1] and decision["claims"]["priorT"] == [0]
    assert {w[0] for w in decision["worlds"]} == {"entry", "head"}
    fits = []
    for truth in product((0,1), repeat=4):
        def count(rows, mask=truth):
            return [mask[2*int(1 <= a <= rows["end"])+int(a <= rows["end"] <= b)]
                    for _, _, a, b, _ in rows["units"]]
        if count(past) == [1,0]:
            fits.append(count(live))
    assert sorted(fits) == [[0,0],[0,1],[1,0],[1,1]]
    print("BOUNDARY v1 accepted", decision["claims"], "expanded memberships", fits,
          "possible counts", sorted(set(map(sum, fits))), "effects", 0)


if __name__ == "__main__":
    demonstrate()
