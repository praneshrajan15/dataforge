"""Keep the test observer outside the scheduling implementation."""

import json
import os
from datetime import datetime
from pathlib import Path

from native import Platform


class Lab(Platform):
    def observe(self, phase: str) -> dict:
        from oracle import inspect_state

        observed = inspect_state(self.connect, self.db, phase)
        observed["alignment"] = self.alignment()
        observed["review"] = self.review()
        self.event("staff_reader", phase, observed)
        return observed

    def finish(self, case: str, rows: list, messages: list, writes: list, outcome: str) -> None:
        from oracle import grade

        grade(self.observe(case), rows, messages, writes)
        self.tick(1)
        assert not self.rebuild()
        grade(self.observe(case), rows, messages, writes)
        self.save(case, outcome)

    def save(self, case: str, outcome: str) -> None:
        from oracle import audit_effects

        result = {"case": case, "mode": self.mode, "outcome": outcome, "trace": self.trace,
                  "effects": audit_effects(self.trace, case, self.mode)}
        path = Path(os.environ["RESULTS"]) / f"{case}-{self.mode}.json"
        with path.open("x") as handle:
            json.dump(result, handle, separators=(",", ":"))

    def intent_pair(self) -> None:
        """The observer supplies agreements and judges the view across two cycles."""
        from oracle import same

        start = "2026-11-25T20:00:00+00:00"
        earlier = "2026-11-25T19:00:00+00:00"
        with self.connect("fixture") as c:
            c.execute("CREATE TABLE civil(instant timestamptz)")
            c.execute("GRANT SELECT ON civil TO staff_reader")
            c.execute("GRANT SELECT,UPDATE ON civil TO scheduler")
            c.execute("INSERT INTO civil VALUES(%s)", (start,))
        for choice, initial, target, label in [
            (("venue", 12), start, earlier, "12:00"),
            (("utc", 20), start, start, "13:00"),
            (("venue", 13), start, start, "13:00"),
            (("venue", 12), earlier, earlier, "12:00"),
        ]:
            with self.connect("fixture") as c:
                c.execute("UPDATE civil SET instant=%s", (initial,))
            self.civil_cycle(None)
            same(self.trace[-1][4], [None, initial, True, initial,
                 "13:00" if initial == start else "12:00", 0], "hidden")
            self.civil_cycle(choice)
            same(self.trace[-1][4], [choice, initial, False, target, label,
                 int(initial != target)], "revealed")
            self.civil_cycle(choice)
            same(self.trace[-1][4], [choice, target, False, target, label, 0], "repeat")

        for wall, expected in [
            (datetime(2026, 11, 1, 1, 30), ["08:30", "09:30"]),
            (datetime(2026, 3, 8, 2, 30), []),
        ]:
            choices = self.instants(wall, "America/Los_Angeles")
            same([item.strftime("%H:%M") for item in choices], expected, "civil ambiguity")
            self.event("projector", "candidates", [wall.isoformat(), [t.isoformat() for t in choices]])
