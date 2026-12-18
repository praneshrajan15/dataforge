from html import escape


_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

_LABELS = (
    "Elwick", "Torsa", "Beldon", "Rimel", "Kavro", "Heslin", "Wentra",
    "Mivon", "Jorla", "Senwick", "Ostrel", "Zanth", "Belvi", "Nymar",
    "Vaylen", "Delsa", "Astor", "Perwyn", "Calvia",
)

_DEFINITIONS = (
    ("{} means the date of issue of the invoice.", "{} means the date of payment."),
    ("{} is the invoice issue date.", "{} is the settlement date."),
    ("{} denotes the day the invoice was issued.", "{} denotes the day the bill was paid."),
    ("{} means the issue date on the invoice.", "{} means the payment date."),
    ("{} is the date the seller issued the invoice.", "{} is the date the buyer paid the bill."),
    ("{} refers to the invoice date.", "{} refers to the settlement date."),
    ("{} means the day of invoice issue.", "{} means the day of payment."),
)

_DIRECTIONS = (
    (
        "Use {} to decide whether to report the line under the revised procedure.",
        "the invoice issue date",
        "the payment date",
    ),
    (
        "Check {} for each line. If it is the start date or later, apply the change.",
        "the issue date printed on the invoice",
        "the date of settlement",
    ),
    (
        "Choose the rule for each item using {}.",
        "the date the seller issued the invoice",
        "the date the buyer made payment",
    ),
    (
        "Use the reporting procedure that applied on {}.",
        "the date the invoice was issued",
        "the date the bill was paid",
    ),
    (
        "Check {} to decide whether the change applies to an entry.",
        "the invoice date",
        "the payment date",
    ),
    (
        "Apply the new rule if {} is on or after the first day covered by the change.",
        "the date of invoice issue",
        "the date of payment",
    ),
    (
        "To decide which entries qualify for the new treatment, check {} on each one.",
        "the invoice issue date",
        "the settlement date",
    ),
    (
        "Use {} to place the entry in the old or new reporting period.",
        "the day the supplier issued the invoice",
        "the day the customer paid the bill",
    ),
    (
        "Report each line under the terms in effect on {}.",
        "the date of issue on the invoice",
        "the date of settlement",
    ),
    (
        "Compare {} with the start date to choose between the two procedures.",
        "the invoice date",
        "the payment date",
    ),
    (
        "Use {} to tell whether the change covers an item.",
        "the date the invoice was issued",
        "the date the payment was made",
    ),
    (
        "Use {} as the deciding date for this change in reporting.",
        "the invoice issue date",
        "the settlement date",
    ),
    (
        "Use the new scheme for a line if {} falls on or after the day the scheme begins.",
        "the day of invoice issue",
        "the day of payment",
    ),
    (
        "For each entry, check which rule was in force on {} and use that rule.",
        "the date of issue of the invoice",
        "the date the customer paid",
    ),
    (
        "Check {} to see whether the new procedure covers the transaction.",
        "the issue date of the invoice",
        "the payment date for the transaction",
    ),
    (
        "Select the old or new method for the row based on {}.",
        "the invoice issue date",
        "the date of payment",
    ),
)


