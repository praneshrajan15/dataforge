"""Subprocess-only interruption harness. Exercise real disk state across abrupt exits."""

import json
import os
import sys
from pathlib import Path

from dataforge.reports import publication
from dataforge.reports.continuous import Continuous
from dataforge.reports.publication import Edition
from dataforge.reports.receiver import Receiver
from dataforge.transactions.files import atomic_write_bytes


class Versions:
    """Single-writer version fixture shared across separate test processes."""

    def __init__(self, root, phase=""):
        self.root = root
        self.phase = phase

    def current(self):
        return self.get((self.root / "current").read_text())

    def get(self, version):
        record = json.loads((self.root / version).read_bytes())
        return Edition(version, "etag-" + version, record["operation"], record["body"].encode())

    def append(self, version, operation, body):
        path = self.root / version
        with path.open("xb") as file:
            file.write(json.dumps({"operation": operation, "body": body.decode()}).encode())
        atomic_write_bytes(self.root / "current", version.encode())

    def replace(self, prior, operation, body):
        assert self.current() == prior
        self.append("v" + str(int(prior.version[1:]) + 1), operation, body)
        if self.phase == "storage":
            os._exit(86)


def main():
    folder, phase, action = sys.argv[1:]
    stream = Continuous(Path(folder))
    storage = Versions(stream.folder / "versions", phase)
    stream._storage = lambda: storage
    write = stream._save
    promote = Receiver.promote
    record = publication._record

    def save(data):
        write(data)
        if (phase == "reserved" and data.pending) or (phase == "checkpoint" and not data.pending):
            os._exit(86)

    def deliver(self, item):
        result = promote(self, item)
        if phase == "subscriber":
            os._exit(86)
        return result

    def journal(path, history, state, **attrs):
        record(path, history, state, **attrs)
        if state == phase:
            os._exit(86)

    stream._save = save
    Receiver.promote = deliver
    publication._record = journal
    if action == "recover":
        stream.run(recover=True, confirmation=stream.inspect()["latest"]["packet"])
    else:
        stream.run()


if __name__ == "__main__":
    main()
