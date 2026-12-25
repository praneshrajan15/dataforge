"""Four synthetic weekly operations with independent, dated source amendments."""

from typing import Any

from fresh import _Issue, _expect


def _broadcast(week: int, late: bool) -> dict[str, Any]:
    """Assign caption packages to a platform's recurring publication slots."""
    issue = _Issue(8165, "Slot,Day,Feed,Region,Edit,TextTrack", queries=3, budget=4)
    full, brief, badge, raw = issue.rules(
        "transmission",
        "From 1 until 8 for Feed=Full, take TextTrack from fullcuts unless contracts.",
        "From 1 until 8 for Feed=Brief, take TextTrack from briefcuts unless contracts.",
        "From 1 until 8 for Feed=Badge, take TextTrack from idents.",
        "From 1 until 8 for Feed=Raw, leave TextTrack blank.",
    )
    ident = f"Tag{week}"
    endcard = f"End{week}" + ("B" if late and week % 3 == 1 else "A")
    marks = issue.table(
        "idents", "Feed,TextTrack", f"1,4,Badge,{ident}", f"4,8,Badge,{endcard}",
    )
    areas = issue.table(
        "markets", "Region,Desk",
        "1,4,Pier,East", "4,8,Pier,West", "1,8,Fen,North", "1,4,Sound,South",
        "1,8,Inlet,East", cost=1,
    )
    # On festival weeks most released packages are short edits.
    festival = week % 6 in (1, 2)
    markets = ("East,New", "East,Remix", "West,New", "West,Remix", "North,New", "North,Remix")
    long_tracks = [f"F{week}Mix{i}" for i in range(6)]
    excerpts = [f"B{week}Mix{i}" for i in range(6)]
    if late and week % 4 == 0:
        long_tracks[1] += "Alt"
    cuts = issue.table(
        "fullcuts", "Feed,Desk,Edit,TextTrack",
        *(f"1,{3 if festival and i >= 2 else 8},Full,{m},{long_tracks[i]}"
          for i, m in enumerate(markets)),
        cost=2, scope={"Feed": "Full"},
    )
    clips = issue.table(
        "briefcuts", "Feed,Desk,Edit,TextTrack",
        *(f"1,{2 if not festival and i >= 2 else 8},Brief,{m},{excerpts[i]}"
          for i, m in enumerate(markets)),
        cost=2, scope={"Feed": "Brief"}, firm=False,
    )
    special = f"Studio{week}"
    simulcast = f"Relay{week}"
    override = week % 5 == 2
    contracts = issue.table(
        "syndication", "Slot,TextTrack",
        f"{1 if override else 2},8,{issue.keys[0]},{special}",
        f"4,8,{issue.keys[13]},{simulcast}",
        f"1,4,{issue.keys[2]},Previous",
        cost=1, register="contracts",
    )
    channels = ("contracts",)
    answer: dict[str, Any] | None
    for i, (day, region, edit, area, current) in enumerate((
        (1, "Pier", "New", 0, "Old"),
        (3, "Pier", "Remix", 0, ""),
        (4, "Pier", "New", 1, "Old"),
        (6, "Pier", "Remix", 1, ""),
        (2, "Fen", "New", 2, "Short"),
        (5, "Fen", "Remix", 2, ""),
    )):
        answer = _expect(long_tracks[i], full, areas[area], cuts[i], channels=channels)
        if i == 0 and override:
            answer = _expect(special, full, contracts[0], channels=channels)
        elif festival and i >= 2 and day >= 3:
            answer = None
        issue.add(i, f"{day},Full,{region},{edit},{current}", answer)
    issue.add(6, "4,Full,Sound,New,", None)
    for i, (day, region, edit, area, current) in enumerate((
        (3, "Inlet", "New", 4, "Old"),
        (2, "Pier", "Remix", 0, ""),
        (4, "Pier", "New", 1, ""),
        (7, "Pier", "Remix", 1, "Short"),
        (2, "Fen", "New", 2, ""),
        (6, "Fen", "Remix", 2, "Old"),
    )):
        answer = _expect(excerpts[i], brief, areas[area], clips[i], channels=channels)
        if not festival and i >= 2:
            answer = None
        issue.add(7 + i, f"{day},Brief,{region},{edit},{current}", answer)
    issue.add(13, "4,Brief,Sound,New,", _expect(simulcast, brief, contracts[1], channels=channels))
    issue.add(14, "1,Badge,Pier,New,", _expect(ident, badge, marks[0]))
    issue.add(15, "5,Badge,Pier,Remix,Old", _expect(endcard, badge, marks[1]))
    issue.add(16, "7,Raw,Inlet,Remix,Old", _expect("", raw))
    return issue.finish()


