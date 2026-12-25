"""Weekly synthetic dispatches with mixed evidence requirements."""

import json
import sys
from pathlib import Path
from typing import Any

if __package__:
    from .third import Export, finding
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from third import Export, finding


def _tea(week: int) -> dict[str, Any]:
    book = Export(11836 + week, "batch", "packed", "mass", "house,line,blend", 2, 2)
    keys = book.identifiers
    scale, packet, gift, empty = book.notice(
        "Packing",
        "From 1 until 11 for line=Loose and grade=Sale, calculate mass in g from Weighing.",
        "From 1 until 11 for line=Bag and grade=Sale, take mass from Portions.",
        "From 1 until 11 for line=Gift and grade=Sale, mass is optional unless requests.",
        "From 1 until 11 for house=Museum, leave mass blank.",
    )
    # A single desk issues the blend classifications for all three lines.
    green, black, _, _ = book.source(
        "Blends", "house,blend,grade",
        "1,11,Mill,Green,Sale", "1,11,Mill,Black,Sale",
        "1,6,Mill,Red,Sale", "5,11,Mill,Red,Trial",
        cost=1, scope={"house": "Mill"},
    )
    light, dark = book.source(
        "Weighing", "line,blend,instrument,lot,unit,raw,rate",
        "1,11,Loose,Green,BX,R,g,25,2", "1,11,Loose,Black,BX,R,g,10,3",
    )
    error = "0.12" if 12 <= week < 31 else "0.13"
    early, late = book.source(
        "Balance", "line,instrument,lot,unit,factor,uncertainty,tolerance,places",
        "1,3,Loose,BX,R,g,1.25,0.1,0.12,1",
        f"3,11,Loose,BX,R,g,1.25,{error},0.12,1",
        cost=1, scope={"line": "Loose"},
    )
    cutoff = 4 if 8 <= week < 25 or week >= 42 else 11
    single, double, pack = book.source(
        "Portions", "line,blend,mass", "1,5,Bag,Green,50",
        f"5,{max(cutoff, 6)},Bag,Green,75", f"1,{cutoff},Bag,Black,40",
        cost=1, scope={"line": "Bag"},
    )
    expiry = 2 + week % 9
    request, extra, erratum, no_gift = book.source(
        "Inserts", "batch,mass",
        f"1,{expiry},{keys[10]},25", f"1,{expiry},{keys[11]},40",
        f"1,{expiry},{keys[12]},75", f"1,11,{keys[13]},",
        cost=1, register="requests", firm=False,
    )

    book.record(0, 2, "50", "Mill,Loose,Green", finding("62.5", scale, green, light, early))
    for i, day, original, blend, value, grade, reading in (
        (1, 3, "", "Black", "37.5", black, dark),
        (2, 6, "62", "Green", "62.5", green, light),
        (3, 7, "37.5", "Black", "37.5", black, dark),
        (4, 8, "NA", "Green", "62.5", green, light),
    ):
        outcome = finding(value, scale, grade, reading, late) if error == "0.12" else None
        book.record(i, day, original, f"Mill,Loose,{blend}", outcome)
    book.record(5, 4, "", "Mill,Bag,Green", finding("50", packet, green, single))
    book.record(6, 6, "50", "Mill,Bag,Green",
                finding("75", packet, green, double) if cutoff > 6 else None)
    book.record(7, 8, "75", "Mill,Bag,Black",
                finding("40", packet, black, pack) if cutoff > 8 else None)
    book.record(8, 4, "NA", "Mill,Bag,Black",
                finding("40", packet, black, pack) if cutoff > 4 else None)
    book.record(9, 5, "", "Mill,Bag,Red", None)
    for i, day, original, value, witness in (
        (10, 3, "50", "25", request), (11, 6, "NA", "40", extra), (12, 8, "25", "75", erratum),
    ):
        expected = finding(value, gift, green, witness, channels=["requests"]) if day < expiry else None
        book.record(i, day, original, "Mill,Gift,Green", expected)
    book.record(13, 2, "75", "Mill,Gift,Black",
                finding("", gift, black, no_gift, channels=["requests"]))
    book.record(14, 1, "25", "Museum,Display,Green", finding("", empty))
    return book.finish()


