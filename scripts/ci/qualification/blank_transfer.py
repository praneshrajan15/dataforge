"""Second independent CSV challenge using the original scorer and controls."""

from __future__ import annotations

import importlib.util
import random
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "blank_challenge", Path(__file__).with_name("blank_challenge.py")
)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError("Missing sibling scorer")
_scorer = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _scorer
_SPEC.loader.exec_module(_scorer)

Row = dict[str, str]
Record = tuple[Row, Row]


def _table(rng: random.Random, family: str, records: list[Record]) -> _scorer._Case:
    # Keep edits attached to complete rows until the physical order is fixed.
    rng.shuffle(records)
    headers = list(records[0][0])
    rng.shuffle(headers)
    answers = {}
    dirty = []
    for index, (row, edits) in enumerate(records):
        for key, value in edits.items():
            if row[key] == value:
                raise ValueError(f"ineffective corruption in {family}")
            answers[index, key] = row[key]
        dirty.append({key: edits.get(key, row[key]) for key in headers})
    return _scorer._Case(family, _scorer._csv_bytes(dirty), answers)


def _draw(rng: random.Random) -> list[_scorer._Case]:
    cases = []
    # A workshop can ship several equipment models in the same packing class.
    crates = ["sleeve", "pallet", "roll", "case", "tote"]
    rng.shuffle(crates)
    models = rng.sample(range(100, 999), 15)
    records = []
    for index, model in enumerate(models):
        for job in range(rng.randint(8, 19)):
            row = {
                "serial": f"S{model}-{job:04d}",
                "model": f"M{model}",
                "wrapper": crates[index % len(crates)],
                "shift": rng.choice(["morning", "afternoon"]),
            }
            records.append((row, {"wrapper": ""} if job == 2 else {}))
    cases.append(_table(rng, "dispatch", records))

    # An asymmetric card exchange has different clearing desks by card and issuer.
    desks = ["Wren", "Gull", "Owl", "Lark"]
    issuers = ["Tram", "Ferry", "Bus", "Metro"]
    tokens = ["local", "visitor", "weekly", "student"]
    for labels in (desks, issuers, tokens):
        rng.shuffle(labels)
    records = []
    for buyer, issuer in enumerate(issuers):
        for kind, token in enumerate(tokens):
            for entry in range(rng.randint(10, 17)):
                row = {
                    "issuer": issuer,
                    "pass_type": token,
                    "desk": desks[(buyer - kind) % len(desks)],
                    "cashier": f"C{rng.randrange(8)}",
                    "voucher": f"V{len(records):06d}",
                }
                records.append((row, {"desk": ""} if entry < 2 else {}))
    cases.append(_table(rng, "tariff", records))

    # Archives change custodians in different quarters. Occasional visiting
    # teams take individual items without changing the collection assignment.
    records = []
    for collection in rng.sample(range(1000), 9):
        old, new, visit = rng.sample(desks, 3)
        moved = rng.choice([1, 2, 3])
        for quarter in range(4):
            for item in range(7):
                owner = old if quarter < moved else new
                if item == 6 and quarter == moved:
                    owner = visit
                row = {
                    "collection": f"F{collection:03d}",
                    "received": f"Q{quarter + 1}",
                    "custodian": owner,
                    "accession": f"{len(records) + 700:07d}",
                }
                records.append((row, {"custodian": ""} if item == 0 else {}))
    cases.append(_table(rng, "custody_change", records))

    # A print room's rush orders can silently bypass the usual press. A whole
    # diverted batch and an isolated diversion have no visible exception flag.
    records = []
    for run, model in enumerate(models):
        regular, bypass = rng.sample(crates, 2)
        for page in range(14):
            diverted = (run == 0 and page < 4) or (run == 1 and page == 0)
            row = {
                "sheet": f"L{len(records):04d}",
                "template": f"form-{model}",
                "stock": rng.choice(["cotton", "linen", "pulp"]),
                "bin": bypass if diverted else regular,
                "foil": "silver" if run % 2 else "",
            }
            records.append((row, {"bin": ""} if diverted or page == 12 else {}))
    cases.append(_table(rng, "hidden_diversion", records))

    # A few long-running shows share a catalog with short residencies. Some
    # lost entries have zero, one or two previous observations.
    records = []
    shows = rng.sample(range(100, 1000), 38)
    for show in shows:
        length = rng.choice([1, 2, 3, 9, 12])
        room = rng.choice(desks)
        for night in range(length):
            row = {
                "production": f"set-{show}",
                "stage": room,
                "night": f"N{night + 1}",
                "booking": f"{show:05d}{night:02d}",
            }
            records.append((row, {"stage": ""} if night == 0 else {}))
    cases.append(_table(rng, "short_residency", records))

    # Two losses can coincide. A membership number is independently assigned
    # and cannot be reconstructed from the theater package.
    records = []
    memberships = rng.sample(range(10_000_000), 168)
    for i, code in enumerate(memberships):
        row = {
            "member": f"{code:09d}",
            "series": tokens[i % 4],
            "seat_area": desks[i % 4],
            "pass": rng.choice(["paper", "mobile"]),
        }
        edits = {}
        if i % 13 == 0:
            edits["seat_area"] = ""
        if i % 17 == 0:
            edits["member"] = ""
        records.append((row, edits))
    cases.append(_table(rng, "coincident_gaps", records))

    # Exact decimal strings. A hundred-unit purchase and a corrupted unit price
    # can show the same amount. Half the categories have only genuine extremes.
    records = []
    for band, cents in enumerate(rng.sample(range(101, 999), 10)):
        single = f"{cents // 100}.{cents % 100:02d}"
        bulk = f"{cents}.00"
        for invoice in range(14):
            row = {
                "docket": f"D{len(records):05d}",
                "stock": f"G{band:02d}",
                "quantity": "100" if invoice == 0 else "1",
                "charge": bulk if invoice == 0 else single,
            }
            edits = {"charge": bulk} if invoice == 1 and band % 2 else {}
            records.append((row, edits))
    cases.append(_table(rng, "wholesale", records))

    # Correct optional labels are deliberately missing on some purchases,
    # including within otherwise unanimous groups. No corruptions here.
    records = []
    for i in range(182):
        row = {
            "sale": f"R{i:06d}",
            "product": tokens[i % 4],
            "pickup": issuers[i % 4],
            "gift_wrap": "" if i % 11 == 0 else crates[i % 4],
        }
        records.append((row, {}))
    cases.append(_table(rng, "valid_unwrapped", records))

    # The licensing office can grant a one-time exception. Its decision is
    # unavailable to the reader. Score both possible outcomes on the same CSV.
    records = []
    for i in range(137):
        row = {
            "festival": issuers[i % 4],
            "zone": desks[i % 4],
            "show": f"P{i:03d}",
            "session": rng.choice(["day", "night"]),
        }
        records.append((row, {"zone": ""} if i == 0 else {}))
    ordinary = _table(rng, "permit", records)
    cases.append(ordinary)
    reversed_label = dict.fromkeys(ordinary.expected, desks[1])
    cases.append(_scorer._Case("permit_override", ordinary.dirty, reversed_label))
    return cases


if __name__ == "__main__":
    _scorer._main(int(sys.argv[1]), Path(sys.argv[2]), draw=_draw, script=Path(__file__))
