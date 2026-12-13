"""single.py — templates for documents about ONE affected person.

Each function is one kind of document. It receives:
    b       the DocBuilder (writing desk) for this document
    people  the people the planner chose (here: exactly one)
and fills b with blocks. Every piece of PII goes through b.name() / b.field(),
so the notebook entries are written automatically.

Lines whose value comes back None (person lacks it, or the planner forbade it)
are simply left out by b.lines().
"""

from datetime import timedelta

from corpusgen.models import Density, Placement
from corpusgen.plan.templates.base import DocBuilder, E, template
from corpusgen.world import names

PROSE, TABLE, SIG, HEADER = Placement.PROSE, Placement.TABLE, Placement.SIGNATURE, Placement.HEADER


def _quote(lines: list[str], depth: int) -> str:
    """Prefix every line with '>' x depth, splitting multi-line entries first
    (signatures, two-line addresses), the way email clients quote replies."""
    flat = [part for line in lines for part in line.split("\n")]
    if depth == 0:
        return "\n".join(flat)
    marker = ">" * depth
    return "\n".join(f"{marker} {line}" if line else marker for line in flat)


def _ssn_forced(b: DocBuilder, p) -> bool:
    """True if the planner explicitly asked for this person's SSN to appear here
    (partial-SSN chains need it every time)."""
    d = b.directives.get(p.person_id)
    return d is not None and d.ssn_mode in ("full", "last4") and d.alias is not None


# ---- 7. HR offer / benefits letter ----------------------------------------------------

@template("hr_letter", ["pdf", "docx"], Density.SINGLE_PERSON, (1, 1), "HR/Letters")
def hr_letter(b: DocBuilder, people):
    p = people[0]
    b.title = "Benefits Enrollment Confirmation"
    b.heading(names.COMPANY_NAME)
    b.para(b.doc_date().strftime("%B %d, %Y"))
    b.lines([b.name(p), b.field(p, E.ADDRESS)])
    b.para(f"Dear {b.name(p)},")
    b.para(b.say("hr_opening"))
    b.filler("hr", b.size((1, 2), (3, 5)))

    rows = []
    for label, element in [("Social Security Number", E.SSN), ("Date of Birth", E.DOB),
                           ("Direct Deposit Account", E.FINANCIAL_ACCOUNT), ("Phone", E.PHONE)]:
        value = b.field(p, element, TABLE)
        if value:
            rows.append([label, value])
    if rows:
        b.table(["Field", "Value on file"], rows)

    b.filler("hr", b.size((1, 3), (3, 5)))
    if b.is_long:
        b.heading("Your benefit elections and per-paycheck cost")
        b.table(["Benefit", "Coverage level", "Your cost", "Company cost"], [
            [plan, level, f"${b.rng.randint(15, 220)}.{b.rng.randint(0, 99):02d}",
             f"${b.rng.randint(150, 700)}.{b.rng.randint(0, 99):02d}"]
            for plan, level in [("Medical", b.rng.choice(["Employee only", "Employee + spouse", "Family"])),
                                ("Dental", b.rng.choice(["Employee only", "Family"])),
                                ("Vision", "Employee only"), ("Basic life", "1x salary")]])
    b.para(b.say("hr_closing"))
    b.signature(b.staff_signature(b.pick_staff()))


# ---- 8. Insurance claim form ----------------------------------------------------------

@template("insurance_claim", ["scanned_pdf", "pdf"], Density.SINGLE_PERSON, (1, 1), "Claims/Submitted")
def insurance_claim(b: DocBuilder, people):
    p = people[0]
    claim_no = f"CLM-{b.rng.randint(2023, 2024)}-{b.rng.randint(100000, 999999)}"
    b.title = f"Claim {claim_no}"
    b.heading(f"{names.COMPANY_NAME} — Health Claim Form")
    b.lines([f"Claim number: {claim_no}", f"Date received: {b.doc_date():%m/%d/%Y}"])

    rows = [["Patient name", b.name(p, TABLE)]]
    for label, element in [("Insured ID number", E.HEALTH_INSURANCE_ID), ("Date of birth", E.DOB),
                           ("Home address", E.ADDRESS), ("Phone", E.PHONE), ("Diagnosis", E.MEDICAL)]:
        value = b.field(p, element, TABLE)
        if value:
            rows.append([label, value])
    b.table(["Item", "Details"], rows)
    if b.is_long:
        # Service lines, as in box 24 of a CMS-1500 claim form.
        lines = []
        for _ in range(b.rng.randint(2, 5)):
            code, desc = b.rng.choice(names.PROCEDURES)
            lines.append([f"{b.doc_date():%m/%d/%y}", "11", code, desc, f"${b.rng.randint(60, 900)}.00", "1"])
        b.table(["Date of service", "POS", "CPT", "Description", "Charges", "Units"], lines)
        b.para(f"Rendering provider: {b.provider()}")
    b.para(b.say("claim_note"))
    b.filler("claims", b.size((2, 3), (4, 7)))


