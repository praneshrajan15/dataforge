"""Evaluator only. Resolve part labels to physical generators and ownership slices."""

from collections import Counter, defaultdict

DIMENSIONS = {
    "plant": None,
    "plant_gen": "generator_id",
    "plant_unit": "unit_id_pudl",
    "plant_prime_mover": "prime_mover_code",
    "plant_technology": "technology_description",
    "plant_prime_fuel": "energy_source_code_1",
    "plant_ferc_acct": "ferc_acct_name",
    "plant_operating_year": "generator_operating_year",
}


def expansion(con):
    # A total is a set of physical assets, even if several owners report each.
    # A fraction uses that owner's rows. Never use the artificial FERC aggregate.
    conditions = " OR ".join(
        f"(p.plant_part='{kind}' AND p.{col} IS NOT DISTINCT FROM g.{col})"
        if col
        else f"p.plant_part='{kind}'"
        for kind, col in DIMENSIONS.items()
    )
    rows = con.execute(f"""
       SELECT DISTINCT p.record_id_eia, g.plant_id_eia, g.generator_id, year(g.report_date),
         p.ownership_record_type,
         CASE WHEN p.ownership_record_type='owned' THEN g.utility_id_eia END AS owner_id,
         CASE WHEN p.ownership_record_type='owned' THEN g.fraction_owned ELSE 1 END AS fraction,
         g.capacity_mw, p.capacity_mw
       FROM targets t JOIN parts p ON p.record_id_eia=t.e JOIN owner g
         ON p.plant_id_eia=g.plant_id_eia AND p.report_date=g.report_date
         AND p.operational_status_pudl=g.operational_status_pudl
         AND p.ownership_record_type=g.ownership_record_type
         AND (p.ownership_record_type='total' OR g.utility_id_eia=p.utility_id_eia)
       WHERE {conditions}""").fetchall()
    members = defaultdict(dict)
    bad = set()
    totals = {}
    for part, plant, gen, year, basis, owner, share, mw, expected in rows:
        if gen is None or share is None or not 0 < share <= 1 or mw is None or expected is None:
            bad.add(part)
            continue
        ident = (plant, gen, year)
        # A 100% owned generator and a physical total have the same contribution.
        entry = (owner if share != 1 else None, share, mw)
        if members[part].setdefault(ident, entry) != entry or basis not in ("owned", "total"):
            bad.add(part)
        totals[part] = expected
    for part, assets in members.items():
        total = sum(v[2] for v in assets.values())
        if abs(total - totals[part]) > max(0.001, abs(totals[part]) * 1e-6):
            bad.add(part)
    return members, bad


def check_membership(con, cases, edges):
    members, bad = expansion(con)
    counts = Counter()
    resolved = {}
    for f, label in cases.items():
        if label == "no_match":
            resolved[f] = label
            continue
        refs = edges["one_to_many" if label == "group" else "train"][f]
        if any(e in bad or not members.get(e) for e in refs):
            counts["unresolved_or_capacity_disagrees"] += 1
            continue
        seen = {}
        for e in refs:
            for k, v in members[e].items():
                seen.setdefault(k, set()).add(v)
        if any(len(values) != 1 for values in seen.values()):
            counts["incompatible_shares"] += 1
            continue
        if label == "group" and len(seen) < 2:
            counts["duplicate_representation"] += 1
            continue
        counts["multi_asset" if len(seen) > 1 else "one_asset"] += 1
        resolved[f] = label
    return dict(counts), resolved
