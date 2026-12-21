"""Offline solver protocol. The parent alone holds unreleased records and the judge."""

import csv
import json
import resource
import sys
from itertools import combinations
from pathlib import Path

from dataforge.evidence import chains, forks, inquiry
from dataforge.evidence.effect import undo
from dataforge.evidence.strategy import discover, next_page


def send(kind, value):
    print(json.dumps([kind, value], allow_nan=False, separators=(",", ":")), flush=True)


def fixed(permit, public, plan):
    """Choose a set once, scoring only requirements visible before any request."""
    catalog = public["charter"]["body"]["catalog"]
    groups = [[set(row["needs"]).union(path) for path in row.get("paths",[[]])]
              for row in plan["decisions"] if row["needs"]]
    best = (0,0,0)
    selected = ()
    for size in range(1,permit["queries"]+1):
        for group in combinations(permit["available"],size):
            cost = sum(catalog[p]["cost"] for p in group)
            if cost > permit["budget"]:
                continue
            delivered = set(group)
            firm = {p for p in group if catalog[p]["firm"]}
            floor = sum(bool(g) and all(s<=firm for s in g) for g in groups)
            mean = sum(sum((s<=delivered)+(s<=firm) for s in g)/len(g) for g in groups if g)
            score = (floor,mean,-cost)
            if score > best:
                best,selected = score,group
    return selected


