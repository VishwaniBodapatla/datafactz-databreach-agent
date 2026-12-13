"""long.py — long, realistic documents where personal data is a small part of the text.

  clinical_progress_note   SOAP-format visit note (often a scan, 1-3 pages)     SINGLE
  appeal_letter            member's letter disputing a denied claim             SINGLE
  eob_statement            insurer's Explanation of Benefits ("not a bill")     SINGLE
  onboarding_form          new-hire packet: SSN, DOB, bank, ID document         SINGLE
  chat_transcript          live-chat log; identity verified mid-conversation    SINGLE
  minutes_with_mention     committee minutes with ONE member escalation buried  SINGLE
  info_security_policy     multi-page policy, no personal data at all           NONE
  vendor_agreement         services contract, business contacts only            BUSINESS_ONLY

At content_length "short" each document is compact; at "long" they reach real
lengths. Every piece of PII still goes through b.name() / b.field(), so the
answer key stays exact however long the document gets.
"""

from datetime import timedelta

from corpusgen.models import Density, Placement, TrapKind
from corpusgen.plan.templates.base import DocBuilder, E, template
from corpusgen.world import names

PROSE, TABLE = Placement.PROSE, Placement.TABLE

COMPANY_ADDRESS = "Appeals Unit, PO Box 4410, Columbus, OH 43216"
VENDOR_SIGNERS = ["Gregory Halvorsen", "Dana Whitlock", "Monica Ferrand", "Peter Ashgrove"]


def _company_address(b: DocBuilder) -> str:
    return b.trap(TrapKind.BUSINESS_CONTACT, COMPANY_ADDRESS, "The insurer's own mailing address.")


# =============================================================================
# 1. Clinical progress note (SOAP)
# =============================================================================

@template("clinical_progress_note", ["scanned_pdf", "pdf"], Density.SINGLE_PERSON, (1, 1), "Clinical/Notes")
def clinical_progress_note(b: DocBuilder, people):
    p = people[0]
    clinic, address = b.clinic()
    doctor = b.provider()
    visit = b.doc_date()
    b.title = "Progress Note"
    b.heading(clinic)
    b.para(address)
    b.heading("PROGRESS NOTE")
    b.lines([
        f"Patient: {b.name(p)}",
        (f"DOB: {v}" if (v := b.field(p, E.DOB)) else None),
        (f"Member ID: {v}" if (v := b.field(p, E.HEALTH_INSURANCE_ID)) else None),
        f"Date of service: {visit:%m/%d/%Y}    Provider: {doctor}",
    ])

    b.heading("Subjective")
    b.para("Chief complaint: follow-up visit." if b.rng.random() < 0.5 else "Chief complaint: routine check-in.")
    for text in b.filler_text("soap_subjective", b.size((1, 1), (2, 4))):
        b.para(text)
    b.heading("Objective")
    for text in b.filler_text("soap_objective", b.size((1, 2), (3, 5))):
        b.para(text)
    b.heading("Assessment")
    diagnosis = b.field(p, E.MEDICAL)
    b.para(f"Assessment: {diagnosis}. Condition reviewed with the patient." if diagnosis
           else "Assessment: routine follow-up; no new problems identified.")
    b.heading("Plan")
    for text in b.filler_text("soap_plan", b.size((1, 2), (3, 5))):
        b.para(text)
    b.filler("clinical", b.size((0, 1), (2, 4)))
    if b.is_long:
        b.heading("Patient instructions")
        for text in b.filler_text("clinical_instructions", b.rng.randint(4, 7)):
            b.para(text)
    b.para(f"Electronically signed by {doctor} on {visit + timedelta(days=1):%m/%d/%Y}.")


# =============================================================================
# 2. Appeal letter (written BY the member)
# =============================================================================

