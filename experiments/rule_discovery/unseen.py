from html import escape


_MONTH = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

_VOCABULARY = (
    "Orlin", "Habren", "Velcot", "Sivra", "Tarnel", "Edris", "Yarrow",
    "Pelva", "Rendal", "Bexley", "Ulmor", "Durnet", "Kestra", "Zelric",
    "Lomri", "Avenor", "Istren", "Nuvell", "Caldro",
)

_ENTRIES = (
    (
        "{} is short for the date on which the invoice was issued.",
        "{} is short for the date on which payment was made.",
    ),
    (
        "Here {} means the date of invoice issue.",
        "Here {} means the date of payment.",
    ),
    (
        "{} designates the invoice issue date.",
        "{} designates the settlement date.",
    ),
    (
        "We use {} to mean the date the supplier issued an invoice.",
        "We use {} to mean the date the customer made payment.",
    ),
    (
        "{} is the name given to the issue date of an invoice.",
        "{} is the name given to the payment date of a transaction.",
    ),
    (
        "In these accounts {} denotes the invoice date.",
        "In these accounts {} denotes the payment date.",
    ),
    (
        "{} refers to the day on which the invoice was issued.",
        "{} refers to the day on which the bill was settled.",
    ),
)

_CLAUSES = (
    (
        "For each record, the test is whether {} falls within the period covered by the revision.",
        "the issue date of its invoice",
        "its payment date",
    ),
    (
        "The switch from the former practice to the new one hinges on {}.",
        "the date of issue entered on the invoice",
        "the date of payment entered in the ledger",
    ),
    (
        "Decide the treatment of each charge by the rule current on {}.",
        "the day the invoice was issued",
        "the day the charge was paid",
    ),
    (
        "To tell which provision covers an entry, refer to {}.",
        "the date the supplier issued the invoice",
        "the date the customer settled the account",
    ),
    (
        "For this change, take {} as the date of the transaction.",
        "the invoice issue date",
        "the payment date",
    ),
    (
        "New treatment applies to all items for which {} falls on the opening day or later.",
        "the date of invoice issue",
        "the date of payment",
    ),
    (
        "What decides whether an item passes into the new arrangement? The answer is {}.",
        "the invoice date",
        "the settlement date",
    ),
    (
        "Allocate entries to the old or the new period according to {}.",
        "the date each invoice was issued",
        "the date each payment was made",
    ),
    (
        "For deciding when the change applies, the relevant date for a line is {}.",
        "the invoice's stated date of issue",
        "the date of settlement for that line",
    ),
    (
        "Compare {} with the opening day of the scheme to choose the proper treatment.",
        "the issue date on the invoice",
        "the payment date in the account",
    ),
    (
        "The rule to follow on any given entry is the one effective on {}.",
        "the day of issue of the invoice",
        "the day of settlement",
    ),
    (
        "Make the decision to include a charge under the revised terms by looking at {}.",
        "the date the invoice for that charge was issued",
        "the date that charge was paid",
    ),
    (
        "Report a line under the new provision if {} is on or after the day it takes effect.",
        "the invoice date",
        "the payment date",
    ),
    (
        "When applying the transition clause, the sole time reference shall be {}.",
        "the date of issue of the invoice",
        "the date on which the account was settled",
    ),
    (
        "At the point of change, use {} to distinguish entries under the two methods.",
        "the invoice issue date",
        "the settlement date",
    ),
    (
        "Which side of the dividing line does a charge fall on? Decide this from {}.",
        "the date shown for invoice issue",
        "the date shown for payment",
    ),
    (
        "Treat an entry as subject to the revision if the revision was in effect on {}.",
        "the date of the invoice",
        "the date the bill was paid",
    ),
)


