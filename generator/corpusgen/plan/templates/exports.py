"""exports.py — big structured exports, the way real systems produce them.

  crm_case_export     Salesforce-style case list: contacts + a free-text Description   MANY
  incident_export     ServiceNow-style incident list: callers + work descriptions      MANY
  claims_export       claims-system extract: one row per service line                  MANY
  payroll_register    payroll register: one row per employee per pay period            MANY

Realism choices:
  * Hundreds of rows at content_length "long" (one person usually has many rows:
    several cases, claims or pay periods), a handful at "short".
  * Many columns are harmless (IDs, dates, codes, amounts, statuses).
  * Free-text columns sometimes contain PII mid-sentence, which is where real
    exports leak the most.
  * Staff names in owner/assignee columns are recorded as traps, not exposures.
"""

from datetime import date, timedelta

from corpusgen.models import Density, Placement, TrapKind
from corpusgen.plan.templates.base import DocBuilder, E, template
from corpusgen.world import names

TABLE = Placement.TABLE


def _cell(b: DocBuilder, p, element) -> str:
    return b.field(p, element, TABLE) or ""


def _rows_for(b: DocBuilder, people, short_each=(1, 1), long_total=(120, 300)) -> list:
    """Who each row is about. Everyone appears at least once; at 'long' the rest of
    the rows are spread over the same people (repeat customers, members, employees)."""
    order = list(people)
    if b.is_long:
        extra = b.rng.randint(*long_total) - len(order)
        order += [b.rng.choice(people) for _ in range(max(0, extra))]
    else:
        order = [p for p in people for _ in range(b.rng.randint(*short_each))]
    b.rng.shuffle(order)
    return order


def _staff_name(b: DocBuilder) -> str:
    s = b.pick_staff()
    return b.trap(TrapKind.EMPLOYEE_SIGNATURE, s.full_name, "Staff member in an owner/assignee column.")


def _when(b: DocBuilder) -> date:
    return b.doc_date() - timedelta(days=b.rng.randint(0, 200))


# =============================================================================
# CRM case export
# =============================================================================

CASE_SUBJECTS = ["Billing question", "Duplicate charge", "Update contact details", "Claim status",
                 "ID card not received", "Portal login problem", "Premium payment failed",
                 "Request for statement copy", "Complaint about wait time", "Change of address"]


def _case_description(b: DocBuilder, p) -> str:
    """Free text an agent typed. Sometimes PII is embedded mid-sentence."""
    roll = b.rng.random()
    if roll < 0.15 and (v := b.field(p, E.CARD_LAST4, TABLE)):
        return f"Member called: autopay declined on {v}. Advised to update card in portal."
    if roll < 0.28 and (v := b.field(p, E.DOB, TABLE)):
        return f"Caller verified with DOB {v} before discussing account. Explained balance."
    if roll < 0.38 and (v := b.field(p, E.ADDRESS, TABLE)):
        return f"Address change requested. New address on file: {v}"
    if roll < 0.46 and (v := b.field(p, E.HEALTH_INSURANCE_ID, TABLE)):
        return f"Replacement ID card mailed for member {v}."
    return b.rng.choice([
        "Explained statement line items. No further action needed.",
        "Escalated to billing tier 2 for review of late fee.",
        "Customer satisfied with resolution. Closing case.",
        "Left voicemail, will retry tomorrow.",
        "Duplicate of an earlier case; merged.",
        "Sent copy of last three statements by email.",
    ])


@template("crm_case_export", ["csv", "xlsx"], Density.MANY_PEOPLE, (10, 25), "Exports/CRM")
def crm_case_export(b: DocBuilder, people):
    b.title = f"Case report export {b.doc_date():%Y-%m-%d}"
    header = ["Case Number", "Created Date", "Status", "Priority", "Case Origin", "Subject",
              "Contact Name", "Contact Email", "Contact Phone", "Description", "Case Owner"]
    rows = []
    for p in _rows_for(b, people):
        rows.append([
            f"{b.rng.randint(10000000, 99999999):08d}",
            f"{_when(b):%m/%d/%Y} {b.rng.randint(8, 18)}:{b.rng.randint(0, 59):02d}",
            b.rng.choice(["Closed", "Closed", "Closed", "Working", "New", "Escalated"]),
            b.rng.choice(["Low", "Medium", "Medium", "High"]),
            b.rng.choice(["Phone", "Phone", "Email", "Web", "Chat"]),
            b.rng.choice(CASE_SUBJECTS),
            b.name(p, TABLE),
            _cell(b, p, E.EMAIL),
            _cell(b, p, E.PHONE),
            _case_description(b, p),
            _staff_name(b),
        ])
    b.table(header, rows)


# =============================================================================
# Service-desk incident export
# =============================================================================

INCIDENT_SHORT = ["Cannot log in to member portal", "Password reset", "MFA device change",
                  "Portal shows wrong balance", "Locked out after update", "Email notifications not received",
                  "Mobile app crash on login", "Document upload fails"]
GROUPS = ["Service Desk", "Identity and Access", "Portal Support", "Application Support"]