def _bells(week: int) -> dict[str, Any]:
    book = Export(23108 + week, "casting", "tuned", "pitch", "plan,shape,octave", 3, 3)
    keys = book.identifiers
    mic, tune, donor, society, mute = book.notice(
        "Carillon",
        "From 1 until 11 for plan=Bench, calculate pitch in Hz from Soundings.",
        "From 1 until 11 for plan=Stock, take pitch from Scores.",
        "From 1 until 11 for plan=Donor, pitch is optional unless makers.",
        "From 1 until 11 for plan=Society, take pitch from Book unless clubs or makers.",
        "From 1 until 11 for plan=Silent, leave pitch blank unless clubs.",
    )
    low, high = book.source("Book", "octave,pitch", "1,11,Low,220", "1,11,High,440")
    tuning, _ = book.source(
        "Benchmarks", "instrument,lot,unit,factor,uncertainty,tolerance,places",
        "1,11,CF,C,Hz,1.01,0.001,0.001,1", "1,11,CF,D,Hz,1.01,0.002,0.001,1",
    )
    after = 3 <= week < 14 or 28 <= week < 46
    batch = "D" if after else "C"
    bass, top = book.source(
        "Soundings", "plan,octave,instrument,lot,unit,raw,rate",
        "1,11,Bench,Low,CF,C,Hz,110,2", f"1,11,Bench,High,CF,{batch},Hz,220,2",
        cost=1, scope={"plan": "Bench"}, firm=False,
    )
    cover = 10 if week < 20 or week >= 41 else 4
    square, round_low, round_high, _, _ = book.source(
        "Scores", "plan,shape,octave,pitch", "1,11,Stock,Box,Low,210",
        f"1,{cover},Stock,Round,Low,225", f"1,{cover},Stock,Round,High,450",
        "1,7,Stock,Box,High,420", "6,11,Stock,Box,High,425",
        cost=1, scope={"plan": "Stock"},
    )
    made = week < 6 or 18 <= week < 37
    date = 10 if made else 2
    tune_low, tune_high, _, _ = book.source(
        "Letters", "casting,pitch",
        f"1,{date},{keys[9]},225", f"1,{date},{keys[10]},445",
        f"1,11,{keys[13]},450", f"1,5,{keys[14]},455",
        cost=1, register="makers",
    )
    ratification = 1 + week % 6
    release, _, quiet = book.source(
        "Minutes", "casting,pitch", f"1,11,{keys[12]},",
        f"1,11,{keys[13]},440", f"{ratification},11,{keys[16]},210",
        cost=1, register="clubs",
    )
    book.record(0, 10, "220", "Bench,Round,Low", finding("222.2", mic, bass, tuning))
    for i, day, old, shape in ((1, 4, "", "Box"), (2, 8, "440", "Round"), (3, 6, "NA", "Round")):
        value = None if after else finding("444.4", mic, top, tuning)
        book.record(i, day, old, f"Bench,{shape},High", value)
    book.record(4, 3, "210", "Stock,Box,Low", finding("210", tune, square))
    book.record(5, 4, "", "Stock,Round,Low", finding("225", tune, round_low) if cover > 4 else None)
    book.record(6, 6, "440", "Stock,Round,High",
                finding("450", tune, round_high) if cover > 6 else None)
    book.record(7, 8, "NA", "Stock,Round,Low", finding("225", tune, round_low) if cover > 8 else None)
    book.record(8, 6, "420", "Stock,Box,High", None)
    book.record(9, 2, "220", "Donor,Box,Low",
                finding("225", donor, tune_low, channels=["makers"]) if made else None)
    book.record(10, 7, "440", "Donor,Round,High",
                finding("445", donor, tune_high, channels=["makers"]) if made else None)
    book.record(11, 7, "", "Donor,Box,Low", finding("", donor, channels=["makers"]))
    both = ["clubs", "makers"]
    book.record(12, 1, "220", "Society,Round,Low", finding("", society, release, channels=both))
    book.record(13, 1, "450", "Society,Box,High", None)
    book.record(14, 5, "", "Society,Round,High", finding("440", society, high, channels=both))
    book.record(15, 2, "", "Society,Box,Low", finding("220", society, low, channels=both))
    resolution = (finding("210", mute, quiet, channels=["clubs"]) if ratification <= 2
                  else finding("", mute, channels=["clubs"]))
    book.record(16, 2, "", "Silent,Box,Low", resolution)
    book.record(17, 7, "440", "Silent,Round,High", finding("", mute, channels=["clubs"]))
    return book.finish()


