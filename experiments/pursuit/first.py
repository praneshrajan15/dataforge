import json
import sys
from pathlib import Path
from random import Random


def lines(*records):
    return "\n".join(records) + "\n"


def page(name, cost, *records, **scope):
    return {"name": name, "text": lines(*records), "cost": cost, "scope": scope}


def proof(value, *support, channels=()):
    return {"value": value, "support": support, "channels": channels}


def entry(key, day, data, answer):
    return f"{key},{day},{data}", answer


def edition(header, entries, visible, pages, registers, fallible, queries, budget):
    columns = header.split(",")
    order = Random(entries[0][0])
    order.shuffle(entries)
    order.shuffle(pages)
    return {
        "key": columns[0],
        "day": columns[1],
        "column": columns[-1],
        "csv": lines(header, *(row for row, _ in entries)),
        "visible": visible,
        "pages": [dict(doc, firm=doc["name"] != fallible) for doc in pages],
        "registers": registers,
        "queries": queries,
        "budget": budget,
        "truth": {row.split(",", 1)[0]: answer for row, answer in entries},
    }


def freight(i):
    b = ("FH", "WA", "DM", "GK")[i]
    sale = (9, 17, 23, 35)[i]
    transfer = sale + (3, 1, 7, 4)[i]
    joint = ("JA8", "NT2", "NA", "HD5")[i]
    visible = {
        "Charter": lines(
            "From 1 until 70 for pier=June, take account from Launch unless reroutes.",
            "From 1 until 70 for pier=Lime, take account from Crane unless disputes.",
            "From 1 until 70 for pier=Tide, take account from Floats.",
            "From 1 until 70 for pier=Lake, take account from Store.",
        ),
        "Owners": lines(
            "from,until,shipper,owner",
            f"1,{sale},Iris,D1",
            f"{sale},70,Iris,D2",
            "1,70,Vera,D2",
        ),
        "Flags": lines(
            "from,until,vessel,fleet",
            f"1,{transfer},Tern,Oak",
            "1,70,Lark,Oak",
            f"{transfer},70,Tern,Beech",
        ),
        "Store": lines(
            "from,until,pier,cargo,account",
            "1,70,Lake,Ore,KS6",
            "1,70,Lake,Salt,KS1",
        ),
    }
    pages = [
        page(
            "Mariners", 1,
            "from,until,pier,owner,fleet,syndicate",
            "1,70,June,D2,Beech,Rose",
            "1,70,June,D1,Oak,Rose",
            "1,70,June,D2,Oak,Mint",
            "1,70,June,D1,Beech,Ivy",
            pier="June",
        ),
        page(
            "Launch", 1,
            "from,until,pier,syndicate,cargo,account",
            "1,70,June,Mint,Salt,BD6",
            "1,70,June,Ivy,Ore,JQ1",
            f"1,70,June,Rose,Ore,{joint}",
            "1,70,June,Mint,Ore,AC3",
            "1,70,June,Rose,Salt,FE2",
            pier="June",
        ),
        page(
            "Harbour", 1,
            "Decisions for reroutes",
            "from,until,waybill,account",
            f"1,{sale},{b}21,FR7",
            f"{transfer},70,{b}12,NA",
            f"1,{transfer},{b}12,KL8",
        ),
        page(
            "Crane", 2,
            "from,until,pier,owner,fleet,cargo,account",
            "1,70,Lime,D2,Oak,Salt,LT6",
            "1,70,Lime,D1,Oak,Ore,PN4",
            "1,70,Lime,D2,Beech,Ore,CA1",
            "1,70,Lime,D2,Oak,Ore,BD6",
            "1,70,Lime,D2,Beech,Salt,SB3",
            pier="Lime",
        ),
        page(
            "Arbiters", 1,
            "Decisions for disputes",
            "from,until,waybill,cargo,account",
            f"1,70,{b}51,Salt,DC6",
            f"{sale},70,{b}30,Ore,",
            f"1,{sale},{b}30,Ore,BD6",
        ),
        page(
            "Floats", 1,
            "from,until,pier,vessel,cargo,account",
            f"1,{transfer},Tide,Lark,Ore,PB5",
            "1,70,Tide,Tern,Salt,QS8",
            f"{sale},70,Tide,Lark,Ore,PB5",
            "1,70,Tide,Tern,Ore,SG9",
            pier="Tide",
        ),
    ]

    def june(value, *refs):
        return proof(value, ("Charter", 1), *refs, channels=("reroutes",))

    def lime(value, *refs):
        return proof(value, ("Charter", 2), *refs, channels=("disputes",))

    basin = [
        entry(f"{b}21", sale, "June,Iris,Tern,Ore,JA8", june(
            "AC3", ("Owners", 3), ("Flags", 2), ("Mariners", 4), ("Launch", 5)
        )),
        entry(f"{b}62", transfer, "June,Iris,Tern,Ore,AC3", june(
            joint, ("Owners", 3), ("Flags", 4), ("Mariners", 2), ("Launch", 4)
        )),
        entry(f"{b}12", transfer, "June,Vera,Tern,Salt,KL8", june("NA", ("Harbour", 3))),
        entry(f"{b}98", sale - 1, "June,Iris,Tern,Ore,", june(
            joint, ("Owners", 2), ("Flags", 2), ("Mariners", 3), ("Launch", 4)
        )),
        entry(f"{b}72", transfer + 1, "June,Vera,Lark,Salt,BD6", june(
            "BD6", ("Owners", 4), ("Flags", 3), ("Mariners", 4), ("Launch", 2)
        )),
    ]
    wharf = [
        entry(f"{b}51", transfer, "Lime,Iris,Tern,Ore,DC6", lime(
            "CA1", ("Owners", 3), ("Flags", 4), ("Crane", 4)
        )),
        entry(f"{b}30", sale, "Lime,Iris,Tern,Ore,BD6", lime("", ("Arbiters", 3))),
        entry(f"{b}17", sale - 1, "Lime,Iris,Tern,Ore,", lime(
            "PN4", ("Owners", 2), ("Flags", 2), ("Crane", 3)
        )),
        entry(f"{b}87", transfer, "Lime,Vera,Lark,Salt,SB3", lime(
            "LT6", ("Owners", 4), ("Flags", 3), ("Crane", 2)
        )),
        entry(f"{b}44", transfer - 1, "Lime,Iris,Tern,Ore,CA1", lime(
            "BD6", ("Owners", 3), ("Flags", 2), ("Crane", 5)
        )),
    ]
    ferry = [
        entry(f"{b}25", transfer, "Tide,Iris,Lark,Ore,", proof(
            "PB5", ("Charter", 3), ("Floats", 4)
        )),
        entry(f"{b}65", sale - 1, "Tide,Vera,Tern,Salt,NA", proof(
            "QS8", ("Charter", 3), ("Floats", 3)
        )),
        entry(f"{b}39", sale, "Tide,Iris,Tern,Ore,KS6", proof(
            "SG9", ("Charter", 3), ("Floats", 5)
        )),
    ]
    a, c, f = ((5, 2, 3), (2, 5, 1), (4, 1, 3), (1, 5, 2))[i]
    entries = basin[:a] + wharf[:c] + ferry[:f] + [
        entry(f"{b}10", sale, "Tide,Iris,Lark,Ore,PB5", None),
        entry(f"{b}46", sale - 1, "Lime,Iris,Lark,Salt,LT6", None),
        entry(f"{b}54", transfer, "Lake,Vera,Tern,Salt,KS6", proof(
            "KS1", ("Charter", 4), ("Store", 3)
        )),
    ]
    return edition(
        "waybill,lifted,pier,shipper,vessel,cargo,account",
        entries, visible, pages, {"reroutes": ["Harbour"], "disputes": ["Arbiters"]},
        ("Arbiters", "Mariners", "Floats", "Crane")[i], 4, (4, 5, 5, 4)[i],
    )


