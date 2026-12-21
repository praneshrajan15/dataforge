"""Synthetic exports and supporting records for four independent businesses."""

import json
import random
import sys
from pathlib import Path


def finding(value, *lines, channels=()):
    return {"value": value, "support": list(lines), "channels": list(channels)}


class Edition:
    def __init__(self, seed, header, extra, queries, budget):
        self.shuffle = random.Random(seed)
        self.fields = header.split(",")
        self.extra = extra
        self.queries = queries
        self.budget = budget
        self.rows = []
        self.visible = {}
        self.pages = []
        self.registers = {}
        self.truth = {}

    def notices(self, name, *clauses):
        self.visible[name] = "\n".join(clauses) + "\n"
        return [[name, number] for number in range(1, len(clauses) + 1)]

    def table(self, name, header, *records, scope=None, cost=0, firm=True, register=None):
        # Keep the witnesses attached to their records as the print order changes.
        order = list(range(len(records)))
        self.shuffle.shuffle(order)
        lines = [[name, order.index(index) + 2] for index in range(len(records))]
        text = "from,until," + header + "\n"
        text += "".join(records[index] + "\n" for index in order)
        if register:
            self.registers.setdefault(register, []).append(name)
            text = f"Decisions for {register}\n" + text
        if cost:
            self.pages.append(
                {
                    "name": name,
                    "text": text,
                    "cost": cost,
                    "scope": scope or {},
                    "firm": firm,
                }
            )
        else:
            self.visible[name] = text
        return lines

    def row(self, record, expected):
        values = record.split(",")
        if len(values) != len(self.fields) or values[0] in self.truth:
            raise ValueError(record)
        self.truth[values[0]] = expected
        self.rows.append(values + [self.shuffle.choice(("G", "T", "R", "NA"))])

    def export(self):
        self.shuffle.shuffle(self.pages)
        self.shuffle.shuffle(self.rows)
        columns = list(range(len(self.fields) + 1))
        self.shuffle.shuffle(columns)
        records = [self.fields + [self.extra], *self.rows]
        return {
            "csv": "".join(",".join(row[i] for i in columns) + "\n" for row in records),
            "key": self.fields[0],
            "day": self.fields[1],
            "column": self.fields[-1],
            "queries": self.queries,
            "budget": self.budget,
            "visible": self.visible,
            "registers": self.registers,
            "pages": self.pages,
            "truth": self.truth,
        }