def _orchard(week: int) -> dict[str, Any]:
    queries = 4 if week % 4 in (1, 3) else 5
    book = Export(6709 + week, "crate", "sealed", "net", "estate,route,bay,pack,crop", queries, 5)
    keys = book.identifiers
    weigh, dry, whole, basket, sample, close = book.notice(
        "Consignment",
        "From 1 until 11 for pack=Bulk and term=Live, calculate net in kg from Gross.",
        "From 1 until 11 for pack=Dry and term=Live, calculate net in kg from Trays.",
        "From 1 until 11 for pack=Box and term=Live, take net from Cases.",
        "From 1 until 11 for pack=Pan and term=Live, take net from Punnets.",
        "From 1 until 11 for pack=Trial and term=Live, net is optional unless tasters.",
        "From 1 until 11 for estate=Acre and term=Closed, leave net blank.",
    )
    switch = 3 + week % 7
    pool, live, over = book.source(
        "Transfers", "estate,route,term", "1,11,Acre,Pool,Live",
        f"1,{switch},Acre,Hill,Live", f"{switch},11,Acre,Hill,Closed",
        cost=1, scope={"estate": "Acre"},
    )
    fields = "pack,instrument,lot,unit,raw,rate"
    (bulk,) = book.source("Gross", fields, "1,11,Bulk,R,T,kg,5,1")
    (dried,) = book.source("Trays", fields, "1,11,Dry,Y,S,kg,1,1")
    gauge = "bay,instrument,lot,unit,factor,uncertainty,tolerance,places"
    stable = week < 19 or week >= 34
    first, second = ("0.1", "0.11") if stable else ("0.11", "0.1")
    grove, shed = book.source(
        "Grove", gauge,
        f"1,11,Oak,R,T,kg,1.15,{first},0.1,2", "1,11,Oak,Y,S,kg,1.25,0.1,0.1,2",
        scope={"bay": "Oak"}, cost=1,
    )
    dock, rack = book.source(
        "Harbour", gauge,
        f"1,11,Ash,R,T,kg,1.25,{second},0.1,2", "1,11,Ash,Y,S,kg,1.15,0.1,0.1,2",
        scope={"bay": "Ash"}, cost=1,
    )
    final_day = 3 if 7 <= week < 36 else 11
    pear, plum = book.source(
        "Cases", "pack,crop,net", f"1,{final_day},Box,Pear,6", "1,11,Box,Plum,5",
        scope={"pack": "Box"}, cost=1,
    )
    start = 8 if 23 <= week < 47 else 1
    punnet, tray = book.source(
        "Punnets", "pack,crop,net", f"{start},11,Pan,Pear,1", "1,11,Pan,Plum,2",
        scope={"pack": "Pan"}, cost=1, firm=False,
    )
    send, cancel, _ = book.source(
        "Sample", "crate,net", f"1,11,{keys[12]},0.5", f"1,11,{keys[13]},",
        f"1,4,{keys[14]},0.25", cost=1, register="tasters",
    )
    book.record(0, 5, "", "Acre,Pool,Oak,Bulk,Pear",
                finding("5.75", weigh, pool, bulk, grove) if stable else None)
    book.record(1, 6, "6", "Acre,Pool,Oak,Bulk,Plum",
                finding("5.75", weigh, pool, bulk, grove) if stable else None)
    book.record(2, 3, "1.15", "Acre,Pool,Oak,Dry,Pear", finding("1.25", dry, pool, dried, shed))
    book.record(3, 7, "5.75", "Acre,Pool,Ash,Bulk,Plum",
                None if stable else finding("6.25", weigh, pool, bulk, dock))
    book.record(4, 9, "", "Acre,Pool,Ash,Bulk,Pear",
                None if stable else finding("6.25", weigh, pool, bulk, dock))
    book.record(5, 10, "NA", "Acre,Pool,Ash,Dry,Plum", finding("1.15", dry, pool, dried, rack))
    book.record(6, 3, "5", "Acre,Pool,Sky,Box,Pear",
                finding("6", whole, pool, pear) if final_day > 3 else None)
    book.record(7, 7, "", "Acre,Pool,Sky,Box,Pear",
                finding("6", whole, pool, pear) if final_day > 7 else None)
    book.record(8, 5, "5", "Acre,Hill,Sky,Box,Plum",
                finding("5", whole, live, plum) if switch > 5 else finding("", close, over))
    book.record(9, 2, "2", "Acre,Pool,Sky,Pan,Pear",
                finding("1", basket, pool, punnet) if start <= 2 else None)
    book.record(10, 7, "", "Acre,Pool,Sky,Pan,Pear",
                finding("1", basket, pool, punnet) if start <= 7 else None)
    book.record(11, 2, "1", "Acre,Pool,Sky,Pan,Plum", finding("2", basket, pool, tray))
    book.record(12, 1, "", "Acre,Pool,Sky,Trial,Plum",
                finding("0.5", sample, pool, send, channels=["tasters"]))
    book.record(13, 2, "1", "Acre,Pool,Sky,Trial,Pear",
                finding("", sample, pool, cancel, channels=["tasters"]))
    book.record(14, 4, "0.25", "Acre,Pool,Sky,Trial,Pear", None)
    book.record(15, 8, "1", "Acre,Hill,Sky,Trial,Pear", None if switch > 8 else finding("", close, over))
    return book.finish()


