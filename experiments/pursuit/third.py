"""Offline synthetic exports with dated source material and expected readings."""

import json
import sys
from pathlib import Path
from random import Random


def finding(value, *lines, channels=()):
    return {"value": value, "support": list(lines), "channels": list(channels)}


class Export:
    def __init__(self, seed, key, day, column, fields, queries, budget):
        self.random = Random(seed)
        self.identifiers = [
            f"{key[0].upper()}{number}" for number in self.random.sample(range(100, 999), 20)
        ]
        self.header = [key, day, column, *fields.split(",")]
        self.entries = []
        self.data = {
            "key": key,
            "day": day,
            "column": column,
            "visible": {},
            "pages": [],
            "registers": {},
            "queries": queries,
            "budget": budget,
        }

    def arrange(self, name, lines, first):
        order = list(range(len(lines)))
        self.random.shuffle(order)
        references = [[name, order.index(index) + first] for index in range(len(lines))]
        return "".join(lines[index] + "\n" for index in order), references

    def notice(self, name, *lines):
        body, references = self.arrange(name, lines, 1)
        self.data["visible"][name] = body
        return references

    def source(self, name, columns, *rows, cost=0, scope=None, firm=True, register=None):
        header = "from,until," + columns
        assert rows and all(row.count(",") == header.count(",") for row in rows)
        body, references = self.arrange(name, rows, 2)
        text = header + "\n" + body
        if register:
            assert cost and not scope
            self.data["registers"].setdefault(register, []).append(name)
            text = f"Decisions for {register}\n" + text
        if cost:
            self.data["pages"].append(
                {"name": name, "text": text, "cost": cost, "scope": scope or {}, "firm": firm}
            )
        else:
            self.data["visible"][name] = text
        return references

    def record(self, index, day, original, details, expected):
        row = [self.identifiers[index], str(day), original, *details.split(",")]
        assert len(row) == len(self.header)
        self.entries.append((row, expected))

    def finish(self):
        self.random.shuffle(self.entries)
        self.random.shuffle(self.data["pages"])
        order = list(range(len(self.header)))
        self.random.shuffle(order)
        records = [self.header, *(row for row, _ in self.entries)]
        self.data["csv"] = "".join(
            ",".join(row[index] for index in order) + "\n" for row in records
        )
        self.data["truth"] = {row[0]: expected for row, expected in self.entries}
        assert len(self.data["truth"]) == len(self.entries)
        return self.data


