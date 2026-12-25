"""Synthetic dated exports with per-row expected readings and source references."""

import json
import sys
from pathlib import Path
from random import Random
from typing import Any

_Line = tuple[str, int]
_Result = dict[str, Any]


def _expect(value: str, *sources: _Line, channels: tuple[str, ...] = ()) -> _Result:
    return {"value": value, "support": [list(s) for s in sources], "channels": list(channels)}


class _Issue:
    def __init__(self, seed: int, fields: str, queries: int, budget: int) -> None:
        self.order = Random(seed)
        self.fields = fields.split(",")
        self.keys = [f"K{n}" for n in self.order.sample(range(1000, 10000), 24)]
        self.rows: list[list[str]] = []
        self.data: _Result = {
            "key": self.fields[0],
            "day": self.fields[1],
            "column": self.fields[-1],
            "queries": queries,
            "budget": budget,
            "visible": {},
            "registers": {},
            "pages": [],
            "truth": {},
        }

    def arrange(self, name: str, lines: tuple[str, ...], first: int) -> tuple[str, list[_Line]]:
        positions = list(range(len(lines)))
        self.order.shuffle(positions)
        refs = [(name, positions.index(i) + first) for i in range(len(lines))]
        return "".join(lines[i] + "\n" for i in positions), refs

    def rules(self, name: str, *lines: str) -> list[_Line]:
        self.data["visible"][name], refs = self.arrange(name, lines, 1)
        return refs

    def table(
        self, name: str, fields: str, *lines: str, cost: int = 0,
        scope: dict[str, str] | None = None, firm: bool = True, register: str | None = None,
    ) -> list[_Line]:
        header = f"from,until,{fields}"
        if not lines or any(line.count(",") != header.count(",") for line in lines):
            raise ValueError(name)
        body, refs = self.arrange(name, lines, 2)
        text = f"{header}\n{body}"
        if register:
            self.data["registers"].setdefault(register, []).append(name)
            text = f"Decisions for {register}\n{text}"
        if cost:
            self.data["pages"].append({
                "name": name, "text": text, "cost": cost, "scope": scope or {}, "firm": firm,
            })
        else:
            self.data["visible"][name] = text
        return refs

    def add(self, number: int, record: str, outcome: _Result | None) -> None:
        key = self.keys[number]
        row = [key, *record.split(",")]
        if len(row) != len(self.fields) or key in self.data["truth"]:
            raise ValueError(record)
        self.rows.append(row)
        self.data["truth"][key] = outcome

    def finish(self) -> _Result:
        self.order.shuffle(self.data["pages"])
        self.order.shuffle(self.rows)
        columns = list(range(len(self.fields)))
        self.order.shuffle(columns)
        self.data["csv"] = "".join(
            ",".join(row[i] for i in columns) + "\n" for row in [self.fields, *self.rows]
        )
        return self.data