def _cinema(week: int) -> dict[str, Any]:
    book = Export(78531 + week, "clip", "screened", "duration", "reel,cut,room", 3, 4)
    keys = book.identifiers
    clock, feature, sponsor, trailer, short, card, _ = book.notice(
        "Programme",
        "From 1 until 11 for reel=Restored, calculate duration in s from Scans.",
        "From 1 until 11 for reel=Feature, take duration from Times.",
        "From 1 until 11 for reel=Sponsor, duration is optional unless clients.",
        "From 1 until 11 for reel=Trailer, take duration from Library unless clients.",
        "From 1 until 11 for reel=Short, take duration from Library unless editors.",
        "From 1 until 11 for reel=Card, leave duration blank unless editors.",
        "From 1 until 11 for reel=Test, duration is optional unless projectionists.",
    )
    local, export = book.source("Library", "cut,duration", "1,11,Local,30", "1,11,World,45")
    long, brief = book.source(
        "Scans", "reel,cut,instrument,lot,unit,raw,rate",
        "1,11,Restored,World,XX,R,s,33,1", "1,11,Restored,Local,XX,R,s,21,1",
    )
    places = 1 if 24 <= week < 44 else 2
    sync, shifted = book.source(
        "Projectors", "reel,instrument,lot,unit,factor,uncertainty,tolerance,places",
        "1,4,Restored,XX,R,s,1.25,0.01,0.02,2",
        f"4,11,Restored,XX,R,s,1.25,0.01,0.02,{places}",
        scope={"reel": "Restored"}, cost=2,
    )
    move = 3 + week % 7
    complete = 5 <= week < 20 or 32 <= week < 40
    wide, narrow, remake = book.source(
        "Times", "reel,cut,room,duration",
        f"1,{11 if complete else 3},Feature,World,Hill,4800",
        f"1,{move},Feature,Local,Bay,5100", f"{move},11,Feature,Local,Bay,5400",
        scope={"reel": "Feature"}, cost=2,
    )
    end = 10 if 15 <= week < 38 else 2
    cutdown, rush = book.source(
        "Agents", "clip,duration", f"1,{end},{keys[8]},10", f"1,{end},{keys[9]},25",
        cost=1, register="clients",
    )
    note, _, change = book.source(
        "Sponsors", "clip,duration", f"1,11,{keys[10]},15", f"1,4,{keys[11]},45",
        f"1,11,{keys[12]},60",
        cost=1, register="clients", firm=False,
    )
    busy = week < 11 or week >= 28
    start = 1 if busy else 10
    splice, _, update, hold = book.source(
        "Splices", "clip,duration", f"1,11,{keys[13]},50", f"{start},11,{keys[13]},35",
        f"1,11,{keys[14]},", f"1,11,{keys[16]},5",
        cost=1, register="editors",
    )
    book.record(0, 2, "", "Restored,World,Hill", finding("41.25", clock, long, sync))
    for i, day, old, cut, value, frame in (
        (1, 4, "26.3", "Local", "26.25", brief),
        (2, 7, "41", "World", "41.25", long),
        (3, 9, "", "Local", "26.25", brief),
    ):
        truth = finding(value, clock, frame, shifted) if places == 2 else None
        book.record(i, day, old, f"Restored,{cut},Bay", truth)
    book.record(4, 3, "5100", "Feature,World,Hill", finding("4800", feature, wide) if complete else None)
    book.record(5, 6, "", "Feature,World,Hill", finding("4800", feature, wide) if complete else None)
    for i, day in ((6, 5), (7, 8)):
        proof = finding("5100", feature, narrow) if day < move else finding("5400", feature, remake)
        book.record(i, day, "5100", "Feature,Local,Bay", proof)
    for i, day, value, entry in ((8, 2, "10", cutdown), (9, 7, "25", rush)):
        answer = finding(value, sponsor, entry, channels=["clients"]) if day < end else None
        book.record(i, day, "30", "Sponsor,Local,Bay", answer)
    book.record(10, 7, "", "Sponsor,World,Hill", finding("15", sponsor, note, channels=["clients"]))
    book.record(11, 4, "", "Trailer,Local,Hill", finding("30", trailer, local, channels=["clients"]))
    book.record(12, 6, "45", "Trailer,World,Hill", finding("60", trailer, change, channels=["clients"]))
    book.record(13, 8, "", "Short,World,Hill",
                None if busy else finding("50", short, splice, channels=["editors"]))
    book.record(14, 9, "30", "Short,Local,Bay", finding("", short, update, channels=["editors"]))
    book.record(15, 2, "", "Short,World,Hill", finding("45", short, export, channels=["editors"]))
    book.record(16, 3, "", "Card,Local,Hill", finding("5", card, hold, channels=["editors"]))
    book.record(17, 1, "NA", "Test,Local,Hill", None)
    return book.finish()


def businesses() -> list[dict[str, Any]]:
    """Return the chronological order of each business's weekly issues."""
    return [
        {"name": name, "editions": [issue(week) for week in range(49)]}
        for name, issue in (
            ("TeaMerchants", _tea),
            ("BellFoundry", _bells),
            ("OrchardCooperative", _orchard),
            ("HillsideCinema", _cinema),
        )
    ]


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(businesses(), indent=2) + "\n", encoding="utf-8")