def kite_orchestra(edition):
    book = Export(3160 + edition, "flight", "raising", "mount", "venue,beam,cloth,wind", 3, 3)
    keys = book.identifiers
    arch, vault, quay = book.notice(
        "Rigging",
        "From 1 until 11 for venue=Arch, take mount from Matrix.",
        "From 1 until 11 for venue=Vault, take mount from Hoists unless remounts.",
        "From 1 until 11 for venue=Quay, take mount from Pontoons.",
    )
    first_end, second_start, green_start = [
        (5, 5, 1), (2, 7, 7), (2, 8, 8), (5, 5, 1)
    ][edition]
    beams = book.source(
        "Spars", "venue,beam,gauge",
        f"1,{first_end},Arch,Red,Light",
        f"{second_start},11,Arch,Red,Heavy",
        f"{green_start},11,Arch,Green,Light",
        "1,11,Arch,Blue,Heavy",
        scope={"venue": "Arch"}, cost=1, firm=False,
    )
    sails = book.source(
        "Canopies", "venue,cloth,pitch",
        "1,11,Arch,Linen,Open",
        "1,11,Arch,Silk,Taut",
        scope={"venue": "Arch"}, cost=2,
    )
    matrix = book.source(
        "Matrix", "venue,gauge,pitch,mount",
        "1,11,Arch,Light,Open,C1", "1,11,Arch,Light,Taut,C4",
        "1,11,Arch,Heavy,Open,C8", "1,11,Arch,Heavy,Taut,C2",
    )
    hoists = book.source(
        "Hoists", "venue,beam,mount",
        "1,6,Vault,Red,B4", "6,11,Vault,Red,B9", "1,11,Vault,Blue,B3",
        "1,11,Vault,Green,B7",
        scope={"venue": "Vault"}, cost=1,
    )
    orders = book.source(
        "Rigbook", "flight,mount",
        f"2,7,{keys[9]},", f"7,11,{keys[11]},B5", f"1,4,{keys[10]},B6",
        register="remounts", cost=1,
    )
    floats = book.source(
        "Pontoons", "venue,beam,mount",
        "1,11,Quay,Red,Q2", "1,11,Quay,Green,Q6", "7,9,Quay,Green,Q6",
    )
    short = edition in (1, 2)
    book.record(0, 3, "C8", "Arch,Red,Linen,E",
                None if short else finding("C1", arch, beams[0], sails[0], matrix[0]))
    book.record(1, 5, "C4", "Arch,Red,Silk,N",
                None if short else finding("C2", arch, beams[1], sails[1], matrix[3]))
    book.record(2, 6, "", "Arch,Red,Linen,S",
                None if short else finding("C8", arch, beams[1], sails[0], matrix[2]))
    book.record(3, 2, "NA", "Arch,Green,Silk,E",
                None if short else finding("C4", arch, beams[2], sails[1], matrix[1]))
    book.record(4, 4, "C1", "Arch,Green,Linen,N",
                None if short else finding("C1", arch, beams[2], sails[0], matrix[0]))
    book.record(5, 7, "", "Arch,Green,Silk,W",
                None if edition == 2 else finding("C4", arch, beams[2], sails[1], matrix[1]))
    book.record(6, 8, "C1", "Arch,Blue,Linen,E",
                finding("C8", arch, beams[3], sails[0], matrix[2]))
    book.record(7, 9, "C2", "Arch,Blue,Silk,S",
                finding("C2", arch, beams[3], sails[1], matrix[3]))
    for index, day, original, details, value, witness in [
        (8, 5, "B9", "Vault,Red,Linen,E", "B4", hoists[0]),
        (9, 6, "B7", "Vault,Green,Silk,N", "", orders[0]),
        (10, 6, "", "Vault,Red,Silk,W", "B9", hoists[1]),
        (11, 7, "B3", "Vault,Blue,Linen,S", "B5", orders[1]),
        (12, 3, "B3", "Vault,Blue,Silk,E", "B3", hoists[2]),
    ]:
        book.record(index, day, original, details,
                    finding(value, vault, witness, channels=["remounts"]))
    book.record(13, 1, "", "Quay,Red,Silk,N", finding("Q2", quay, floats[0]))
    book.record(14, 8, "Q6", "Quay,Green,Linen,W", None)
    return book.finish()


