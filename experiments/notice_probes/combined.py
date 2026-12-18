"""Fresh cross-collection compositions. The four original authorship sets stay intact."""
import random

import first
import second
import third
import unseen


def prose(index, fields, scales, date):
    # For every drawing use each collection exactly once. The same opaque label
    # travels with its owned definition and the same header with its supplement.
    rng = random.Random(index)
    libraries = [first, second, third, unseen]
    rng.shuffle(libraries)
    table,clause,legend,local = [
        library.prose(rng.randrange(10000),fields,scales,date) for library in libraries
    ]
    return {
        "cutoff":table["cutoff"],
        "notes":table["notes"],
        "title":table["title"],
        "first":clause["first"],
        "second":clause["second"],
        "instruction":clause["instruction"],
        "define":legend["define"],
        "special":local["special"],
        "glossary":local["glossary"],
    }