APPEAL_PARAGRAPHS = [
    "I am writing to formally appeal the denial of the claim referenced above. I received the "
    "Explanation of Benefits stating that the service was not medically necessary, and I believe "
    "that decision is incorrect.",
    "My physician recommended this treatment after other options were tried without success. "
    "I have enclosed a letter from my doctor explaining why the service was needed.",
    "I followed the plan's rules for this service. My provider told me prior authorization was "
    "requested before the visit, and I was never informed that it had been denied.",
    "The amount I have been billed is a significant hardship for my household. I ask that the plan "
    "review the enclosed records and reprocess the claim.",
    "Please also review whether the correct procedure codes were used. The bill I received from the "
    "provider lists a different code than the one shown on the Explanation of Benefits.",
    "If additional information is needed, please contact me directly rather than sending the claim "
    "to collections while this appeal is under review.",
    "I understand that I have the right to request an external review if this appeal is denied. "
    "Please send me a copy of the plan documents and criteria used in this decision.",
    "Thank you for your time and attention. I look forward to your written response within the "
    "timeframe required by the plan.",
]


@template("appeal_letter", ["pdf", "docx"], Density.SINGLE_PERSON, (1, 1), "Claims/Appeals")
def appeal_letter(b: DocBuilder, people):
    p = people[0]
    claim_no = f"CLM-{b.rng.randint(2023, 2024)}-{b.rng.randint(100000, 999999)}"
    b.title = f"Appeal of claim {claim_no}"
    b.lines([b.name(p), b.field(p, E.ADDRESS)])
    b.para(f"{b.doc_date():%B %d, %Y}")
    b.para(f"Northwind Meridian Health Plan\n{_company_address(b)}")
    b.lines([
        f"Re: Appeal of claim {claim_no}",
        (f"Member ID: {v}" if (v := b.field(p, E.HEALTH_INSURANCE_ID)) else None),
        (f"Patient date of birth: {v}" if (v := b.field(p, E.DOB)) else None),
    ])
    b.para("Dear Appeals Committee,")
    paragraphs = b.rng.sample(APPEAL_PARAGRAPHS[:-1], b.size((2, 2), (4, 6)))
    diagnosis = b.field(p, E.MEDICAL)
    if diagnosis:
        paragraphs.insert(1, f"The treatment was for {diagnosis}, which my physician has been "
                             f"managing for some time.")
    for text in paragraphs:
        b.para(text)
    b.para(APPEAL_PARAGRAPHS[-1])
    b.lines(["Sincerely,", b.name(p), b.field(p, E.PHONE), b.field(p, E.EMAIL)])
    b.para("Enclosures: copy of Explanation of Benefits, physician letter, itemized bill")


# =============================================================================
# 3. Explanation of Benefits
# =============================================================================

@template("eob_statement", ["pdf"], Density.SINGLE_PERSON, (1, 1), "Claims/EOB")
def eob_statement(b: DocBuilder, people):
    p = people[0]
    claim_no = f"{b.rng.randint(10, 99)}-{b.rng.randint(1000000, 9999999)}"
    doctor = b.provider()
    b.title = "Explanation of Benefits"
    b.heading("EXPLANATION OF BENEFITS — THIS IS NOT A BILL")
    b.lines([b.name(p), b.field(p, E.ADDRESS)])
    b.lines([
        (f"Member ID: {v}" if (v := b.field(p, E.HEALTH_INSURANCE_ID)) else None),
        f"Group: GRP-{b.rng.randint(40000, 49999)}    Statement date: {b.doc_date():%m/%d/%Y}",
        f"Claim number: {claim_no}    Provider: {doctor}",
    ])

    rows, total_owe = [], 0.0
    for _ in range(b.size((1, 2), (3, 6))):
        code, desc = b.rng.choice(names.PROCEDURES)
        billed = b.rng.randint(80, 900)
        allowed = round(billed * b.rng.uniform(0.45, 0.8), 2)
        copay = b.rng.choice([0, 0, 20, 30])
        deductible = round(min(allowed - copay, b.rng.choice([0, 0, 50, 100])), 2)
        coins = round((allowed - copay - deductible) * b.rng.choice([0, 0.1, 0.2]), 2)
        paid = round(allowed - copay - deductible - coins, 2)
        owe = round(copay + deductible + coins, 2)
        total_owe += owe
        when = b.doc_date()
        rows.append([f"{when:%m/%d/%Y}", f"{code} {desc}", f"${billed:,.2f}", f"${allowed:,.2f}",
                     f"${copay:,.2f}", f"${deductible:,.2f}", f"${coins:,.2f}", f"${paid:,.2f}",
                     f"${owe:,.2f}"])
    b.table(["Date", "Service", "Billed", "Allowed", "Copay", "Deductible", "Coinsurance",
             "Plan paid", "You owe"], rows)
    b.para(f"Total amount you may owe the provider: ${total_owe:,.2f}")
    if b.rng.random() < 0.5 and (diagnosis := b.field(p, E.MEDICAL)):
        b.para(f"Diagnosis reported on the claim: {diagnosis}")
    b.para("Remark code PDC: the billed amount is higher than the maximum payment the plan allows. "
           "The payment is based on the allowed amount.")
    b.filler("claims", b.size((1, 2), (3, 5)))
    b.para("Questions? Call Member Services at the number on the back of your ID card.")
    if b.is_long:
        b.heading("Important information about your rights")
        for text in b.filler_text("rights_notice", b.rng.randint(6, 10)):
            b.para(text)