def _kayaks(week: int) -> _Result:
    # Independent pier books. The two outer piers close early during dredging.
    issue = _Issue(8145 + week, "hire,launch,pier,hull,berth", 2, 3)
    bend, mere, dock, camp, school, _ = issue.rules(
        "Mooring",
        "From 1 until 11 for pier=Bend, take berth from Pontoons.",
        "From 1 until 11 for pier=Mere, take berth from Tokens.",
        "From 1 until 11 for pier=Dock, take berth from Bluffs.",
        "From 1 until 11 for pier=Camp, take berth from Reeds.",
        "From 1 until 11 for pier=School, leave berth blank.",
        "From 1 until 11 for pier=Tour, berth is optional unless guides.",
    )
    counts = (
        (6, 5, 2, 2), (2, 3, 4, 6), (3, 6, 4, 2),
        (2, 2, 6, 5), (5, 4, 3, 3), (4, 5, 2, 4),
    )[week % 6]
    dock_end = 4 if 14 <= week < 37 else 11
    camp_end = 5 if 24 <= week < 43 else 11
    move = 3 + week % 5
    number = 0
    for size, pier, notice, ledger, cost, end, early, late, twin in (
        (counts[0], "Bend", bend, "Pontoons", 1, 11, "S5", "R8", "E7"),
        (counts[1], "Mere", mere, "Tokens", 1, 11, "NA", "R7", "P6"),
        (counts[2], "Dock", dock, "Bluffs", 2, dock_end, "A4", "P6", "S5"),
        (counts[3], "Camp", camp, "Reeds", 2, camp_end, "R7", "NA", "R8"),
    ):
        # Single berths change hands midweek. A closure affects twin bookings.
        before, after, side = issue.table(
            ledger, "pier,hull,berth",
            f"1,{move},{pier},Single,{early}", f"{move},11,{pier},Single,{late}",
            f"1,{end},{pier},Twin,{twin}",
            cost=cost, scope={"pier": pier}, firm=pier != "Dock",
        )
        for offset in range(size):
            day = (2, 8, 6, 4, 9, 3)[offset]
            previous = ("", "R8", "NA", "S5", "", "P6")[(offset + week) % 6]
            if offset in (1, 2, 4):
                hull = "Twin"
                result = _expect(twin, notice, side) if day < end else None
            else:
                hull = "Single"
                result = _expect(early, notice, before) if day < move else _expect(late, notice, after)
            issue.add(number, f"{day},{pier},{hull},{previous}", result)
            number += 1
    issue.add(15, "5,School,Twin,NA", _expect("", school))
    issue.add(16, "7,Tour,Single,", None)
    return issue.finish()


