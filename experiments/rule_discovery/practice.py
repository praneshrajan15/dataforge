"""Disclosed practice prose, never used for the blind trial."""


def prose(index,fields,scales,date):
    return {
        "cutoff":f"The adjustment is effective from {date}.",
        "notes":[f"The reference is {fields['key']}.",
                 f"{fields['issued']} records the invoice date.",
                 f"{fields['settled']} holds the settlement date."],
        "first":"Use the invoice date for this adjustment.",
        "second":"The settlement date governs the adjustment.",
        "special":"The folio milestone controls the adjustment.",
        "glossary":{"folio milestone":"invoice date"},
        "define":["{} means invoice date.","{} means settlement date."],
        "instruction":"Use {} for the adjustment.",
        "title":"Effective date amendment",
    }
