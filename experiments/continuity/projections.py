"""Finite synthetic check of what a feasibility-only reporting interface loses."""

import json
from collections import Counter
from itertools import combinations, islice
from math import comb, factorial


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _assignments(current, prior, roster, deadline):
    # The authorized roster, when present, identifies exactly who continued.
    # Each continuation needs a different admission on the following day.
    ids = [key for key, _ in prior]
    _require(len(set(ids)) == len(ids), "duplicate predecessor")
    _require(all(day <= deadline for _, day in current), "late admission")

    def visit(i, free):
        if i == len(prior):
            yield free
            return
        key, end = prior[i]
        if roster is None or key not in roster:
            yield from visit(i + 1, free)
        if roster is None or key in roster:
            for episode, day in current:
                if episode in free and day == end + 1:
                    yield from visit(i + 1, free - {episode})

    yield from visit(0, frozenset(key for key, _ in current))


def _bounds(current, prior, roster, deadline):
    # Independent calculation for a complete bipartite transfer relation.
    admissions, ends = dict(current), dict(prior)
    _require(len(admissions) == len(current) and len(ends) == len(prior), "duplicate ID")
    _require(set(admissions.values()) == {deadline}, "wrong reporting day")
    _require(set(ends.values()) == {deadline - 1}, "wrong transfer day")
    n = len(admissions)
    if roster is None:
        return max(0, n - len(ends)), n
    _require(roster <= ends.keys() and len(roster) <= n, "invalid roster")
    return (n - len(roster),) * 2


def _verify(counts, bounds, n, threshold, eligible, predicate):
    lo, hi = bounds
    for size in range(lo, hi + 1):
        layer = [ways for state, ways in counts.items() if len(state) == size]
        _require(len(layer) == comb(n, size), "missing state")
        expected = comb(eligible, n - size) * factorial(n - size)
        _require(set(layer) == {expected}, "missing assignment")
    _require(all(lo <= len(state) <= hi for state in counts), "unexpected state")
    decisions = {predicate(len(state)) for state in counts}
    _require(decisions == {lo >= threshold, hi >= threshold}, "wrong boundary")
    return decisions.pop() if len(decisions) == 1 else None


def _project(current, counts, k):
    keys = tuple(key for key, _ in current)
    return {
        indices: frozenset(state.intersection(indices) for state in counts)
        for width in range(k + 1)
        for indices in combinations(keys, width)
    }


def _decide(public, patterns, *, total=None):
    n, threshold, _ = public
    if total is not None:
        return total >= threshold
    for subset, possible in patterns.items():
        if min(map(len, possible)) >= threshold:
            return True
        if max(map(len, possible)) + n - len(subset) < threshold:
            return False
    return None


def _challenge(k):
    n, threshold, deadline = public = (2 * k + 1, k + 1, 30)
    current = tuple((f"a{i}", 30) for i in range(n))
    prior = tuple((f"p{i}", 29) for i in range(threshold))
    rosters = [frozenset(key for key, _ in rows) for rows in (prior, prior[:-1])]
    attacks, projections, results = [], [], []

    def reject(reason, attempt):
        try:
            attempt()
        except ValueError as error:
            _require(str(error) == reason, "unexpected failure")
            attacks.append(reason)
        else:
            raise AssertionError(reason)

    for roster, truth in zip([*rosters, None], [False, True, None], strict=True):
        evidence = (current, prior, roster, deadline)
        bounds = _bounds(*evidence)
        counts = Counter(_assignments(*evidence))

        eligible = len(prior if roster is None else roster)

        def verify(catalog, predicate):
            return _verify(catalog, bounds, n, threshold, eligible, predicate)

        decision = verify(counts, lambda starts: starts > k)
        _require(decision is truth, "wrong decision")
        results.append({
            "states": len(counts), "assignments": counts.total(), "bounds": bounds,
            "decision": decision, "roster": None if roster is None else sorted(roster),
        })
        patterns = _project(current, counts, k)
        _require(all(len(v) == 2 ** len(s) for s, v in patterns.items()), "projection gap")
        projections.append(patterns)
        restricted = _decide(public, patterns)
        restored = _decide(public, patterns, total=bounds[0] if bounds[0] == bounds[1] else None)
        _require(restricted is None, "unsupported exact answer")
        _require(restored is truth, "count ignored")
        results[-1].update(restricted=restricted, with_count=restored)
        if truth is True:
            reject("wrong boundary", lambda: verify(counts, lambda starts: starts < k))
        elif truth is False:
            partial = Counter(islice(_assignments(*evidence), 1, None))
            reject("missing assignment", lambda: verify(partial, lambda starts: starts > k))

    _require(projections[0] == projections[1] == projections[2], "different views")
    duplicate = _assignments(current, prior + prior[:1], rosters[0], deadline)
    late = _assignments(current, prior, rosters[0], deadline - 1)
    reject("duplicate predecessor", lambda: next(duplicate))
    reject("late admission", lambda: next(late))
    _require(results[0]["assignments"] != results[1]["assignments"], "ineffective leak")
    try:
        _decide(public, projections[0], world_count=results[0]["assignments"])
    except TypeError as error:
        _require("world_count" in str(error), "unexpected interface failure")
        attacks.append("world_count")
    else:
        raise AssertionError("accepted extra information")
    return dict(k=k, subsets=len(projections[0]), cases=results, rejected=attacks)


if __name__ == "__main__":
    print(json.dumps([_challenge(k) for k in range(1, 6)], sort_keys=True))
