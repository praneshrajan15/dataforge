"""Paired family scores and downstream verification of each method's reviewed batch."""

from __future__ import annotations

import math
import time
from collections import Counter, defaultdict

import numpy as np

from .recipient import (
    affected_capacity,
    inventory,
    load_pudl,
    read_native,
    reference,
    scope_rows,
    signatures,
)
from .sandbox import replay


def uncertainty(vectors):
    # Paired draws, same family indices for every comparison. Bootstrap is
    # descriptive when all differences have one sign or clusters are dependent.
    rivals = [name for name in vectors if name != "dataforge"]
    df = np.asarray(vectors["dataforge"])
    n = len(df)
    joint = np.asarray([df - np.asarray(vectors[name]) for name in rivals]).T
    draws = np.random.default_rng(13579).integers(0, n, size=(10000, n))
    alpha = 0.05 / len(rivals)
    lower = np.quantile(joint[draws].mean(axis=1), alpha, axis=0, method="lower")
    result = {}
    for j, name in enumerate(rivals):
        d = joint[:, j]
        result[name] = {
            "delta": float(d.mean()),
            "wins": int(sum(d > 0)),
            "losses": int(sum(d < 0)),
            "ties": int(sum(d == 0)),
            "paired_bootstrap_lower": float(lower[j]),
            "hoeffding_lower": max(-1, float(d.mean()) - math.sqrt(2 * math.log(1 / alpha) / n)),
            "leave_one_out_min": float((sum(d) - max(d)) / (n - 1)) if n > 1 else None,
        }
    return result


