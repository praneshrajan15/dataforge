"""Weekly job sheets for a bindery, a ribbon mill, a prop hire desk and a photo studio."""

from typing import Any

from fresh import _Issue, _expect


def _bindery(week: int, late: bool) -> dict[str, Any]:
    book = _Issue(219, "ticket,slot,stock,cut,press,dieBox", queries=3, budget=4)
    album, jacket, card, proof, plain = book.rules(
        "binding",
        "From 1 until 8 for stock=Album, take dieBox from rack unless rework.",
        "From 1 until 8 for stock=Jacket, take dieBox from drawer.",
        "From 1 until 8 for stock=Card, take dieBox from tray.",
        "From 1 until 8 for stock=Proof, take dieBox from display.",
        "From 1 until 8 for stock=Plain, leave dieBox blank.",
    )
    change = 2 + (week * 3) % 5
    forms = book.table(
        "patterns", "stock,cut,form",
        f"1,{change},Album,Arch,Crown",
        f"{change},8,Album,Arch,Folio",
        "1,8,Album,Oval,Banner",
        cost=1, scope={"stock": "Album"},
    )
    boxes = [f"R{week}{i}" for i in range(6)]
    plates = book.table(
        "rack", "form,press,dieBox",
        *(f"1,8,{shape},{side},{boxes[2 * i + j]}"
          for i, shape in enumerate(("Crown", "Folio", "Banner"))
          for j, side in enumerate(("East", "West"))),
        cost=2,
    )
    redo = 2 * week % 9
    substitute = f"B{week}" if late and week % 5 == 0 else f"Y{week}"
    repair, _ = book.table(
        "rebind", "ticket,dieBox",
        f"1,8,{book.keys[redo]},{substitute}",
        f"1,2,{book.keys[8]},Spare",
        cost=1, register="rework",
    )
    for i, day in enumerate((1, 1, 2, 3, 4, 4, 5, 6, 7)):
        cut = "Oval" if i in (1, 5, 8) else "Arch"
        side = ("East", "West")[i % 2]
        form = 2 if cut == "Oval" else int(day >= change)
        index = 2 * form + i % 2
        if i == redo:
            result = _expect(substitute, album, repair, channels=("rework",))
        else:
            result = _expect(
                boxes[index], album, forms[form], plates[index], channels=("rework",)
            )
        original = "Spare" if i % 3 == 0 else ""
        book.add(i, f"{day},Album,{cut},{side},{original}", result)

    left, right = f"A{week}", f"E{week}"
    east, west, _ = book.table(
        "drawer", "stock,press,dieBox",
        f"1,8,Jacket,East,{left}",
        f"1,8,Jacket,West,{right}",
        "5,6,Jacket,West,Loan",
        cost=2, scope={"stock": "Jacket"},
    )
    for i, day in enumerate((1, 2, 4, 5, 6, 7), 9):
        side = "East" if i % 2 else "West"
        result = _expect(left, jacket, east) if side == "East" else _expect(right, jacket, west)
        book.add(i, f"{day},Jacket,Arch,{side},Loan", None if day == 5 else result)

    trim = f"T{week}"
    (sample,) = book.table(
        "tray", "stock,dieBox", f"1,8,Card,{trim}",
        cost=1, scope={"stock": "Card"}, firm=False,
    )
    for i in (15, 16, 17):
        book.add(i, f"{i - 13},Card,Oval,East,", _expect(trim, card, sample))
    label = f"M{week}" if late and week % 3 == 1 else f"P{week}"
    (show,) = book.table("display", "stock,dieBox", f"1,8,Proof,{label}")
    book.add(18, "5,Proof,Arch,West,", _expect(label, proof, show))
    book.add(19, "6,Plain,Oval,East,Loan", _expect("", plain))
    return book.finish()


