"""Score an installation from public commitments, first observations and the independent oracle."""
from collections import Counter

import reference
from reporting_engine.ports import digest, read, wire


def obligations() -> dict:
    """Original reader contract under a backlog spanning two scheduled publications."""
    return {i: ["archive", "decision"] + ([] if i in (2, 3) else ["dashboard"])
            for i in range(1, 10) if i != 6}


def _matches(proof, expected):
    assert set(proof) == set(expected) == {"worlds", "claims"}
    for key in ("worlds",):
        def canonical(world):
            *policy, transfers = world
            return wire([*policy, sorted(transfers)])
        assert Counter(map(canonical, proof[key])) == Counter(map(canonical, expected[key]))
    assert proof["claims"].keys() == expected["claims"].keys()
    for key, options in proof["claims"].items():
        assert Counter(map(wire, options)) == Counter(map(wire, expected["claims"][key]))


def audit(record: dict, make) -> dict:
    """Rebuild each evidence state. Accept any action achieving the same guaranteed score."""
    due = obligations()
    grant = read(record["grant"], record["grant"]["body"]["owner"])
    pin = digest(record["grant"])
    calendar = [5, 10, 15, 20, 30, 35, 40, 45, 50]
    assert grant["calendar"] == calendar and grant["limits"] == [2, 3, 30]
    assert grant["start"] == record["start"] and grant["budget"] == 2
    assert grant["formats"] == (["csv","xlsx","sql"] if record["medium"]=="linked"
                                else [record["medium"]])
    history = {int(k): v for k, v in record["history"].items()}
    pages = {int(k): v for k, v in record["pages"].items()}
    assert history.keys() == due.keys() and set(pages) == set(range(1, 10))
    result = Counter(regret=0, reads=0, late=0, missed=0)
    last = ""
    sources = {}
    for rev, at in enumerate(calendar, 1):
        doc = read(pages[rev], grant["publisher"])
        x, vault = make(record["wave"], record["seed"], rev, record["prepared"])
        assert doc["data"] == digest(x) and doc["period"] == x["live"]["end"]
        assert doc["previous"] == last and doc["grant"] == pin and doc["at"] == at
        assert doc["rev"] == rev and doc["withheld"] == (rev == 6)
        sources[rev] = [doc["files"], doc["data"], digest(vault)]
        last = digest(pages[rev])
    clock = 0
    for rev in [1, 4, 3, 2, 5, 7, 8, 9]:
        at = calendar[rev-1]
        clock = max(clock, at)
        doc = pages[rev]["body"]
        x, vault = make(record["wave"], record["seed"], rev, record["prepared"])
        moves, answers, ticket, witness = history[rev]
        assert len(moves) == len(answers)+1
        x["now"] = clock-at
        for index, (context, proposal) in enumerate(moves):
            assert context == dict(grant=pin, edition=digest(doc), reads=digest(answers[:index]),
                                   snapshot=digest(x), rev=rev, head=4 if rev in (2, 3) else rev,
                                   at=clock, publication=at, sequence=index)
            optimum = reference.optimal(x)
            if not index:
                result["guaranteed_prior"] += optimum[0]
                result["guaranteed_keys"] += optimum[1]
            actual = reference.score(x, proposal)
            if actual != optimum:
                result["regret"] += 1
            if index == len(answers):
                _matches(proposal, reference.finish(x))
                break
            assert set(proposal) == {"ask"}
            key = proposal["ask"]
            o, = [q for q in x["menu"] if q["id"] == key]
            assert key not in x["answers"] and o["purpose"] == "report"
            answer = read(answers[index], grant["broker"])
            assert answer == dict(edition=digest(doc), before=digest(answers[:index]),
                                  at=x["now"], id=key, reply=vault[key])
            x["answers"][key] = answer["reply"]
            x["budget"] -= o["cost"]
            x["now"] += o["delay"]
            clock += o["delay"]
            result["reads"] += 1
            result["cost"] += o["cost"]
            assert x["budget"] >= 0 and x["now"] < o["until"]
        receipt = read(ticket, grant["recipient"])
        seen = read(witness, grant["observer"])
        assert receipt["context"] == context and receipt["readers"] == due[rev]
        assert receipt["proof"] == digest(proposal) and seen["ticket"] == digest(ticket)
        assert seen["at"] == clock and wire(seen["claims"]) == wire(proposal["claims"])
        assert seen["prior"] == {k: seen["claims"]["prior"+k] for k, *_ in x["prior"]}
        elapsed = clock-at
        for reader in due[rev]:
            result[reader] += 1
            result["timely" if elapsed <= (2 if reader == "decision" else 3) else
                   "late" if elapsed <= 30 else "missed"] += 1
        assert elapsed <= 30
        exact = True
        for key, options in seen["claims"].items():
            fixed = len(options) == 1 and None not in options
            exact &= fixed
            if key.startswith("prior"):
                result["changed" if fixed and options[0] else "unchanged" if fixed else "open"] += 1
                result["prior_on_time"] += int(fixed and elapsed <= 2)
            else:
                result["exact" if fixed else "null" if options == [None] else "partial"] += 1
                result["keys_on_time"] += int(fixed and elapsed <= 3)
        result["full" if exact else "qualified"] += 1
        if exact:
            result["full_timely" if elapsed <= 2 else "full_late"] += 1
        print("READER", grant["db"], rev, elapsed, "worlds", len(proposal["worlds"]),
              "reads", list(x["answers"]), "claims", wire(seen["claims"]).decode())
    return dict(result, commitment=digest(sources))
