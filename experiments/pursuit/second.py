import json
import sys
from pathlib import Path
from random import Random


def _csv(header, rows):
    return header + "\n" + "".join(",".join(map(str, row)) + "\n" for row in rows)


def _history(fields, *rows):
    return _csv("from,until," + fields, rows)


def _decisions(register, fields, *rows):
    return f"Decisions for {register}\n" + _history(fields, *rows)


def _page(name, text, cost, **scope):
    return {"name": name, "text": text, "cost": cost, "scope": scope}


def _proof(value, *support, channels=()):
    return {"value": value, "support": support, "channels": channels}


def _export(header, rows, visible, pages, registers, queries, budget, uncertain):
    rng = Random(header + uncertain)
    rng.shuffle(rows)
    rng.shuffle(pages)
    fields = header.split(",")
    return {
        "csv": _csv(header, (row[:-1] for row in rows)),
        "key": fields[0],
        "day": fields[1],
        "column": fields[-1],
        "visible": visible,
        "pages": [dict(p, firm=p["name"] != uncertain) for p in pages],
        "registers": registers,
        "queries": queries,
        "budget": budget,
        "truth": {row[0]: row[-1] for row in rows},
    }


def _print_exchange(i):
    t = (12, 17, 23, 27)[i]
    lane = ("Q7", "M8", "H5", "N1")[i]
    visible = {
        "terms": (
            "From 1 until 60 for hall=North, take lane from docks unless reroutes.\n"
            "From 1 until 60 for hall=Garden, take lane from express unless concessions.\n"
            "From 1 until 60 for hall=Arch, take lane from arcade.\n"
            "From 1 until 60 for hall=Loft, leave lane blank.\n"
        ),
        "badges": _history(
            "booth,press",
            (1, t, "Kite", "Yew"),
            (t, 60, "Kite", "Oar"),
            (1, 60, "Tern", "Oar"),
            (1, 60, "Gull", "Elm"),
            (t, 60, "Gull", "Elm"),
        ),
        "clubs": _history(
            "hall,press,guild",
            (1, 60, "North", "Yew", "Silk"),
            (1, t + 1, "North", "Oar", "Slate"),
            (t + 1, 60, "North", "Oar", "Stone"),
            (1, 60, "Garden", "Oar", "Silk"),
            (1, 60, "Garden", "Yew", "Sand"),
            (1, 60, "North", "Elm", "Slate"),
        ),
        "wrapping": _history(
            "parcel,sleeve",
            (1, 60, "Beam", "Tube"),
            (1, 60, "Web", "Box"),
        ),
    }
    docks = _history(
        "hall,guild,sleeve,lane",
        (1, 60, "North", "Silk", "Tube", "G3"),
        (1, 60, "North", "Slate", "Tube", "P3"),
        (1, 60, "North", "Stone", "Tube", "D4"),
        (1, 60, "North", "Stone", "Box", lane),
        (1, 60, "North", "Silk", "Box", "S7"),
    )
    express = _history(
        "hall,guild,sleeve,lane",
        (1, 60, "Garden", "Silk", "Tube", "E2"),
        (1, 60, "Garden", "Sand", "Tube", "A8"),
        (1, 60, "Garden", "Silk", "Box", "T7"),
    )
    arcade = _history(
        "hall,parcel,lane",
        (1, t, "Arch", "Beam", "G9"),
        (t, 60, "Arch", "Beam", "W2"),
        (1, 60, "Arch", "Web", "B1"),
    )
    van = _decisions(
        "reroutes", "claim,lane", (t, t + 2, "U41", "F6"), (1, t, "P69", "W2")
    )
    kiosk = _decisions(
        "concessions", "claim,lane", (t, 60, "A27", ""), (1, t, "D32", "A8")
    )
    pages = [
        _page("docks", docks, 2, hall="North"),
        _page("express", express, 1, hall="Garden"),
        _page("arcade", arcade, 1, hall="Arch"),
        _page("van", van, 1),
        _page("kiosk", kiosk, 1),
    ]
    registers = {"reroutes": ["van"], "concessions": ["kiosk"]}

    def north(value, badge, club, wrap, dock):
        return _proof(
            value,
            ("terms", 1),
            ("badges", badge),
            ("clubs", club),
            ("wrapping", wrap),
            ("docks", dock),
            channels=("reroutes",),
        )

    def garden(value, badge, club, wrap, gate):
        return _proof(
            value,
            ("terms", 2),
            ("badges", badge),
            ("clubs", club),
            ("wrapping", wrap),
            ("express", gate),
            channels=("concessions",),
        )

    def arch(value, gate):
        return _proof(value, ("terms", 3), ("arcade", gate))

    redirect = _proof("F6", ("terms", 1), ("van", 2), channels=("reroutes",))
    waive = _proof("", ("terms", 2), ("kiosk", 2), channels=("concessions",))
    rows = [
        ("U41", t, "North", "Kite", "Beam", "P3", redirect),
        ("P69", t, "North", "Kite", "Beam", "W2", north("P3", 3, 3, 2, 3)),
        ("A27", t, "Garden", "Kite", "Beam", "E2", waive),
        ("D32", t, "Garden", "Kite", "Beam", "A8", garden("E2", 3, 5, 2, 2)),
        ("W15", t - 1, "Arch", "Gull", "Beam", "G9", arch("G9", 2)),
        ("P52", t + 1, "North", "Gull", "Beam", "P3", None),
        ("L46", t + 1, "Garden", "Tern", "Reed", "T7", None),
        ("K86", t, "Loft", "Kite", "Web", "NA", _proof("", ("terms", 4))),
    ]
    rows += [
        ("P48", t + 1, "North", "Kite", "Web", "", north(lane, 3, 4, 3, 5)),
        ("W73", t - 1, "North", "Kite", "Beam", "D4", north("G3", 2, 2, 2, 2)),
        ("F17", t + 1, "North", "Tern", "Beam", "P3", north("D4", 4, 4, 2, 4)),
        ("S92", t - 1, "North", "Kite", "Web", "S7", north("S7", 2, 2, 3, 6)),
    ][:(1, 4, 3, 2)[i]]
    rows += [
        ("R45", t - 1, "Garden", "Kite", "Beam", "", garden("A8", 2, 6, 2, 3)),
        ("N66", t + 1, "Garden", "Tern", "Web", "E2", garden("T7", 4, 5, 3, 4)),
        ("Y33", t + 2, "Garden", "Kite", "Web", "", garden("T7", 3, 5, 3, 4)),
        ("H91", t - 1, "Garden", "Tern", "Beam", "E2", garden("E2", 4, 5, 2, 2)),
    ][:(4, 2, 1, 3)[i]]
    rows += [
        ("M84", t, "Arch", "Tern", "Beam", "G9", arch("W2", 3)),
        ("U55", t + 2, "Arch", "Kite", "Web", "", arch("B1", 4)),
        ("H26", t - 1, "Arch", "Kite", "Beam", "NA", arch("G9", 2)),
        ("J85", t + 1, "Arch", "Tern", "Beam", "", arch("W2", 3)),
    ][:(2, 1, 4, 3)[i]]
    return _export(
        "claim,trade_day,hall,booth,parcel,lane",
        rows,
        visible,
        pages,
        registers,
        (3, 4, 3, 4)[i],
        (4, 5, 4, 4)[i],
        ("kiosk", "docks", "arcade", "van")[i],
    )