def _bazaar(week: int) -> _Result:
    # The operating concession determines whose instructions cover a stall.
    issue = _Issue(1573 + week, "stall,opened,site,aisle,stock,awning", 3, 4)
    member, tenant, store, arcade, yard = issue.rules(
        "Canopies",
        "From 1 until 11 for site=Hall and lease=Member, take awning from Shades unless traders.",
        "From 1 until 11 for site=Hall and lease=Tenant, take awning from Shades unless owners.",
        "From 1 until 11 for site=Hall and lease=Store, leave awning blank.",
        "From 1 until 11 for site=Arcade, take awning from Shades unless owners.",
        "From 1 until 11 for site=Yard, take awning from Canvas.",
    )
    flax, wine, blue = issue.table(
        "Shades", "stock,awning", "1,11,Maps,Flax", "1,6,Ink,Wine", "6,11,Ink,Blue"
    )
    change = 2 + week % 8
    east, west, arch, gate, _, _ = issue.table(
        "Parcels", "site,aisle,block",
        f"1,{change},Hall,Oval,East", f"{change},11,Hall,Oval,West",
        "1,11,Hall,Arch,East", "1,11,Hall,Gate,Quay",
        "1,8,Hall,Park,East", "6,11,Hall,Park,West",
        cost=1, scope={"site": "Hall"},
    )
    cooperative = week < 21 or 38 <= week < 45
    east_lease, west_lease = ("Member", "Tenant") if cooperative else ("Tenant", "Member")
    main, annex, stockroom = issue.table(
        "Titles", "site,block,lease",
        f"1,11,Hall,East,{east_lease}", f"1,11,Hall,West,{west_lease}",
        "1,11,Hall,Quay,Store",
        cost=1, scope={"site": "Hall"},
    )
    key = issue.keys
    mint, tan, revoke = issue.table(
        "Permits", "stall,awning",
        f"1,11,{key[0]},Mint", f"1,11,{key[5]},Tan", f"1,11,{key[7]},",
        cost=2, register="traders",
    )
    rose, yellow, _, plum = issue.table(
        "Deeds", "stall,awning",
        f"1,11,{key[0]},Rose", f"1,11,{key[4]},Gold",
        f"1,7,{key[6]},Flax", f"1,11,{key[11]},Plum",
        cost=2, register="owners",
    )
    (grey,) = issue.table(
        "Canvas", "site,stock,awning", "1,11,Yard,Maps,Grey",
        cost=2, scope={"site": "Yard"}, firm=False,
    )
    for i, day, aisle, stock, old, default, tie in (
        (0, 1, "Arch", "Maps", "Rose", "Flax", flax),
        (1, 2, "Oval", "Maps", "", "Flax", flax),
        (2, 3, "Oval", "Ink", "Blue", "Wine", wine),
        (3, 4, "Oval", "Maps", "NA", "Flax", flax),
        (4, 5, "Oval", "Ink", "Tan", "Wine", wine),
        (5, 6, "Oval", "Ink", "Wine", "Blue", blue),
        (6, 7, "Oval", "Ink", "Blue", "Blue", blue),
        (7, 8, "Oval", "Maps", "Gold", "Flax", flax),
        (8, 9, "Arch", "Maps", "Flax", "Flax", flax),
    ):
        is_east = aisle == "Arch" or day < change
        deed = main if is_east else annex
        survey = arch if aisle == "Arch" else east if is_east else west
        if is_east == cooperative:
            value, ref = {0: ("Mint", mint), 5: ("Tan", tan), 7: ("", revoke)}.get(i, (default, tie))
            result = _expect(value, member, survey, deed, ref, channels=("traders",))
        else:
            value, ref = {0: ("Rose", rose), 4: ("Gold", yellow)}.get(i, (default, tie))
            result = _expect(value, tenant, survey, deed, ref, channels=("owners",))
        issue.add(i, f"{day},Hall,{aisle},{stock},{old}", result)
    issue.add(9, "8,Hall,Gate,Ink,Blue", _expect("", store, gate, stockroom))
    issue.add(10, "6,Hall,Park,Ink,Blue", None)
    issue.add(11, "6,Arcade,Oval,Ink,", _expect("Plum", arcade, plum, channels=("owners",)))
    issue.add(12, "5,Arcade,Gate,Maps,Flax", _expect("Flax", arcade, flax, channels=("owners",)))
    issue.add(13, "1,Yard,Oval,Maps,", _expect("Grey", yard, grey))
    issue.add(14, "9,Yard,Gate,Maps,NA", _expect("Grey", yard, grey))
    return issue.finish()