def marionette_wardrobe(edition):
    book = Edition(721 + edition, "loan,curtain,stock,play,rack,tour,lining", "hem", 3, 4)
    cast, street, extra, shop, flat = book.notices(
        "costumes",
        "From 1 until 11 for stock=cast, take lining from cuts.",
        "From 1 until 11 for stock=street, take lining from roads.",
        "From 1 until 11 for stock=extra, lining is optional unless orders.",
        "From 1 until 11 for stock=shop, take lining from bins.",
        "From 1 until 11 for stock=flat, leave lining blank.",
    )
    narrow, broad, spare = book.table(
        "racks", "stock,rack,shell",
        "1,6,cast,A,L", "6,11,cast,A,B", "1,11,cast,B,L",
    )
    full_run = edition in (0, 3)
    late_start = 5 if full_run else 11
    river_end = 3 if edition == 2 else 11
    opening, revival, river, _, _ = book.table(
        "scripts", "stock,play,fable",
        "1,5,cast,bay,plum", f"{late_start},14,cast,bay,crane",
        f"1,{river_end},cast,river,crane",
        "1,8,cast,bell,crane", "3,11,cast,bell,plum",
        scope={"stock": "cast"}, cost=1,
    )
    plum, crane, wide, _ = book.table(
        "cuts", "stock,fable,shell,lining",
        "1,11,cast,plum,L,K1", "1,11,cast,crane,L,NA",
        "1,11,cast,crane,B,K3", "1,11,cast,plum,B,K4",
        scope={"stock": "cast"}, cost=2,
    )
    east, return_trip, west = book.table(
        "roads", "stock,tour,lining",
        "1,5,street,east,G", "5,11,street,east,NA", "1,11,street,west,LT",
        scope={"stock": "street"}, cost=2,
    )
    silk, cancel = book.table(
        "fittings", "loan,lining", "2,11,W819,Silk", "1,10,W663,",
        register="orders", cost=1, firm=False,
    )
    (shop_bin,) = book.table("bins", "stock,rack,lining", "1,11,shop,B,Tan")

    book.row("W814,4,cast,bay,A,east,", finding("K1", cast, opening, narrow, plum))
    book.row(
        "W304,5,cast,bay,A,east,K1",
        finding("NA", cast, revival, narrow, crane) if full_run else None,
    )
    book.row(
        "W589,6,cast,bay,A,west,NA",
        finding("K3", cast, revival, broad, wide) if full_run else None,
    )
    book.row(
        "W117,8,cast,river,A,east,",
        finding("K3", cast, river, broad, wide) if river_end > 8 else None,
    )
    book.row(
        "W941,3,cast,river,B,west,NA",
        finding("NA", cast, river, spare, crane) if river_end > 3 else None,
    )
    book.row(
        "W537,10,cast,bay,B,east,K3",
        finding("NA", cast, revival, spare, crane) if full_run else None,
    )
    book.row("W761,4,cast,bell,B,west,NA", None)
    book.row("W458,4,street,bay,A,east,NA", finding("G", street, east))
    book.row("W276,5,street,bay,A,east,G", finding("NA", street, return_trip))
    book.row("W931,7,street,bell,B,west,", finding("LT", street, west))
    book.row("W508,2,street,river,A,west,LT", finding("LT", street, west))
    book.row("W819,2,extra,river,A,east,", finding("Silk", extra, silk, channels=("orders",)))
    book.row("W663,9,extra,bay,A,east,Silk", finding("", extra, cancel, channels=("orders",)))
    book.row("W394,1,extra,bell,B,west,", finding("", extra, channels=("orders",)))
    book.row("W115,6,extra,bay,A,west,K1", None)
    book.row("W592,5,shop,bay,B,west,", finding("Tan", shop, shop_bin))
    book.row("W427,4,flat,bell,A,east,NA", finding("", flat))
    return book.export()


