"""Validate the first attempt separately from the same draws after rival maintenance."""
import json
from collections import Counter, defaultdict
from pathlib import Path

import judge
from replay import ARMS, EDITIONS, ROSTER, digest, impact, replay, require, unpack


def original_draw(folder, identity, failed, roster):
    path = folder/("-".join(identity)+".txt")
    marker = "FAILED_DRAW" if failed else "REVEAL"
    require(path.read_text().splitlines()[-1].split()[1]==roster[" ".join(identity)],
            "exposure and repetition used different draws")
    return unpack(path,identity,expected_marker=marker)


def compare(root):
    original = root/"frozen"
    manifest = json.loads((original/"manifest.json").read_text())
    require(manifest["run"]==50044311604 and manifest["revision"]==
            "8f48f04bc226783f71ac53d9707697e8165f3127","unrecognized exposure")
    rejected = manifest["rejected"]
    require(rejected==["csv-catalog-glossary"],"unexpected first-run disposition")
    combined = root/"combined"
    additional = json.loads((combined/"manifest.json").read_text())
    require(additional["run"]==50046547892 and additional["revision"]==
            "c8543a0ea377bb374714b5691e4b9ede9a0c374d","wrong combined draw")
    prior = [root,root/"third",root/"repeat",original]
    previous_owners = {o for folder in prior for o in
                       json.loads((folder/"manifest.json").read_text())["owners"].values()}
    previous_seeds = {(folder/("-".join(i)+".txt")).read_text().splitlines()[-1].split()[1]
                      for folder in prior for i in ROSTER}
    for identity in ROSTER:
        line = (combined/("-".join(identity)+".txt")).read_text().splitlines()[-1]
        require(line.split()[1] not in previous_seeds,"reused evaluation draw")
    require(previous_owners.isdisjoint(additional["owners"].values()),"reused trust root")
    revised = json.loads((root/"manifest.json").read_text())
    require(revised["run"]==50045112731 and revised["revision"]==
            "657cef63eec3186eb5e7725b93d93045b11f6611","wrong repetition")
    roster = json.loads((root.parent/"rule_discovery"/"fourth.json").read_text())
    require(len(set(roster.values()))==len(ROSTER)==len(set(manifest["owners"].values())),
            "duplicate installation")
    totals = defaultdict(Counter)
    mistakes = []
    for identity in ROSTER:
        name = "-".join(identity)
        frozen = original_draw(original,identity,name in rejected,roster)
        repeat = original_draw(root,identity,False,roster)
        require(manifest["owners"][name]!=revised["owners"][name],"reused installation")
        for arm in ARMS:
            scores = Counter()
            old = frozen[arm]
            new = repeat[arm]
            replay(new,revised["owners"][name],arm,identity,Counter())
            failure = None
            try:
                replay(old,manifest["owners"][name],arm,identity,scores)
            except ValueError as error:
                failure = str(error)
            # The original rejection must reproduce. It receives no success credit.
            if failure is not None:
                require(arm=="incumbent" and name in rejected and
                        failure.startswith("revision 8 ") and "revision 9 " in failure and
                        scores["observations"]==23 and scores["wrong_ranges"]>0,
                        f"unexpected audit failure {name} {arm} {failure}")
                print("REJECTED",name,arm,failure)
            else:
                require(arm!="incumbent" or name not in rejected,"lost first failure")
            totals[identity[-1]+"-"+arm].update(scores)
            first = dict(old["attempts"])
            now = dict(new["attempts"])
            originals = dict(old["cases"])
            repeated = dict(new["cases"])
            for rev in sorted(EDITIONS):
                case = originals[rev]["body"]
                other = repeated[rev]["body"]
                require(case.keys()==other.keys() and all(case[k]==other[k] for k in case
                        if k not in {"edition","previous"}),"changed business case")
                actual = first[rev]["decision"]["values"]
                reference = judge.reference(case)
                if actual!=reference:
                    require(failure and rev in (8,9),"unexpected incorrect report")
                    require(impact(case,actual)==dict(old["impact"])[rev],"wrong recorded impact")
                    delta = {key:[reference[key],v] for key,v in actual.items() if reference[key]!=v}
                    print("WRONG_RANGE",name,arm,rev,delta)
                    mistakes.append((name,arm,rev))
                if arm=="engine":
                    due = case["at"]+old["root"][1]["body"]["sla"]
                    view = {"installation":name,"edition":case["edition"],"revision":rev,
                            "deadline":due,"missing":first[rev]["decision"]["missing"],
                            "amounts":actual,"impact":dict(old["impact"])[rev],
                            "observed":{reader:w["body"]["at"]
                                        for n,reader,_,w in old["receipts"] if n==rev}}
                    view["recovered_late"] = [k for k,t in view["observed"].items() if t>due]
                    print("READER_VIEW",json.dumps(view,sort_keys=True))
                if arm!="incumbent":
                    require(digest(first[rev]["decision"])==digest(now[rev]["decision"]),
                            "candidate behavior changed on the same evidence")
                    require(digest(first[rev]["decision"])==
                            digest(dict(frozen["engine"]["attempts"])[rev]["decision"]),
                            "standalone and host interpretations differ")
                require(now[rev]["decision"]["values"]==reference,"unrepaired exposure")
    require(mistakes==[(rejected[0],"incumbent",r) for r in (8,9)],"lost observed differences")
    for key in sorted(totals):
        print("ORIGINAL",key,json.dumps(totals[key],sort_keys=True))


if __name__=="__main__":
    compare(Path(__file__).parent)