# =============================================================================
# 4. New-hire onboarding form
# =============================================================================

@template("onboarding_form", ["docx", "pdf"], Density.SINGLE_PERSON, (1, 1), "HR/Onboarding")
def onboarding_form(b: DocBuilder, people):
    p = people[0]
    b.title = "New Employee Onboarding Packet"
    b.heading(f"{names.COMPANY_NAME} — New Employee Onboarding Packet")
    b.para("Please complete all sections and return this packet to Human Resources on or before "
           "your first day. Information is kept confidential and used only for employment, "
           "payroll and benefits purposes.")

    b.heading("Section 1: Personal information")
    rows = [["Legal name", b.name(p, TABLE)]]
    for label, element in [("Date of birth", E.DOB), ("Social Security Number", E.SSN),
                           ("Home address", E.ADDRESS), ("Phone", E.PHONE), ("Personal email", E.EMAIL)]:
        if (value := b.field(p, element, TABLE)):
            rows.append([label, value])
    b.table(["Field", "Employee entry"], rows)

    b.heading("Section 2: Employment eligibility")
    passport = b.field(p, E.PASSPORT, TABLE)
    license_ = None if passport else b.field(p, E.DRIVERS_LICENSE, TABLE)
    if passport:
        b.table(["Document", "Number"], [["U.S. Passport", passport]])
    elif license_:
        b.table(["Document", "Number"], [["Driver's license", license_]])
    else:
        b.para("Document to be presented in person on the first day.")

    b.heading("Section 3: Direct deposit")
    if (account := b.field(p, E.FINANCIAL_ACCOUNT)):
        b.para(f"Deposit 100% of net pay to: {account}")
    else:
        b.para("Paper check requested until direct deposit details are provided.")

    b.heading("Section 4: Benefits and acknowledgements")
    b.filler("hr", b.size((1, 2), (4, 7)))
    if b.is_long:
        b.heading("Section 5: Information security acknowledgement")
        for text in b.filler_text("policy", b.rng.randint(4, 6)):
            b.para(text)
    b.para("I acknowledge that I have received the Employee Handbook, the Information Security "
           "Policy and the Code of Conduct, and that I will complete the required training.")
    b.para(f"Employee signature: {b.name(p)}        Date: {b.doc_date():%m/%d/%Y}")


# =============================================================================
# 5. Live-chat transcript
# =============================================================================

