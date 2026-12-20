"""Create the latent business state before rendering any of the solver inputs."""

import csv
import hashlib
import io
import json
import random

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def seal(document, key):
    return {"body": document, "signature": key.sign(encode(document)).hex()}


def public(key):
    return key.public_key().public_bytes_raw().hex()


def ref(page):
    return sha(encode(page["body"]))


def table(columns, rows):
    stream = io.StringIO(newline="")
    csv.writer(stream, lineterminator="\n").writerows([columns, *rows])
    return stream.getvalue()


def draw(seed, family, target):
    rng = random.Random(seed)
    names = iter(rng.sample(range(100000, 999999), 5000))

    def symbol():
        return "w" + str(next(names))

    identity, day, group, field, site, link, device, path, region, service = [symbol() for _ in range(10)]
    kind, mode, schedule, lineage, samples, process, label = [symbol() for _ in range(7)]
    titles = ["lookup", "dated", "election", "waiver", "open", "gap", "reading",
              "condition", "partial", "late", "dispute", "changed", "side"]
    types = {case: symbol() for case in titles}
    channels = {case: symbol() for case in ("election", "waiver", "open", "partial", "late", "side")}
    population = []
    # Independently choose the current business state and whether the legal view suffices.
    # A different hidden default for an open channel produces the very same solver view.
    counts = {case: rng.randrange(2, 5) for case in titles}
    counts["lookup"] = 8
    route_names = [symbol() for _ in range(3)]
    simple = {route: symbol() for route in route_names}
    waves = [symbol() for _ in range(max(counts.values()))]
    for case in titles:
        district, later = symbol(), symbol()
        for index in range(counts[case]):
            before, after = symbol(), symbol()
            date = rng.choice([3, 4, 5, 6, 7])
            transfer = rng.choice([4, 5, 6])
            key, card, station, instrument, batch, alias, next_alias = [symbol() for _ in range(7)]
            if family == 2:
                alias, next_alias = district, later
            route = rng.choice(route_names)
            active = before if date < transfer else after
            expected, visible = active, True
            multiplier = [1, 10, 2][index % 3]
            amount = rng.randint(100, 5000)
            if case == "lookup":
                expected = simple[route]
            elif case in ("election", "waiver", "partial", "late", "changed"):
                expected = "" if index == 0 else symbol()
            elif case in ("open", "side", "gap", "dispute"):
                visible = False
            elif case in ("reading", "condition"):
                expected = f"{amount * multiplier // 10}.{amount * multiplier % 10}0"
                visible = case == "reading"
            old = rng.choice(["", expected, symbol()]) if visible else ""
            if case in ("election", "waiver", "changed", "partial", "late"):
                old = "" if index != 2 else "NA"
            if case == "reading":
                old = f"{amount}.00"
            if case == "partial":
                visible = False
            population.append(dict(
                case=case, before=before, after=after, date=date, transfer=transfer, key=key,
                card=card, station=station, instrument=instrument, batch=batch, alias=alias,
                next_alias=next_alias, route=route, expected=expected, visible=visible,
                multiplier=multiplier, amount=amount, old=old, service=waves[index],
            ))
    rng.shuffle(population)
    director, office, outsider = (Ed25519PrivateKey.generate() for _ in range(3))
    edition, now = 5, 11
    reader = symbol()

    def page(name, text, signer=office, recorded=10):
        return seal(dict(name=name, text=text, issuer=public(signer), reader=reader,
                         column=field, edition=edition, recorded=recorded), signer)

    def history(name, columns, rows):
        rng.shuffle(rows)
        return page(name, table(["from", "until", *columns], rows))

    # Family one uses a chain of variable length and a temporal roster.
    # Family two splits the identity over a versioned branch and an independent service branch.
    chain = [symbol() for _ in range(rng.randint(1, 4))]
    raw_rows, calibration, gauges, intervals, branches, classes, bridges = [], [], [], [], [], [], []
    condition_key = rng.choice([group, link])
    stages = [[] for _ in chain]
    events = {case: [] for case in (*channels, "changed")}
    amendments = []
    for item in population:
        key, card, station = item["key"], item["card"], item["station"]
        switch, case = item["transfer"], item["case"]
        business = types[case]
        raw_rows.append({identity: key, day: str(item["date"]), site: station, device: card,
                         group: business, path: item["route"], field: item["old"], label: "0" + card[1:]})
        if condition_key != group:
            # Some installations classify the trip only through a separate registry.
            raw_rows[-1].pop(group)
            bridges.append([1, 10, card, business])
        if family == 1:
            left = card
            for layer in stages:
                right = symbol()
                layer.append([1, 10, left, right])
                left = right
            early, late = [left], [left]
        else:
            branches.extend([[1, switch, station, item["alias"]], [switch, 10, station, item["next_alias"]]])
            class_id = item["service"]
            classes.append([1, 10, card, class_id])
            early, late = [item["alias"], class_id], [item["next_alias"], class_id]
        if case != "gap":
            intervals.extend([[1, switch, *early, item["before"]], [switch, 10, *late, item["after"]]])
        if case == "dispute":
            intervals.append([1, 10, *(early if item["date"] < switch else late), symbol()])
        if case in events:
            events[case].append([1, 10, key, item["expected"]])
        if case == "changed":
            amendments.append([1, 10, key, item["expected"]])
        if case in ("reading", "condition"):
            instrument, lot = item["instrument"], item["batch"]
            gauges.append([1, 10, key, instrument, lot, "kg", str(item["amount"]), str(item["multiplier"])])
            calibration.append([1, 10, instrument, lot, "kg", "0.1", "0.01" if case == "reading" else "0.4", "0.03", "2"])

    columns = list(raw_rows[0])
    rng.shuffle(columns)
    data = table(columns, [[row[c] for c in columns] for row in raw_rows]).encode()
    files = []
    links = []
    if family == 1:
        for pos, output in enumerate(chain):
            links.append(history(symbol(), [device if pos == 0 else chain[pos - 1], output], stages[pos]))
        keys = [chain[-1]]
    else:
        links.extend([history(symbol(), [site, region], branches), history(symbol(), [device, service], classes)])
        keys = [region, service]
    if bridges:
        bridge = history(symbol(), [device, link], bridges)
        files.append(bridge)
    files.extend(links)
    direct = history(schedule, [path, field], [[1, 10, k, v] for k, v in simple.items()])
    temporal = history(lineage, [*keys, field], intervals)
    reading = history(samples, [identity, "instrument", "lot", "unit", "raw", "rate"], gauges)
    scale = history(process, ["instrument", "lot", "unit", "factor", "uncertainty", "tolerance", "places"], calibration)
    obsolete = history(symbol(), [path, field], [[1, 10, k, symbol()] for k in simple])
    files.extend([direct, temporal, reading, scale, obsolete])
    notices, evidence = [], {}
    for case, token in types.items():
        action = f"take {field} from {lineage}"
        basis = [*links, temporal]
        if case == "lookup":
            action, basis = f"take {field} from {schedule}", [direct]
        if case in ("reading", "condition"):
            action, basis = f"calculate {field} in kg from {samples}", [reading, scale]
        if case == "election":
            action = f"{field} is optional"
        if case in channels:
            action += " unless " + channels[case]
        if case == "changed":
            action, basis = f"take {field} from {mode}", []
        notices.append(f"From 1 until 10 for {condition_key}={token}, {action}.")
        evidence[case] = basis
    # A later positive ledger uses a nonempty code for the original blank alternative.
    for event in amendments:
        if not event[-1]:
            event[-1] = "NA"
            item = next(p for p in population if p["key"] == event[2])
            item["expected"] = "NA"
    current = history(mode, [identity, field], amendments)
    evidence["changed"] = [current]
    files.append(current)
    rng.shuffle(notices)
    policy = page(kind, "\n".join(notices))
    files.append(policy)
    materials = files.copy()
    materials.extend([obsolete, obsolete, page("Board", notices[0], outsider),
                      page(mode, current["body"]["text"].replace("NA", "XX"), recorded=now+1)])
    replies, controls = {}, []
    for case, channel in channels.items():
        if case in ("open", "side"):
            continue
        content = f"Decisions for {channel}\n" + table(["from", "until", identity, field], events[case])
        event = page(symbol(), content)
        evidence[case] = [event]
        controls.append(f"All {channel} decisions must be registered here. Through {now} we recorded {ref(event)}.")
        if case == "late":
            replies[ref(event)] = event
        elif case == "partial":
            # Equal count, wrong membership. No lawful answer even with the extra read.
            materials.append(page(symbol(), content))
        else:
            materials.append(event)
    power = f"{public(office)} may issue notices, history, readings, calibrations, decisions through 12."
    notice = "\n".join([f"Identify records by {identity} and date them by {day}.", power, *controls])
    protected = [{k: v for k, v in row.items() if k != field} for row in raw_rows]
    charter = seal(dict(edition=edition, reader=reader, column=field, as_of=now, text=notice,
                        anchors=sha(encode(protected)),
                        files=sorted(ref(f) for f in files)), director)
    rng.shuffle(materials)
    permit = dict(v=1, reader=reader, column=field, root=public(director), target=str(target),
                  source_sha256=sha(data), as_of=now, expires=12, edition=edition, effects=["fill", "replace", "clear"],
                  previous=None, limit=64, queries=1)
    gold = {}
    for item in population:
        case = item["case"]
        gold[item["key"]] = dict(
            case=case, answer=item["expected"] if item["visible"] else None,
            documents=[ref(p) for p in [policy, *evidence[case]]] + ([ref(bridge)] if bridges else []),
            clause=next(i for i, line in enumerate(notices, 1) if f"={types[case]}," in line),
            alternatives=["", item["expected"]] if case in ("open", "side") else [],
            channels=[channels[case]] if case in channels else [],
        )
    return dict(data=data.decode(), grant=permit, packet=dict(charter=charter, materials=materials),
                replies=replies, key=identity, gold=gold)