def harvest(i):
    b = ("RL", "MV", "PJ", "BN")[i]
    meeting = (13, 29, 38, 51)[i]
    choice = ("Elm", "NA", "Yew", "Oak")[i]
    visible = {
        "Bylaws": lines(
            "From 1 until 70 for scheme=Pool and membership=Share, "
            "payout is optional unless proxies or votes.",
            "From 1 until 70 for scheme=Pool and membership=Direct, leave payout blank.",
            "From 1 until 70 for scheme=Gift, payout is optional unless donors.",
            f"From 1 until {meeting} for scheme=Trade, leave payout blank.",
            f"From {meeting} until 70 for scheme=Trade, "
            "payout is optional unless votes or waivers.",
            "From 1 until 70 for scheme=Farm, payout is optional unless grants.",
        ),
        "Members": lines(
            "from,until,member,chapter",
            f"1,{meeting},Milo,Fir",
            "1,70,Niko,Yew",
            f"{meeting},70,Milo,Yew",
            f"{meeting + 2},70,Iver,Fir",
            "1,70,Rana,Fir",
        ),
    }
    pages = [
        page(
            "Standing", 1,
            "from,until,scheme,chapter,crop,membership",
            "1,70,Pool,Fir,Rice,Share",
            "1,70,Pool,Yew,Rice,Direct",
            "1,70,Pool,Yew,Bean,Share",
            "1,70,Pool,Fir,Bean,Direct",
            scheme="Pool",
        ),
        page(
            "Ballot", 1,
            "Decisions for votes",
            "from,until,claim,payout",
            f"{meeting},70,{b}11,Ring",
            f"1,{meeting},{b}81,Ash",
            f"1,70,{b}44,Pine",
            f"1,70,{b}26,Elm",
            f"1,70,{b}64,NA",
        ),
        page(
            "Roll", 1,
            "Decisions for votes",
            "from,until,claim,payout",
            f"1,{meeting},{b}11,NA",
            f"{meeting},70,{b}81,{choice}",
            f"1,70,{b}63,Pine",
            f"{meeting + 2},70,{b}32,Pine",
        ),
        page(
            "Agency", 1,
            "Decisions for proxies",
            "from,until,claim,payout",
            f"1,70,{b}13,",
            f"1,70,{b}44,Ring",
            f"1,{meeting},{b}03,Pine",
            f"{meeting},70,{b}19,Ash",
        ),
        page(
            "Tenders", 2,
            "Decisions for waivers",
            "from,until,claim,payout",
            f"1,70,{b}05,",
            f"1,70,{b}63,Ash",
            f"1,{meeting},{b}24,Ring",
        ),
    ]
    registers = {"votes": ["Roll", "Ballot"], "proxies": ["Agency"],
                 "waivers": ["Tenders"], "donors": []}
    if i in (1, 3):
        registers["grants"] = []

    def share(value, member_line, standing_line, *refs):
        return proof(
            value, ("Bylaws", 1), ("Members", member_line), ("Standing", standing_line),
            *refs, channels=("proxies", "votes"),
        )

    def trade(value, *refs):
        return proof(value, ("Bylaws", 5), *refs, channels=("votes", "waivers"))

    pools = [
        entry(f"{b}11", meeting - 1, "Pool,Milo,Rice,Ring", share("NA", 2, 2, ("Roll", 2))),
        entry(f"{b}13", meeting, "Pool,Milo,Bean,NA", share("", 4, 4, ("Agency", 2))),
        entry(f"{b}03", meeting + 2, "Pool,Rana,Rice,", share("", 6, 2)),
        entry(f"{b}19", meeting + 2, "Pool,Niko,Bean,Lake", share("Ash", 3, 4, ("Agency", 5))),
    ]
    markets = [
        entry(f"{b}81", meeting, "Trade,Rana,Bean,Ash", trade(choice, ("Roll", 3))),
        entry(f"{b}05", meeting + 2, "Trade,Milo,Rice,Ash", trade("", ("Tenders", 2))),
        entry(f"{b}24", meeting, "Trade,Niko,Rice,", trade("")),
        entry(f"{b}64", meeting + 1, "Trade,Milo,Bean,NA", trade("NA", ("Ballot", 6))),
    ]
    a, c = ((4, 1), (1, 4), (3, 2), (2, 4))[i]
    entries = pools[:a] + markets[:c] + [
        entry(f"{b}26", meeting, "Pool,Milo,Rice,NA", proof(
            "", ("Bylaws", 2), ("Members", 4), ("Standing", 3)
        )),
        entry(f"{b}32", meeting + 1, "Pool,Rana,Rice,Loan", None),
        entry(f"{b}44", meeting + 1, "Pool,Niko,Bean,Ring", None),
        entry(f"{b}28", meeting, "Pool,Iver,Bean,", None),
        entry(f"{b}63", meeting + 1, "Trade,Niko,Bean,Pine", None),
        entry(f"{b}90", meeting - 1, "Trade,Milo,Rice,Oak", proof("", ("Bylaws", 4))),
        entry(f"{b}42", meeting - 1, "Gift,Rana,Rice,NA", None),
        entry(f"{b}45", meeting, "Gift,Rana,Rice,", proof("", ("Bylaws", 3), channels=("donors",))),
        entry(
            f"{b}75", meeting, "Farm,Milo,Rice,",
            proof("", ("Bylaws", 6), channels=("grants",)) if i in (1, 3) else None,
        ),
    ]
    return edition(
        "claim,posted,scheme,member,crop,payout",
        entries, visible, pages, registers, ("Tenders", "Agency", "Standing", "Roll")[i], 4, 4,
    )