@template("chat_transcript", ["txt", "html"], Density.SINGLE_PERSON, (1, 1), "Mail/ChatTranscripts")
def chat_transcript(b: DocBuilder, people):
    p = people[0]
    staff = b.pick_staff()
    agent = b.trap(TrapKind.EMPLOYEE_SIGNATURE, f"{staff.first} {staff.last[0]}.",
                   "Support agent's display name, not an affected individual.")
    b.title = "Chat transcript"
    b.heading(f"Live chat transcript — Member Services — {b.doc_date():%Y-%m-%d}")
    clock = [10, b.rng.randint(0, 40), 0]

    def say(who: str, text: str) -> str:
        clock[2] += b.rng.randint(8, 50)
        clock[1] += clock[2] // 60
        clock[2] %= 60
        return f"[{clock[0]:02d}:{clock[1]:02d}:{clock[2]:02d}] {who}: {text}"

    convo = [("System", "Chat started. Messages may be recorded for quality purposes."),
             (agent, "Hi, this is " + agent + " How can I help you today?"),
             ("Customer", "Hi, I have a question about my bill.")]
    customer = [t for t in b.filler_text("chat_customer", b.size((1, 2), (3, 5)))
                if t != "Hi, I have a question about my bill."]
    agent_lines = b.filler_text("chat_agent", b.size((1, 2), (4, 7)))
    convo.append((agent, "Before I look into that, can you confirm your full name and date of birth?"))
    verify = [b.name(p)]
    if (dob := b.field(p, E.DOB)):
        verify.append(dob)
    convo.append(("Customer", ", ".join(verify)))
    if (member := b.field(p, E.HEALTH_INSURANCE_ID)):
        convo.append((agent, "Thank you. And the member ID from your card?"))
        convo.append(("Customer", member))
    # The rest alternates agent / customer, mostly ordinary text, a little more PII mid-stream.
    middle = []
    while agent_lines or customer:
        if agent_lines:
            middle.append((agent, agent_lines.pop(0)))
        if customer:
            middle.append(("Customer", customer.pop(0)))
    if b.rng.random() < 0.5 and (card := b.field(p, E.CARD_LAST4)):
        middle.insert(len(middle) // 2, ("Customer", f"The autopay is set to the {card}."))
    if b.rng.random() < 0.4 and (phone := b.field(p, E.PHONE)):
        middle.append(("Customer", f"Best number to reach me is {phone}."))
    convo += middle + [(agent, "Is there anything else I can help you with today?"),
                       ("Customer", "No, that's all. Thanks."), ("System", "Chat ended.")]
    lines = [say(who, text) for who, text in convo]
    b.para("\n".join(lines))


# =============================================================================
# 6. Committee minutes with ONE member escalation buried inside
# =============================================================================

@template("minutes_with_mention", ["docx", "txt", "pdf"], Density.SINGLE_PERSON, (1, 1), "Operations/Committees")
def minutes_with_mention(b: DocBuilder, people):
    p = people[0]
    chair, scribe = b.rng.sample(b.staff, 2)
    b.title = "Operations Committee Minutes"
    b.heading(f"Operations Committee — Minutes of {b.doc_date():%B %d, %Y}")
    b.para("Present: " + b.trap(TrapKind.EMPLOYEE_SIGNATURE, chair.full_name, "Committee member (staff).")
           + " (chair), " + b.trap(TrapKind.EMPLOYEE_SIGNATURE, scribe.full_name, "Committee member (staff).")
           + " (minutes), Claims, IT, HR and Patient Accounts leads.")
    middle = [t for t in b.filler_text("minutes", b.size((5, 6), (10, 12)))
              if not t.startswith(("Call to order", "Next meeting"))]
    opening = f"Call to order at {b.rng.randint(9, 10)}:00. Quorum confirmed. Minutes of the previous meeting approved without changes."
    closing = f"Next meeting scheduled for {b.doc_date():%B %d, %Y}. Meeting adjourned at {b.rng.randint(11, 12)}:{b.rng.choice(['00', '15', '30'])}."
    items = [opening] + middle + [closing]

    escalation = f"Member escalation: {b.name(p)}"
    if (member := b.field(p, E.HEALTH_INSURANCE_ID)):
        escalation += f" (member ID {member})"
    escalation += " contacted the executive office about a billing dispute"
    if (card := b.field(p, E.CARD_LAST4)):
        escalation += f" involving the {card}"
    escalation += ". Patient Accounts to call back within two business days and report at the next meeting."
    items.insert(b.rng.randint(2, len(items) - 1), escalation)          # never first or last

    discussion = b.filler_text("minutes_discussion", len(items)) if b.is_long else []
    for n, item in enumerate(items, 1):
        extra = f" {discussion.pop()}" if discussion and b.rng.random() < 0.8 else ""
        b.para(f"{n}. {item}{extra}")
    b.para(f"Minutes recorded by {scribe.first} {scribe.last}.")


# =============================================================================
# 7. Information security policy (NO personal data)
# =============================================================================

POLICY_SECTIONS = ["Purpose and scope", "Data classification", "Access control", "Devices and remote work",
                   "Incident reporting and response", "Records retention", "Vendors", "Training",
                   "Enforcement and exceptions"]


@template("info_security_policy", ["pdf", "docx"], Density.NONE, (0, 0), "Policies/Security")
def info_security_policy(b: DocBuilder, people):
    b.title = "Information Security Policy"
    b.heading(f"{names.COMPANY_NAME}: Information Security Policy")
    b.table(["Version", "Owner", "Approved by", "Effective"],
            [[f"{b.rng.randint(2, 6)}.{b.rng.randint(0, 9)}", "Security Office", "Compliance Committee",
              f"{b.doc_date():%B %d, %Y}"]])
    sections = POLICY_SECTIONS if b.is_long else POLICY_SECTIONS[:3]
    for number, section in enumerate(sections, 1):
        b.heading(f"{number}. {section}")
        for text in b.filler_text("policy", b.size((1, 1), (2, 3))):
            b.para(text)
        procedures = b.filler_text("policy_procedures", b.size((0, 1), (2, 3)))
        if procedures:
            b.para("\n".join(f"{number}.{k} {t}" for k, t in enumerate(procedures, 1)))


# =============================================================================
# 8. Vendor services agreement (business contacts only)
# =============================================================================

@template("vendor_agreement", ["pdf", "docx"], Density.BUSINESS_ONLY, (0, 0), "Legal/Contracts")
def vendor_agreement(b: DocBuilder, people):
    from corpusgen.plan.templates.clean import VENDORS
    vendor, address = b.rng.choice(VENDORS)
    signer = b.rng.choice(VENDOR_SIGNERS)
    officer = b.pick_staff()
    b.title = f"Master Services Agreement — {vendor}"
    b.heading("MASTER SERVICES AGREEMENT")
    b.para(f"This Master Services Agreement is entered into as of {b.doc_date():%B %d, %Y} between "
           f"{names.COMPANY_NAME} (\"Customer\") and {vendor}, with offices at "
           + b.trap(TrapKind.BUSINESS_CONTACT, address, "Vendor's business address.")
           + " (\"Supplier\").")
    if b.is_long:
        b.heading("1. Definitions")
        for text in b.filler_text("contract_defs", b.rng.randint(5, 8)):
            b.para(text)
        b.heading("2. Terms and conditions")
    for n, text in enumerate(b.filler_text("contract", b.size((3, 4), (11, 14))), 1):
        b.para(f"{n}. {text}")
    if b.is_long:
        b.heading("Schedule A: Fees")
        b.table(["Service", "Unit", "Rate"], [
            ["Monthly platform fee", "per month", f"${b.rng.randint(4, 30) * 500:,}.00"],
            ["Implementation", "one-time", f"${b.rng.randint(10, 60) * 1000:,}.00"],
            ["Additional support hours", "per hour", f"${b.rng.randint(120, 240)}.00"],
        ])
    b.para("IN WITNESS WHEREOF, the parties have executed this Agreement by their authorized representatives.")
    b.signature(f"For Supplier: "
                + b.trap(TrapKind.BUSINESS_CONTACT, signer, "Vendor's authorized signatory.")
                + f", Director of Client Services, {vendor}")
    b.signature("For Customer:\n" + b.staff_signature(officer))
