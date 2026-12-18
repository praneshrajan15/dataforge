from html import escape


_MONTH_NAMES = (
    "January February March April May June July August September October November December"
).split()

_LOCAL_NAMES = (
    "Veldin", "Orvay", "Talvek", "Brinna", "Nerlo", "Keldra", "Dovek",
    "Pellin", "Ruvia", "Marnet", "Eldro", "Quorin", "Avren", "Luska",
    "Brevon", "Ondel", "Firren",
)

_WORDING = (
    (
        "Choose the reporting method for each line according to {}.",
        "the date of issue of its invoice",
        "the date of its payment",
    ),
    (
        "It is {} that places a transaction under one set of terms or the other.",
        "the date printed as the invoice issue date",
        "the date recorded as the settlement date",
    ),
    (
        "Bring a transaction into the new scheme if {} is on or after commencement.",
        "the day the invoice was issued",
        "the day payment took place",
    ),
    (
        "To work out whether a line qualifies for the change, look at {}.",
        "the date of issue recorded on the invoice",
        "the date the payer settled the account",
    ),
    (
        "For the choice of reporting convention, {} is decisive.",
        "the invoice's date of issue",
        "the payment date",
    ),
    (
        "Group records by {} for the change in reporting method. "
        "The day of the switch belongs to the new system.",
        "the issue date on the invoice",
        "the settlement date for the transaction",
    ),
    (
        "Which rules cover a particular item? That depends solely on {}.",
        "the date of issue of the invoice",
        "the date the item was paid for",
    ),
    (
        "Use {} as the point of reference for bringing an entry within the new provisions.",
        "the date the business issued its invoice",
        "the date the customer made the payment",
    ),
    (
        "For each item, establish whether the revision is in force as of {}.",
        "the invoice issue date",
        "the date of payment",
    ),
    (
        "Base the choice between the two reporting methods on {} alone.",
        "the date an invoice was issued for the transaction",
        "the date the transaction was settled",
    ),
    (
        "An entry moves to the new method when {} reaches or passes the start date.",
        "the date on which the invoice was issued",
        "the date on which payment was made",
    ),
    (
        "Use the rules in force on {} for each transaction.",
        "the invoice date",
        "the settlement date",
    ),
    (
        "In assigning an entry to the earlier or later scheme, {} takes precedence.",
        "the date the seller issued the invoice",
        "the date the buyer paid",
    ),
    (
        "Select the applicable version of the rules by checking {} against commencement.",
        "the invoice's issue date",
        "the date of settlement",
    ),
    (
        "Apply the change to a line precisely when {} is on or beyond the opening day.",
        "the day of invoice issue",
        "the day of payment",
    ),
)

_MEANINGS = (
    (
        "By {} we mean the date the invoice was issued.",
        "By {} we mean the date the payment was made.",
    ),
    (
        "{} identifies the invoice's date of issue.",
        "{} identifies the transaction's settlement date.",
    ),
    (
        "In this return, {} means the invoice date.",
        "In this return, {} means the payment date.",
    ),
    (
        "{} is our term for the day of invoice issue.",
        "{} is our term for the day of settlement.",
    ),
    (
        "{} names the date on which the seller issued the invoice.",
        "{} names the date on which the buyer paid.",
    ),
    (
        "The expression {} denotes the issue date on the invoice.",
        "The expression {} denotes the date of payment.",
    ),
    (
        "{} is the date of issue of the relevant invoice.",
        "{} is the date of settlement of the relevant transaction.",
    ),
    (
        "{} means the date on which the invoice was issued.",
        "{} means the date on which the transaction was paid for.",
    ),
)