def printmakers_subscription(edition):
    book = Edition(314 + edition, "parcel,pressday,offer,folio,insert", "seal", 3, 4)
    club, guest, desk, shop, post, swap, expo, sample = book.notices(
        "dispatch",
        "From 1 until 11 for offer=club, take insert from folios unless changes or vetoes.",
        "From 1 until 11 for offer=guest, insert is optional unless changes.",
        "From 1 until 11 for offer=desk, leave insert blank unless vetoes.",
        "From 1 until 11 for offer=shop, take insert from folios unless slips.",
        "From 1 until 11 for offer=post, take insert from folios unless slips or rewrites.",
        "From 1 until 11 for offer=swap, insert is optional unless swaps.",
        "From 1 until 11 for offer=expo, take insert from folios unless floor.",
        "From 1 until 11 for offer=sample, take insert from folios.",
    )
    wave, foil, leaf = book.table(
        "folios", "folio,insert", "1,7,Ink,Wave", "7,11,Ink,Foil", "1,11,Wood,Leaf"
    )
    disputed = edition in (1, 3)
    protest_start = 1 if disputed else 10
    guest_end = 11 if edition in (0, 3) else 6
    cancel_end = 11 if edition < 2 else 7
    gem, fold, _, _ = book.table(
        "mill", "parcel,insert",
        "1,11,C71,Gem", f"1,{guest_end},G82,Fold",
        f"{protest_start},11,C45,Leaf", f"{protest_start},11,C13,Wave",
        cost=1, register="changes",
    )
    cancel, strip, _ = book.table(
        "loft", "parcel,insert", f"1,{cancel_end},C09,", "2,11,G61,Strip", "1,3,G53,Reed",
        cost=1, register="changes",
    )
    _, reject, _, ticket = book.table(
        "bindery", "parcel,insert",
        f"{protest_start},11,C71,Reed", "1,11,C45,NA",
        f"{protest_start},11,C13,Tile", "1,11,D18,NA",
        cost=2, register="vetoes",
    )
    mural, _, _ = book.table(
        "stubs", "parcel,insert",
        "1,11,S17,Mural", "1,4,S37,Strip", "1,7,P21,Tile",
        cost=2, register="slips",
    )
    (panel,) = book.table(
        "reruns", "parcel,insert", "2,10,P06,Panel",
        cost=1, firm=False, register="rewrites",
    )
    book.registers["floor"] = []
    appeals = ("changes", "vetoes")
    book.row("C71,4,club,Ink,Wave", None if disputed else finding("Gem", club, gem, channels=appeals))
    book.row(
        "C09,7,club,Ink,Wave",
        finding("", club, cancel, channels=appeals)
        if cancel_end > 7 else finding("Foil", club, foil, channels=appeals),
    )
    book.row("C45,5,club,Wood,", None if disputed else finding("NA", club, reject, channels=appeals))
    book.row("C13,8,club,Ink,", None if disputed else finding("Foil", club, foil, channels=appeals))
    book.row(
        "G82,6,guest,Wood,Leaf",
        finding("Fold", guest, fold, channels=("changes",)) if guest_end > 6 else None,
    )
    book.row("G53,3,guest,Ink,", finding("", guest, channels=("changes",)))
    book.row("G61,2,guest,Ink,", finding("Strip", guest, strip, channels=("changes",)))
    book.row("D06,1,desk,Wood,NA", finding("", desk, channels=("vetoes",)))
    book.row("D18,8,desk,Ink,", finding("NA", desk, ticket, channels=("vetoes",)))
    book.row("S17,9,shop,Ink,Foil", finding("Mural", shop, mural, channels=("slips",)))
    book.row("S24,5,shop,Wood,", finding("Leaf", shop, leaf, channels=("slips",)))
    book.row("S37,7,shop,Ink,Wave", finding("Foil", shop, foil, channels=("slips",)))
    book.row("P06,4,post,Ink,", finding("Panel", post, panel, channels=("slips", "rewrites")))
    book.row("P21,7,post,Wood,Leaf", finding("Leaf", post, leaf, channels=("slips", "rewrites")))
    book.row("M94,10,swap,Wood,", None)
    book.row("E62,6,expo,Ink,NA", finding("Wave", expo, wave, channels=("floor",)))
    book.row("T15,2,sample,Wood,", finding("Leaf", sample, leaf))
    return book.export()