def _instrument_hire(i):
    t = (13, 22, 28, 33)[i]
    locker = ("V9", "D5", "D3", "V7")[i]
    visible = {
        "hireterms": (
            "From 1 until 60 for contract=Hire and tier=Studio, locker is optional "
            "unless choices or manager.\n"
            "From 1 until 60 for contract=Hire and tier=Tour, take locker from trailer "
            "unless manager.\n"
            "From 1 until 60 for contract=Visitor, leave locker blank unless choices.\n"
            "From 1 until 60 for contract=Lesson, locker is optional unless tutors.\n"
            "From 1 until 60 for contract=Swap, locker is optional unless exchange.\n"
        ),
        "trailer": _history(
            "contract,model,locker",
            (1, 60, "Hire", "Oboe", "B3"),
            (1, t, "Hire", "Harp", "H4"),
            (t, 60, "Hire", "Harp", locker),
        ),
    }
    catalogue = _history(
        "contract,model,tier",
        (1, t, "Hire", "Oboe", "Studio"),
        (t, 60, "Hire", "Oboe", "Tour"),
        (1, 60, "Hire", "Cello", "Studio"),
        (1, 60, "Hire", "Harp", "Tour"),
    )
    desk = _decisions(
        "choices",
        "rental,locker",
        (1, 60, "G37", "K9"),
        (1, 60, "H88", "S2"),
        (t, 60, "E86", "A4"),
    )
    post = _decisions(
        "choices",
        "rental,locker",
        (t, 60, "B28", "D2"),
        (1, 60, "N79", ""),
        (1, t, "L19", "Z8"),
    )
    stewards = _decisions(
        "manager",
        "rental,locker",
        (t, 60, "E86", "N5"),
        (1, t, "X12", ""),
        (t, 60, "T76", "H8"),
    )
    pages = [
        _page("catalogue", catalogue, 1, contract="Hire"),
        _page("desk", desk, 1),
        _page("post", post, 1),
        _page("stewards", stewards, 1),
    ]
    registers = {"choices": ["desk", "post"], "manager": ["stewards"], "tutors": []}

    def studio(value, model, *extra):
        return _proof(
            value,
            ("hireterms", 1),
            ("catalogue", model),
            *extra,
            channels=("choices", "manager"),
        )

    def tour(value, model, source):
        return _proof(
            value, ("hireterms", 2), ("catalogue", model), source, channels=("manager",)
        )

    def visitor(value, *extra):
        return _proof(value, ("hireterms", 3), *extra, channels=("choices",))

    g_day = t - 1 if i in (0, 3) else t
    g_truth = studio("K9", 2, ("desk", 2)) if g_day < t else tour("B3", 3, ("trailer", 2))
    lesson = _proof("", ("hireterms", 4), channels=("tutors",))
    rows = [
        ("G37", g_day, "Hire", "Oboe", "K9", g_truth),
        ("X12", t - 1, "Hire", "Cello", "G1", studio("", 4, ("stewards", 3))),
        ("E86", t, "Hire", "Cello", "A4", None),
        ("B28", t + 1, "Visitor", "Cello", "", visitor("D2", ("post", 2))),
        ("H88", t, "Visitor", "Oboe", "B3", visitor("S2", ("desk", 3))),
        ("Z59", t, "Lesson", "Harp", "", lesson),
        ("G55", t, "Lesson", "Harp", "NA", None),
        ("H51", t, "Swap", "Harp", "", None),
        ("Y11", t + 1, "Hire", "Cello", "H4", None),
        ("E22", t - 1, "Hire", "Oboe", "", studio("", 2)),
        ("N79", t, "Hire", "Cello", "H8", studio("", 4, ("post", 3))),
        ("T76", t + 2, "Hire", "Harp", locker, tour("H8", 5, ("stewards", 4))),
    ]
    rows += [
        ("L19", t, "Visitor", "Harp", "Z8", visitor("")),
        ("C37", t + 1, "Visitor", "Oboe", "K9", visitor("")),
        ("S14", t, "Visitor", "Cello", "", visitor("")),
        ("W27", t - 2, "Visitor", "Harp", "H4", visitor("")),
    ][:(1, 4, 2, 3)[i]]
    rows += [
        ("W41", t, "Hire", "Harp", "H4", tour(locker, 5, ("trailer", 4))),
        ("L91", t - 1, "Hire", "Harp", "", tour("H4", 5, ("trailer", 3))),
        ("Y23", t + 1, "Hire", "Oboe", "", tour("B3", 3, ("trailer", 2))),
        ("V53", t + 2, "Hire", "Harp", locker, tour(locker, 5, ("trailer", 4))),
    ][:(3, 1, 4, 2)[i]]
    return _export(
        "rental,start_day,contract,model,locker",
        rows,
        visible,
        pages,
        registers,
        (4, 3, 3, 4)[i],
        (4, 3, 3, 4)[i],
        ("catalogue", "post", "stewards", "desk")[i],
    )