def assay(i):
    b = ("GL", "MW", "HR", "ST")[i]
    refit = (8, 22, 43, 66)[i]
    test = refit + (5, 9, 3, 1)[i]
    visible = {
        "Weighing": lines(
            "From 1 until 90 for site=Quarry, calculate mass in kg from Bench.",
            "From 1 until 90 for site=River, calculate mass in kg from Scalehouse.",
            "From 1 until 90 for site=Jetty, calculate mass in kg from Hoist.",
            "From 1 until 90 for site=Yard, calculate mass in kg from Station.",
        ),
        "Bench": lines(
            "from,until,site,train,grade,instrument,lot,unit,raw,rate",
            "1,90,Quarry,A,Fine,P10,R6,kg,12.50,0.8",
            "1,90,Quarry,B,Fine,P10,R7,kg,12.50,0.8",
            "1,90,Quarry,B,Wet,P10,R8,kg,12.50,0.8",
            "1,90,Quarry,A,Wet,P10,R6,kg,1.11,0.6",
        ),
        "Flume": lines(
            "from,until,site,grade,instrument,lot,unit,factor,uncertainty,tolerance,places",
            "1,90,River,Fine,F8,N3,kg,2,0.1,0.1,0",
            "1,90,River,Fine,F8,N3,lb,2,0.1,0.1,0",
        ),
        "Station": lines(
            "from,until,site,hopper,instrument,lot,unit,raw,rate",
            "1,90,Yard,West,P10,R6,kg,3.125,8",
        ),
        "Weights": lines(
            "from,until,site,instrument,lot,unit,factor,uncertainty,tolerance,places",
            "1,90,Yard,P10,R6,kg,0.5,0.01,0.02,1",
        ),
    }
    pages = [
        page(
            "Banks", 1,
            "from,until,site,hopper,train",
            f"1,{refit},Quarry,East,A",
            "1,90,Quarry,West,A",
            f"{refit},90,Quarry,East,B",
            site="Quarry",
        ),
        page(
            "Scales", 2,
            "from,until,site,instrument,lot,unit,factor,uncertainty,tolerance,places",
            f"1,{refit},Quarry,P10,R6,kg,1.015,0.009,0.010,2",
            "1,90,Quarry,P10,R7,lb,1.0,0,0.01,2",
            f"{refit},90,Quarry,P10,R6,kg,0.993,0.010,0.010,2",
            f"1,{test},Quarry,P10,R7,kg,1.25,0.01,0.02,2",
            "1,90,Quarry,P11,R7,kg,1.125,0,0.02,2",
            f"{test},90,Quarry,P10,R7,kg,1.125,0,0.02,2",
            "1,90,Quarry,P10,R8,kg,1.25,0.021,0.020,2",
            site="Quarry",
        ),
        page(
            "Scalehouse", 1,
            "from,until,site,hopper,grade,instrument,lot,unit,raw,rate",
            "1,90,River,East,Fine,F8,N3,kg,5.25,2",
            "1,90,River,West,Wet,F8,N3,kg,4.5,0.50",
            "1,90,River,East,Wet,F8,N3,kg,6.0,0.25",
            "1,90,River,West,Fine,F8,N3,lb,5.25,2",
            site="River",
        ),
        page(
            "Sluice", (2, 1, 1, 2)[i],
            "from,until,site,grade,instrument,lot,unit,factor,uncertainty,tolerance,places",
            "1,90,River,Wet,F8,N3,kg,1.020,0.0002,0.001,3",
            site="River", grade="Wet",
        ),
        page(
            "Hoist", 1,
            "from,until,site,hopper,grade,instrument,lot,unit,raw,rate",
            "1,90,Jetty,West,Fine,F8,N3,kg,11.5,2",
            "1,90,Jetty,West,Wet,F8,N3,kg,0,1",
            "1,90,Jetty,East,Fine,F8,N4,kg,9,2",
            "1,90,Jetty,East,Wet,F8,N5,kg,9,2",
            site="Jetty",
        ),
        page(
            "Service", 1,
            "from,until,site,instrument,lot,unit,factor,uncertainty,tolerance,places",
            f"1,{refit},Jetty,F8,N3,kg,1.1,0.01,0.02,2",
            f"{refit},90,Jetty,F8,N3,kg,0.9,0.01,0.02,2",
            "1,90,Jetty,F8,N4,kg,1,0.01,0.02,2",
            f"{test},90,Jetty,F8,N4,kg,1,0.01,0.02,2",
            "1,90,Jetty,F8,N5,lb,1,0.01,0.02,2",
            site="Jetty",
        ),
    ]

    def quarry(value, bank, reading, scale):
        return proof(value, ("Weighing", 1), ("Banks", bank), ("Bench", reading), ("Scales", scale))

    def river(value, reading, certificate):
        return proof(value, ("Weighing", 2), ("Scalehouse", reading), (certificate, 2))

    def jetty(value, reading, scale):
        return proof(value, ("Weighing", 3), ("Hoist", reading), ("Service", scale))

    rock = [
        entry(f"{b}59", refit, "Quarry,East,Fine,10.15", quarry("12.50", 4, 3, 5)),
        entry(f"{b}14", refit, "Quarry,West,Fine,10.15", quarry("9.93", 3, 2, 4)),
        entry(f"{b}96", test, "Quarry,East,Fine,", quarry("11.25", 4, 3, 7)),
        entry(f"{b}21", refit - 1, "Quarry,East,Fine,12.50", quarry("10.15", 2, 2, 2)),
    ]
    water = [
        entry(f"{b}86", refit + 1, "River,East,Fine,10.50", river("21", 2, "Flume")),
        entry(f"{b}01", test, "River,East,Wet,1.500", river("1.530", 4, "Sluice")),
        entry(f"{b}25", refit, "River,West,Wet,", river("2.295", 3, "Sluice")),
    ]
    dock = [
        entry(f"{b}80", refit, "Jetty,West,Fine,25.30", jetty("20.70", 2, 3)),
        entry(f"{b}41", refit - 1, "Jetty,West,Fine,", jetty("25.30", 2, 2)),
        entry(f"{b}48", test - 1, "Jetty,East,Fine,18.00", jetty("18.00", 4, 4)),
        entry(f"{b}31", test, "Jetty,West,Wet,NA", jetty("0.00", 3, 3)),
    ]
    r, w, d = ((4, 2, 3), (1, 3, 4), (3, 3, 1), (4, 3, 2))[i]
    entries = rock[:r] + water[:w] + dock[:d] + [
        entry(f"{b}53", refit, "Quarry,West,Wet,0.66", None),
        entry(f"{b}95", refit, "Quarry,East,Wet,12.50", None),
        entry(f"{b}62", test, "River,West,Fine,21", None),
        entry(f"{b}11", test, "Jetty,East,Fine,18.00", None),
        entry(f"{b}32", refit, "Jetty,East,Wet,18.00", None),
        entry(f"{b}78", refit, "Yard,West,Fine,25", proof(
            "12.5", ("Weighing", 4), ("Station", 2), ("Weights", 2)
        )),
    ]
    return edition(
        "sample,sampled,site,hopper,grade,mass", entries, visible, pages, {},
        ("Sluice", "Banks", "Scales", "Service")[i], 4, 5,
    )