def _mill(week: int, late: bool) -> dict[str, Any]:
    mill = _Issue(878, "spool,day,loom,shade,rollMetres", queries=3, budget=4)
    ribbon, tape, trial, remnant = mill.rules(
        "winding",
        "From 1 until 8 for loom=Ribbon, calculate rollMetres in m from counter.",
        "From 1 until 8 for loom=Tape, calculate rollMetres in m from wheel.",
        "From 1 until 8 for loom=Trial, calculate rollMetres in m from bench.",
        "From 1 until 8 for loom=Offcut, take rollMetres from bundle.",
    )
    calibration = "instrument,lot,unit,factor,uncertainty,tolerance,places"
    ra, ta, sa = mill.table(
        "morning", calibration,
        "1,8,Pin,A,m,1.2,0.02,0.05,0",
        "1,8,Arm,A,m,1.6,0.01,0.05,0",
        "1,8,Rule,A,m,2,0,0,0",
        cost=2,
    )
    expiry = 3 + week % 5
    rb, tb, _ = mill.table(
        "evening", calibration,
        "1,8,Pin,B,m,0.8,0.02,0.05,0",
        f"1,{expiry},Arm,B,m,2,0.01,0.05,0",
        "1,8,Arm,C,m,1,0.06,0.05,0",
        cost=2,
    )
    # Each group of five encoder pulses gives the indicated whole metres.
    metres = {
        ("Pin", "A"): (3, ra), ("Arm", "A"): (4, ta), ("Rule", "A"): (5, sa),
        ("Pin", "B"): (2, rb), ("Arm", "B"): (5, tb),
    }
    lots = "AAAAABBA" if (week - 1) // 7 in (0, 1, 5) else "ABABBBBB"
    for start, loom, rule, page, tool, sequence in (
        (0, "Ribbon", ribbon, "counter", "Pin", lots),
        (8, "Tape", tape, "wheel", "Arm", "BABAABC"),
        (15, "Trial", trial, "bench", "Rule", "AAA"),
    ):
        readings = []
        for i, lot in enumerate(sequence, start):
            groups = 13 + (week * 7 + i) % 37
            readings.append((i, lot, groups))
        sources = mill.table(
            page, "spool,loom,instrument,lot,unit,raw,rate",
            *(f"1,8,{mill.keys[i]},{loom},{tool},{lot},m,{5 * groups},0.5"
              for i, lot, groups in readings),
            cost=1, scope={"loom": loom}, firm=loom != "Trial",
        )
        for (i, lot, groups), source in zip(readings, sources, strict=True):
            day = 1 + (i - start) % 7
            result = None
            if lot != "C" and not (tool == "Arm" and lot == "B" and day >= expiry):
                scale, certificate = metres[tool, lot]
                result = _expect(str(groups * scale), rule, source, certificate)
            shade = ("Sand", "Rust", "Sage")[i % 3]
            original = "50" if i % 2 else ""
            mill.add(i, f"{day},{loom},{shade},{original}", result)

    length = str(4 + week % 3 + int(late and week % 4 == 2))
    (label,) = mill.table("bundle", "loom,rollMetres", f"1,8,Offcut,{length}")
    mill.add(18, "7,Offcut,Rust,5", _expect(length, remnant, label))
    return mill.finish()


def _hire(week: int, late: bool) -> dict[str, Any]:
    desk = _Issue(541, "hire,day,venue,caseType,wrapTag", queries=3, budget=4)
    hall, stage, road, local = desk.rules(
        "returns",
        "From 1 until 8 for venue=Hall, wrapTag is optional unless sponsors or edits.",
        "From 1 until 8 for venue=Stage, wrapTag is optional unless sponsors or shows.",
        "From 1 until 8 for venue=Road, take wrapTag from stencil unless tours.",
        "From 1 until 8 for venue=Local, take wrapTag from shelf.",
    )
    keys = desk.keys
    crest, mat, back = f"C{week}", f"M{week}", f"B{week}"
    first, clear, _, banner = desk.table(
        "bookings", "hire,wrapTag",
        f"1,8,{keys[0]},{crest}", f"1,8,{keys[1]},",
        f"1,2,{keys[3]},Floral", f"1,8,{keys[7]},{mat}",
        cost=1, register="sponsors",
    )
    _, _, _, backer = desk.table(
        "renewals", "hire,wrapTag",
        f"1,8,{keys[2]},Stripe", f"1,8,{keys[8]},Foil",
        f"1,4,{keys[9]},Ribbon", f"1,8,{keys[11]},{back}",
        cost=1, register="sponsors",
    )
    colour = f"L{week}" if late and week % 6 == 1 else f"S{week}"
    opening = 1 + week % 3
    _, detail, poster = desk.table(
        "artwork", "hire,wrapTag",
        f"1,8,{keys[2]},Check", f"{opening},8,{keys[3]},Border",
        f"1,8,{keys[4]},{colour}",
        cost=2, register="edits",
    )
    _, edge, remove = desk.table(
        "theatre", "hire,wrapTag",
        f"2,8,{keys[8]},Leaf", f"4,8,{keys[9]},Stripe", f"1,8,{keys[10]},",
        cost=1, register="shows", firm=False,
    )
    halls, stages = ("sponsors", "edits"), ("sponsors", "shows")
    decoration = (
        ("1,Hall,Tall,", _expect(crest, hall, first, channels=halls)),
        ("1,Hall,Box,Leaf", _expect("", hall, clear, channels=halls)),
        ("2,Hall,Box,", None),
        ("2,Hall,Tall,", _expect("Border", hall, detail, channels=halls)
         if opening <= 2 else _expect("", hall, channels=halls)),
        ("4,Hall,Box,", _expect(colour, hall, poster, channels=halls)),
        ("6,Hall,Box,Leaf", None),
        ("7,Hall,Tall,", _expect("", hall, channels=halls)),
        ("1,Stage,Tall,", _expect(mat, stage, banner, channels=stages)),
        ("2,Stage,Box,", None),
        ("4,Stage,Tall,Ribbon", _expect("Stripe", stage, edge, channels=stages)),
        ("5,Stage,Tall,Check", _expect("", stage, remove, channels=stages)),
        ("6,Stage,Box,", _expect(back, stage, backer, channels=stages)),
        ("7,Stage,Box,", _expect("", stage, channels=stages)),
    )
    for i, (row, result) in enumerate(decoration):
        desk.add(i, row, result)

    tour = 13 + week % 6
    mark = f"R{week}"
    (exception,) = desk.table(
        "charter", "hire,wrapTag", f"1,8,{keys[tour]},{mark}",
        cost=2, register="tours",
    )
    box, tall = desk.table(
        "stencil", "caseType,wrapTag", "1,8,Box,Floral", "1,8,Tall,Check"
    )
    for i in range(13, 19):
        kind, pattern, source = ("Box", "Floral", box) if i % 2 else ("Tall", "Check", tall)
        if i == tour:
            pattern, source = mark, exception
        desk.add(i, f"{i - 12},Road,{kind},", _expect(pattern, road, source, channels=("tours",)))
    tag = f"Q{week}" if late and week % 2 == 0 else f"H{week}"
    (counter,) = desk.table("shelf", "venue,wrapTag", f"1,8,Local,{tag}")
    desk.add(19, "7,Local,Tall,", _expect(tag, local, counter))
    return desk.finish()


