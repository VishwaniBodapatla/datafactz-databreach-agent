"""clean.py — documents that contain NO affected individual's personal data.

Two groups:
  * density NONE          -> truly boring: newsletters, policies, meeting notes, menus.
                             A correct system finds NOTHING here.
  * density BUSINESS_ONLY -> looks like PII but isn't: vendor invoices (order numbers
                             shaped like SSNs, a company's address), staff-only memos
                             (employee signatures). Every look-alike is recorded as a Trap.

These documents test PRECISION, and they are where cheap triage saves LLM cost.
"""

from corpusgen.models import Density, TrapKind
from corpusgen.plan.templates.base import DocBuilder, template
from corpusgen.world import names

NEWSLETTER_ITEMS = [
    "The Dayton clinic will extend Saturday hours starting next month.",
    "Congratulations to the claims team for reducing average processing time by 12%.",
    "Open enrollment reminders will be sent in October. No action is needed yet.",
    "The parking garage on Level 2 will be resurfaced over the holiday weekend.",
    "Our annual food drive collected over 1,400 pounds of donations. Thank you!",
    "IT reminds everyone to lock workstations when stepping away.",
    "The wellness committee is starting a lunchtime walking group on Wednesdays.",
]

POLICY_TOPICS = {
    "Remote Work Policy": [
        "Employees may work remotely up to three days per week with manager approval.",
        "Company equipment must be used for all work involving patient information.",
        "Public Wi-Fi may only be used together with the company VPN.",
    ],
    "Records Retention Policy": [
        "Claims records are retained for seven years after the final payment.",
        "Paper records awaiting destruction must be stored in locked shred bins.",
        "Departments review their retention schedules every January.",
    ],
    "Acceptable Use Policy": [
        "Company systems are provided for business purposes.",
        "Personal software may not be installed on company devices.",
        "Suspected phishing emails must be reported to the service desk.",
    ],
}

MEETING_LINES = [
    "Reviewed Q3 backlog; claims queue down to 1,180 open items.",
    "Agreed to pilot the new intake scanner at two clinics.",
    "Budget for the call-center headset refresh approved.",
    "Action: IT to share the updated laptop imaging schedule.",
    "Action: HR to circulate the revised onboarding checklist.",
    "Next review meeting moved to the first Tuesday of the month.",
]

MENU_ITEMS = ["Tomato basil soup", "Grilled chicken wrap", "Vegetable stir-fry",
              "Caesar salad", "Black bean burger", "Lemon sponge cake"]

VENDORS = [
    ("Ridgeline Medical Supply Co.", "400 Commerce Park Drive, Columbus, OH 43219"),
    ("Brightpath Office Solutions", "77 Industrial Way, Erie, PA 16509"),
    ("Clearwater Linen Services", "1250 Harbor Road, Buffalo, NY 14203"),
    ("Apex Courier Partners", "9 Depot Street, Raleigh, NC 27601"),
]


# =============================================================================
# Density NONE: nothing to find
# =============================================================================

@template("newsletter", ["pdf", "html"], Density.NONE, (0, 0), "Communications/Newsletters")
def newsletter(b: DocBuilder, people):
    b.title = "Northwind Meridian Monthly"
    b.heading(f"Northwind Meridian Monthly — {b.doc_date():%B %Y}")
    for item in b.rng.sample(NEWSLETTER_ITEMS, 4):
        b.para(item)
    b.filler("general", b.size((2, 4), (6, 9)))


@template("policy_doc", ["pdf", "docx"], Density.NONE, (0, 0), "Policies")
def policy_doc(b: DocBuilder, people):
    topic = b.rng.choice(sorted(POLICY_TOPICS))
    b.title = topic
    b.heading(f"{names.COMPANY_NAME}: {topic}")
    b.para(f"Effective date: {b.doc_date():%B %d, %Y}. Owner: Compliance Office.")
    for i, rule in enumerate(POLICY_TOPICS[topic], 1):
        b.para(f"{i}. {rule}")
    b.filler("hr", b.size((1, 2), (2, 4)))
    for text in b.filler_text("policy", b.size((0, 0), (3, 6))):
        b.para(text)


@template("meeting_notes", ["docx", "txt"], Density.NONE, (0, 0), "Operations/Meetings")
def meeting_notes(b: DocBuilder, people):
    b.title = "Operations Weekly Notes"
    b.heading(f"Operations weekly sync — {b.doc_date():%Y-%m-%d}")
    b.para("Attendees: Claims, IT, HR, Patient Accounts")
    b.para("\n".join(f"- {line}" for line in b.rng.sample(MEETING_LINES, 4)))
    for item in b.filler_text("minutes", b.size((1, 2), (5, 9))):
        b.para(f"- {item}")


@template("menu_notice", ["html", "png"], Density.NONE, (0, 0), "Facilities")
def menu_notice(b: DocBuilder, people):
    b.title = "Cafeteria Menu"
    b.heading("This week in the cafeteria")
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    b.table(["Day", "Special"], [[d, b.rng.choice(MENU_ITEMS)] for d in days])


# =============================================================================
# Density BUSINESS_ONLY: look-alikes, all recorded as traps
# =============================================================================

def ssn_like_order_number(b: DocBuilder) -> str:
    """'482-19-3375' — exactly SSN-shaped, but it's an order number."""
    number = f"{b.rng.randint(100, 899)}-{b.rng.randint(10, 99)}-{b.rng.randint(1000, 9999)}"
    return b.trap(TrapKind.SSN_LIKE_ORDER_NUMBER, number,
                  "Purchase order number formatted like an SSN; labelled 'PO' in context.")


@template("vendor_invoice", ["pdf", "scanned_pdf"], Density.BUSINESS_ONLY, (0, 0), "Finance/AccountsPayable")
def vendor_invoice(b: DocBuilder, people):
    vendor, address = b.rng.choice(VENDORS)
    b.title = f"Invoice from {vendor}"
    b.heading(f"INVOICE — {vendor}")
    b.para(b.trap(TrapKind.BUSINESS_CONTACT, address,
                  "A company's business address, not a person's home address."))
    b.para(f"Bill to: Accounts Payable, {names.COMPANY_NAME}")

    rows = []
    for _ in range(b.rng.randint(2, 4)):
        po = ssn_like_order_number(b)
        rows.append([f"PO {po}", f"{b.rng.randint(1, 40)} units", f"${b.rng.randint(80, 4000)}.00"])
    b.table(["Order", "Quantity", "Amount"], rows)
    b.filler("finance", b.size((1, 2), (3, 5)))
    b.para(f"Questions: billing@{vendor.split()[0].lower()}.example")


@template("staff_memo", ["eml", "docx"], Density.BUSINESS_ONLY, (0, 0), "Mail/Internal")
def staff_memo(b: DocBuilder, people):
    sender, receiver = b.rng.sample(b.staff, 2)
    subject = b.rng.choice(["Schedule change for next week", "Printer on 3rd floor",
                            "Reminder: timesheets due Friday", "Team lunch on Thursday"])
    b.title = subject
    b.meta = {"From": sender.email, "To": receiver.email, "Subject": subject,
              "Date": f"{b.doc_date():%a, %d %b %Y} 14:{b.rng.randint(10, 59)}:00 -0500"}
    b.para(f"Hi {receiver.first},")
    b.para(b.rng.choice(MEETING_LINES))
    b.filler("general", b.size((1, 1), (2, 4)))
    b.para("Thanks,")
    b.signature(b.staff_signature(sender))