def _dye_charge(i):
    t = (9, 16, 25, 34)[i]
    factor, sea, sail = (
        ("0.8", "3.84", "1.92"),
        ("1.2", "5.76", "2.88"),
        ("0.9", "4.32", "2.16"),
        ("1.1", "5.28", "2.64"),
    )[i]
    visible = {
        "dosing": (
            "From 1 until 60 for line=Warp, calculate charge in g from beam.\n"
            "From 1 until 60 for line=Weft, calculate charge in g from cone.\n"
            "From 1 until 60 for line=Skein, calculate charge in g from sample.\n"
            "From 1 until 60 for line=Idle, leave charge blank.\n"
        ),
        "colours": _history(
            "pattern,shade",
            (1, t, "Flax", "Ochre"),
            (t, 60, "Flax", "Slate"),
            (1, 60, "Lace", "Ochre"),
            (1, 60, "Twill", "Slate"),
            (1, 60, "Bird", "Rose"),
            (1, 60, "Sea", "Teal"),
            (1, 60, "Sail", "Cream"),
        ),
        "sample": _history(
            "line,pattern,instrument,lot,unit,raw,rate",
            (1, 60, "Skein", "Sea", "PT8", "F1", "g", "4", "1.2"),
            (1, 60, "Skein", "Sail", "PT8", "F1", "g", "2", "1.2"),
        ),
    }
    beam = _history(
        "line,shade,instrument,lot,unit,raw,rate",
        (1, 60, "Warp", "Ochre", "PT8", "F1", "g", "2.5", "1.2"),
        (1, 60, "Warp", "Slate", "PT8", "F2", "g", "4.5", "0.5"),
        (1, 60, "Warp", "Rose", "PT8", "F3", "g", "10", "0.25"),
        (1, 60, "Warp", "Teal", "PT8", "F1", "kg", "0.5", "1.2"),
        (1, 60, "Warp", "Cream", "PT8", "F1", "g", "0.25", "1.2"),
    )
    stone = _history(
        "line,instrument,lot,unit,factor,uncertainty,tolerance,places",
        (1, t, "Warp", "PT8", "F1", "g", "1.25", "0.02", "0.02", 2),
        (t, 60, "Warp", "PT8", "F1", "g", "2.05", "0.01", "0.02", 2),
        (1, 60, "Warp", "PT8", "F2", "g", "2.2", "0.01", "0.02", 2),
        (1, 60, "Warp", "TP8", "F3", "g", "1.2", "0.01", "0.02", 2),
        (1, 60, "Warp", "PT8", "F3", "kg", "1.2", "0.01", "0.02", 2),
    )
    cone = _history(
        "line,pattern,instrument,lot,unit,raw,rate",
        (1, 60, "Weft", "Flax", "ZX4", "G3", "g", "1.5", "3"),
        (1, 60, "Weft", "Bird", "ZX4", "G4", "g", "2", "0.5"),
        (1, 60, "Weft", "Lace", "ZX4", "G5", "g", "9", "0.125"),
        (1, 60, "Weft", "Twill", "ZX4", "G4", "g", "3", "1"),
        (1, 60, "Weft", "Sea", "ZX4", "G4", "g", "4", "1"),
        (t, 60, "Weft", "Sea", "ZX4", "G5", "g", "4", "1"),
    )
    glass = _history(
        "line,instrument,lot,unit,factor,uncertainty,tolerance,places",
        (1, t, "Weft", "ZX4", "G3", "g", "1.1", "0.03", "0.02", 2),
        (t, 60, "Weft", "ZX4", "G3", "g", "1.1", "0.02", "0.02", 2),
        (1, 60, "Weft", "ZX4", "G4", "g", "0.625", "0.005", "0.01", 3),
        (1, 60, "Weft", "ZX4", "G5", "g", "8", "0", "0.01", 0),
    )
    metal = _history(
        "line,instrument,lot,unit,factor,uncertainty,tolerance,places",
        (1, 60, "Skein", "PT8", "F1", "g", factor, "0.015", "0.02", 2),
    )
    pages = [
        _page("beam", beam, 1, line="Warp"),
        _page("stone", stone, 2, line="Warp"),
        _page("cone", cone, 1, line="Weft"),
        _page("glass", glass, 1, line="Weft"),
        _page("metal", metal, 1, line="Skein"),
    ]

    def warp(value, shade, instrument, calibration):
        return _proof(
            value,
            ("dosing", 1),
            ("colours", shade),
            ("beam", instrument),
            ("stone", calibration),
        )

    def weft(value, instrument, calibration):
        return _proof(value, ("dosing", 2), ("cone", instrument), ("glass", calibration))

    def skein(value, instrument):
        return _proof(value, ("dosing", 3), ("sample", instrument), ("metal", 2))

    rows = [
        ("RX2", t - 1, "Warp", "Flax", "6.15", warp("3.75", 2, 2, 2)),
        ("GP5", t, "Warp", "Flax", "3.75", warp("4.95", 3, 3, 4)),
        ("YM7", t, "Warp", "Bird", "3", None),
        ("TS1", t + 1, "Warp", "Sea", "1.23", None),
        ("BD2", t - 1, "Warp", "Sail", "0.38", None),
        ("BM5", t - 1, "Weft", "Flax", "4.95", None),
        ("WG5", t, "Weft", "Flax", "", weft("4.95", 2, 3)),
        ("PE3", t + 2, "Weft", "Sea", "32", None),
        ("NS6", t, "Weft", "Bird", "0.625", weft("0.625", 3, 4)),
        ("KU6", t, "Skein", "Sea", "4.8", skein(sea, 2)),
        ("AU4", t, "Idle", "Sea", "", _proof("", ("dosing", 4))),
    ]
    rows += [
        ("JB6", t, "Warp", "Lace", "3.75", warp("6.15", 4, 2, 3)),
        ("FU3", t - 2, "Warp", "Twill", "", warp("4.95", 5, 3, 4)),
        ("EX8", t + 2, "Warp", "Lace", "6.15", warp("6.15", 4, 2, 3)),
    ][:(3, 1, 2, 1)[i]]
    rows += [
        ("LE8", t - 1, "Weft", "Lace", "1.125", weft("9", 4, 5)),
        ("TF9", t + 3, "Weft", "Twill", "", weft("1.875", 5, 4)),
        ("YB1", t - 2, "Weft", "Bird", "0.63", weft("0.625", 3, 4)),
    ][:(1, 3, 1, 2)[i]]
    rows += [
        ("VK2", t + 1, "Skein", "Sail", "NA", skein(sail, 3)),
        ("AP6", t - 2, "Skein", "Sea", sea, skein(sea, 2)),
        ("KJ3", t - 1, "Skein", "Sail", "", skein(sail, 3)),
    ][:(1, 2, 3, 1)[i]]
    return _export(
        "slip,bath_day,line,pattern,charge",
        rows,
        visible,
        pages,
        {},
        (3, 3, 3, 4)[i],
        (4, 3, 4, 5)[i],
        ("metal", "beam", "glass", "stone")[i],
    )