def prose(index: int, fields: dict, scales: dict, date: str) -> dict:
    year, month, day = date.split("-")
    written = f"{int(day)} {_MONTH_NAMES[int(month) - 1]} {year}"
    ref = fields["key"]
    bill = fields["issued"]
    paid = fields["settled"]
    amount = fields["gross"]
    held = fields["reserve"]
    flag = fields["exempt"]
    units = {1: "whole currency units", 100: "cents"}
    gross_unit = units[scales["gross"]]
    reserve_unit = units[scales["reserve"]]

    fragments = (
        (
            f"The replacement scheme covers {written} as well as all later days.",
            [
                "Auction office | Consignment fees",
                f"Lot entries have separate line numbers under {ref}.",
                f"Gross fee figures under {amount} are quoted in {gross_unit}.",
            ],
            "Correction to the date provision for consignment fees",
        ),
        (
            f"<div>New rules in operation from <b>{date}</b>, including that day.</div>",
            [
                "<h4>Cold storage charges by warehouse</h4>",
                f"<dl><dt>{escape(held)}</dt><dd>Reserve in {reserve_unit}</dd></dl>",
                f"<dl><dt>{escape(flag)}</dt><dd>Exemption code (0 or 1)</dd></dl>",
            ],
            "Cold storage accounts | New rule for choosing the operative date",
        ),
        (
            f"The opening day of the amended arrangement is {written}.",
            [
                "This sheet accompanies the cinema licensing return.",
                f"The invoice was issued on the day in {bill}. Payment was made on the day in {paid}.",
                f"Each licence charge appears once under its own number in {ref}.",
            ],
            "Film licensing returns — change in the date used to classify charges",
        ),
        (
            f"The new method comes into use on {date}, with that date included.",
            [
                "BERTH RENTALS",
                f"Gross rent / {gross_unit} / {amount}",
                f"Reserve / {reserve_unit} / {held}",
                "Annual and seasonal bookings appear together.",
            ],
            "Marina accounts bulletin revising the timing of the changeover",
        ),
        (
            f"Our new terms cover the period beginning with {written}, inclusive.",
            [
                "This is the monthly tally of printing work for publishers.",
                f"We call each job line by the reference in {ref}.",
                f"We enter either 1 or 0 in {flag}.",
            ],
            "Print charges addendum amending the date test",
        ),
        (
            f"New convention adopted with effect on {written} and all subsequent days.",
            [
                "Freight detail, rail movements",
                f"1. {paid} records when payment was made.",
                f"2. {bill} records when the invoice was issued.",
                f"3. {amount} records gross freight in {gross_unit}.",
            ],
            "Rail freight circular replacing the provision on applicable dates",
        ),
        (
            f"<p><em>{written}</em> is day one of the new reporting method.</p>",
            [
                "<p>Extract for concert hall bookings</p>",
                f"<p>Booking line ID &rarr; <b>{escape(ref)}</b></p>",
                f"<p>Reserve ({reserve_unit}) &rarr; <b>{escape(held)}</b></p>",
            ],
            "Revised date criterion for venue hire reporting",
        ),
        (
            f"The replacement rules run from {date} inclusive.",
            [
                "Return of reusable crate hire",
                f"{amount} (gross) uses {gross_unit}.",
                f"{flag} is the exemption field. Its two possible entries are 0 and 1.",
            ],
            "Crate hire return — variation of the timing clause",
        ),
        (
            f"Count {written} as the first day of the amended scheme.",
            [
                "The extract lists charges for collections of recovered glass.",
                f"Two calendar fields appear here, {bill} for invoice issue and {paid} for settlement.",
                f"Amounts under {held} represent reserves in {reserve_unit}.",
            ],
            "Collection charges — revised basis for selecting the relevant date",
        ),
        (
            f"Revised treatment in effect on {date} and from that day forward.",
            [
                "Equipment pool   /   Monthly rentals",
                f"Record number [{ref}] — unique to the rental line",
                f"Gross hire [{amount}] — in {gross_unit}",
                f"Reserve [{held}] — in {reserve_unit}",
            ],
            "Equipment pool amendment on when the revised treatment applies",
        ),
        (
            f"The new provisions extend to {written} itself and to every later date.",
            [
                "This account brings together stall charges across the produce markets.",
                f"Column heading {paid} indicates payment date.",
                f"Column heading {bill} indicates date of invoice issue.",
            ],
            "Market charges notice changing the governing date provision",
        ),
        (
            f"<p>Period under the new terms<br>From {date} onwards (inclusive)</p>",
            [
                "<p>Harbour dues &middot; Vessel calls</p>",
                f"<p><i>{escape(ref)}</i> distinguishes each charge line.</p>",
                f"<p><i>{escape(flag)}</i> carries one digit, either 0 or 1.</p>",
                f"<p><i>{escape(amount)}</i> gives gross dues in {gross_unit}.</p>",
            ],
            "Harbour dues supplement revising the rule on dates",
        ),
        (
            f"The revised convention begins with, and includes, {written}.",
            [
                "The statement covers reproduction rights for library recordings.",
                f"The reserve figure in {held} is expressed in {reserve_unit}.",
                f"The reference in {ref} belongs to just one statement line.",
            ],
            "Licensing income — amendment to the timing of the reporting switch",
        ),
    )

    cutoff, notes, title = fragments[index % len(fragments)]
    instruction, invoice, payment = _WORDING[index % len(_WORDING)]
    term = _LOCAL_NAMES[index % len(_LOCAL_NAMES)]
    return {
        "cutoff": cutoff,
        "notes": notes,
        "first": instruction.format(invoice),
        "second": instruction.format(payment),
        "special": instruction.format(term),
        "glossary": {term: "date of issue of the invoice"},
        "title": title,
        "define": list(_MEANINGS[index % len(_MEANINGS)]),
        "instruction": instruction,
    }