def medallion_foundry(edition):
    book = Export(2760 + edition, "mould", "pour", "crest", "finish,die,alloy", 3, 4)
    keys = book.identifiers
    leaf, enamel, stamped, clay, token, guest = book.notice(
        "Charter",
        "From 1 until 11 for finish=Leaf, crest is optional unless patrons or artisans.",
        "From 1 until 11 for finish=Enamel, crest is optional unless patrons or estates.",
        "From 1 until 11 for finish=Stamped, take crest from Dies unless artisans or estates.",
        "From 1 until 11 for finish=Clay, leave crest blank.",
        "From 1 until 11 for finish=Token, crest is optional unless credits.",
        "From 1 until 11 for finish=Guest, crest is optional unless visitors.",
    )
    dies = book.source(
        "Dies", "finish,die,crest",
        "1,5,Stamped,Oval,Elm", "5,11,Stamped,Oval,Ash", "1,11,Stamped,Disc,Reed",
    )
    book.data["registers"]["credits"] = []
    early = edition in (0, 3)
    north = book.source(
        "North", "mould,crest",
        f"1,11,{keys[0]},Fir", f"2,9,{keys[5]},Lime", f"1,4,{keys[7]},Pear",
        register="patrons", cost=1,
    )
    south = book.source(
        "South", "mould,crest",
        f"3,7,{keys[1]},", f"2,7,{keys[9]},", f"1,{7 if early else 5},{keys[4]},NA",
        register="patrons", cost=1,
    )
    casting = book.source(
        "Casting", "mould,crest",
        f"1,{5 if early else 4},{keys[2]},Pine", f"1,11,{keys[10]},Mint",
        f"1,11,{keys[12]},Sage", f"1,6,{keys[13]},Palm",
        register="artisans", cost=2,
    )
    deeds = book.source(
        "Deeds", "mould,crest",
        f"1,{8 if early else 7},{keys[5]},Rush", f"{7 if early else 5},11,{keys[6]},Oak",
        f"1,11,{keys[11]},", f"2,10,{keys[12]},Briar",
        register="estates", cost=2, firm=False,
    )

    def leaf_order(value, *entries):
        return finding(value, leaf, *entries, channels=["patrons", "artisans"])

    def enamel_order(value, *entries):
        return finding(value, enamel, *entries, channels=["patrons", "estates"])

    def stamp_order(value, witness):
        return finding(value, stamped, witness, channels=["artisans", "estates"])

    book.record(0, 7, "", "Leaf,Disc,Cu", leaf_order("Fir", north[0]))
    book.record(1, 3, "NA", "Leaf,Oval,Sn", leaf_order("", south[0]))
    book.record(2, 4, "Ash", "Leaf,Oval,Sn", leaf_order("Pine", casting[0]) if early else None)
    book.record(3, 9, "", "Leaf,Disc,Ag", leaf_order(""))
    book.record(4, 5, "Fir", "Leaf,Disc,Cu", leaf_order("NA", south[2]) if early else None)
    book.record(5, 7, "Rush", "Enamel,Oval,Ag", None if early else enamel_order("Lime", north[1]))
    book.record(6, 6, "Elm", "Enamel,Disc,Sn", None if early else enamel_order("Oak", deeds[1]))
    book.record(7, 4, "", "Enamel,Oval,Cu", enamel_order(""))
    book.record(8, 6, "NA", "Enamel,Disc,Ag", None)
    book.record(9, 2, "Ash", "Enamel,Disc,Sn", enamel_order("", south[1]))
    book.record(10, 3, "Elm", "Stamped,Oval,Cu", stamp_order("Mint", casting[1]))
    book.record(11, 8, "Reed", "Stamped,Disc,Sn", stamp_order("", deeds[2]))
    book.record(12, 2, "Sage", "Stamped,Oval,Sn", None)
    book.record(13, 6, "", "Stamped,Oval,Ag", stamp_order("Ash", dies[1]))
    book.record(14, 4, "Ash", "Stamped,Oval,Ag", stamp_order("Elm", dies[0]))
    book.record(15, 5, "Reed", "Clay,Disc,Cu", finding("", clay))
    book.record(16, 3, "", "Token,Oval,Ag", finding("", token, channels=["credits"]))
    book.record(17, 8, "Pine", "Token,Disc,Sn", None)
    book.record(18, 6, "", "Guest,Oval,Cu", None)
    return book.finish()