def _studio(week: int, late: bool) -> dict[str, Any]:
    job = _Issue(411, "asset,slot,desk,shoot,series,crop,folderTag", queries=4, budget=5)
    hero, grid, detail, proof = job.rules(
        "filing",
        "From 1 until 8 for scene=Hero, take folderTag from cover.",
        "From 1 until 8 for scene=Grid, take folderTag from index.",
        "From 1 until 8 for scene=Detail, take folderTag from swatch.",
        "From 1 until 8 for scene=Proof, take folderTag from contact.",
    )
    switch = 2 + week % 5
    scenes = job.table(
        "brief", "shoot,scene",
        f"1,{switch},Room,Hero", f"{switch},8,Room,Grid",
        "1,8,Line,Grid", "1,8,Single,Detail", "1,8,Strip,Proof",
    )
    season = 3 + week % 4
    editions = job.table(
        "collections", "desk,series,campaign",
        f"1,{season},Studio,Oak,Home", f"{season},8,Studio,Oak,Loft",
        "1,8,Studio,Felt,Loft",
        cost=1, scope={"desk": "Studio"},
    )
    layouts = job.table(
        "layouts", "campaign,crop,layout",
        "1,8,Home,Wide,Spread", "1,8,Home,Square,Insert",
        "1,8,Loft,Wide,Insert", "1,8,Loft,Square,Spread",
        cost=1,
    )
    front, inside = f"F{week}", f"I{week}"
    covers = job.table(
        "cover", "layout,folderTag",
        f"1,8,Spread,{front}", f"1,8,Insert,{inside}",
        cost=2,
    )
    home, loft = f"D{week}", f"L{week}"
    grids = job.table(
        "index", "campaign,folderTag",
        f"1,8,Home,{home}", f"1,8,Loft,{loft}",
        cost=2,
    )
    for i, day in enumerate((1, 1, 2, 2, 3, 4, 4, 5, 6, 7, 1, 2, 4, 6, 7)):
        shoot = "Room" if i < 10 else "Line"
        series = "Felt" if i % 3 == 0 else "Oak"
        crop = "Square" if i % 2 else "Wide"
        edition = 2 if series == "Felt" else int(day >= season)
        campaign = editions[edition]
        if shoot == "Room" and day < switch:
            layout = 2 * int(edition != 0) + int(crop == "Square")
            cover = int(layout in (1, 2))
            result = _expect(
                (front, inside)[cover], hero, scenes[0], campaign, layouts[layout], covers[cover]
            )
        else:
            scene = scenes[1 if shoot == "Room" else 2]
            index = int(edition != 0)
            result = _expect((home, loft)[index], grid, scene, campaign, grids[index])
        job.add(i, f"{day},Studio,{shoot},{series},{crop},Pending", result)

    inset = f"N{week}"
    (sample,) = job.table(
        "swatch", "desk,shoot,folderTag", f"1,8,Studio,Single,{inset}",
        cost=1, scope={"desk": "Studio", "shoot": "Single"}, firm=False,
    )
    for i in (15, 16, 17, 18):
        job.add(i, f"{i - 12},Studio,Single,Oak,Wide,", _expect(inset, detail, scenes[3], sample))
    strip = f"X{week}" if late and week % 5 == 3 else f"Z{week}"
    (sheet,) = job.table("contact", "desk,folderTag", f"1,8,Lab,{strip}")
    job.add(19, "7,Lab,Strip,Oak,Wide,", _expect(strip, proof, scenes[4], sheet))
    return job.finish()


def businesses() -> list[dict[str, Any]]:
    """Return 49 weekly editions and their corresponding amended records per business."""
    return [
        {
            "name": name,
            "editions": [make(week, False) for week in range(1, 50)],
            "late": [make(week, True) for week in range(1, 50)],
        }
        for name, make in (
            ("CoppiceLeaf", _bindery),
            ("BobbinDrift", _mill),
            ("MasquePorter", _hire),
            ("RoomTint", _studio),
        )
    ]