def _labels(week: int, late: bool) -> dict[str, Any]:
    """Apply credit elections and loan terms to weekly gallery labels."""
    issue = _Issue(4202, "Panel,Start,Collection,Gallery,Byline", queries=3, budget=3)
    gift, folio, print_rule, house = issue.rules(
        "crediting",
        "From 1 until 8 for Collection=Gift, Byline is optional unless donors or loans.",
        "From 1 until 8 for Collection=Folio, Byline is optional unless loans.",
        "From 1 until 8 for Collection=Print, take Byline from publishers unless loans.",
        "From 1 until 8 for Collection=House, take Byline from imprints.",
    )
    opening = f"Press{week}"
    closing = f"Guild{week}" + ("West" if late and week % 2 == 0 else "East")
    imprints = issue.table(
        "imprints", "Collection,Byline", f"1,4,House,{opening}", f"4,8,House,{closing}",
    )

    key = issue.keys
    sponsor = f"Trust{week}"
    bequest = f"Fund{week}"
    partner = f"Circle{week}"
    # Two custodians keep separate parts of the same election register.
    first = issue.table(
        "gifts", "Panel,Byline",
        f"1,8,{key[0]},{sponsor}", f"1,3,{key[1]},", f"1,3,{key[2]},Earlier",
        f"1,8,{key[3]},Donated", register="donors", cost=1,
    )
    signed = week % 3 == 0 or late
    second = issue.table(
        "bequests", "Panel,Byline",
        f"1,{8 if signed else 5},{key[4]},{bequest}", f"6,8,{key[5]},{partner}",
        register="donors", cost=1,
    )
    visiting = f"Guest{week}"
    portfolio = f"Leaf{week}"
    loan = f"Archive{week}"
    exchange = week % 5 in (0, 1)
    loans = issue.table(
        "custody", "Panel,Byline",
        f"4,8,{key[3]},Borrowed", f"1,8,{key[6]},{visiting}",
        f"1,8,{key[7]},{portfolio}", f"1,2,{key[8]},Earlier", f"1,8,{key[9]},",
        f"6,8,{key[13]},{loan}", f"1,{8 if exchange else 5},{key[5]},Consortium",
        f"1,{8 if exchange else 5},{key[6]},Institute",
        register="loans", cost=1,
    )
    galleries = ("Vault", "Studio", "Court", "Loft")
    names = [f"Print{week}Room{i}" for i in range(4)]
    publishers = issue.table(
        "publishers", "Collection,Gallery,Byline",
        *(f"1,8,Print,{room},{names[i]}" for i, room in enumerate(galleries)),
        "1,3,Print,Annex,Last", cost=2, scope={"Collection": "Print"}, firm=False,
    )

    both = ("donors", "loans")
    custody = ("loans",)
    issue.add(0, "1,Gift,Vault,", _expect(sponsor, gift, first[0], channels=both))
    issue.add(1, "2,Gift,Studio,Old", _expect("", gift, first[1], channels=both))
    issue.add(2, "3,Gift,Loft,", _expect("", gift, channels=both))
    issue.add(3, "4,Gift,Court,Old", None)
    issue.add(4, "5,Gift,Vault,", (
        _expect(bequest, gift, second[0], channels=both)
        if signed else _expect("", gift, channels=both)
    ))
    issue.add(5, "6,Gift,Vault,", (
        None if exchange else _expect(partner, gift, second[1], channels=both)
    ))
    issue.add(6, "7,Gift,Studio,Old", (
        None if exchange else _expect(visiting, gift, loans[1], channels=both)
    ))
    issue.add(7, "1,Folio,Loft,", _expect(portfolio, folio, loans[2], channels=custody))
    issue.add(8, "2,Folio,Court,", _expect("", folio, channels=custody))
    issue.add(9, "3,Folio,Studio,Old", _expect("", folio, loans[4], channels=custody))
    issue.add(10, "4,Folio,Vault,", _expect("", folio, channels=custody))
    for i, (day, room) in enumerate(zip((5, 6, 7, 3), galleries, strict=True)):
        outcome = _expect(names[i], print_rule, publishers[i], channels=custody)
        if i == 2:
            outcome = _expect(loan, print_rule, loans[5], channels=custody)
        issue.add(11 + i, f"{day},Print,{room},Old", outcome)
    issue.add(15, "3,Print,Annex,", None)
    issue.add(16, "3,House,Vault,", _expect(opening, house, imprints[0]))
    issue.add(17, "4,House,Court,Old", _expect(closing, house, imprints[1]))
    return issue.finish()