def reed_motor_works(edition):
    book = Export(4890 + edition, "spindle", "trial", "thrust", "cell,medium,load,shift", 2, 3)
    hub, rim, seat = book.notice(
        "Towing",
        "From 1 until 11 for cell=Hub, calculate thrust in N from Axles.",
        "From 1 until 11 for cell=Rim, calculate thrust in N from Wheels.",
        "From 1 until 11 for cell=Seat, calculate thrust in N from Jigs.",
    )
    readings = "cell,load,instrument,lot,unit,raw,rate"
    standard = "medium,instrument,lot,unit,factor,uncertainty,tolerance,places"
    axles = book.source(
        "Axles", readings,
        "1,11,Hub,Peak,M1,A,N,5,0.5", "1,11,Hub,Idle,M1,A,N,3,0.5",
        cost=1, scope={"cell": "Hub"},
    )
    wheels = book.source(
        "Wheels", readings,
        "1,11,Rim,Peak,M2,B,N,9,0.25", "1,11,Rim,Idle,M2,B,N,5,0.25",
        cost=1, scope={"cell": "Rim"}, firm=False,
    )
    jigs = book.source(
        "Jigs", readings,
        "1,11,Seat,Peak,M3,C,N,21,0.5", "1,11,Seat,Idle,M3,D,N,21,0.5",
    )
    air = book.source(
        "Chamber", standard,
        "1,11,Air,M1,A,N,1.5,0.1,0.1,2", "1,11,Air,M2,B,N,1.5,0.1,0.2,3",
        "1,11,Air,M3,C,N,1,0.1,0.1,1",
    )
    change = [8, 3, 3, 6][edition]
    brine = book.source(
        "Bath", standard,
        f"1,{change},Brine,M1,A,N,1.25,0.2,0.2,3",
        f"{change},11,Brine,M1,A,N,1.25,0.21,0.2,3",
        f"1,11,Brine,M2,B,N,1.5,{['0.3', '0.2', '0.3', '0.1'][edition]},0.2,3",
        cost=2, scope={"medium": "Brine"},
    )
    wax = book.source(
        "Coating", standard,
        f"1,11,Wax,M1,A,N,1.25,0.1,0.2,{3 if edition == 2 else 2}",
        "1,11,Wax,M2,B,N,1.25,0.1,0.1,4",
        cost=1, scope={"medium": "Wax"},
    )
    for index, day, original, load, shift, value, line in [
        (0, 3, "3.75", "Peak", "E", "3.125", 0),
        (1, 5, "", "Idle", "W", "1.875", 1),
        (2, 6, "NA", "Peak", "E", "3.125", 0),
        (3, 7, "1.875", "Idle", "W", "1.875", 1),
    ]:
        book.record(index, day, original, f"Hub,Brine,{load},{shift}",
                    finding(value, hub, axles[line], brine[0]) if day < change else None)
    for index, day, original, load, shift, value, line in [
        (4, 1, "", "Idle", "E", "1.875", 1),
        (5, 5, "3.38", "Peak", "W", "3.375", 0),
        (6, 3, "2.25", "Idle", "W", "1.875", 1),
        (7, 9, "", "Peak", "E", "3.375", 0),
    ]:
        book.record(index, day, original, f"Rim,Brine,{load},{shift}",
                    finding(value, rim, wheels[line], brine[2]) if edition in (1, 3) else None)
    for index, day, original, load, shift, value, line in [
        (8, 5, "3.12", "Peak", "E", "3.125", 0),
        (9, 9, "", "Peak", "W", "3.125", 0),
        (10, 1, "1.88", "Idle", "E", "1.875", 1),
        (11, 4, "1.875", "Idle", "W", "1.875", 1),
    ]:
        book.record(index, day, original, f"Hub,Wax,{load},{shift}",
                    finding(value, hub, axles[line], wax[0]) if edition == 2 else None)
    book.record(12, 6, "", "Rim,Wax,Peak,E", finding("2.8125", rim, wheels[0], wax[1]))
    book.record(13, 8, "3.125", "Hub,Air,Peak,W", finding("3.75", hub, axles[0], air[0]))
    book.record(14, 7, "NA", "Hub,Air,Idle,E", finding("2.25", hub, axles[1], air[0]))
    book.record(15, 10, "3.375", "Rim,Air,Peak,E", finding("3.375", rim, wheels[0], air[1]))
    book.record(16, 1, "", "Rim,Air,Idle,W", finding("1.875", rim, wheels[1], air[1]))
    book.record(17, 2, "", "Seat,Air,Peak,E", finding("10.5", seat, jigs[0], air[2]))
    book.record(18, 4, "10.5", "Seat,Air,Idle,W", None)
    return book.finish()