def _glassworks(week: int) -> _Result:
    # A thickness reading travels with a glass batch. The bench certifies its scale.
    queries, budget = ((3, 4), (4, 4), (2, 3), (3, 3), (4, 5))[week % 5]
    issue = _Issue(5096 + week, "pane,fired,glass,bench,cut,depth", queries, budget)
    clear, smoke, opal = issue.rules(
        "Grinding",
        "From 1 until 11 for glass=Clear, calculate depth in mm from Blanks.",
        "From 1 until 11 for glass=Smoke, calculate depth in mm from Tints.",
        "From 1 until 11 for glass=Opal, calculate depth in mm from Cloud.",
    )
    reading = "glass,cut,instrument,lot,unit,raw,rate"
    thick, thin = issue.table(
        "Blanks", reading, "1,11,Clear,H,VX,A,mm,2,1.5", "1,11,Clear,L,VX,A,mm,2,0.7",
        scope={"glass": "Clear"}, cost=1,
    )
    grey, black = issue.table(
        "Tints", reading, "1,11,Smoke,H,PX,B,mm,1.5,1", "1,11,Smoke,L,PX,B,mm,2.5,1",
        scope={"glass": "Smoke"}, cost=1,
    )
    large, small = issue.table(
        "Cloud", reading, "1,11,Opal,H,VX,C,mm,5,1", "1,11,Opal,L,VX,C,mm,1,1"
    )
    standard = "bench,instrument,lot,unit,factor,uncertainty,tolerance,places"
    # A bench replacement and a change in reporting precision occur independently.
    precise = 11 <= week < 39
    places = 3 if precise else 2
    until = 5 if 26 <= week < 45 else 11
    north, bulb, star = issue.table(
        "Screw", standard,
        f"1,{until},North,VX,A,mm,1.25,0.02,0.02,2",
        f"1,11,North,PX,B,mm,1.25,0.01,0.02,{places}",
        "1,11,North,VX,C,mm,1.25,0.01,0.02,2",
        scope={"bench": "North"}, cost=1,
    )
    stable = week < 17 or week >= 34
    error = "0.02" if stable else "0.021"
    south, soot, cloud = issue.table(
        "Laser", standard,
        f"1,11,South,VX,A,mm,1.35,{error},0.02,2",
        f"1,11,South,PX,B,mm,1.5,{error},0.02,2",
        "1,11,South,VX,C,mm,1.55,0.01,0.02,2",
        scope={"bench": "South"}, cost=2, firm=False,
    )
    arrival = 3 + week % 7
    east, _, _ = issue.table(
        "Gauge", standard,
        f"{arrival},11,East,VX,A,mm,1.25,0.01,0.02,2",
        "1,11,East,PX,A,mm,1.25,0.01,0.02,2",
        "1,11,East,VX,C,cm,1.25,0.01,0.02,2",
        scope={"bench": "East"}, cost=1,
    )
    issue.add(0, "2,Clear,North,H,4.50", _expect("3.75", clear, thick, north))
    issue.add(1, "5,Clear,North,L,", _expect("1.75", clear, thin, north) if until > 5 else None)
    issue.add(2, "4,Smoke,North,H,1.88", _expect("1.875", smoke, grey, bulb) if precise else None)
    issue.add(3, "9,Smoke,North,L,", _expect("3.125", smoke, black, bulb) if precise else None)
    issue.add(4, "8,Opal,North,H,6.25", _expect("6.25", opal, large, star))
    issue.add(5, "5,Clear,South,H,NA", _expect("4.05", clear, thick, south) if stable else None)
    issue.add(6, "3,Clear,South,L,1.89", _expect("1.89", clear, thin, south) if stable else None)
    issue.add(7, "1,Smoke,South,H,3.75", _expect("2.25", smoke, grey, soot) if stable else None)
    issue.add(8, "8,Smoke,South,L,", _expect("3.75", smoke, black, soot) if stable else None)
    issue.add(9, "9,Opal,South,H,6.25", _expect("7.75", opal, large, cloud))
    issue.add(10, "6,Opal,South,L,", _expect("1.55", opal, small, cloud))
    issue.add(11, "10,Clear,East,H,", _expect("3.75", clear, thick, east))
    issue.add(12, "7,Clear,East,L,3.00", _expect("1.75", clear, thin, east) if arrival <= 7 else None)
    issue.add(13, "2,Smoke,East,H,1.875", None)
    issue.add(14, "8,Opal,East,H,6.25", None)
    return issue.finish()