# ---- 9. Patient intake form -----------------------------------------------------------

@template("patient_intake", ["scanned_pdf"], Density.SINGLE_PERSON, (1, 1), "Clinical/Intake")
def patient_intake(b: DocBuilder, people):
    p = people[0]
    b.title = "New Patient Intake"
    b.heading("NEW PATIENT INTAKE FORM")
    b.lines([
        f"Patient: {b.name(p)}",
        (f"DOB: {v}" if (v := b.field(p, E.DOB)) else None),
        (f"Phone: {v}" if (v := b.field(p, E.PHONE)) else None),
        (f"Driver's license: {v}" if (v := b.field(p, E.DRIVERS_LICENSE)) else None),
        (f"Insurance member ID: {v}" if (v := b.field(p, E.HEALTH_INSURANCE_ID)) else None),
    ])
    reason = b.field(p, E.MEDICAL)
    b.para(f"Reason for visit / history: {reason}" if reason else "Reason for visit: annual wellness exam")
    b.filler("clinical", b.size((1, 2), (4, 6)))
    b.para("Patient signature: ____________________   Date: ____________")


# ---- 10. ID document scan ----------------------------------------------------------------

@template("id_scan", ["scanned_pdf", "png"], Density.SINGLE_PERSON, (1, 1), "Clinical/ID_Scans")
def id_scan(b: DocBuilder, people):
    p = people[0]
    b.title = "Identity Verification"
    b.heading("IDENTITY VERIFICATION — COPY ON FILE")
    passport = b.field(p, E.PASSPORT)
    license_ = None if passport else b.field(p, E.DRIVERS_LICENSE)
    b.lines([
        f"Name: {b.name(p)}",
        (f"Date of birth: {v}" if (v := b.field(p, E.DOB)) else None),
        (f"Passport no.: {passport}" if passport else None),
        (f"Driver license: {license_}" if license_ else None),
        (f"Address: {v}" if (v := b.field(p, E.ADDRESS)) else None),
    ])
    b.para("Verified by front desk. Original returned to patient.")
    b.filler("clinical", 1)


# ---- 11. Customer support email ------------------------------------------------------------