def marionette_library(edition):
    book = Export(6420 + edition, "prop", "loan", "ribbon", "depot,route,shape,act", 2, 3)
    keys = book.identifiers
    parade, exhibit, repair, loft, dock = book.notice(
        "Wardrobe",
        "From 1 until 11 for depot=Yard and lease=Parade, take ribbon from Sashes unless guild.",
        "From 1 until 11 for depot=Yard and lease=Exhibit, ribbon is optional unless studio.",
        "From 1 until 11 for depot=Yard and lease=Repair, leave ribbon blank.",
        "From 1 until 11 for depot=Loft, take ribbon from Trunks unless guild.",
        "From 1 until 11 for depot=Dock, take ribbon from Lockers.",
    )
    transfer = [9, 3, 4, 8][edition]
    roster = book.source(
        "Circuit", "depot,route,troupe",
        f"1,{transfer},Yard,Hill,Crow", f"{transfer},11,Yard,Hill,Ibis",
        "1,11,Yard,Lake,Owl", "5,11,Yard,Park,Crow",
        scope={"depot": "Yard"}, cost=1,
    )
    terms = book.source(
        "Concessions", "depot,troupe,lease",
        "1,11,Yard,Crow,Parade", "1,11,Yard,Ibis,Exhibit",
        "1,5,Yard,Owl,Exhibit", "5,11,Yard,Owl,Repair",
    )
    sashes = book.source(
        "Sashes", "depot,shape,ribbon",
        "1,11,Yard,Mask,Cyan", "1,11,Yard,Wing,Coral",
    )
    trunks = book.source(
        "Trunks", "depot,shape,ribbon",
        "1,5,Loft,Wing,Gold", "5,11,Loft,Wing,Plum", "1,11,Loft,Mask,Lilac",
        scope={"depot": "Loft"}, cost=2,
    )
    lockers = book.source("Lockers", "depot,shape,ribbon", "1,11,Dock,Wing,Jade")
    guild = book.source(
        "Swatches", "prop,ribbon",
        f"1,4,{keys[0]},Teal", f"1,10,{keys[2]},Indigo", f"2,7,{keys[12]},",
        register="guild", cost=1,
    )
    studio = book.source(
        "Designs", "prop,ribbon",
        f"2,8,{keys[2]},Ivory", f"4,11,{keys[7]},Gold", f"1,4,{keys[8]},Plum",
        register="studio", cost=1, firm=False,
    )

    def parade_order(value, witness):
        return finding(value, parade, roster[0], terms[0], witness, channels=["guild"])

    def exhibit_order(value, *witnesses):
        return finding(value, exhibit, roster[1], terms[1], *witnesses, channels=["studio"])

    book.record(0, 2, "Cyan", "Yard,Hill,Mask,Dawn", parade_order("Teal", guild[0]))
    book.record(1, 3, "", "Yard,Hill,Wing,Dusk",
                parade_order("Coral", sashes[1]) if transfer > 3 else exhibit_order(""))
    book.record(2, 4, "Cyan", "Yard,Hill,Mask,Dusk",
                parade_order("Indigo", guild[1]) if transfer > 4 else exhibit_order("Ivory", studio[0]))
    book.record(3, 5, "NA", "Yard,Hill,Mask,Dawn",
                parade_order("Cyan", sashes[0]) if transfer > 5 else None)
    book.record(4, 6, "", "Yard,Hill,Wing,Noon",
                parade_order("Coral", sashes[1]) if transfer > 6 else exhibit_order(""))
    book.record(5, 7, "", "Yard,Hill,Mask,Dusk",
                parade_order("Cyan", sashes[0]) if transfer > 7 else exhibit_order(""))
    book.record(6, 8, "", "Yard,Hill,Wing,Dawn",
                parade_order("Coral", sashes[1]) if transfer > 8 else exhibit_order(""))
    book.record(7, 9, "Coral", "Yard,Hill,Wing,Noon", exhibit_order("Gold", studio[1]))
    book.record(8, 4, "", "Yard,Lake,Mask,Dusk",
                finding("", exhibit, roster[2], terms[2], channels=["studio"]))
    book.record(9, 5, "Plum", "Yard,Lake,Wing,Dawn", finding("", repair, roster[2], terms[3]))
    book.record(10, 4, "Teal", "Yard,Park,Mask,Dusk", None)
    for index, day, original, details, value, witness in [
        (11, 4, "Plum", "Loft,Hill,Wing,Noon", "Gold", trunks[0]),
        (12, 6, "Lilac", "Loft,Lake,Mask,Dusk", "", guild[2]),
        (13, 5, "Gold", "Loft,Park,Wing,Noon", "Plum", trunks[1]),
        (14, 8, "", "Loft,Hill,Mask,Dawn", "Lilac", trunks[2]),
    ]:
        book.record(index, day, original, details, finding(value, loft, witness, channels=["guild"]))
    book.record(15, 10, "Gold", "Dock,Lake,Wing,Dawn", finding("Jade", dock, lockers[0]))
    return book.finish()


if __name__ == "__main__":
    businesses = [
        {"name": name, "editions": [make_export(index) for index in range(4)]}
        for name, make_export in (
            ("KiteOrchestra", kite_orchestra),
            ("MedallionFoundry", medallion_foundry),
            ("ReedMotorWorks", reed_motor_works),
            ("MarionetteLibrary", marionette_library),
        )
    ]
    Path(sys.argv[1]).write_text(json.dumps(businesses, indent=2) + "\n", encoding="utf-8")