def grade(rows, examples, family, recorded, con, folder, seal, arms):
    begin = time.monotonic()
    make, source = load_pudl(folder)
    mw, units = inventory(con, folder, seal)
    # Independently check the dates of the reviewed targets, even if none of
    # the predictors proposed them. Keep every case in the primary outcome.
    prior_retirements = {
        (b, g.strip(), y)
        for b, g, y in con.execute("""
        select plant_id_eia,generator_id,year(report_date) from gen
        where year(generator_retirement_date)<year(report_date)
        and generator_id is not null""").fetchall()
    }
    loaded = {
        (p, (u or "").strip(), y)
        for p, u, y in con.execute("""
        select plant_id_epa, emissions_unit_id_epa,report_year from cems
        where max_gross_load_mw>0""").fetchall()
    }
    base = {(p, u, y, b, g) for p, u, b, g, y in recorded if b and g}
    updates = {name: set() for name in (*arms, "reviewed")}
    groups = defaultdict(list)
    for k, (y, want) in examples.items():
        p, u, kind = k
        if kind == "add":
            groups[family[p]].append(k)
        for name, edges in updates.items():
            edits = want if name == "reviewed" else rows[k][0][name]
            edges.update((p, u, y, b, g) for b, g in edits)
    sites = {(b, y) for edges in updates.values() for _, _, y, b, _ in edges}
    selected = {(p, u, y) for (p, u, _), (y, _) in examples.items()}
    sites.update((b, y) for p, u, y, b, _ in base if (p, u, y) in selected)
    expected = reference(scope_rows(base | updates["reviewed"], sites, mw, units))
    target = signatures(expected)
    initial = signatures(reference(scope_rows(base, sites, mw, units)))
    order = sorted(groups, key=lambda f: min(groups[f]))
    vectors = {}
    methods = {}
    for name, delta in updates.items():
        observed, recovery = replay(base, delta, mw)
        seen = read_native(scope_rows(observed, sites, mw, units), make)
        if name == "reviewed" and seen != expected:
            raise AssertionError("Native positive control failed")
        effects = signatures(seen)
        stats = Counter()
        bands = defaultdict(Counter)
        band_families = defaultdict(set)
        solved = {}
        max_mw = 0
        for k, (y, want) in examples.items():
            p, u, kind = k
            key = p, u, y
            answers, action, reason, size, prior, ctx = rows[k]
            got = want if name == "reviewed" else answers[name]
            same = target[key] == effects[key]
            ok = got == want and same
            solved[k] = int(ok)
            stats[kind] += 1
            stats[kind + "_changed"] += bool(got)
            stats[kind + "_direct_exact"] += got == want
            stats[kind + "_verified"] += ok
            stats[kind + "_downstream_mismatch"] += not same
            stats["unverified_cases"] += bool(got - want)
            stats["unverified_edges"] += len(got - want)
            stats["missing_edges"] += len(want - got)
            stats["partial_cases"] += bool(got and got < want)
            stats["edits"] += bool(got)
            hold = action == "hold" if name == "dataforge" else not (got or prior)
            stats["review_queue"] += hold
            stats[kind + "_held"] += hold
            if kind != "add":
                continue
            stats["missed_without_edit"] += not got
            stats["membership_previously_correct"] += initial[key] == target[key]
            stats["membership_restored"] += same and initial[key] != target[key]
            stats["membership_broken"] += not same and initial[key] == target[key]
            stats["direct_exact_group_wrong"] += got == want and not same
            stats["correct_if_extra_allowed_direct_only"] += want <= got
            error = abs(affected_capacity(effects[key], mw) - affected_capacity(target[key], mw))
            stats["capacity_disagreements"] += error > 1e-6
            max_mw = max(max_mw, error)
            existing = set(map(tuple, ctx["prior"]))
            explicit = {(p, label) for label, _ in ctx["slots"]}
            supplied = (
                existing
                | explicit
                | answers["native"]
                | set(map(tuple, ctx["nearby"]))
                | set(map(tuple, ctx["boiler"]))
            )
            retired = any((b, g, y) in prior_retirements for b, g in want)
            stats["proposed_after_retirement"] += any(
                (b, g, y) in prior_retirements for b, g in got
            )
            for band in (
                "target_retired" if retired else "no_prior_retirement",
                ("retired_" if retired else "other_")
                + ("positive_load" if key in loaded else "no_positive_load"),
                "multi" if len(want) > 1 else "single",
                "all_in_history"
                if want <= existing
                else "part_in_history"
                if want & existing
                else "none_in_history",
                "all_in_native" if want <= answers["native"] else "not_all_in_native",
                "explicit" if want <= explicit else "not_explicit",
                "no_public_direct"
                if not want & (existing | explicit | answers["native"])
                else "some_public_direct",
                "without_matching_source" if not want & supplied else "some_matching_source",
                "no_source_or_same_id"
                if not want & (supplied | {(p, u)})
                else "has_source_or_same_id",
                "reason_" + reason if name == "dataforge" else "all",
            ):
                bands[band]["count"] += 1
                bands[band]["verified"] += ok
                bands[band]["unverified"] += bool(got - want)
                band_families[band].add(family[p])
        for band, members in band_families.items():
            bands[band]["families"] = len(members)
        vector = [sum(solved[k] for k in groups[f]) / len(groups[f]) for f in order]
        if name != "reviewed":
            vectors[name] = vector
        methods[name] = {
            "mean_family": sum(vector) / len(vector),
            "counts": dict(stats),
            "strata": dict(bands),
            "replay": recovery,
            "max_distinct_capacity_error_mw": round(max_mw, 4),
        }
    comparisons = uncertainty(vectors)
    df = methods["dataforge"]["counts"]
    blocked = {
        k
        for k, (y, want) in examples.items()
        if any((b, g, y) in prior_retirements for b, g in want)
    }
    ceiling = sum(1 - len(set(groups[f]) & blocked) / len(groups[f]) for f in order) / len(order)
    gates = {
        "test_size": len(order) >= 100,
        "margin": all(item["delta"] >= 0.05 for item in comparisons.values()),
        "simultaneous_lower": all(
            item["paired_bootstrap_lower"] > 0 for item in comparisons.values()
        ),
        "no_extra_edits": df["unverified_cases"] == 0 and df["partial_cases"] == 0,
        "no_broken_groups": df["membership_broken"] == 0 and df["direct_exact_group_wrong"] == 0,
        "controls": all(df[k] == df[k + "_verified"] for k in ("preserve", "excluded")),
        "queue": all(
            df["review_queue"] <= methods[k]["counts"]["review_queue"] for k in comparisons
        ),
    }
    return {
        "family_ceiling_if_prior_retirement_held": ceiling,
        "methods": methods,
        "pairs": comparisons,
        "family_scores": vectors,
        "families": len(order),
        "family_sizes": [len(groups[f]) for f in order],
        "checks": gates,
        "measured_gates_pass": all(gates.values()),
        "base_edges": len(base),
        "native_function": source,
        "plant_years": len(sites),
        "verification_s": round(time.monotonic() - begin, 3),
    }