def main():
    resource.setrlimit(resource.RLIMIT_CPU,(25,25))
    resource.setrlimit(resource.RLIMIT_AS,(1<<30,1<<30))
    resource.setrlimit(resource.RLIMIT_FSIZE,(16<<20,16<<20))
    cfg = json.loads(input())
    target, grant, book = [Path(name).resolve() for name in ("export.csv", "permit", "book")]
    if cfg.get("restore"):
        sys.path.insert(0, str(Path.cwd()))
        restore = undo
        if cfg["mode"] == "delivery":
            import delivery
            restore = delivery.undo
        for n, head in enumerate(cfg["restore"]):
            if n == 0:
                try:
                    restore(target, head["txn_id"], "0"*64)
                except (ValueError, OSError):
                    pass
                else:
                    raise AssertionError("accepted stale recovery head")
            assert restore(target, head["txn_id"], head["head"])["status"] == "reverted"
            from hashlib import sha256
            send("undo", sha256(target.read_bytes()).hexdigest())
            assert input() == "checked"
        return
    permit = json.loads(grant.read_bytes())
    packet = json.loads(book.read_bytes())
    with target.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    mode = cfg["mode"]
    history = cfg["history"]
    profile = cfg["profile"]
    prior = cfg["local"]
    if mode in {"native", "rival", "steward", "advocate"}:
        sys.path.insert(0, str(Path.cwd()))
        import competitor
        if mode == "advocate":
            import advocate
        if mode == "rival":
            import rival
        if mode == "steward":
            import steward
    review = None
    initial = []
    estimates = None
    if "episodes" in cfg:
        rules = discover(prior) if mode in {"full","plain","local","pairs","defer","once"} else []
        if mode == "legacy":
            rules = discover(history + prior)
        if mode in {"full", "local", "transfer"}:
            practice = chains.learn(cfg["episodes"])["rules"] if mode != "local" else []
            recent = [] if mode == "transfer" else cfg["recent"]
            review = chains.adapt(recent, practice)
            if "disable" in cfg:
                del review["active"][cfg["disable"]]
    elif mode in {"full", "local", "transfer"}:
        learned = discover(history + prior)
        rules = learned if len(history+prior) >= 10 else profile
    else:
        rules = []
    retired = set(cfg.get("retired", []))
    advice = [r for r in forks.validate(cfg.get("pairs", [])) if r["prefer"] not in retired]
    tried = {}

    def supply(_, page):
        send("request", page)
        reply = json.loads(input())
        if reply is not None and mode != "delivery":
            packet["materials"].append(reply)
        tried[page] = reply is not None
        return reply

    def choose(allowed, public, plan, active, now):
        nonlocal initial, estimates
        if mode == "off":
            return next_page(allowed, public, plan, [], now)
        if not tried and (review is not None or mode in {"rival", "steward", "advocate"}):
            initial = chains.describe(public, plan)
            if review is not None:
                estimates = chains.weights(initial, review["active"])
        if mode == "once":
            # Remove history for one request, then restore the same continuation.
            rule_set = [] if len(tried) == cfg["at"] else active
            return next_page(allowed, public, plan, rule_set, now)
        if mode == "defer":
            proposal = next_page(allowed, public, plan, active, now)
            if proposal is None or not active or proposal[1]["primary"]:
                return proposal
            alternative = next_page(allowed, public, plan, [], now)
            if alternative is None:
                return proposal
            page, reveal = alternative
            chosen, early = proposal
            fields = ("firm_sets", "mean_sets", "mean_cost")
            if (reveal["primary"] and reveal["firm"] and reveal["conditional"]
                    and reveal["cost"] <= early["cost"]
                    and all(k in reveal and reveal[k] == early.get(k) for k in fields)):
                return page, {**reveal, "deferred": chosen}
            return proposal
        if mode == "advocate":
            ref = advocate.choose(allowed, packet, rows, tried, prior, cfg["episodes"],
                                  cfg["recent"], plan, initial, advice, now, cfg["extra"])
        elif mode == "steward":
            ref = steward.choose(allowed, packet, rows, tried, prior, cfg["episodes"],
                                 cfg["recent"], plan, initial, advice)
        elif mode == "pairs":
            return forks.choose(allowed, public, plan, rules, now, advice)
        elif mode == "rival":
            ref = rival.choose(allowed, packet, rows, tried, history + prior,
                               cfg["episodes"] + cfg["recent"], plan, initial)
        elif mode == "native":
            ref = competitor.choose(allowed, packet, rows, tried, history + prior)
        elif mode == "frequency":
            pool = public["charter"]["body"]["catalog"]
            left = allowed["budget"] - plan["spent"]
            need = [set(d["needs"]) for d in plan["decisions"] if d["needs"]]
            permitted = set(allowed["available"]) - set(tried)
            choices = sorted(r for r in permitted if pool[r]["cost"] <= left and any(r in g for g in need))
            if not choices or len(tried) == allowed["queries"]:
                return None
            ref = max(choices, key=lambda p: sum(p in g for g in need) / pool[p]["cost"])
        elif mode == "fixed":
            if not tried:
                cfg["choices"] = fixed(allowed, public, plan)
            ref = next((r for r in cfg["choices"] if r not in tried), None)
        elif mode == "prefix" and len(tried) < len(cfg["choices"]):
            ref = cfg["choices"][len(tried)]
        elif mode == "prefix" and advice:
            return forks.choose(allowed, public, plan, active, now, advice)
        elif mode == "forced":
            ref = next((r for r in cfg["choices"] if r not in tried), None)
        else:
            return next_page(allowed, public, plan, active, now, disabled=cfg.get("disabled"), estimates=estimates)
        if ref is None:
            return None
        item = public["charter"]["body"]["catalog"][ref]
        involved = [d for d in plan["decisions"] if ref in d["needs"]]
        return ref, dict(size=len(involved), primary=ref in public["charter"]["body"]["files"],
                         firm=item["firm"], cost=item["cost"], joint=any(len(d["needs"]) > 1 for d in involved),
                         after_failure=False in tried.values(),
                         after_primary=bool(set(tried).intersection(public["charter"]["body"]["files"])),
                         conditional=any(len(d.get("paths", ())) > 1 for d in involved))

    if cfg.get("enrolled"):
        if mode == "delivery":
            sys.path.insert(0, str(Path.cwd()))
            import delivery
            plan, receipt = delivery.run(target, permit, packet, cfg, supply)
        else:
            if mode in ("routes", "base", "prior_only", "no_learning"):
                plan = inquiry._acquire(target, grant, book, route_rules=cfg["route_rules"], release=supply)
            elif mode == "plain":
                plan = inquiry._acquire(target, grant, book, release=supply)
            elif mode == "stop":
                plan = inquiry._acquire(target, grant, book, select=lambda *_: None, release=supply)
            else:
                plan = inquiry._acquire(target, grant, book, select=choose, release=supply)
            assert inquiry.replay(target, grant, book) == plan
            receipt = inquiry.apply(target, grant, book, plan["digest"]) if plan["write"] else None
        if receipt:
            if mode != "delivery":
                assert receipt["status"] == "applied"
            receipt = {k:receipt[k] for k in ("txn_id","head")}
        send("result", dict(plan={k:plan[k] for k in ("decisions","search","queries","spent","digest")},
                            receipt=receipt))
        return
    if mode == "routes":
        # The lab owns lag and chronology across independent installations.
        # Inject only the same released history an active predecessor could supply.
        from unittest.mock import patch
        with patch.object(inquiry, "_history", return_value=(prior, cfg["recent"], retired)):
            plan = inquiry._acquire(target, grant, book, route_rules=cfg["route_rules"], release=supply)
        assert inquiry.replay(target, grant, book) == plan
    else:
        plan = inquiry._acquire(target, grant, book, profile=rules, select=choose, release=supply)
    independent = competitor.assess(permit, packet, rows) if mode in ("native", "rival", "steward", "advocate") else None
    receipt = None
    if plan["write"]:
        receipt = inquiry.apply(target, grant, book, plan["digest"])
        if receipt["status"] != "applied":
            raise ValueError("unconfirmed")
    send("reader", dict(decisions=plan["decisions"], native=independent, search=plan["search"],
                        spent=plan["spent"], queries=plan["queries"], digest=plan["digest"],
                        adaptation=review, estimated=estimates))
    if input() != "recover":
        raise ValueError("missing independent observation")
    if receipt and undo(target, receipt["txn_id"], receipt["head"])["status"] != "reverted":
        raise ValueError("unconfirmed recovery")
    send("restored", bool(receipt))


if __name__ == "__main__":
    main()
