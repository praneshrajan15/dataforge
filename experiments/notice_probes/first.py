from html import escape


_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

_TERMS = (
    "Kestrel", "Mallow", "Pewter", "Alder", "Rook", "Cobalt", "Tamarind",
    "Finch", "Arden", "Opal", "Linden", "Myrrh", "Sorrel", "Jasper",
    "Topaz", "Oriel", "Birch", "Vesper", "Saffron",
)

_RULES = (
    (
        "Use {} to decide whether the new reporting basis applies.",
        "the invoice issue date",
        "the payment date",
    ),
    (
        "For each entry, compare {} with the effective date of the change.",
        "the date the invoice was issued",
        "the date payment was made",
    ),
    (
        "The date that governs the transition is {}.",
        "the date of invoice issue",
        "the date of settlement",
    ),
    (
        "Determine which version of the schedule applies by reference to {}.",
        "the issue date of the invoice",
        "the settlement date",
    ),
    (
        "Which date counts for the changeover? Use {}.",
        "the day the supplier issued the invoice",
        "the day the customer paid",
    ),
    (
        "Decide eligibility for the revised treatment on the basis of {}.",
        "the invoice date",
        "the date of payment",
    ),
    (
        "For purposes of this revision, the controlling date shall be {}.",
        "the invoice issue date",
        "the payment date",
    ),
    (
        "Check {} against the start date to see if the new rule applies.",
        "the day the invoice was issued",
        "the day the account was settled",
    ),
    (
        "Apply the revised basis whenever {} falls on or after the effective date.",
        "the date of issue shown on the invoice",
        "the date of payment",
    ),
    (
        "In deciding which side of the cutover an item belongs on, go by {}.",
        "the date the supplier issued the invoice",
        "the date the customer made payment",
    ),
    (
        "For this return, {} determines whether an item comes under the amendment.",
        "the issue date of the invoice",
        "the date of settlement",
    ),
    (
        "The test for inclusion under the new terms turns on {}.",
        "the invoice issue date",
        "the payment date",
    ),
    (
        "Take {} as the deciding date when choosing between the old and revised rules.",
        "the date of invoice issue",
        "the settlement date",
    ),
)

_DEFINITIONS = (
    ("{} means the invoice issue date.", "{} means the payment date."),
    ("{} denotes the date of invoice issue.", "{} denotes the date of settlement."),
    ("{} is the date the invoice was issued.", "{} is the date payment was made."),
    ("{} refers to the issue date on the invoice.", "{} refers to the date of payment."),
    ("{} means the day the supplier issued the invoice.", "{} means the day the customer paid."),
    ("{} stands for the invoice date.", "{} stands for the settlement date."),
    ("{} denotes the issue date of the invoice.", "{} denotes the payment date."),
)


def prose(index: int, fields: dict, scales: dict, date: str) -> dict:
    year, month, day = date.split("-")
    long_date = f"{int(day)} {_MONTHS[int(month) - 1]} {year}"
    key, issued, settled = fields["key"], fields["issued"], fields["settled"]
    gross, reserve, exempt = fields["gross"], fields["reserve"], fields["exempt"]
    gross_unit = "cents" if scales["gross"] == 100 else "whole units"
    reserve_unit = "cents" if scales["reserve"] == 100 else "whole units"

    notices = (
        (
            f"The revised reporting policy applies on and after {long_date}.",
            [
                "The trade account return covers all wholesale branches.",
                f"Each line has its own reference in {key}.",
                f"{gross} shows the gross charge in {gross_unit}.",
            ],
            "Amendment to the date rule for trade account returns",
        ),
        (
            f"New schedule in force from {date} (inclusive).",
            [
                f"{settled}  |  Payment date",
                f"{issued}  |  Invoice issue date",
                f"{reserve}  |  Reserve held ({reserve_unit})",
                "One schedule per distributor.",
            ],
            "Schedule amendment — deciding the changeover date for each entry",
        ),
        (
            f"<p>The new basis applies <strong>on and after {long_date}</strong>.</p>",
            [
                "<p>Extract from the monthly dealer statement.</p>",
                f"<p><b>{escape(key)}</b> identifies a single transaction.</p>",
                f"<p><b>{escape(exempt)}</b> is a two-value flag (0 or 1).</p>",
            ],
            "Dealer statements — revised timing provision",
        ),
        (
            f"The change starts on {long_date}. That day is covered by the new terms.",
            [
                "The branch file includes both parts and service charges.",
                f"We record the invoice date in {issued} and the payment date in {settled}.",
                f"The figures in {gross} are in {gross_unit}.",
            ],
            "Change to the date used for branch reporting",
        ),
        (
            f"Revised policy effective from {date} inclusive.",
            [
                f"Gross sales ({gross_unit})  ...  {gross}",
                f"Reserve ({reserve_unit})  ...  {reserve}",
                "Figures relate to direct sales only.",
            ],
            "Direct sales supplement — amendment of the timing test",
        ),
        (
            f"Section 4 as amended has effect from and including {long_date}.",
            [
                "The annex covers transactions under the supply agreement.",
                f"The value in {key} is unique within the annex.",
                f"The exemption indicator, {exempt}, is binary.",
            ],
            "Section 4 amendment concerning the controlling date",
        ),
        (
            f"<p>The revised rules begin on <time>{date}</time>, inclusive.</p>",
            [
                "<p>Merchant activity report</p>",
                f"<p>Invoice issued &mdash; <code>{escape(issued)}</code></p>",
                f"<p>Payment made &mdash; <code>{escape(settled)}</code></p>",
                f"<p>Reserve in {reserve_unit} &mdash; <code>{escape(reserve)}</code></p>",
            ],
            "Merchant report addendum — change to the governing date",
        ),
        (
            f"The first day covered by the new procedure is {long_date}.",
            [
                "What does the extract cover? Sales through regional agents.",
                f"How is a sale identified? By its unique code in {key}.",
                f"What does {gross} show? The gross amount, expressed in {gross_unit}.",
            ],
            "Revised guidance on which date counts for agent sales",
        ),
        (
            f"The updated convention applies on {date} and every day thereafter.",
            [
                f"Column {reserve} carries the reserve in {reserve_unit}.",
                f"Column {exempt} contains either 0 or 1.",
                "The ledger combines all service territories.",
            ],
            "Service ledger amendment to the date selection rule",
        ),
        (
            f"Starting with {long_date} itself, the revised terms are in effect.",
            [
                "The sales register now includes concession outlets.",
                f"Payment and invoice issue dates appear in {settled} and {issued}, respectively.",
                f"{key} is the register reference for an individual sale.",
            ],
            "Sales register circular — revised rule for timing the transition",
        ),
        (
            f"The new reporting basis begins on {long_date} (inclusive).",
            [
                "Contract accounts / monthly detail",
                f"{gross} — gross billings, in {gross_unit}",
                f"{reserve} — amount in reserve, in {reserve_unit}",
                f"{exempt} — exemption marker",
            ],
            "Contract accounts — amendment specifying the applicable date",
        ),
    )

    cutoff, notes, title = notices[index % len(notices)]
    instruction, issue, payment = _RULES[index % len(_RULES)]
    term = _TERMS[index % len(_TERMS)]
    return {
        "cutoff": cutoff,
        "notes": notes,
        "first": instruction.format(issue),
        "second": instruction.format(payment),
        "special": instruction.format(term),
        "glossary": {term: "invoice issue date"},
        "title": title,
        "define": list(_DEFINITIONS[index % len(_DEFINITIONS)]),
        "instruction": instruction,
    }