def yarn_exchange(edition):
    book = Edition(435 + edition, "bundle,wound,form,mill,booth,mass", "twist", 3, 4)
    cone, warp, kit = book.notices(
        "weight",
        "From 1 until 11 for form=cone, calculate mass in kg from beam.",
        "From 1 until 11 for form=warp, calculate mass in kg from scales.",
        "From 1 until 11 for form=kit, take mass from packs.",
    )
    (pack,) = book.table("packs", "form,mass", "1,11,kit,0.5")
    reading = "bundle,instrument,lot,unit,raw,rate"
    gauge = "instrument,lot,unit,factor,uncertainty,tolerance,places"
    spool, bobbin, hank, yarn, cord, lace, tape, ribbon, silk = book.table(
        "beam", reading,
        "1,11,V28,DR,P1,kg,3.25,2", "1,11,V71,DR,P1,kg,3.25,2",
        "1,11,V49,DR,P2,kg,1.2,1.5", "1,11,V86,DR,P2,kg,0.91,1",
        "1,11,V10,SR,S1,kg,3.1,1", "1,11,V56,SR,S2,kg,1.1,2",
        "1,11,V31,SR,S3,kg,1.1,2", "1,11,V06,ER,E1,kg,5,1",
        "1,11,V95,ER,E1,kg,3,1",
    )
    net, roll, mat, wrap = book.table(
        "scales", "form," + reading,
        "1,11,warp,V44,DR,P1,kg,4.5,1", "1,11,warp,V77,DR,P1,kg,1.5,1",
        "1,11,warp,V02,SR,S1,kg,3.5,1", "1,11,warp,V34,SR,S2,kg,1.4,1",
        scope={"form": "warp"}, cost=1,
    )
    dry, damp = book.table(
        "rooms", "mill,booth,band", "1,5,oak,J,dry", "5,11,oak,J,damp",
        scope={"mill": "oak"}, cost=1,
    )
    oak_pass = edition in (0, 2)
    ash_pass = edition in (1, 2, 3)
    damp_error = "0.02" if oak_pass else "0.021"
    spring_error = "0.01" if ash_pass else "0.02"
    winter, summer, balance = book.table(
        "drum", "mill,band," + gauge,
        "1,11,oak,dry,DR,P1,kg,0.5,0.01,0.02,2",
        f"1,11,oak,damp,DR,P1,kg,1.5,{damp_error},0.02,2",
        f"1,11,oak,damp,DR,P2,kg,1.25,{damp_error},0.02,2",
        scope={"mill": "oak"}, cost=1,
    )
    spring, shuttle, _, _ = book.table(
        "pulley", "mill," + gauge,
        f"1,11,ash,SR,S1,kg,1.5,{spring_error},0.01,2",
        f"1,11,ash,SR,S2,kg,1.25,{spring_error},0.01,2",
        "1,4,ash,SR,S3,kg,1.25,0.01,0.01,2",
        "4,11,ash,SR,S3,g,1.25,0.01,0.01,2",
        scope={"mill": "ash"}, cost=2,
    )
    (wheel,) = book.table(
        "flyer", "mill," + gauge, "1,11,elm,ER,E1,kg,0.125,0.01,0.03,3",
        scope={"mill": "elm"}, cost=1, firm=False,
    )

    book.row("V28,2,cone,oak,J,9.75", finding("3.25", cone, spool, dry, winter))
    book.row("V71,5,cone,oak,J,3.25", finding("9.75", cone, bobbin, damp, summer) if oak_pass else None)
    book.row("V49,6,cone,oak,J,", finding("2.25", cone, hank, damp, balance) if oak_pass else None)
    book.row("V86,8,cone,oak,J,1.14", None)
    book.row("V44,4,warp,oak,J,", finding("2.25", warp, net, dry, winter))
    book.row("V77,9,warp,oak,J,NA", finding("2.25", warp, roll, damp, summer) if oak_pass else None)
    book.row("V10,7,cone,ash,F,", finding("4.65", cone, cord, spring) if ash_pass else None)
    book.row("V56,1,cone,ash,F,2.75", finding("2.75", cone, lace, shuttle) if ash_pass else None)
    book.row("V31,4,cone,ash,J,2.75", None)
    book.row("V02,3,warp,ash,F,3.50", finding("5.25", warp, mat, spring) if ash_pass else None)
    book.row("V34,8,warp,ash,J,", finding("1.75", warp, wrap, shuttle) if ash_pass else None)
    book.row("V06,6,cone,elm,J,", finding("0.625", cone, ribbon, wheel))
    book.row("V95,10,cone,elm,F,0.625", finding("0.375", cone, silk, wheel))
    book.row("V84,4,kit,elmwood,F,", finding("0.5", kit, pack))
    return book.export()