def _radios(week: int) -> _Result:
    # Requests for a credit on a radio listing can come from either desk.
    issue = _Issue(2912 + week, "slot,aired,show,band,credit", 3, 4 if week % 7 == 3 else 3)
    play, talk, song, news, repeat, ad, _ = issue.rules(
        "Listing",
        "From 1 until 11 for show=Play, take credit from Guide unless cast or studio.",
        "From 1 until 11 for show=Talk, credit is optional unless hosts.",
        "From 1 until 11 for show=Song, take credit from Guide unless studio.",
        "From 1 until 11 for show=News, leave credit blank unless cast.",
        "From 1 until 11 for show=Repeat, take credit from Guide unless hosts or studio.",
        "From 1 until 11 for show=Ad, leave credit blank unless buyers.",
        "From 1 until 11 for show=Quiz, take credit from Guide unless teams.",
    )
    sky, lake, sea = issue.table(
        "Guide", "band,credit", "1,5,FM,Sky", "5,11,FM,Lake", "1,11,AM,Sea"
    )
    keys = issue.keys
    issue.data["registers"]["buyers"] = []
    joint = 10 <= week < 33
    start = 1 if joint else 10
    end = 2 + week % 9
    tree, clear, ash, road = issue.table(
        "Stage", "slot,credit", f"1,11,{keys[0]},Tree", f"1,11,{keys[1]},",
        f"1,11,{keys[2]},Ash", f"1,11,{keys[10]},Road",
        cost=1, register="cast",
    )
    _, _, _, pier, fern, _, _ = issue.table(
        "Mixer", "slot,credit", f"{start},11,{keys[0]},Sun", f"{start},11,{keys[1]},Sun",
        f"{start},11,{keys[2]},Hill", f"1,11,{keys[8]},Pier", f"1,11,{keys[12]},Fern",
        f"1,8,{keys[9]},Stone", f"6,11,{keys[9]},Hill",
        cost=2, register="studio",
    )
    rock, cove, _, _ = issue.table(
        "Letters", "slot,credit", f"1,{end},{keys[4]},Rock", f"1,{end},{keys[5]},Cove",
        f"1,5,{keys[6]},River", f"1,7,{keys[12]},Peak",
        cost=1, register="hosts",
    )
    sand, reef = issue.table(
        "Calls", "slot,credit", f"1,{end},{keys[7]},Sand", f"1,11,{keys[13]},Reef",
        cost=1, register="hosts", firm=False,
    )
    drama = ("cast", "studio")
    issue.add(0, "2,Play,AM,Sea", None if joint else _expect("Tree", play, tree, channels=drama))
    issue.add(1, "3,Play,FM,Sky", None if joint else _expect("", play, clear, channels=drama))
    issue.add(2, "6,Play,FM,", None if joint else _expect("Ash", play, ash, channels=drama))
    issue.add(3, "5,Play,FM,Sky", _expect("Lake", play, lake, channels=drama))
    for i, day, credit, entry in ((4, 3, "Rock", rock), (5, 5, "Cove", cove), (7, 8, "Sand", sand)):
        result = _expect(credit, talk, entry, channels=("hosts",)) if day < end else None
        issue.add(i, f"{day},Talk,FM,NA", result)
    issue.add(6, "5,Talk,FM,", _expect("", talk, channels=("hosts",)))
    issue.add(8, "8,Song,AM,", _expect("Pier", song, pier, channels=("studio",)))
    issue.add(9, "6,Song,FM,Stone", None)
    issue.add(10, "4,News,FM,", _expect("Road", news, road, channels=("cast",)))
    issue.add(11, "5,News,AM,NA", _expect("", news, channels=("cast",)))
    reruns = ("hosts", "studio")
    issue.add(12, "7,Repeat,AM,Sea", _expect("Fern", repeat, fern, channels=reruns))
    issue.add(13, "5,Repeat,FM,", _expect("Reef", repeat, reef, channels=reruns))
    issue.add(14, "1,Repeat,AM,", _expect("Sea", repeat, sea, channels=reruns))
    issue.add(15, "1,Ad,AM,Sky", _expect("", ad, channels=("buyers",)))
    issue.add(16, "9,Quiz,FM,", None)
    issue.add(17, "4,Song,FM,Sky", _expect("Sky", song, sky, channels=("studio",)))
    return issue.finish()


def businesses() -> list[_Result]:
    """Return weekly exports in issuance order, starting at the first encounter."""
    return [
        {"name": name, "editions": [issue(week) for week in range(49)]}
        for name, issue in (
            ("KayakHire", _kayaks),
            ("EveningBazaar", _bazaar),
            ("WindowGlassworks", _glassworks),
            ("HillRadio", _radios),
        )
    ]


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(businesses(), indent=2) + "\n", encoding="utf-8")
