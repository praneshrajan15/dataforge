"""Offline solver protocol. The parent alone holds unreleased records and the judge."""

import csv
import json
import sys
from pathlib import Path

from dataforge.evidence import inquiry
from dataforge.evidence.effect import undo
from dataforge.evidence.strategy import discover, next_page


def send(kind, value):
    print(json.dumps([kind, value], allow_nan=False, separators=(",", ":")), flush=True)


def main():
    cfg = json.loads(input())
    target, grant, book = [Path(name).resolve() for name in ("export.csv", "permit", "book")]
    permit = json.loads(grant.read_bytes())
    packet = json.loads(book.read_bytes())
    with target.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    mode = cfg["mode"]
    history = cfg["history"]
    profile = cfg["profile"]
    prior = cfg["local"]
    if mode == "native":
        sys.path.insert(0, str(Path.cwd()))
        import competitor
    if mode in {"full", "local", "transfer"}:
        learned = discover(history + prior) if prior else []
        rules = learned or profile
    else:
        rules = []
    tried = {}

    def supply(_, page):
        send("request", page)
        reply = json.loads(input())
        if reply is not None:
            packet["materials"].append(reply)
        tried[page] = reply is not None
        return reply

    def choose(allowed, public, plan, active, now):
        if mode == "native":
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
        elif mode == "forced":
            ref = next((r for r in cfg["choices"] if r not in tried), None)
        else:
            return next_page(allowed, public, plan, active, now)
        if ref is None:
            return None
        item = public["charter"]["body"]["catalog"][ref]
        involved = [d for d in plan["decisions"] if ref in d["needs"]]
        return ref, dict(size=len(involved), primary=ref in public["charter"]["body"]["files"],
                         firm=item["firm"], cost=item["cost"], joint=any(len(d["needs"]) > 1 for d in involved),
                         after_failure=False in tried.values(),
                         after_primary=bool(set(tried).intersection(public["charter"]["body"]["files"])),
                         conditional=any(len(d.get("paths", ())) > 1 for d in involved))

    plan = inquiry._acquire(target, grant, book, profile=rules, select=choose, release=supply)
    independent = competitor.assess(permit, packet, rows) if mode == "native" else None
    receipt = None
    if plan["write"]:
        receipt = inquiry.apply(target, grant, book, plan["digest"])
        if receipt["status"] != "applied":
            raise ValueError("unconfirmed")
    send("reader", dict(decisions=plan["decisions"], native=independent, search=plan["search"],
                        spent=plan["spent"], queries=plan["queries"], digest=plan["digest"]))
    if input() != "recover":
        raise ValueError("missing independent observation")
    if receipt and undo(target, receipt["txn_id"], receipt["head"])["status"] != "reverted":
        raise ValueError("unconfirmed recovery")
    send("restored", bool(receipt))


if __name__ == "__main__":
    main()