@template("support_email", ["eml"], Density.SINGLE_PERSON, (1, 1), "Mail/Support")
def support_email(b: DocBuilder, people):
    """A support conversation. The file is the NEWEST message; older messages are
    quoted underneath with '>' (one more '>' per level), as email clients do."""
    p = people[0]
    staff = b.pick_staff()
    customer_email = b.field(p, E.EMAIL, HEADER)
    subject = b.rng.choice(["Billing question", "Your recent statement", "Update to my account", "Payment issue"])
    first_date = b.doc_date()
    messages = []          # (author_label, date, [lines]) oldest first

    # 1. Customer's original question.
    ask = ["Hello, I have a question about my latest statement and a charge I don't recognise."]
    if b.rng.random() < 0.5 and (phone := b.field(p, E.PHONE)):
        ask.append(f"You can reach me at {phone} during the day.")
    ask.append(f"Thanks, {b.name(p)}")
    messages.append((customer_email or "a customer", first_date, ask))

    # 2. Staff reply: the PII-heavy part (card, SSN for verification, phone).
    reply = [f"Hi {b.name(p)},", "", b.say("support_opening"), ""]
    reply += [t for t in b.filler_text("support", b.size((1, 2), (2, 4)))]
    if (card := b.field(p, b.rng.choice([E.CARD_LAST4, E.CARD_LAST4, E.PAYMENT_CARD]))):
        reply.append(f"The payment was made with {card} and has now been applied to your balance.")
    if _ssn_forced(b, p) or b.rng.random() < 0.3:
        if (ssn := b.field(p, E.SSN)):
            reply.append(f"For security we verified your identity using SSN {ssn}.")
    if (phone := b.field(p, E.PHONE)):
        reply.append(f"We'll call you at {phone} if anything else is needed.")
    reply += ["", b.say("support_closing"), "", b.staff_signature(staff)]
    messages.append((staff.email, first_date + timedelta(days=b.rng.randint(1, 3)), reply))

    if b.is_long:
        # 3. Customer follow-up, sometimes with an address change.
        follow = ["Thanks for looking into this."]
        if b.rng.random() < 0.5 and (address := b.field(p, E.ADDRESS)):
            follow += ["Also, I moved recently. Please update my mailing address to:", address]
        follow += [b.rng.choice(["Will the late fee be removed as well?",
                                 "Can you confirm the next statement will be correct?"]),
                   b.name(p)]
        messages.append((customer_email or "a customer", messages[-1][1] + timedelta(days=1), follow))
        # 4. Staff closing reply (no new PII, ordinary text).
        if b.rng.random() < 0.7:
            close = [f"Hi {p.first},", ""] + b.filler_text("support", b.rng.randint(1, 3)) + [
                "", b.say("support_closing"), "", staff.full_name]
            messages.append((staff.email, messages[-1][1] + timedelta(days=b.rng.randint(1, 2)), close))

    # Newest message on top, each older one quoted one level deeper.
    newest_author, newest_date, newest_lines = messages[-1]
    b.meta = {
        "From": newest_author if "@" in newest_author else staff.email,
        "To": (customer_email or "billing@" + names.COMPANY_DOMAIN) if newest_author == staff.email else staff.email,
        "Subject": ("Re: " * (len(messages) - 1)) + subject,
        "Date": f"{newest_date:%a, %d %b %Y} 10:{b.rng.randint(10, 59)}:00 -0500",
    }
    b.title = b.meta["Subject"]
    b.para("\n".join(newest_lines))
    for depth, (author, when, lines) in enumerate(reversed(messages[:-1]), 1):
        b.para(_quote([f"On {when:%a, %b %d, %Y}, {author} wrote:"], depth - 1)
               + "\n" + _quote(lines, depth))


# ---- 12. IT password-reset ticket ------------------------------------------------------------

@template("password_reset_ticket", ["txt", "html"], Density.SINGLE_PERSON, (1, 1), "IT/Tickets")
def password_reset_ticket(b: DocBuilder, people):
    p = people[0]
    ticket = f"INC{b.rng.randint(1000000, 9999999)}"
    b.title = f"Ticket {ticket}"
    b.heading(f"Service Desk Ticket {ticket}")
    b.lines([
        f"Status: Resolved   Priority: P3   Opened: {b.doc_date():%Y-%m-%d}",
        f"Requester: {b.name(p)}",
        (f"Contact email: {v}" if (v := b.field(p, E.EMAIL)) else None),
    ])
    creds = b.field(p, E.CREDENTIALS)
    if creds:
        b.para(f"User locked out of patient portal. Reset completed. Temporary login issued: {creds}. "
               "User asked to change password at next sign-in.")
    else:
        b.para("User locked out of patient portal. Reset link sent to the email on file.")
    b.filler("it", b.size((2, 3), (4, 6)))


# ---- 13. CRM screenshot ------------------------------------------------------------------------

@template("crm_screenshot", ["png"], Density.SINGLE_PERSON, (1, 1), "Exports/Screenshots")
def crm_screenshot(b: DocBuilder, people):
    p = people[0]
    b.title = "CRM - Contact record"
    b.heading("Northwind CRM  >  Contacts  >  Record view")
    rows = [["Name", b.name(p, TABLE)]]
    for label, element in [("Email", E.EMAIL), ("Phone", E.PHONE),
                           ("Address", E.ADDRESS), ("Date of birth", E.DOB)]:
        value = b.field(p, element, TABLE)
        if value:
            rows.append([label, value])
    b.table(["Field", "Value"], rows)
    b.filler("support", 1)