def prose(index: int, fields: dict, scales: dict, date: str) -> dict:
    year, month, day = date.split("-")
    written = f"{int(day)} {_MONTHS[int(month) - 1]} {year}"
    key, gross, reserve = fields["key"], fields["gross"], fields["reserve"]
    issued, settled, exempt = fields["issued"], fields["settled"], fields["exempt"]
    units = {1: "whole currency units", 100: "cents"}
    gross_unit = units[scales["gross"]]
    reserve_unit = units[scales["reserve"]]

    sections = (
        (
            f"The revised procedure starts on {written}. It covers that day in full.",
            [
                "Fibre connections | Installation fees",
                f"Each connection fee has a separate reference in {key}.",
                f"The gross fee in {gross} is in {gross_unit}.",
            ],
            "Connection fees — amendment to the date used for reporting",
        ),
        (
            f"<p>New rule effective from <b>{date}</b> inclusive.</p>",
            [
                "<p>Monthly coffee roasting account</p>",
                f"<p>Reserve ({reserve_unit}) &hellip; <code>{escape(reserve)}</code></p>",
                f"<p>Exemption flag &hellip; <code>{escape(exempt)}</code></p>",
            ],
            "Roasting charges — change to the date rule",
        ),
        (
            f"The first day of the new reporting period is {date}.",
            [
                "Day passes for shared offices",
                f"{issued} records the invoice issue date and {settled} records the payment date.",
                f"Each row has a different pass reference in {key}.",
            ],
            "Office pass sales — revised rule for assigning reporting periods",
        ),
        (
            f"The updated terms cover {written} and each day after it.",
            [
                "Grower accounts",
                "The list covers fruit grading at the packing house.",
                f"Gross charge  [{gross}]  {gross_unit}",
                f"Reserve       [{reserve}]  {reserve_unit}",
            ],
            "Grading charges — change to the date that determines the terms",
        ),
        (
            f"The change applies from the start of {written}.",
            [
                "Studio accounts for packaging design work",
                f"Each design fee has a unique number in the column headed {key}.",
                f"The only values in {exempt} are 0 and 1.",
            ],
            "Design fees supplement amending the reporting date test",
        ),
        (
            f"<p>First day under the amended procedure<br><strong>{date}</strong></p>",
            [
                "<p>Quarry sales by load</p>",
                f"<p><b>{escape(settled)}</b> — payment date</p>",
                f"<p><b>{escape(issued)}</b> — invoice issue date</p>",
                f"<p><b>{escape(gross)}</b> — gross sales in {gross_unit}</p>",
            ],
            "Quarry sales notice changing the date used for each load",
        ),
        (
            f"The new method applies from {date}, including the first day.",
            [
                "Uniform embroidery orders",
                f"Order line number / {key}",
                f"Reserve in {reserve_unit} / {reserve}",
                f"Exemption status (0 or 1) / {exempt}",
            ],
            "Uniform orders — amendment to the timing of the new method",
        ),
        (
            f"The replacement rule starts on {written}, including that date.",
            [
                "The service centres report tyre fitting charges by vehicle.",
                f"The amount in {gross} is the gross charge in {gross_unit}.",
                f"The entry in {reserve} is in {reserve_unit}.",
            ],
            "Service centre accounts — revised date for choosing the rule",
        ),
        (
            f"The revised policy covers the period starting on {written} inclusive.",
            [
                "League accounts    Club affiliation fees",
                f"Payment date       {settled}",
                f"Invoice date       {issued}",
                f"Exemption code     {exempt}",
            ],
            "Club fees — revised policy on which date counts",
        ),
        (
            f"<p>New procedure in effect on {date} and every day after that.</p>",
            [
                "<p>Fuel card purchases</p>",
                f"<p>The card statement uses <em>{escape(key)}</em> to identify each purchase.</p>",
                f"<p>The reserve in <em>{escape(reserve)}</em> is in {reserve_unit}.</p>",
            ],
            "Fuel card statement amendment on the date for each purchase",
        ),
        (
            f"Start of the amended scheme (inclusive) — {date}.",
            [
                "Calibration workshop",
                f"a) {gross} shows the gross fee in {gross_unit}.",
                f"b) {exempt} holds a one-digit flag, either 0 or 1.",
                "The workshop bills separately for each instrument.",
            ],
            "Calibration fees — change to the date test for the scheme",
        ),
        (
            f"The new reporting rule includes {written} as its opening day.",
            [
                "Festival sponsorship accounts",
                f"Each sponsorship charge has its own code in {key}.",
                f"The invoice issue date is in {issued}. The payment date is in {settled}.",
            ],
            "Sponsorship accounts — amendment specifying which date to check",
        ),
        (
            f"The revision applies on {written} and continues from then on.",
            [
                "Return for household furniture assembly",
                f"Gross labour charges appear under {gross} in {gross_unit}.",
                f"The reserve figure appears under {reserve} in {reserve_unit}.",
                f"Each labour charge has a distinct reference under {key}.",
            ],
            "Assembly charges — amended instruction on choosing the reporting date",
        ),
    )
    cutoff, notes, title = sections[index % len(sections)]
    direction, issue, payment = _DIRECTIONS[index % len(_DIRECTIONS)]
    term = _LABELS[index % len(_LABELS)]
    return {
        "cutoff": cutoff,
        "notes": notes,
        "first": direction.format(issue),
        "second": direction.format(payment),
        "special": direction.format(term),
        "glossary": {term: "invoice issue date"},
        "title": title,
        "define": list(_DEFINITIONS[index % len(_DEFINITIONS)]),
        "instruction": direction,
    }