def canal_atlas_library(edition):
    book = Edition(573 + edition, "plate,bound,source,stamp,series,imprint", "spine", 3, 4)
    gift, holder, lease, city, trader, bench = book.notices(
        "attribution",
        "From 1 until 11 for source=survey and permit=gift, leave imprint blank.",
        "From 1 until 11 for source=survey and permit=solo, imprint is optional unless holders.",
        "From 1 until 11 for source=survey and permit=pool, take imprint from credits unless claims.",
        "From 1 until 11 for source=city, take imprint from credits unless claims.",
        "From 1 until 11 for source=trader, take imprint from credits unless updates.",
        "From 1 until 11 for source=bench, take imprint from credits.",
    )
    ford, lock, quay = book.table(
        "credits", "series,imprint", "1,11,F,Up", "1,11,L,Down", "1,11,Q,NA"
    )
    finch, transfer, reed, jet, tor, _ = book.table(
        "plates", "source,stamp,archive",
        "1,6,survey,finch,Bend", "6,11,survey,finch,Cove",
        "1,11,survey,reed,Bend", "1,11,survey,jet,Cape",
        "1,11,survey,tor,Cove", "1,11,survey,alb,Fen",
        scope={"source": "survey"}, cost=1,
    )
    pooled = edition in (0, 3)
    bend_permit, cove_permit = ("pool", "solo") if pooled else ("solo", "pool")
    bend, cove, cape, _, _ = book.table(
        "deeds", "source,archive,permit",
        f"1,11,survey,Bend,{bend_permit}", f"1,11,survey,Cove,{cove_permit}",
        "1,11,survey,Cape,gift", "1,8,survey,Fen,solo", "5,11,survey,Fen,pool",
        scope={"source": "survey"}, cost=1,
    )
    west, east, clear, mouth = book.table(
        "stamps", "plate,imprint",
        "1,6,M13,West", "1,11,M11,East", "1,11,M60,", "6,11,M54,Mouth",
        cost=2, register="holders",
    )
    strait, bank, _ = book.table(
        "annotations", "plate,imprint",
        "1,11,M60,Strait", "1,11,M21,Bank", "1,6,M54,Reach",
        cost=2, register="claims",
    )
    (spill,) = book.table(
        "errata", "plate,imprint", "4,9,M76,Spill",
        register="updates", cost=2, firm=False,
    )

    def elective(value, stamp, deed, *decisions):
        return finding(value, holder, stamp, deed, *decisions, channels=("holders",))

    def collective(value, stamp, deed, credit):
        return finding(value, lease, stamp, deed, credit, channels=("claims",))

    book.row(
        "M13,5,survey,finch,L,",
        collective("Down", finch, bend, lock) if pooled else elective("West", finch, bend, west),
    )
    book.row(
        "M11,1,survey,reed,F,NA",
        collective("Up", reed, bend, ford) if pooled else elective("East", reed, bend, east),
    )
    book.row(
        "M60,10,survey,reed,L,Up",
        collective("Strait", reed, bend, strait) if pooled else elective("", reed, bend, clear),
    )
    book.row(
        "M94,3,survey,reed,Q,",
        collective("NA", reed, bend, quay) if pooled else elective("", reed, bend),
    )
    book.row("M22,4,survey,finch,Q,NA", collective("NA", finch, bend, quay) if pooled else None)
    book.row(
        "M54,6,survey,finch,F,Down",
        elective("Mouth", transfer, cove, mouth) if pooled else collective("Up", transfer, cove, ford),
    )
    book.row(
        "M21,7,survey,tor,L,",
        elective("", tor, cove) if pooled else collective("Bank", tor, cove, bank),
    )
    book.row("M29,3,survey,jet,F,Up", finding("", gift, jet, cape))
    book.row("M97,5,survey,alb,Q,", None)
    book.row("M04,9,city,jet,Q,", finding("NA", city, quay, channels=("claims",)))
    book.row("M76,4,trader,reed,F,Up", finding("Spill", trader, spill, channels=("updates",)))
    book.row("M09,8,trader,finch,L,", finding("Down", trader, lock, channels=("updates",)))
    book.row("M38,6,trader,tor,Q,NA", finding("NA", trader, quay, channels=("updates",)))
    book.row("M52,2,bench,alb,F,", finding("Up", bench, ford))
    return book.export()


def businesses():
    return [
        {"name": name, "editions": [make_edition(index) for index in range(4)]}
        for name, make_edition in (
            ("MarionetteWardrobe", marionette_wardrobe),
            ("PrintmakersSubscription", printmakers_subscription),
            ("YarnExchange", yarn_exchange),
            ("CanalAtlasLibrary", canal_atlas_library),
        )
    ]


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(businesses(), indent=2) + "\n", encoding="utf-8")