def _backdrops(week: int, late: bool) -> dict[str, Any]:
    """Size scenic panels from venue surveys for a touring exhibition."""
    issue = _Issue(54283, "Panel,Day,Kind,Venue,Bay,TrimCM", queries=3, budget=4)
    banner, kiosk, stock = issue.rules(
        "trimming",
        "From 1 until 8 for Kind=Banner, calculate TrimCM in cm from frames.",
        "From 1 until 8 for Kind=Kiosk, calculate TrimCM in cm from rails.",
        "From 1 until 8 for Kind=Stock, take TrimCM from catalog.",
    )
    size = str(125 + week + (7 if late and week % 4 == 2 else 0))
    catalog = issue.table(
        "catalog", "Kind,TrimCM", "1,4,Stock,160", f"4,8,Stock,{size}",
    )
    brackets = issue.table(
        "mounts", "Bay,Bracket", "1,8,Wall,A", "1,8,Cove,B", "1,5,Loft,C",
        "5,8,Loft,D", cost=1, firm=False,
    )
    corrected = late and week % 6 == 3
    factor = 3 if corrected else 2
    checks = issue.table(
        "surveys", "instrument,lot,unit,factor,uncertainty,tolerance,places",
        "1,4,Tape,Blue,cm,1,0,1,0", f"4,8,Tape,Blue,cm,{factor},0,1,0",
        "1,8,Rule,Red,cm,0.5,0.1,0.2,0", "1,8,Tape,Red,cm,1,0.3,0.2,0",
        cost=2,
    )
    span = 50 + week
    frames = issue.table(
        "frames", "Kind,Venue,Bracket,instrument,lot,unit,raw,rate",
        f"1,8,Banner,Hall,A,Tape,Blue,cm,{span},2",
        f"1,8,Banner,Hall,B,Rule,Red,cm,{span + 30},2",
        f"1,8,Banner,Hall,C,Tape,Blue,cm,{span + 5},1",
        f"1,8,Banner,Hall,D,Tape,Blue,cm,{span + 8},1",
        f"1,8,Banner,Deck,A,Rule,Red,cm,{span + 32},2",
        "1,8,Banner,Deck,B,Tape,Red,cm,79,1",
        "1,8,Banner,Deck,C,Rule,Red,cm,119,1",
        "1,5,Banner,Deck,D,Tape,Blue,cm,98,1",
        cost=1, scope={"Kind": "Banner"},
    )
    # The fair's second circuit uses temporary kiosks with a shorter survey term.
    closes = 4 if week % 4 == 1 else 8
    rails = issue.table(
        "rails", "Kind,Venue,Bay,instrument,lot,unit,raw,rate",
        f"1,8,Kiosk,Hall,Wall,Rule,Red,cm,{span + 3},2",
        f"1,8,Kiosk,Hall,Cove,Tape,Blue,cm,{span + 4},1",
        f"1,{closes},Kiosk,Hall,Loft,Tape,Blue,cm,{span + 7},2",
        f"1,{closes},Kiosk,Deck,Wall,Rule,Red,cm,{span + 1},2",
        f"1,{closes},Kiosk,Deck,Cove,Tape,Blue,cm,{span + 2},1",
        "1,8,Kiosk,Deck,Loft,Tape,Blue,cm,44,2",
        "5,8,Kiosk,Deck,Loft,Tape,Blue,cm,42,2",
        cost=2, scope={"Kind": "Kiosk"},
    )

    for i, (record, width, mount, reading, check) in enumerate((
        ("1,Banner,Hall,Wall,100", 2 * span, 0, 0, 0),
        ("4,Banner,Hall,Wall,", 2 * span * factor, 0, 0, 1),
        ("2,Banner,Hall,Cove,", span + 30, 1, 1, 2),
        ("3,Banner,Hall,Loft,62", span + 5, 2, 2, 0),
        ("5,Banner,Hall,Loft,", (span + 8) * factor, 3, 3, 1),
        ("6,Banner,Deck,Wall,", span + 32, 0, 4, 2),
    )):
        size_record = _expect(str(width), banner, brackets[mount], frames[reading], checks[check])
        issue.add(i, record, size_record)
    issue.add(6, "7,Banner,Deck,Cove,79", None)  # Excess uncertainty
    issue.add(7, "3,Banner,Deck,Loft,", None)  # Would require rounding
    issue.add(8, "5,Banner,Deck,Loft,98", None)  # Expired survey
    for i, (record, width, reading, check) in enumerate((
        ("1,Kiosk,Hall,Wall,", span + 3, 0, 2),
        ("3,Kiosk,Hall,Cove,48", span + 4, 1, 0),
        ("5,Kiosk,Hall,Cove,", (span + 4) * factor, 1, 1),
        ("6,Kiosk,Hall,Loft,", 2 * (span + 7) * factor, 2, 1),
        ("4,Kiosk,Deck,Wall,60", span + 1, 3, 2),
        ("7,Kiosk,Deck,Cove,", (span + 2) * factor, 4, 1),
        ("2,Kiosk,Deck,Loft,", 88, 5, 0),
    )):
        answer = _expect(str(width), kiosk, rails[reading], checks[check])
        issue.add(9 + i, record, None if closes == 4 and reading in (2, 3, 4) else answer)
    issue.add(16, "5,Kiosk,Deck,Loft,88", None)
    issue.add(17, "2,Stock,Hall,Wall,160", _expect("160", stock, catalog[0]))
    issue.add(18, "4,Stock,Deck,Loft,", _expect(size, stock, catalog[1]))
    return issue.finish()