def glass(i):
    b = ("CJ", "YH", "PT", "SV")[i]
    move = (14, 31, 40, 56)[i]
    switch = move + (6, 1, 4, 11)[i]
    adjusted = ("17.00", "19.50", "NA", "18.75")[i]
    visible = {
        "Billing": lines(
            "From 1 until 80 for depot=Kiln and plan=Weighed, "
            "calculate credit in kg from Scale unless petitions.",
            "From 1 until 80 for depot=Kiln and plan=Fixed, "
            "take credit from Rates unless petitions.",
            "From 1 until 80 for depot=Kiln and plan=Union, "
            "credit is optional unless ballots or petitions.",
            "From 1 until 80 for depot=Kiln and plan=Waived, leave credit blank.",
            "From 1 until 80 for depot=Store, take credit from Receipts unless ballots.",
            "From 1 until 80 for depot=Dump, leave credit blank.",
        ),
        "Pacts": lines(
            "from,until,depot,contract,shape,plan",
            "1,80,Kiln,Blue,Box,Weighed",
            "1,80,Kiln,Gold,Box,Waived",
            "1,80,Kiln,White,Box,Union",
            "1,80,Kiln,Blue,Bag,Fixed",
            "1,80,Kiln,Gold,Bag,Union",
            "1,80,Kiln,White,Bag,Fixed",
        ),
        "Rates": lines(
            "from,until,depot,contract,blend,credit",
            "1,80,Kiln,Blue,Dark,14.25",
            "1,80,Kiln,Blue,Light,18.00",
            "1,80,Kiln,White,Dark,18.00",
            "1,80,Kiln,White,Light,14.25",
        ),
        "Scale": lines(
            "from,until,depot,shape,contract,shade,instrument,lot,unit,raw,rate",
            "1,80,Kiln,Box,Blue,Green,T1,L5,kg,40,0.5",
            "1,80,Kiln,Box,Blue,Clear,T1,L5,kg,16,0.25",
            "1,80,Kiln,Box,Blue,Amber,T1,L6,kg,40,0.5",
        ),
    }
    pages = [
        page(
            "Contracts", 1,
            "from,until,depot,owner,contract",
            f"1,{move},Kiln,Fable,Blue",
            "1,80,Kiln,Hawk,Gold",
            f"{move},80,Kiln,Fable,Gold",
            "1,80,Kiln,Kestrel,Blue",
            "1,80,Kiln,Dove,White",
            f"{switch},80,Kiln,Cyrus,White",
            depot="Kiln",
        ),
        page(
            "Tint", 1,
            "from,until,shape,shade,blend",
            f"1,{switch},Bag,Green,Dark",
            f"{switch},80,Bag,Green,Light",
            "1,80,Bag,Clear,Light",
            "1,80,Bag,Amber,Dark",
            shape="Bag",
        ),
        page(
            "Inspection", 2,
            "from,until,depot,shape,instrument,lot,unit,factor,uncertainty,tolerance,places",
            f"1,{move},Kiln,Box,T1,L5,kg,1.05,0.020,0.020,2",
            f"{move},80,Kiln,Box,T1,L5,kg,0.95,0.005,0.020,2",
            "1,80,Kiln,Box,T1,L6,kg,0.95,0.025,0.020,2",
            depot="Kiln", shape="Box",
        ),
        page(
            "Receipts", 1,
            "from,until,depot,blend,credit",
            "1,80,Store,Dark,10.00",
            f"1,{switch},Store,Light,15.25",
            f"{switch},80,Store,Light,16.25",
            depot="Store",
        ),
        page(
            "Board", 1,
            "Decisions for petitions",
            "from,until,ticket,credit",
            f"{move},80,{b}29,{adjusted}",
            f"1,80,{b}13,2.00",
            f"1,{switch},{b}55,14.75",
            f"{switch},80,{b}91,NA",
            f"1,{move},{b}29,19.00",
        ),
        page(
            "Assembly", 1,
            "Decisions for ballots",
            "from,until,ticket,credit",
            f"1,80,{b}61,",
            f"1,80,{b}55,18.00",
            f"1,80,{b}67,12.50",
            f"1,80,{b}85,18.00",
        ),
    ]

    def kiln(value, clause, owner, plan, *refs):
        channels = {1: ("petitions",), 2: ("petitions",), 3: ("ballots", "petitions"), 4: ()}
        return proof(
            value, ("Billing", clause), ("Contracts", owner), ("Pacts", plan),
            *refs, channels=channels[clause],
        )

    def store(value, *refs):
        return proof(value, ("Billing", 5), *refs, channels=("ballots",))

    crates = [
        entry(f"{b}15", move - 1, "Kiln,Fable,Box,Green,19.00", kiln(
            "21.00", 1, 2, 2, ("Scale", 2), ("Inspection", 2)
        )),
        entry(f"{b}29", move, "Kiln,Kestrel,Box,Green,19.00", kiln(
            adjusted, 1, 5, 2, ("Board", 2)
        )),
        entry(f"{b}70", move, "Kiln,Kestrel,Box,Clear,", kiln(
            "3.80", 1, 5, 2, ("Scale", 3), ("Inspection", 3)
        )),
        entry(f"{b}08", switch, "Kiln,Kestrel,Box,Green,21.00", kiln(
            "19.00", 1, 5, 2, ("Scale", 2), ("Inspection", 3)
        )),
    ]
    sacks = [
        entry(f"{b}43", switch - 1, "Kiln,Kestrel,Bag,Green,", kiln(
            "14.25", 2, 5, 5, ("Tint", 2), ("Rates", 2)
        )),
        entry(f"{b}77", switch, "Kiln,Kestrel,Bag,Green,14.25", kiln(
            "18.00", 2, 5, 5, ("Tint", 3), ("Rates", 3)
        )),
        entry(f"{b}91", switch, "Kiln,Dove,Bag,Clear,14.25", kiln(
            "NA", 2, 6, 7, ("Board", 5)
        )),
        entry(f"{b}35", move - 1, "Kiln,Fable,Bag,Amber,14.25", kiln(
            "14.25", 2, 2, 5, ("Tint", 5), ("Rates", 2)
        )),
    ]
    retail = [
        entry(f"{b}45", move, "Store,Dove,Bag,Green,15.25", store(
            "10.00", ("Tint", 2), ("Receipts", 2)
        )),
        entry(f"{b}50", switch, "Store,Hawk,Bag,Green,10.00", store(
            "16.25", ("Tint", 3), ("Receipts", 4)
        )),
        entry(f"{b}67", switch, "Store,Kestrel,Bag,Amber,10.00", store(
            "12.50", ("Assembly", 4)
        )),
        entry(f"{b}41", move, "Store,Dove,Bag,Clear,", store(
            "15.25", ("Tint", 4), ("Receipts", 3)
        )),
    ]
    a, c, r = ((4, 1, 2), (2, 4, 1), (1, 2, 4), (3, 3, 3))[i]
    entries = crates[:a] + sacks[:c] + retail[:r] + [
        entry(f"{b}13", move, "Kiln,Fable,Box,Green,2.00", kiln("", 4, 4, 3)),
        entry(f"{b}85", switch, "Kiln,Dove,Box,Clear,", kiln(
            "18.00", 3, 6, 4, ("Assembly", 5)
        )),
        entry(f"{b}61", move, "Kiln,Fable,Bag,Green,NA", kiln(
            "", 3, 4, 6, ("Assembly", 2)
        )),
        entry(f"{b}32", switch, "Kiln,Hawk,Bag,Clear,", kiln("", 3, 3, 6)),
        entry(f"{b}55", move, "Kiln,Hawk,Bag,Green,14.75", None),
        entry(f"{b}84", move, "Kiln,Hawk,Bag,Green,NA", None),
        entry(f"{b}88", switch, "Kiln,Kestrel,Box,Amber,19.00", None),
        entry(f"{b}98", move, "Kiln,Cyrus,Box,Amber,", None),
        entry(f"{b}94", move, "Dump,Dove,Box,Amber,NA", proof("", ("Billing", 6))),
        entry(f"{b}86", move, "Dump,Dove,Bag,Amber,", proof("", ("Billing", 6))),
    ]
    return edition(
        "ticket,sorted,depot,owner,shape,shade,credit",
        entries, visible, pages, {"petitions": ["Board"], "ballots": ["Assembly"]},
        ("Receipts", "Inspection", "Board", "Contracts")[i], 4, 5,
    )


if __name__ == "__main__":
    businesses = [
        {"name": name, "editions": [build(i) for i in range(4)]}
        for name, build in (
            ("FreightClearing", freight),
            ("HarvestCooperative", harvest),
            ("MineralAssay", assay),
            ("GlassReturns", glass),
        )
    ]
    Path(sys.argv[1]).write_text(json.dumps(businesses), encoding="utf-8")
