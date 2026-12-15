"""Keep the test observer outside the scheduling implementation."""

import json
import os
from pathlib import Path

from native import Platform


class Lab(Platform):
    def observe(self, outcome: str) -> dict:
        from oracle import inspect_state

        observed = inspect_state(self.connect, self.db, outcome)
        self.event("staff_reader", outcome, observed)
        return observed

    def finish(self, case: str, rows: list, messages: list, writes: list, outcome: str) -> None:
        from oracle import grade

        grade(self.observe(outcome), rows, messages, writes, outcome)
        self.tick(1)
        assert not self.rebuild()
        grade(self.observe(outcome), rows, messages, writes, outcome)
        self.save(case, outcome)

    def save(self, case: str, outcome: str) -> None:
        result = {"case": case, "mode": self.mode, "outcome": outcome, "trace": self.trace}
        path = Path(os.environ["RESULTS"]) / f"{case}-{self.mode}.json"
        with path.open("x") as handle:
            json.dump(result, handle, separators=(",", ":"))
