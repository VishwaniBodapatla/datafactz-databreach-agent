"""multi.py — documents that expose SEVERAL people at once.

  claims_thread    email between staff discussing 2-5 patients   (FEW_PEOPLE)
  claims_batch     small spreadsheet of 2-5 claims               (FEW_PEOPLE)
  payroll_export   big employee export: SSN + bank account       (MANY_PEOPLE, up to the 80-person roster)
  customer_export  customer list: contact details + cards        (MANY_PEOPLE)

Spreadsheet rows keep every column; a missing value becomes an empty cell,
exactly like a real export where some fields were never filled in.
"""

from datetime import timedelta

from corpusgen.models import Density, Placement
from corpusgen.plan.templates.base import DocBuilder, E, template

TABLE = Placement.TABLE


def _cell(b: DocBuilder, p, element) -> str:
    """One spreadsheet/table cell: the value, or '' if the person has none."""
    return b.field(p, element, TABLE) or ""


# ---- 14. Email thread about claims (2-5 people) ------------------------------------------

@template("claims_thread", ["eml"], Density.FEW_PEOPLE, (2, 5), "Mail/Claims")
def claims_thread(b: DocBuilder, people):
    """Staff emailing about a list of patients. The file is the newest message;
    older messages are quoted underneath, one '>' deeper per level."""
    from corpusgen.plan.templates.single import _quote
    sender, receiver = b.rng.sample(b.staff, 2)
    subject = b.rng.choice(["Pending claims for review", "Escalations this week",
                            "Claims needing physician notes"])
    when = b.doc_date()
    messages = []                       # (author, date, lines) oldest first

    # 1. The original list. Each line is built once (answer key recorded once)...
    start = b.mark()
    patient_lines = []
    for p in people:
        parts = [b.name(p)]
        if (v := b.field(p, E.DOB)):
            parts.append(f"DOB {v}")
        if (v := b.field(p, E.MEDICAL)):
            parts.append(v)
        if b.rng.random() < 0.5 and (v := b.field(p, E.SSN_LAST4)):
            parts.append(f"SSN {v}")
        patient_lines.append("- " + ", ".join(parts))
    end = b.mark()
    messages.append((sender.email, when, [f"Hi {receiver.first},",
                     "Here are the open items I mentioned. Can you take a look before Friday?",
                     *patient_lines, "Thanks,", sender.full_name]))

    # 2. The reply repeats every line with a status: the same values appear again,
    #    so the answer key records them again (repeat_range).
    statuses = ["approved", "pending physician notes", "sent back for coding", "escalated to supervisor"]
    reply = [f"Hi {sender.first},", "I went through the list. Status for each one below:"]
    reply += [f"{line}: {b.rng.choice(statuses)}" for line in patient_lines]
    b.repeat_range(start, end)
    reply += b.filler_text("claims", b.size((1, 2), (2, 3)))
    reply += ["Thanks,", b.staff_signature(receiver)]
    messages.append((receiver.email, when + timedelta(days=b.rng.randint(1, 3)), reply))

    if b.is_long:
        # 3. Follow-up about ONE patient, with a phone number for the provider callback.
        p0 = people[0]
        follow = [f"Thanks {receiver.first}. One more question on {b.name(p0)}:"]
        follow += b.filler_text("claims", b.rng.randint(1, 2))
        if (phone := b.field(p0, E.PHONE)):
            follow.append(f"The member asked us to call back at {phone}.")
        follow += ["Thanks,", sender.first]
        messages.append((sender.email, messages[-1][1] + timedelta(days=1), follow))
        # 4. Short acknowledgement.
        if b.rng.random() < 0.7:
            messages.append((receiver.email, messages[-1][1] + timedelta(days=1),
                             [f"Will do, {sender.first}. I'll update the case notes today.", receiver.first]))

    newest_author, newest_date, newest_lines = messages[-1]
    other = sender.email if newest_author == receiver.email else receiver.email
    b.meta = {"From": newest_author, "To": other, "Subject": ("Re: " * (len(messages) - 1)) + subject,
              "Date": f"{newest_date:%a, %d %b %Y} 09:{b.rng.randint(10, 59)}:00 -0500"}
    b.title = b.meta["Subject"]
    b.para(_quote(newest_lines, 0))
    for depth, (author, date_, lines) in enumerate(reversed(messages[:-1]), 1):
        b.para(_quote([f"On {date_:%a, %b %d, %Y}, {author} wrote:"], depth - 1) + "\n" + _quote(lines, depth))


# ---- 15. Small claims batch (2-5 people) ---------------------------------------------------

@template("claims_batch", ["csv", "xlsx"], Density.FEW_PEOPLE, (2, 5), "Claims/Batches")
def claims_batch(b: DocBuilder, people):
    b.title = f"Claims batch {b.doc_date():%Y%m%d}"
    header = ["claim_id", "patient_name", "dob", "diagnosis", "phone"]
    rows = []
    for p in people:
        rows.append([
            f"CLM{b.rng.randint(100000, 999999)}",
            b.name(p, TABLE),
            _cell(b, p, E.DOB),
            _cell(b, p, E.MEDICAL),
            _cell(b, p, E.PHONE),
        ])
    b.table(header, rows)


# ---- 16. Payroll export (many people; also used for the 80-person roster) -----------------

@template("payroll_export", ["xlsx", "csv"], Density.MANY_PEOPLE, (10, 80), "HR/Payroll")
def payroll_export(b: DocBuilder, people):
    b.title = f"Payroll export {b.doc_date():%Y-%m}"
    header = ["Employee ID", "Employee Name", "SSN", "Date of Birth", "Direct Deposit", "Home Address"]
    rows = []
    for p in people:
        rows.append([
            f"E{b.rng.randint(10000, 99999)}",
            b.name(p, TABLE),
            _cell(b, p, E.SSN),
            _cell(b, p, E.DOB),
            _cell(b, p, E.FINANCIAL_ACCOUNT),
            _cell(b, p, E.ADDRESS),
        ])
    b.table(header, rows)


# ---- 17. Customer export (many people) -------------------------------------------------------

@template("customer_export", ["csv", "xlsx"], Density.MANY_PEOPLE, (10, 25), "Exports/Customers")
def customer_export(b: DocBuilder, people):
    b.title = f"Customer list export {b.doc_date():%Y-%m-%d}"
    header = ["customer_name", "email", "phone", "card_on_file", "billing_address"]
    rows = []
    for p in people:
        card_kind = b.rng.choice([E.PAYMENT_CARD, E.CARD_LAST4])
        rows.append([
            b.name(p, TABLE),
            _cell(b, p, E.EMAIL),
            _cell(b, p, E.PHONE),
            _cell(b, p, card_kind),
            _cell(b, p, E.ADDRESS),
        ])
    b.table(header, rows)