def prose(index: int, fields: dict, scales: dict, date: str) -> dict:
    year, month, day = date.split("-")
    formal = f"{int(day)} {_MONTH[int(month) - 1]} {year}"
    reference, flag = fields["key"], fields["exempt"]
    issue, settlement = fields["issued"], fields["settled"]
    charge, fund = fields["gross"], fields["reserve"]
    denominations = {1: "whole units", 100: "cents"}
    charge_unit = denominations[scales["gross"]]
    fund_unit = denominations[scales["reserve"]]

    notices = (
        (
            f"The amendment takes effect at the beginning of {formal}.",
            [
                "Advertising accounts for the weekly editions",
                f"A separate reference in {reference} identifies each insertion charge.",
                f"The gross cost of space is shown in {charge}, in {charge_unit}.",
            ],
            "Press advertising fees — amendment to the choice of date",
        ),
        (
            f"<p>New accounting period under the revision<br>Starts {date} inclusive</p>",
            [
                "<p>Lift maintenance contracts</p>",
                f"<p>Invoice date <samp>{escape(issue)}</samp></p>",
                f"<p>Settlement date <samp>{escape(settlement)}</samp></p>",
                f"<p>Exemption indicator <samp>{escape(flag)}</samp></p>",
            ],
            "Maintenance contract reporting — amended test for the transition date",
        ),
        (
            f"The new practice starts with {formal} and continues thereafter.",
            [
                "Nursery orders for young plants",
                f"Gross order value is reported in {charge_unit} in the field headed {charge}.",
                f"The reserve is reported separately in {fund_unit} under {fund}.",
            ],
            "Supplement changing the date rule for nursery orders",
        ),
        (
            f"First day to which the replacement clause applies — {date}.",
            [
                "Return  /  Linen services to hotels",
                f"{reference}    Service line number (unique)",
                f"{fund}    Reserve expressed in {fund_unit}",
                f"{flag}    Binary field",
            ],
            "Linen services return — revision of the timing provision",
        ),
        (
            f"The change is effective for {formal} itself and for dates after it.",
            [
                "The statement lists fees for interpreting assignments.",
                f"Look under {settlement} for the date paid and {issue} for the invoice issue date.",
                f"The gross fee appears under {charge} in {charge_unit}.",
            ],
            "Interpreting fees circular amending the date used for each assignment",
        ),
        (
            f"<p>The new terms apply as of <strong>{formal}</strong> inclusive.</p>",
            [
                "<h5>Parcel locker network</h5>",
                f"<p>Each usage fee has a distinct identifier in <i>{escape(reference)}</i>.</p>",
                f"<p>The digit under <i>{escape(flag)}</i> is either zero or one.</p>",
            ],
            "Variation of the date criterion for usage fees",
        ),
        (
            f"{date} is included as the first day under the revised provision.",
            [
                "Meter reading services for commercial buildings",
                f"Gross charges ({charge}) use {charge_unit}.",
                f"A 0 or 1 in {flag} marks exemption status.",
            ],
            "Commercial metering — revision to the rule for dating an entry",
        ),
        (
            f"Commencement falls on {formal}. The new clause covers that day.",
            [
                "A. Tea blending and packing",
                f"B. Date of invoice issue — {issue}",
                f"C. Date of payment — {settlement}",
                f"D. Reserve in {fund_unit} — {fund}",
            ],
            "Packing accounts addendum on the revised timing rule",
        ),
        (
            f"Use of the replacement convention begins on {date} (day included).",
            [
                "The file covers callouts for roadside assistance.",
                f"Each charge has its own reference in {reference}.",
                f"Figures in {fund} are in {fund_unit}.",
            ],
            "Callout charges — amendment determining which date to use",
        ),
        (
            f"Revised procedure for the period from {formal} inclusive.",
            [
                "Survey practice | Work for landowners",
                f"Header {charge} carries the gross fee in {charge_unit}.",
                f"Header {fund} carries the reserve in {fund_unit}.",
                f"Header {flag} carries the exemption flag.",
            ],
            "Survey fees — change to the date that determines the procedure",
        ),
        (
            f"<div>Opening date of the new scheme (inclusive) &mdash; {date}</div>",
            [
                "<div>Contract catering at schools</div>",
                f"<div>{escape(settlement)} &middot; Day of payment</div>",
                f"<div>{escape(issue)} &middot; Day of invoice issue</div>",
                f"<div>{escape(reference)} &middot; Unique line reference</div>",
            ],
            "Catering accounts notice revising the date for assigning charges",
        ),
        (
            f"The revision operates throughout {formal} and on all following days.",
            [
                "Toolmaking for appliance manufacturers",
                f"How do we tell the lines apart? Each has its own value in {reference}.",
                f"Where is the reserve? It appears in {fund} in {fund_unit}.",
            ],
            "Tooling accounts — change to the date governing the revision",
        ),
    )
    cutoff, notes, title = notices[index % len(notices)]
    instruction, issued, settled = _CLAUSES[index % len(_CLAUSES)]
    term = _VOCABULARY[index % len(_VOCABULARY)]
    return {
        "cutoff": cutoff,
        "notes": notes,
        "first": instruction.format(issued),
        "second": instruction.format(settled),
        "special": instruction.format(term),
        "glossary": {term: "the date the invoice was issued"},
        "title": title,
        "define": list(_ENTRIES[index % len(_ENTRIES)]),
        "instruction": instruction,
    }