def _localization(week: int, late: bool) -> dict[str, Any]:
    """Join typography and editorial assignments for a translation studio."""
    issue = _Issue(9403, "Task,Day,Locale,Format,Turn,StyleKit", queries=4, budget=5)
    regular, rush, house, plain = issue.rules(
        "production",
        "From 1 until 8 for Turn=Regular, take StyleKit from artwork.",
        "From 1 until 8 for Turn=Rush, take StyleKit from quicksets.",
        "From 1 until 8 for Turn=House, take StyleKit from template.",
        "From 1 until 8 for Turn=Plain, leave StyleKit blank.",
    )
    internal = f"Studio{week}" + ("Rev" if late and week % 5 in (1, 2) else "Std")
    template = issue.table("template", "Turn,StyleKit", f"1,8,House,{internal}")
    scripts = issue.table(
        "scripts", "Locale,Script",
        "1,8,Aster,Tall", "1,8,Juno,Wide", "1,8,Rook,Tall", "1,5,Halo,Wide",
        "5,8,Halo,Tall", cost=1,
    )
    short = week % 8 in (0, 1, 2)
    stop = 4 if short else 8
    desks = issue.table(
        "assignments", "Turn,Locale,Desk",
        f"1,{stop},Regular,Aster,Amber", f"1,{stop},Regular,Juno,Birch",
        "1,8,Regular,Rook,Cedar", f"1,{stop},Regular,Halo,Delta",
        cost=1, scope={"Turn": "Regular"},
    )
    grids = issue.table(
        "grids", "Script,Format,Grid",
        "1,8,Tall,Card,TC", "1,8,Tall,Banner,TB", "1,8,Wide,Card,WC",
        "1,8,Wide,Banner,WB", cost=1,
    )
    pairs = (
        "Amber,TC", "Amber,TB", "Birch,WC", "Birch,WB", "Cedar,TC",
        "Cedar,TB", "Delta,WC", "Delta,WB", "Delta,TC", "Delta,TB",
    )
    kits = [f"Set{week}File{i}" for i in range(10)]
    if late and week % 7 == 0:
        kits[5] += "Rev"
    artwork = issue.table(
        "artwork", "Desk,Grid,StyleKit",
        *(f"1,8,{pair},{kits[i]}" for i, pair in enumerate(pairs)), cost=2,
    )
    fast = [f"Quick{week}Kit{i}" for i in range(5)]
    quicksets = issue.table(
        "quicksets", "Turn,Script,Format,StyleKit",
        f"1,3,Rush,Tall,Card,{fast[0]}", f"3,8,Rush,Tall,Card,{fast[1]}",
        f"1,8,Rush,Tall,Banner,{fast[2]}", f"1,8,Rush,Wide,Card,{fast[3]}",
        f"1,8,Rush,Wide,Banner,{fast[4]}", "4,8,Rush,Wide,Banner,Contested",
        cost=2, scope={"Turn": "Rush"}, firm=False,
    )

    for i, (record, script, desk, grid) in enumerate((
        ("2,Aster,Card,Regular,Old", 0, 0, 0),
        ("5,Aster,Banner,Regular,", 0, 0, 1),
        ("2,Juno,Card,Regular,", 1, 1, 2),
        ("7,Juno,Banner,Regular,Alt", 1, 1, 3),
        ("1,Rook,Card,Regular,", 2, 2, 0),
        ("4,Rook,Banner,Regular,Alt", 2, 2, 1),
        ("3,Halo,Card,Regular,", 3, 3, 2),
        ("4,Halo,Banner,Regular,", 3, 3, 3),
        ("5,Halo,Card,Regular,Old", 4, 3, 0),
        ("6,Halo,Banner,Regular,", 4, 3, 1),
    )):
        answer = _expect(kits[i], regular, scripts[script], desks[desk], grids[grid], artwork[i])
        issue.add(i, record, None if short and i in (1, 3, 7, 8, 9) else answer)
    for i, (record, script, choice) in enumerate((
        ("2,Aster,Card,Rush,Alt", 0, 0),
        ("3,Rook,Card,Rush,", 2, 1),
        ("1,Aster,Banner,Rush,", 0, 2),
        ("7,Halo,Banner,Rush,Old", 4, 2),
        ("3,Halo,Card,Rush,", 3, 3),
        ("5,Juno,Card,Rush,", 1, 3),
        ("1,Juno,Banner,Rush,Alt", 1, 4),
    )):
        issue.add(10 + i, record, _expect(fast[choice], rush, scripts[script], quicksets[choice]))
    issue.add(17, "4,Juno,Banner,Rush,Alt", None)
    issue.add(18, "5,Aster,Card,House,", _expect(internal, house, template[0]))
    issue.add(19, "7,Rook,Banner,Plain,", _expect("", plain))
    return issue.finish()


def businesses() -> list[dict[str, Any]]:
    """Return each business's 49 weekly deadlines and corresponding amendments."""
    return [
        {
            "name": name,
            "editions": [make(week, False) for week in range(1, 50)],
            "late": [make(week, True) for week in range(1, 50)],
        }
        for name, make in (
            ("CueHarbor", _broadcast),
            ("VelvetStacks", _labels),
            ("TasselCircuit", _backdrops),
            ("LinenGlyph", _localization),
        )
    ]