@template("incident_export", ["csv", "xlsx"], Density.MANY_PEOPLE, (10, 25), "IT/Exports")
def incident_export(b: DocBuilder, people):
    b.title = f"Incident list export {b.doc_date():%Y-%m-%d}"
    header = ["Number", "Opened", "Short description", "Caller", "Caller email", "Priority",
              "State", "Category", "Assignment group", "Assigned to", "Description"]
    rows = []
    for p in _rows_for(b, people, long_total=(100, 250)):
        roll = b.rng.random()
        if roll < 0.2 and (creds := b.field(p, E.CREDENTIALS, TABLE)):
            description = f"Reset completed. Temporary credentials issued to user: {creds}"
        elif roll < 0.3:
            description = "User asked to verify recent sign-in from new device; confirmed legitimate."
        else:
            description = b.rng.choice(["Cleared cached session and re-registered MFA.",
                                        "Known issue; linked to problem record.",
                                        "Sent reset link to email on file.",
                                        "Unable to reproduce. Closed after no response.",
                                        "Browser compatibility issue; advised supported browser."])
        rows.append([
            f"INC{b.rng.randint(1000000, 9999999)}",
            f"{_when(b):%Y-%m-%d} {b.rng.randint(7, 20):02d}:{b.rng.randint(0, 59):02d}:00",
            b.rng.choice(INCIDENT_SHORT),
            b.name(p, TABLE),
            _cell(b, p, E.EMAIL),
            b.rng.choice(["4 - Low", "3 - Moderate", "3 - Moderate", "2 - High"]),
            b.rng.choice(["Closed", "Closed", "Resolved", "In Progress", "On Hold"]),
            "Access",
            b.rng.choice(GROUPS),
            _staff_name(b),
            description,
        ])
    b.table(header, rows)


# =============================================================================
# Claims-system extract (one row per service line)
# =============================================================================

@template("claims_export", ["xlsx", "csv"], Density.MANY_PEOPLE, (10, 25), "Claims/Exports")
def claims_export(b: DocBuilder, people):
    b.title = f"Claims extract {b.doc_date():%Y-%m}"
    header = ["Claim ID", "Line", "Member ID", "Patient Name", "Patient DOB", "Service Date",
              "Rendering Provider", "POS", "CPT", "Procedure", "Diagnosis", "Billed", "Allowed",
              "Plan Paid", "Patient Resp", "Status"]
    rows = []
    for p in _rows_for(b, people, long_total=(150, 400)):
        code, desc = b.rng.choice(names.PROCEDURES)
        billed = b.rng.randint(60, 1200)
        allowed = round(billed * b.rng.uniform(0.45, 0.85), 2)
        resp = round(allowed * b.rng.choice([0, 0.1, 0.2]), 2)
        rows.append([
            f"C{b.rng.randint(10000000, 99999999)}",
            str(b.rng.randint(1, 4)),
            _cell(b, p, E.HEALTH_INSURANCE_ID),
            b.name(p, TABLE),
            _cell(b, p, E.DOB),
            f"{_when(b):%m/%d/%Y}",
            b.provider(),
            b.rng.choice(["11", "11", "22", "23"]),
            code, desc,
            _cell(b, p, E.MEDICAL) if b.rng.random() < 0.6 else "",
            f"{billed:.2f}", f"{allowed:.2f}", f"{allowed - resp:.2f}", f"{resp:.2f}",
            b.rng.choice(["Paid", "Paid", "Paid", "Denied", "Pended"]),
        ])
    b.table(header, rows)


# =============================================================================
# Payroll register (one row per employee per pay period)
# =============================================================================

DEPARTMENTS = ["Claims", "Patient Accounts", "Member Services", "IT", "HR", "Finance", "Clinical Ops"]


@template("payroll_register", ["xlsx", "csv"], Density.MANY_PEOPLE, (10, 25), "HR/Payroll")
def payroll_register(b: DocBuilder, people):
    periods = b.size((1, 1), (2, 4))
    first_end = b.doc_date()
    b.title = f"Payroll register {first_end:%Y-%m}"
    header = ["Employee ID", "Employee Name", "SSN", "Department", "Pay Period End", "Check Date",
              "Reg Hours", "OT Hours", "Rate", "Gross Pay", "Federal W/H", "State W/H",
              "Social Security", "Medicare", "Health Ins", "401(k)", "Net Pay", "Payment Method",
              "Deposit Account"]
    employees = {p.person_id: (f"E{b.rng.randint(10000, 99999)}", b.rng.choice(DEPARTMENTS),
                               b.rng.randint(18, 62) + b.rng.choice([0, 0.25, 0.5, 0.75]))
                 for p in people}
    rows = []
    for k in range(periods):
        period_end = first_end + timedelta(days=14 * k)
        for p in people:
            emp_id, dept, rate = employees[p.person_id]
            reg = 80.0 if b.rng.random() < 0.8 else float(b.rng.randint(40, 79))
            ot = float(b.rng.choice([0, 0, 0, 2, 4, 6]))
            gross = round(reg * rate + ot * rate * 1.5, 2)
            fed, state = round(gross * b.rng.uniform(0.09, 0.14), 2), round(gross * b.rng.uniform(0.03, 0.05), 2)
            ss, med = round(gross * 0.062, 2), round(gross * 0.0145, 2)
            health, k401 = b.rng.choice([0, 45.5, 88.25, 132.0]), round(gross * b.rng.choice([0, 0.03, 0.05]), 2)
            net = round(gross - fed - state - ss - med - health - k401, 2)
            account = _cell(b, p, E.FINANCIAL_ACCOUNT)
            rows.append([
                emp_id, b.name(p, TABLE), _cell(b, p, E.SSN), dept,
                f"{period_end:%m/%d/%Y}", f"{period_end + timedelta(days=5):%m/%d/%Y}",
                f"{reg:.2f}", f"{ot:.2f}", f"{rate:.2f}", f"{gross:,.2f}", f"{fed:,.2f}", f"{state:,.2f}",
                f"{ss:,.2f}", f"{med:,.2f}", f"{health:,.2f}", f"{k401:,.2f}", f"{net:,.2f}",
                "Direct deposit" if account else "Check", account,
            ])
    b.table(header, rows)
