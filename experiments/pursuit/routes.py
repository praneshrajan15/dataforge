"""Paid synthetic practice with a common stopping point and competing complete routes."""

from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import judge

Record = dict[str, Any]


def _exercise(i: int) -> tuple[Record, dict[str, list[str]], dict[str, set[str]]]:
    """A single lookup or election competes with a two-step investigation."""
    # Shift boundaries and quality exceptions are scenario inputs. None of these
    # settings or the answer key are supplied to the planner or the fitter.
    week, shift = divmod(i, 4)
    election = shift in (0, 3)
    measured = shift in (0, 2)
    single = "election" if election else "lookup"
    joint = "measured" if measured else "conditional"
    paths = {single: ["Roster"], joint: []}
    groups: dict[str, set[str]] = {single: set(), joint: set()}
    rows = ["repair,3,C,,003", "keep,4,C,NA,007"]
    notices = ["From 1 until 9 for lane=C, take bay from Desk."]
    truth: Record = {
        key: dict(value="NA", channels=[], support=[["Rules", 1], ["Desk", 2]])
        for key in ("repair", "keep")
    }
    registers = {}
    pages = []

    def add(name: str, text: str, lane: str = "", cost: int = 1) -> None:
        scope = {"lane": lane} if lane else {}
        pages.append(dict(name=name, text=text, scope=scope, cost=cost, firm=True))

    if election:
        notices.append("From 1 until 9 for lane=A, bay is optional unless changes.")
        registers["changes"] = ["Roster"]
        roster = "Decisions for changes\nfrom,until,id,bay\n"
        through = (1, 2, 5, 0, 2, 1)[week]
    else:
        notices.append("From 1 until 9 for lane=A, take bay from Roster.")
        roster = "from,until,lane,id,bay\n"
        through = (6, 5, 1, 6, 4, 6)[week]
    for day in range(1, 5 + i % 3):
        key = f"a{day}"
        groups[single].add(key)
        rows.append(f"{key},{day},A,Old,00{day}")
        lane = "" if election else "A,"
        interval = f"1,{through + 1}" if through else "7,9"
        roster += f"{interval},{lane}{key},New\n"
        truth[key] = (
            dict(value="New", channels=list(registers), support=[["Rules", 2], ["Roster", day + 1]])
            if day <= through
            else None
        )
    add("Roster", roster, "" if election else "A", cost=2)

    if measured:
        paths[joint] = ["Meter", "Scale"]
        notices.append("From 1 until 9 for lane=B, calculate bay in kg from Meter.")
        readings = "from,until,lane,id,instrument,lot,unit,raw,rate\n"
        scales = "from,until,lane,instrument,lot,unit,factor,uncertainty,tolerance,places\n"
        for day in range(1, 5 + (i + 1) % 3):
            key = f"b{day}"
            groups[joint].add(key)
            rows.append(f"{key},{day},B,,00{day}")
            # Lots from the same week can straddle the permitted uncertainty.
            error = 1 + (day + i) % (3, 5, 4, 6, 4, 5)[week]
            raw = day + 2 * i
            readings += f"1,9,B,{key},s,{key},kg,{raw},3\n"
            scales += f"1,9,B,s,{key},kg,2,{error},3,1\n"
            truth[key] = (
                dict(
                    value=f"{raw * 6}.0",
                    channels=[],
                    support=[["Rules", 3], ["Meter", day + 1], ["Scale", day + 1]],
                )
                if error <= 3
                else None
            )
        add("Meter", readings, "B")
        add("Scale", scales, "B")
    else:
        # The same two visible clauses are possible on every B row. Only
        # receipt of the assignment reveals which register to inspect next.
        offices = ("East", "West")
        office = offices[(week + shift // 2) % 2]
        paths[joint] = ["Assignment", office]
        add("Assignment", f"from,until,lane,office\n1,9,B,{office}\n", "B")
        for book in offices:
            notices.append(
                f"From 1 until 9 for lane=B and office={book}, bay is optional unless {book}."
            )
            registers[book] = [book]
            decisions = f"Decisions for {book}\nfrom,until,id,bay\n"
            through = (5, 2, 4, 3, 6, 3)[week] if book == office else 6
            for day in range(1, 5 + (i + 1) % 3):
                key = f"b{day}"
                decisions += f"1,{through + 1},{key},{book}\n"
                if book != office:
                    continue
                groups[joint].add(key)
                rows.append(f"{key},{day},B,Old,00{day}")
                truth[key] = (
                    dict(
                        value=book,
                        channels=[book],
                        support=[["Rules", len(notices)], ["Assignment", 2], [book, day + 1]],
                    )
                    if day <= through
                    else None
                )
            add(book, decisions)

    # Both copies face the same delivered schedule, including the soft page.
    pages[week % len(pages)]["firm"] = False
    if i % 2:
        rows.reverse()
        pages.reverse()
    case = dict(
        key="id",
        day="day",
        column="bay",
        queries=2,
        budget=2,
        csv="id,day,lane,bay,serial\n" + "\n".join(rows) + "\n",
        visible={"Rules": "\n".join(notices), "Desk": "from,until,lane,bay\n1,9,C,NA\n"},
        pages=pages,
        registers=registers,
        truth=truth,
    )
    return case, paths, groups


def reread(case, role, route, first, keys, edition):
    """Buy the same subscription again under a later signature. Verify the saved cells."""
    current = dict(case,csv=first["csv"])
    env = judge.render(current,edition,*keys,now=35)
    choices = [env["ids"][name] for name in route]
    config = dict(mode="prefix" if route else "forced",choices=choices[:1],
                  pairs=[], history=[], profile=[], local=[])
    result = judge.execute(current, env, True, config, retain=True)
    assert result["report"]["queries"]==choices and not result["stats"].get("miss")
    assert result["csv"]==first["csv"] and not result["stats"].get("repair")
    assert result["stats"]["verified"]==first["stats"]["verified"]
    result["env"]=env
    return result


def practice(*, follow=False) -> Record:
    """Measure gains over a free stop in disjoint signed copies, including undo."""
    samples = []
    trials = []
    spend = 0
    later = 0
    outcomes = []
    for i in range(24):
        case, paths, groups = _exercise(i)
        keys = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        env = judge.render(case, i + 1, *keys)
        audit = judge.audit(case, env)
        ceiling = judge.ceiling(case)
        assert ceiling["free"] == 2
        records = {}
        sample = {}
        trial = {}
        for role, route in {"stop": [], **paths}.items():
            expected = [env["ids"][name] for name in route]
            cfg = dict(
                mode="prefix" if route else "forced",
                choices=expected[:1],
                pairs=[],
                history=[],
                profile=[],
                local=[],
            )
            result = judge.execute(case, env, True, cfg, retain=follow)
            if follow:
                late = reread(case,role,route,result,keys,i+25)
                result["later"] = late
                later += late["report"]["spent"]
            records[role] = result
            report = result["report"]
            assert report["queries"] == expected and result["released"] == sorted(expected)
            assert report["spent"] == (2 if route else 0)
            spend += report["spent"]
            assert result["restored"] and not result["stats"].get("miss")
            confirmed = {d["key"] for d in report["decisions"] if d["action"] != "hold"}
            assert {"repair", "keep"} <= confirmed
            assert len(confirmed) == result["stats"]["verified"] <= ceiling["delivered_bound"]
            gained = confirmed - {"repair", "keep"}
            if not route:
                assert not gained
                continue
            assert gained <= groups[role]
            if len(route) == 2:
                assert report["search"]["lessons"][0]["gain"] == 0
            sample[role] = [len(gained), len(groups[role])]
            if follow:
                fixed = result["stats"]["repair"] - records["stop"]["stats"]["repair"]
                original = {r["id"]:r["bay"] for r in judge.table(case["csv"])}
                final = late["stats"]["verified"]-records["stop"]["later"]["stats"]["verified"]
                lasting = sum(d["action"]!="hold" and d["key"] in groups[role]
                              and d["new"]!=original[d["key"]] for d in late["report"]["decisions"])
                trial[role] = [*sample[role],fixed,final,lasting]
        outcomes.append(trial)
        samples.append(sample)
        trials.append(
            dict(case=case, env=env, audit=audit, ceiling=ceiling, paths=paths, records=records)
        )
    assert spend == 96
    assert later == (96 if follow else 0)
    return dict(samples=samples, spend=spend+later, trials=trials, outcomes=outcomes)