def _relay_rights(i):
    t = (8, 14, 24, 31)[i]
    partner = ("Birch", "Dove", "Falcon", "Gold")[i]
    visible = {
        "rights": (
            "From 1 until 60 for audio=Dub and reach=Relay, take payee from pools "
            "unless notices or appeals.\n"
            "From 1 until 60 for audio=Dub and reach=Town, take payee from localcast "
            "unless notices.\n"
            "From 1 until 60 for audio=Live and reach=Relay, take payee from networkcast "
            "unless appeals.\n"
            "From 1 until 60 for audio=Live and reach=Town, take payee from house.\n"
        ),
        "localcast": _history(
            "audio,reach,studio,payee",
            (1, 60, "Dub", "Town", "Yarrow", "Pearl"),
            (1, 60, "Dub", "Town", "Clover", "Keen"),
        ),
        "networkcast": _history(
            "audio,reach,network,payee",
            (1, 60, "Live", "Relay", "Side", "Ivy"),
            (1, 60, "Live", "Relay", "Rain", "Ruby"),
        ),
        "house": _history(
            "audio,reach,cast,payee",
            (1, 60, "Live", "Town", "Tree", "NA"),
            (1, 60, "Live", "Town", "Moon", "Finch"),
        ),
    }
    dubbing = _history(
        "audio,cast,studio",
        (1, t, "Dub", "Tree", "Yarrow"),
        (t, 60, "Dub", "Tree", "Clover"),
        (1, 60, "Dub", "Moon", "Clover"),
        (1, 60, "Dub", "Fern", "Yarrow"),
    )
    distribution = _history(
        "reach,market,network",
        (1, t + 1, "Relay", "Port", "Side"),
        (t + 1, 60, "Relay", "Port", "Rain"),
        (1, 60, "Relay", "City", "Rain"),
        (1, t, "Relay", "Wood", "Side"),
        (t + 1, 60, "Relay", "Wood", "Rain"),
    )
    pools = _history(
        "audio,reach,studio,network,payee",
        (1, 60, "Dub", "Relay", "Yarrow", "Side", "Aster"),
        (1, 60, "Dub", "Relay", "Clover", "Side", "Fable"),
        (1, 60, "Dub", "Relay", "Clover", "Rain", "Orchid"),
        (1, 60, "Dub", "Relay", "Yarrow", "Rain", partner),
    )
    counter = _decisions(
        "notices",
        "cue,payee",
        (1, 60, "D92", "Silver"),
        (t, 60, "D80", "Pine"),
        (1, 60, "R42", "Glass"),
        (1, t, "Y98", "Pearl"),
    )
    wire = _decisions(
        "appeals",
        "cue,payee",
        (1, 60, "L56", ""),
        (t, 60, "R42", "Pollen"),
        (1, t, "B48", "Fern"),
    )
    pages = [
        _page("dubbing", dubbing, 1, audio="Dub"),
        _page("distribution", distribution, 1, reach="Relay"),
        _page("pools", pools, 1, audio="Dub", reach="Relay"),
        _page("counter", counter, 1),
        _page("wire", wire, 1),
    ]
    registers = {"notices": ["counter"], "appeals": ["wire"]}

    def pooled(value, studio, network, pool):
        return _proof(
            value,
            ("rights", 1),
            ("dubbing", studio),
            ("distribution", network),
            ("pools", pool),
            channels=("notices", "appeals"),
        )

    def local(value, studio, cast):
        return _proof(
            value,
            ("rights", 2),
            ("dubbing", studio),
            ("localcast", cast),
            channels=("notices",),
        )

    def live(value, network, cast):
        return _proof(
            value,
            ("rights", 3),
            ("distribution", network),
            ("networkcast", cast),
            channels=("appeals",),
        )

    town = _proof("Silver", ("rights", 2), ("counter", 2), channels=("notices",))
    relay = _proof(
        "Pine", ("rights", 1), ("counter", 3), channels=("notices", "appeals")
    )
    waiver = _proof("", ("rights", 3), ("wire", 2), channels=("appeals",))
    tree = _proof("NA", ("rights", 4), ("house", 2))
    moon = _proof("Finch", ("rights", 4), ("house", 3))
    rows = [
        ("Y98", t, "Dub", "Town", "Tree", "City", "Pearl", local("Keen", 3, 3)),
        ("D92", t - 1, "Dub", "Town", "Fern", "City", "Pearl", town),
        ("D80", t, "Dub", "Relay", "Tree", "Port", "Fable", relay),
        ("R42", t, "Dub", "Relay", "Tree", "Port", "Glass", None),
        ("L56", t, "Live", "Relay", "Moon", "Port", "Ivy", waiver),
        ("B48", t, "Live", "Relay", "Moon", "Port", "Fern", live("Ivy", 2, 2)),
        ("N73", t, "Live", "Relay", "Tree", "Wood", "Ruby", None),
        ("W53", t + 1, "Live", "Town", "Tree", "City", "", tree),
        ("S69", t, "Live", "Town", "Moon", "Wood", "Finch", moon),
        ("C16", t - 1, "Dub", "Relay", "Tree", "Port", "", pooled("Aster", 2, 2, 2)),
        ("V62", t, "Dub", "Relay", "Tree", "Port", "Orchid", pooled("Fable", 3, 2, 3)),
        ("Z37", t + 1, "Dub", "Relay", "Tree", "Port", "Fable", pooled("Orchid", 3, 3, 4)),
        ("X21", t, "Dub", "Relay", "Fern", "City", "", pooled(partner, 5, 4, 5)),
    ]
    rows += [
        ("N22", t - 1, "Dub", "Town", "Tree", "Port", "Keen", local("Pearl", 2, 2)),
        ("B83", t + 1, "Dub", "Town", "Moon", "Wood", "Keen", local("Keen", 4, 3)),
        ("F86", t, "Dub", "Town", "Fern", "Wood", "", local("Pearl", 5, 2)),
        ("C42", t + 2, "Dub", "Town", "Tree", "City", "", local("Keen", 3, 3)),
    ][:(2, 4, 3, 1)[i]]
    rows += [
        ("L21", t + 1, "Live", "Relay", "Fern", "Port", "Ivy", live("Ruby", 3, 3)),
        ("H33", t, "Live", "Relay", "Tree", "City", "Ruby", live("Ruby", 4, 3)),
        ("M11", t - 1, "Live", "Relay", "Moon", "Wood", "", live("Ivy", 5, 2)),
        ("A85", t + 1, "Live", "Relay", "Moon", "Wood", "NA", live("Ruby", 6, 3)),
    ][:(3, 1, 2, 4)[i]]
    cap = (5, 3, 5, 3)[i]
    return _export(
        "cue,airday,audio,reach,cast,market,payee",
        rows,
        visible,
        pages,
        registers,
        cap,
        cap,
        ("wire", "counter", "pools", "distribution")[i],
    )


if __name__ == "__main__":
    businesses = [
        {"name": label, "editions": [build(i) for i in range(4)]}
        for label, build in (
            ("PrintExchange", _print_exchange),
            ("InstrumentHire", _instrument_hire),
            ("DyeCharge", _dye_charge),
            ("RelayRights", _relay_rights),
        )
    ]
    Path(sys.argv[1]).write_text(json.dumps(businesses, indent=2) + "\n", encoding="utf-8")
